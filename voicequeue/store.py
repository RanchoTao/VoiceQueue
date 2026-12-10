"""SQLite storage. One file, no migrations framework, no ORM."""
from __future__ import annotations

import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    id         TEXT PRIMARY KEY,
    kind       TEXT NOT NULL,              -- short | long | reply | quote
    status     TEXT NOT NULL,              -- review | approved | rejected | sent | failed | unknown
    text       TEXT NOT NULL,
    target     TEXT NOT NULL DEFAULT '',   -- tweet URL for reply / quote
    idea       TEXT NOT NULL DEFAULT '',
    reason     TEXT NOT NULL DEFAULT '',   -- why it was rejected (teaches the voice)
    due_at     TEXT NOT NULL DEFAULT '',
    sent_at    TEXT NOT NULL DEFAULT '',
    remote_id  TEXT NOT NULL DEFAULT '',
    error      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS posts_status ON posts(status, due_at);
CREATE TABLE IF NOT EXISTS samples (
    id         TEXT PRIMARY KEY,
    text       TEXT NOT NULL UNIQUE,
    source     TEXT NOT NULL,              -- archive | paste | approved | rejected
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""

POST_FIELDS = ("kind", "status", "text", "target", "idea", "reason", "due_at",
               "sent_at", "remote_id", "error")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._db.executescript(SCHEMA)

    # ---------- posts ----------
    def add_post(self, kind: str, text: str, *, target: str = "", idea: str = "",
                 status: str = "review") -> dict[str, Any]:
        pid = uuid.uuid4().hex[:10]
        t = now()
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO posts (id, kind, status, text, target, idea, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?)", (pid, kind, status, text, target, idea, t, t))
        return self.get(pid)

    def get(self, pid: str) -> dict[str, Any]:
        with self._lock:
            row = self._db.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone()
        if row is None:
            raise KeyError(pid)
        return dict(row)

    def update(self, pid: str, **fields: Any) -> dict[str, Any]:
        bad = set(fields) - set(POST_FIELDS)
        if bad:
            raise ValueError(f"unknown fields: {bad}")
        if fields:
            cols = ", ".join(f"{k}=?" for k in fields)
            with self._lock, self._db:
                self._db.execute(f"UPDATE posts SET {cols}, updated_at=? WHERE id=?",
                                 (*fields.values(), now(), pid))
        return self.get(pid)

    def posts(self, *statuses: str, limit: int = 200) -> list[dict[str, Any]]:
        q = "SELECT * FROM posts"
        args: list[Any] = []
        if statuses:
            q += f" WHERE status IN ({','.join('?' * len(statuses))})"
            args += statuses
        q += " ORDER BY CASE WHEN due_at='' THEN 1 ELSE 0 END, due_at, created_at DESC LIMIT ?"
        with self._lock:
            return [dict(r) for r in self._db.execute(q, (*args, limit))]

    def recent_texts(self, limit: int = 40) -> list[str]:
        with self._lock:
            rows = self._db.execute(
                "SELECT text FROM posts WHERE status IN ('sent','approved','review')"
                " ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [r["text"] for r in rows]

    def counts(self) -> dict[str, int]:
        with self._lock:
            rows = self._db.execute(
                "SELECT status, COUNT(*) AS n FROM posts GROUP BY status").fetchall()
        return {r["status"]: r["n"] for r in rows}

    def sent_since(self, iso: str) -> int:
        with self._lock:
            return self._db.execute(
                "SELECT COUNT(*) FROM posts WHERE status IN ('sent','unknown') AND sent_at>=?",
                (iso,)).fetchone()[0]

    def taken_slots(self, since: str) -> list[str]:
        with self._lock:
            rows = self._db.execute(
                "SELECT due_at FROM posts WHERE due_at>=? AND status IN ('approved','sent','unknown')",
                (since,)).fetchall()
        return [r["due_at"] for r in rows]

    # ---------- voice samples ----------
    def add_sample(self, text: str, source: str) -> bool:
        text = text.strip()
        if not text:
            return False
        with self._lock, self._db:
            cur = self._db.execute(
                "INSERT OR IGNORE INTO samples (id, text, source, created_at) VALUES (?,?,?,?)",
                (uuid.uuid4().hex[:10], text, source, now()))
        return cur.rowcount > 0

    def samples(self, *sources: str) -> list[dict[str, Any]]:
        q = "SELECT * FROM samples"
        if sources:
            q += f" WHERE source IN ({','.join('?' * len(sources))})"
        q += " ORDER BY created_at DESC"
        with self._lock:
            return [dict(r) for r in self._db.execute(q, sources)]

    def delete_sample(self, sid: str) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM samples WHERE id=?", (sid,))

    # ---------- kv ----------
    def kv_get(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._db.execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
        return row["v"] if row else default

    def kv_set(self, key: str, value: str) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT INTO kv (k, v) VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                             (key, value))
