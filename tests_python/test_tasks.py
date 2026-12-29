"""Exercise the same permissions and tool results that drive native chat, without external services."""

import json
import socket
import threading
import zipfile
from dataclasses import replace

import httpx
import pytest

from coder import actions, chat, cli, documents, model, repository, tasks, web
from coder.config import Cancelled, CoderError
from coder.editing import Advice, Proposal, checked_python
from coder.history import History, Turn
from coder.workspace import Local


def run(project, profile, q, **kwargs):
    return chat.ask(
        project,
        replace(profile, structured=True),
        q,
        chat.repo_context(project, full=True),
        kwargs.pop("history", []),
        **kwargs,
    )


def mock_plan(monkeypatch, *choices):
    seen = []
    plan = iter(choices)

    def answer(p, messages, mode="default", on_chunk=None, cancel=None, *, schema=None):
        seen.append(messages)
        if schema:
            assert schema is tasks.SCHEMA
            return json.dumps(next(plan))
        on_chunk("done")
        return "done"

    monkeypatch.setattr(model, "complete", answer)
    return seen


def test_full_and_repository_permissions_stay_separate(project, profile, tmp_path):
    repository.authorize(project, profile, True)
    assert repository.enabled(project, profile) and not repository.full_access(project, profile)
    repository.authorize(project, profile, True, full=True)
    assert repository.full_access(project, profile)
    assert not repository.full_access(Local(tmp_path), profile)
    assert not repository.full_access(project, replace(profile, model="new"))
    for options, full, repo in [
        ([], True, True),
        (["--repo"], False, True),
        (["--plain"], False, False),
        (["--outline"], False, False),
        (["--full"], True, True),
    ]:
        args = cli.parser().parse_args(["ask", *options, "hello"])
        ctx = cli._context(args, project, profile, "hello")
        assert (ctx.full, ctx.repository) == (full, repo)
    repository.authorize(project, profile, False)
    assert not repository.full_access(project, profile)


@pytest.mark.parametrize(
    "expression", ["__import__('sys')", "10**200", "0/0", "'x'*3", "2j + 5", "9" * 200]
)
def test_calculator_cannot_run_python(expression):
    with pytest.raises(CoderError):
        actions.calculate(expression)


def test_direct_tools_are_local_and_conversation_has_no_inventory(project, profile, monkeypatch):
    seen = mock_plan(monkeypatch, {"action": "answer"})
    monkeypatch.setattr(actions, "machine", lambda _: "CPU local only")
    assert run(project, profile, "算一下 24*35+18").answer == "858"
    assert "UTC" in run(project, profile, "现在几点了").answer
    assert "CPU local" in run(project, profile, "看下本机显卡状态").answer
    assert "本机统计" in run(project, profile, "多少是c多少是python").context
    assert not seen
    assert run(project, profile, "你好").answer == "done"
    assert run(project, profile, "帮我写个生日祝福").answer == "done"
    assert all("calc.py" not in str(m) and "Small benchmark" not in str(m) for m in seen)
    assert not tasks.status_request("什么是 GPU？")


