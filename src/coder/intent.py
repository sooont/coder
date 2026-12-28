"""Extract optional navigation hints. The original message always remains sendable."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .remote import Site


@dataclass(frozen=True)
class FileHint:
    path: str
    first: int = 0
    last: int = 0


SUFFIX = r"(?:(?::|：|#L)(\d{1,8})(?:(?:-|~)L?(\d{1,8})|:\d+)?)?"
QUOTED = re.compile(r'["“`「]([^"”`」\r\n]{1,480})["”`」]' + SUFFIX, re.IGNORECASE)
# A CJK suffix following a *complete* filename is prose. Never cut inside 我的工具.py.
PLAIN = re.compile(
    r"(?<![A-Za-z0-9_./\\-])"
    r"((?:(?:[a-zA-Z]:)?[\\/]|\.{1,2}[\\/])?(?:[\w.\-+@]+[\\/])*"
    r"(?:[\w.\-+@]+\.[a-zA-Z][a-zA-Z0-9_-]{0,19}|README|Dockerfile|Makefile|LICENSE|CMakeLists\.txt))"
    + SUFFIX
    + r"(?![a-zA-Z0-9_./\\-])",
    re.IGNORECASE,
)
NO_EXT = re.compile(
    r"(?<![a-zA-Z0-9_./\\-])((?:\.?[\\/])?(?:[\w.-]+[\\/])+[\w.-]+?)"
    r"(?=里的|里面|下的|的(?:内容|标题|依赖|配置|实现)|第\s*\d+\s*行|[\s，。！？、；,;:#]|$)" + SUFFIX,
    re.IGNORECASE,
)
LINE = re.compile(
    r"(?:第\s*|\blines?\s*)(\d{1,8})(?:\s*[-~到至]\s*(\d{1,8}))?\s*(?:行|\b)", re.IGNORECASE
)
LEAD = re.compile(
    r"^(?:(?:能否|帮忙|能不能|请你?|帮我|你能|你|我想|看看|看下|看一下|看|先|定位到|跳转到|"
    r"打开|进入|查看|读一下|读取|读|解释一下|解释|分析一下|分析|修改|改下|找一下|找找|找|显示|"
    r"切到|展开|讨论|用|在|这个|一下|帮我把|把|关于|来|让我们|我们|麻烦|代码库里|项目里|的)\s*)+"
)
OPEN = re.compile(
    r"^(?:请你?帮我|请你?|帮我)?\s*(?:打开|定位到|跳转到|切到|展开|显示|/?open\b)\s*", re.IGNORECASE
)


def file_hint(text: str) -> FileHint | None:
    text = text.strip()
    line = LINE.search(text)
    for regex in (QUOTED, PLAIN, NO_EXT):
        for hit in regex.finditer(text):
            path = hit[1]
            if regex is QUOTED:
                if not re.search(
                    r"[\./\\]|^(?:README|Dockerfile|Makefile|LICENSE)$", path, re.IGNORECASE
                ):
                    continue
                inner = re.fullmatch(r"(.+?)" + SUFFIX, path, re.IGNORECASE)
            else:
                if (
                    "://" in text[max(0, hit.start() - 10) : hit.start()]
                    or hit.start()
                    and text[hit.start() - 1] == "@"
                ):
                    continue
                if "://" in text.split()[0] and hit.start() < len(text.split()[0]):
                    continue
                if hit.start() == 0 or not text[hit.start() - 1].isspace():
                    path = LEAD.sub("", path) or path
                # Separate adjacent Chinese speech from a Latin path, including uncommon verbs.
                if "/" not in path and "\\" not in path:
                    path = re.sub(r"^[\u3400-\u9fff]+(?=[A-Za-z_][\w.-]*\.)", "", path)
                else:
                    path = re.sub(r"^[\u3400-\u9fff]+(?=[A-Za-z_][a-zA-Z0-9_.-]*[/\\])", "", path)
                inner = None
            if inner:
                path = inner[1]
            first = hit[2] or (inner and inner[2]) or (line and line[1]) or 0
            last = hit[3] or (inner and inner[3]) or (line and line[2]) or first
            if path and len(path) <= 480 and not path.startswith(("http:", "https:")):
                return FileHint(path.replace("\\", "/"), int(first), int(last))
    raw = OPEN.sub("", text)
    if raw != text and re.fullmatch(r"[A-Za-z0-9_.-]+/?", raw):
        return FileHint(raw.rstrip("/"))
    return None


def source_question(text: str) -> str:
    if not re.search(r"(?<![a-z0-9_./\\-])coder(?![a-z0-9_./\\-])", text, re.IGNORECASE):
        return ""
    if re.search(r"^\s*coder\s*[,，:：!！]", text, re.IGNORECASE):
        return ""
    if not re.search(
        r"源码|源代码|代码|仓库|项目|本体|维护|开发|路径|目录|存在哪|位置|repo\b|source|code\b",
        text,
        re.IGNORECASE,
    ):
        return ""
    return (
        "location"
        if re.search(
            r"(?:源码|源代码|代码|仓库|项目|本体|目录|路径)\s*(?:(?:存放|存|放|保存|存储|位于|位|是)?在?|的?)\s*(?:哪(?:里|儿|个目录|个文件夹)?|位置|路径)(?:[?？。！!啊呢嘛呀\s]*)$|(?:where\b.*(?:source|repo|project)(?:\s+code)?\s*\??$)|\blocation\b",
            text,
            re.IGNORECASE,
        )
        else "project"
    )


@dataclass(frozen=True)
class Navigation:
    choices: tuple[Site, ...]
    direct: bool = False
    remainder: str = ""
    file: FileHint | None = None


DIGITS = "零一二三四五六七八九"
MACHINE = re.compile(
    r"(?<![/\\0-9零一二三四五六七八九十])(?:[0-9]{1,3}|[零一二三四五六七八九十]{1,4})"
    r"\s*号\s*(?:机器?|服务器|节点|外网)(?!\.[a-z\d])",
    re.IGNORECASE,
)
UNCERTAIN = re.compile(
    r"不|别|禁止|没有|先等|如果|假[如设]|明天|下次|以后|待会|等会|晚点|过会|稍后|之前|上次|刚才|昨天|那次|"
    r"为什么|怎么|如何|能否|是否|知道|[?？]|\b(?:if|why|how|not|never|later|before|after|avoid|tomorrow)\b",
    re.IGNORECASE,
)
MOVE = re.compile(
    r"打开|开下|开一下|连|切换|切到|进入|转到|跳到|登录|登陆|去|看看|查看|调出来|带我|"
    r"\b(?:open|switch|connect|ssh)\b",
    re.IGNORECASE,
)
REQUIRED_VERB = re.compile(
    r"打开|开下|开一下|连(?:接到?|上|到|一下)?|切换?到|进入|转到|跳到|登录|登陆|去|看看|查看|带我去|用|看|"
    r"(?:please |can we )?(?:/?open|switch(?: over)? to|connect to|ssh)",
    re.IGNORECASE,
)
COURTESY = re.compile(
    r"^(?:(?:请你?|麻烦|帮我|咱们|我们|这次|现在|试着|今天|顺手|先|就|我要|我想|把项目|把工作区)\s*)+"
)


def _names(site):
    names = {site.name, *site.aliases}
    for raw in tuple(names):
        match = re.fullmatch(r"([0-9零一二三四五六七八九])号(?:机|服务器|外网)", raw)
        if match:
            n = DIGITS.index(match[1]) if match[1] in DIGITS else int(match[1])
            names.update(
                str(prefix) + tail
                for prefix in (n, DIGITS[n])
                for tail in ("号机", "号服务器", "号外网", "号节点", "号机器", "号")
            )
    return sorted(names, key=len, reverse=True)


def _mentions(text, available):
    hits = []
    for site in available:
        pattern = "|".join(r"\s*".join(map(re.escape, word)) for word in _names(site))
        for m in re.finditer(pattern, text, re.IGNORECASE):
            left, right = text[: m.start()], text[m.end() :]
            if (
                re.search(r"[/\\]$", left)
                or re.match(r"\.[a-z0-9_]+", right, re.IGNORECASE)
                or (
                    re.match(r"[a-z0-9_]", m[0], re.IGNORECASE)
                    and re.search(r"[a-z0-9_/\\.-]$", left, re.IGNORECASE)
                )
                or (
                    re.match(r"[0-9零一二三四五六七八九十]", m[0])
                    and re.search(r"[\d零一二三四五六七八九十百千万两]\s*$", left)
                )
                or (
                    re.search(r"[a-z0-9_]$", m[0], re.IGNORECASE)
                    and re.match(r"[a-z0-9_.-]", right, re.IGNORECASE)
                )
                or (
                    m[0].endswith("号")
                    and (
                        re.search(r"月\s*$", left)
                        or not re.search(r"连|打开|切|去|跳到|机器|服务器|代码|项目|节点|登录", text)
                    )
                )
            ):
                continue
            hits.append((m.start(), m.end(), site))
    return [
        h for h in hits if not any(a <= h[0] and b >= h[1] and b - a > h[1] - h[0] for a, b, _ in hits)
    ]


def navigate(message: str, available: list[Site]) -> Navigation | None:
    if not available:
        return None
    raw = message.strip()
    text = re.sub(r"[０-９Ａ-Ｚａ-ｚ]", lambda m: chr(ord(m[0]) - 0xFEE0), raw)
    hits = _mentions(text, available)
    generic = MACHINE.findall(text)
    if not hits:
        return Navigation(tuple(available)) if generic and MOVE.search(text) else None
    choices = tuple(dict.fromkeys(x[2] for x in hits))
    start, end, site = hits[0]
    before, after = text[:start].strip(), text[end:].strip()
    clause = re.split(r"[，。；,;！!]", before)[-1].strip()
    request = COURTESY.sub("", clause)
    immediate = (
        REQUIRED_VERB.fullmatch(request)
        or (request == "把" and re.match(r"打开|调出来|连上", after))
        or (request == "在" and re.search(r"看|写|改|调试", after))
        or (
            not before
            and (not after or re.match(r"打开|切换|进入|调出来|登录", after) or file_hint(after))
        )
    )
    if (
        len(choices) != 1
        or len(generic) > len(hits)
        or not immediate
        or "\n" in text
        or re.search(r"""[“"'`「『]""", before)
        or re.match(r"""["”'`」』]""", after)
        or re.search(
            r"吗|么[?？]?$|多久|多少|几秒|几分钟|哪[个里]|什么[?？]?$|会不会|能不能|[?？]", after
        )
        or UNCERTAIN.search(before)
        or UNCERTAIN.search(after)
    ):
        return Navigation(choices)
    rest = raw[end:].lstrip(" \t/，。,:：的")
    if site.project:
        rest = re.sub(
            r"^"
            + re.escape(site.project)
            + r"(?=$|[\s/，。]|目录|项目|的)\s*(?:项目|目录)?(?:下的|的)?[\s/]*",
            "",
            rest,
            flags=re.IGNORECASE,
        )
    if re.fullmatch(r"(?:目录|项目|文件|文件树|文件夹)?[。！!]?", rest):
        rest = ""
    hint = file_hint(rest) or file_hint(before)
    if not REQUIRED_VERB.fullmatch(COURTESY.sub("", before)) and before:
        rest = raw
    elif hint and re.fullmatch(re.escape(hint.path) + SUFFIX, rest, re.IGNORECASE):
        rest = ""
    return Navigation(choices, True, rest, hint)
