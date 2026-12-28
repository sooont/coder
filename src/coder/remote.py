"""The transport only exposes the five operations of the isolated read-only helper."""

from __future__ import annotations

import base64
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

from .config import CoderError, asset, digest, home, read_json, require, run_local
from .workspace import MAX_BYTES, Entry, Located, Page, Project, Source, allowed, relative

SSH = (
    Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32/OpenSSH/ssh.exe"
    if os.name == "nt"
    else Path("/usr/bin/ssh")
)
OPTIONS = (
    "BatchMode=yes",
    "StrictHostKeyChecking=yes",
    "ClearAllForwardings=yes",
    "ForwardAgent=no",
    "ForwardX11=no",
    "PermitLocalCommand=no",
    "ConnectTimeout=8",
    "ServerAliveInterval=12",
    "ServerAliveCountMax=2",
)
BAD_CONFIG = "请检查用户目录中 remote.json 的 SSH 别名和项目相对路径。"
INVALID = "远程读取返回了无法识别的内容。"
ERRORS = {
    "file": "远程文件需要是 2 MiB 以内的 UTF-8 文本。",
    "path": "该路径不在允许浏览的目录内。",
    "large": "文件较多，请输入项目内的完整相对路径。",
    "unavailable": "无法读取远程目录或文件，请检查路径和权限。",
}


def _valid(name):
    return isinstance(name, str) and re.fullmatch(r"[\w][\w.-]{0,79}", name)


def _folder(name):
    return isinstance(name, str) and len(name) <= 255 and allowed(name) and not name.startswith(".")


@dataclass(frozen=True)
class Site:
    name: str
    host: str
    aliases: tuple[str, ...] = ()
    root: str = ""
    project: str = ""
    choose: bool = False
    drafts: bool = False
    outline: bool | tuple[str, ...] = False

    def __post_init__(self):
        require(
            _valid(self.name)
            and _valid(self.host)
            and len(self.aliases) <= 6
            and all(map(_valid, self.aliases)),
            BAD_CONFIG,
        )
        require(
            (self.choose and not self.root)
            or (
                not self.choose
                and isinstance(self.root, str)
                and len(self.root) <= 320
                and relative(self.root) == self.root
            ),
            BAD_CONFIG,
        )

    @property
    def id(self):
        return digest(self.host + "\n" + self.root)[:24]

    def projects(self):
        require(self.choose, "这个连接已指定项目目录。")
        names = _request(self, "", "projects")
        require(isinstance(names, list) and len(names) <= 750, INVALID)
        return [name for name in names if _folder(name)]


def sites() -> list[Site]:
    records = read_json(home() / "remote.json", [])
    if isinstance(records, dict):
        records = [records]
    require(isinstance(records, list) and len(records) <= 32, BAD_CONFIG)
    result = []
    for data in records:
        require(isinstance(data, dict) and isinstance(data.get("aliases", []), list), BAD_CONFIG)
        outline = data.get("outline")
        project = data.get("project")
        result.append(
            Site(
                data.get("name"),
                data.get("host"),
                tuple(data.get("aliases", [])),
                data.get("root", ""),
                project if _valid(project) else "",
                data.get("choose") is True,
                data.get("drafts") is True,
                tuple(v for v in outline if isinstance(v, str))
                if isinstance(outline, list)
                else outline is True,
            )
        )
    require(len({x.id for x in result}) == len(result), "请检查远程配置是否重复。")
    return result


def site_for(name: str) -> Site:
    matches = [
        s for s in sites() if name.casefold() in {x.casefold() for x in (s.id, s.name, *s.aliases)}
    ]
    require(len(matches) == 1, "请指定用户配置中唯一的远程项目名称或别名。")
    return matches[0]


def _request(site: Site, root: str, op: str, **options):
    data = json.dumps(dict(op=op, root=root, **options), ensure_ascii=False).encode()
    code = b'CODER_REQUEST = "' + base64.b64encode(data) + b'"\n' + asset("reader.py").read_bytes()
    flags = [arg for opt in OPTIONS for arg in ("-o", opt)]
    out = run_local(
        [SSH, "-T", *flags, site.host, "python3 -I -S -B -"],
        payload=code,
        timeout=24,
        message="SSH 读取失败，请检查已信任的主机、网络和远程 Python 3。",
    )
    require(len(out) <= 12 * 1024 * 1024, INVALID)
    try:
        reply = json.loads(out)
    except (ValueError, UnicodeError):
        raise CoderError(INVALID) from None
    require(isinstance(reply, dict), INVALID)
    require("result" in reply, ERRORS.get(reply.get("error"), "远程读取失败。"))
    return reply["result"]


def _page(data, parent) -> Page:
    require(
        isinstance(data, dict) and isinstance(data.get("items"), list) and len(data["items"]) <= 750,
        INVALID,
    )
    entries = []
    for item in data["items"]:
        require(
            isinstance(item, dict)
            and isinstance(item.get("name"), str)
            and isinstance(item.get("dir"), bool),
            INVALID,
        )
        name = item["name"]
        if not allowed(name):
            continue
        rel = parent + "/" + name if parent else name
        require(rel == item.get("rel"), INVALID)
        entries.append(Entry(relative(rel), item["dir"]))
    return Page(tuple(entries), bool(data.get("more")))


class Remote(Project):
    remote = True

    def __init__(self, site: Site, folder=""):
        require((_folder(folder) if site.choose else not folder), "请在配置允许的范围内选择远程项目。")
        self.site = site
        self.base = folder if site.choose else site.root
        self.name = self.base.rsplit("/", 1)[-1]
        self.label = site.name + " · " + (site.project or self.name)
        self.origin = "ssh:" + digest(site.id + "\n" + self.base)
        self.drafts = site.drafts
        self.outline_default = site.outline is True or (
            isinstance(site.outline, tuple) and self.base in site.outline
        )

    def call(self, op, **params):
        return _request(self.site, self.base, op, **params)

    def tree(self, rel="") -> Page:
        rel = relative(rel, folder=True)
        return _page(self.call("tree", rel=rel), rel)

    def read(self, rel: str) -> Source:
        rel = relative(rel)
        result = self.call("file", rel=rel)
        require(isinstance(result, dict) and result.get("rel") == rel, INVALID)
        text = result.get("text")
        require(isinstance(text, str) and "\0" not in text and len(text.encode()) <= MAX_BYTES, INVALID)
        return Source(rel, text, self.origin)

    def find(self, query: str) -> list[str]:
        data = self.call("find", query=query[:480])
        require(isinstance(data, list) and len(data) <= 90, INVALID)
        return [relative(s) for s in data]

    def locate(self, rel: str) -> Located:
        exact = rel.startswith(("./", ".\\"))
        rel = relative(rel)
        result = self.call("locate", rel=rel, byName=not exact and "/" not in rel)
        if result is None:
            return Located()
        require(isinstance(result, dict), INVALID)
        if "matches" in result:
            matches = result["matches"]
            require(isinstance(matches, list) and 1 < len(matches) <= 90, INVALID)
            return Located(tuple(relative(v) for v in matches))
        path = relative(result.get("rel"))
        parts = path.split("/")
        folder = result.get("dir") is True
        branches = result.get("branches")
        require(isinstance(branches, list) and len(branches) == len(parts) + int(folder), INVALID)
        pages = tuple(_page(data, "/".join(parts[:i])) for i, data in enumerate(branches))
        return Located((path,), pages, folder)
