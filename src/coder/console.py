"""Interactive and single-turn terminal commands, sharing Coder's editor and transcript."""

from __future__ import annotations

import re
from dataclasses import replace
from threading import Event

from . import __version__, chat, cli, repository
from .completion import local_hint
from .config import CoderError, require, source_root
from .editing import Preview, Selection, rename_pair
from .history import History, Turn
from .intent import navigate, source_question
from .profiles import connection
from .remote import Remote, sites
from .tasks import direct_task, status_request
from .terminal import Terminal, help_text
from .workspace import Local

MENTION = re.compile(
    r'(?<![a-zA-Z0-9_@.])@(?:"([^"\n]+)"|([^\s@":，。！？、]+))(?::(\d{1,8})(?:-(\d{1,8}))?)?(?=\s|$|[，。！？、])'
)


def reference(project, spec):
    match = re.fullmatch(r'(?:"([^"]+)"|(.+?))(?::(\d{1,8})(?:-(\d{1,8}))?)?', spec.removeprefix("@"))
    require(match, "请指定项目内文件或路径:起止行。")
    name, path, first, last = match.groups()
    src = project.read(name or path)
    start = int(first or 1)
    stop = int(last or first or min(120, len(src.lines)))
    return Selection(src, start, stop)


def mentions(project, question):
    if not isinstance(project, Local) or chat.no_read(question):
        return None
    choices, seen = [], set()
    for match in MENTION.finditer(question):
        spec = match[0]
        if spec in seen:
            continue
        if not any(x in spec for x in ('"', ".", "/", ":", "\\")):
            try:
                project.path(spec[1:])
            except CoderError:
                continue  # e.g. @dataclass or a person's name
        require(len(choices) < 4, "一条消息最多引用四个文件选区。")
        choices.append(reference(project, spec))
        seen.add(spec)
    if not choices:
        return None
    refs = [chat.reference(s.source, s.first, s.last) for s in choices]
    return replace(
        refs[0],
        label=" · ".join(r.label for r in refs),
        content="\n\n".join(r.content for r in refs),
        extra=tuple(r.source for r in refs[1:]),
    )


