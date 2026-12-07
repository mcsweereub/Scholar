"""SQLite storage: topics, the questions you study, and settings.

- topics: a broad area (Sleep, Hydroponics, Rust). Holds what you already know about it and how
  familiar you are with it, which every Claude call for its questions reads.
- questions: the unit of study. One row moves through the stages in STAGES. The first three
  columns after text are your own reflections (why it matters, what you know, what a good answer
  would let you do); `frame` is Claude's sharpening (prompts.Frame, JSON); `sub_questions` and
  `predictions` are what you kept from it. Predictions are locked (`predicted_at`) before any
  sources are read, so they can't be quietly revised later. `parent_id` makes follow-up
  questions a tree.

One connection shared across threads behind a lock (the API is small and local). Every write bumps
a revision counter; the UI polls it to notice changes made by background jobs.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# The order of study. Stage 1 of the build uses frame, predict and research (= ready for sources).
STAGES = ("frame", "predict", "research", "do", "recall", "teach", "answered")
LEVELS = ("new", "some", "solid")

SCHEMA = """
CREATE TABLE IF NOT EXISTS topics (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  prior_knowledge TEXT NOT NULL DEFAULT '',  -- what you already know or believe about the area
  level TEXT NOT NULL DEFAULT 'new',         -- new | some | solid
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS topics_name ON topics(name COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS questions (
  id INTEGER PRIMARY KEY,
  topic_id INTEGER NOT NULL REFERENCES topics(id) ON DELETE CASCADE,
  parent_id INTEGER REFERENCES questions(id) ON DELETE SET NULL,  -- a follow-up of this question
  text TEXT NOT NULL,                        -- the question as you first asked it
  title TEXT NOT NULL DEFAULT '',            -- the wording you study ('' = text)
  stage TEXT NOT NULL DEFAULT 'frame',
  why TEXT NOT NULL DEFAULT '',              -- why it matters to you
  known TEXT NOT NULL DEFAULT '',            -- what you already know or believe about it
  goal TEXT NOT NULL DEFAULT '',             -- what a good answer would let you do
  frame TEXT NOT NULL DEFAULT '',            -- JSON: Claude's sharpening (prompts.Frame + model)
  sub_questions TEXT NOT NULL DEFAULT '[]',  -- JSON: [str] you kept
  predictions TEXT NOT NULL DEFAULT '[]',    -- JSON: [{prompt, guess, confidence}]
  overall_guess TEXT NOT NULL DEFAULT '',
  overall_confidence INTEGER,                -- 50..100 (%)
  predicted_at TEXT,                         -- set when locked: no edits after
  answer TEXT NOT NULL DEFAULT '',
  answered_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS questions_topic ON questions(topic_id);
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value INTEGER NOT NULL
);
INSERT OR IGNORE INTO meta(key, value) VALUES ('revision', 0);
"""

DEFAULT_SETTINGS: dict[str, Any] = {
    "model": "",              # Claude model; "" = the default (MyHub's HUB_CLAUDE_MODEL wins over both)
    "spelling": "british",    # british | american
}

JSON_COLS = {"frame": None, "sub_questions": [], "predictions": []}


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _question(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    for col, empty in JSON_COLS.items():
        raw = row.get(col) or ""
        try:
            row[col] = json.loads(raw) if raw else empty
        except json.JSONDecodeError:
            row[col] = empty
    row["title"] = row.get("title") or row["text"]
    return row


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(self.path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)
        self.db.commit()

    def close(self) -> None:
        with self.lock:
            self.db.close()

    # -- low level -----------------------------------------------------------------------------
    def all(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, tuple(params)).fetchall()]

    def one(self, sql: str, params: Iterable[Any] = ()) -> dict[str, Any] | None:
        with self.lock:
            r = self.db.execute(sql, tuple(params)).fetchone()
            return dict(r) if r else None

    def write(self, sql: str, params: Iterable[Any] = ()) -> int:
        """Run one write and bump the revision; returns lastrowid."""
        with self.lock:
            cur = self.db.execute(sql, tuple(params))
            self.db.execute("UPDATE meta SET value = value + 1 WHERE key = 'revision'")
            self.db.commit()
            return cur.lastrowid or 0

    def revision(self) -> int:
        r = self.one("SELECT value FROM meta WHERE key = 'revision'")
        return int(r["value"]) if r else 0

    def _update(self, table: str, row_id: int, values: dict[str, Any]) -> None:
        if not values:
            return
        cols = ", ".join(f"{k} = ?" for k in values)
        self.write(f"UPDATE {table} SET {cols}, updated_at = ? WHERE id = ?", [*values.values(), now(), row_id])

    # -- settings ------------------------------------------------------------------------------
    def settings(self) -> dict[str, Any]:
        out = dict(DEFAULT_SETTINGS)
        for r in self.all("SELECT key, value FROM settings"):
            if r["key"] in out:
                out[r["key"]] = json.loads(r["value"])
        return out

    def save_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        for k, v in patch.items():
            if k in DEFAULT_SETTINGS:
                self.write("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                           (k, json.dumps(v)))
        return self.settings()

    # -- topics --------------------------------------------------------------------------------
    def topics(self) -> list[dict[str, Any]]:
        return self.all(
            "SELECT t.*, COUNT(q.id) AS questions,"
            " SUM(CASE WHEN q.stage = 'answered' THEN 1 ELSE 0 END) AS answered,"
            " MAX(q.updated_at) AS last_studied"
            " FROM topics t LEFT JOIN questions q ON q.topic_id = t.id"
            " GROUP BY t.id ORDER BY COALESCE(MAX(q.updated_at), t.updated_at) DESC")

    def topic(self, topic_id: int) -> dict[str, Any] | None:
        return self.one("SELECT * FROM topics WHERE id = ?", (topic_id,))

    def topic_by_name(self, name: str) -> dict[str, Any] | None:
        return self.one("SELECT * FROM topics WHERE name = ? COLLATE NOCASE", (name.strip(),))

    def add_topic(self, name: str, description: str = "", prior_knowledge: str = "", level: str = "new") -> dict[str, Any]:
        if level not in LEVELS:
            raise ValueError(f"unknown level {level!r}")
        t = now()
        tid = self.write("INSERT INTO topics(name, description, prior_knowledge, level, created_at, updated_at) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (name.strip(), description, prior_knowledge, level, t, t))
        return self.topic(tid) or {}

    def update_topic(self, topic_id: int, values: dict[str, Any]) -> dict[str, Any] | None:
        values = {k: v for k, v in values.items() if k in ("name", "description", "prior_knowledge", "level")}
        self._update("topics", topic_id, values)
        return self.topic(topic_id)

    def delete_topic(self, topic_id: int) -> None:
        self.write("DELETE FROM topics WHERE id = ?", (topic_id,))

    # -- questions -----------------------------------------------------------------------------
    def questions(self, topic_id: int | None = None) -> list[dict[str, Any]]:
        sql = ("SELECT q.*, t.name AS topic_name FROM questions q JOIN topics t ON t.id = q.topic_id"
               + (" WHERE q.topic_id = ?" if topic_id is not None else "") + " ORDER BY q.updated_at DESC")
        return [_question(r) for r in self.all(sql, () if topic_id is None else (topic_id,))]  # type: ignore[misc]

    def question(self, qid: int) -> dict[str, Any] | None:
        return _question(self.one("SELECT q.*, t.name AS topic_name FROM questions q JOIN topics t ON t.id = q.topic_id"
                                  " WHERE q.id = ?", (qid,)))

    def add_question(self, topic_id: int, text: str, *, why: str = "", known: str = "", goal: str = "",
                     parent_id: int | None = None) -> dict[str, Any]:
        t = now()
        qid = self.write("INSERT INTO questions(topic_id, parent_id, text, why, known, goal, created_at, updated_at) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (topic_id, parent_id, text.strip(), why, known, goal, t, t))
        self._update("topics", topic_id, {})
        return self.question(qid) or {}

    def update_question(self, qid: int, values: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"title", "stage", "why", "known", "goal", "frame", "sub_questions", "predictions", "overall_guess",
                   "overall_confidence", "predicted_at", "answer", "answered_at", "topic_id", "text"}
        out: dict[str, Any] = {}
        for k, v in values.items():
            if k not in allowed:
                continue
            if k == "stage" and v not in STAGES:
                raise ValueError(f"unknown stage {v!r}")
            out[k] = json.dumps(v) if k in JSON_COLS and v is not None else ("" if k in JSON_COLS else v)
        self._update("questions", qid, out)
        return self.question(qid)

    def delete_question(self, qid: int) -> None:
        self.write("DELETE FROM questions WHERE id = ?", (qid,))
