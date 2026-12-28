"""Rank complete functions under a strict code-reading budget. Never run project code."""

from __future__ import annotations

import csv
import json
import math
import os
import sqlite3
from collections import defaultdict
from contextlib import closing
from dataclasses import asdict, dataclass, field
from pathlib import Path
from threading import Event

from .config import Cancelled, CoderError, digest, home, read_json, require, settings, state
from .symbols import Symbol, language, parse
from .workspace import Local, relative

SKIP = {
    "vendor",
    "third_party",
    "third-party",
    "dist",
    "target",
    "build",
    "out",
    "deps",
    "generated",
    "external",
}


@dataclass(frozen=True)
class Hotspot:
    rel: str
    symbol: str
    first: int
    last: int
    line: int
    reason: str
    version: str
    score: float = 0
    share: float | None = None

    @property
    def size(self):
        return self.last - self.first + 1

    @property
    def ref(self):
        return f"{self.rel}:{self.first}-{self.last}"

    def verify(self, project: Local):
        require(
            digest(normal(project.read(self.rel).text)) == self.version,
            "热点对应源码已变化，请重新分析。",
        )


@dataclass(frozen=True)
class Budget:
    percent: float
    maximum: int
    items: list[Hotspot]

    @property
    def used(self):
        return sum(s.size for s in self.items)

    @property
    def share(self):
        if not self.items or self.items[0].share is None:
            return None
        return sum(s.share for s in self.items)


@dataclass(frozen=True)
class Report:
    files: int
    lines: int
    definitions: int
    metric: str
    warning: str
    budgets: list[Budget]
    mapped: float | None = None


