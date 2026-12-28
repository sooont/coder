"""Read-only projects shared by the desktop and CLI. Local saves live in editing.py."""

from __future__ import annotations

import os
import re
import stat
import subprocess
from collections import deque
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path, PurePosixPath

from .config import NO_WINDOW, CoderError, digest, require

MAX_BYTES = 2 * 1024 * 1024
DENIED = re.compile(
    r"^(?:\.git|\.hg|\.svn|\.coder|\.opencode|\.ssh|\.aws|\.gnupg|\.kube|\.netrc|\.npmrc|\.pypirc|"
    r"\.env(?:\..*)?|id_(?:rsa|ed25519|ecdsa)(?:\.pub)?|node_modules|\.venv|__pycache__|"
    r"\.pytest_cache|\.ruff_cache|\.mypy_cache|\.tox|\.cache)$|"
    r"\.(?:p12|pfx|pem|key|keystore|kdbx)$|(?:^|[_.-])(?:secrets?|credentials?|passwords?|"
    r"tokens?|api[-_]?keys?|auth)(?:[_.-]|$)",
    re.IGNORECASE,
)
BAD = re.compile(r'[\x00-\x1f\\/:*?"<>|\u202a-\u202e\u2066-\u2069]')
RESERVED = re.compile(r"^(?:con|nul|aux|prn|conin\$|conout\$|com[1-9]|lpt[1-9])(?:\.|$)", re.IGNORECASE)
LISTABLE = re.compile(
    r"^(?:readme(?:\.[\w.-]+)?|dockerfile|makefile|cmakelists\.txt|(?:docker-)?compose\.ya?ml|package\.json|"
    r"pyproject\.toml|cargo\.toml|go\.mod|requirements\.txt|.+\.(?:[cm]?[jt]sx?|py|go|rs|c|cc|cxx|h|hpp|cpp|"
    r"cu|swift|rb|sh|ps1|java|kt|cs|lua|php))$",
    re.IGNORECASE,
)
UNSAFE = "路径不在项目内、属于受保护文件或经过链接。"


def allowed(name: str) -> bool:
    return bool(
        name
        and name.isprintable()
        and not BAD.search(name)
        and not DENIED.search(name)
        and not RESERVED.match(name)
        and not name.endswith((".", " "))
    )


def relative(rel: str, *, folder=False) -> str:
    if folder and rel == "":
        return ""
    require(isinstance(rel, str), UNSAFE)
    rel = rel.replace("\\", "/").removeprefix("./")
    parts = rel.split("/")
    require(len(rel) <= 480 and len(parts) <= 32 and all(map(allowed, parts)), UNSAFE)
    return rel


