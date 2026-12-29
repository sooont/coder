"""Terminal entry points. Importing the CLI does not load Qt."""

from __future__ import annotations

import argparse
import getpass
import json
import re
import sys
import time
from dataclasses import asdict
from pathlib import Path

from . import __version__, chat, repository
from .config import CoderError, require, save_settings, settings, source_root
from .editing import Selection
from .history import History
from .intent import file_hint, navigate, source_question
from .profiles import MODES, WINDOWS_VAULT, connection, existing_profile, save_custom
from .remote import Remote, site_for, sites
from .workspace import Local, Project


def parser():
    root = argparse.ArgumentParser(prog="coder", description="Coder · Python 原生代码工作台")
    root.add_argument("--version", action="version", version=__version__)
    subs = root.add_subparsers(dest="command")

    def cmd(name, help, project=True, remote=True, modes=False):
        p = subs.add_parser(name, help=help, description=help)
        if project:
            p.add_argument("-p", "--project", help="本机项目目录，默认当前目录")
            if remote:
                p.add_argument("--site", help="用户 remote.json 中的名称或别名")
                p.add_argument("--folder", help="指定可选项目中的一个顶层目录")
        if modes:
            p.add_argument("--mode", choices=list(MODES), default="default")
        return p

    gui = cmd("gui", "启动原生桌面")
    gui.add_argument("--last", action="store_true", help="恢复上次的本机目录")
    gui.add_argument("--open", dest="open_file", metavar="PATH[:LINE]")
    gui.add_argument("--session")
    gui.add_argument("--source", action="store_true", help="打开 Coder 源码")
    gui.add_argument("--profile", type=Path, help="打开本机项目并导入行号采样")
    setup = cmd("setup", "配置模型，密钥仅通过隐藏输入读取", False)
    setup.add_argument("--existing", action="store_true")
    setup.add_argument("--url")
    setup.add_argument("--model")
    setup.add_argument("--context", type=int, default=8192)
    setup.add_argument("--clear-key", action="store_true")
    setup.add_argument("--outline", action="store_true", help="为这个模型开启默认项目目录摘要")
    setup.add_argument(
        "--structured",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="单行补齐和选区评审使用 JSON Schema",
    )
    doctor = cmd("doctor", "检查连接和资源", False)
    doctor.add_argument("--probe", action="store_true", help="实际发一条短问题")
    cmd("source", "显示已注册的源码路径", False)
    status = cmd("status", "查看本机或已配置机器的运行状态", False)
    target = status.add_mutually_exclusive_group()
    target.add_argument("--site", help="已有的 SSH 连接或别名")
    target.add_argument(
        "--all", action="store_true", help="查看所有已配置的远程主机，每个 SSH 主机只查一次"
    )
    status.add_argument(
        "--watch",
        type=int,
        nargs="?",
        const=5,
        metavar="SECONDS",
        help="重复刷新，默认间隔 5 秒，Ctrl+C 退出",
    )
    status.add_argument("--count", type=int, help="与 --watch 一起使用，限制刷新次数")
    cmd("sites", "列出可用的只读远程连接", False)
    cmd("sessions", "列出当前项目和模型的会话")
    ls = cmd("ls", "列出项目文件或可选远程目录")
    ls.add_argument("path", nargs="?", default="")
    find = cmd("find", "在当前项目按相对路径查找文件")
    find.add_argument("query")
    stats = cmd("stats", "本机递归统计源码和脚本，无需模型", remote=False)
    stats.add_argument("--lines", action="store_true", help="统计物理行数，含空行和注释")
    stats.add_argument("--no-tests", action="store_true", help="排除按名称识别的测试文件")
    focus = cmd("focus", "筛选 0.1% 和 1% 阅读范围", remote=False)
    focus.add_argument("--profile", type=Path, help="JSON 或 CSV 行采样")
    focus.add_argument("--stored", action="store_true", help="读取旧版实测报告并校验入选文件")
    focus.add_argument("--json", action="store_true")
    for name, help in [("ask", "讨论具体问题"), ("chat", "连续对话")]:
        p = cmd(name, help, modes=True)
        if name == "ask":
            p.add_argument("question", nargs="+")
        else:
            p.add_argument("--last", action="store_true", help="打开最近的本机项目")
        p.add_argument("--session", default="")
        p.add_argument("--profile", type=Path, help="导入 JSON 或 CSV 采样，用仓库工具核对热点")
        group = p.add_mutually_exclusive_group()
        group.add_argument(
            "--full", action="store_true", help="通用工具和代码检索，执行命令与新建文件前预览"
        )
        group.add_argument("--ref", help="明确引用 path:first-last")
        group.add_argument(
            "--repo", action="store_true", help="允许检索本机仓库，向当前模型发送相关源码片段"
        )
        group.add_argument("--outline", action="store_true", help="仅附项目名和过滤后的根目录")
        group.add_argument("--plain", action="store_true", help="只发送问题和本会话历史")
    write = cmd("write", "在桌面编辑指定选区")
    write.add_argument("selection", metavar="PATH:FIRST-LAST")
    suggest = cmd("suggest", "只显示一条建议，不写文件", modes=True)
    completion = cmd("complete", "补齐聊天草稿，不关联文件", modes=True)
    completion.add_argument("text", nargs="+")
    suggest.add_argument("selection", metavar="PATH:FIRST-LAST")
    suggest.add_argument("question", nargs="*")
    return root