def test_selected_external_document_is_explicit_and_versioned(project, tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("A result\nother content", encoding="utf8")
    ctx = chat.attach_file(project, path, limit=8)
    ctx.verify(project)
    assert (
        "A result" in ctx.content
        and "other content" not in ctx.content
        and str(tmp_path) not in ctx.content
    )
    path.write_text("new file", encoding="utf8")
    with pytest.raises(CoderError):
        ctx.verify(project)
    with pytest.raises(CoderError):
        chat.attach_file(project, project.root / ".env")


@pytest.mark.parametrize(
    "ext,member,xml,expected",
    [
        ("docx", "word/document.xml", '<d xmlns="W"><p><t>Hello</t><t>批次</t></p></d>', "Hello批次"),
        ("pptx", "ppt/slides/slide1.xml", '<s xmlns="P"><p><t>Slide one</t></p></s>', "Slide one"),
        (
            "xlsx",
            "xl/worksheets/sheet1.xml",
            '<s xmlns="S"><row><c r="A1" t="s"><v>0</v></c><c r="B1"><v>12</v></c></row></s>',
            "A1=Total\tB1=12",
        ),
    ],
)
def test_office_preview(project, ext, member, xml, expected):
    path = project.root / f"data.{ext}"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(member, xml)
        if ext == "xlsx":
            archive.writestr("xl/sharedStrings.xml", '<s xmlns="S"><si><t>Total</t></si></s>')
    before = path.read_bytes()
    src = documents.read(project, path.name)
    assert expected in src.text
    chat.reference(src, 1, len(src.lines)).verify(project)
    assert before == path.read_bytes()


def test_read_file_followup_and_scrub(project, profile, monkeypatch):
    (project.root / "sample.csv").write_text(
        "price,qty\n12,5\npassword=sample_password_111", encoding="utf8"
    )
    seen = mock_plan(
        monkeypatch,
        {"action": "read", "target": "sample.csv", "first": 2, "last": 2},
        {"action": "answer"},
    )
    a = run(project, profile, "总结 sample.csv")
    assert a.refs == ("sample.csv:1-3",)
    assert "12,5" in seen[-1][-1]["content"]
    assert "sample_password" not in str(seen)
    b = run(project, profile, "再看那一列", history=[a])
    assert b.refs == ("sample.csv:2-2",)
    (project.root / "file.pdf").write_bytes(b"not a PDF")
    with pytest.raises(CoderError):
        documents.read(project, "file.pdf")


def test_creation_and_command_rejection(project, profile, monkeypatch):
    proposed = {"action": "create", "target": "todo.md", "content": "# My notes"}
    mock_plan(monkeypatch, proposed, proposed, {"action": "command", "target": "never-run"})
    path = project.root / "todo.md"
    assert "未写入" in run(project, profile, "新建备忘录").answer
    assert not path.exists()
    a = run(project, profile, "新建备忘录", confirm=lambda req: req.preview.endswith("# My notes"))
    assert path.read_text() == "# My notes" and a.refs == ("todo.md:1-1",)
    with pytest.raises(CoderError):
        actions.create(project, "todo.md", "different", lambda _: True)
    with pytest.raises(CoderError):
        actions.create(project, "../new.py", "x", lambda _: True)
    assert not (project.root.parent / "new.py").exists()
    monkeypatch.setattr(
        actions.subprocess, "Popen", lambda *args, **kwargs: pytest.fail("unapproved command")
    )
    assert "未执行" in run(project, profile, "运行命令").answer


def test_approved_shell_gets_exit_code_and_timeout(project):
    assert "退出码 7" in actions.run_command(project, "exit 7", lambda request: True, timeout=10)
    with pytest.raises(CoderError, match="超时"):
        actions.run_command(
            project, 'python -c "import time; time.sleep(10)"', lambda _: True, timeout=0.2
        )


def test_confirm_can_be_cancelled():
    event = threading.Event()
    event.set()
    with pytest.raises(Cancelled):
        actions.Confirmation("x", "y", "z").wait(event)


def test_failure_evidence_to_single_code_review(project, profile, monkeypatch):
    mock_plan(
        monkeypatch,
        {"action": "command", "target": "run-tests"},
        {"action": "review", "target": "src/calc.py", "first": 1, "last": 2},
    )
    monkeypatch.setattr(actions, "run_command", lambda *a: "退出码 1\nZeroDivisionError")
    before = project.read("src/calc.py")

    def advise(project, profile, sel, draft, question, *args, history):
        assert "ZeroDivisionError" in question
        assert not history
        return Advice(
            "给空值一个结果",
            Proposal(
                2, 2, sel.source.lines[1], "    return 0 if not values else sum(values)/len(values)"
            ),
        )

    monkeypatch.setattr(chat, "advise", advise)
    t = run(project, profile, "运行检查，然后修复 src/calc.py 空输入报错")
    assert t.review[1].proposal.first == 2 and "退出码 1" in t.context
    assert project.read("src/calc.py").version == before.version
    with pytest.raises(CoderError, match="语法"):
        checked_python(t.review[0], Proposal(2, 2, before.lines[1], "    return ("))


def test_web_read_uses_actual_urls_and_no_markup_actions(project, profile, monkeypatch):
    url = "https://example.org/doc"
    mock_plan(
        monkeypatch,
        {"action": "search_web", "target": "sample"},
        {"action": "web", "target": url},
        {"action": "answer"},
    )
    monkeypatch.setattr(web, "search", lambda *a: [("Doc", url, "summary")])
    monkeypatch.setattr(
        web,
        "fetch",
        lambda *a: (url, "text/html", "<title>Doc</title><script>bad()</script><p>value</p>"),
    )
    assert web.page(url)[1] == "Doc\nvalue"
    t = run(project, profile, "联网查一下 sample")
    assert t.urls == (url,) and not t.refs
    h = History()
    k = h.add(project.origin, profile.binding, "", t)
    assert h.load(project.origin, profile.binding, k) == [t]
    assert not Turn("x", url, "").urls


def test_no_untrusted_link_or_internal_destination(monkeypatch):
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *args, **kwargs: [(0, 0, 0, "", ("127.0.0.1", 443))]
    )
    for url in (
        "http://host.test/",
        "file:///tmp/",
        "https://x:y@host.test/",
        "http://169.254.169.254/",
    ):
        with pytest.raises(CoderError):
            web.public(url)
    attempts = []

    def flaky(*args):
        attempts.append(True)
        if len(attempts) == 1:
            raise httpx.ConnectTimeout("retry")
        return "ok"

    monkeypatch.setattr(web, "_fetch", flaky)
    assert web.fetch("https://example.org/") == "ok" and len(attempts) == 2


