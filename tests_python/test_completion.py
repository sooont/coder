import json
from dataclasses import replace

import pytest

from coder import chat, model
from coder.completion import local_hint, normalize_scratch
from coder.editing import Selection, parse_advice, structured_tip


@pytest.mark.parametrize(
    "text,correct",
    [
        ("print（ab)", "print(ab)"),
        ("print（ab", "print(ab)"),
        ("print（'（你好，世界）'）", "print('（你好，世界）')"),
        ('print("a，b"）', 'print("a，b")'),
        ("items＝[a，b]", "items=[a,b]"),
        ("    return sum（values）", "    return sum(values)"),
    ],
)
def test_offline_punctuation(text, correct):
    hint = local_hint(text, 7)
    assert hint.before == text and hint.after == correct and hint.first == hint.last == 7


@pytest.mark.parametrize(
    "text",
    [
        "print(ab)",
        "print(ab]",
        "print（a b)",
        "print('ab",
        "print（x)  # 中文，注释",
        "这是一个（例子）",
        "alert（x); // JS",
        "print(",
        "a = '''（x）'''",
    ],
)
def test_ambiguous_typing_is_kept(text):
    assert local_hint(text) is None


def test_one_line_can_expand_when_model_numbered_output():
    answer = "逐个检查。\n```suggestion 1-3\nfor x in scores:\n    if x % 3 == 0:\n        print(x)\n```\n空列表不会进入循环。"
    draft = "遍历 scores，能被 3 整除就打印"
    tip = parse_advice(normalize_scratch(answer, draft), draft, 1)
    assert tip.proposal.first == tip.proposal.last == 1
    assert len(tip.proposal.after.splitlines()) == 3
    assert not parse_advice(answer, draft, 1).proposal
    assert normalize_scratch(answer, draft + "\nkeep") == answer


def test_structured_output_does_not_bypass_scope():
    def make(payload):
        return structured_tip(json.dumps({"note": "核对循环", "replacement": payload}), "draft")

    assert make("print(x)").proposal
    for text in ("\n".join(["x"] * 7), "a\x00b", "```a```", "...", ""):
        assert not make(text).proposal
    assert not structured_tip('{"note": 5}', "text").proposal


def test_retry_local_bare_proposal_once(project, profile, monkeypatch):
    replies = iter(["```suggestion 2-2\n    return 0\n```", "保留：仅为输入为空时核对。"])
    monkeypatch.setattr(model, "complete", lambda *a, **k: next(replies))
    sel = Selection(project.read("src/calc.py"), 1, 2)
    advice = chat.advise(project, profile, sel, sel.text, "")
    assert advice.proposal and advice.proposal.first == 2


def test_do_not_promote_rejected_advice(project, profile, monkeypatch):
    replies = iter(["```suggestion 2-2\n    return 0\n```", "放弃：会丢失非空情况。"])
    monkeypatch.setattr(model, "complete", lambda *a, **k: next(replies))
    sel = Selection(project.read("src/calc.py"), 1, 2)
    advice = chat.advise(project, profile, sel, sel.text, "")
    assert not advice.proposal and "放弃" in advice.note


def test_structured_review_preserves_decision_and_scope(project, profile, monkeypatch):
    sel = Selection(project.read("src/calc.py"), 1, 2)
    body = {
        "decision": "edit",
        "note": "核对空列表。",
        "first": 1,
        "last": 2,
        "replacement": "def average(values):\n    return sum(values)/len(values) if values else 0",
    }
    calls = []

    def reply(p, messages, mode, *, cancel, schema):
        calls.append(messages)
        assert schema["properties"]["decision"]["enum"] == ["keep", "ask", "edit"]
        assert "untouched" not in messages[1]["content"]
        return json.dumps(body)

    monkeypatch.setattr(model, "complete", reply)
    profile = replace(profile, structured=True)
    answer = chat.advise(project, profile, sel, sel.text, "空列表要返回零")
    assert answer.proposal.span == "L2"
    assert answer.proposal.apply(sel.text, 1) == body["replacement"]
    assert len(calls) == 1
    assert project.read(sel.source.rel).version == sel.source.version


@pytest.mark.parametrize(
    "fields",
    [
        {"decision": "keep"},
        {"decision": "ask"},
        {"decision": "other"},
        {"note": ""},
        {"first": True},
        {"first": 0},
        {"last": 2},
        {"last": "1"},
        {"replacement": "pass\n" * 7},
        {"replacement": "x\u202ey"},
        {"replacement": "```python\nx\n```"},
        {"extra": "second edit"},
    ],
)
def test_structured_review_refuses_invalid_or_unneeded_replacements(fields):
    body = {"decision": "edit", "note": "核对。", "first": 1, "last": 1, "replacement": "new"}
    assert structured_tip(json.dumps(body | fields), "original", 1).proposal is None


def test_structured_scratch_never_infers_a_multiline_target():
    body = json.dumps({"note": "保留", "replacement": "new"})
    assert not structured_tip(body, "line one\nline two").proposal
    assert not structured_tip(body, "original", 1).proposal


@pytest.mark.parametrize("content", ["空列表应该返回什么？", "", "return None"])
def test_misplaced_question_is_never_an_edit(content):
    reply = {"decision": "ask", "note": "", "first": 0, "last": 0, "replacement": content}
    answer = structured_tip(json.dumps(reply), "draft", 1)
    assert answer.needs_input and answer.note.endswith("？") and not answer.proposal
    if content.endswith("？"):
        assert answer.note == content
