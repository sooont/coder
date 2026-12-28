"""Public web search and bounded, read-only page extraction. No browser session or API credentials."""

from __future__ import annotations

import ipaddress
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urlencode, urljoin, urlsplit

import httpx
from defusedxml import ElementTree

from .config import CoderError, require
from .repository import check

LIMIT = 2 * 1024 * 1024
UA = "CoderWorkbench/0.9 (+https://github.com/sooont/coder)"


def public(url):
    try:
        parts = urlsplit(url)
        require(
            parts.scheme in {"http", "https"}
            and parts.hostname
            and parts.port in (None, 80, 443)
            and not (parts.username or parts.password or "\\" in url)
            and len(url) <= 2000,
            "请提供不含身份信息的公开网页地址。",
        )
        require(
            not re.search(r"(?i)[?&](?:token|key|auth|signature|api[_-]?key|access[_-]?token)=", url),
            "网址包含可能的密钥参数，请使用公开链接。",
        )
        ips = socket.getaddrinfo(parts.hostname, parts.port or 443, type=socket.SOCK_STREAM)
        for record in ips:
            ip = ipaddress.ip_address(record[4][0])
            require(ip.is_global and not ip.is_multicast, "联网工具只能访问公网地址。")
        require(ips, "未找到网站。")
    except (OSError, ValueError, UnicodeError) as exc:
        raise CoderError("网站地址无法解析。") from exc


def _fetch(url, cancel=None):
    try:
        for _ in range(5):
            check(cancel)
            public(url)
            with httpx.stream(
                "GET",
                url,
                headers={"User-Agent": UA},
                timeout=10,
                trust_env=False,
                follow_redirects=False,
            ) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers.get("location", ""))
                    continue
                require(response.is_success, f"网页返回 HTTP {response.status_code}。")
                kind = response.headers.get("content-type", "").partition(";")[0].lower()
                require(
                    kind.startswith("text/")
                    or kind
                    in {
                        "application/xhtml+xml",
                        "application/xml",
                        "application/json",
                        "application/rss+xml",
                    },
                    "此链接没有可读网页正文。",
                )
                data = bytearray()
                for chunk in response.iter_bytes(16384):
                    check(cancel)
                    data.extend(chunk)
                    if len(data) > LIMIT:
                        break
                return (
                    str(response.url),
                    kind,
                    bytes(data[:LIMIT]).decode(response.encoding or "utf-8", "replace"),
                )
    except (LookupError, ValueError) as exc:
        raise CoderError("网页暂时无法访问或格式异常。") from exc
    raise CoderError("网页跳转次数过多。")


def fetch(url, cancel=None):
    for attempt in range(2):
        try:
            return _fetch(url, cancel)
        except httpx.HTTPError as exc:
            check(cancel)
            if attempt:
                raise CoderError("重试后仍无法读取网页。请核对链接或网络状态。") from exc


class Extract(HTMLParser):
    def __init__(self):
        super().__init__()
        self.skip = 0
        self.lines = []

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript", "svg", "nav", "form", "footer", "template"}:
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "svg", "nav", "form", "footer", "template"}:
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.lines.append(" ".join(data.split()))


def page(url, cancel=None):
    link, kind, data = fetch(url, cancel)
    if "html" in kind:
        parser = Extract()
        parser.feed(data)
        data = "\n".join(parser.lines)
    require(data.strip(), "网页没有可提取的文字。")
    return link, data[:6000]


def search(query, cancel=None):
    query = " ".join(query.split())
    require(1 <= len(query) <= 180, "搜索词需要在 1–180 个字符之间。")
    url = "https://www.bing.com/search?" + urlencode({"format": "rss", "q": query})
    _, _, data = fetch(url, cancel)
    try:
        items = ElementTree.fromstring(data).findall("./channel/item")
    except (ElementTree.ParseError, ValueError) as exc:
        raise CoderError("搜索服务暂未提供可读取的结果。") from exc
    results = []
    for item in items:
        title = item.findtext("title", "").strip()[:160]
        link = item.findtext("link", "").strip()
        detail = item.findtext("description", "").strip()[:350]
        if title and re.fullmatch(r"https?://[^\s]{1,1200}", link):
            results.append((title, link, detail))
    require(results, "没有查到公开结果，试试更具体的关键词。")
    # RSS results can include reposts even for a site-scoped search.
    if domain := re.search(r"(?:^|\s)site:([\w.-]+)", query, re.IGNORECASE):
        host = domain[1].rstrip(".").lower()
        results = [row for row in results if matches_domain(row[1], host)]
        require(results, "没有找到指定站点的结果，试试更具体的关键词或提供原文链接。")
    terms = set(re.findall(r"[a-z0-9_]{3,}", query.casefold())) - {
        "the",
        "site",
        "with",
        "for",
        "www",
        "com",
        "official",
        "documentation",
    }
    results.sort(
        key=lambda result: -sum(word in (result[0] + " " + result[1]).casefold() for word in terms)
    )
    return results[:5]


def matches_domain(url, host):
    try:
        name = (urlsplit(url).hostname or "").rstrip(".").lower()
    except ValueError:
        return False
    return name == host or name.endswith("." + host)