def selection(project: Project, arg: str) -> Selection:
    match = re.fullmatch(r"(.+):(\d{1,8})(?:-(\d{1,8}))?", arg)
    require(match, "请提供相对路径和起止行，例如 src/main.py:8-12。")
    return Selection(project.read(match[1]), int(match[2]), int(match[3] or match[2]))


def get_project(args) -> Project:
    if getattr(args, "source", False):
        root = source_root()
        require(root, "没有注册开发目录，请用 CODER_SOURCE 指定。")
        return Local(root)
    if getattr(args, "site", None):
        require(not args.project, "请只指定一个项目。")
        return Remote(site_for(args.site), args.folder or "")
    require(not getattr(args, "folder", None), "--folder 需要配合 --site。")
    path = args.project
    if not path and getattr(args, "last", False):
        path = settings(True).get("last")
        if not path or not Path(path).is_dir():
            path = source_root() or Path.home()
    return Local(path or Path.cwd())


def _context(args, project, profile, question):
    if args.ref:
        sel = selection(project, args.ref)
        return chat.reference(sel.source, sel.first, sel.last)
    if args.plain or chat.no_read(question):
        return chat.Context()
    if args.outline:
        return chat.outline(project, project.tree())
    if getattr(args, "profile", None):
        from .focus import Samples

        if not getattr(args, "samples", None):
            args.samples = Samples.load(project, args.profile)
        return chat.repo_context(project, full=args.full, samples=args.samples)
    if getattr(args, "full", False) and isinstance(project, Local):
        return chat.repo_context(project, full=True)
    if getattr(args, "repo", False):
        return chat.repo_context(project)
    if repository.enabled(project, profile):
        return chat.repo_context(project, full=repository.full_access(project, profile))
    if not chat.automatic(project, profile):
        return chat.Context()
    if isinstance(project, Local) and profile.trusted_local:
        hint = file_hint(question)
        if hint:
            located = project.locate(hint.path)
            if len(located.paths) > 1:
                print(
                    "同名文件，请用 --ref 指定范围\n" + "\n".join(located.paths[:12]), file=sys.stderr
                )
            elif located.paths and not located.folder:
                src = project.read(located.paths[0])
                first = max(1, hint.first - 8)
                last = min(len(src.lines), max(hint.last + 16, 30 if not hint.first else 0))
                return chat.reference(src, first, last)
        if chat.OVERVIEW.search(question):
            return chat.local_overview(project, project.tree())
    return chat.outline(project, project.tree())


def _confirm(request):
    print(f"\n{request.title}\n{request.preview}", file=sys.stderr)
    if not sys.stdin.isatty():
        return False
    return input(request.accept + "？ [y/N] ").strip().lower() in {"y", "yes", "是"}


