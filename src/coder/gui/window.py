"""Main application window. Navigation originates only in user input or explicit clicks."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QSizePolicy,
    QSplitter,
)

from .. import __version__, chat, documents, repository
from ..actions import Confirmation
from ..config import CoderError, save_settings, settings, source_root
from ..guards import protect, release
from ..history import History
from ..intent import OPEN, file_hint, navigate, source_question
from ..profiles import MODES, connection
from ..remote import Remote, sites
from ..tasks import direct_task, status_request
from ..workspace import Local
from .dialogs import ModelForm
from .draft import DraftController, shortcut
from .editor import Composer
from .explorer import DATA, Explorer
from .jobs import Jobs
from .style import MINT, ElidedLabel, button, clip, icon, label, line, mark, pane, row
from .transcript import Transcript


class Window(QMainWindow):
    def __init__(self, project, *, history=None, session=""):
        super().__init__()
        screen = QApplication.primaryScreen().availableGeometry()
        self.setMinimumSize(885, 570)
        self.resize(min(1370, screen.width() - 50), min(865, screen.height() - 64))
        self.jobs = Jobs(self)
        self.history = history or History()
        self.project = self.last_local = None
        self.profile = self.ref = self.overview = None
        self.mode = "default"
        self.session = ""
        self.turns = []
        self.pending = ""
        self.local_details = None
        self.when_ready = ""
        self.include = False
        self.repo = False
        self.full = False
        self.approval = None
        self.outline_only = False
        self.available = []
        self.settings_form = None
        self.auto_folded = False
        self.path_source = source_root()
        self.build()
        self.shortcuts()
        self.configure()
        self.set_project(project, session=session)
        self.input.setFocus()

    @property
    def binding(self):
        return self.profile.binding if self.profile else ""

    @property
    def busy(self):
        return "ask" in self.jobs.current or "review" in self.jobs.current

    def build(self):
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(1)
        self.split.setChildrenCollapsible(False)
        self.setCentralWidget(self.split)
        self.sidebar, self.side = pane(style="sidebar", pad=(12, 13, 12, 14), gap=6)
        self.sidebar.setMinimumWidth(202)
        self.sidebar.setMaximumWidth(310)
        self.split.addWidget(self.sidebar)
        row(
            self.side,
            mark("brand", 23),
            label("Coder", "brand"),
            None,
            button("", self.toggle_side, "leftpane", hint="收起会话栏    Ctrl+B"),
        )
        self.side.addSpacing(9)
        self.new_btn = button("新对话", self.new_chat, "compose", "new", "新对话    Ctrl+N")
        row(
            self.side,
            (self.new_btn, 1),
            button("", self.commands, "command", hint="命令菜单    Ctrl+K"),
        )
        self.side.addWidget(button("搜索对话", self.toggle_history_filter, "find", "nav"))
        self.side.addSpacing(14)
        row(
            self.side,
            label("项目", "section"),
            None,
            button("", self.choose_local, "add", hint="打开本机项目   Ctrl+O"),
        )
        self.project_btn = button(
            "选择项目", self.project_menu, "folder", "project", "切换项目    Ctrl+O"
        )
        self.project_btn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.side.addWidget(self.project_btn)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("搜索历史问题")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self.refresh_history)
        self.filter.hide()
        self.side.addSpacing(9)
        self.side.addWidget(label("最近对话", "section"))
        self.side.addWidget(self.filter)
        self.sessions = QListWidget()
        self.sessions.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sessions.setIconSize(QSize(15, 15))
        self.sessions.itemClicked.connect(self.open_session)
        self.sessions.itemActivated.connect(self.open_session)
        self.side.addWidget(self.sessions, 1)
        self.side.addWidget(button("Coder 源码", self.open_source, "code", "nav"))
        self.side.addWidget(button("模型设置", self.configure_dialog, "settings", "nav"))
        self.side.addWidget(button("检查更新", self.check_updates, "refresh", "nav", hint="Ctrl+Alt+U"))
        self.side.addWidget(line())
        modelbox, ml = pane(horizontal=True, gap=10, pad=(3, 3, 0, 3))
        ml.addWidget(mark("model", 22))
        details, meta = pane(gap=3)
        self.model_name = label("未配置模型", "codeTitle")
        self.model_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        meta.addWidget(self.model_name)
        self.runtime = label(f"Python  ·  {__version__}", "small")
        meta.addWidget(self.runtime)
        ml.addWidget(details, 1)
        ml.addWidget(button("", self.configure_dialog, "arrow", hint="修改连接"))
        self.side.addWidget(modelbox)

        self.center, self.main = pane(style="window", gap=0)
        self.center.setMinimumWidth(425)
        self.split.addWidget(self.center)
        bar, top = pane(horizontal=True, style="bar", pad=(18, 9, 18, 9))
        bar.setFixedHeight(54)
        self.restore_side = button("", self.toggle_side, "leftpane", hint="展开会话栏    Ctrl+B")
        self.restore_side.hide()
        top.addWidget(self.restore_side)
        self.crumb = button("项目", self.project_menu, "folder", "crumb", "切换项目")
        self.crumb.setMaximumWidth(190)
        top.addWidget(self.crumb)
        top.addWidget(label(" / ", "small"))
        self.heading = ElidedLabel("新对话", "title")
        self.heading.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        top.addWidget(self.heading, 1)
        top.addWidget(button("", self.find, "find", hint="查找文件    Ctrl+P"))
        top.addWidget(button("", self.changes, "git", hint="查看改动"))
        top.addWidget(button("", self.focus, "pulse", hint="分析热点"))
        top.addWidget(button("", self.configure_dialog, "settings", hint="模型设置    Ctrl+,"))
        top.addWidget(button("", self.toggle_right, "rightpane", hint="切换项目面板    Ctrl+Alt+B"))
        self.main.addWidget(bar)
        self.transcript = Transcript()
        self.transcript.occupied.connect(self.stage)
        self.transcript.reference.connect(self.reveal_ref)
        self.main.addWidget(self.transcript, 1)
        self.composer_ui()
        self.explorer = Explorer()
        self.explorer.samples_changed.connect(self.show_context)
        self.explorer.loaded.connect(self.on_root)
        self.explorer.load_failed.connect(self.root_failed)
        self.explorer.opened.connect(self.on_open)
        self.explorer.notice.connect(self.notice)
        self.explorer.draft.connect(self.open_draft)
        self.explorer.guard_request.connect(self.guard_selection)
        self.explorer.undo_request.connect(
            lambda: self.notice(
                "撤回刚才确认的写入？",
                [("取消", self.dismiss_notice), ("确认撤回", self.explorer.undo)],
            )
        )
        self.explorer.quote.connect(self.attach)
        self.explorer.returned.connect(self.return_local)
        self.explorer.discuss.connect(self.fill)
        self.split.addWidget(self.explorer)
        self.split.setSizes([240, 780, 350])
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 0)
        self.explorer.hide()

    def composer_ui(self):
        self.before, _ = pane()
        self.main.addWidget(self.before, 9)
        rail, across = pane(horizontal=True, gap=0)
        self.main.addWidget(rail)
        self.after, _ = pane()
        self.main.addWidget(self.after, 12)
        across.addStretch(1)
        footer, body = pane(pad=(22, 6, 22, 15), gap=8)
        footer.setMaximumWidth(820)
        across.addWidget(footer, 100)
        across.addStretch(1)
        self.hero, welcome = pane(gap=9, pad=(0, 0, 0, 16))
        welcome.addWidget(mark("brand", 38), alignment=Qt.AlignmentFlag.AlignHCenter)
        welcome.addWidget(label("Coder", "hero"), alignment=Qt.AlignmentFlag.AlignHCenter)
        body.addWidget(self.hero)
        self.notice_bar, self.notices = pane(pad=(6, 2, 6, 2), gap=5)
        body.addWidget(self.notice_bar)
        self.notice_bar.hide()
        self.notice_timeout = QTimer(self, singleShot=True, interval=8500)
        self.notice_timeout.timeout.connect(self.notice_bar.hide)
        self.compose, inner = pane(style="composer", pad=(12, 10, 12, 10), gap=4, frame=True)
        body.addWidget(self.compose)
        self.context_btn = button(
            "", self.view_context, "link", "chip", "预览本轮携带的资料", color=MINT
        )
        self.context_btn.setMinimumWidth(165)
        self.context_btn.setMaximumWidth(360)
        self.context_btn.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.context_btn.setFixedHeight(29)
        self.remove_context = button("", self.exclude, "close", hint="移除本轮资料")
        self.context_row = row(inner, self.context_btn, self.remove_context, None)
        self.context_row.hide()
        self.input = Composer()
        self.input.setAccessibleName("发消息")
        self.input.setPlaceholderText("发消息…")
        self.input.submitted.connect(self.submit)
        self.input.toggle_edit.connect(self.start_write)
        self.input.attachment.connect(self.attach_file)
        self.input.stopped.connect(self.escape)
        self.input.focused.connect(self.input_focus)
        self.input.textChanged.connect(self.input_changed)
        self.draft = DraftController(self, inner)
        inner.insertWidget(inner.count() - 1, self.input)
        self.attach_btn = button("", self.context_menu, "add", hint="引用选区或更改读取范围")
        self.mode_btn = button("标准", self.choose_mode, "settings", hint="切换当前模型的推理档位")
        self.send_btn = button("", self.send_or_stop, "send", "send", "发送    Enter", color="#161616")
        self.send_btn.setFixedSize(34, 34)
        self.send_btn.setIconSize(QSize(21, 21))
        row(inner, self.attach_btn, None, self.mode_btn, self.send_btn, gap=3)
        self.scope_label = label("", "small")
        self.scope_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.keys = label("Enter 发送    Shift+Enter 换行", "small")
        self.access_btn = button("仅对话", self.context_menu, "lock", "access", "选择可读取的资料")
        row(body, self.access_btn, (self.scope_label, 1), self.keys)

    def stage(self, occupied=None):
        if occupied is None:
            occupied = bool(self.transcript.messages)
        welcome = not occupied and not self.draft.active
        self.transcript.setVisible(not welcome)
        for item in (self.before, self.after, self.hero):
            item.setVisible(welcome)

    def shortcuts(self):
        for keys, action in (
            ("Ctrl+N", self.new_chat),
            ("Ctrl+I", self.new_chat),
            ("Ctrl+O", self.choose_local),
            ("Ctrl+P", self.find),
            ("Ctrl+B", self.toggle_side),
            ("Ctrl+Alt+B", self.toggle_right),
            ("Ctrl+E", self.start_write),
            ("Ctrl+K", self.commands),
            ("Ctrl+Alt+U", self.check_updates),
            ("Escape", self.escape),
            ("Ctrl+,", self.configure_dialog),
        ):
            shortcut(self, keys, action)

    def input_focus(self, on):
        self.compose.setProperty("active", on)
        self.compose.style().unpolish(self.compose)
        self.compose.style().polish(self.compose)

    def toggle_side(self):
        self.auto_folded = False
        hide = not self.sidebar.isHidden()
        if not hide and self.width() < 1080 and not self.explorer.isHidden():
            self.explorer.hide()
        self.sidebar.setHidden(hide)
        self.restore_side.setVisible(hide)

    def toggle_right(self):
        self.explorer.setVisible(self.explorer.isHidden())
        self.fit_panes()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "explorer"):
            self.fit_panes()

    def fit_panes(self):
        narrow = self.width() < 1080 and not self.explorer.isHidden()
        if narrow and not self.sidebar.isHidden():
            self.auto_folded = True
            self.sidebar.hide()
            self.restore_side.show()
        elif not narrow and self.auto_folded:
            self.auto_folded = False
            self.sidebar.show()
            self.restore_side.hide()

    def changes(self):
        self.explorer.show()
        self.explorer.tabs.setCurrentIndex(1)

    def toggle_history_filter(self):
        self.filter.setVisible(self.filter.isHidden())
        if self.filter.isVisible():
            self.filter.setFocus()
        else:
            self.filter.clear()

    def find(self):
        self.explorer.show()
        self.explorer.tabs.setCurrentIndex(0)
        self.explorer.search.setFocus()
        self.explorer.search.selectAll()

    def menu(self, anchor, items):
        m = QMenu(self)
        for text, callback in items:
            if not text:
                m.addSeparator()
            else:
                m.addAction(text, callback)
        m.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))
        m.deleteLater()

    def commands(self):
        self.menu(
            self.crumb,
            [
                ("新建会话    Ctrl+N", self.new_chat),
                ("切换项目", self.project_menu),
                ("查找文件    Ctrl+P", self.find),
                ("编辑选区    Ctrl+E", self.start_write),
                ("查看热点", self.focus),
                ("模型设置    Ctrl+,", self.configure_dialog),
                ("检查更新    Ctrl+Alt+U", self.check_updates),
            ],
        )

    def check_updates(self):
        from .updater import check_updates

        check_updates(self)

    def configure(self):
        try:
            self.profile = connection()
        except CoderError as exc:
            self.profile = None
            self.notice(str(exc))
        try:
            self.available = sites()
        except CoderError as exc:
            self.notice(str(exc))
        self.model_name.setText(
            clip(self.profile.name.replace(" 号", "号"), 20) if self.profile else "连接模型"
        )
        self.model_name.setToolTip(
            self.profile.model if self.profile else "填写 URL 和模型 ID 即可开始"
        )
        self.set_mode("default")
        self.mode_btn.setVisible(bool(self.profile and len(self.profile.modes) > 1))

    def configure_dialog(self):
        if self.settings_form:
            self.settings_form.dismiss()
            return
        if self.busy or self.draft.dirty:
            self.notice("请先结束本次生成或保留草稿后切换连接。")
            return
        self.was_hidden = self.explorer.isHidden()
        self.explorer.show()
        self.settings_form = ModelForm(self.profile)
        self.explorer.layout().insertWidget(0, self.settings_form)
        self.settings_form.show()
        self.settings_form.finished.connect(self.finish_settings)

    def finish_settings(self, saved):
        self.settings_form.hide()
        self.settings_form.deleteLater()
        self.settings_form = None
        self.explorer.setHidden(self.was_hidden)
        if saved:
            text = self.input.raw()
            self.configure()
            self.set_project(self.project, question=text)
            self.notice("已加载模型设置。")

    def set_mode(self, value):
        self.mode = value
        self.mode_btn.setText(MODES[value])

    def choose_mode(self):
        if not self.profile:
            return
        desc = {
            "default": "标准    常规回答",
            "low": "快速    较小推理预算",
            "check": "复核    较大推理预算",
        }
        self.menu(
            self.mode_btn,
            [(desc[key], lambda checked=False, k=key: self.set_mode(k)) for key in self.profile.modes],
        )

    def set_project(self, project, *, session="", question=""):
        if self.draft.dirty:
            self.notice("请先保存或退出当前选区，再切换项目。")
            return False
        if self.draft.selection:
            question = self.draft.saved_text
        self.stop()
        self.draft.leave()
        self.jobs.stop_all()
        self.notice_bar.hide()
        self.project = project
        self.overview = self.ref = None
        self.local_details = None
        self.when_ready = ""
        self.repo = repository.enabled(project, self.profile)
        self.full = repository.full_access(project, self.profile)
        self.outline_only = False
        self.include = self.repo or chat.automatic(project, self.profile)
        if isinstance(project, Local):
            self.last_local = project
            try:
                recents = settings(True).get("recent", [])
                path = str(project.root)
                save_settings(last=path, recent=[path] + [s for s in recents if s != path][:7])
            except (OSError, CoderError):
                self.notice("无法保存最近目录，仍可继续浏览。")
        self.setWindowTitle(f"{project.label} · Coder {__version__}")
        self.project_btn.setText(clip(project.label, 17))
        self.project_btn.setToolTip(str(project.root or project.label))
        self.crumb.setText(clip(project.label, 20))
        self.crumb.setToolTip(project.label)

        self.explorer.set_project(project)
        if project.remote:
            self.explorer.show()
        self.refresh_history()
        self.load_session(session)
        self.fill(question)
        self.show_context()
        return True

    def project_menu(self):
        entries = [
            ("打开本机文件夹…    Ctrl+O", self.choose_local),
            ("打开 Coder 源码", self.open_source),
        ]
        if self.available:
            entries.append(("", None))
        for site in self.available:
            entries.append(
                (site.name + "   ·   远程只读", lambda checked=False, s=site: self.open_site(s))
            )
        recent = settings(True).get("recent", [])
        if recent:
            entries.append(("", None))
            for value in recent:
                entries.append((clip(value, 70), lambda checked=False, v=value: self.open_local(v)))
        self.menu(self.crumb if self.sidebar.isHidden() else self.project_btn, entries)

    def choose_local(self):
        path = QFileDialog.getExistingDirectory(self, "打开项目", str(self.project.root or Path.home()))
        if path:
            self.open_local(path)

    def open_local(self, path):
        try:
            self.set_project(Local(path), question=self.input.toPlainText())
        except (CoderError, OSError) as exc:
            self.notice(str(exc))

    def open_source(self):
        if not self.path_source:
            self.notice("请使用 CODER_SOURCE 注册源码目录。")
            return
        text = self.input.toPlainText()
        if not self.set_project(
            Local(self.path_source), question="" if source_question(text) == "location" else text
        ):
            return
        self.explorer.show()
        self.explorer.reveal("src/coder/__main__.py")
        self.notice("已打开本机 Coder 源码。", [("复制路径", self.copy_source)])

    def copy_source(self):
        QApplication.clipboard().setText(str(self.path_source))
        self.notice("已复制源码路径。")

    def return_local(self):
        root = self.last_local or Local(settings(True).get("last") or self.path_source or Path.cwd())
        self.set_project(root, question=self.input.toPlainText())

    def open_site(self, site, remainder=None, hint=None):
        if self.draft.dirty:
            self.notice("请先保存或退出当前选区，再切换项目。")
            return
        if site.choose:
            self.explorer.show()
            initial = self.input.raw()

            def pick(folder):
                if self.input.raw() != initial:
                    self.use_site(site, folder, None, None)
                else:
                    self.use_site(site, folder, remainder, hint)

            self.explorer.choose_site(site, pick)
            return
        self.use_site(site, "", remainder, hint)

    def use_site(self, site, folder, remainder, hint):
        try:
            project = Remote(site, folder)
        except CoderError as exc:
            self.notice(str(exc))
            return
        question = self.input.toPlainText() if remainder is None else remainder
        if not self.set_project(project, question=question):
            return
        self.explorer.show()
        if hint:
            self.explorer.reveal(hint.path, hint.first, hint.last)

    def on_open(self, src):
        if src and self.input.parked:
            self.explorer.show_draft(self.draft.selection, self.input.draft_text())
        if src:
            self.explorer.show()
            self.fit_panes()
        if src and self.width() > 1090 and self.explorer.width() < 460:
            left = self.sidebar.width() if not self.sidebar.isHidden() else 0
            desired = min(int(self.width() * 0.41), self.width() - left - 465)
            self.split.setSizes([left, self.width() - left - desired, desired])
        if (
            src
            and self.ref
            and src.rel == self.ref.source.rel
            and src.version != self.ref.source.version
        ):
            self.ref = None
            self.show_context()

    def on_root(self, page):
        self.local_details = None
        self.overview = chat.outline(self.project, page)
        self.show_context()
        pending, self.when_ready = self.when_ready, ""
        if pending and pending == self.input.toPlainText().strip() and not self.busy:
            self.send(pending)

    def root_failed(self, message):
        if self.when_ready:
            self.when_ready = ""
            self.notice(message + " 问题已保留。", [("重新读取", self.explorer.load_root)])

    def refresh_history(self):
        self.sessions.clear()
        if not self.project or not self.profile:
            return
        for thread in self.history.sessions(self.project.origin, self.binding, self.filter.text()):
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.AccessibleTextRole, thread.title)
            item.setData(DATA, thread.id)
            item.setToolTip(thread.title)
            item.setSizeHint(QSize(120, 36))
            self.sessions.addItem(item)
            ago = max(0, int(time.time() - thread.updated) // 60)
            stamp = (
                "刚刚"
                if ago == 0
                else f"{ago}分"
                if ago < 60
                else f"{ago // 60}时"
                if ago < 1440
                else f"{ago // 1440}天"
            )
            widget, contents = pane(horizontal=True, gap=4, pad=(9, 0, 8, 0))
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            title = ElidedLabel(thread.title)
            contents.addWidget(title, 1)
            contents.addWidget(label(stamp, "small"))
            self.sessions.setItemWidget(item, widget)
            if thread.id == self.session:
                self.sessions.setCurrentItem(item)

    def open_session(self, item):
        if self.draft.dirty:
            self.notice("请先保存或退出当前选区，再切换会话。")
            return
        self.load_session(item.data(DATA))

    def load_session(self, session, *, keep_draft=False):
        self.stop()
        if self.draft.active and not keep_draft:
            self.draft.leave()
        if keep_draft:
            self.draft.reset()
            self.draft.reset_attachment()
            self.dismiss_notice()
        self.draft.history.clear()
        try:
            turns = self.history.load(self.project.origin, self.binding, session)
        except (CoderError, sqlite3.Error) as exc:
            self.notice(str(exc))
            return
        self.session, self.turns = session, turns
        self.ref = None
        self.heading.setText(clip(turns[0].question.replace("\n", " "), 38) if turns else "新对话")
        self.transcript.clear(self.project, turns)
        self.show_context()
        self.refresh_history()

    def new_chat(self):
        if self.draft.dirty:
            self.notice(
                "聊天框中有未写入的选区。可继续编辑，或把内容保留在新会话。",
                [
                    ("继续编辑", self.dismiss_notice),
                    ("保留内容并新建", lambda: self.load_session("", keep_draft=True)),
                ],
            )
            return
        self.load_session("")
        self.input.clear()
        self.notice_bar.hide()
        self.input.setFocus()

    def notice(self, message, actions=()):
        if self.approval and not any(title == self.approval.accept for title, _ in actions):
            return
        self.notice_timeout.stop()
        while self.notices.count():
            old = self.notices.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        title = label(message, "", True)
        title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        title.setMinimumWidth(1)
        title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row(self.notices, (title, 1), button("", self.dismiss_notice, "close", hint="关闭提示"))
        if actions:
            box, buttons = pane(horizontal=True, gap=5)
            for caption, callback in actions:
                buttons.addWidget(button(caption, callback, style="chip"))
            buttons.addStretch()
            self.notices.addWidget(box)
        else:
            self.notice_timeout.start()
        self.notice_bar.show()
        return title

    def dismiss_notice(self):
        self.jobs.stop("update")
        if self.approval:
            self.answer_approval(False)
            return
        self.when_ready = ""
        self.notice_bar.hide()

    def focus(self):
        self.explorer.show()
        self.explorer.tabs.setCurrentIndex(2)

    def start_write(self):
        if self.draft.selection:
            if self.input.parked and self.input.raw():
                self.input.setFocus()
                return
            self.draft.begin_reply()
        elif self.draft.active:
            self.draft.leave()
        elif self.explorer.source and self.project.drafts and not self.input.raw().strip():
            self.explorer.write()
        else:
            self.draft.start()

    def open_draft(self, sel):
        self.draft.start(sel)

    def guard_selection(self):
        explorer = self.explorer
        try:
            sel = explorer.selected()
        except CoderError as exc:
            self.notice(str(exc))
            return
        explorer.refresh_guards()
        guard = next((g for g in explorer.guards if g.overlaps(sel.first, sel.last)), None)

        def save(reason=""):
            try:
                if guard:
                    release(sel.source, guard)
                else:
                    protect(self.project, sel, reason)
            except CoderError as exc:
                self.notice(str(exc))
                return
            explorer.refresh_guards()
            self.notice("保护已解除。" if guard else f"{sel.label} 已在本机受保护。")

        if guard:
            status = "版本已变化，请核对" if guard.stale else "已保护"
            self.notice(
                f"L{guard.first}–{guard.last} · {status}  {guard.reason}",
                [("保留保护", self.dismiss_notice), ("解除本段保护", save)],
            )
            return
        actions = [("保护选区", save)]
        reason = self.input.raw().strip()
        if not self.draft.active and 0 < len(reason) <= 500:
            actions.append(("把输入作为理由并保护", lambda: save(reason)))
        self.notice(f"{sel.label} · 在本机阻止覆盖。可在聊天框写下维护理由，再点锁。", actions)

    def fill(self, value):
        self.input.setPlainText(value)
        self.input.moveCursor(QTextCursor.MoveOperation.End)
        self.input.setFocus()

    def attach(self, sel):
        if self.draft.selection:
            self.notice("当前只评审聊天框里的选区。回到讨论后可引用其他代码。")
            return
        try:
            self.ref = chat.reference(sel.source, sel.first, sel.last)
        except CoderError as exc:
            self.notice(str(exc))
            return
        self.show_context()
        self.input.setFocus()

    def pick_attachment(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择要引用的文件", str(self.project.root or Path.home())
        )
        if path:
            self.attach_file(path)

    def attach_file(self, path):
        if not path or not isinstance(self.project, Local) or self.draft.active or self.busy:
            self.notice("请在本机对话中一次附加一个文件。")
            return
        p = self.project
        self.notice("正在提取文档文字…")

        def ready(context):
            if self.draft.active or self.busy or self.project is not p:
                return
            self.ref = context
            self.show_context()
            self.notice("只引用此文件。点文件名预览本轮会发送的内容。")

        limit = min(14_000, max(350, (self.profile.input_limit - 1150) // 2)) if self.profile else 5000
        self.jobs.start(
            "attachment", lambda *_: chat.attach_file(p, Path(path), limit=limit), ready, self.notice
        )

    def context_menu(self):
        if self.draft.selection:
            self.draft.toggle_question()
            return
        items = []
        if isinstance(self.project, Local):
            items.append(("添加文件…", self.pick_attachment))
        if isinstance(self.project, Local) and self.profile:
            items.append((f"完整访问 · 文件、终端、联网和代码 · {self.profile.model}", self.use_full))
            items.append((f"按需检索仓库，发送片段给 {self.profile.model}", self.use_repo))
        if self.context().content:
            items.append(("预览本轮资料", self.view_context))
        items += [
            ("仅附目录摘要", self.use_outline),
            ("不附项目资料", self.exclude),
            ("", None),
            ("引用右侧选区", self.explorer.attach),
        ]
        self.menu(self.attach_btn if self.access_btn.isHidden() else self.access_btn, items)

    def set_repo(self, on, *, full=False):
        if self.busy:
            self.notice("请先停止本轮检索，再切换资料范围。")
            return False
        if self.repo != on or self.full != full:
            try:
                repository.authorize(self.project, self.profile, on, full=full)
            except (OSError, CoderError):
                self.notice("无法保存仓库读取设置，当前范围未改变。")
                return False
            self.repo = on
            self.full = full
        return True

    def use_full(self):
        if self.set_repo(True, full=True):
            self.ref = None
            self.include = True
            self.show_context()
            self.notice("已开启通用工具。代码先改草稿，确认后写入。")

    def use_repo(self):
        if self.set_repo(True):
            self.ref = None
            self.include = True
            self.show_context()

    def use_outline(self):
        if not self.set_repo(False):
            return
        self.ref = None
        self.include = True
        self.outline_only = True
        self.show_context()

    def exclude(self):
        if self.ref:
            self.ref = None
            if self.repo:
                self.show_context()
                return
        if not self.set_repo(False):
            return
        self.include = False
        self.show_context()

    def context(self):
        if self.ref:
            return self.ref
        if chat.no_read(self.input.toPlainText()):
            return chat.Context()
        if self.include and self.repo:
            src = self.explorer.source
            focus = (
                (src.rel, self.explorer.code.selected()[0])
                if src and not self.explorer.isHidden()
                else None
            )
            return chat.repo_context(self.project, focus, full=self.full, samples=self.explorer.samples)
        if self.include and self.overview:
            if (
                isinstance(self.project, Local)
                and self.profile
                and not self.outline_only
                and self.profile.trusted_local
                and chat.OVERVIEW.search(self.input.toPlainText())
                and self.explorer.page
            ):
                if self.local_details is None:
                    self.local_details = chat.local_overview(self.project, self.explorer.page)
                return self.local_details
            return self.overview
        return chat.Context()

    def view_context(self):
        c = self.context()
        if c.content:
            self.transcript.add(c.content, False, "本轮资料预览 · 仅本机可见", plain=True)
            self.transcript.bottom()

    def input_changed(self):
        self.when_ready = ""
        if not self.approval and "update" not in self.jobs.current:
            self.notice_bar.hide()
        self.show_context()

    def show_context(self):
        if not self.project:
            return
        c = chat.Context() if self.draft.selection else self.context()
        self.context_row.setVisible(bool(self.ref and c.label))
        self.access_btn.setVisible(not self.draft.active)
        self.access_btn.setText(
            "完整访问"
            if c.full
            else "仓库只读"
            if c.repository
            else "引用选区"
            if self.ref
            else "目录摘要"
            if c.label
            else "仅对话"
        )
        self.access_btn.setToolTip(c.label + "  ·  点击更改可读取的资料")
        self.access_btn.setIcon(icon("command" if c.full else "lock"))
        self.context_btn.setText(clip(c.label, 37))
        self.context_btn.setToolTip("点击预览 · " + c.label)
        if self.draft.active:
            self.scope_label.setText("草稿未写入" if self.draft.dirty else "")
            return
        mode = "远程只读" if self.project.remote else self.project.label
        if c.samples:
            mode += " · 热点使用已导入采样"
        if self.busy:
            return
        if self.profile and not c.repository and c.label:
            amount = chat.estimate(self.input.toPlainText() + c.content)
            mode += f"    本轮资料及问题约 {amount:,} / {self.profile.input_limit:,}"
        self.scope_label.setText(mode)

    def escape(self):
        self.when_ready = ""
        if self.draft.pending:
            self.stop()
            return
        if self.settings_form:
            self.settings_form.dismiss()
            return
        if self.explorer.choosing:
            self.explorer.end_choice()
            return
        if self.draft.proposal or self.draft.previewed:
            self.draft.ignore()
            return
        if self.busy:
            self.stop()
        else:
            self.notice_bar.hide()

    def send_or_stop(self):
        if self.busy:
            self.stop()
        else:
            self.submit()

    def submit(self, literal=False):
        if "attachment" in self.jobs.current:
            self.notice("文件还在读取，完成后即可发送。")
            return
        if self.busy:
            return
        if self.draft.active and not self.input.parked and not literal:
            self.draft.request()
            return
        text = self.input.toPlainText().strip()
        if not text:
            self.input.setFocus()
            return
        self.notice_bar.hide()
        if not literal and not self.ref:
            nav = None if self.full and status_request(text) else navigate(text, self.available)
            if nav and nav.direct:
                self.open_site(nav.choices[0], nav.remainder, nav.file)
                return
            if nav:
                actions = [(s.name, lambda site=s: self.open_site(site)) for s in nav.choices[:3]]
                actions.append(("只讨论原话", lambda: self.submit(True)))
                self.notice("可以切换项目，也可以保留当前会话继续讨论。", actions)
                return
            source = source_question(text)
            if (
                source
                and self.path_source
                and (source == "location" or self.project.root != self.path_source)
            ):
                self.notice(
                    f"当前是 {self.project.label}。Coder 源码在本机\n{self.path_source}",
                    [
                        ("打开源码", self.open_source),
                        ("复制路径", self.copy_source),
                        ("只讨论原话", lambda: self.submit(True)),
                    ],
                )
                return
            hint = file_hint(text)
            if (
                hint
                and not OPEN.match(text)
                and not (
                    repository.readable(hint.path)
                    or Path(hint.path).suffix.casefold() in documents.DOCUMENTS
                    or "/" in hint.path
                    or "\\" in hint.path
                )
            ):
                hint = None
            if (
                hint
                and self.repo
                and not OPEN.match(text)
                and not chat.no_read(text)
                and (
                    repository.readable(hint.path)
                    or (self.full and Path(hint.path).suffix.casefold() in documents.DOCUMENTS)
                )
            ):
                self.explorer.show()
                self.fit_panes()
                self.explorer.reveal(hint.path, hint.first, hint.last)
            if hint and not chat.no_read(text) and (OPEN.match(text) or not self.repo):
                self.explorer.show()
                self.explorer.reveal(
                    hint.path,
                    hint.first,
                    hint.last,
                    lambda src: self.located(text, hint, src),
                    lambda msg: self.missed(text, msg),
                )
                self.notice(
                    "正在查找 " + clip(hint.path, 50), [("只讨论原话", lambda: self.submit(True))]
                )
                return
        if literal:
            self.explorer.jobs.stop("locate")
            self.explorer.jobs.stop("file")
        if (
            self.input.parked
            and not literal
            and not chat.no_read(text)
            and (not self.full or not direct_task(text, self.draft.selection.source.rel))
        ):
            self.draft.request()
            return
        if not literal and not self.draft.active and self.draft.proposal:
            proposal = self.draft.proposal
            if self.input.raw() == proposal.before:
                self.input.clear()
                self.transcript.begin(text, "")
                self.received(chat.Turn(text, f"```\n{proposal.after}\n```", "本机补齐"))
                return
        self.send(text, plain=literal)

    def located(self, text, hint, src):
        if self.input.toPlainText().strip() != text or self.busy:
            return
        self.notice_bar.hide()
        tail = OPEN.sub("", text).strip()
        if OPEN.match(text) and tail.strip(' "“”`') in (hint.path, f"{hint.path}:{hint.first}"):
            self.input.clear()
            self.notice("已定位 " + src.rel + "，点击行号可选择要讨论的部分。")
            return
        if self.repo:
            self.send(text)
            return
        a, b = self.explorer.code.selected()
        if not hint.first:
            a, b = 1, min(len(src.lines), 30)
        elif hint.first == hint.last:
            a, b = max(1, hint.first - 6), min(len(src.lines), hint.first + 10)
        try:
            if not hint.first or (hint.first <= hint.last <= len(src.lines)):
                sel = chat.reference(src, a, b)

                def quote_and_send():
                    self.ref = sel
                    self.show_context()
                    self.send(text)

                self.notice(
                    f"已定位 {src.rel}。可以选择本轮引用范围。",
                    [
                        (f"引用 L{a}–{b} 并发送", quote_and_send),
                        ("只讨论原话", lambda: self.submit(True)),
                    ],
                )
                return
        except CoderError:
            pass
        self.missed(text, "请用右侧行号选择一小段，也可只讨论原话。")

    def missed(self, text, message):
        if self.input.toPlainText().strip() == text and not self.busy:
            self.notice(message, [("只讨论原话", lambda: self.submit(True))])

    def send(self, text, *, plain=False):
        if not self.profile:
            self.notice("请先配置模型连接。", [("模型设置", self.configure_dialog)])
            return
        context = chat.Context() if plain else self.context()
        if (
            not plain
            and not self.repo
            and self.include
            and not self.ref
            and not self.overview
            and not chat.no_read(text)
        ):
            if "root" in self.explorer.jobs.current:
                self.when_ready = text
                self.notice(
                    "正在等待目录，加载后自动发送。修改问题或按 Esc 可取消。",
                    [
                        ("取消等待", self.escape),
                        ("仅发送问题", lambda: self.send_without_context(text)),
                    ],
                )
            else:
                self.notice(
                    "目录暂时不可用，问题已保留。",
                    [
                        ("重新读取", self.explorer.load_root),
                        ("仅发送问题", lambda: self.send_without_context(text)),
                    ],
                )
            return
        self.when_ready = ""
        try:
            chat.messages(self.profile, text, context, self.turns)
        except CoderError as exc:
            self.notice(str(exc))
            return
        self.input.clear()
        self.ref = None
        self.show_context()
        self.transcript.begin(text, context.label)
        self.run_turn(text, context)

    def run_turn(self, text, context):
        self.pending = text
        self.heading.setText(clip(self.turns[0].question if self.turns else text, 36))
        self.send_state(True)
        p, profile, turns, mode = self.project, self.profile, list(self.turns), self.mode
        self.jobs.start(
            "ask",
            lambda cancel, emit: chat.ask(
                p,
                profile,
                text,
                context,
                turns,
                mode,
                emit,
                cancel,
                progress=lambda status: emit(("status", status)),
                confirm=lambda request: self.wait_for_approval(request, emit, cancel),
            ),
            self.received,
            self.failure,
            self.incoming,
        )

    @staticmethod
    def wait_for_approval(request, emit, cancel):
        emit(request)
        return request.wait(cancel)

    def answer_approval(self, accept):
        request = self.approval
        self.approval = None
        self.notice_bar.hide()
        if request:
            request.decide(accept)
            self.transcript.status("已确认，正在执行…" if accept else "已跳过。")

    def incoming(self, event):
        if isinstance(event, Confirmation):
            self.approval = event
            self.transcript.status(event.title + "\n\n" + event.preview)
            self.notice(
                "请先核对上方的内容与路径。",
                [
                    ("跳过", lambda: self.answer_approval(False)),
                    (event.accept, lambda: self.answer_approval(True)),
                ],
            )
        elif isinstance(event, tuple):
            self.transcript.status(event[1])
            self.scope_label.setText(clip(event[1], 42))
        else:
            self.transcript.delta(event)

    def send_without_context(self, text):
        self.send(text, plain=True)

    def send_state(self, on):
        self.send_btn.setIcon(icon("stop" if on else "send", "#161616"))
        self.send_btn.setToolTip("停止生成   Esc" if on else "发送   Enter")
        self.send_btn.setAccessibleName(self.send_btn.toolTip())
        if on:
            self.scope_label.setText("正在生成…    Esc 停止")
        else:
            self.show_context()

    def received(self, turn):
        self.transcript.finish(turn.answer, turn=turn)
        self.send_state(False)
        self.pending = ""
        self.turns.append(chat.Turn(turn.question, turn.answer, turn.context))
        if self.input.parked:
            self.draft.history = [*self.draft.history[-3:], self.turns[-1]]
        try:
            self.session = self.history.add(self.project.origin, self.binding, self.session, turn)
            self.refresh_history()
        except (CoderError, sqlite3.Error):
            self.notice("回复已显示，会话记录暂时无法写入。")
        if turn.review and self.input.parked:
            self.notice("原草稿仍然保留，本轮改动只在对话中显示。")
            return
        if turn.review:
            selection, tip = turn.review
            self.reveal_ref(selection.label)

            def open_change():
                try:
                    selection.verify(self.project)
                except CoderError as exc:
                    self.notice(str(exc))
                    return
                self.draft.start(selection)
                if self.draft.selection == selection:
                    try:
                        self.draft.edit(tip.proposal)
                    except CoderError as exc:
                        self.notice(str(exc))
                        return
                    self.draft.history.append(chat.Turn(turn.question, turn.answer, selection.label))
                    self.draft.renamed = tip.renamed
                    self.draft.begin_reply()

            if tip.proposal:
                if self.input.raw():
                    self.notice("已保留你正在输入的内容。", [("打开草稿", open_change)])
                else:
                    open_change()
        elif "新建文件" in turn.context:
            self.explorer.load_root()
            if turn.refs:
                self.reveal_ref(turn.refs[0])

    def reveal_ref(self, ref):
        path, span = ref.rsplit(":", 1)
        start, end = map(int, span.split("-"))
        self.explorer.show()
        self.explorer.reveal("./" + path, start, end)

    def failure(self, message):
        if self.approval:
            self.answer_approval(False)
        self.transcript.finish(message, False)
        if not self.input.toPlainText().strip():
            self.fill(self.pending)
        self.pending = ""
        self.send_state(False)
        self.notice(message)

    def stop(self):
        self.when_ready = ""
        if self.draft.pending:
            self.draft.ignore()
            return
        if self.busy:
            self.jobs.stop("ask")
            self.failure("已停止生成。")

    def closeEvent(self, event):
        if self.draft.dirty:
            event.ignore()

            def discard():
                self.draft.leave(clear=True)
                self.close()

            self.notice(
                "聊天框里有尚未写入文件的改动。",
                [("继续编辑", self.dismiss_notice), ("放弃并关闭", discard)],
            )
            return
        self.jobs.stop_all()
        self.explorer.jobs.stop_all()
        super().closeEvent(event)