def linked(st: os.stat_result) -> bool:
    return stat.S_ISLNK(st.st_mode) or bool(
        getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


@dataclass(frozen=True)
class Entry:
    rel: str
    folder: bool

    @property
    def name(self):
        return self.rel.rsplit("/", 1)[-1]


@dataclass(frozen=True)
class Page:
    items: tuple[Entry, ...]
    more: bool = False


@dataclass(frozen=True)
class Source:
    rel: str
    text: str
    origin: str

    @cached_property
    def version(self):
        return digest(self.text)

    @cached_property
    def lines(self) -> list[str]:
        return re.split(r"\r\n?|\n", self.text.removeprefix("\ufeff"))

    def excerpt(self, first: int, last: int, *, limit=7200) -> str:
        require(1 <= first <= last <= len(self.lines), "行号超出文件范围。")
        data = "\n".join(f"{i} | {self.lines[i - 1]}" for i in range(first, last + 1))
        require(len(data) <= limit, "选区过长，请选一段更小的代码。")
        return f"{self.rel}:{first}-{last}\n{data}"


@dataclass(frozen=True)
class Located:
    paths: tuple[str, ...] = ()
    branches: tuple[Page, ...] = ()
    folder: bool = False


class Project:
    remote = False
    drafts = True
    outline_default = True
    root: Path | None = None
    origin: str
    label: str
    name: str

    def tree(self, rel="") -> Page:
        raise NotImplementedError

    def read(self, rel: str) -> Source:
        raise NotImplementedError

    def find(self, query: str) -> list[str]:
        raise NotImplementedError

    def locate(self, rel: str) -> Located:
        raise NotImplementedError

    def outline(self, page: Page) -> list[str]:
        result = []
        remaining = 1150
        for item in page.items:
            name = item.name
            if len(name) > 100 or name.startswith(".") or not allowed(name):
                continue
            if re.search(
                r"secret|password|token|credential|private|api[-_]?key|^auth\b", name, re.IGNORECASE
            ):
                continue
            if not item.folder and not LISTABLE.fullmatch(name):
                continue
            label = name + ("/" if item.folder else "")
            if len(label) > remaining or len(result) >= 36:
                break
            remaining -= len(label)
            result.append(label)
        return result


class Local(Project):
    def __init__(self, path: Path | str):
        root = Path(path).expanduser().resolve()
        require(root.is_dir(), "找不到这个本机项目，请选择已有目录。")
        self.root = root
        self.label = self.name = root.name or str(root)
        self.origin = "local:" + digest(os.path.normcase(str(root)))

    def rel(self, path: str) -> str:
        p = Path(path)
        if p.is_absolute():
            require(p.is_relative_to(self.root), UNSAFE)
            return relative(p.relative_to(self.root).as_posix())
        return relative(path)

    def path(self, rel: str, *, folder=False) -> Path:
        path = self.root
        try:
            for part in PurePosixPath(relative(rel, folder=folder)).parts:
                path = path / part
                require(not linked(path.lstat()), UNSAFE)
            require(path.resolve(strict=True) == path, UNSAFE)
            require(path.is_dir() if folder else path.is_file(), "无法打开该文件或目录。")
        except OSError:
            raise CoderError("无法读取文件，请检查路径和权限。") from None
        return path

    def read(self, rel: str) -> Source:
        rel = self.rel(rel)
        path = self.path(rel)
        try:
            with path.open("rb") as f:
                meta = os.fstat(f.fileno())
                require(meta.st_size <= MAX_BYTES, "仅预览 2 MiB 以内的 UTF-8 文本。")
                data = f.read(meta.st_size + 1)
                require(len(data) == meta.st_size, "读取期间文件发生变化，请刷新。")
            require(len(data) <= MAX_BYTES and b"\0" not in data, "仅预览 2 MiB 以内的 UTF-8 文本。")
            return Source(rel, data.decode("utf-8"), self.origin)
        except (OSError, UnicodeError):
            raise CoderError("无法读取该文件，请确认它是 UTF-8 文本。") from None

    def _entries(self, rel: str):
        path = self.path(rel, folder=True)
        try:
            with os.scandir(path) as entries:
                for raw in entries:
                    if not allowed(raw.name) or raw.is_symlink():
                        continue
                    try:
                        if os.name == "nt" and linked(raw.stat(follow_symlinks=False)):
                            continue
                        folder = raw.is_dir(follow_symlinks=False)
                        if not folder and not raw.is_file(follow_symlinks=False):
                            continue
                    except OSError:
                        continue
                    item = rel + "/" + raw.name if rel else raw.name
                    if len(item) <= 480:
                        yield Entry(item, folder)
        except OSError:
            raise CoderError("无法列出这个目录，请检查读取权限。") from None

    def tree(self, rel="", pin="") -> Page:
        items = sorted(
            self._entries(relative(rel, folder=True)), key=lambda e: (not e.folder, e.name.casefold())
        )
        page = items[:1500]
        if pin and len(page) < len(items):
            match = next((e for e in items[1500:] if e.name == pin), None)
            if match:
                page[-1] = match
        return Page(tuple(page), len(page) < len(items))

    def walk(self, skip=frozenset()):
        todo = deque([""])
        while todo:
            folder = todo.popleft()
            try:
                for entry in self._entries(folder):
                    if entry.folder:
                        if entry.name not in skip and entry.rel.count("/") < 31:
                            todo.append(entry.rel)
                    else:
                        yield entry.rel
            except CoderError:
                if not folder:
                    raise

    def find(self, query: str, exact=False) -> list[str]:
        needle = query.strip().casefold()
        if not needle:
            return []
        found = []
        for i, rel in enumerate(self.walk()):
            if i > 150_000:
                require(not exact or len(found) > 1, "文件很多，请指定项目内相对路径。")
                break
            value = rel.casefold()
            if value.rsplit("/", 1)[-1] == needle if exact else needle in value:
                found.append(rel)
            if len(found) >= 90:
                break
        return sorted(found, key=lambda p: (p.count("/"), len(p), p.casefold()))

    def locate(self, rel: str) -> Located:
        exact = rel.startswith(("./", ".\\")) or Path(rel).is_absolute()
        rel = self.rel(rel)
        if not exact and "/" not in rel:
            matches = self.find(rel, exact=True)
            if len(matches) > 1:
                return Located(tuple(matches))
            if matches:
                rel = matches[0]
        parent, branches = "", []
        for part in rel.split("/"):
            page = self.tree(parent, pin=part)
            item = next((e for e in page.items if e.name == part), None)
            if item is None:
                matches = [e for e in page.items if e.name.casefold() == part.casefold()]
                if len(matches) != 1:
                    return Located()
                item = matches[0]
            branches.append(page)
            parent = item.rel
        if item.folder:
            branches.append(self.tree(parent))
        return Located((parent,), tuple(branches), item.folder)

    def git(self, *args: str) -> bytes:
        try:
            result = subprocess.run(
                [
                    "git",
                    "--no-optional-locks",
                    "--no-pager",
                    "-c",
                    "core.fsmonitor=false",
                    "-c",
                    "core.untrackedCache=false",
                    "-c",
                    "core.quotepath=false",
                    "-C",
                    str(self.root),
                    *args,
                ],
                cwd=self.root,
                capture_output=True,
                stdin=subprocess.DEVNULL,
                timeout=15,
                creationflags=NO_WINDOW,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            raise CoderError("本机 Git 不可用或超时。") from None
        require(result.returncode == 0, "请打开一个可读取的 Git 仓库。")
        return result.stdout

    def changes(self) -> list[tuple[str, str]]:
        data = self.git(
            "status", "--porcelain=v1", "--no-renames", "-z", "--untracked-files=all", "--", "."
        )
        prefix = self.git("rev-parse", "--show-prefix").decode().rstrip("\r\n")
        rows = []
        for item in data.decode("utf8", "replace").split("\0"):
            if len(item) < 4 or not item[3:].startswith(prefix):
                continue
            try:
                rows.append((item[:2], relative(item[3 + len(prefix) :])))
            except CoderError:
                continue
        return rows

    def diff(self, rel: str) -> str:
        path = ":(literal)" + relative(rel)
        options = ("--no-ext-diff", "--no-textconv", "--no-color", "--")
        data = self.git("diff", "--cached", *options, path) + self.git("diff", *options, path)
        return data[:200000].decode("utf-8", "replace")