def _discussion(args, project, profile, history):
    session = args.session
    while True:
        if args.command == "chat":
            try:
                q = input(f"{project.label} › ").strip()
            except EOFError:
                return
            if q in ("/exit", "/quit"):
                return
            if not q:
                continue
            if q == "/new":
                session = ""
                continue
            if q == "/source":
                print(source_root() or "请配置 CODER_SOURCE")
                continue
            if q.startswith("/ref "):
                args.ref = q[5:].strip()
                print("下一轮引用", args.ref)
                continue
            from .tasks import status_request

            nav = (
                None
                if status_request(q) and (args.full or repository.full_access(project, profile))
                else navigate(q, sites())
            )
            if nav:
                print("可切换到 " + "、".join(x.name for x in nav.choices))
                chosen = input("输入连接名称，直接回车保留原话讨论 › ").strip()
                if site := next((s for s in nav.choices if chosen == s.name), None):
                    folder = ""
                    if site.choose:
                        names = site.projects()
                        print("\n".join(names))
                        folder = input("项目目录 › ").strip()
                        require(folder in names, "请选择列出的项目。")
                    project, session, args.ref = Remote(site, folder), "", None
                    args.full = args.repo = False
                    args.profile = args.samples = None
                    if nav.remainder:
                        print("待讨论", nav.remainder)
                    continue
        else:
            q = " ".join(args.question)
        if not args.plain and source_question(q) == "location" and source_root():
            print(source_root())
        else:
            context = _context(args, project, profile, q)
            turns = history.load(project.origin, profile.binding, session)
            if context.label:
                print(f"本轮资料 · {context.label}", file=sys.stderr)
            turn = chat.ask(
                project,
                profile,
                q,
                context,
                turns,
                args.mode,
                on_chunk=lambda s: print(s, end="", flush=True),
                progress=lambda s: print(s, file=sys.stderr),
                confirm=_confirm,
            )
            print()
            if turn.urls:
                print("网页来源", *turn.urls, sep="\n", file=sys.stderr)
            session = history.add(project.origin, profile.binding, session, turn)
            print(f"会话 {session}", file=sys.stderr)
        if args.command == "ask":
            return
        args.ref = None


def _focus(project, args):
    from .focus import scan, stored

    require(not (args.stored and args.profile), "请选择历史报告或新采样。")
    report = stored(project) if args.stored else scan(project, args.profile)
    require(report, "没有找到历史报告。")
    if args.json:
        data = asdict(report)
        for row, budget in zip(data["budgets"], report.budgets):
            row.update(used=budget.used, share=budget.share)
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print(
        f"{report.metric} · {report.files:,} 文件 · {report.lines:,} 行 · {report.definitions:,} 函数"
    )
    print(report.warning)
    if report.mapped is not None:
        print(f"映射到函数的采样权重 {report.mapped:.2f}%")
    for b in report.budgets:
        coverage = f" · 采样权重 {b.share:.2f}%" if b.share is not None else ""
        print(f"\n{b.percent:g}% · {b.used:,}/{b.maximum:,} 行 · {len(b.items)} 个完整函数{coverage}")
        if not b.items:
            print("当前范围不能容纳完整候选函数，或没有匹配的证据。")
        for hit in b.items[:20]:
            share = f"{hit.share:.2f}% " if hit.share is not None else ""
            print(f"  {share}{hit.symbol} · {hit.ref} · {hit.reason}")


def _status(args):
    from .actions import cluster_status, machine, remote_status

    require(args.watch is None or 1 <= args.watch <= 86400, "刷新间隔应在 1 秒到 1 天之间。")
    require(args.count is None or (args.watch and args.count > 0), "请搭配 --watch 使用正数 --count。")
    targets = sites() if args.all else [site_for(args.site)] if args.site else []
    require(not args.all or targets, "还没有配置只读 SSH 连接。")
    local = None if targets else Local(Path.cwd())
    iteration = 0
    while True:
        start = time.monotonic()
        if local:
            report = machine(local)
        elif args.site and not args.watch:
            report = remote_status(targets[0])
        else:
            report = cluster_status(targets)
        if args.watch and sys.stdout.isatty():
            print("\033[H\033[2J", end="")
        print(report, flush=True)
        iteration += 1
        if not args.watch or iteration == args.count:
            return
        time.sleep(max(0.1, args.watch - (time.monotonic() - start)))


