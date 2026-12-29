"""Project tree, versioned source preview, local Git and hot-function panels."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import documents
from ..config import CoderError, require
from ..editing import Selection, undo_write
from ..focus import Samples, scan, stored
from ..guards import list_guards
from ..workspace import Local, Page
from .editor import Code
from .jobs import Jobs
from .style import MINT, button, clip, icon, label, pane, row

DATA = Qt.ItemDataRole.UserRole


class Explorer(QWidget):
    notice = Signal(str)
    load_failed = Signal(str)
    loaded = Signal(object)
    opened = Signal(object)
    draft = Signal(object)
    quote = Signal(object)
    returned = Signal()
    discuss = Signal(str)
    guard_request = Signal()
    undo_request = Signal()
    samples_changed = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("explorer")
        self.setMinimumWidth(283)
        self.jobs = Jobs(self)
        self.project = self.source = self.page = self.report = self.undo_pair = None
        self.showing_draft = False
        self.samples = None
        self.nodes = {}
        self._populated = set()
        self.guards = []
        self.choosing = None
        self.folders = []
        self._revision = 0
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 0, 8, 8)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().setDrawBase(False)
        self.tabs.setIconSize(QSize(16, 16))
        root.addWidget(self.tabs)
        self.files_ui()
        self.git_ui()
        self.focus_ui()
        self.tabs.currentChanged.connect(self.tab_changed)
        self.tabs.setCornerWidget(button("", self.refresh, "refresh", hint="刷新当前面板"))
        self.info = label("", "muted", True)
        root.addWidget(self.info)
        self.info.hide()

    def files_ui(self):
        box, layout = pane(pad=(6, 8, 6, 0))
        self.tabs.addTab(box, icon("folder", MINT), "文件")
        self.title = label("", "codeTitle")
        self.back = button("返回本机", self.return_or_cancel, style="link")
        row(layout, (self.title, 1), self.back)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("find"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setPlaceholderText("查找文件    Ctrl+P")
        layout.addWidget(self.search)
        self.delay = QTimer(self, singleShot=True, interval=275)
        self.delay.timeout.connect(self.do_search)
        self.search.textChanged.connect(self.schedule_search)
        self.search.returnPressed.connect(self.search_enter)
        self.split = QSplitter(Qt.Orientation.Vertical)
        self.split.setHandleWidth(2)
        self.split.setChildrenCollapsible(False)
        layout.addWidget(self.split, 1)
        self.file_stack = QStackedWidget()
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(16)
        self.tree.setUniformRowHeights(True)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.tree.setIconSize(QSize(17, 17))
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.itemExpanded.connect(self.expand)
        self.tree.itemClicked.connect(self.pick)
        self.tree.itemActivated.connect(self.activate_file)
        self.results = QListWidget()
        self.results.itemClicked.connect(self.pick_result)
        self.results.itemActivated.connect(self.pick_result)
        self.file_stack.addWidget(self.tree)
        self.file_stack.addWidget(self.results)
        self.split.addWidget(self.file_stack)
        self.viewer, lower = pane(pad=(0, 5, 0, 0), gap=5)
        self.path = label("", "codeTitle")
        self.path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.undo_button = button("", self.undo_request.emit, "undo", hint="撤回上次已确认写入的选区")
        self.guard_btn = button("", self.guard_request.emit, "lock", hint="保护选区 · 查看维护理由")
        row(
            lower,
            (self.path, 1),
            self.guard_btn,
            self.undo_button,
            button("", self.close_preview, "close", hint="关闭预览"),
        )
        self.code = Code()
        self.code.setAccessibleName("只读代码预览")
        self.code.range_changed.connect(self.show_range)
        lower.addWidget(self.code, 1)
        self.range = label("", "small")
        self.write_btn = button(
            "编辑选区", self.write, "pencil", "chip", "在选区中写草稿    Ctrl+E", color=MINT
        )
        self.quote_btn = button("引用", self.attach, "link", "outline", "把所选行加入下一条问题")
        row(lower, (self.range, 1), self.quote_btn, self.write_btn)
        self.split.addWidget(self.viewer)
        self.viewer.hide()

    def git_ui(self):
        box, body = pane(pad=(6, 12, 6, 0))
        self.tabs.addTab(box, icon("git"), "改动")
        self.git_note = label("本机 Git 改动", "muted", True)
        body.addWidget(self.git_note)
        self.changes = QListWidget()
        self.changes.itemClicked.connect(self.view_change)
        self.changes.itemActivated.connect(self.view_change)
        self.change_preview = Code(numbered=False)
        self.git_open = button("打开源文件", self.open_change, "file", "outline")
        body.addWidget(self.changes, 1)
        body.addWidget(self.change_preview, 2)
        body.addWidget(self.git_open)

    def focus_ui(self):
        box, body = pane(pad=(6, 12, 6, 0))
        self.tabs.addTab(box, icon("pulse"), "热点")
        self.scope = QComboBox()
        self.scope.addItems(["0.1%", "1%"])
        self.scope.currentIndexChanged.connect(self.show_budget)
        self.scan_btn = button("静态分析", self.start_scan, style="chip")
        self.sample_btn = button("导入采样", self.import_samples, style="outline")
        self.focus_tools = row(body, self.scope, self.scan_btn, self.sample_btn, None)
        self.figures = label("", "mint", True)
        self.warning = label("", "small", True)
        body.addWidget(self.figures)
        body.addWidget(self.warning)
        self.hits = QListWidget()
        self.hits.currentRowChanged.connect(self.select_hit)
        self.hits.itemDoubleClicked.connect(self.open_hit)
        body.addWidget(self.hits, 1)
        self.detail = label("", "muted", True)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.addWidget(self.detail)
        self.hit_tools = row(
            body,
            button("看源码", self.open_hit, "code", "outline"),
            button("讨论此处", self.question_hit, "ask", "chip", color=MINT),
            None,
        )
        self.hit_tools.hide()

    def status(self, text=""):
        self.info.setText(text)
        self.info.setVisible(bool(text))

    def set_project(self, project):
        if self.choosing:
            self.end_choice()
        self._revision += 1
        self.jobs.stop_all()
        self.delay.stop()
        self.project, self.source, self.page, self.report = project, None, None, None
        self.samples = None
        self.undo_pair = None
        self.search.clear()
        self.results.clear()
        self.changes.clear()
        self.change_preview.clear()
        self.tree.clear()
        self.nodes.clear()
        self._populated.clear()
        self.hits.clear()
        self.figures.clear()
        self.warning.clear()
        self.hide_focus()
        self.close_preview()
        self.tabs.setCurrentIndex(0)
        self.title.setText(("只读 · " if project.remote else "") + clip(project.label, 26))
        self.title.setToolTip(str(project.root or project.label))
        self.back.setVisible(project.remote)
        self.write_btn.setVisible(project.drafts)
        self.guard_btn.setVisible(not project.remote)
        self.write_btn.setText("本地草稿" if project.remote else "编辑选区")
        self.search.setPlaceholderText(
            "查找文件 · 远程只读" if project.remote else "查找文件    Ctrl+P"
        )
        self.load_root()

    def load_root(self):
        p = self.project
        self.status("正在读取目录…")

        def failed(message):
            self.status(message)
            self.load_failed.emit(message)

        self.jobs.start("root", lambda *_: p.tree(), self.populate, failed)

    def populate(self, page: Page):
        self.page = page
        self.status()
        with QSignalBlocker(self.tree):
            self.tree.clear()
            self.nodes.clear()
            self._populated.clear()
            self.insert("", page)
        self.loaded.emit(page)

    def insert(self, parent: str, page: Page):
        owner = self.nodes.get(parent) if parent else self.tree.invisibleRootItem()
        if owner is None or parent in self._populated:
            return
        self._populated.add(parent)
        prefix = parent + "/" if parent else ""
        for entry in page.items:
            if entry.rel != prefix + entry.name:
                continue
            item = QTreeWidgetItem([entry.name])
            item.setData(0, DATA, (entry.rel, entry.folder))
            item.setToolTip(0, entry.rel)
            item.setIcon(
                0, icon("folder" if entry.folder else "file", "#93baff" if entry.folder else "#859fb9")
            )
            if entry.folder:
                item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            owner.addChild(item)
            self.nodes[entry.rel] = item
        if page.more:
            item = QTreeWidgetItem(["只显示部分文件，请使用搜索"])
            item.setDisabled(True)
            owner.addChild(item)
        if parent and not owner.childCount():
            owner.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator)

    def expand(self, item):
        info = item.data(0, DATA)
        if not info or not info[1] or info[0] in self._populated:
            return
        p, path = self.project, info[0]
        self.jobs.start(
            "tree:" + path, lambda *_: p.tree(path), lambda page: self.insert(path, page), self.status
        )

    def pick(self, item, column):
        info = item.data(0, DATA)
        if not info:
            return
        if info[1]:
            # A native disclosure arrow already toggled the item before this click.
            if self.tree.visualItemRect(item).contains(
                self.tree.viewport().mapFromGlobal(self.cursor().pos())
            ):
                item.setExpanded(not item.isExpanded())
        else:
            self.open_file(info[0])

    def activate_file(self, item, column):
        info = item.data(0, DATA)
        if info:
            if info[1]:
                item.setExpanded(not item.isExpanded())
            else:
                self.open_file(info[0])

    def return_or_cancel(self):
        if self.choosing:
            self.end_choice()
        else:
            self.returned.emit()

    def end_choice(self):
        self.jobs.stop("folders")
        self.choosing = None
        self.folders = []
        self.search.clear()
        self.results.clear()
        self.file_stack.setCurrentIndex(0)
        self.title.setText(("只读 · " if self.project.remote else "") + clip(self.project.label, 26))
        self.back.setText("返回本机")
        self.back.setVisible(self.project.remote)
        self.viewer.setVisible(self.source is not None)
        self.search.setPlaceholderText("查找文件    Ctrl+P")
        self.status()

    def choose_site(self, site, callback):
        self.tabs.setCurrentIndex(0)
        self.delay.stop()
        for slot in ("locate", "file", "search", "folders"):
            self.jobs.stop(slot)
        self.choosing = callback
        self.folders = []
        self.viewer.hide()
        self.title.setText(site.name + " · 选择只读项目")
        self.back.setText("取消")
        self.back.show()
        self.search.clear()
        self.search.setPlaceholderText("筛选目录")
        self.search.setFocus()
        self.results.clear()
        self.file_stack.setCurrentIndex(1)
        self.status("正在读取可选目录名…")

        def loaded(names):
            self.folders = names
            self.filter_folders()

        self.jobs.start("folders", lambda *_: site.projects(), loaded, self.status)

    def filter_folders(self):
        self.results.clear()
        needle = self.search.text().strip().casefold()
        for name in self.folders:
            if needle in name.casefold():
                self.results.addItem(QListWidgetItem(icon("folder"), name))
        self.status(f"{self.results.count()} 个可选目录")

    def schedule_search(self):
        if self.choosing:
            self.filter_folders()
            return
        self.jobs.stop("search")
        self.delay.stop()
        if self.search.text().strip():
            self.delay.start()
        else:
            self.file_stack.setCurrentIndex(0)
            self.status()

    def do_search(self):
        query, p = self.search.text().strip(), self.project
        if query:
            self.status("正在搜索…")
            self.jobs.start("search", lambda *_: p.find(query), self.show_results, self.status)

    def show_results(self, paths, first=0, last=0):
        self.results.clear()
        for path in paths:
            item = QListWidgetItem(icon("file"), path)
            item.setData(DATA, (path, first, last))
            item.setToolTip(path)
            self.results.addItem(item)
        self.file_stack.setCurrentIndex(1)
        self.status(
            f"找到 {len(paths)} 项，选择文件定位。" if paths else "没有匹配项，可以继续讨论原话。"
        )

    def search_enter(self):
        if self.choosing and not self.results.count():
            return
        if self.file_stack.currentIndex() == 1 and self.results.count():
            self.pick_result(self.results.currentItem() or self.results.item(0))
        else:
            self.reveal(self.search.text().strip())

    def pick_result(self, item):
        if self.choosing:
            name = item.text()
            if name in self.folders:
                callback = self.choosing
                self.end_choice()
                callback(name)
            return
        path, a, b = item.data(DATA)
        self.reveal("./" + path, a, b)

    def follow(self, rel, branches):
        self.search.clear()
        self.file_stack.setCurrentIndex(0)
        if branches:
            self.populate(branches[0])
            parts = rel.split("/")
            with QSignalBlocker(self.tree):
                for i, branch in enumerate(branches[1:], 1):
                    parent = "/".join(parts[:i])
                    self.insert(parent, branch)
        target = self.nodes.get(rel)
        if target:
            self.tree.setCurrentItem(target)
            node = target.parent()
            while node:
                node.setExpanded(True)
                node = node.parent()
            target.setExpanded(bool(target.data(0, DATA)[1]))
            self.tree.scrollToItem(target, QAbstractItemView.ScrollHint.PositionAtCenter)

    def reveal(self, path, first=0, last=0, ready=None, miss=None):
        if self.choosing:
            self.end_choice()
        self.tabs.setCurrentIndex(0)
        self._revision += 1
        self.jobs.stop("file")
        self.jobs.stop("search")
        self.delay.stop()
        self.status("正在定位…")
        p = self.project

        def failed(message):
            self.status(message)
            if miss:
                miss(message)

        def found(hit):
            if not hit.paths:
                failed("未定位到文件。原话可以直接讨论。")
                return
            if len(hit.paths) > 1:
                self.show_results(hit.paths, first, last)
                if miss:
                    miss("有同名文件，请选择其中一个，或直接讨论原话。")
                return
            self.jobs.stop("root")
            self.follow(hit.paths[0], hit.branches)
            if hit.folder:
                self.close_preview()
                if miss:
                    miss("已展开目录。")
            else:
                self.open_file(hit.paths[0], first, last, ready, miss)

        self.jobs.start("locate", lambda *_: p.locate(path), found, failed)

    def open_file(self, rel, first=0, last=0, ready=None, miss=None):
        self.jobs.stop("locate")
        self._revision += 1
        self.status("正在读取文件…")
        p = self.project

        def done(src):
            self.display(src, first, last)
            if ready:
                ready(src)

        def fail(message):
            self.status(message)
            if miss:
                miss(message)

        self.jobs.start("file", lambda *_: documents.read(p, rel), done, fail)

    def display(self, src, first=0, last=0):
        self.showing_draft = False
        self.quote_btn.show()
        self.source = src
        self.write_btn.setVisible(self.project.drafts and not documents.office(src.rel))
        self.guard_btn.setVisible(not self.project.remote and not documents.office(src.rel))
        self.guards = []
        self.path.setText(clip(src.rel.rsplit("/", 1)[-1], 24))
        self.path.setToolTip(src.rel)
        self.viewer.show()
        self.undo_button.setVisible(bool(self.undo_pair and self.undo_pair[1].rel == src.rel))
        self.code.load("\n".join(src.lines), src.rel)
        self.split.setSizes([210, 465])
        self.status()
        if first and not self.code.select(first, last or first):
            self.status("行号超出当前文件，已打开文件开头。")
        self.refresh_guards()
        self.opened.emit(src)
        QTimer.singleShot(0, self.center_file)

    def show_draft(self, selection, text, change=None):
        """While typing instructions, display the actual working rows, not a second editor."""
        if self.source != selection.source:
            return
        if text == selection.text:
            if self.showing_draft:
                self.display(selection.source, selection.first, selection.last)
            return
        self.showing_draft = True
        self.path.setText(clip(self.source.rel.rsplit("/", 1)[-1], 22) + " · 未保存")
        for control in (self.quote_btn, self.write_btn, self.guard_btn, self.undo_button):
            control.hide()
        self.code.load(text, self.source.rel, selection.first)
        if change:
            self.code.select(change.first, change.first + change.after.count("\n"))

    def center_file(self):
        if self.source and self.source.rel in self.nodes:
            item = self.nodes[self.source.rel]
            self.tree.scrollToItem(item, QAbstractItemView.ScrollHint.PositionAtCenter)

    def close_preview(self):
        self.showing_draft = False
        self.jobs.stop("file")
        self.jobs.stop("locate")
        self.viewer.hide()
        self.code.clear()
        self.source = None
        self.opened.emit(None)

    def show_range(self, a, b):
        if self.showing_draft:
            self.range.setText(f"草稿  L{a}" if a == b else f"草稿  L{a}–{b}")
            return
        guard = next((g for g in self.guards if g.overlaps(a, b)), None)
        self.guard_btn.setIcon(icon("lock", MINT if guard else "#95a4b6"))
        self.guard_btn.setToolTip(guard.reason if guard and guard.reason else "保护选区 · 查看维护理由")
        caption = f"L{a}" if a == b else f"L{a}–{b}"
        self.range.setText(caption + (" · 已保护" if guard else ""))
        self.range.setToolTip("点击行号选择整行，按住 Shift 再点行号可以连续选择。")

    def refresh_guards(self):
        if self.source and not self.project.remote:
            try:
                self.guards = list_guards(self.source)
            except CoderError as exc:
                self.notice.emit(str(exc))
        self.show_range(*self.code.selected())

    def selected(self):
        require(not self.showing_draft, "当前显示未保存的草稿。")
        require(self.source, "请先在右侧打开文件，点击行号选择要写的部分。")
        return Selection(self.source, *self.code.selected())

    def write(self):
        try:
            require(self.project.drafts, "这个远程项目只允许只读浏览和引用。")
            require(not self.source or not documents.office(self.source.rel), "该文档只可浏览和引用。")
            self.draft.emit(self.selected())
        except CoderError as exc:
            self.notice.emit(str(exc))

    def attach(self):
        try:
            self.quote.emit(self.selected())
        except CoderError as exc:
            self.notice.emit(str(exc))

    def saved(self, old, new):
        self.undo_pair = old, new
        a, b = self.code.selected()
        self.display(new, a, min(b, len(new.lines)))
        self.notice.emit("已写入指定选区，可在文件名右侧撤回本次写入。")

    def undo(self):
        if not self.undo_pair or self.project.remote:
            return
        before, after = self.undo_pair
        try:
            restored = undo_write(self.project, after, before)
            self.undo_pair = None
            self.display(restored)
            self.notice.emit("已撤回本次写入。")
        except CoderError as exc:
            self.notice.emit(str(exc))

    def tab_changed(self, index):
        self.status()
        if index == 1:
            self.load_changes()
        elif index == 2 and self.report is None:
            self.load_report()

    def refresh(self):
        if self.choosing:
            self.end_choice()
            return
        if self.tabs.currentIndex() == 0:
            if self.source:
                self.reveal("./" + self.source.rel, *self.code.selected())
            else:
                self.load_root()
        elif self.tabs.currentIndex() == 1:
            self.load_changes()
        elif self.samples:
            self.start_scan(self.samples)
        else:
            self.load_report()

    def load_changes(self):
        p = self.project
        self.changes.clear()
        self.change_preview.clear()
        self.git_open.setEnabled(False)
        if p.remote:
            self.git_note.setText("远程项目只读。请在本机项目中查看 Git 改动。")
            return
        self.git_note.setText("正在读取 Git 状态…")

        def display(rows):
            self.git_note.setText(f"本机 Git · {len(rows)} 个文件" if rows else "工作区没有改动。")
            for code, path in rows:
                item = QListWidgetItem(f"{code.strip()}   {path}")
                item.setData(DATA, (code, path))
                self.changes.addItem(item)

        self.jobs.start("git", lambda *_: p.changes(), display, self.git_note.setText)

    def view_change(self, item):
        code, path = item.data(DATA)
        p = self.project
        self.git_open.setEnabled("D" not in code)
        self.jobs.start(
            "diff",
            lambda *_: p.read(path).text[:100000] if code == "??" else p.diff(path),
            lambda text: self.change_preview.load(text, path if code == "??" else "file.diff"),
            self.status,
        )

    def open_change(self):
        if item := self.changes.currentItem():
            self.reveal("./" + item.data(DATA)[1])

    def hide_focus(self):
        self.hit_tools.hide()
        self.detail.clear()

    def load_report(self):
        self.cancel_scan()
        self.hits.clear()
        self.hide_focus()
        self.report = None
        p = self.project
        self.focus_tools.setVisible(not p.remote)
        if p.remote:
            self.figures.setText("远程项目只读")
            self.warning.setText("在本机源码副本上导入采样或分析热点。远程浏览不会批量下载源码。")
            return
        self.figures.setText("正在检查历史采样…")
        self.warning.clear()
        self.jobs.start("stored", lambda *_: stored(p), self.on_scan, self.scan_failed)

    def import_samples(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "导入行号采样", str(Path.home()), "行号采样 (*.json *.csv)"
        )
        if path:
            self.start_scan(Path(path))

    def cancel_scan(self):
        self.jobs.stop("scan")
        self.jobs.stop("stored")
        self.scan_btn.setText("静态分析")
        self.sample_btn.setEnabled(True)

    def start_scan(self, path=None):
        if "scan" in self.jobs.current:
            self.cancel_scan()
            self.figures.setText("已停止扫描。")
            return
        p = self.project
        if not isinstance(p, Local):
            return
        self.jobs.stop("stored")
        self.report = self.samples = None
        self.samples_changed.emit()
        self.hits.clear()
        self.hide_focus()
        self.warning.clear()
        self.figures.setText("正在分析本机源码…")
        self.scan_btn.setText("停止")
        self.sample_btn.setEnabled(False)

        def collect(cancel, progress):
            data = Samples.load(p, Path(path)) if isinstance(path, (str, Path)) else path or None
            return scan(p, data, cancel=cancel, progress=progress), data

        def ready(result):
            report, self.samples = result
            self.on_scan(report)
            self.samples_changed.emit()

        self.jobs.start(
            "scan",
            collect,
            ready,
            self.scan_failed,
            self.figures.setText,
        )

    def scan_failed(self, message):
        self.cancel_scan()
        self.figures.setText("未加载报告")
        self.warning.setText(message)

    def on_scan(self, report):
        self.cancel_scan()
        self.report = report
        if report is None:
            self.figures.setText("定位需要人工检查的少量代码")
            self.warning.setText("优先导入行号采样。也可以先扫描嵌套循环、同步和数据搬运等静态线索。")
            return
        self.show_budget()

    def show_budget(self):
        self.hits.clear()
        self.hide_focus()
        if not self.report:
            return
        r = self.report
        b = r.budgets[min(self.scope.currentIndex(), len(r.budgets) - 1)]
        total = f"{r.files:,} 文件 · {r.definitions:,} 个函数 · {r.lines:,} 行"
        coverage = f" · 权重 {b.share:.2f}%" if b.share is not None else ""
        self.figures.setText(f"{r.metric}\n{b.used:,} / {b.maximum:,} 行{coverage}")
        self.warning.setText(total + "\n" + r.warning)
        for hit in b.items:
            share = f"{hit.share:.2f}%   " if hit.share is not None else ""
            item = QListWidgetItem(
                f"{share}{hit.symbol}\n{Path(hit.rel).name}   L{hit.line} · {hit.size} 行"
            )
            item.setData(DATA, hit)
            item.setToolTip(hit.ref)
            self.hits.addItem(item)
        if self.hits.count():
            self.hits.setCurrentRow(0)
        else:
            self.detail.setText(
                "范围内放不下完整候选函数或没有匹配证据。可以切换到 1% 或检查行号采样。"
            )

    def select_hit(self, index):
        if index < 0:
            self.hide_focus()
            return
        hit = self.hits.item(index).data(DATA)
        self.detail.setText(f"{hit.ref}\n{hit.reason}")
        self.hit_tools.show()

    def open_hit(self, *_):
        if not self.hits.currentItem():
            return
        hit = self.hits.currentItem().data(DATA)
        try:
            hit.verify(self.project)
        except CoderError as exc:
            self.status(str(exc))
            return
        self.reveal("./" + hit.rel, hit.line)

    def question_hit(self):
        if not self.hits.currentItem():
            return
        hit = self.hits.currentItem().data(DATA)
        try:
            hit.verify(self.project)
        except CoderError as exc:
            self.status(str(exc))
            return

        def ready(src):
            self.quote.emit(self.selected())
            self.discuss.emit(
                f"请核对 {hit.symbol} 的这一段。先说一个最值得验证的成本，再设计最小对照实验。"
            )

        self.reveal("./" + hit.rel, max(hit.first, hit.line - 8), min(hit.last, hit.line + 10), ready)
