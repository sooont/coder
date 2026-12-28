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
from .style import MINT, button, clip, label, row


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
        self.local = self.applying = False
        self.history = []
        self.target = None
        self.saved_text = ""
        self.question = self.followup = ""
        self.title = label("", "codeTitle")
        self.title.setMinimumWidth(1)
        self.copy = button("", self.copy_text, "copy", hint="复制当前聊天框草稿")
        self.save = button("预览   Ctrl+S", self.preview, style="chip")
        self.leave_btn = button("", self.leave, "close", hint="回到讨论，保留输入")
        self.draft_bar = row(layout, (self.title, 1), self.copy, self.save, self.leave_btn)
        self.inline = label("", "mint")
        self.inline.setMinimumWidth(1)
        self.accept = button("接受   Tab", self.apply, "check", "chip", color=MINT)
        self.ignore_btn = button("忽略   Esc", self.ignore)
        self.retry = button("", self.refine, "refresh", hint="再核对边界和验证方法")
        self.confirm = button("确认写入", self.write, "check", "primary", color="#143631")
        self.cancel_save = button("返回修改", self.ignore)
        self.actions = row(
            layout,
            (self.inline, 1),
            self.retry,
            self.ignore_btn,
            self.accept,
            self.cancel_save,
            self.confirm,
        )
        self.draft_bar.hide()
        self.actions.hide()
        self.editor.complete.connect(self.request)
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
        return bool(self.selection and (self.editor.parked or self.editor.raw() != self.selection.text))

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
        self.editor.set_drafting(True)
        self.draft_bar.show()
        self.title.setText(clip(selection.label, 38) if selection else "聊天草稿 · 还未关联文件")
        self.title.setToolTip(
            selection.label if selection else "写下伪代码或半成品，按 Ctrl+Enter 补齐。"
        )
        self.save.setVisible(bool(selection and not w.project.remote))
        w.author_btn.setObjectName("chip")
        w.author_btn.setIcon(w.author_active)
        w.author_btn.setText("我来写")
        w.set_discuss(False)
        if selection:
            w.ref = None
            w.fill(selection.text)
        w.show_context()
        self.editor.setPlaceholderText("伪代码、自然语言和半成品都可以，Ctrl+Enter 补齐…")
        self.editor.setFocus()

    def leave(self, *, clear=False):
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
        self.editor.setPlaceholderText("直接说你的意图，或写几行伪代码，Ctrl+Enter 补齐…")
        w.author_btn.setObjectName("")
        w.author_btn.setIcon(w.author_inactive)
        w.set_discuss(True)
        if restore or clear:
            w.fill(self.saved_text if restore else "")
        self.saved_text = ""
        self.reset_attachment()
        w.show_context()
        self.editor.setFocus()

    def reset_attachment(self):
        self.question = self.followup = ""
        self.refresh_attachment()

    def refresh_attachment(self):
        discuss = self.window.discuss_btn
        label = "讨论"
        if self.selection:
            label = "回答问题" if self.followup else "补一句"
        discuss.setText("返回草稿" if self.editor.parked else label)
        discuss.setAccessibleName(discuss.text())
        discuss.setToolTip(
            self.followup or ("保留代码，用自己的话补充要求" if self.selection else "讨论")
        )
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
        self.editor.begin_reply()
        self.save.hide()
        self.editor.setPlaceholderText("直接说想怎么改，Enter 发送，Esc 回到代码…")
        self.window.keys.setText("Enter 发送    Esc 返回草稿")
        self.refresh_attachment()

    def end_reply(self):
        self.editor.end_reply()
        self.save.setVisible(not self.window.project.remote)
        self.editor.setPlaceholderText("伪代码、自然语言和半成品都可以，Ctrl+Enter 补齐…")
        self.window.set_discuss(False)
        self.refresh_attachment()
        self.window.show_context()

    def reset(self):
        if self.pending:
            self.window.jobs.stop("review")
            self.window.transcript.finish("已停止，保留当前输入。", False)
            self.window.send_state(False)
        self.previewed = self.proposal = self.snapshot = None
        self.target = None
        self.local = False
        self.editor.set_offer(False)
        self.actions.hide()

    def changed(self):
        if self.applying or self.editor.parked:
            return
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
            self.local = True
            self.offer(proposal)

    def offer(self, proposal):
        self.proposal = proposal
        self.editor.set_offer(True)
        self.confirm.hide()
        self.cancel_save.hide()
        self.ignore_btn.show()
        self.accept.show()
        self.retry.setVisible(not self.local)
        value = (
            "→  " + clip(proposal.after.strip().replace("\n", "  "), 28)
            if self.local
            else f"待接受 · {proposal.span}"
        )
        self.inline.setText(value)
        self.inline.setToolTip(proposal.after)
        self.actions.show()

    def apply(self):
        if not self.proposal or self.snapshot != self.editor.raw():
            self.reset()
            return
        change = self.proposal
        self.reset()
        self.applying = True
        try:
            self.editor.apply(change, self.first)
        except CoderError as exc:
            self.window.notice(str(exc))
        finally:
            self.applying = False
        self.window.scope_label.setText("仅回填聊天框   ·   Ctrl+Z 撤销")

    def ignore(self):
        self.reset()
        self.window.show_context()
        self.editor.setFocus()

    def request(self, *, again=False):
        w = self.window
        if w.busy:
            return
        response = ""
        if self.editor.parked:
            reply = self.editor.raw().strip()
            if not reply:
                w.notice("写一句补充说明，或按 Esc 回到代码。")
                return
            question = "\n".join(filter(None, (self.question, self.followup, reply)))
            if self.question and not self.followup:
                question = f"{self.question}\n用户最新补充（冲突时以此为准）：{reply}"
            if w.profile and chat.estimate(question) >= w.profile.input_limit:
                w.notice("补充说明超出当前模型上下文，请先缩短。")
                return
            if self.followup or self.question:
                response = reply
            self.question, self.followup = question, ""
            self.end_reply()
        text = self.editor.raw()
        if not text.strip():
            w.notice("在聊天框写一两行想法或伪代码，再按 Ctrl+Enter。")
            return
        if not w.profile:
            if not self.proposal:
                w.notice("请先配置模型连接。", [("模型设置", w.configure_dialog)])
            return
        self.reset()
        self.snapshot = text
        selection = self.selection
        cursor = self.editor.textCursor()
        first = 0
        if cursor.hasSelection():
            doc = self.editor.document()
            first = doc.findBlock(cursor.selectionStart()).blockNumber()
            last = doc.findBlock(max(cursor.selectionStart(), cursor.selectionEnd() - 1)).blockNumber()
            self.target = (self.first + first, self.first + last)
            text = "\n".join(text.split("\n")[first : last + 1])
            if not text.strip():
                w.notice("选区为空。")
                return
        base = self.first + first
        p, profile, mode = w.project, w.profile, w.mode
        context = w.context() if not selection else chat.Context()
        prior = [] if self.target else w.turns + self.history
        if again and not selection:
            prior.append(chat.Turn("再推敲一次", "请核对最容易遗漏的输入和原建议的最小反例。", ""))
        caption = selection.label if selection else "聊天框补齐"
        question = self.question
        if again and selection:
            question = "请核对一个最小反例和验证方法。\n" + question
        if self.target:
            caption = f"仅所选行 · L{self.target[0]}–{self.target[1]}"
        w.notice_bar.hide()
        w.transcript.begin(response or (f"{question}\n\n{text}" if question else text), caption)
        w.send_state(True)

        def work(cancel, _):
            if selection:
                return chat.advise(p, profile, selection, text, question, mode, cancel, base=base)
            tip = complete_input(p, profile, text, context, prior, mode, cancel)
            if first and (prop := tip.proposal):
                tip = replace(
                    tip, proposal=replace(prop, first=prop.first + first, last=prop.last + first)
                )
            return tip

        w.jobs.start("review", work, self.display, self.failed)

    def display(self, tip: Advice):
        w = self.window
        w.send_state(False)
        if self.snapshot != self.editor.raw():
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
            text += "\n\n建议超出所选行，仅显示意见。"
        if change:
            text += f"\n\n**建议替换 {change.span}**\n\n```\n{change.after}\n```"
        w.transcript.finish(text)
        if not self.target and not self.selection:
            self.history.append(chat.Turn(self.snapshot, text, "草稿"))
            self.history = self.history[-3:]
        if self.selection:
            self.followup = tip.note if tip.needs_input else ""
            self.refresh_attachment()
        if change:
            self.offer(change)
        elif self.selection and tip.needs_input:
            w.scope_label.setText("点「回答问题」，草稿会保留")
        w.transcript.bottom()
        self.editor.setFocus()

    def failed(self, message):
        self.reset()
        self.window.transcript.finish(message, False)
        self.window.send_state(False)

    def refine(self):
        self.request(again=True)

    def copy_text(self):
        QApplication.clipboard().setText(self.editor.raw())
        self.window.scope_label.setText("已复制，文件没有变化。")

    def preview(self):
        w = self.window
        if self.editor.parked:
            w.notice("当前是补充说明，按 Esc 返回代码后再预览。")
            return
        if not self.selection or not isinstance(w.project, Local):
            w.notice("这段内容只在聊天框中。写入本机文件需要先明确选择行号。")
            return
        self.reset()
        try:
            self.selection.verify(w.project)
            preview = Preview(self.selection, self.editor.raw())
            diff = preview.diff()
        except (CoderError, OSError) as exc:
            w.notice(str(exc))
            return
        self.previewed = preview
        w.transcript.add(diff, False, "本次差异 · " + self.selection.label, plain=True)
        w.transcript.bottom()
        self.inline.setText("请核对本次差异")
        self.accept.hide()
        self.ignore_btn.hide()
        self.retry.hide()
        self.confirm.show()
        self.cancel_save.show()
        self.actions.show()

    def write(self):
        w = self.window
        preview = self.previewed
        if not preview or preview.draft != self.editor.raw() or preview.selection != self.selection:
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