def run(args):
    cmd = args.command
    if cmd == "status":
        return _status(args)
    if cmd == "setup":
        if args.existing:
            p = existing_profile()
            save_settings(kind="existing")
        else:
            url = args.url or input("模型 API 地址 › ")
            name = args.model or input("模型 ID › ")
            key = ""
            if WINDOWS_VAULT and not args.clear_key:
                key = getpass.getpass("API Key（可留空）› ")
            elif not WINDOWS_VAULT:
                print("仅保存连接参数。如需鉴权，请设置 CODER_API_URL、CODER_MODEL 和 CODER_API_KEY。")
            p = save_custom(
                url,
                name,
                args.context,
                key,
                args.clear_key,
                outline=args.outline,
                structured=args.structured,
            )
        print("已保存", p.name)
        return
    if cmd == "source":
        root = source_root()
        require(root, "请用 CODER_SOURCE 指定 Coder 开发目录。")
        print(root)
        return
    if cmd == "sites":
        for site in sites():
            print(site.name, "选择目录" if site.choose else site.project or "固定目录", "只读")
        return
    if cmd == "doctor":
        from .config import asset
        from .model import complete, online

        p = connection()
        print(f"Coder Python {__version__} · {sys.version.split()[0]}")
        from .accelerator import library

        print("热点分析", "Python + C + C++" if library() else "Python + Tree-sitter")
        print(
            "SSH 只读助手", "可用" if asset("reader.py").is_file() else "缺失", "· 连接", len(sites())
        )
        require(p, "请先运行 coder setup。")
        print(f"{p.name} · {p.model} · {p.context:,} 上下文")
        if p.health:
            print("本机推理服务", "在线" if online(p) else "未就绪")
        if args.probe:
            print(complete(p, [{"role": "user", "content": "仅回复 OK"}]))
        return
    if cmd == "ls" and args.site and not args.folder and site_for(args.site).choose:
        print("\n".join(site_for(args.site).projects()))
        return
    if cmd in ("gui", "write"):
        from .gui import launch

        return launch(args)
    project = get_project(args)
    if cmd == "ls":
        page = project.tree(args.path)
        for e in page.items:
            print(e.rel + ("/" if e.folder else ""))
        if page.more:
            print("还有更多文件，请用 find 搜索。", file=sys.stderr)
        return
    if cmd == "find":
        print("\n".join(project.find(args.query)))
        return
    if cmd == "stats":
        report = repository.Inventory.collect(project)
        print(report.report(project, lines=args.lines, tests=False if args.no_tests else None))
        return
    if cmd == "focus":
        return _focus(project, args)
    if cmd == "complete":
        from .completion import complete_input, local_hint

        text = " ".join(args.text)
        if hint := local_hint(text):
            print(f"本机标点补齐 · {hint.span}\n{hint.after}")
            return
    profile = connection()
    require(profile or cmd == "suggest", "请在桌面版模型设置中配置连接，或运行 coder setup。")
    if cmd in ("suggest", "complete"):
        if cmd == "suggest":
            sel = selection(project, args.selection)
            advice = chat.advise(project, profile, sel, sel.text, " ".join(args.question), args.mode)
        else:
            advice = complete_input(project, profile, text, chat.Context(), [], args.mode)
        print(advice.note)
        if advice.warning:
            print(advice.warning)
        if change := advice.proposal:
            print(f"{change.span} 建议\n{change.after}")
        return
    history = History()
    if cmd == "sessions":
        for s in history.sessions(project.origin, profile.binding):
            print(s.id, s.title)
        return
    return _discussion(args, project, profile, history)


def main(argv=None):
    p = parser()
    args = p.parse_args(argv)
    if not args.command:
        if not sys.stdin or not sys.stdin.isatty():
            p.print_help()
            return 0
        args = p.parse_args(["chat"])
    try:
        return run(args) or 0
    except (CoderError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("已停止。", file=sys.stderr)
        return 130
