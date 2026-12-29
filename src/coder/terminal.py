"""A single editable terminal prompt. No Qt imports or terminal control codes in model output."""

from __future__ import annotations

import os
import re
import sys
from itertools import islice

from . import __version__
from .config import CoderError
from .workspace import Local

COMMANDS = {
    "/help": "命令和快捷键",
    "/status": "项目、模型、权限和会话",
    "/permissions": "本次会话的资料范围 · plain / repo / full",
    "/new": "新建会话",
    "/resume": "选择已有会话 · last / 编号 / ID",
    "/ref": "引用文件或选区 · 路径:首行-末行",
    "/edit": "编辑选区 · 路径:首行-末行 修改要求",
    "/diff": "查看草稿或 Git 差异",
    "/apply": "预览并确认写入草稿",
    "/undo": "撤回上一次草稿变动",
    "/discard": "丢弃未写入的草稿",
    "/stats": "本机递归统计源码",
    "/focus": "热点筛选",
    "/model": "查看连接，或用 /model setup 配置",
    "/update": "检查正式版本，确认后升级",
    "/source": "显示 Coder 源码目录",
    "/exit": "退出",
}

CONTROL = re.compile(r"[\000-\010\013-\037\177-\237\u202a-\u202e\u2066-\u2069]")


def clean(value):
    return CONTROL.sub("", str(value))


def help_text():
    return "\n".join(f"  {name:<15} {description}" for name, description in COMMANDS.items()) + (
        "\n\n  @ 文件   Tab 选择   Alt+Enter 换行   ↑ ↓ 历史   Ctrl+C 中断   Ctrl+D 退出"
    )


def candidates(text, project, files):
    """Generate menu items lazily, only after a slash or an explicit file mention."""
    if text.startswith("/") and not any(c.isspace() for c in text):
        for cmd, desc in COMMANDS.items():
            if cmd.startswith(text):
                yield cmd, len(text), desc
        return
    prefix = re.search(r'(?<![a-zA-Z0-9_@.])@([^\s@"\n]*)$', text)
    if not prefix or not isinstance(project, Local):
        return
    word = prefix[1].casefold().replace("\\", "/")
    try:
        for name in islice((p for p in files() if word in p.casefold()), 14):
            yield (f'"{name}"' if " " in name else name), len(prefix[1]), "文件"
    except (CoderError, OSError):
        return


class Terminal:
    def __init__(self, session):
        self.session = session
        self.interactive = bool(sys.stdin and sys.stdin.isatty() and sys.stdout and sys.stdout.isatty())
        self.editor = None
        self.index = {}

    def files(self):
        project = self.session.project
        if project.origin not in self.index:
            self.index = {project.origin: tuple(islice(project.walk(), 50000))}
        return self.index[project.origin]

    def start(self):
        if not self.interactive:
            return
        from prompt_toolkit import PromptSession, print_formatted_text
        from prompt_toolkit.completion import Completer, Completion
        from prompt_toolkit.formatted_text import FormattedText
        from prompt_toolkit.key_binding import KeyBindings
        from prompt_toolkit.styles import Style

        ui = self
        style = Style.from_dict(
            {
                "accent": "bold #61e5bc",
                "quiet": "#999fa9",
                "bottom-toolbar": "noreverse #98a1ac",
                "completion-menu.completion": "bg:#242830 #d4d9e0",
                "completion-menu.completion.current": "bg:#195747 #e8fff9 bold",
                "completion-menu.meta": "bg:#242830 #a1a9af",
                "completion-menu.meta.current": "bg:#195747 #daf6eb",
            }
        )

        class Menu(Completer):
            def get_completions(self, document, complete_event):
                for insert, length, meta in candidates(
                    document.text_before_cursor, ui.session.project, ui.files
                ):
                    yield Completion(insert, start_position=-length, display_meta=meta)

        keys = KeyBindings()

        @keys.add("escape", "enter")
        @keys.add("c-j")
        def newline(event):
            event.current_buffer.insert_text("\n")

        @keys.add("tab")
        def choose(event):
            buf = event.current_buffer
            if buf.complete_state and buf.complete_state.completions:
                item = buf.complete_state.current_completion or buf.complete_state.completions[0]
                buf.apply_completion(item)
                if (
                    buf.text.startswith(("/ref", "/edit", "/permissions", "/resume"))
                    and " " not in buf.text
                ):
                    buf.insert_text(" ")
            else:
                buf.start_completion(select_first=True)

        @keys.add("c-s")
        def preview(event):
            buf = event.current_buffer
            if ui.session.pending and not buf.text:
                buf.insert_text("/apply")
                buf.validate_and_handle()

        @keys.add("escape")
        def escape(event):
            event.current_buffer.cancel_completion()

        def status():
            s = ui.session
            label = (
                f"草稿 {s.pending.selection.label} · Ctrl+S 预览   /undo 撤回   /discard 放弃"
                if s.pending
                else f"{ui.scope}    / 命令   @ 文件   Alt+Enter 换行"
            )
            return FormattedText([("class:quiet", clean(f"  {s.model}  ·  {label}"))])

        self.editor = PromptSession(
            message=FormattedText([("class:accent", "› ")]),
            prompt_continuation=lambda *_: "  ",
            style=style,
            bottom_toolbar=status,
            completer=Menu(),
            complete_in_thread=True,
            complete_while_typing=True,
            reserve_space_for_menu=5,
            key_bindings=keys,
            enable_history_search=False,
            enable_suspend=False,
            mouse_support=False,
        )
        print_formatted_text(
            FormattedText(
                [
                    ("class:accent", "\n  ◇ Coder"),
                    ("class:quiet", f"  v{__version__}    "),
                    ("", clean(str(self.session.project.root or self.session.project.label))),
                    (
                        "class:quiet",
                        f"\n    {clean(self.session.model)} · {clean(self.session.scope)}\n",
                    ),
                ]
            ),
            style=style,
        )

    def read(self):
        if not self.editor:
            return input()
        self.scope = self.session.scope
        return self.editor.prompt()

    def show_diff(self, text):
        if not self.editor or "NO_COLOR" in os.environ:
            self.output(text)
            return
        from prompt_toolkit import print_formatted_text
        from prompt_toolkit.formatted_text import FormattedText

        colors = {"+": "#61e5bc", "-": "#ff858a", "@": "#86b6ff"}
        lines = clean(text).splitlines()
        print_formatted_text(
            FormattedText([(colors.get(line[:1], ""), line + "\n") for line in lines]), end=""
        )

    def confirm(self, message):
        if not self.interactive:
            return False
        return input(clean(message) + " [y/N] ").strip().casefold() in {"y", "yes", "是"}

    def progress(self, text):
        print("  · " + clean(text), file=sys.stderr, flush=True)

    def output(self, text, *, end="\n"):
        print(clean(text), end=end, flush=True)
