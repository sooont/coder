import io
import sys

import pytest

from coder import __version__, chat, cli, repository, updates
from coder.config import CoderError
from coder.console import Conversation, mentions
from coder.history import Turn
from coder.terminal import candidates, clean


@pytest.fixture
def session(project, profile):
    return Conversation(cli.parser().parse_args(["chat"]), project, profile)


def test_shortcuts_and_root_help(monkeypatch, capsys):
    for option, expected in [("--help", "exec"), ("-V", __version__)]:
        with pytest.raises(SystemExit) as exc:
            cli.main([option])
        assert exc.value.code == 0 and expected in capsys.readouterr().out
    commands = []
    monkeypatch.setattr(cli, "run", commands.append)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    for argv in [[], ["第一句话"], ["-C", "here", "--repo"], ["resume", "--last"]]:
        assert cli.main(argv) == 0
    assert [a.command for a in commands] == ["chat", "chat", "chat", "resume"]
    assert commands[1].question == ["第一句话"]
    assert commands[2].project == "here" and commands[2].repo
    assert commands[3].latest


@pytest.mark.parametrize("argv", [["exec", "-"], ["exec"]])
def test_pipe_reads_stdin_offline_and_prints_only_answer(project, argv, monkeypatch, capsys):
    monkeypatch.chdir(project.root)
    monkeypatch.setattr(sys, "stdin", io.StringIO("print（ab)\n"))
    assert cli.main(argv) == 0
    assert capsys.readouterr().out == "print(ab)\n"


def test_exec_does_not_prompt_for_changes(project, profile, monkeypatch, capsys):
    def fake(_project, _p, question, _context, _history, _mode, *, on_chunk, confirm, **opts):
        assert question == "first\n    second"
        assert not confirm(None)
        on_chunk("precise")
        return Turn(question, "precise", "")

    monkeypatch.setattr(chat, "ask", fake)
    monkeypatch.setattr(sys, "stdin", io.StringIO("first\n    second\n"))
    assert cli.main(["exec", "--full", "-C", str(project.root), "-"]) == 0
    output = capsys.readouterr()
    assert output.out == "precise\n" and "会话" in output.err


def test_offline_repo_count(project, capsys):
    assert cli.main(["exec", "--repo", "-C", str(project.root), "有多少个 Python 文件？"]) == 0
    assert "Python" in capsys.readouterr().out


def test_completions_are_lazy_and_use_project_paths(session):
    def never():
        pytest.fail("completion should not scan files")

    p = session.project
    assert list(candidates("alice@sample", p, never)) == []
    assert next(candidates("/res", p, never))[:2] == ("/resume", 4)
    (p.root / "file here.py").write_bytes(b"abc")
    assert next(candidates("看@here", p, session.ui.files))[0] == '"file here.py"'
    assert next(candidates("@CALC", p, session.ui.files))[:2] == ("src/calc.py", 4)
    assert ".env" not in session.ui.files()
    assert clean("a\x1b]52;bad\x07\u202eb\n") == "a]52;badb\n"


def test_verify_all_explicit_refs_before_send(project):
    name = project.root / "two words.py"
    name.write_bytes(b"second\nhidden")
    question = '看@src/calc.py:1，再看 @"two words.py":1 @src/calc.py:1'
    context = mentions(project, question)
    assert len(context.extra) == 1
    assert "average" in context.content and "second" in context.content
    assert "untouched" not in context.content and "hidden" not in context.content
    context.verify(project)
    name.write_bytes(b"changed")
    with pytest.raises(CoderError, match="变化"):
        context.verify(project)


def test_mention_boundaries(project):
    assert mentions(project, "no@host.com @staticmethod") is None
    assert mentions(project, "不要读 @src/calc.py") is None
    for query in ("@../README.md", "@.env", "@src/calc.py:0", "@src/calc.py:1-99"):
        with pytest.raises(CoderError):
            mentions(project, query)


def test_permissions_and_no_read_precede_implicit_references(session, monkeypatch):
    seen = []

    def ask(_p, _m, q, context, *_args, **kwargs):
        seen.append(context)
        return Turn(q, "ok", context.label)

    monkeypatch.setattr(chat, "ask", ask)
    session.command("/permissions full")
    session.ask("查看")
    assert seen[-1].repository and seen[-1].full
    session.command("/permissions repo")
    session.ask("查看")
    assert seen[-1].repository and not seen[-1].full
    assert not repository.enabled(session.project, session.profile)
    session.command("/permissions plain")
    session.ask("看 @src/calc.py")
    assert not seen[-1].label
    session.command("/ref @src/calc.py:2")
    session.ask("不要读，直接算 3 + 7")
    assert not seen[-1].label
    session.ask("读这一行")
    assert seen[-1].label == "src/calc.py:2-2"


