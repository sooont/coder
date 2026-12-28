"""Local maintenance notes and protected line ranges. No source text is stored."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass

from .config import CoderError, require, state
from .workspace import Local, Source


@dataclass(frozen=True)
class Guard:
    id: int
    first: int
    last: int
    reason: str
    stale: bool

    def overlaps(self, a, b):
        return self.stale or self.first <= b and self.last >= a


def _key(source):
    return source.origin, os.path.normcase(source.rel)


@contextmanager
def _db(write=False):
    db = None
    try:
        db = sqlite3.connect(state() / "guards.sqlite3", timeout=3)
        db.execute("""CREATE TABLE IF NOT EXISTS pins (
            id INTEGER PRIMARY KEY, project TEXT, path TEXT, first INTEGER, last INTEGER,
            version TEXT, reason TEXT
        )""")
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except sqlite3.Error as exc:
        raise CoderError("维护记录暂时无法校验，文件写入已暂停。") from exc
    finally:
        if db is not None:
            db.close()


def _read(db, source):
    rows = db.execute(
        "SELECT id,first,last,reason,version FROM pins WHERE project=? AND path=? ORDER BY first",
        _key(source),
    )
    return [Guard(i, a, b, note, version != source.version) for i, a, b, note, version in rows]


def list_guards(source: Source):
    with _db() as db:
        return _read(db, source)


def protect(project: Local, selection, reason=""):
    require(isinstance(project, Local), "仅本机选区支持保护。")
    require(len(reason) <= 500, "维护理由请控制在 500 字内。")
    with _db(True) as db:
        selection.verify(project)
        source = selection.source
        a, b = selection.first, selection.last
        require(not any(g.overlaps(a, b) for g in _read(db, source)), "选区已受保护或版本不一致。")
        db.execute(
            "INSERT INTO pins(project,path,first,last,version,reason) VALUES(?,?,?,?,?,?)",
            (*_key(source), a, b, source.version, reason.strip()),
        )


def release(source: Source, guard: Guard):
    with _db(True) as db:
        require(guard in _read(db, source), "保护范围已变化，请刷新。")
        db.execute("DELETE FROM pins WHERE id=? AND project=? AND path=?", (guard.id, *_key(source)))


@contextmanager
def checked_write(before: Source, after: Source):
    """Check original lines and advance their offsets only after a successful write."""
    with _db(True) as db:
        guards = _read(db, before)
        if not guards:
            yield
            return
        require(
            not any(g.stale for g in guards), "有受保护的文件发生外部改动。请核对并重新设置保护范围。"
        )
        old, new = before.lines, after.lines
        prefix = 0
        while prefix < min(len(old), len(new)) and old[prefix] == new[prefix]:
            prefix += 1
        suffix = 0
        while suffix < min(len(old), len(new)) - prefix and old[-1 - suffix] == new[-1 - suffix]:
            suffix += 1
        for guard in guards:
            if guard.last <= prefix:
                delta = 0
            elif guard.first > len(old) - suffix:
                delta = len(new) - len(old)
            else:
                raise CoderError(f"L{guard.first}–{guard.last} 已保护。" + guard.reason)
            db.execute(
                "UPDATE pins SET first=first+?,last=last+?,version=? WHERE id=?",
                (delta, delta, after.version, guard.id),
            )
        yield
