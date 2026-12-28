"""A filtered worktree inventory, shared by the desktop and terminal. No model needed."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import PurePosixPath
from threading import Event

from .config import Cancelled, CoderError, digest, require, save_settings, settings
from .focus import SKIP
from .workspace import Local, Project, relative

LANGUAGES = {
    "Python": "py pyw pyi",
    "C": "c",
    "C++": "cc cpp cxx",
    "头文件": "h hh hpp hxx",
    "CUDA": "cu cuh",
    "JavaScript": "js cjs mjs jsx",
    "TypeScript": "ts cts mts tsx",
    "Go": "go",
    "Rust": "rs",
    "Java": "java",
    "C#": "cs",
    "Kotlin": "kt kts",
    "Swift": "swift",
    "Ruby": "rb",
    "PHP": "php",
    "Lua": "lua",
    "Shell": "sh bash zsh",
    "PowerShell": "ps1 psm1",
    "SQL": "sql",
    "HTML": "htm html",
    "CSS": "css scss sass less",
    "Vue": "vue",
    "Svelte": "svelte",
    "Dart": "dart",
    "Scala": "scala",
    "Zig": "zig",
}
LANG = {"." + ext: name for name, group in LANGUAGES.items() for ext in group.split()}
EXTRA = {
    "readme",
    "makefile",
    "dockerfile",
    "cmakelists.txt",
    "package.json",
    "cargo.toml",
    "go.mod",
    "pyproject.toml",
    "requirements.txt",
}
SKIP_DIRS = SKIP | {"venv", "env", "coverage", "site-packages", "bower_components"}
PRIVATE = re.compile(
    r"secret|password|credential|private[-_]?key|api[-_]?key|access[-_]?token|^private(?:[_.-]|$)",
    re.IGNORECASE,
)
TEST = re.compile(
    r"(?:^|/)(?:__tests__|tests?(?:_python)?|spec)/|(?:^|/)test_[^/]+$|(?:[._-](?:test|spec))\.\w+$",
    re.IGNORECASE,
)
MAX_FILES = 150_000


def check(cancel: Event | None):
    if cancel and cancel.is_set():
        raise Cancelled()


def access_id(project, profile):
    return digest(project.origin + "\n" + profile.binding)


def enabled(project: Project, profile) -> bool:
    return bool(
        isinstance(project, Local)
        and profile
        and access_id(project, profile) in settings(True).get("repoAccess", [])
    )


def full_access(project: Project, profile) -> bool:
    return enabled(project, profile) and access_id(project, profile) in settings(True).get(
        "taskAccess", []
    )


def authorize(project: Project, profile, enable: bool, *, full=False):
    require(isinstance(project, Local) and profile, "请先选择本机项目和模型。")
    entries = set(settings(True).get("repoAccess", []))
    tasks = set(settings(True).get("taskAccess", []))
    (entries.add if enable else entries.discard)(access_id(project, profile))
    (tasks.add if enable and full else tasks.discard)(access_id(project, profile))
    save_settings(repoAccess=sorted(entries), taskAccess=sorted(tasks))


def language(path: str):
    return LANG.get(PurePosixPath(path).suffix.casefold())


def readable(rel: str) -> bool:
    parts = rel.casefold().split("/")
    if any(p.startswith(".") or p in SKIP_DIRS or PRIVATE.search(p) for p in parts):
        return False
    name = parts[-1]
    if name.endswith((".min.js", ".min.css", ".bundle.js", ".generated.ts")):
        return False
    return bool(language(name) or name in EXTRA or name.endswith((".md", ".rst")))


def git_paths(project: Local):
    # Avoid reading ignored files even if the selected folder is below a Git root.
    if not any((folder / ".git").exists() for folder in (project.root, *project.root.parents)):
        return None
    raw = project.git("ls-files", "--cached", "--others", "--exclude-standard", "-z", "--", ".")
    return {p.decode("utf-8", "replace") for p in raw.split(b"\0") if p}


@dataclass(frozen=True)
class Inventory:
    paths: tuple[str, ...]
    partial: bool = False

    @classmethod
    def collect(cls, project: Local, cancel=None):
        require(isinstance(project, Local), "仓库工具仅用于本机项目。")
        check(cancel)
        visible = git_paths(project)
        parents = set()
        for rel in visible or ():
            while "/" in rel:
                rel = rel.rsplit("/", 1)[0]
                if rel in parents:
                    break
                parents.add(rel)
        paths = []
        partial = False
        todo = [""]
        while todo:
            check(cancel)
            folder = todo.pop()
            try:
                for item in project.entries(folder):
                    check(cancel)
                    if item.name.startswith(".") or PRIVATE.search(item.name):
                        continue
                    if item.folder:
                        if (
                            item.name.casefold() not in SKIP_DIRS
                            and item.rel.count("/") < 31
                            and (visible is None or item.rel in parents)
                        ):
                            todo.append(item.rel)
                    elif (visible is None or item.rel in visible) and readable(item.rel):
                        paths.append(relative(item.rel))
                        if len(paths) >= MAX_FILES:
                            return cls(tuple(sorted(paths)), True)
            except Cancelled:
                raise
            except CoderError:
                if not folder:
                    raise
                partial = True
        return cls(tuple(sorted(paths)), partial)

    def counts(self):
        return Counter(lang for p in self.paths if (lang := language(p)))

    def summary(self):
        counts = self.counts()
        parts = [f"{lang} {counts[lang]}" for lang in LANGUAGES if counts[lang]]
        prefix = "部分统计" if self.partial else "递归统计"
        return f"{prefix}，按后缀识别的源码和脚本共 {sum(counts.values())} 个（含测试）：" + "，".join(
            parts
        )

    def report(
        self, project: Local, *, lines=False, tests=None, cancel=None, requested=(), shares=False
    ):
        files, tested, totals, failed = Counter(), Counter(), Counter(), Counter()
        examples = {}
        for rel in self.paths:
            check(cancel)
            lang = language(rel)
            test = bool(TEST.search(rel))
            if not lang or (tests is not None and test != tests):
                continue
            files[lang] += 1
            tested[lang] += int(test)
            if lang not in examples or (not test and TEST.search(examples[lang])):
                examples[lang] = rel
            if lines:
                try:
                    text = project.read(rel).text.replace("\r\n", "\n").replace("\r", "\n")
                    totals[lang] += text.count("\n") + int(bool(text) and not text.endswith("\n"))
                except CoderError:
                    failed[lang] += 1
        scope = {True: "仅测试", False: "不含测试", None: "含测试"}[tests]
        head = f"本机递归统计 · {scope} · **{sum(files.values()):,} 个源码和脚本文件**"
        if self.partial:
            head = "部分结果（目录未全部读完） · " + head
        if lines:
            head += f"，已读 **{sum(totals.values()):,} 行**（含空行和注释）"
        rows = [head + "。", ""]
        for name, exts in LANGUAGES.items():
            if requested and name not in requested:
                continue
            if not files[name] and name not in {"C", "Python", "C++", "头文件"} and not requested:
                continue
            suffixes = " ".join("." + e for e in exts.split())
            item = f"- **{name}**（{suffixes}） {files[name]:,} 个"
            if shares and files.total():
                item += f"，占文件数 {files[name] / files.total():.1%}"
            if tests is None and tested[name]:
                item += f"，其中测试 {tested[name]:,} 个"
            if lines and files[name]:
                item += f"，{totals[name]:,} 行"
                if shares and totals.total():
                    item += f"，占已读行数 {totals[name] / totals.total():.1%}"
                if failed[name]:
                    item += f"（{failed[name]} 个文件无法计行）"
            if files[name] == 1 and "`" not in examples[name]:
                item += " · `" + examples[name] + "`"
            rows.append(item)
        rows += [
            "",
            "按扩展名分类，头文件单列。排除依赖、构建产物、隐藏项、受保护路径和链接，测试按文件名与目录识别。",
        ]
        return "\n".join(rows)


COUNT = re.compile(
    r"多少|几个|几份|几行|总数|数量|统计|占比|代码量|how many|count\b|breakdown", re.IGNORECASE
)
SUBJECT = re.compile(
    r"代码|源码|语言|文件|python|(?<![a-z])c(?:\+\+)?(?![a-z])|javascript|typescript|(?<![a-z])(?:go|rust|java|cpp|py)(?![a-z])|files?|lines?",
    re.IGNORECASE,
)
DETAIL = re.compile(
    r"函数|方法|模块|接口|参数|类的|调用|复杂度|速度|耗时|并发|改动|依赖|提交|为什么|如何|怎么|定义|分别在哪|多少人|几个人|function|class|commit|changed|dependenc|tokens?",
    re.IGNORECASE,
)


def count_question(text: str, previous="") -> bool:
    if len(text) > 180 or DETAIL.search(text) or not COUNT.search(text):
        return False
    if re.search(
        r"[\w/-]+\.(?:py|c|cpp|h|js|ts|rs|java|go)\b|(?:^|[\s/])[\w.-]+/", text, re.IGNORECASE
    ):
        return False
    return bool(
        SUBJECT.search(text)
        or ("行" in text and re.search("项目|仓库", text))
        or ("行" in text and COUNT.search(previous) and SUBJECT.search(previous))
    )


def requested_languages(text):
    return {
        name
        for name in LANGUAGES
        if re.search(r"(?<![a-z])" + re.escape(name) + r"(?![a-z+#])", text, re.IGNORECASE)
    }


def count_answer(project, inventory, text, cancel=None):
    tests = None
    if re.search(
        r"(?:不含|不算|排除|去掉|除去|不要|不计|不包括|excluding|without)\s*(?:tests?|测试)",
        text,
        re.IGNORECASE,
    ):
        tests = False
    elif re.search(r"只(?:看|算|要|统计)?测试|测试文件有多少|tests? only", text, re.IGNORECASE):
        tests = True
    requested = requested_languages(text)
    if "C" in requested:
        requested.update(("C++", "头文件"))
    return inventory.report(
        project,
        lines=bool(re.search(r"行|代码量|lines?", text, re.IGNORECASE)),
        tests=tests,
        requested=requested,
        shares=bool(re.search("比例|占比|百分比|percent|share", text, re.IGNORECASE)),
        cancel=cancel,
    )
