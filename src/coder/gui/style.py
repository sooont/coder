"""A compact dark Qt Widgets theme shared by the workbench and review window."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..config import asset

MINT, TEXT, SUBTLE = "#80e5c9", "#ebebec", "#b7b7bc"
STROKES = {
    "compose": "M13 5H5a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8 M10 14l1-4 8-8 3 3-8 8-4 1z",
    "command": "M9 9V6a3 3 0 1 0-3 3h12a3 3 0 1 0-3-3v12a3 3 0 1 0 3-3H6a3 3 0 1 0 3 3V9",
    "folder": "M3 6V4h7l2 3h9v12H3z M3 10h18",
    "file": "M6 3h8l4 4v14H6z M14 3v5h4 M9 12h6 M9 16h5",
    "ask": "M4 5h16v12H9l-5 4z M8 9h8 M8 13h5",
    "add": "M12 5v14M5 12h14",
    "send": "M12 19V5M5 12l7-7 7 7",
    "stop": "M6 6h12v12H6z",
    "pencil": "M4 20l1-5L16 4l4 4L9 19z M13 7l4 4",
    "copy": "M9 9h11v12H9z M15 6V3H4v12h2",
    "left": "M15 5l-7 7 7 7",
    "leftpane": "M3 4h18v16H3z M9 4v16",
    "rightpane": "M3 4h18v16H3z M15 4v16",
    "arrow": "M4 12h15m-6-6 6 6-6 6",
    "chevron": "M6 9l6 6 6-6",
    "close": "M6 6l12 12M18 6L6 18",
    "find": "M17 10a7 7 0 1 0-14 0 7 7 0 1 0 14 0 M15 15l6 6",
    "model": "M5 5h14v14H5z M9 9h6v6H9z M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3M19 9h3m-3 6h3",
    "pulse": "M2 12h5l3-8 4 16 3-8h5",
    "target": "M21 12a9 9 0 1 0-18 0 9 9 0 1 0 18 0 M16 12a4 4 0 1 0-8 0 4 4 0 1 0 8 0",
    "settings": "M4 7h4M12 7h8M4 17h8M16 17h4 M8 5h4v4H8z M12 15h4v4h-4z",
    "lock": "M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3 M12 14v3",
    "refresh": "M20 10a8 8 0 0 0-14-4L3 9M3 4v5h5M4 14a8 8 0 0 0 14 4l3-3M21 20v-5h-5",
    "link": "M9 14l6-6 M7 10l-2 2a5 5 0 0 0 7 7l2-2M10 7l2-2a5 5 0 0 1 7 7l-2 2",
    "check": "M4 12l5 5L20 6",
    "code": "M8 6l-6 6 6 6 M16 6l6 6-6 6 M14 3l-4 18",
    "git": "M6 7v10 M18 7v3q0 4-5 4H6 M8 5a2 2 0 1 1-4 0 2 2 0 1 1 4 0 M8 19a2 2 0 1 1-4 0 2 2 0 1 1 4 0 M20 5a2 2 0 1 1-4 0 2 2 0 1 1 4 0",
    "server": "M3 4h18v6H3zM3 14h18v6H3zM7 7h1m-1 10h1",
    "undo": "M4 10h10a6 6 0 0 1 0 12 M9 5l-5 5 5 5",
}

CSS = """
QWidget { color: #ebebec; font-size: 14px; }
QMainWindow, QDialog, QMessageBox, QWidget#window, QWidget#bar { background: #202022; }
QWidget#sidebar, QWidget#explorer { background: #18181a; }
QFrame#bubble { background:#303033; border-radius:16px; }
QFrame#panel { background: #1c2128; border: 1px solid #303944; border-radius: 10px; }
QFrame#composer { background: #2b2b2e; border: 1px solid #414145; border-radius: 20px; }
QFrame#composer[active="true"] { border-color:#59595e; }
QFrame#hint { background:#192d2b; border:1px solid #2b554b; border-radius:9px; }
QFrame#line { background:#303033; max-height:1px; min-height:1px; }
QLabel { background: transparent; }
QLabel#small { font-size:12px; color:#a3a3ab; }
QLabel#muted { color:#b3b3b9; font-size:13px; }
QLabel#section { color:#99999f; font-size:12px; padding-left:9px; }
QLabel#title { font-weight:600; font-size:14px; }
QLabel#brand { font-size:18px; font-weight:600; }
QLabel#author { font-size:14px; font-weight:600; }
QLabel#hero { font-size:27px; font-weight:600; color:#f5f5f6; }
QLabel#mint { color:#79e7c1; font-weight:600; }
QLabel#status { color:#79e7c1; font-size:12px; }
QLabel#warning { color:#eac38b; font-size:13px; }
QLabel#codeTitle { font-size:13px; color:#c4d9ee; font-weight:600; }
QLabel#key { background:#2a313b; color:#b9cedf; padding:4px 7px; border-radius:5px; font-size:12px; }
QPushButton { border:none; background:transparent; color:#d7d7da; padding:7px 10px; border-radius:8px; }
QPushButton:hover { background:#333336; color:white; }
QPushButton:pressed { background:#3b3b3f; }
QPushButton:disabled { color:#647181; }
QPushButton#outline { border:1px solid #34404d; background:#20262e; }
QPushButton#outline:hover { border-color:#598376; background:#242e36; }
QPushButton#nav, QPushButton#project, QPushButton#new { text-align:left; padding:8px 9px; }
QPushButton#project { background:#272729; color:#efeff1; }
QPushButton#project:hover { background:#323234; }
QPushButton#new { color:#f4f4f4; font-weight:600; }
QPushButton#chip { color:#99e8cf; background:#263e38; padding:6px 10px; font-size:13px; }
QPushButton#chip:hover { background:#2c4842; }
QPushButton#crumb { font-size:13px; color:#bdbdc3; padding:5px; }
QPushButton#quick { font-size:13px; border:1px solid #3e3e42; color:#d1d1d6; padding:8px 13px; border-radius:16px; }
QPushButton#access, QPushButton#evidence { font-size:12px; color:#b9b9c0; padding:4px 7px; }
QPushButton#evidence { background:#2a2a2d; }
QPushButton#evidence:hover { background:#38383c; }
QPushButton#primary { background:#7ae7c3; color:#0e2721; font-weight:600; padding:8px 14px; }
QPushButton#primary:hover { background:#a1f3d8; }
QPushButton#primary:disabled { background:#2d4641; color:#789c92; }
QPushButton#send { background:#f3f3f4; border-radius:17px; padding:3px; }
QPushButton#send:hover { background:#d7d7db; }
QPushButton#icon { padding:5px; }
QPushButton#link { color:#7ee5c3; padding:5px 6px; font-size:13px; }
QLineEdit, QComboBox, QSpinBox { border:1px solid #333e49; border-radius:7px; padding:7px 9px;
                                background:#191f26; selection-background-color:#305c58; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus { border-color:#558e80; }
QComboBox::drop-down { border:none; width:18px; }
QComboBox QAbstractItemView { background:#232c36; selection-background-color:#30564e; }
QPlainTextEdit, QTextBrowser, QTextEdit, QAbstractScrollArea, QScrollArea { border:0; background:transparent;
                         selection-background-color:#365878; selection-color:#fff; }
QPlainTextEdit#composerText { background:transparent; color:#f2f6fa; font-size:15px; padding:3px; }
QPlainTextEdit#code { background:#12161b; color:#d8e2ed; border:0; }
QTreeView, QListWidget { border:0; background:transparent; outline:0; }
QTreeView::item, QListWidget::item { padding:5px 4px; border-radius:5px; }
QTreeView::item:hover, QListWidget::item:hover { background:#272729; }
QTreeView::item:selected, QListWidget::item:selected { background:#333336; color:#f2f2f2; }
QTabWidget::pane { border:0; border-top:1px solid #2b333e; top:-1px; }
QTabBar::tab { background:transparent; color:#91a1b3; padding:14px 10px; margin:0px 2px; border-bottom:2px solid transparent; }
QTabBar::tab:selected { color:#7fe7c4; border-bottom:2px solid #78e3bc; }
QTabBar::tab:hover { color:#d0fbec; }
QSplitter::handle { background:#313134; }
QSplitter::handle:hover { background:#4a7b6e; }
QToolTip, QMenu { background:#242c37; border:1px solid #415062; color:#ecf2fa; padding:6px; }
QMenu::item { padding:8px 19px; }
QMenu::item:selected { background:#31534d; border-radius:5px; }
QMenu::separator { height:1px; background:#39434d; margin:5px; }
QScrollBar:vertical { width:9px; background:transparent; }
QScrollBar:horizontal { height:9px; background:transparent; }
QScrollBar::handle { background:#3b4552; border-radius:4px; min-height:32px; min-width:32px; }
QScrollBar::handle:hover { background:#647282; }
QScrollBar::add-line, QScrollBar::sub-line { width:0; height:0; }
QScrollBar::add-page, QScrollBar::sub-page { background:transparent; }
QCheckBox { spacing:8px; }
QDialogButtonBox QPushButton { background:#2a3642; min-width:64px; }
"""


def setup(app: QApplication):
    app.setApplicationName("Coder")
    app.setApplicationDisplayName("Coder")
    app.setStyle("Fusion")
    family = next(
        (
            s
            for s in ("Microsoft YaHei UI", "PingFang SC", "Noto Sans CJK SC")
            if s in QFontDatabase.families()
        ),
        app.font().family(),
    )
    app.setFont(QFont(family, 10))
    app.setWindowIcon(QIcon(str(asset("coder.ico"))))
    palette = app.palette()
    role = palette.ColorRole
    for key, value in [
        (role.Window, "#202022"),
        (role.Base, "#262628"),
        (role.Button, "#252d36"),
        (role.ButtonText, TEXT),
        (role.Text, TEXT),
        (role.WindowText, TEXT),
        (role.PlaceholderText, "#a1a1a9"),
        (role.Highlight, "#375b72"),
        (role.Link, MINT),
    ]:
        palette.setColor(key, QColor(value))
    app.setPalette(palette)
    app.setStyleSheet(CSS)


@lru_cache(maxsize=96)
def icon(name: str, color: str = SUBTLE):
    if name == "brand":
        src = asset("coder.svg").read_bytes()
    else:
        src = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
            f'stroke="{color}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="{STROKES[name]}"/></svg>'
        ).encode()
    paint = QSvgRenderer(QByteArray(src))
    px = QPixmap(72, 72)
    px.fill(Qt.GlobalColor.transparent)
    painter = QPainter(px)
    paint.render(painter)
    painter.end()
    return QIcon(px)


def mark(name="brand", size=24, color=SUBTLE):
    w = QLabel()
    w.setPixmap(icon(name, color).pixmap(QSize(size, size), 2))
    w.setFixedSize(size, size)
    return w


def button(text="", action=None, symbol=None, style="", hint="", *, color=SUBTLE):
    w = QPushButton(text)
    w.setObjectName(style or ("icon" if not text else ""))
    w.setAutoDefault(False)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    if symbol:
        w.setIcon(icon(symbol, color))
        w.setIconSize(QSize(18, 18))
    if not text and style != "chip":
        w.setFixedSize(30, 30)
    if hint:
        w.setToolTip(hint)
    w.setAccessibleName(text or hint)
    if action:
        w.clicked.connect(lambda _=False: action())
    return w


def label(text="", style="", wrap=False):
    w = QLabel()
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setText(str(text))
    w.setObjectName(style)
    w.setWordWrap(wrap)
    w.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
    return w


class ElidedLabel(QLabel):
    def __init__(self, text="", style=""):
        super().__init__()
        self.setObjectName(style)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setText(self, text):
        self.full = text
        self.setToolTip(text)
        super().setText(self.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, self.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.setText(self.full)


def pane(*, horizontal=False, style="", pad=0, gap=8, frame=False):
    w = QFrame() if frame else QWidget()
    w.setObjectName(style)
    l = QHBoxLayout(w) if horizontal else QVBoxLayout(w)
    m = (pad,) * 4 if isinstance(pad, int) else pad
    l.setContentsMargins(*m)
    l.setSpacing(gap)
    return w, l


def row(parent, *children, gap=6):
    box, layout = pane(horizontal=True, gap=gap)
    for child in children:
        if child is None:
            layout.addStretch()
        elif isinstance(child, tuple):
            layout.addWidget(*child)
        else:
            layout.addWidget(child)
    parent.addWidget(box)
    return box


def line():
    w = QFrame()
    w.setObjectName("line")
    w.setFixedHeight(1)
    return w


def clip(value, cap=30):
    return value if len(value) <= cap else value[: cap - 1] + "…"
