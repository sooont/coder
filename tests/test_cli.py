import json

from coder import cli


def test_local_completion_without_profile(project, capsys, monkeypatch):
    def offline():
        raise AssertionError("Simple punctuation does not need a model.")

    monkeypatch.setattr(cli, "connection", offline)
    assert cli.main(["complete", "print（ab)", "-p", str(project.root)]) == 0
    out = capsys.readouterr().out
    assert "L1" in out and out.endswith("print(ab)\n")


def test_cli_suggest_shows_only_changed_lines(project, profile, capsys, monkeypatch):
    path = project.path("src/calc.py")
    initial = path.read_bytes()

    def reply(profile, messages, *args, **kwargs):
        assert "空输入" in messages[-1]["content"]
        return (
            "核对空输入。\n```suggestion 1-2\ndef average(values):\n"
            "    return sum(values)/len(values) if values else None\n```"
        )

    monkeypatch.setattr(cli.chat.model, "complete", reply)
    assert cli.main(["suggest", "src/calc.py:1-2", "空输入", "-p", str(project.root)]) == 0
    out = capsys.readouterr().out
    assert "L2 建议" in out and "def average" not in out
    assert path.read_bytes() == initial


def test_cli_focus_works_offline(project, capsys):
    assert cli.main(["focus", "-p", str(project.root), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["definitions"] == 1
    assert [b["percent"] for b in report["budgets"]] == [0.1, 1]
    assert all(b["used"] == 0 and b["share"] is None for b in report["budgets"])
