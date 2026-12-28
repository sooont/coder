"""Real worktrees and scripted completions exercise both steps of the read-only agent."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from threading import Event

import pytest

from coder import chat, cli, model, repository
from coder.agent import MAX_ROUNDS, Research
from coder.config import Cancelled, CoderError
from coder.focus import Samples, scan
from coder.history import History, Turn
from coder.intent import source_question
from coder.remote import Remote, Site
from coder.repository import Inventory
from coder.workspace import Local


def put(project, name, text):
    path = project.root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())
    return path


def test_inventory_walk_excludes_private_and_generated(project, tmp_path):
    put(project, "src/nested/fast.c", "void f() {}\n")
    put(project, "src/nested/fast.cpp", "void f() {}")
    put(project, "src/nested/api.h", "void f();")
    put(project, "tests/test_calc.py", "pass")
    for name in (
        "private/app.py",
        ".hidden/hidden.py",
        "node_modules/x.py",
        "data/secret.py",
        "passwords.py",
        "build/c.py",
        "private_key.py",
        "a.min.js",
        "trace.log",
    ):
        put(project, name, "do_not_share")
    outside = tmp_path / "other.py"
    outside.write_text("outside")
    try:
        (project.root / "link.py").symlink_to(outside)
        (project.root / "jump").symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pass
    inv = Inventory.collect(project)
    assert inv.counts() == {"Python": 2, "C": 1, "C++": 1, "头文件": 1}
    assert len(inv.paths) == 6
    report = inv.report(project, lines=True)
    assert "5 个源码" in report and "8 行" in report and "其中测试 1 个" in report
    assert "4 个源码" in inv.report(project, tests=False)
    assert "1 个源码" in inv.report(project, tests=True)


@pytest.mark.skipif(not shutil.which("git"), reason="local Git needed")
def test_inventory_git_ignored_and_deleted(project):
    project.git("init", "-q")
    put(project, ".gitignore", "tmp/\nsrc/ignored.py\n")
    put(project, "tmp/raw.py", "ignored")
    put(project, "src/ignored.py", "ignored")
    deleted = put(project, "src/deleted.py", "tracked")
    project.git("add", "--", "src/deleted.py")
    deleted.unlink()
    assert Inventory.collect(project).paths == ("README.md", "src/calc.py")
    assert Inventory.collect(Local(project.root / "src")).paths == ("calc.py",)


def test_permission_is_project_and_endpoint_bound(project, profile, tmp_path):
    assert not repository.enabled(project, profile)
    repository.authorize(project, profile, True)
    assert repository.enabled(Local(project.root), profile)
    assert not repository.enabled(Local(tmp_path), profile)
    assert not repository.enabled(project, replace(profile, model="other"))
    assert not repository.enabled(project, replace(profile, base="https://example.org/v1"))
    remote = Remote(Site("test", "fixture", root="demo"))
    assert not repository.enabled(remote, profile)
    with pytest.raises(CoderError):
        chat.repo_context(remote)
    repository.authorize(project, profile, False)
    assert not repository.enabled(project, profile)


@pytest.mark.parametrize(
    "question",
    [
        "多少是c多少是python",
        "这个代码库里有多少个源文件",
        "C、Python 各几行？",
        "how many python files?",
        "统计一下源码文件总数",
        "多少是 C++，多少是 Python？",
    ],
)
def test_count_question_never_calls_model(project, profile, monkeypatch, question):
    put(project, "native/t.c", "void f() {}")
    monkeypatch.setattr(model, "complete", lambda *a, **k: pytest.fail("network request"))
    parts = []
    turn = chat.ask(project, profile, question, chat.repo_context(project), [], on_chunk=parts.append)
    assert turn.answer == "".join(parts)
    assert "2 个源码" in turn.answer
    if "多少是c" in question or "C、" in question:
        assert "（.c） 1 个" in turn.answer
    assert "Python" in turn.answer and "未调用模型" in turn.context


def test_file_share_uses_entire_inventory(project):
    put(project, "native/fast.c", "void f() {}")
    answer = repository.count_answer(project, Inventory.collect(project), "Python 文件占比")
    assert "50.0%" in answer and "**C**" not in answer


def test_project_overview_resets_focus_and_checks_entrypoints(project):
    put(project, "src/main.py", "print('start')")
    put(project, "pyproject.toml", "[project.scripts]\nstart='main:main'\n")
    r = Research(project, Inventory.collect(project), "这个项目是做什么的？", 5000)
    r.seed([Turn("问过上一个文件", "answer", "已读\nsrc/calc.py:1-4")], ("src/calc.py", 2))
    assert {"src/main.py", "pyproject.toml", "README.md"} == {ref.split(":")[0] for ref in r.refs}


def test_query_prefers_callee_matching_question(project):
    put(project, "src/model.py", "def predict(x):\n    return x\n")
    put(project, "src/utils.py", "def size(x):\n    return len(x)\n")
    put(project, "src/serve.py", "def run(x):\n    utils.size(x)\n    return model.predict(x)\n")
    r = Research(project, Inventory.collect(project), "那它怎么调用模型？", 5000)
    r.seed([Turn("看 run", "answer", "来源\nsrc/serve.py:1-3")])
    assert list(r.refs)[1].startswith("src/model.py:")


def test_small_context_stays_within_budget(project, profile, monkeypatch):
    def complete(p, messages, *args, **kwargs):
        assert sum(chat.estimate(row["content"]) for row in messages) < p.input_limit
        return '{"action":"finish","target":"","line":1}' if kwargs.get("schema") else "ok"

    monkeypatch.setattr(model, "complete", complete)
    small = replace(profile, structured=True, input_limit=1536, context=2048)
    turn = chat.ask(
        project,
        small,
        "说明 src/calc.py",
        chat.repo_context(project),
        [Turn("旧" * 300, "答案" * 1000, "")],
    )
    assert turn.refs and turn.answer == "ok"


@pytest.mark.parametrize(
    "question",
    [
        "这个算法复杂度多少",
        "这个仓库有多少函数？",
        "检查 src/calc.py 有多少行",
        "分析一下是怎么统计文件的",
        "项目参数数量",
        "统计代码调用次数",
    ],
)
def test_other_questions_are_not_file_counts(question):
    assert not repository.count_question(question)


def test_real_tools_search_then_read_with_history(project, profile, monkeypatch):
    put(
        project,
        "src/renderer.py",
        "from calc import average\n\ndef draw(xs):\n    return average(xs)\n",
    )
    put(project, "src/notes.py", "# unrelated_body_not_a_match")
    seen, chunks, statuses = [], [], []
    responses = iter([("search", "average"), ("read", "src/renderer.py"), ("finish", "")])

    def complete(p, messages, mode="default", on_chunk=None, cancel=None, *, schema=None):
        seen.append(messages[-1]["content"])
        if schema:
            action, target = next(responses)
            return json.dumps({"action": action, "target": target, "line": 1})
        on_chunk("answer")
        return "answer"

    monkeypatch.setattr(model, "complete", complete)
    turn = chat.ask(
        project,
        replace(profile, structured=True),
        "哪里算均值？",
        chat.repo_context(project),
        [],
        on_chunk=chunks.append,
        progress=statuses.append,
    )
    assert "return average(xs)" in seen[-1] and "def average(values)" in seen[-1]
    assert "unrelated_body_not_a_match" not in "".join(seen)
    assert any("搜索" in step for step in statuses)
    assert chunks == ["answer"]
    assert turn.refs[0].startswith("src/calc.py:") and any("renderer" in s for s in turn.refs)
    h = History()
    sid = h.add(project.origin, profile.binding, "", turn)
    assert h.load(project.origin, profile.binding, sid)[0].refs == turn.refs
    assert "return average" not in turn.context


@pytest.mark.parametrize(
    "action, target",
    [
        ("read", "../outside.py"),
        ("read", ".env"),
        ("read", "secrets.py"),
        ("read", "build/ignored.py"),
        ("shell", "touch new.py"),
        ("write", "src/calc.py"),
        ("search", "x\nls"),
        ("read", 10),
    ],
)
def test_model_action_cannot_escape_allow_list(project, profile, monkeypatch, action, target):
    put(project, "secrets.py", "must_not_send")
    put(project, "build/ignored.py", "must_not_send")
    original = project.read("src/calc.py")
    calls = []

    def complete(*args, **kwargs):
        calls.append(args[1][-1]["content"])
        if kwargs.get("schema"):
            return json.dumps({"action": action, "target": target, "line": 1})
        return "ok"

    monkeypatch.setattr(model, "complete", complete)
    turn = chat.ask(
        project, replace(profile, structured=True), "查一下", chat.repo_context(project), []
    )
    assert "must_not_send" not in "".join(calls)
    assert not turn.refs and not (project.root / "new.py").exists()
    assert project.read(original.rel).version == original.version
    assert len(calls) <= MAX_ROUNDS + 1


def test_cancellation_and_version_check(project, profile, monkeypatch):
    event = Event()
    event.set()
    with pytest.raises(Cancelled):
        chat.ask(project, profile, "多少是c多少是python", chat.repo_context(project), [], cancel=event)
    event.clear()

    def complete(*args, **kwargs):
        if kwargs.get("schema"):
            return '{"action":"finish","target":"","line":1}'
        put(project, "src/calc.py", "# changed by a human")
        return "stale"

    monkeypatch.setattr(model, "complete", complete)
    with pytest.raises(CoderError, match="已变动"):
        chat.ask(
            project,
            replace(profile, structured=True),
            "解释 src/calc.py",
            chat.repo_context(project),
            [],
        )


def test_cli_explicit_scope_and_negation(project, profile, monkeypatch, capsys):
    parser = cli.parser()
    args = parser.parse_args(["stats", "-p", str(project.root), "--lines"])
    cli.run(args)
    assert "4 行" in capsys.readouterr().out
    for flags, expected in (
        (["--repo"], True),
        (["--plain"], False),
        (["--outline"], False),
        ([], False),
    ):
        a = parser.parse_args(["ask", *flags, "question"])
        assert cli._context(a, project, profile, "question").repository is expected
    repository.authorize(project, profile, True)
    assert cli._context(a, project, profile, "question").repository
    assert cli._context(a, project, profile, "不要查仓库，只讨论思路") == chat.Context()
    assert source_question("coder的源码放在哪里") == "location"
    assert source_question("coder 的源码哪些地方做了保护") == "project"


def test_followup_rereads_the_current_file(project, profile, monkeypatch):
    last = Turn("分析平均值", "旧答案", "来源\nsrc/calc.py:1-4")
    put(project, "src/calc.py", "def average(values):\n    return 42\n")

    def complete(*args, **kwargs):
        if kwargs.get("schema"):
            return "{}"
        assert "return 42" in args[1][-1]["content"]
        return "answer"

    monkeypatch.setattr(model, "complete", complete)
    turn = chat.ask(
        project,
        replace(profile, structured=True),
        "那这个是怎么算的",
        chat.repo_context(project),
        [last],
    )
    assert turn.refs and turn.refs[0].startswith("src/calc.py:")


def test_sensitive_excerpt_skipped_and_small_input_bound(project):
    put(project, "src/demo.py", "password = 'sample_unsafe_value'\n")
    r = Research(project, Inventory.collect(project), "问题", 1300)
    assert not r.tool("read", "src/demo.py")
    assert "sample_unsafe_value" not in r.content
    assert r.tool("symbols", "src/calc.py")
    assert "average" in r.content
    assert r.tool("list", "src")
    assert len(r.content) <= 1300


def test_focus_tool_respects_requested_language_and_budget(project):
    put(project, "tests/test_slow.py", "def waste():\n    while True:\n        pass\n")
    put(project, "src/external.c", "void f() { while (1) {} }\n")
    put(
        project,
        "src/cost.py",
        "# padding\n" * 6000 + "def loop(data):\n    for row in data:\n        print(row)\n",
    )
    r = Research(project, Inventory.collect(project), "只看 Python，找出最值得看的千分之一", 7000)
    r.seed([])
    assert "0.1% 阅读上限 6 行" in r.content and "1.0% 阅读" not in r.content
    assert len(r.refs) == 1 and next(iter(r.refs)).startswith("src/cost.py:")
    assert not r.tool("hotspots")


@pytest.mark.skipif(not shutil.which("git"), reason="local Git needed")
def test_changes_tool_lists_only_eligible_files(project):
    project.git("init", "-q")
    put(project, "private/private.py", "do_not_send")
    r = Research(project, Inventory.collect(project), "工作区有什么改动", 3500)
    r.seed([])
    assert "?? src/calc.py" in r.content
    assert "private" not in r.content and "do_not_send" not in r.content


def test_stop_requested_during_planning_never_calls_answer(project, profile, monkeypatch):
    event = Event()
    calls = []

    def complete(*args, **kwargs):
        calls.append(True)
        event.set()
        return '{"action":"finish","target":"","line":1}'

    monkeypatch.setattr(model, "complete", complete)
    with pytest.raises(Cancelled):
        chat.ask(project, profile, "解释一下平均值", chat.repo_context(project), [], cancel=event)
    assert len(calls) == 1


def test_cli_uses_imported_profile_only_for_matching_project_and_scope(
    project, profile, tmp_path, monkeypatch
):
    put(project, "pad.py", "# padding\n" * 3000)
    source = tmp_path / "local-confidential.csv"
    source.write_text("file,line,weight\nsrc/calc.py,2,70\nother.py,6,30\n", encoding="utf8")
    q = "只看 Python，按采样找出最值得读的千分之一"
    args = cli.parser().parse_args(["ask", "--full", "--profile", str(source), q])
    context = cli._context(args, project, profile, q)
    assert context.full and context.samples
    source.write_text("changed on disk", encoding="utf8")
    prompts = []

    def answer(_, messages, *args, **kwargs):
        prompts.append(str(messages))
        return "ok"

    monkeypatch.setattr(model, "complete", answer)
    turn = chat.ask(project, profile, q, context, [])
    assert "0.1% 阅读 2/3 行 · 合计权重 70.00%" in turn.context
    assert turn.refs == ("src/calc.py:1-2",)
    assert len(prompts) == 1 and "实测采样" in prompts[0] and "70.00%" not in prompts[0]
    assert "`average` 单项 70.00%" in turn.answer
    assert (
        "untouched" not in prompts[0] and source.name not in prompts[0] and "other.py" not in prompts[0]
    )
    assert "没有源码指纹" in prompts[0]
    with pytest.raises(CoderError, match="另一个项目"):
        scan(Local(tmp_path), context.samples)
    put(project, "src/calc.py", "def average(v):\n    return 1\n")
    with pytest.raises(CoderError, match="已变化"):
        chat.ask(project, profile, q, context, [])
    assert len(prompts) == 1
    static = chat.ask(project, profile, "只看静态热点，找千分之一", context, [])
    assert "实测采样" not in static.context and "静态筛选" in prompts[-1]


def test_wrong_sample_hash_stops_before_model(project, profile, monkeypatch, tmp_path):
    source = tmp_path / "profile.json"
    source.write_text(json.dumps([{"file": "src/calc.py", "line": 2, "weight": 90, "sha256": "wrong"}]))
    context = chat.repo_context(project, samples=Samples.load(project, source))
    monkeypatch.setattr(
        model, "complete", lambda *a, **k: pytest.fail("mismatched samples reached model")
    )
    with pytest.raises(CoderError, match="源码版本"):
        chat.ask(project, profile, "按采样找热点，1%", context, [])


def test_sample_weights_never_enter_unrelated_answers(project, profile, monkeypatch, tmp_path):
    source = tmp_path / "my-private-samples.csv"
    source.write_text("file,line,weight\nsrc/calc.py,2,123457\n")
    context = chat.repo_context(project, full=True, samples=Samples.load(project, source))
    prompts = []

    def answer(_, messages, *args, **kwargs):
        prompts.append(str(messages))
        return "ok"

    monkeypatch.setattr(model, "complete", answer)
    chat.ask(project, profile, "你好", context, [])
    assert len(prompts) == 1 and "123457" not in prompts[0] and source.name not in prompts[0]


@pytest.mark.parametrize(
    "response",
    [
        "平均值函数独占了 70% 的时间。",
        "",
        "先复用固定输入，记录每轮的耗时。",
        "在 1% 阅读上限下核对 average。\n\n先测空列表，再看非空列表。",
    ],
)
def test_local_numbers_are_authoritative_including_during_stream(
    project, profile, monkeypatch, tmp_path, response
):
    put(project, "second.py", "def add(x):\n    return x + 1\n" + "# padding\n" * 500)
    f = tmp_path / "two.csv"
    f.write_text("file,line,weight\nsrc/calc.py,2,55\nsecond.py,2,15\nother.py,2,30\n")
    context = chat.repo_context(project, full=True, samples=Samples.load(project, f))

    def answer(_, messages, mode, on_chunk, cancel):
        on_chunk("尚未核对，错误的权重 88%")
        assert "55.00%" not in str(messages)
        if not response:
            raise CoderError("offline")
        return response

    monkeypatch.setattr(model, "complete", answer)
    chunks = []
    t = chat.ask(project, profile, "按采样看 Python 的 1% 热点", context, [], on_chunk=chunks.append)
    assert "".join(chunks) == t.answer
    assert "88%" not in "".join(chunks)
    assert "合计权重 70.00%" in t.answer
    assert "`average` 单项 55.00%" in t.answer and "`add` 单项 15.00%" in t.answer
    assert "独占" not in t.answer
    if not response:
        assert "暂时不能提供分析" in t.answer
    if response.startswith("先复用"):
        assert response in t.answer
    if "先测空列表" in response:
        assert "先测空列表" in t.answer and "上限下核对" not in t.answer
