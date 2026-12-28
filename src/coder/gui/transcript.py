"""Native rich text for chat. Markdown is inert, including links and local/remote images."""

from __future__ import annotations

import math
import re

from PySide6.QtCore import QByteArray, Qt, QTimer, Signal
from PySide6.QtGui import QTextDocument, QTextOption
from PySide6.QtWidgets import (
    QApplication,
    QMenu,
    QScrollArea,
    QSizePolicy,
    QTextBrowser,
)

from .style import button, clip, label, mark, pane, row

ALIGN = Qt.AlignmentFlag
PROMPTS = [
    (
        "code",
        "了解项目",
        "从目录和入口入手，梳理关键路径",
        "这个代码库是做什么的？请指出入口和下一步最值得读的文件。",
    ),
    ("pulse", "查找热点", "按 0.1% 或 1% 的阅读范围筛选函数", ""),
    ("pencil", "打磨代码", "选择几行代码，由你写，Coder 给建议", ""),
]


class RichText(QTextBrowser):
    def __init__(self):
        super().__init__()
        self.setOpenExternalLinks(False)
        self.setOpenLinks(False)
        self.setReadOnly(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setStyleSheet("QTextBrowser{font-size:15px;color:#e9e9eb;}")
        self.document().setDocumentMargin(2)
        self.document().documentLayout().documentSizeChanged.connect(self.fit)
        self.setMinimumWidth(1)

    def loadResource(self, kind, name):
        return QByteArray()

    def fit(self, *_):
        height = max(26, math.ceil(self.document().size().height()) + 7)
        if height != self.height():
            self.setFixedHeight(height)

    def show_text(self, text, *, markdown=False):
        if markdown:
            features = QTextDocument.MarkdownFeature.MarkdownDialectGitHub
            no_html = getattr(QTextDocument.MarkdownFeature, "MarkdownNoHTML", None)
            if no_html is not None:
                features |= no_html
            data = re.sub(r"!\[([^\]\n]*)\]\([^)\n]*\)", r"[图片 \1]", text)
            self.document().setMarkdown(data, features)
        else:
            self.setPlainText(text)
        self.fit()

    def wheelEvent(self, event):
        event.ignore()


class Transcript(QScrollArea):
    occupied = Signal(bool)
    reference = Signal(str)

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content, self.column = pane(pad=(24, 20, 24, 16), gap=22)
        self.previous_end = 0
        self.verticalScrollBar().rangeChanged.connect(self.follow_resize)
        self.setWidget(self.content)
        self.column.setAlignment(ALIGN.AlignTop)
        self.messages = []
        self.bubbles = []
        self.streaming = None
        self.text = ""
        self.tick = QTimer(self, interval=75, singleShot=True)
        self.tick.timeout.connect(self.render_partial)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = self.viewport().width()
        pad = max(24, (width - 776) // 2)
        self.column.setContentsMargins(pad, 20, pad, 16)
        for view, preferred in self.bubbles:
            view.setFixedWidth(min(preferred, max(120, int((width - 2 * pad) * 0.78) - 28)))
            view.parentWidget().setFixedWidth(view.width() + 26)

    def clear(self, project, turns=()):
        self.tick.stop()
        self.streaming = None
        self.messages.clear()
        self.bubbles.clear()
        while self.column.count():
            w = self.column.takeAt(0).widget()
            w.hide()
            w.deleteLater()
        self.occupied.emit(bool(turns))
        for t in turns:
            self.add(t.question, True, t.context)
            self.add(t.answer, False)
            self.sources(t)
        if turns:
            self.bottom()

    def add(self, text, user, caption="", plain=False):
        if not self.messages:
            self.occupied.emit(True)
        view = RichText()
        copy = button("", symbol="copy", hint="复制这条消息")
        copy.setFixedSize(26, 26)
        if user:
            box, outer = pane(horizontal=True, gap=8)
            outer.addStretch()
            outer.addWidget(copy, alignment=ALIGN.AlignBottom)
            bubble, body = pane(style="bubble", pad=(13, 8, 13, 5), gap=2, frame=True)
            view.setParent(bubble)
            view.ensurePolished()
            preferred = (
                max(view.fontMetrics().horizontalAdvance(line) for line in text.split("\n")) + 16
            )
            preferred = max(36, preferred)
            self.bubbles.append((view, preferred))
            view.setFixedWidth(
                min(preferred, max(120, int(min(self.viewport().width() - 48, 776) * 0.78) - 28))
            )
            bubble.setFixedWidth(view.width() + 26)
            view.setToolTip(caption.split("\n")[0])
            outer.addWidget(bubble)
        else:
            box, body = pane(gap=5)
            row(
                body,
                mark("brand", 19),
                label("Coder", "author"),
                label(clip(caption, 40), "small"),
                None,
                copy,
            )
            self.last_body = body
        view.show_text(text, markdown=not (user or plain) and bool(text))
        body.addWidget(view)
        self.column.addWidget(box)
        entry = [view, text]
        copy.clicked.connect(lambda: QApplication.clipboard().setText(entry[1]))
        self.messages.append(entry)
        return entry

    def sources(self, turn):
        if turn.urls:
            urls = "\n".join(turn.urls)
            links = button(
                f"复制网页来源 · {len(turn.urls)}",
                lambda: QApplication.clipboard().setText(urls),
                "link",
                "evidence",
                urls,
            )
            row(self.last_body, links, None)
        if not turn.refs:
            if turn.context.startswith(("本机统计", "工具", "实测采样")):
                self.last_body.addWidget(label(turn.context.splitlines()[0], "small"))
            return
        refs = turn.refs
        caption = turn.context.splitlines()[0]
        open_btn = button(caption, symbol="file", style="evidence", hint="\n".join(refs))

        def choose():
            if len(refs) == 1:
                self.reference.emit(refs[0])
                return
            m = QMenu(open_btn)
            for ref in refs:
                m.addAction(ref.replace("&", "&&"), lambda checked=False, r=ref: self.reference.emit(r))
            m.exec(open_btn.mapToGlobal(open_btn.rect().bottomLeft()))
            m.deleteLater()

        open_btn.clicked.connect(choose)
        row(self.last_body, open_btn, None)

    def status(self, message):
        if self.streaming and not self.text:
            self.streaming[0].show_text(message)
            self.bottom(force=False)

    def begin(self, question, caption):
        self.add(question, True, caption)
        self.streaming = self.add("", False)
        self.streaming[0].show_text("正在读取本轮资料…")
        self.text = ""
        self.bottom()

    def delta(self, text):
        if self.streaming:
            self.text += text
            if not self.tick.isActive():
                self.tick.start()

    def render_partial(self):
        if self.streaming:
            self.streaming[1] = self.text
            self.streaming[0].show_text(self.text)
            self.bottom(force=False)

    def finish(self, text, ok=True, *, turn=None):
        self.tick.stop()
        if not self.streaming:
            return
        self.streaming[1] = text
        self.streaming[0].show_text(text, markdown=ok)
        if turn:
            self.sources(turn)
        self.streaming = None
        self.bottom(force=False)

    def bottom(self, force=True):
        bar = self.verticalScrollBar()
        if force or bar.maximum() - bar.value() < 160:
            QTimer.singleShot(0, self.scroll_end)

    def follow_resize(self, _, end):
        """Keep a visible last message in view as the composer changes height."""
        bar = self.verticalScrollBar()
        if bar.value() >= self.previous_end - 1:
            bar.setValue(end)
        self.previous_end = end

    def scroll_end(self):
        self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())
