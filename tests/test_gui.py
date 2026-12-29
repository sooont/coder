import threading

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractButton, QDialog, QPlainTextEdit

from coder import chat, updates
from coder.editing import Advice, Proposal, Selection
from coder.gui.editor import Code, Composer
from coder.gui.jobs import Jobs
from coder.gui.style import setup
from coder.gui.window import Window
from coder.history import Turn
from coder.remote import Remote, Site
from coder.workspace import Entry, Page, Source

K = Qt.Key
M = Qt.KeyboardModifier


@pytest.fixture
def window(qtbot, qapp, project, profile):
    setup(qapp)
    w = Window(project)
    w.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    qtbot.addWidget(w)
    w.show()
    qtbot.waitUntil(lambda: w.explorer.page is not None, timeout=5000)
    return w


def make_draft(window):
    sel = Selection(window.project.read("src/calc.py"), 1, 2)
    window.explorer.display(sel.source, 1, 2)
    window.open_draft(sel)
    assert window.draft.editor is window.input
    assert len([w for w in window.findChildren(QPlainTextEdit) if not w.isReadOnly()]) == 1
    assert not any(d.isVisible() for d in window.findChildren(QDialog))
    return window.draft


def update_action(window, title):
    return next(
        b
        for b in window.notice_bar.findChildren(QAbstractButton)
        if b.isVisible() and b.text() == title
    )


@pytest.fixture
def update_offer(window, monkeypatch, qtbot):
    release = updates.Release("99.1.0", "release notes", "Coder-Windows-x64-Setup.exe", 1024)
    monkeypatch.setattr(updates, "check", lambda _stop: release)
    window.check_updates()
    qtbot.waitUntil(lambda: "update" not in window.jobs.current)
    return release


def test_update_offer_can_be_dismissed_in_composer(window, update_offer, monkeypatch):
    monkeypatch.setattr(updates, "download", lambda *_: pytest.fail("unexpected download"))
    update_action(window, "稍后").click()
    assert not window.notice_bar.isVisible()
    assert not any(d.isVisible() for d in window.findChildren(QDialog))


def test_update_rejects_unsent_text(window, update_offer, monkeypatch, qtbot):
    window.fill("do not lose this")
    window.check_updates()
    qtbot.waitUntil(lambda: "update" not in window.jobs.current)
    monkeypatch.setattr(updates, "download", lambda *_: pytest.fail("unexpected download"))
    update_action(window, "更新并重启").click()
    assert window.input.raw() == "do not lose this" and "update" not in window.jobs.current


@pytest.mark.parametrize("result", ["install", "cancel", "typing"])
def test_update_rechecks_busy_state_at_handoff(window, qtbot, monkeypatch, update_offer, result):
    started, finish, done = threading.Event(), threading.Event(), threading.Event()
    calls = []

    def download(release, stop, progress):
        started.set()
        progress(25)
        finish.wait(3)
        done.set()
        return "checked"

    def install(release, path, *, reopen):
        calls.append((release, path, reopen))

    monkeypatch.setattr(updates, "download", download)
    monkeypatch.setattr(updates, "install", install)
    update_action(window, "更新并重启").click()
    qtbot.waitUntil(started.is_set)
    qtbot.waitUntil(
        lambda: any(
            b.isVisible() and b.text() == "取消下载"
            for b in window.notice_bar.findChildren(QAbstractButton)
        )
    )
    if result == "cancel":
        update_action(window, "取消下载").click()
    if result == "typing":
        window.fill("new message")
        assert update_action(window, "取消下载").isVisible()
    finish.set()
    qtbot.waitUntil(lambda: done.is_set() and "update" not in window.jobs.current)
    if result == "install":
        assert calls == [(update_offer, "checked", True)]
        assert not window.isVisible()
    else:
        assert calls == [] and window.isVisible()
        if result == "typing":
            assert window.input.raw() == "new message"


def offer(draft):
    old = draft.editor.raw().split("\n")[-1]
    draft.snapshot = draft.editor.raw()
    draft.offer(Proposal(2, 2, old, "    return 0 if not values else sum(values)/len(values)"))


def test_navigation_no_model_call(window, qtbot):
    window.fill("打开 src/calc.py:2")
    window.submit()
    qtbot.waitUntil(lambda: window.explorer.source is not None)
    assert window.explorer.source.rel == "src/calc.py"
    assert window.explorer.code.selected() == (2, 2)
    assert window.explorer.tree.currentItem().text(0) == "calc.py"
    assert window.explorer.nodes["src"].isExpanded()
    assert not window.busy and not window.turns
    window.explorer.attach()
    assert window.context().label == "src/calc.py:2-2"
    window.exclude()
    assert not window.context().content


