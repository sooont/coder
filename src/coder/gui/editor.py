"""Read-only source preview and the shared chat composer."""

from __future__ import annotations

from pygments.lexers import get_lexer_for_filename
from pygments.token import Comment, Keyword, Name, Number, Operator, String
from pygments.util import ClassNotFound
from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
)
from PySide6.QtWidgets import QPlainTextDocumentLayout, QPlainTextEdit, QTextEdit, QWidget

from .style import MINT

K, MOD = Qt.Key, Qt.KeyboardModifier
PALETTE = [
    (Comment, "#779689"),
    (Keyword, "#c597ec"),
    (Name.Function, "#8fc3ff"),
    (Name.Class, "#80d4cc"),
    (String, "#b2d896"),
    (Number, "#edb686"),
    (Name.Builtin, "#7acfc3"),
    (Operator, "#89c4d4"),
]


def units(text: str) -> int:
    # Qt cursor offsets count UTF-16 code units, including both halves of non-BMP characters.
    return len(text.encode("utf-16-le")) // 2


class Colorizer(QSyntaxHighlighter):
    def __init__(self, editor):
        super().__init__(editor.document())
        self.lexer = None
        self.diff = False
        self.formats = []
        for token, color in PALETTE:
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            self.formats.append((token, fmt))

    def configure(self, path: str, length: int):
        self.diff = path.endswith(".diff")
        self.lexer = None
        if length > 140000 or self.diff or not path:
            return
        try:
            self.lexer = get_lexer_for_filename(path, stripnl=False, ensurenl=False)
        except ClassNotFound:
            pass

    def highlightBlock(self, text: str):
        if self.diff:
            color = {"+": "#90e3ba", "-": "#f7a0a0", "@": "#8bbfff"}.get(text[:1])
            if color:
                self.setFormat(0, units(text), QColor(color))
        elif self.lexer is not None and 0 < len(text) < 1800:
            pos = 0
            for _, kind, value in self.lexer.get_tokens_unprocessed(text):
                size = units(value)
                for group, fmt in self.formats:
                    if kind in group:
                        self.setFormat(pos, size, fmt)
                        break
                pos += size


