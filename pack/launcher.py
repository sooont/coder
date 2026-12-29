"""Entry point for the frozen desktop and its companion CLI."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def verify_desktop():
    """Exercise the frozen app without using a real project, connection or desktop session."""
    import tempfile

    for key in tuple(os.environ):
        if key.startswith("CODER_"):
            del os.environ[key]
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QPlainTextEdit

    from coder import accelerator, symbols
    from coder.config import asset
    from coder.gui import Window
    from coder.gui.style import setup
    from coder.workspace import Local

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        os.environ["CODER_HOME"] = str(root / "profile")
        project = root / "sample"
        project.mkdir()
        path = project / "check.py"
        body = "def identity(value):\n    return value\n"
        path.write_text(body, encoding="utf-8")
        if not accelerator.library() or not asset("reader.py").is_file():
            raise RuntimeError("Missing desktop resources or native accelerator")
        for lang in symbols.EXTENSIONS:
            symbols.parse("", lang)
        if symbols.parse(body, "python")[0].name != "identity":
            raise RuntimeError("Python parser unavailable")
        app = QApplication.instance() or QApplication(["Coder"])
        setup(app)
        window = Window(Local(project))
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.toggle_side()
        window.show()
        app.processEvents()
        writers = [e for e in window.findChildren(QPlainTextEdit) if not e.isReadOnly()]
        if writers != [window.input] or window.input.raw() or app.windowIcon().isNull():
            raise RuntimeError("Unexpected initial desktop state")
        window.input.insertPlainText("print（ab)")
        window.submit()
        if "print(ab)" not in window.transcript.messages[-1][1] or window.input.raw():
            raise RuntimeError("Local edit failed")
        window.close()
        app.processEvents()
        if path.read_text(encoding="utf-8") != body:
            raise RuntimeError("Smoke test modified source files")
    return 0


def run():
    args = sys.argv[1:]
    if args == ["--self-test"]:
        return verify_desktop()
    cli = Path(sys.executable).stem.casefold() == "coder-cli"
    if cli or args[:1] == ["--cli"]:
        from coder.cli import main

        return main(args if cli else args[1:])

    from coder.gui import launch

    return launch()


if __name__ == "__main__":
    from multiprocessing import freeze_support

    freeze_support()
    raise SystemExit(run())