def test_blank_composer_accepts_prose_code_and_corrections(window, qtbot, monkeypatch):
    sent = []

    def answer(_project, _profile, text, context, history, *args, **kwargs):
        sent.append((text, len(history)))
        return Turn(text, "OK", context.label)

    monkeypatch.setattr(chat, "ask", answer)
    assert not window.input.raw() and not window.draft.active
    assert not window.explorer.isVisible()
    assert [w for w in window.findChildren(QPlainTextEdit) if not w.isReadOnly()] == [window.input]
    names = {w.text() for w in window.findChildren(QAbstractButton) if w.isVisible()}
    assert not names.intersection({"我来写", "讨论", "助手", "打磨代码", "了解项目", "读文档"})
    messages = [
        "输出三行文本",
        "如果今天下雨就明天再说",
        "for x in xs:\n    print(x)\n这段先别动",
        "xs.append(y)\n解释一下这里的引用",
        "算了，上句翻译成英文",
    ]
    for text in messages:
        window.input.insertPlainText(text)
        qtbot.keyClick(window.input, K.Key_Return)
        qtbot.waitUntil(lambda: not window.busy)
        assert not window.input.raw() and not window.draft.active
    assert sent == [(text, i) for i, text in enumerate(messages)]


def test_plain_enter_repairs_typo_without_stealing_next_message(window, qtbot):
    window.input.insertPlainText("print（ab)")
    assert not window.draft.actions.isVisible()
    qtbot.keyClick(window.input, K.Key_Return)
    assert "print(ab)" in window.transcript.messages[-1][1]
    assert not window.input.raw() and not window.draft.active


def test_draft_can_change_subject_and_use_workspace_without_replacing_next_input(
    window, qtbot, monkeypatch
):
    import json
    from dataclasses import replace

    from coder.editing import REVIEW_SCHEMA

    gate = threading.Event()
    calls = []
    window.profile = replace(window.profile, structured=True)
    window.use_full()
    window.input.insertPlainText("把 src/calc.py 里的 values 改成 samples")
    qtbot.keyClick(window.input, K.Key_Return)
    qtbot.waitUntil(lambda: window.input.parked is not None)
    original = window.input.draft_text()
    count = len(window.transcript.messages)
    question = "查一下谁调用这个函数"

    def decide(_p, messages, mode, *, cancel, schema):
        assert "tools" in schema["properties"]["decision"]["enum"]
        assert "tools" not in REVIEW_SCHEMA["properties"]["decision"]["enum"]
        assert messages[-1]["content"].endswith(question)
        gate.wait(2)
        return json.dumps({"decision": "tools", "note": "", "first": 0, "last": 0, "replacement": ""})

    def lookup(p, profile, text, context, turns, *args, **kwargs):
        calls.append((text, context.focus, context.full))
        return Turn(text, "没有找到调用点。", "仓库只读")

    monkeypatch.setattr(chat.model, "complete", decide)
    monkeypatch.setattr(chat, "ask", lookup)
    window.input.insertPlainText(question)
    qtbot.keyClick(window.input, K.Key_Return)
    window.input.insertPlainText("这句还没发")
    gate.set()
    qtbot.waitUntil(lambda: not window.busy)
    assert calls == [(question, ("src/calc.py", 1), True)]
    assert len(window.transcript.messages) == count + 2
    assert window.transcript.messages[-1][1] == "没有找到调用点。"
    assert window.input.raw() == "这句还没发" and window.input.draft_text() == original
    window.draft.leave(clear=True)


def test_direct_file_edit_from_empty_composer_then_tool_and_undo(window, project, qtbot):
    window.use_full()
    before = project.read("src/calc.py")
    for message, new in [
        ("把 src/calc.py 里的 values 改成 xs", "xs"),
        ("这个项目里有多少个 Python 源文件", "xs"),
        ("算了，叫 nums", "nums"),
        ("23 * 19", "nums"),
    ]:
        window.input.insertPlainText(message)
        qtbot.keyClick(window.input, K.Key_Return)
        qtbot.waitUntil(lambda: not window.busy)
        assert window.input.parked and not window.input.raw()
        assert window.input.draft_text().startswith(f"def average({new}):")
        assert not window.draft.proposal and project.read(before.rel) == before
        if "Python" in message:
            assert "本机统计" in window.turns[-1].context
    assert "437" in window.transcript.messages[-1][1]
    qtbot.waitUntil(lambda: window.explorer.showing_draft)
    assert window.explorer.code.toPlainText() == window.input.draft_text()
    qtbot.keyClick(window.input, K.Key_S, M.ControlModifier)
    assert window.input.parked and window.draft.previewed
    window.input.insertPlainText("等一下")
    assert not window.draft.previewed
    window.draft.write()
    assert project.read(before.rel) == before
    window.input.clear()
    qtbot.keyClick(window.input, K.Key_Z, M.ControlModifier)
    assert window.input.draft_text().startswith("def average(xs):")
    assert window.explorer.code.toPlainText() == window.input.draft_text()
    assert not window.input.raw()
    window.draft.leave(clear=True)


@pytest.mark.parametrize("next_message", ["", "我接着说"])
def test_error_restores_user_input_without_overwriting_new_text(
    window, qtbot, monkeypatch, next_message
):
    gate = threading.Event()

    def fail(*_args, **_kwargs):
        gate.wait(2)
        raise OSError("连接已断开")

    monkeypatch.setattr(chat, "advise", fail)
    d = make_draft(window)
    d.begin_reply()
    window.input.insertPlainText("刚刚那行换个写法")
    qtbot.keyClick(window.input, K.Key_Return)
    window.input.insertPlainText(next_message)
    gate.set()
    qtbot.waitUntil(lambda: not window.busy)
    assert window.input.raw() == (next_message or "刚刚那行换个写法")
    assert window.input.draft_text() == d.selection.text
    d.leave(clear=True)


