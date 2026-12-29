"""A controller for the existing chat composer. It never creates an editor or a window."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication

from .. import chat
from ..completion import complete_input, local_hint
from ..config import CoderError
from ..editing import Advice, Preview, Selection
from ..workspace import Local
from .style import button, clip, label, row


def shortcut(widget, sequence, action):
    item = QShortcut(QKeySequence(sequence), widget)
    item.setContext(Qt.ShortcutContext.WindowShortcut)
    item.activated.connect(action)
    return item


class DraftController(QObject):
    def __init__(self, window, layout):
        super().__init__(window)
        self.window = window
        self.editor = window.input
        self.selection: Selection | None = None
        self.proposal = self.snapshot = self.previewed = None
        self.applying = False
        self.renamed = ""
        self.history = []
        self.target = None
        self.saved_text = ""
        self.sent = ""
        self.question = self.followup = ""
        self.title = label("", "codeTitle")
        self.title.setMinimumWidth(1)
        self.copy = button("", self.copy_text, "copy", hint="复制当前聊天框草稿")
        self.save = button("预览   Ctrl+S", self.preview, style="chip")
        self.leave_btn = button("", self.leave, "close", hint="收起草稿")
        self.draft_bar = row(layout, (self.title, 1), self.copy, self.save, self.leave_btn)
        self.inline = label("", "mint")
        self.inline.setMinimumWidth(1)
        self.confirm = button("确认写入", self.write, "check", "primary", color="#143631")
        self.cancel_save = button("返回修改", self.ignore)
        self.actions = row(
            layout,
            (self.inline, 1),
            self.cancel_save,
            self.confirm,
        )
        self.draft_bar.hide()
        self.actions.hide()
        self.editor.complete.connect(self.request)
        self.editor.undo_draft.connect(self.undo_draft)
        self.editor.accept_suggestion.connect(self.apply)
        self.editor.preview.connect(self.preview)
        self.editor.textChanged.connect(self.changed)

    @property
    def active(self):
        return self.editor.drafting

    @property
    def pending(self):
        return "review" in self.window.jobs.current

    @property
    def first(self):
        return self.selection.first if self.selection else 1

    @property
    def dirty(self):
        return bool(
            self.selection
            and (
                self.editor.draft_text() != self.selection.text
                or self.editor.parked
                and self.editor.raw()
            )
        )

    def start(self, selection=None):
        w = self.window
        if w.busy:
            return
        if selection:
            if not w.project.drafts or w.project.origin != selection.source.origin:
                w.notice("当前项目仅允许浏览和引用。")
                return
            if "\u2029" in selection.text or len(selection.text) > 65536:
                w.notice("选区包含特殊分段符或过长，请缩小范围。")
                return
            if self.dirty and selection != self.selection:
                w.notice("当前草稿还有改动。请先预览或退出选区编辑。")
                return
            if self.active and selection == self.selection:
                self.editor.setFocus()
                return
            if not self.selection:
                self.saved_text = self.editor.raw()
        self.reset()
        self.history.clear()
        self.selection = selection
        self.reset_attachment()
        self.editor.set_drafting(True, selection.source.text if selection else "")
        self.draft_bar.show()
        self.title.setText(clip(selection.label, 38) if selection else "聊天草稿 · 还未关联文件")
        self.title.setToolTip(
            selection.label if selection else "写下伪代码或半成品，按 Ctrl+Enter 补齐。"
        )
        self.save.setVisible(bool(selection and not w.project.remote))
        w.stage()
        w.keys.setText("Enter 换行    Ctrl+Enter 补齐")
        if selection:
            w.ref = None
            w.fill(selection.text)
        w.show_context()
        self.editor.setPlaceholderText("伪代码、自然语言和半成品都可以，Ctrl+Enter 补齐…")
        self.editor.setFocus()

    def leave(self, *, clear=False):
        unsent = self.editor.raw() if self.editor.parked else ""
        if not clear and self.editor.parked and self.editor.draft_text() != self.selection.text:
            self.window.notice(
                "草稿还没写入文件。",
                [("保留", self.window.dismiss_notice), ("放弃草稿", lambda: self.leave(clear=True))],
            )
            return
        if self.editor.parked:
            self.end_reply()
        self.reset()
        w = self.window
        was_bound = self.selection is not None
        restore = was_bound and (clear or not self.dirty)
        self.selection = None
        self.history.clear()
        self.draft_bar.hide()
        self.editor.set_drafting(False)
        self.editor.setPlaceholderText("发消息…")
        w.stage()
        w.keys.setText("Enter 发送    Shift+Enter 换行")
        if restore or clear:
            w.fill(unsent or (self.saved_text if restore else ""))
        self.saved_text = ""
        self.reset_attachment()
        w.show_context()
        self.editor.setFocus()

    def reset_attachment(self):
        self.question = self.followup = ""
        self.renamed = ""
        self.refresh_attachment()

    def refresh_attachment(self):
        attach = self.window.attach_btn
        text, hint = "", "引用选区或项目目录"
        if self.selection:
            text = "已附说明 ×" if self.question else "附上原话"
            hint = self.question or self.saved_text.strip()
        attach.setVisible(bool(hint) and not self.editor.parked)
        attach.setText(text)
        attach.setToolTip(hint)
        attach.setAccessibleName(text or hint)
        attach.setFixedWidth(attach.fontMetrics().horizontalAdvance(text) + 42 if text else 30)

    def toggle_question(self):
        if self.window.busy or not self.selection or self.editor.parked:
            return
        self.reset()
        self.question = "" if self.question else self.saved_text.strip()
        self.refresh_attachment()

    def begin_reply(self):
        if self.window.busy or not self.selection:
            return
        if self.editor.parked:
            self.end_reply()
            return
        self.reset()
        if self.editor.textCursor().hasSelection():
            self.history.clear()
            self.renamed = ""
        self.editor.begin_reply()
        self.window.explorer.show_draft(self.selection, self.editor.draft_text())
        self.save.setVisible(not self.window.project.remote and self.dirty)
        self.editor.setPlaceholderText("发消息…")
        self.window.keys.setText("Enter 发送    Shift+Enter 换行")
        self.refresh_attachment()

    def end_reply(self):
        self.editor.end_reply()
        if self.window.explorer.showing_draft:
            self.window.explorer.display(
                self.selection.source, self.selection.first, self.selection.last
            )
        self.save.setVisible(not self.window.project.remote)
        self.editor.setPlaceholderText("伪代码、自然语言和半成品都可以，Ctrl+Enter 补齐…")
        self.window.keys.setText("Enter 换行    Ctrl+Enter 补齐")
        self.refresh_attachment()
        self.window.show_context()

    def undo_draft(self):
        if self.pending or not self.editor.parked or self.editor.raw():
            return
        doc = self.editor.parked[0]
        if doc.isUndoAvailable():
            self.reset()
            doc.undo()
            self.history.clear()
            self.reset_attachment()
            self.window.explorer.show_draft(self.selection, self.editor.draft_text())
            self.save.setVisible(not self.window.project.remote and self.dirty)
            self.window.show_context()

    def reset(self):
        if self.pending:
            self.window.jobs.stop("review")
            self.restore_message()
            self.window.transcript.finish("已停止，保留当前输入。", False)
            self.window.send_state(False)
        self.previewed = self.proposal = self.snapshot = None
        self.target = None
        self.editor.set_offer(False)
        self.actions.hide()

    def changed(self):
        if self.applying:
            return
        if self.editor.parked:
            if self.previewed:
                self.reset()
            self.save.setVisible(
                not self.window.project.remote and self.dirty and not self.editor.raw()
            )
            return
        self.renamed = ""
        if self.followup:
            self.followup = ""
            self.refresh_attachment()
        self.reset()
        text = self.editor.raw()
        if not text or self.editor.preedit or self.window.busy:
            return
        if self.selection and text == self.selection.text:
            return
        if self.selection and not self.selection.source.rel.lower().endswith((".py", ".pyw")):
            return
        cursor = self.editor.textCursor()
        proposal = local_hint(cursor.block().text(), self.first + cursor.blockNumber())
        if proposal:
            self.snapshot = text
            self.offer(proposal)

    def offer(self, proposal):
        self.proposal = proposal
        self.editor.set_offer(True)

    def apply(self):
        if not self.proposal or self.snapshot != self.editor.raw():
            self.reset()
            return
        change = self.proposal
        self.reset()
        try:
            self.edit(change)
        except CoderError as exc:
            self.window.notice(str(exc))

    def edit(self, change):
        self.applying = True
        try:
            self.editor.apply(change, self.first, self.target)
        finally:
            self.applying = False
        if self.editor.parked:
            self.window.explorer.show_draft(self.selection, self.editor.draft_text(), change)
            self.save.setVisible(not self.window.project.remote and not self.editor.raw())
        self.window.scope_label.setText("草稿未写入    Ctrl+Z 撤销")

    def ignore(self):
        self.reset()
        self.window.show_context()
        self.editor.setFocus()

    def request(self):
        w = self.window
        if w.busy:
            return
        if self.proposal and not self.question and not self.editor.textCursor().hasSelection():
            self.apply()
            return
        question = self.question
        response = ""
        if self.editor.parked:
            response = self.editor.raw().strip()
            if not response:
                return
            question = "\n".join(filter(None, (self.question, self.followup, response)))
            if w.profile and chat.estimate(question) >= w.profile.input_limit:
                w.notice("本轮超出模型上下文，输入已保留。")
                return
        text = self.editor.draft_text()
        if not text.strip():
            w.notice("在聊天框写一两行想法或伪代码，再按 Ctrl+Enter。")
            return
        if not w.profile and not self.selection:
            if not self.proposal:
                w.notice("请先配置模型连接。", [("模型设置", w.configure_dialog)])
            return
        self.reset()
        self.snapshot = text
        selection = self.selection
        cursor = self.editor.parked[1] if response else self.editor.textCursor()
        first = 0
        if cursor.hasSelection():
            doc = cursor.document()
            first = doc.findBlock(cursor.selectionStart()).blockNumber()
            last = doc.findBlock(max(cursor.selectionStart(), cursor.selectionEnd() - 1)).blockNumber()
            self.target = (self.first + first, self.first + last)
            text = "\n".join(text.split("\n")[first : last + 1])
            if not text.strip():
                w.notice("选区为空。")
                return
        snapshot, target = self.snapshot, self.target
        p, profile, mode = w.project, w.profile, w.mode
        tools = bool(
            response and w.full and w.repo and w.include and not target and not chat.no_read(response)
        )
        context = w.context() if not selection else chat.Context()
        prior = self.history.copy() if selection else w.turns + self.history
        if target and not response:
            prior = []
        previous = self.renamed if response else ""
        caption = selection.label if selection else "聊天框补齐"
        if self.target:
            caption = f"仅所选行 · L{self.target[0]}–{self.target[1]}"
        w.notice_bar.hide()
        self.sent = response
        if response:
            self.editor.clear()
        w.transcript.begin(response or (f"{question}\n\n{text}" if question else text), caption)
        w.send_state(True)

        def work(cancel, _):
            if selection:
                return chat.advise(
                    p,
                    profile,
                    selection,
                    snapshot,
                    question,
                    mode,
                    cancel,
                    target=target,
                    history=prior,
                    previous=previous,
                    tools=tools,
                )
            tip = complete_input(p, profile, text, context, prior, mode, cancel)
            if first and (prop := tip.proposal):
                tip = replace(
                    tip, proposal=replace(prop, first=prop.first + first, last=prop.last + first)
                )
            return tip

        w.jobs.start("review", work, lambda tip: self.display(tip, response), self.failed)

    def display(self, tip: Advice, instruction=""):
        w = self.window
        if tip.needs_tools and instruction and w.full and self.selection:
            self.sent = ""
            self.reset()
            focus = self.selection.source.rel, self.selection.first
            context = chat.repo_context(w.project, focus, full=True, samples=w.explorer.samples)
            w.run_turn(instruction, context)
            return
        w.send_state(False)
        if self.snapshot != self.editor.draft_text():
            self.reset()
            return
        text = tip.note
        if tip.warning:
            text += "\n\n" + tip.warning
        change = tip.proposal
        if (
            change
            and self.target
            and not self.target[0] <= change.first <= change.last <= self.target[1]
        ):
            change = None
            text = "超出选区，草稿未改动。"
        if change:
            try:
                self.edit(change)
            except CoderError as exc:
                self.failed(str(exc))
                return
            text = f"草稿 · {change.span}\n\n```\n{change.after}\n```"
        self.sent = ""
        w.transcript.finish(text)
        if instruction or (not self.selection and not self.target):
            self.history.append(chat.Turn(instruction or self.snapshot, text, "草稿"))
            self.history = self.history[-4:]
        if self.selection and (instruction or change):
            self.reset_attachment()
            self.renamed = tip.renamed if change else ""
        elif self.selection and tip.needs_input:
            self.followup = tip.note
            self.begin_reply()
        self.reset()
        w.transcript.bottom()
        self.editor.setFocus()

    def restore_message(self):
        if self.sent and self.editor.parked and not self.editor.raw():
            self.window.fill(self.sent)
        self.sent = ""

    def failed(self, message):
        self.restore_message()
        self.reset()
        self.window.transcript.finish(message, False)
        self.window.send_state(False)

    def copy_text(self):
        QApplication.clipboard().setText(self.editor.draft_text())
        self.window.scope_label.setText("已复制，文件没有变化。")

    def preview(self):
        w = self.window
        if w.busy or (self.editor.parked and self.editor.raw()):
            return
        if not self.selection or not isinstance(w.project, Local):
            w.notice("这段内容只在聊天框中。写入本机文件需要先明确选择行号。")
            return
        self.reset()
        try:
            self.selection.verify(w.project)
            preview = Preview(self.selection, self.editor.draft_text())
            diff = preview.diff()
        except (CoderError, OSError) as exc:
            w.notice(str(exc))
            return
        self.previewed = preview
        w.transcript.add(diff, False, "本次差异 · " + self.selection.label, plain=True)
        w.transcript.bottom()
        self.inline.setText("请核对本次差异")
        self.confirm.show()
        self.cancel_save.show()
        self.actions.show()

    def write(self):
        w = self.window
        preview = self.previewed
        if (
            not preview
            or preview.draft != self.editor.draft_text()
            or preview.selection != self.selection
        ):
            self.reset()
            return
        try:
            saved = preview.write(w.project)
        except (CoderError, OSError) as exc:
            self.reset()
            w.notice(str(exc))
            return
        before = self.selection.source
        self.leave(clear=True)
        w.explorer.saved(before, saved)
