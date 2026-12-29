"""Desktop startup. No HTTP server, browser runtime or Node process."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from ..cli import get_project, parser, selection
from ..config import CoderError, require, settings, source_root, state
from ..intent import file_hint
from ..remote import site_for
from ..workspace import Local
from .style import setup
from .window import Window


def launch(args=None):
    if args is None:
        args = parser().parse_args(["gui", *sys.argv[1:]])
    if os.name == "nt":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Coder.Workbench.Native")
    app = QApplication.instance() or QApplication(["Coder"])
    setup(app)
    try:
        site = site_for(args.site) if args.site and not args.folder else None
        choose = bool(site and site.choose and args.command == "gui")
        if (
            getattr(sys, "frozen", False)
            and args.command == "gui"
            and not (args.site or args.project or args.source or args.folder)
        ):
            recent = settings(True).get("last")
            if recent and Path(recent).is_dir():
                args.project = recent
            else:
                empty = state() / "workspace"
                empty.mkdir(exist_ok=True)
                args.project = str(empty)
        project = Local(source_root() or Path.cwd()) if choose else get_project(args)
        samples = getattr(args, "profile", None)
        require(not samples or not args.site, "请为本机项目导入采样。")
        win = Window(project, session=getattr(args, "session", None) or "")
        if not site and not samples and args.command == "gui" and not args.session:
            win.toggle_side()
        win.show()
        if choose:
            win.open_site(site)
        elif args.command == "write":
            sel = selection(project, args.selection)
            win.explorer.display(sel.source, sel.first, sel.last)
            QTimer.singleShot(0, lambda: win.open_draft(sel))
        elif samples:
            win.focus()
            win.explorer.start_scan(samples)
        elif getattr(args, "source", False):
            win.explorer.reveal("src/coder/__main__.py")
        elif target := getattr(args, "open_file", None):
            hint = file_hint(target)
            if hint:
                win.explorer.reveal(hint.path, hint.first, hint.last)
            else:
                win.explorer.reveal(target)
    except (CoderError, OSError) as exc:
        QMessageBox.warning(None, "Coder", str(exc))
        return 1
    return app.exec()