def test_review_refine_decline_undo_then_apply(session, monkeypatch):
    file = session.project.root / "src/calc.py"
    before = file.read_bytes()
    session.command("/edit @src/calc.py:1-2 把 values 改成 xs")
    assert "average(xs)" in session.pending.draft
    session.ask("还是叫 items", interactive=True)
    assert "average(items)" in session.pending.draft
    monkeypatch.setattr(session.ui, "confirm", lambda _: False)
    session.command("/apply")
    assert file.read_bytes() == before and session.pending
    assert session.command("/exit")
    with pytest.raises(CoderError):
        session.command("/new")
    session.command("/undo")
    assert "average(xs)" in session.pending.draft
    monkeypatch.setattr(session.ui, "confirm", lambda _: True)
    session.command("/apply")
    assert not session.pending
    assert file.read_bytes() == before.replace(b"values", b"xs")


def test_cannot_apply_a_stale_draft(session, monkeypatch):
    file = session.project.root / "src/calc.py"
    session.command("/edit src/calc.py:1-2 把 values 改成 data")
    file.write_bytes(b"human edit\n")
    monkeypatch.setattr(session.ui, "confirm", lambda _: True)
    with pytest.raises(CoderError):
        session.apply()
    session.command("/discard")
    assert not session.pending and file.read_bytes() == b"human edit\n"


def test_ordinary_mention_can_start_an_edit_without_slash_syntax(session):
    question = "把 @src/calc.py:1-2 里的 values 改成 items"
    session.ask(question, interactive=True)
    assert "average(items)" in session.pending.draft
    session.ask("还是叫 data", interactive=True)
    turns = session.history.load(session.project.origin, session.binding, session.session)
    assert turns[0].question == question
    assert "average(data)" in session.pending.draft
    assert "average(values)" in session.project.read("src/calc.py").text


@pytest.mark.parametrize("command", ["exec", "ask"])
def test_one_shot_rename_has_no_unusable_apply_prompt(project, profile, command, capsys):
    args = cli.parser().parse_args([command, "把 @src/calc.py:1-2 里的 values 改成 xs"])
    once = Conversation(args, project, profile)
    once.ui.interactive = True
    once.run()
    output = capsys.readouterr()
    assert output.out.startswith("--- a/src/calc.py\n+++ b/src/calc.py\n")
    assert "+def average(xs)" in output.out and "/apply" not in output.out + output.err
    assert not once.pending and "average(values)" in project.read("src/calc.py").text


def test_explicit_reference_survives_resume_at_startup(session, monkeypatch):
    session.ask("print（ab)")
    args = cli.parser().parse_args(["resume", "--last", "--ref", "src/calc.py:2"])
    restored = Conversation(args, session.project, session.profile)
    seen = []

    def ask(_project, _profile, q, context, history, *args, **kwargs):
        seen.append((context.label, history[-1].answer))
        return Turn(q, "ok", context.label)

    monkeypatch.setattr(chat, "ask", ask)
    monkeypatch.setattr(sys, "stdin", io.StringIO("读这一行\n不用读了\n/exit\n"))
    restored.run()
    assert seen == [("src/calc.py:2-2", "print(ab)"), ("", "ok")]


def test_new_resume_last_and_reject_different_project(session, profile, tmp_path):
    session.ask("print（ab)")
    target = session.session
    session.command("/new")
    assert not session.session
    session.command("/resume last")
    assert session.session == target
    session.command("/new")
    session.command("/resume 1")
    assert session.session == target
    with pytest.raises(CoderError):
        session.history.load("another project", profile.binding, target)


def test_piped_session_never_writes(project, monkeypatch, capsys):
    file = project.root / "src/calc.py"
    before = file.read_bytes()
    pipe = "/edit src/calc.py:1-2 把 values 改成 data\n/apply\n/discard\n/exit\n"
    monkeypatch.setattr(sys, "stdin", io.StringIO(pipe))
    assert cli.main(["chat", "-p", str(project.root)]) == 0
    assert file.read_bytes() == before and "未写入" in capsys.readouterr().err


def test_in_session_update_requires_confirmation_and_no_draft(session, monkeypatch):
    monkeypatch.setattr(updates, "check", lambda: updates.Release("99.1.0", "notes"))
    monkeypatch.setattr(updates, "download", lambda *_: pytest.fail("unexpected download"))
    monkeypatch.setattr(session.ui, "confirm", lambda _: False)
    assert session.command("/update")
    session.command("/edit src/calc.py:1-2 把 values 改成 data")
    with pytest.raises(CoderError):
        session.command("/update")