class LineArea(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def sizeHint(self):
        return QSize(self.editor.margin(), 0)

    def paintEvent(self, event):
        self.editor.paint_lines(event.rect())

    def mousePressEvent(self, event):
        e = self.editor
        if event.button() == Qt.MouseButton.LeftButton:
            cur = e.cursorForPosition(event.position().toPoint())
            n = cur.blockNumber() + e.base
            if not event.modifiers() & MOD.ShiftModifier:
                e.anchor = n
            e.select(min(e.anchor, n), max(e.anchor, n), center=False)
            e.setFocus()


class Code(QPlainTextEdit):
    range_changed = Signal(int, int)

    def __init__(self, *, numbered=True):
        super().__init__()
        self.base = self.anchor = 1
        self.numbered = numbered
        self.setObjectName("code")
        self.setReadOnly(True)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setFont(QFont("Consolas", 11))
        self.setStyleSheet(
            "QPlainTextEdit#code {font-family:Consolas,'Microsoft YaHei UI',monospace; font-size:14px;}"
        )
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self.document().setDocumentMargin(8)
        self.gutter = LineArea(self)
        self.gutter.setVisible(numbered)
        self.colors = Colorizer(self)
        self.blockCountChanged.connect(self.update_margin)
        self.updateRequest.connect(self.update_area)
        self.cursorPositionChanged.connect(self.update_selection)
        self.selectionChanged.connect(self.update_selection)
        self.update_margin()

    def load(self, value: str, path="", first=1):
        self.base = self.anchor = first
        self.colors.configure(path, len(value))
        self.setPlainText(value)
        self.update_margin()
        self.update_selection()

    def margin(self):
        digits = len(str(self.base + self.blockCount() - 1))
        return self.fontMetrics().horizontalAdvance("9") * max(3, digits) + 17 if self.numbered else 0

    def update_margin(self):
        self.setViewportMargins(self.margin(), 0, 0, 0)
        area = self.contentsRect()
        self.gutter.setGeometry(QRect(area.left(), area.top(), self.margin(), area.height()))

    def update_area(self, rect, dy):
        if dy:
            self.gutter.scroll(0, dy)
        else:
            self.gutter.update(0, rect.y(), self.margin(), rect.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_margin()

    def paint_lines(self, area):
        painter = QPainter(self.gutter)
        painter.fillRect(area, QColor("#151a20"))
        block = self.firstVisibleBlock()
        first, last = self.selected()
        while block.isValid():
            y = int(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
            if y > area.bottom():
                break
            n = block.blockNumber() + self.base
            if block.isVisible():
                painter.setPen(QColor(MINT if first <= n <= last else "#748396"))
                painter.drawText(
                    0,
                    y,
                    self.margin() - 9,
                    self.fontMetrics().height(),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    str(n),
                )
            block = block.next()
        painter.end()

    def selected(self):
        cursor = self.textCursor()
        start, end = cursor.selectionStart(), cursor.selectionEnd()
        a = self.document().findBlock(start).blockNumber()
        b = self.document().findBlock(max(start, end - 1)).blockNumber()
        return self.base + a, self.base + b

    def update_selection(self):
        extra = QTextEdit.ExtraSelection()
        extra.format.setBackground(QColor("#1c2b36"))
        extra.format.setProperty(QTextFormat.Property.FullWidthSelection, True)
        extra.cursor = self.textCursor()
        extra.cursor.clearSelection()
        self.setExtraSelections([extra] if self.numbered else [])
        self.gutter.update()
        self.range_changed.emit(*self.selected())

    def select(self, first, last=None, *, center=True):
        a = self.document().findBlockByNumber(first - self.base)
        b = self.document().findBlockByNumber((last or first) - self.base)
        if not a.isValid() or not b.isValid():
            return False
        cursor = QTextCursor(a)
        cursor.setPosition(b.position() + b.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cursor)
        if center:
            self.centerCursor()
            self.horizontalScrollBar().setValue(0)
        return True


class Composer(QPlainTextEdit):
    attachment = Signal(str)
    submitted = Signal()
    complete = Signal()
    accept_suggestion = Signal()
    preview = Signal()
    stopped = Signal()
    focused = Signal(bool)

    def __init__(self):
        super().__init__()
        self.setObjectName("composerText")
        self.preedit = False
        self.drafting = self.offer = False
        self.parked = None
        self.setMinimumHeight(68)
        self.setMaximumHeight(180)
        self.setTabChangesFocus(True)
        self.textChanged.connect(self.adjust)
        self.adjust()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        files = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if files:
            self.attachment.emit(files[0] if len(files) == 1 else "")
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    def begin_reply(self):
        """Reuse the composer without disturbing the draft's undo stack or cursor."""
        doc = self.document()
        doc.setParent(self)
        self.parked = doc, self.textCursor(), self.verticalScrollBar().value()
        reply = QTextDocument(self)
        reply.setDocumentLayout(QPlainTextDocumentLayout(reply))
        self.setDocument(reply)
        self.setFocus()

    def end_reply(self):
        reply = self.document()
        doc, cursor, scroll = self.parked
        self.setDocument(doc)
        self.setTextCursor(cursor)
        self.verticalScrollBar().setValue(scroll)
        self.parked = None
        reply.deleteLater()
        self.setFocus()

    def adjust(self):
        count = max(self.blockCount(), int(self.document().size().height()))
        self.setFixedHeight(
            min(
                290 if self.drafting else 162,
                max(88 if self.drafting else 68, 17 + count * self.fontMetrics().lineSpacing()),
            )
        )

    def set_drafting(self, active):
        self.drafting = active
        self.setTabChangesFocus(not (active or self.offer))
        self.setStyleSheet(
            "QPlainTextEdit#composerText{font-family:Consolas,'Microsoft YaHei UI',monospace;}"
            if active
            else ""
        )
        self.adjust()

    def set_offer(self, enabled):
        self.offer = enabled
        self.setTabChangesFocus(not (self.drafting or self.offer))

    def event(self, event):
        if (
            event.type() == event.Type.KeyPress
            and event.key() == K.Key_Tab
            and not event.modifiers()
            and self.offer
            and not self.preedit
        ):
            self.accept_suggestion.emit()
            return True
        return super().event(event)

    def raw(self):
        return self.document().toRawText().replace("\u2029", "\n")

    def apply(self, proposal, base):
        proposal.apply(self.raw(), base)
        start = self.document().findBlockByNumber(proposal.first - base)
        end = self.document().findBlockByNumber(proposal.last - base)
        cursor = QTextCursor(start)
        cursor.setPosition(end.position() + end.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        cursor.beginEditBlock()
        cursor.insertText(proposal.after)
        cursor.endEditBlock()
        self.setTextCursor(cursor)
        self.setFocus()

    def inputMethodEvent(self, event):
        self.preedit = bool(event.preeditString())
        super().inputMethodEvent(event)

    def keyPressEvent(self, event):
        if not self.preedit:
            if event.modifiers() & MOD.ControlModifier:
                if event.key() in (K.Key_Enter, K.Key_Return):
                    self.complete.emit()
                    return
                if event.key() == K.Key_S:
                    self.preview.emit()
                    return
            if (
                (not self.drafting or self.parked)
                and event.key() in (K.Key_Enter, K.Key_Return)
                and not event.modifiers() & MOD.ShiftModifier
            ):
                if not event.isAutoRepeat():
                    self.submitted.emit()
                return
            if event.key() == K.Key_Escape:
                self.stopped.emit()
                return
        super().keyPressEvent(event)

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focused.emit(True)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.preedit = False
        self.focused.emit(False)