class Conversation:
    def __init__(self, args, project, profile):
        self.args, self.project, self.profile = args, project, profile
        self.history = History()
        self.session = args.session
        self.ui = Terminal(self)
        self.drafts = []

    @property
    def pending(self):
        return self.drafts[-1][0] if self.drafts else None

    @property
    def model(self):
        return self.profile.model if self.profile else "未连接 · /model setup"

    @property
    def binding(self):
        return self.profile.binding if self.profile else ""

    @property
    def scope(self):
        a = self.args
        if a.ref:
            return f"引用 {a.ref}"
        if a.plain:
            return "仅对话"
        if a.outline:
            return "仅目录"
        if a.full or (not a.repo and repository.full_access(self.project, self.profile)):
            return "完整访问"
        if a.repo or a.profile or repository.enabled(self.project, self.profile):
            return "仓库只读"
        return "仅目录" if chat.automatic(self.project, self.profile) else "仅对话"

    def resume(self, target, *, initial=False):
        self.no_draft()
        require(self.profile, "请先连接模型。")
        items = self.history.sessions(self.project.origin, self.binding)
        require(items, "当前项目和模型暂无会话。")
        if not target:
            for i, item in enumerate(items[:12], 1):
                self.ui.output(f"{i:>3}  {item.title}  ·  {item.id}")
            if not self.ui.interactive:
                return
            target = input("输入编号或 ID，回车取消 › ").strip()
            if not target:
                return
        if target == "last":
            target = items[0].id
        elif target.isdigit() and len(target) <= 3 and 1 <= int(target) <= len(items):
            target = items[int(target) - 1].id
        turns = self.history.load(self.project.origin, self.binding, target)
        self.session = target
        if not initial:
            self.args.ref = None
        for t in turns[-3:]:
            self.ui.output(f"\n› {t.question}\n\n{t.answer}\n")
        self.ui.progress(f"已恢复会话 {target} · 草稿仅在原会话窗口中保留")

    def no_draft(self):
        require(not self.pending, "有未保存的草稿。/apply 确认写入，或 /discard 放弃。")

    def diff(self):
        if self.pending:
            self.ui.show_diff(self.pending.diff())
            return
        require(isinstance(self.project, Local), "仅支持本机项目。")
        change = self.project.git("diff", "--no-ext-diff", "--no-textconv", "HEAD", "--")
        self.ui.show_diff(change[:64000].decode("utf-8", "replace") or "没有已跟踪文件的改动。")
        if len(change) > 64000:
            self.ui.progress("仅显示前 64 KB。")

    def apply(self):
        draft = self.pending
        require(draft, "没有待写入的草稿。")
        draft.selection.verify(self.project)
        self.diff()
        if self.ui.confirm(f"写入 {draft.selection.label}？"):
            draft.write(self.project)
            self.drafts.clear()
            self.ui.progress("已写入。")
        else:
            self.ui.progress("未写入，草稿已保留。")

    def propose(self, sel, advice):
        if not advice.proposal:
            return advice.note
        require(isinstance(self.project, Local), "远程只读。")
        before = self.pending.draft if self.pending else sel.text
        draft = advice.proposal.apply(before, sel.first)
        preview = Preview(sel, draft)
        if draft == sel.text:
            self.drafts.clear()
            return "已恢复原文。"
        diff = preview.diff()
        if self.args.command in {"exec", "ask"}:
            return diff.rstrip("\n")
        self.drafts = [*self.drafts[-15:], (preview, advice.renamed)]
        return f"草稿未写入 · {sel.label}\n{diff}"

    def edit(self, sel, question, *, original=""):
        require(isinstance(self.project, Local), "远程只读。")
        require(question, "请在选区后写下修改要求。")
        turns = self.history.load(self.project.origin, self.binding, self.session)
        old = self.pending.draft if self.pending else sel.text
        previous = self.drafts[-1][1] if self.drafts else ""
        tip = chat.advise(
            self.project,
            self.profile,
            sel,
            old,
            question,
            self.args.mode,
            history=turns,
            previous=previous,
        )
        answer = self.propose(sel, tip)
        if tip.warning:
            answer += "\n" + tip.warning
        if tip.proposal:
            self.ui.show_diff(answer)
        else:
            self.ui.output(answer)
        self.store(Turn(original or question, answer, sel.label))

    def store(self, turn):
        if self.profile:
            self.session = self.history.add(self.project.origin, self.binding, self.session, turn)

    def command(self, q):
        name, _, arg = q.partition(" ")
        arg = arg.strip()
        if name in ("/exit", "/quit"):
            return bool(self.pending) and not self.ui.confirm("有未写入的草稿，放弃并退出？")
        if name in ("/", "/help"):
            self.ui.output(help_text())
        elif name == "/status":
            p = self.project
            self.ui.output(
                f"Coder {__version__} · {p.root or p.label}\n{self.model} · {self.scope} · 会话 {self.session or '新建'}"
            )
        elif name == "/model":
            if arg == "setup":
                self.no_draft()
                require(self.ui.interactive, "请执行 coder setup。")
                cli.run(cli.parser().parse_args(["setup"]))
                self.profile = connection()
                self.reset()
                self.set_scope("plain")
            self.ui.output(self.model)
        elif name == "/new":
            self.no_draft()
            self.reset()
            self.ui.progress("新会话")
        elif name == "/resume":
            self.resume(arg)
        elif name == "/permissions":
            if arg:
                self.set_scope(arg)
            self.ui.output(f"{self.scope} · plain 仅对话 / repo 仓库检索 / full 完整访问")
        elif name == "/source":
            self.ui.output(source_root() or "请配置 CODER_SOURCE")
        elif name == "/ref":
            sel = reference(self.project, arg)
            self.args.ref = sel.label
            self.ui.progress(f"下一轮引用 {sel.label}")
        elif name == "/edit":
            self.no_draft()
            request = re.fullmatch(r'(@?(?:"[^"]+"(?::[\d-]+)?|\S+))\s+(.+)', arg, re.DOTALL)
            require(request, "用法 /edit 路径:首行-末行 修改要求")
            self.edit(reference(self.project, request[1]), request[2])
        elif name == "/diff":
            self.diff()
        elif name == "/apply":
            self.apply()
        elif name in ("/undo", "/discard"):
            require(self.pending, "没有草稿。")
            if name == "/undo":
                self.drafts.pop()
            else:
                self.drafts.clear()
            if self.pending:
                self.diff()
            else:
                self.ui.output("草稿已撤回，磁盘文件未改变。")
        elif name == "/stats":
            require(isinstance(self.project, Local), "统计只适用于本机项目。")
            self.ui.output(repository.Inventory.collect(self.project).report(self.project, lines=True))
        elif name == "/focus":
            cli._focus(self.project, cli.parser().parse_args(["focus"]))
        elif name == "/update":
            self.no_draft()
            require(arg in {"", "--check"}, "使用 /update 检查更新。")
            return self.upgrade(arg)
        else:
            return None
        return True

    def upgrade(self, arg):
        from .updates import check, download_cli, install

        self.ui.progress("正在检查 Coder 正式版…")
        available = check()
        self.ui.output(available.summary)
        if available.available and not arg and self.ui.confirm("下载并更新？"):
            path = download_cli(available)
            self.ui.output(install(available, path))
            return not available.name.endswith(".exe") and not available.name.startswith("Coder-CLI-")
        return True

    def reset(self):
        self.session, self.args.ref = "", None
        self.ui.index.clear()

    def set_scope(self, value):
        require(value in {"plain", "repo", "full"}, "可选范围为 plain、repo、full。")
        require(value == "plain" or isinstance(self.project, Local), "远程只允许显式引用。")
        self.no_draft()
        a = self.args
        a.plain, a.repo, a.full = value == "plain", value == "repo", value == "full"
        a.ref, a.outline, a.profile, a.samples = None, False, None, None

    def navigate(self, q):
        if not self.ui.interactive or (self.scope == "完整访问" and status_request(q)):
            return False
        nav = navigate(q, sites())
        if not nav:
            return False
        self.ui.output("可切换到 " + "、".join(s.name for s in nav.choices))
        chosen = input("输入连接名称，直接回车保留原话讨论 › ").strip()
        site = next((s for s in nav.choices if chosen == s.name), None)
        if not site:
            return False
        self.no_draft()
        folder = ""
        if site.choose:
            names = site.projects()
            self.ui.output("\n".join(names))
            folder = input("项目目录 › ").strip()
            require(folder in names, "请选择列出的项目。")
        self.project = Remote(site, folder)
        self.set_scope("plain")
        self.reset()
        if nav.remainder:
            self.ui.progress(f"待讨论 {nav.remainder}")
        return True

    def ask(self, q, *, interactive=False):
        a = self.args
        if not self.pending and not a.ref and (hint := local_hint(q)):
            self.ui.output(hint.after)
            self.store(Turn(q, hint.after, "本机标点补齐"))
            return
        if not a.plain and source_question(q) == "location" and source_root():
            self.ui.output(source_root())
            return
        if interactive and self.navigate(q):
            return
        if self.pending and not a.ref and not chat.no_read(q) and not MENTION.search(q):
            sel = self.pending.selection
            if not direct_task(q, sel.source.rel):
                self.edit(sel, q)
                return
        if (
            not self.profile
            and (a.repo or a.full)
            and isinstance(self.project, Local)
            and not chat.no_read(q)
            and repository.count_question(q)
        ):
            inventory = repository.Inventory.collect(self.project)
            self.ui.output(repository.count_answer(self.project, inventory, q))
            return
        context = mentions(self.project, q) if not (a.plain or a.ref or a.outline) else None
        if context and not context.extra and not self.pending:
            request = MENTION.sub(" ", q, count=1)
            request = re.sub(r"^(?:在|把|将)?\s*(?:里面|里|中)?的?[，,：:\s]*", "", request)
            if rename_pair(request):
                self.edit(Selection(context.source, context.first, context.last), request, original=q)
                return
        require(self.profile, "请运行 coder setup 配置模型，或在终端输入 /model setup。")
        context = context or cli._context(a, self.project, self.profile, q)
        turns = self.history.load(self.project.origin, self.binding, self.session)
        if context.label:
            self.ui.progress(f"本轮资料 · {context.label}")
        cancel = Event()

        def approve(request):
            return interactive and cli._confirm(request)

        try:
            turn = chat.ask(
                self.project,
                self.profile,
                q,
                context,
                turns,
                a.mode,
                on_chunk=lambda s: self.ui.output(s, end=""),
                progress=self.ui.progress,
                confirm=approve,
                cancel=cancel,
            )
        except KeyboardInterrupt:
            cancel.set()
            raise
        self.ui.output("")
        if turn.urls:
            self.ui.progress("\n".join(turn.urls))
        if turn.review and turn.review[1].proposal:
            if self.pending:
                self.ui.progress("已有草稿，本轮变动仅展示。")
            elif interactive:
                self.propose(*turn.review)
        self.store(turn)

    def run(self):
        a = self.args
        if a.command in {"ask", "exec"}:
            self.ask(" ".join(a.question))
            if self.session:
                self.ui.progress("会话 " + self.session)
            return
        self.ui.start()
        if a.command == "resume" or a.session:
            self.resume(
                "last" if getattr(a, "latest", False) else (a.session or getattr(a, "thread", "")),
                initial=True,
            )
        first = " ".join(getattr(a, "question", []))
        while True:
            try:
                q = first or self.ui.read()
                first = ""
                if not q.strip():
                    continue
                if q.lstrip().startswith("/"):
                    result = self.command(q.strip())
                    if result is False:
                        return
                    if result is True:
                        continue
                try:
                    self.ask(q, interactive=self.ui.interactive)
                finally:
                    a.ref = None
            except EOFError:
                if self.pending:
                    if self.ui.interactive:
                        try:
                            if not self.ui.confirm("有未写入的草稿，放弃并退出？"):
                                continue
                        except KeyboardInterrupt:
                            continue
                        except EOFError:
                            pass
                    self.ui.progress("已退出，草稿未写入。")
                return
            except KeyboardInterrupt:
                self.ui.progress("已中断，继续输入。")
            except (CoderError, OSError) as exc:
                if not self.ui.interactive:
                    raise
                self.ui.progress(exc)
            if not self.ui.interactive and getattr(a, "question", None):
                return
