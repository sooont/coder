"""Read-only source preview and the shared chat composer."""

from __future__ import annotations

import re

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
    toggle_edit = Signal()
    accept_suggestion = Signal()
    undo_draft = Signal()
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

    def set_drafting(self, active, source=""):
        self.drafting = active
        self.source_text = source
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
            and not self.preedit
        ):
            if self.offer:
                self.accept_suggestion.emit()
                return True
            if self.drafting and not self.parked and self._name_tab():
                return True
        return super().event(event)

    def _name_tab(self):
        """Handle Tab on a name. Leave ambiguous prefixes untouched."""
        cursor = self.textCursor()
        if cursor.hasSelection():
            return False
        left = QTextCursor(cursor)
        left.movePosition(QTextCursor.MoveOperation.StartOfBlock, QTextCursor.MoveMode.KeepAnchor)
        text = left.selectedText()
        prefix = re.search(r"\b[A-Za-z_]\w{2,}\Z", text)
        if not prefix:
            return False
        if re.match(r"\w", cursor.block().text()[len(text) :]):
            return True
        # Start the search with the literal prefix so long files can skip non-matches.
        pattern = re.compile(prefix[0] + r"(\w+)")
        suffix = ""
        for source in (self.raw(), self.source_text):
            for match in pattern.finditer(source):
                if match.start() and re.match(r"\w", source[match.start() - 1]):
                    continue
                if suffix and suffix != match[1]:
                    return True
                suffix = match[1]
        if suffix:
            cursor.beginEditBlock()
            cursor.insertText(suffix)
            cursor.endEditBlock()
            self.setTextCursor(cursor)
        return True

    def raw(self):
        return self.document().toRawText().replace("\u2029", "\n")

    def draft_text(self):
        if self.parked:
            return self.parked[0].toRawText().replace("\u2029", "\n")
        return self.raw()

    def apply(self, proposal, base, target=None):
        proposal.apply(self.draft_text(), base)
        document = self.parked[0] if self.parked else self.document()
        start = document.findBlockByNumber(proposal.first - base)
        end = document.findBlockByNumber(proposal.last - base)
        cursor = QTextCursor(start)
        cursor.setPosition(end.position() + end.length() - 1, QTextCursor.MoveMode.KeepAnchor)
        cursor.beginEditBlock()
        cursor.insertText(proposal.after)
        cursor.endEditBlock()
        if self.parked:
            if target:
                # Further commands stay inside the same user-highlighted rows.
                delta = proposal.after.count("\n") - proposal.before.count("\n")
                first = document.findBlockByNumber(target[0] - base)
                last = document.findBlockByNumber(target[1] - base + delta)
                cursor.setPosition(first.position())
                cursor.setPosition(last.position() + last.length() - 1, cursor.MoveMode.KeepAnchor)
            self.parked = document, cursor, self.parked[2]
        else:
            self.setTextCursor(cursor)
        self.setFocus()

    def inputMethodEvent(self, event):
        self.preedit = bool(event.preeditString())
        super().inputMethodEvent(event)

    def _move_rows(self, up):
        """Swap the selected rows with their neighbour in one undo step."""
        c = self.textCursor()
        doc = self.document()
        start, end = c.selectionStart(), c.selectionEnd()
        first, last = doc.findBlock(start), doc.findBlock(max(start, end - 1))
        if up:
            first = first.previous()
        else:
            last = last.next()
        if not first.isValid() or not last.isValid():
            return
        # Block lengths and cursor offsets both count UTF-16 units, including the break.
        delta = -first.length() if up else last.length()
        anchor, position = c.anchor() + delta, c.position() + delta
        c.setPosition(first.position())
        c.setPosition(last.position() + last.length() - 1, c.MoveMode.KeepAnchor)
        rows = c.selectedText().split("\u2029")
        rows = rows[1:] + rows[:1] if up else rows[-1:] + rows[:-1]
        c.beginEditBlock()
        c.insertText("\n".join(rows))
        c.endEditBlock()
        limit = doc.characterCount() - 1
        c.setPosition(min(anchor, limit))
        c.setPosition(min(position, limit), c.MoveMode.KeepAnchor)
        self.setTextCursor(c)

    def keyPressEvent(self, event):
        if not self.preedit:
            if (
                self.drafting
                and not self.parked
                and event.modifiers() == MOD.AltModifier
                and event.key() in (K.Key_Up, K.Key_Down)
            ):
                self._move_rows(event.key() == K.Key_Up)
                return
            if event.modifiers() & MOD.ControlModifier:
                if event.key() == K.Key_E and event.modifiers() == MOD.ControlModifier:
                    self.toggle_edit.emit()
                    return
                if event.key() == K.Key_Z and self.parked and not self.raw():
                    self.undo_draft.emit()
                    return
                if event.key() in (K.Key_Enter, K.Key_Return):
                    self.complete.emit()
                    return
                if event.key() == K.Key_S:
                    self.preview.emit()
                    return
            if event.key() in (K.Key_Enter, K.Key_Return):
                if event.modifiers() & MOD.ShiftModifier:
                    # Qt's soft break is U+2028, not a source code newline.
                    self.insertPlainText("\n")
                    return
                if not self.drafting or self.parked:
                    if not event.isAutoRepeat():
                        self.submitted.emit()
                    return
                cursor = self.textCursor()
                cursor.setPosition(cursor.selectionStart())
                if cursor.atBlockEnd():
                    indent = re.match(r"[ \t]+(?=\S)", cursor.block().text())
                    if indent:
                        self.insertPlainText("\n" + indent[0])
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
