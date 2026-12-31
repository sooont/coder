import pytest

from coder.config import CoderError
from coder.editing import Preview, Selection, advice_messages, parse_advice, undo_write
from coder.workspace import Local, Source


def test_scoped_save_and_recovery(project):
    path = project.root / "src/calc.py"
    initial = b"\xef\xbb\xbfhead\r\nx\ny\rz\r\nend"
    path.write_bytes(initial)
    before = project.read("src/calc.py")
    sel = Selection(before, 2, 4)
    assert sel.text == "x\ny\nz"
    preview = Preview(sel, "X\nY\nZ\nmore")
    assert "+X" in preview.diff()
    assert path.read_bytes() == initial
    current = preview.write(project)
    assert path.read_bytes() == b"\xef\xbb\xbfhead\r\nX\nY\rZ\nmore\r\nend"
    undo_write(project, current, before)
    assert path.read_bytes() == initial
    assert not list(path.parent.glob(".coder-*.tmp"))


def test_conflict_preserves_external_change(project):
    path = project.root / "src/calc.py"
    before = project.read("src/calc.py")
    preview = Preview(Selection(before, 1, 2), "changed")
    preview.diff()
    path.write_bytes(b"# human\n")
    with pytest.raises(CoderError, match="已改变"):
        preview.write(project)
    assert path.read_bytes() == b"# human\n"


def test_undo_rejects_human_edits(project):
    old = project.read("src/calc.py")
    current = Preview(Selection(old, 1, 1), "def f(x):").write(project)
    project.path(old.rel).write_text("human change")
    with pytest.raises(CoderError):
        undo_write(project, current, old)
    assert project.read(old.rel).text == "human change"


def test_ref_cannot_be_reused_on_different_root(project, tmp_path):
    other = Local(tmp_path)
    s = Selection(project.read("src/calc.py"), 1, 1)
    with pytest.raises(CoderError):
        s.verify(other)


@pytest.mark.parametrize("first,last", [(0, 1), (2, 1), (1, 121), (1, 6)])
def test_bad_range(project, first, last):
    with pytest.raises(CoderError):
        Selection(project.read("src/calc.py"), first, last)


def test_valid_advice_no_command_execution():
    draft = "def run(x):\n    return x / 2"
    answer = "先检查 x 是否为空。\n```suggestion 19-19\n    return 0 if x is None else x / 2\n```"
    proposal = parse_advice(answer, draft, 18).proposal
    assert proposal.first == 19 and proposal.last == 19
    assert proposal.apply(draft, 18).startswith("def run(x):\n    return 0")
    with pytest.raises(CoderError):
        proposal.apply(draft + " ", 18)


@pytest.mark.parametrize(
    "payload",
    [
        "```suggestion 1-1\nx\n```",
        "建议\n```suggestion 0-1\nx\n```",
        "建议\n```suggestion 1-8\nx\n```",
        "建议\n```python\nx\n```",
        "建议\n```suggestion 1-1\nx\n```\n```suggestion 1-1\ny\n```",
        "建议\n```suggestion 1-1\nx\n```\nmore",
        "建议\n```suggestion 1-1\n1\n2\n3\n4\n5\n6\n7\n```",
        "建议\n```suggestion 1-1\n\u202eunsafe\n```",
        "建议\n```suggestion 1-1\n...\n```",
    ],
)
def test_unstructured_reply_never_becomes_an_edit(payload):
    assert parse_advice(payload, "before", 1).proposal is None


def test_readonly_example():
    fence = "`" * 3
    example = f"{fence}python\nprint('hello')\n{fence}"
    result = parse_advice(example, "before", 1)
    assert result.proposal is None
    assert result.note == example


def test_advice_only_receives_draft_and_question(project):
    sel = Selection(project.read("src/calc.py"), 2, 2)
    prompt = advice_messages(sel, "    return 0", "空列表？")
    assert "2 |     return 0" in prompt[-1]["content"]
    assert "untouched" not in str(prompt)
    assert str(project.root) not in str(prompt)


def test_empty_final_line():
    sel = Selection(Source("a.py", "head\r\n", "fixture"), 2, 2)
    assert sel.replaced("tail") == "head\r\ntail"


def test_explanation_after_single_proposal():
    answer = "```suggestion 5-5\n    return 0\n```\n\n先检查空列表。"
    tip = parse_advice(answer, "def f():\n    pass", 4)
    assert tip.note == "先检查空列表。"
    assert tip.proposal.apply("def f():\n    pass", 4) == "def f():\n    return 0"


@pytest.mark.parametrize(
    "body,span",
    [
        ("start\nnew\nend", "L9"),
        ("start\nnew\nextra\nend", "L9"),
        ("start\nend", "L9–10"),
        ("start\nold\nextra\nend", "L10"),
    ],
)
def test_proposal_skips_unchanged_context(body, span):
    source = "start\nold\nend"
    tip = parse_advice(f"核对边界。\n```suggestion 8-10\n{body}\n```", source, 8)
    assert tip.proposal.span == span
    assert tip.proposal.apply(source, 8) == body


def test_correct_draft_has_no_edit():
    assert parse_advice("语义清楚，保留即可。", "return 0", 1).proposal is None
    assert parse_advice("已经一致\n```suggestion 1-1\nreturn 0\n```", "return 0", 1).proposal is None
