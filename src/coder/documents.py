"""Read text from explicit user documents, without opening Office or running macros."""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path

from defusedxml import ElementTree

from .config import CoderError, require
from .workspace import Local, Project, Source

OFFICE = {".docx", ".pptx", ".xlsx", ".pdf"}
DOCUMENTS = OFFICE | {
    ".txt",
    ".csv",
    ".tsv",
    ".json",
    ".jsonl",
    ".log",
    ".xml",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".md",
    ".rst",
}
MAX_DOCUMENT = 20 * 1024 * 1024
MAX_TEXT = 160_000


def office(path: str):
    return Path(path).suffix.casefold() in OFFICE


def _office_rows(archive, extension):
    def xml(name):
        info = archive.getinfo(name)
        require(info.file_size <= MAX_DOCUMENT, "文档内部数据过大。")
        return ElementTree.fromstring(archive.read(info))

    def text(node):
        return "".join(part.text or "" for part in node.findall(".//{*}t"))

    if extension == ".docx":
        for paragraph in xml("word/document.xml").iter():
            if paragraph.tag.endswith("}p"):
                yield text(paragraph)
        return
    if extension == ".pptx":
        pages = sorted(
            (int(m[1]), n)
            for n in archive.namelist()
            if (m := re.fullmatch(r"ppt/slides/slide(\d+)\.xml", n))
        )
        for page, path in pages[:100]:
            yield f"幻灯片 {page}"
            for p in xml(path).findall(".//{*}p"):
                yield text(p)
        return
    shared = []
    if "xl/sharedStrings.xml" in archive.namelist():
        shared = [text(si) for si in xml("xl/sharedStrings.xml")]
    sheets = sorted(
        (int(m[1]), n)
        for n in archive.namelist()
        if (m := re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", n))
    )
    for idx, name in sheets[:24]:
        yield f"工作表 {idx}"
        for row in xml(name).findall(".//{*}row"):
            cells = []
            for c in row.findall("{*}c"):
                value = c.findtext("{*}v", default="")
                if c.get("t") == "s":
                    value = shared[int(value)]
                if c.get("t") == "inlineStr":
                    value = text(c)
                cells.append(f"{c.get('r', '')}={value}")
            yield "\t".join(cells)


def _pages(data):
    from pypdf import PdfReader

    pdf = PdfReader(io.BytesIO(data), strict=False)
    require(not pdf.is_encrypted, "文档已加密，请选择可直接阅读的副本。")
    for i, page in enumerate(pdf.pages):
        if i >= 80:
            yield "…仅解析前 80 页。"
            break
        text = page.extract_text()
        if text and text.strip():
            yield f"第 {i + 1} 页\n{text}"


def _bounded(rows):
    chunks, size = [], 0
    for line in rows:
        if not line.strip():
            continue
        if size + len(line) > MAX_TEXT:
            chunks.extend([line[: MAX_TEXT - size], "…文档过长，仅展示开头。"])
            break
        chunks.append(line)
        size += len(line) + 1
    require(chunks, "文档没有可提取的文字。扫描件需要先识别文字。")
    return "\n".join(chunks)


def read(project: Project, rel: str) -> Source:
    if not office(rel) or not isinstance(project, Local):
        return project.read(rel)
    rel = project.rel(rel)
    try:
        with project.path(rel).open("rb") as f:
            data = f.read(MAX_DOCUMENT + 1)
        require(len(data) <= MAX_DOCUMENT, "文档超过 20 MiB。")
        extension = Path(rel).suffix.casefold()
        if extension == ".pdf":
            text = _bounded(_pages(data))
        else:
            with zipfile.ZipFile(io.BytesIO(data)) as doc:
                require(
                    sum(i.file_size for i in doc.infolist()) <= 48 * 1024 * 1024, "文档解压后过大。"
                )
                text = _bounded(_office_rows(doc, extension))
    except CoderError:
        raise
    except Exception as exc:
        raise CoderError("无法提取文档文字，请检查文件格式或加密状态。") from exc
    return Source(rel, text, project.origin)