def test_shortcuts_never_auto_write(qtbot, project, window):
    path = project.path("src/calc.py")
    raw = path.read_bytes()
    d = make_draft(window)
    old = d.editor.raw()
    offer(d)
    qtbot.keyClick(d.editor, K.Key_Tab)
    assert "if not values" in d.editor.raw()
    assert path.read_bytes() == raw
    qtbot.keyClick(d.editor, K.Key_Z, M.ControlModifier)
    assert d.editor.raw() == old
    offer(d)
    qtbot.keyClick(d.editor, K.Key_Escape)
    assert not d.proposal and d.editor.raw() == old
    assert path.read_bytes() == raw
    qtbot.keyClick(d.editor, K.Key_Tab)
    assert "\t" in d.editor.raw() and path.read_bytes() == raw
    d.leave(clear=True)


def test_tab_reuses_name_without_touching_file(qtbot, project, window):
    file = project.path("src/calc.py")
    old = file.read_bytes()
    window.draft.start(Selection(project.read("src/calc.py"), 2, 2))
    editor = window.input
    editor.selectAll()
    qtbot.keyClicks(editor, "    return ave")
    qtbot.keyClick(editor, K.Key_Tab)
    assert editor.raw() == "    return average"
    qtbot.keyClick(editor, K.Key_Z, M.ControlModifier)
    assert editor.raw() == "    return ave"
    assert not window.busy and not window.turns and file.read_bytes() == old
    window.draft.leave(clear=True)
    window.draft.start()
    qtbot.keyClicks(editor, "ave")
    qtbot.keyClick(editor, K.Key_Tab)
    assert editor.raw() == "ave"


def test_tab_only_completes_one_name_at_word_end(qtbot):
    editor = Composer()
    qtbot.addWidget(editor)
    editor.set_drafting(True, "path_count path_total")
    editor.insertPlainText("path_")
    qtbot.keyClick(editor, K.Key_Tab)
    assert editor.raw() == "path_"
    editor.setPlainText("# 🌱\npath_total = 1\nvalue = '🌱', path_c)")
    cursor = editor.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    cursor.movePosition(cursor.MoveOperation.Left)
    editor.setTextCursor(cursor)
    qtbot.keyClick(editor, K.Key_Tab)
    assert editor.raw().endswith("🌱', path_count)")
    qtbot.keyClick(editor, K.Key_Left)
    qtbot.keyClick(editor, K.Key_Tab)
    assert editor.raw().endswith("🌱', path_count)")


@pytest.mark.parametrize("indent", ["  ", "    ", "\t", "\t  "])
def test_draft_enter_follows_indentation(qtbot, indent):
    editor = Composer()
    qtbot.addWidget(editor)
    editor.set_drafting(True)
    line = indent + "count += 1"
    editor.insertPlainText(line)
    qtbot.keyClick(editor, K.Key_Return)
    assert editor.raw() == line + "\n" + indent
    qtbot.keyClick(editor, K.Key_Z, M.ControlModifier)
    assert editor.raw() == line
    qtbot.keyClick(editor, K.Key_Return, M.ShiftModifier)
    assert editor.raw() == line + "\n"