def normal(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def stored(project: Local) -> Report | None:
    """Read a previous Focus report as historical evidence, checking every displayed file."""
    root = os.environ.get("CODER_FOCUS_HOME") or settings().get("focusHome") or home() / "focus-data"
    key = digest(os.path.normcase(str(project.root)))[:24]
    data = read_json(Path(root) / "reports" / key / "report.json")
    if not data:
        return None
    try:
        require(Path(data["root"]).resolve() == project.root, "历史报告属于另一个目录。")
        summary = data["summary"]
        measured = data["observed"]
        versions, budgets = {}, []
        for row in data["budgets"]:
            items = []
            for f in row["selected"]:
                rel = relative(f["file"])
                if rel not in versions:
                    versions[rel] = digest(normal(project.read(rel).text))
                require(versions[rel] == f["hash"], "入选文件已有改动，历史热点不可用，请重新扫描。")
                notes = [f"{a['kind']} L{a['line']}" for a in f.get("anchors", [])[:3]]
                notes += f.get("advice", [])[:1]
                items.append(
                    Hotspot(
                        rel,
                        f["symbol"],
                        f["start"],
                        f["end"],
                        f["line"],
                        " · ".join(notes),
                        f["hash"],
                        share=f.get("share") if measured else None,
                    )
                )
            budgets.append(Budget(float(row["percent"]), row["maxLines"], items))
        return Report(
            summary["files"],
            summary["lines"],
            summary["definitions"],
            "历史采样 · " + data["metric"] if measured else "历史静态分析",
            "已核对入选文件内容。全库规模沿用历史报告，其他文件可能已变化。",
            budgets,
            data["mapped"] if measured else None,
        )
    except (TypeError, KeyError, ValueError, OSError):
        raise CoderError("历史报告格式不兼容，请重新扫描。") from None


def _samples(path: Path):
    require(
        path.is_file() and path.stat().st_size <= 64 * 1024 * 1024,
        "请选择 64 MiB 以内的 JSON/CSV 采样。",
    )
    samples = defaultdict(list)
    total = 0.0
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            if path.suffix.lower() == ".csv":
                rows = csv.DictReader(f)
            else:
                obj = json.load(f)
                rows = obj["samples"] if isinstance(obj, dict) else obj
            for row in rows:
                weight = float(row["weight"])
                line = int(str(row["line"]))
                require(
                    math.isfinite(weight) and weight > 0 and line > 0, "采样的行号和权重必须为正数。"
                )
                samples[relative(row["file"])].append((line, weight, row.get("sha256") or ""))
                total += weight
    except (KeyError, TypeError, UnicodeError, ValueError, OSError, csv.Error):
        raise CoderError("采样需要 file、line、weight 三列，可选 sha256。") from None
    require(total > 0 and math.isfinite(total), "没有有效样本。")
    return samples, total


@dataclass(frozen=True)
class Samples:
    """Use the same imported measurements in the panel and chat, only for this project."""

    origin: str
    rows: dict[str, list[tuple[int, float, str]]]
    total: float
    versions: dict[str, str] = field(default_factory=dict, repr=False)

    @classmethod
    def load(cls, project: Local, path: Path):
        require(isinstance(project, Local), "请为本机项目导入采样。")
        return cls(project.origin, *_samples(path))


def _attribute(rows, symbols, version):
    cost = defaultdict(float)
    peak = {}
    for line, weight, expected in rows:
        require(not expected or expected == version, "采样与当前源码版本不同，请用对应版本重新采样。")
        hit = min((s for s in symbols if s.first <= line <= s.last), key=lambda s: s.size, default=None)
        if hit:
            cost[hit] += weight
            if hit not in peak or weight > peak[hit][0]:
                peak[hit] = (weight, line)
    return cost, peak


def _budget(ranked: list[Hotspot], lines: int, percent: float) -> Budget:
    limit = math.floor(lines * percent / 100)
    used, items = 0, []
    spans = defaultdict(list)
    for s in ranked:
        if s.size + used > limit:
            continue
        if any(a <= s.last and b >= s.first for a, b in spans[s.rel]):
            continue
        spans[s.rel].append((s.first, s.last))
        items.append(s)
        used += s.size
        if used == limit:
            break
    return Budget(percent, limit, items)


def _paths(project):
    if (project.root / ".git").exists():
        rows = project.git("ls-files", "--cached", "--others", "--exclude-standard", "-z").split(b"\0")
        for path in dict.fromkeys(rows):
            try:
                if path:
                    rel = relative(path.decode())
                    if not SKIP.intersection(rel.split("/")[:-1]):
                        yield rel
            except (UnicodeError, CoderError):
                continue
    else:
        yield from project.walk(SKIP)


def _index(db, text, lang, version):
    key = "v3:" + lang + ":" + version
    record = db.execute("SELECT spans FROM functions WHERE hash=?", (key,)).fetchone()
    if record:
        return [Symbol(**item) for item in json.loads(record[0])]
    spans = parse(text, lang)
    value = json.dumps(list(map(asdict, spans)), ensure_ascii=False)
    db.execute("INSERT OR REPLACE INTO functions VALUES(?,?)", (key, value))
    return spans


def scan(
    project: Local,
    profile: Path | Samples | None = None,
    *,
    cancel: Event | None = None,
    progress=lambda _: None,
    paths=None,
) -> Report:
    require(isinstance(project, Local), "热点分析仅用于本地源码。")
    if isinstance(profile, Samples):
        require(profile.origin == project.origin, "采样来自另一个项目，请重新导入。")
        samples, total = profile.rows, profile.total
    else:
        samples, total = _samples(profile) if profile else ({}, 0)
    ranked = []
    mapped = 0.0
    files = lines = definitions = skipped = 0
    with closing(sqlite3.connect(state() / "index.sqlite3", timeout=10)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS functions (hash TEXT PRIMARY KEY, spans TEXT NOT NULL)")
        for rel in _paths(project) if paths is None else paths:
            if cancel and cancel.is_set():
                raise Cancelled()
            lang = language(rel)
            if not lang or rel.endswith((".min.js", ".d.ts")):
                continue
            try:
                text = normal(project.read(rel).text)
            except CoderError:
                skipped += 1
                continue
            version = digest(text)
            if isinstance(profile, Samples) and rel in samples:
                require(
                    profile.versions.setdefault(rel, version) == version,
                    f"{rel} 在导入采样后已变化，请重新采样。",
                )
            symbols = _index(db, text, lang, version)
            files += 1
            lines += text.count("\n") + int(bool(text) and not text.endswith("\n"))
            definitions += len(symbols)
            if files % 25 == 0:
                db.commit()
                progress(f"已读 {files:,} 个文件 · {definitions:,} 个函数")
            cost, peak = _attribute(samples.get(rel, []), symbols, version)
            for s in symbols:
                if total:
                    if s not in cost:
                        continue
                    share = cost[s] / total * 100
                    mapped += share
                    score, anchor = share, peak[s][1]
                else:
                    if s.score <= 1:
                        continue
                    score, anchor, share = s.score / math.sqrt(max(s.size, 12)), s.line, None
                ranked.append(
                    Hotspot(rel, s.name, s.first, s.last, anchor, s.reason, version, score, share)
                )
    ranked.sort(key=lambda s: (-s.score, s.size, s.rel, s.first))
    warning = (
        "采样按最内层函数归属，比例分母包含未映射样本。"
        if total
        else "仅为静态线索，排序依据是循环、同步与数据搬运等特征，实际耗时需采样。"
    )
    if total and any(not v for group in samples.values() for _, _, v in group):
        warning += "部分采样没有源码指纹。"
    if skipped:
        warning += f"跳过 {skipped} 个不可读或过大的文件。"
    return Report(
        files,
        lines,
        definitions,
        "行采样权重" if total else "静态筛选",
        warning,
        [_budget(ranked, lines, n) for n in (0.1, 1.0)],
        mapped if total else None,
    )