def test_cli_cluster_watch_deduplicates_hosts_and_isolates_errors(monkeypatch, capsys):
    from coder.remote import Site

    targets = [
        Site("alpha", "one", root="repo"),
        Site("another", "one", root="src"),
        Site("beta", "two", root="repo"),
    ]
    probes = []

    def status(site):
        probes.append(site.host)
        if site.host == "two":
            raise CoderError("beta offline")
        return site.name + " GPU OK"

    monkeypatch.setattr(actions, "remote_status", status)
    monkeypatch.setattr(cli, "sites", lambda: targets)
    waits = []
    monkeypatch.setattr(cli.time, "sleep", waits.append)
    assert cli.main(["status", "--all", "--watch", "--count", "2"]) == 0
    out = capsys.readouterr().out
    assert out.count("alpha GPU OK") == out.count("beta offline") == 2
    assert len(waits) == 1 and sorted(probes) == ["one", "one", "two", "two"]
    assert cli.main(["status", "--all", "--watch", "0"]) == 1
    assert cli.main(["status", "--count", "2"]) == 1


def test_stale_attachment_invalidates_response(project, profile, tmp_path, monkeypatch):
    f = tmp_path / "notes.txt"
    f.write_text("Old", encoding="utf8")

    def changed(*args):
        f.write_text("New", encoding="utf8")
        return "Old"

    monkeypatch.setattr(model, "complete", changed)
    with pytest.raises(CoderError, match="已改变"):
        chat.ask(project, profile, "总结", chat.attach_file(project, f), [])


def test_search_keeps_summary_when_page_failed(project, profile, monkeypatch):
    link = "https://example.org/topic"
    prompts = mock_plan(
        monkeypatch,
        {"action": "search_web", "target": "topic"},
        {"action": "web", "target": link},
        {"action": "answer"},
    )
    monkeypatch.setattr(web, "search", lambda *args: [("Title", link, "short snippet")])

    def fail(*args):
        raise CoderError("连接超时")

    monkeypatch.setattr(web, "page", fail)
    t = run(project, profile, "联网搜索 topic")
    assert t.urls == (link,) and "网页读取失败" in t.context
    assert "short snippet" in str(prompts[-1]) and "只有搜索摘要" in str(prompts[-1])


def test_review_with_trailing_newline_and_explicit_scope(project, profile, monkeypatch):
    mock_plan(monkeypatch, {"action": "review", "target": "src/calc.py", "first": 1, "last": 5})
    monkeypatch.setattr(chat, "advise", lambda *args, history: Advice("保持原写法。"))
    t = run(project, profile, "修改 src/calc.py，看看是否需要简化")
    assert t.review[0].text.endswith("\n")
    assert t.review[1].proposal is None


def test_cli_confirm_conservatively_skips_piped_input(monkeypatch):
    import io

    monkeypatch.setattr(cli.sys, "stdin", io.StringIO("yes\n"))
    assert not cli._confirm(actions.Confirmation("命令", "example", "运行"))


def test_scoped_search_allows_domains_but_never_local_paths(project, profile, monkeypatch):
    queries = []

    def search(query, cancel):
        queries.append(query)
        return [("Docs", "https://example.org/help", "read me")]

    monkeypatch.setattr(web, "search", search)
    target = "site:example.org help"
    mock_plan(monkeypatch, {"action": "search_web", "target": target}, {"action": "answer"})
    run(project, profile, "联网搜索 help 文档")
    for path in (
        "C:/Private/notes.txt",
        "D:local",
        "folder\\file",
        "/home/user/data",
        "api_key=samplekey",
    ):
        mock_plan(monkeypatch, {"action": "search_web", "target": path})
        with pytest.raises(CoderError, match="公开关键词"):
            run(project, profile, "联网搜索 help 文档")
    assert queries == [target]


def test_official_request_reads_first_matching_page_when_planner_stops(project, profile, monkeypatch):
    urls = [
        "https://notexample.org/copy",
        "https://docs.example.org/original",
        "https://example.org.fake/copy",
    ]
    feed = (
        "<rss><channel>"
        + "".join(f"<item><title>Manual</title><link>{url}</link></item>" for url in urls)
        + "</channel></rss>"
    )

    def fetch(url, cancel):
        if "bing.com/search?" in url:
            return url, "application/rss+xml", feed
        assert url == urls[1]
        return url, "text/html", "<p>Verified body</p>"

    monkeypatch.setattr(web, "fetch", fetch)
    prompts = mock_plan(
        monkeypatch,
        {"action": "search_web", "target": "site:example.org Manual"},
        {"action": "answer"},
    )
    turn = run(project, profile, "联网搜索 Manual，核对官方文档原文")
    assert turn.urls == (urls[1],) and "网页正文" in turn.context
    assert len(prompts) == 3
    assert "Verified body" in str(prompts[-1]) and "notexample.org" not in str(prompts[-1])
