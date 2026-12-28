"""Native rich text for chat. Markdown is inert, including links and local/remote images."""

from __future__ import annotations

import math
import re

from PySide6.QtCore import QByteArray, Qt, QTimer, Signal
from PySide6.QtGui import QTextDocument, QTextOption
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextBrowser,
    QWidget,
)

from .style import button, clip, label, line, mark, pane, row

ALIGN = Qt.AlignmentFlag
PROMPTS = [
    (
        "code",
        "#8eb7ff",
        "读懂这个项目",
        "从目录和入口入手，梳理关键路径",
        "这个代码库是做什么的？请指出入口和下一步最值得读的文件。",
    ),
    ("pulse", "#80e3bf", "找到值得优化的代码", "按 0.1% 或 1% 的阅读范围筛选函数", ""),
    ("pencil", "#c8a7ff", "一起打磨一处改动", "选择几行代码，由你写，Coder 给建议", ""),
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
        self.setStyleSheet("QTextBrowser{font-size:15px;color:#dde5ee;}")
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


class Prompt(QPushButton):
    def __init__(self, symbol, color, title, caption, action):
        super().__init__()
        self.setObjectName("actionCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(title)
        self.setMinimumHeight(70)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(16, 10, 16, 10)
        outer.setSpacing(14)
        badge, content = pane(style="badge", pad=9)
        badge.setStyleSheet("QWidget#badge{background:#24" + color[1:] + "; border-radius:9px;}")
        badge.setFixedSize(38, 38)
        content.addWidget(mark(symbol, 20, color))
        outer.addWidget(badge)
        box, words = pane(gap=3)
        head, sub = label(title), label(caption, "muted")
        head.setStyleSheet("font-weight:600;color:#e8eff9;")
        words.addWidget(head)
        words.addWidget(sub)
        outer.addWidget(box, 1)
        outer.addWidget(mark("arrow", 17))
        self.clicked.connect(lambda: action())
        for child in self.findChildren(QWidget):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


class Transcript(QScrollArea):
    prompt = Signal(int)

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content, self.column = pane(pad=(26, 12, 26, 8), gap=12)
        self.previous_end = 0
        self.verticalScrollBar().rangeChanged.connect(self.follow_resize)
        self.setWidget(self.content)
        self.column.setAlignment(ALIGN.AlignTop)
        self.welcome, self.welcome_body = pane(gap=12)
        self.welcome_body.addSpacing(30)
        self.welcome_body.addWidget(mark("brand", 50), alignment=ALIGN.AlignHCenter)
        self.welcome_body.addWidget(label("一起读懂关键代码", "hero"), alignment=ALIGN.AlignHCenter)
        self.intro = label("", "muted", True)
        self.intro.setAlignment(ALIGN.AlignCenter)
        self.welcome_body.addWidget(self.intro)
        self.welcome_body.addSpacing(15)
        for i, (symbol, color, title, caption, _) in enumerate(PROMPTS):
            prompt = Prompt(symbol, color, title, caption, lambda n=i: self.prompt.emit(n))
            prompt.setMaximumWidth(585)
            box, buttons = pane(horizontal=True)
            buttons.addStretch(1)
            buttons.addWidget(prompt, 15)
            buttons.addStretch(1)
            self.welcome_body.addWidget(box)
        self.column.addWidget(self.welcome)
        self.messages = []
        self.streaming = None
        self.text = ""
        self.tick = QTimer(self, interval=75, singleShot=True)
        self.tick.timeout.connect(self.render_partial)

    def clear(self, project, turns=()):
        self.tick.stop()
        self.streaming = None
        self.messages.clear()
        while self.column.count() > 1:
            w = self.column.takeAt(1).widget()
            if w:
                w.hide()
                w.deleteLater()
        self.welcome.setVisible(not turns)
        self.intro.setText(
            clip(project.label, 46) + ("  ·  远程只读" if project.remote else "  ·  本机项目")
        )
        for t in turns:
            self.add(t.question, True, t.context)
            self.add(t.answer, False)
        if turns:
            self.bottom()

    def add(self, text, user, caption="", plain=False):
        self.welcome.hide()
        if self.messages:
            self.column.addWidget(line())
        box, body = pane(pad=(0, 6, 0, 3), gap=8)
        copy = button("", symbol="copy", hint="复制这条消息")
        name = label("你" if user else "Coder", "mint" if not user else "title")
        row(
            body,
            mark("ask" if user else "brand", 21),
            name,
            label(clip(caption, 38), "small"),
            None,
            copy,
        )
        view = RichText()
        view.show_text(text, markdown=not (user or plain) and bool(text))
        body.addWidget(view)
        self.column.addWidget(box)
        entry = [view, text]
        copy.clicked.connect(lambda: QApplication.clipboard().setText(entry[1]))
        self.messages.append(entry)
        return entry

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

    def finish(self, text, ok=True):
        self.tick.stop()
        if not self.streaming:
            return
        self.streaming[1] = text
        self.streaming[0].show_text(text, markdown=ok)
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