def test_enter_replacing_lines_keeps_the_previous_indent(qtbot):
    editor = Composer()
    qtbot.addWidget(editor)
    editor.set_drafting(True)
    text = "    first()\n    old()"
    editor.setPlainText(text)
    cursor = editor.textCursor()
    cursor.movePosition(cursor.MoveOperation.EndOfBlock)
    cursor.movePosition(cursor.MoveOperation.End, cursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    qtbot.keyClick(editor, K.Key_Return)
    assert editor.raw() == "    first()\n    "
    qtbot.keyClick(editor, K.Key_Z, M.ControlModifier)
    assert editor.raw() == text


def test_drafting_moves_lines_and_keeps_cursor_and_undo(qtbot):
    editor = Composer()
    qtbot.addWidget(editor)
    editor.set_drafting(True)
    editor.insertPlainText("🍀\n  hello()")
    qtbot.keyClick(editor, K.Key_Up, M.AltModifier)
    assert editor.raw() == "  hello()\n🍀" and editor.textCursor().atBlockEnd()
    qtbot.keyClick(editor, K.Key_Up, M.AltModifier)
    assert editor.raw() == "  hello()\n🍀"
    qtbot.keyClick(editor, K.Key_Z, M.ControlModifier)
    assert editor.raw() == "🍀\n  hello()"


def test_move_highlighted_rows_excludes_next_line_at_column_zero(qtbot):
    editor = Composer()
    qtbot.addWidget(editor)
    editor.set_drafting(True)
    editor.insertPlainText("a\nb\nc\nd\ne")
    c = editor.textCursor()
    c.setPosition(6)
    c.setPosition(2, c.MoveMode.KeepAnchor)
    editor.setTextCursor(c)
    qtbot.keyClick(editor, K.Key_Down, M.AltModifier)
    assert editor.raw() == "a\nd\nb\nc\ne"
    assert (editor.textCursor().position(), editor.textCursor().anchor()) == (4, 8)
    qtbot.keyClick(editor, K.Key_Up, M.AltModifier)
    assert editor.raw() == "a\nb\nc\nd\ne"


def test_line_move_is_inactive_in_discussion_and_parked_reply(qtbot):
    editor = Composer()
    qtbot.addWidget(editor)
    editor.insertPlainText("one\ntwo")
    qtbot.keyClick(editor, K.Key_Up, M.AltModifier)
    assert editor.raw() == "one\ntwo"
    editor.set_drafting(True)
    editor.begin_reply()
    editor.insertPlainText("why\nnow")
    qtbot.keyClick(editor, K.Key_Up, M.AltModifier)
    assert editor.raw() == "why\nnow"
    editor.end_reply()
    assert editor.raw() == "one\ntwo"


def test_repeat_local_rename_uses_unsaved_draft(window, project, qtbot):
    window.profile = None
    window.draft.start(Selection(project.read("src/calc.py"), 1, 2))
    original = window.input.raw()
    qtbot.keyClick(window.input, K.Key_E, M.ControlModifier)
    assert not window.draft.dirty
    for command, new in [
        ("把 values 改成 samples", "samples"),
        ("算了，叫 measurements", "measurements"),
    ]:
        window.input.insertPlainText(command)
        qtbot.keyClick(window.input, K.Key_Return)
        qtbot.waitUntil(lambda: not window.busy)
        assert not window.draft.proposal and not window.draft.actions.isVisible()
        assert window.input.parked and window.input.raw() == ""
        assert window.input.draft_text() == original.replace("values", new)
        assert "建议" not in window.transcript.messages[-1][1]
    qtbot.keyClick(window.input, K.Key_Z, M.ControlModifier)
    assert window.input.parked and not window.input.raw()
    assert window.input.draft_text() == original.replace("values", "samples")
    assert Selection(project.read("src/calc.py"), 1, 2).text == original


def test_offline_rename_follows_highlighted_rows_in_changed_draft(window, project, qtbot):
    window.profile = None
    sel = Selection(project.read("src/calc.py"), 1, 2)
    window.draft.start(sel)
    editor = window.input
    before = 'def f(values):\n    saved = values\n    return values, "values"'
    editor.setPlainText(before)
    cursor = editor.textCursor()
    cursor.movePosition(cursor.MoveOperation.End)
    cursor.movePosition(cursor.MoveOperation.StartOfBlock, cursor.MoveMode.KeepAnchor)
    editor.setTextCursor(cursor)
    qtbot.keyClick(window.input, K.Key_E, M.ControlModifier)
    editor.insertPlainText("把 values 改成 saved")
    qtbot.keyClick(editor, K.Key_Return)
    qtbot.waitUntil(lambda: not window.busy)
    assert "L3" in window.transcript.messages[-1][1]
    assert editor.draft_text() == before.replace("return values", "return saved")
    editor.insertPlainText("改成 original")
    qtbot.keyClick(editor, K.Key_Return)
    qtbot.waitUntil(lambda: not window.busy)
    assert editor.draft_text() == before.replace("return values", "return original")
    assert project.read(sel.source.rel).version == sel.source.version


def test_accept_invalidated_by_edit(window):
    d = make_draft(window)
    offer(d)
    d.editor.insertPlainText("# edit\n")
    before = d.editor.raw()
    d.apply()
    assert d.editor.raw() == before and not d.proposal
    d.leave(clear=True)


def test_ctrl_enter_stale_reply_cancel(qtbot, window, monkeypatch):
    gate, started = threading.Event(), threading.Event()

    def slow(*args, **kwargs):
        started.set()
        gate.wait(2)
        return Advice("stale", Proposal(1, 1, "before", "after"))

    monkeypatch.setattr(chat, "advise", slow)
    d = make_draft(window)
    qtbot.keyClick(d.editor, K.Key_Return, M.ControlModifier)
    qtbot.waitUntil(started.is_set)
    d.editor.insertPlainText("# edited\n")
    gate.set()
    qtbot.wait(70)
    assert not d.proposal and not d.editor.offer and not window.busy
    assert "stale" not in window.transcript.messages[-1][1]
    d.leave(clear=True)


def test_ctrl_s_inline_confirmation(qtbot, project, window):
    path = project.path("src/calc.py")
    old = path.read_bytes()
    d = make_draft(window)
    cursor = d.editor.textCursor()
    cursor.setPosition(0)
    d.editor.setTextCursor(cursor)
    d.editor.insertPlainText("# local\n")
    qtbot.keyClick(d.editor, K.Key_S, M.ControlModifier)
    assert d.previewed and "+# local" in window.transcript.messages[-1][1]
    assert d.confirm.isVisible() and old == path.read_bytes()
    d.editor.insertPlainText("# edited again\n")
    d.write()
    assert old == path.read_bytes() and not d.previewed
    d.preview()
    qtbot.mouseClick(d.confirm, Qt.MouseButton.LeftButton)
    assert path.read_bytes().startswith(b"# local\r\n")
    assert path.read_bytes().endswith(b"# untouched\r\n")
    assert not d.active


def test_remote_cannot_preview_write(qtbot, window, monkeypatch):
    p = Remote(Site("lab", "demo", root="sample", drafts=True))
    monkeypatch.setattr(p, "tree", lambda: Page(()))
    window.set_project(p)
    sel = Selection(Source("demo.py", "hello", p.origin), 1, 1)
    window.open_draft(sel)
    assert window.draft.save.isHidden()
    window.draft.preview()
    assert not window.draft.previewed
    window.draft.leave(clear=True)


def test_example_without_file_or_network(window, qtbot):
    window.fill("print（ab)")
    assert window.draft.proposal.after == "print(ab)"
    qtbot.keyClick(window.input, K.Key_Tab)
    assert window.input.raw() == "print(ab)" and not window.busy
    qtbot.keyClick(window.input, K.Key_Z, M.ControlModifier)
    assert window.input.raw() == "print（ab)"
    qtbot.keyClick(window.input, K.Key_Escape)
    assert not window.draft.proposal
    assert not window.turns


def test_input_selection_scope(window, qtbot, monkeypatch):
    from PySide6.QtGui import QTextCursor

    old = "# human\n遍历每个数\n# keep"
    window.fill(old)
    cursor = window.input.textCursor()
    cursor.setPosition(len("# human\n"))
    cursor.setPosition(len("# human\n遍历每个数"), QTextCursor.MoveMode.KeepAnchor)
    window.input.setTextCursor(cursor)
    prompts = []

    def reply(p, messages, *a, **k):
        prompts.append(messages[-1]["content"])
        return "逐个访问\n```suggestion 1-1\nfor x in numbers:\n    print(x)\n```"

    monkeypatch.setattr(chat.model, "complete", reply)
    qtbot.keyClick(window.input, K.Key_Return, M.ControlModifier)
    qtbot.waitUntil(lambda: not window.busy)
    assert "# human" not in prompts[0] and "# keep" not in prompts[0]
    assert not window.draft.history
    assert not window.draft.proposal
    assert window.input.raw() == "# human\nfor x in numbers:\n    print(x)\n# keep"
    qtbot.keyClick(window.input, K.Key_Z, M.ControlModifier)
    assert window.input.raw() == old


def test_review_excludes_unsent_chat(window, qtbot, monkeypatch):
    window.fill("private unsent thought")
    d = make_draft(window)
    prompts = []

    def reply(profile, messages, *args, **kwargs):
        prompts.append(messages[-1]["content"])
        return "请先确认空输入的约定。"

    monkeypatch.setattr(chat.model, "complete", reply)
    d.request()
    qtbot.waitUntil(lambda: not window.busy)
    assert "private unsent thought" not in prompts[0]
    assert "def average" in prompts[0]
    window.attach_btn.click()
    d.request()
    qtbot.waitUntil(lambda: not window.busy)
    assert "private unsent thought" in prompts[1]
    window.attach_btn.click()
    assert not d.question
    d.leave()
    assert window.input.raw() == "private unsent thought"


def test_answer_in_same_composer_preserves_code_and_undo(window, project, qtbot, monkeypatch):
    review = []

    def assess(p, profile, sel, text, question, *args, **kwargs):
        review.append((text, question))
        if not question:
            return Advice("空列表时该返回什么？", needs_input=True)
        return Advice("已确认空输入。", Proposal(2, 2, text.splitlines()[1], "    return 0"))

    monkeypatch.setattr(chat, "advise", assess)
    d = make_draft(window)
    editor = d.editor
    original = editor.raw()
    editor.insertPlainText("  # human")
    authored = editor.raw()
    d.request()
    qtbot.waitUntil(lambda: not window.busy)
    assert d.followup == "空列表时该返回什么？" and not d.proposal
    assert editor.parked and editor.raw() == "" and d.dirty
    assert len([e for e in window.findChildren(QPlainTextEdit) if not e.isReadOnly()]) == 1
    editor.insertPlainText("空列表返回零")
    qtbot.keyClick(editor, K.Key_S, M.ControlModifier)
    assert not d.previewed and not d.save.isVisible()
    qtbot.keyClick(editor, K.Key_Return)
    qtbot.waitUntil(lambda: not window.busy)
    assert editor.parked and not editor.raw() and editor.draft_text().endswith("    return 0")
    assert review == [(authored, ""), (authored, "空列表时该返回什么？\n空列表返回零")]
    assert window.transcript.messages[-2][1] == "空列表返回零"
    assert not d.proposal
    qtbot.keyClick(editor, K.Key_E, M.ControlModifier)
    assert editor.raw().endswith("    return 0")
    assert not window.explorer.showing_draft
    editor.undo()
    assert editor.raw() == authored
    editor.undo()
    assert editor.raw() == original
    assert Selection(project.read("src/calc.py"), 1, 2).text == original
    d.leave(clear=True)


def test_new_chat_can_keep_unsaved_code_without_carrying_old_commands(window, qtbot):
    d = make_draft(window)
    original = d.selection.source
    d.begin_reply()
    window.input.insertPlainText("把 values 改成 nums")
    qtbot.keyClick(window.input, K.Key_Return)
    qtbot.waitUntil(lambda: not window.busy)
    before = window.input.draft_text()
    assert d.renamed == "nums" and window.explorer.showing_draft
    window.new_chat()
    keep = next(
        b for b in window.notice_bar.findChildren(QAbstractButton) if b.text() == "保留内容并新建"
    )
    keep.click()
    assert not d.history and not d.renamed and not window.turns
    assert not window.notice_bar.isVisible()
    assert window.input.parked and not window.input.raw() and window.input.draft_text() == before
    d.leave(clear=True)
    assert not window.explorer.showing_draft
    assert window.explorer.code.toPlainText() == "\n".join(original.lines)
    assert window.project.read(original.rel) == original


def test_change_an_explicit_instruction_in_the_same_draft(window, project, qtbot, monkeypatch):
    seen = []

    def assess(p, profile, sel, text, question, *args, **kwargs):
        seen.append(question)
        value = "None" if "None" in question else "0"
        return Advice("按约定处理。", Proposal(2, 2, text.splitlines()[1], f"    return {value}"))

    monkeypatch.setattr(chat, "advise", assess)
    window.fill("空列表返回零")
    d = make_draft(window)
    original = d.editor.raw()
    window.attach_btn.click()
    d.request()
    qtbot.waitUntil(lambda: not window.busy)
    assert not d.proposal and d.editor.raw().endswith("0")
    qtbot.keyClick(window.input, K.Key_E, M.ControlModifier)
    assert d.editor.parked and not d.proposal
    d.editor.insertPlainText("改成返回 None")
    qtbot.keyClick(d.editor, K.Key_Return)
    qtbot.waitUntil(lambda: not window.busy)
    assert seen == ["空列表返回零", "改成返回 None"]
    assert d.editor.draft_text() == original.split("\n")[0] + "\n    return None"
    assert project.read("src/calc.py").version == d.selection.source.version
    d.leave(clear=True)


def test_cancel_explanation_restores_selection_and_prevents_switch(window, qtbot, tmp_path):
    d = make_draft(window)
    editor = d.editor
    original = editor.raw()
    editor.selectAll()
    qtbot.keyClick(window.input, K.Key_E, M.ControlModifier)
    editor.insertPlainText("还没有发出的想法")
    window.open_local(tmp_path)
    assert editor.parked and window.project.root != tmp_path
    assert not window.busy
    qtbot.keyClick(editor, K.Key_Escape)
    assert editor.raw() == "还没有发出的想法" and editor.parked
    editor.clear()
    qtbot.keyClick(editor, K.Key_E, M.ControlModifier)
    assert editor.raw() == original and editor.textCursor().hasSelection()
    assert not d.question and not editor.parked and not d.dirty


def test_inert_chat_and_shared_history(window, qtbot, monkeypatch):
    captured = []

    def reply(profile, messages, mode, add, cancel):
        captured.extend(messages)
        add("结论")
        return "结论\n\n```sh\nwrite hello\n```\n\n![x](file:///private)"

    monkeypatch.setattr(chat.model, "complete", reply)
    window.fill("这个代码库是做什么的")
    qtbot.keyClick(window.input, K.Key_Return)
    qtbot.waitUntil(lambda: bool(window.turns))
    assert "README.md" in captured[-1]["content"]
    assert "Small benchmark" not in captured[-1]["content"]
    assert window.session and window.sessions.count() == 1
    session = window.session
    window.new_chat()
    assert not window.turns
    window.load_session(session)
    assert len(window.turns) == 1
    assert not (window.project.root / "hello").exists()


def test_input_preedit_and_newline(window, qtbot):
    window.fill("first")
    qtbot.keyClick(window.input, K.Key_Return, M.ShiftModifier)
    assert window.input.toPlainText() == "first\n" and not window.busy
    window.input.preedit = True
    qtbot.keyClick(window.input, K.Key_Return)
    assert not window.busy


def test_stale_job_is_ignored(window, qtbot):
    seen = []
    jobs = Jobs(window)
    gate = threading.Event()

    def original(*_):
        gate.wait(2)
        return "stale"

    jobs.start("open", original, seen.append, seen.append)
    jobs.start("open", lambda *_: "new", seen.append, seen.append)
    gate.set()
    qtbot.waitUntil(lambda: bool(seen))
    qtbot.wait(40)
    assert seen == ["new"]


def test_remote_automatic_names_only_and_cancel(window, qtbot, monkeypatch):
    p = Remote(Site("test", "fixture", root="bench", outline=("bench",)))
    monkeypatch.setattr(p, "tree", lambda: Page((Entry("run.py", False), Entry("output.log", False))))
    captured = []

    def ask(project, profile, q, c, turns, mode, emit, cancel, **options):
        assert not c.repository
        captured.append(c.content)
        cancel.wait(1)
        return Turn(q, "stale", "")

    monkeypatch.setattr(chat, "ask", ask)
    window.set_project(p)
    window.fill("这个代码库是讲什么的")
    window.submit()
    qtbot.waitUntil(lambda: bool(captured))
    assert "run.py" in captured[0] and "output.log" not in captured[0]
    window.stop()
    assert not window.busy and window.input.toPlainText() == "这个代码库是讲什么的"
    assert not window.turns
    assert not window.explorer.write_btn.isVisible()


def test_source_question_locally_resolved(window, project):
    window.path_source = project.root
    window.fill("coder的代码存在哪里")
    window.submit()
    assert not window.busy and not window.notice_bar.isHidden()


def test_code_gutter_handles_non_bmp_characters(qtbot):
    preview = Code()
    qtbot.addWidget(preview)
    original = "🍀\n第二行\nthird"
    preview.load(original, "fn.py", 4)
    assert preview.select(4, 5) and preview.selected() == (4, 5)
    qtbot.keyClick(preview, K.Key_Delete)
    assert preview.isReadOnly() and preview.toPlainText() == original
    chat_input = Composer()
    qtbot.addWidget(chat_input)
    chat_input.setPlainText(original)
    chat_input.apply(Proposal(5, 5, "第二行", "中"), 4)
    assert chat_input.raw() == "🍀\n中\nthird"


def test_choose_remote_inside_file_panel(window, qtbot, monkeypatch):
    site = Site("二号机", "test", choose=True)
    window.available = [site]
    monkeypatch.setattr(Site, "projects", lambda self: ["project-a", "project-b"])
    monkeypatch.setattr(Remote, "tree", lambda self: Page(()))
    window.fill("打开二号机我们来改一个代码")
    window.submit()
    qtbot.waitUntil(lambda: window.explorer.results.count() == 2)
    window.explorer.pick_result(window.explorer.results.item(1))
    assert window.project.name == "project-b" and window.input.raw() == "我们来改一个代码"
    assert not window.busy and not window.explorer.choosing
    assert not window.findChildren(QDialog)


def test_model_settings_are_inline(window):
    window.fill("scratch")
    window.configure_dialog()
    assert window.settings_form.isVisible()
    assert window.settings_form.base.text() == window.profile.base
    window.escape()
    assert window.settings_form is None and window.input.raw() == "scratch"


def test_guard_prompt_does_not_send_or_consume_input(window):
    source = window.project.read("src/calc.py")
    window.explorer.display(source, 1, 1)
    window.fill("上层接口已依赖这个函数名")
    window.guard_selection()
    assert not window.busy and not window.turns
    assert window.input.raw() == "上层接口已依赖这个函数名"
    assert not window.explorer.guards
    assert window.notice_bar.isVisible()


def test_repo_mode_offline_counts_and_same_composer(window, qtbot, monkeypatch):
    from coder import model, repository

    monkeypatch.setattr(model, "complete", lambda *a, **k: pytest.fail("unexpected model call"))
    assert window.hero.isVisible() and not window.explorer.isVisible()
    assert not window.context().repository
    window.use_repo()
    editor = window.input
    assert window.access_btn.text() == "仓库只读"
    window.fill("多少是c多少是python")
    window.submit()
    qtbot.waitUntil(lambda: bool(window.turns))
    assert "（.c） 0 个" in window.turns[0].answer
    assert "其中测试" not in window.turns[0].answer
    assert not window.hero.isVisible() and window.input is editor
    assert window.transcript.isVisible()
    window.new_chat()
    assert window.hero.isVisible() and window.input is editor
    assert repository.enabled(window.project, window.profile)
    window.exclude()
    assert not repository.enabled(window.project, window.profile)
    assert window.access_btn.text() == "仅对话"


def test_agent_reads_active_selection_and_restores_source_link(window, qtbot, monkeypatch):
    from PySide6.QtWidgets import QPushButton

    from coder import model

    prompts = []

    def complete(p, messages, mode, on_chunk=None, cancel=None, **options):
        if not on_chunk:
            return '{"action":"finish","target":"","line":1}'
        prompts.append(messages[-1]["content"])
        on_chunk("均值")
        return "均值"

    monkeypatch.setattr(model, "complete", complete)
    window.use_repo()
    window.fill("打开 src/calc.py:2")
    window.submit()
    qtbot.waitUntil(lambda: window.explorer.source is not None)
    assert window.explorer.isVisible()
    window.fill("这个文件在算什么？")
    window.submit()
    qtbot.waitUntil(lambda: bool(window.turns))
    assert "sum(values)" in prompts[0]
    assert window.turns[0].refs == ("src/calc.py:1-5",)
    session = window.session
    window.new_chat()
    window.load_session(session)
    window.explorer.close_preview()
    qtbot.waitUntil(
        lambda: any(b.isVisible() for b in window.transcript.findChildren(QPushButton, "evidence"))
    )
    button = next(b for b in window.transcript.findChildren(QPushButton, "evidence") if b.isVisible())
    button.click()
    qtbot.waitUntil(lambda: window.explorer.source is not None)
    assert window.explorer.source.rel == "src/calc.py"


@pytest.mark.parametrize(
    "question",
    [
        "为什么聊天框的补齐没有生效？",
        "按 Ctrl+Enter 是怎么触发 complete_input 的？用三句话说清聊天框到补齐函数的调用链。",
        "帮我找到自动补齐走的那条路径",
    ],
)
def test_repo_question_does_not_treat_natural_text_as_code(window, qtbot, monkeypatch, question):
    def ask(project, profile, q, context, turns, mode, emit, cancel, **options):
        assert context.repository
        return Turn(q, "ok", "仓库只读")

    monkeypatch.setattr(chat, "ask", ask)
    window.use_repo()
    window.fill(question)
    window.submit()
    qtbot.waitUntil(lambda: bool(window.turns), timeout=2000)
    assert not window.draft.active


@pytest.mark.parametrize("cancel", [True, False])
def test_command_decision_stays_visible_and_never_runs_on_rejection(
    qtbot, window, monkeypatch, project, cancel
):
    from coder import actions
    from coder.tasks import Tasks

    monkeypatch.setattr(Tasks, "decide", lambda _: {"action": "command", "target": "run-tests"})
    started = []
    monkeypatch.setattr(actions.subprocess, "Popen", lambda *a, **k: started.append(True))
    window.use_full()
    window.fill("运行一下测试")
    window.submit()
    qtbot.waitUntil(lambda: bool(window.approval))
    decision = window.approval
    assert decision.preview.endswith("run-tests") and str(project.root) in decision.preview
    window.fill("我先写一点自己的思路")
    window.notice("其他进度")
    assert window.notice_bar.isVisible()
    if cancel:
        window.escape()
    else:
        window.dismiss_notice()
    qtbot.waitUntil(lambda: not window.busy)
    assert decision.ready.is_set() and not decision.accepted and not started
    assert window.input.raw() == "我先写一点自己的思路"
    if not cancel:
        assert "未执行" in window.turns[-1].answer


def test_one_attachment_is_used_once_without_paths_or_surrounding_repo(
    window, qtbot, monkeypatch, tmp_path
):
    f = tmp_path / "figures.csv"
    f.write_text("apples,23", encoding="utf8")
    prompts = []

    def answer(p, messages, *args, **kwargs):
        prompts.append(str(messages))
        return "23"

    monkeypatch.setattr(chat.model, "complete", answer)
    window.use_full()
    window.input.attachment.emit(str(f))
    qtbot.waitUntil(lambda: window.ref is not None)
    assert window.context().attachment == f and not window.context().full
    window.fill("有几个苹果")
    window.submit()
    qtbot.waitUntil(lambda: bool(window.turns))
    assert "apples,23" in prompts[0] and "calc.py" not in prompts[0] and tmp_path.name not in prompts[0]
    assert window.ref is None and window.context().full
    window.use_repo()
    assert window.context().repository and not window.context().full


def test_assistant_code_review_in_same_composer(qtbot, project, window, monkeypatch):
    from coder.tasks import Tasks

    before = project.read("src/calc.py")
    monkeypatch.setattr(
        Tasks, "decide", lambda _: {"action": "review", "target": "src/calc.py", "first": 1, "last": 2}
    )
    monkeypatch.setattr(
        chat,
        "advise",
        lambda *args, **kwargs: Advice(
            "给空列表一个默认值。",
            Proposal(2, 2, before.lines[1], "    return sum(values)/len(values) if values else 0"),
        ),
    )
    window.use_full()
    window.fill("修复 src/calc.py 的空列表报错")
    window.submit()
    qtbot.waitUntil(lambda: bool(window.draft.dirty))
    qtbot.waitUntil(lambda: window.explorer.source is not None)
    assert not window.turns[-1].review
    assert window.draft.editor is window.input and window.draft.selection.source == before
    assert window.explorer.source == before
    assert not window.draft.proposal and window.input.parked and not window.input.raw()
    assert window.input.draft_text().endswith("else 0") and project.read(before.rel) == before
    qtbot.keyClick(window.input, K.Key_S, M.ControlModifier)
    assert window.draft.confirm.isVisible() and project.read(before.rel) == before
    window.draft.confirm.click()
    qtbot.waitUntil(lambda: project.read(before.rel) != before)
    assert project.read(before.rel).text.endswith("\n\n# untouched\r\n")
    window.explorer.undo()
    qtbot.waitUntil(lambda: project.read(before.rel) == before)


def test_confirmed_new_file_is_revealed(qtbot, window, project, monkeypatch):
    from coder.tasks import Tasks

    monkeypatch.setattr(
        Tasks, "decide", lambda _: {"action": "create", "target": "ideas.md", "content": "Note."}
    )
    window.use_full()
    window.fill("新建一份笔记")
    window.submit()
    qtbot.waitUntil(lambda: bool(window.approval))
    assert not (project.root / "ideas.md").exists()
    window.answer_approval(True)
    qtbot.waitUntil(lambda: bool(window.turns))
    assert project.read("ideas.md").text == "Note."
    qtbot.waitUntil(lambda: window.explorer.source is not None)
    assert window.explorer.source.rel == "ideas.md"


def test_focus_import_is_shared_with_chat_until_static_scan_or_project_change(
    window, qtbot, project, tmp_path
):
    from coder.workspace import Local

    src = tmp_path / "lines.csv"
    src.write_text("file,line,weight\nsrc/calc.py,2,80\n", encoding="utf8")
    window.use_full()
    window.focus()
    explorer = window.explorer
    explorer.start_scan(src)
    qtbot.waitUntil(lambda: bool(explorer.samples))
    assert window.context().samples is explorer.samples
    assert "采样" in window.scope_label.text()
    window.use_outline()
    assert window.context().samples is None
    window.use_repo()
    assert window.context().samples is explorer.samples
    explorer.start_scan()
    qtbot.waitUntil(lambda: explorer.report is not None)
    assert not window.context().samples
    explorer.start_scan(src)
    qtbot.waitUntil(lambda: bool(explorer.samples))
    other = tmp_path / "other"
    other.mkdir()
    window.set_project(Local(other))
    assert window.context().samples is None and explorer.samples is None
