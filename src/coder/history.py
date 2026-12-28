"""Small, shared desktop/CLI transcript store outside the project."""

from __future__ import annotations

import re
import secrets
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path

from .config import require, state


@dataclass(frozen=True)
class Thread:
    id: str
    title: str
    updated: float


@dataclass(frozen=True)
class Turn:
    question: str
    answer: str
    context: str
    review: tuple | None = field(default=None, repr=False, compare=False)

    @property
    def refs(self) -> tuple[str, ...]:
        """Only the workbench's source locations, never guessed links in Markdown."""
        return tuple(s for s in self.context.splitlines()[1:] if re.fullmatch(r"[^:]+:\d+-\d+", s))

    @property
    def urls(self) -> tuple[str, ...]:
        return tuple(
            s[1:] for s in self.context.splitlines()[1:] if re.fullmatch(r"@https?://[^\s]+", s)
        )


class History:
    def __init__(self, path: Path | None = None):
        self.path = path or state() / "history.sqlite3"
        with closing(self.db()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, project TEXT NOT NULL, model TEXT NOT NULL,
                    title TEXT NOT NULL, updated REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS by_project ON sessions(project, model, updated DESC);
                CREATE TABLE IF NOT EXISTS turns (
                    id INTEGER PRIMARY KEY, session TEXT REFERENCES sessions(id) ON DELETE CASCADE,
                    question TEXT NOT NULL, answer TEXT NOT NULL, context TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS by_session ON turns(session,id);
            """)

    def db(self):
        db = sqlite3.connect(self.path, timeout=4)
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def sessions(self, project: str, model: str, query="") -> list[Thread]:
        with closing(self.db()) as db:
            rows = db.execute(
                """SELECT id,title,updated FROM sessions WHERE project=? AND model=?
                   AND (instr(lower(title),lower(?)) OR EXISTS
                    (SELECT 1 FROM turns WHERE session=sessions.id AND instr(lower(question),lower(?))))
                   ORDER BY updated DESC LIMIT 120""",
                (project, model, query, query),
            )
            return [Thread(*row) for row in rows]

    @staticmethod
    def _check(db, project, model, session):
        row = db.execute("SELECT project,model FROM sessions WHERE id=?", (session,)).fetchone()
        require(row == (project, model), "该会话属于其他项目或连接，请重新选择。")

    def load(self, project: str, model: str, session: str) -> list[Turn]:
        if not session:
            return []
        with closing(self.db()) as db:
            self._check(db, project, model, session)
            rows = db.execute(
                "SELECT question,answer,context FROM turns WHERE session=? ORDER BY id DESC LIMIT 100",
                (session,),
            )
            return [Turn(*row) for row in rows][::-1]

    def add(self, project: str, model: str, session: str, turn: Turn) -> str:
        now = time.time()
        with closing(self.db()) as db, db:
            if session:
                self._check(db, project, model, session)
                db.execute("UPDATE sessions SET updated=? WHERE id=?", (now, session))
            else:
                session = secrets.token_hex(10)
                title = " ".join(turn.question.split())[:64]
                db.execute(
                    "INSERT INTO sessions VALUES(?,?,?,?,?)", (session, project, model, title, now)
                )
            db.execute(
                "INSERT INTO turns(session,question,answer,context) VALUES(?,?,?,?)",
                (session, turn.question, turn.answer, turn.context),
            )
        return session
