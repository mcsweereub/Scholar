"""SQLite storage: topics, the questions you study, and settings.

- topics: a broad area (Sleep, Hydroponics, Rust). Holds what you already know about it and how
  familiar you are with it, which every Claude call for its questions reads.
- questions: the unit of study. One row moves through the stages in STAGES. The first three
  columns after text are your own reflections (why it matters, what you know, what a good answer
  would let you do); `frame` is Claude's sharpening (prompts.Frame, JSON); `sub_questions` and
  `predictions` are what you kept from it. Predictions are locked (`predicted_at`) before any
  sources are read, so they can't be quietly revised later. `parent_id` makes follow-up
  questions a tree.
- mode: "study" (the stages above) or "research" (a report: no stages, `report` holds what report.py adds to
  the shared research/synthesis columns). "Study this" makes a study question from a report: from_report links
  back, and answer_seen_at says its predictions were made after reading the answer.
- sources / question_sources: what the searches found, and the S1..Sn labels Claude saw per question.
- exercises: the Do stage. Practical things to try, each with steps and a check (how you'll know you
  were right), based on the question's sources (labels, already checked). Your log of what you did
  and what happened, and Claude's feedback against the check.
- attempts: Recall (what you remembered, sources closed) and Teach (your explanation to a persona), each
  with Claude's marking. Saved before marking, so a failed Claude call never loses your writing.
- cards: recall prompts (front question, back answer from the sources) with FSRS-lite state (srs.py);
  reviews: one row per review. notifications: what MyHub's bell has been told (one per key).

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
MODES = ("study", "research")
DEFAULT_REPORT_TOPIC = "Research"  # where a report goes when you don't name a topic
LEVELS = ("new", "some", "solid")
EXERCISE_KINDS = ("experiment", "build", "observe", "apply", "explain", "claim_check", "problem")
EXERCISE_STATUSES = ("suggested", "doing", "done", "skipped")
DIFFICULTIES = ("easy", "medium", "stretch")

SCHEMA = """
CREATE TABLE IF NOT EXISTS topics (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  prior_knowledge TEXT NOT NULL DEFAULT '',  -- what you already know or believe about the area
  level TEXT NOT NULL DEFAULT 'new',         -- new | some | solid
  plan TEXT NOT NULL DEFAULT '',             -- JSON study plan: when, where, minutes, days, habit_id, habit_name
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
  research TEXT NOT NULL DEFAULT '',         -- JSON: the last search (plan, provider report, exclusions, overview)
  synthesis TEXT NOT NULL DEFAULT '',        -- JSON: prompts.Synthesis, ids already checked against the sources sent
  answer_review TEXT NOT NULL DEFAULT '',    -- JSON: prompts.AnswerReview + calibration: your answer vs your predictions
  answer TEXT NOT NULL DEFAULT '',
  answered_at TEXT,
  mode TEXT NOT NULL DEFAULT 'study',        -- MODES
  report TEXT NOT NULL DEFAULT '',           -- JSON: a research report (report.py); '' = none yet
  from_report INTEGER REFERENCES questions(id) ON DELETE SET NULL,  -- the report this study question came from
  answer_seen_at TEXT,                       -- set when you'd read the report before predicting
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS questions_topic ON questions(topic_id);
CREATE TABLE IF NOT EXISTS sources (
  id INTEGER PRIMARY KEY,
  key TEXT NOT NULL UNIQUE,                  -- doi:<doi> or <provider>:<id>
  doi TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL,
  year INTEGER,
  authors TEXT NOT NULL DEFAULT '',
  venue TEXT NOT NULL DEFAULT '',
  venue_type TEXT NOT NULL DEFAULT '',
  pub_types TEXT NOT NULL DEFAULT '[]',      -- JSON
  tier TEXT NOT NULL DEFAULT 'unknown',      -- sources.model.TIERS
  tier_by TEXT NOT NULL DEFAULT 'metadata',  -- metadata | claude (classified from the abstract)
  abstract TEXT NOT NULL DEFAULT '',
  tldr TEXT NOT NULL DEFAULT '',
  url TEXT NOT NULL DEFAULT '',
  oa_url TEXT NOT NULL DEFAULT '',
  cited_by INTEGER,
  influential INTEGER,
  percentile REAL,
  updates TEXT NOT NULL DEFAULT '[]',        -- JSON: Crossref updated-by notices
  flags TEXT NOT NULL DEFAULT '[]',          -- JSON: [{code, kind, label}]
  funders TEXT NOT NULL DEFAULT '[]',        -- JSON
  providers TEXT NOT NULL DEFAULT '[]',      -- JSON
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS question_sources (
  question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
  source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
  label TEXT NOT NULL,                       -- S1, S2... as Claude saw it for this question
  rank INTEGER NOT NULL DEFAULT 0,
  queries TEXT NOT NULL DEFAULT '[]',        -- JSON: which searches found it
  appraisal TEXT NOT NULL DEFAULT '',        -- JSON: prompts.Appraisal (design, who, relevance, caveat)
  reading TEXT NOT NULL DEFAULT '',          -- JSON: how much of it a report read (report.py): {level, via, url, version, note}
  PRIMARY KEY (question_id, source_id)
);
CREATE INDEX IF NOT EXISTS qs_source ON question_sources(source_id);
CREATE TABLE IF NOT EXISTS exercises (
  id INTEGER PRIMARY KEY,
  question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
  position INTEGER NOT NULL DEFAULT 0,
  origin TEXT NOT NULL DEFAULT 'claude',     -- claude | you
  kind TEXT NOT NULL,                        -- EXERCISE_KINDS
  title TEXT NOT NULL,
  why TEXT NOT NULL DEFAULT '',              -- how it connects to the question and the evidence
  steps TEXT NOT NULL DEFAULT '[]',          -- JSON: [str]
  materials TEXT NOT NULL DEFAULT '[]',      -- JSON: [str]
  minutes INTEGER,
  difficulty TEXT NOT NULL DEFAULT 'easy',   -- easy | medium | stretch
  check_text TEXT NOT NULL DEFAULT '',       -- how you'll know you were right
  solution TEXT NOT NULL DEFAULT '',         -- worked answer (problems, claim checks): shown after you try
  sources TEXT NOT NULL DEFAULT '[]',        -- JSON: [S#] labels of this question's sources
  status TEXT NOT NULL DEFAULT 'suggested',  -- EXERCISE_STATUSES
  planned_for TEXT,                          -- YYYY-MM-DD you plan to do it
  did TEXT NOT NULL DEFAULT '',              -- your log: what you did
  result TEXT NOT NULL DEFAULT '',           -- your log: what happened
  logged_at TEXT,
  feedback TEXT NOT NULL DEFAULT '',         -- JSON: prompts.Feedback + model
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS exercises_question ON exercises(question_id);
CREATE TABLE IF NOT EXISTS attempts (
  id INTEGER PRIMARY KEY,
  question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,                        -- recall | teach
  persona TEXT NOT NULL DEFAULT '',          -- teach: who you explained it to
  text TEXT NOT NULL,
  marking TEXT NOT NULL DEFAULT '',          -- JSON: prompts.RecallMarking / TeachCritique + model ('' = not marked yet)
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS attempts_question ON attempts(question_id);
CREATE TABLE IF NOT EXISTS cards (
  id INTEGER PRIMARY KEY,
  question_id INTEGER NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
  attempt_id INTEGER REFERENCES attempts(id) ON DELETE SET NULL,
  origin TEXT NOT NULL DEFAULT 'recall',     -- recall | teach | you
  front TEXT NOT NULL,
  back TEXT NOT NULL,
  sources TEXT NOT NULL DEFAULT '[]',        -- JSON: [S#] labels of the question's sources
  due TEXT NOT NULL,                         -- YYYY-MM-DD
  stability REAL,
  difficulty REAL,
  reps INTEGER NOT NULL DEFAULT 0,
  lapses INTEGER NOT NULL DEFAULT 0,
  last_review TEXT,
  suspended INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS cards_due ON cards(due);
CREATE INDEX IF NOT EXISTS cards_question ON cards(question_id);
CREATE TABLE IF NOT EXISTS reviews (
  id INTEGER PRIMARY KEY,
  card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
  rating INTEGER NOT NULL,                   -- 1 again, 2 hard, 3 good, 4 easy
  answer TEXT NOT NULL DEFAULT '',
  elapsed_days INTEGER NOT NULL DEFAULT 0,
  scheduled_days INTEGER NOT NULL DEFAULT 0,
  reviewed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reviews_card ON reviews(card_id);
CREATE TABLE IF NOT EXISTS notifications (
  id INTEGER PRIMARY KEY,
  key TEXT NOT NULL UNIQUE,                  -- e.g. due:2026-12-07, so each is sent once
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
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
    "openalex_key": "",       # free key (openalex.org/settings/api): $1/day instead of a shared $0.10
    "s2_key": "",             # free Semantic Scholar key; without one Semantic Scholar is skipped
    "tavily_key": "",         # Tavily key (tavily.com, ~1,000 free searches a month) for web pages
    "web_sources": False,     # add a few web pages (tier "web", never research) to the shortlist
    "momentum_dir": "",       # Momentum's project folder (its CLI); "" = Momentum links off
    "momentum_auto": False,   # log a finished exercise's minutes to the topic's habit
}
SECRET_SETTINGS = ("openalex_key", "s2_key", "tavily_key")

# Columns added after a table was first created: (table, column, definition).
MIGRATIONS = [
    ("questions", "research", "TEXT NOT NULL DEFAULT ''"),
    ("questions", "synthesis", "TEXT NOT NULL DEFAULT ''"),
    ("questions", "answer_review", "TEXT NOT NULL DEFAULT ''"),
    ("topics", "plan", "TEXT NOT NULL DEFAULT ''"),
    ("questions", "mode", "TEXT NOT NULL DEFAULT 'study'"),
    ("questions", "report", "TEXT NOT NULL DEFAULT ''"),
    ("questions", "from_report", "INTEGER REFERENCES questions(id) ON DELETE SET NULL"),
    ("questions", "answer_seen_at", "TEXT"),
    ("question_sources", "reading", "TEXT NOT NULL DEFAULT ''"),
]
SOURCE_JSON = ("pub_types", "updates", "flags", "funders", "providers")

EXERCISE_JSON = {"steps": [], "materials": [], "sources": [], "feedback": None}
EXERCISE_COLS = ("position", "origin", "kind", "title", "why", "steps", "materials", "minutes", "difficulty", "check_text",
                 "solution", "sources", "status", "planned_for", "did", "result", "logged_at", "feedback")

JSON_COLS = {"frame": None, "sub_questions": [], "predictions": [], "research": None, "synthesis": None, "answer_review": None,
             "report": None}


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _decode(row: dict[str, Any], cols: dict[str, Any]) -> dict[str, Any]:
    for col, empty in cols.items():
        raw = row.get(col) or ""
        try:
            row[col] = json.loads(raw) if raw else empty
        except json.JSONDecodeError:
            row[col] = empty
    return row


def _exercise(row: dict[str, Any] | None) -> dict[str, Any] | None:
    return _decode(row, EXERCISE_JSON) if row else None


def _topic(row: dict[str, Any] | None) -> dict[str, Any] | None:
    return _decode(row, {"plan": None}) if row else None


def _question(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    _decode(row, JSON_COLS)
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
        self._migrate()
        self.db.executescript(SCHEMA)
        self.db.commit()

    def _migrate(self) -> None:
        for table, col, definition in MIGRATIONS:
            cols = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
            if cols and col not in cols:
                self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {definition}")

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
        return [_topic(r) for r in self.all(
            "SELECT t.*, COUNT(q.id) AS questions,"
            " SUM(CASE WHEN q.stage = 'answered' THEN 1 ELSE 0 END) AS answered,"
            " MAX(q.updated_at) AS last_studied"
            " FROM topics t LEFT JOIN questions q ON q.topic_id = t.id"
            " GROUP BY t.id ORDER BY COALESCE(MAX(q.updated_at), t.updated_at) DESC")]  # type: ignore[misc]

    def topic(self, topic_id: int) -> dict[str, Any] | None:
        return _topic(self.one("SELECT * FROM topics WHERE id = ?", (topic_id,)))

    def topic_by_name(self, name: str) -> dict[str, Any] | None:
        return _topic(self.one("SELECT * FROM topics WHERE name = ? COLLATE NOCASE", (name.strip(),)))

    def add_topic(self, name: str, description: str = "", prior_knowledge: str = "", level: str = "new") -> dict[str, Any]:
        if level not in LEVELS:
            raise ValueError(f"unknown level {level!r}")
        t = now()
        tid = self.write("INSERT INTO topics(name, description, prior_knowledge, level, created_at, updated_at) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (name.strip(), description, prior_knowledge, level, t, t))
        return self.topic(tid) or {}

    def report_topic(self, name: str) -> dict[str, Any]:
        """The named topic, created if it's new; without a name, the shared one for reports."""
        name = name.strip() or DEFAULT_REPORT_TOPIC
        return self.topic_by_name(name) or self.add_topic(name)

    def update_topic(self, topic_id: int, values: dict[str, Any]) -> dict[str, Any] | None:
        values = {k: v for k, v in values.items() if k in ("name", "description", "prior_knowledge", "level", "plan")}
        if "plan" in values:
            values["plan"] = json.dumps(values["plan"]) if values["plan"] else ""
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
                     parent_id: int | None = None, mode: str = "study") -> dict[str, Any]:
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r}")
        t = now()
        qid = self.write("INSERT INTO questions(topic_id, parent_id, text, why, known, goal, mode, created_at, updated_at) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (topic_id, parent_id, text.strip(), why, known, goal, mode, t, t))
        self._update("topics", topic_id, {})
        return self.question(qid) or {}

    def study_from_report(self, qid: int) -> dict[str, Any]:
        """The study question made from a report, created the first time. It gets its own copy of the evidence
        (same S-numbers), so updating the report later can't renumber what you're studying."""
        with self.lock:
            old = self.one("SELECT id FROM questions WHERE from_report = ? ORDER BY id LIMIT 1", (qid,))
            if old:
                return self.question(old["id"]) or {}
            src = self.question(qid)
            if not src:
                raise ValueError(f"no question {qid}")
            new = self.add_question(src["topic_id"], src["text"], why=src["why"], known=src["known"], goal=src["goal"])
            self.db.execute("INSERT INTO question_sources(question_id, source_id, label, rank, queries, appraisal, reading)"
                            " SELECT ?, source_id, label, rank, queries, appraisal, reading FROM question_sources WHERE question_id = ?",
                            (new["id"], qid))
            self._update("questions", new["id"], {"from_report": qid, "answer_seen_at": now()})
            return self.update_question(new["id"], {"title": src["title"], "research": src["research"],
                                                    "synthesis": src["synthesis"]}) or {}

    def update_question(self, qid: int, values: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"title", "stage", "why", "known", "goal", "frame", "sub_questions", "predictions", "overall_guess",
                   "overall_confidence", "predicted_at", "answer", "answered_at", "topic_id", "text", "research", "synthesis",
               "answer_review", "report"}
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

    # -- sources -------------------------------------------------------------------------------
    @staticmethod
    def _source(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if not row:
            return None
        for col in SOURCE_JSON + ("queries",):
            if col in row:
                try:
                    row[col] = json.loads(row[col] or "[]")
                except json.JSONDecodeError:
                    row[col] = []
        return _decode(row, {c: None for c in ("appraisal", "reading") if c in row})

    def upsert_source(self, values: dict[str, Any]) -> int:
        """Insert or refresh a source by key; returns its id. A tier Claude classified is kept unless the
        metadata now gives one."""
        cols = ["doi", "title", "year", "authors", "venue", "venue_type", "pub_types", "tier", "abstract", "tldr", "url",
                "oa_url", "cited_by", "influential", "percentile", "updates", "flags", "funders", "providers"]
        v = {c: (json.dumps(values.get(c) or []) if c in SOURCE_JSON else values.get(c)) for c in cols}
        for c in ("doi", "authors", "venue", "venue_type", "abstract", "tldr", "url", "oa_url"):
            v[c] = v[c] or ""
        v["tier"] = v["tier"] or "unknown"
        t = now()
        with self.lock:
            old = self.one("SELECT id, tier, tier_by FROM sources WHERE key = ?", (values["key"],))
            if old:
                if v["tier"] == "unknown" and old["tier_by"] == "claude":
                    v["tier"] = old["tier"]
                sets = ", ".join(f"{c} = ?" for c in cols)
                self.write(f"UPDATE sources SET {sets}, updated_at = ? WHERE id = ?", [*v.values(), t, old["id"]])
                return int(old["id"])
            names = ", ".join(["key", *cols, "created_at", "updated_at"])
            marks = ", ".join("?" * (len(cols) + 3))
            return self.write(f"INSERT INTO sources({names}) VALUES ({marks})", [values["key"], *v.values(), t, t])

    def set_source_tier(self, source_id: int, tier: str) -> None:
        self.write("UPDATE sources SET tier = ?, tier_by = 'claude' WHERE id = ? AND tier = 'unknown'", (tier, source_id))

    def link_sources(self, qid: int, links: list[dict[str, Any]]) -> None:
        """Replace the question's sources: [{source_id, label, rank, queries, reading}]."""
        with self.lock:
            self.db.execute("DELETE FROM question_sources WHERE question_id = ?", (qid,))
            self.db.executemany(
                "INSERT INTO question_sources(question_id, source_id, label, rank, queries, reading) VALUES (?, ?, ?, ?, ?, ?)",
                [(qid, x["source_id"], x["label"], x["rank"], json.dumps(x.get("queries") or []),
                  json.dumps(x["reading"]) if x.get("reading") else "") for x in links])
            self.db.execute("UPDATE meta SET value = value + 1 WHERE key = 'revision'")
            self.db.commit()

    def set_appraisal(self, qid: int, source_id: int, appraisal: dict[str, Any]) -> None:
        self.write("UPDATE question_sources SET appraisal = ? WHERE question_id = ? AND source_id = ?",
                   (json.dumps(appraisal), qid, source_id))

    def question_sources(self, qid: int) -> list[dict[str, Any]]:
        rows = self.all("SELECT s.*, qs.label, qs.rank, qs.queries, qs.appraisal, qs.reading FROM question_sources qs"
                        " JOIN sources s ON s.id = qs.source_id WHERE qs.question_id = ? ORDER BY qs.rank", (qid,))
        return [self._source(r) for r in rows]  # type: ignore[misc]

    def source(self, source_id: int) -> dict[str, Any] | None:
        return self._source(self.one("SELECT * FROM sources WHERE id = ?", (source_id,)))

    def source_questions(self, source_id: int) -> list[dict[str, Any]]:
        return self.all("SELECT q.id, q.title, q.text, qs.label, t.name AS topic_name FROM question_sources qs"
                        " JOIN questions q ON q.id = qs.question_id JOIN topics t ON t.id = q.topic_id"
                        " WHERE qs.source_id = ? ORDER BY q.updated_at DESC", (source_id,))

    def library(self, topic_id: int | None = None, tier: str | None = None, text: str = "") -> list[dict[str, Any]]:
        """Every source linked to a question, with the topics and number of questions that use it."""
        where, params = [], []
        if topic_id is not None:
            where.append("q.topic_id = ?")
            params.append(topic_id)
        if tier:
            where.append("s.tier = ?")
            params.append(tier)
        if text.strip():
            where.append("(s.title LIKE ? OR s.authors LIKE ? OR s.venue LIKE ?)")
            params += [f"%{text.strip()}%"] * 3
        sql = ("SELECT s.*, COUNT(DISTINCT q.id) AS used_by, GROUP_CONCAT(DISTINCT t.name) AS topics FROM sources s"
               " JOIN question_sources qs ON qs.source_id = s.id JOIN questions q ON q.id = qs.question_id"
               " JOIN topics t ON t.id = q.topic_id" + (" WHERE " + " AND ".join(where) if where else "")
               + " GROUP BY s.id ORDER BY s.updated_at DESC LIMIT 500")
        return [self._source(r) for r in self.all(sql, params)]  # type: ignore[misc]

    # -- exercises -----------------------------------------------------------------------------
    @staticmethod
    def _exercise_values(values: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in values.items():
            if k not in EXERCISE_COLS:
                continue
            if k == "kind" and v not in EXERCISE_KINDS:
                raise ValueError(f"unknown exercise kind {v!r}")
            if k == "status" and v not in EXERCISE_STATUSES:
                raise ValueError(f"unknown exercise status {v!r}")
            if k == "difficulty" and v not in DIFFICULTIES:
                v = "medium"
            out[k] = (json.dumps(v) if v is not None else "") if k in EXERCISE_JSON else v
        return out

    def exercises(self, qid: int) -> list[dict[str, Any]]:
        rows = self.all("SELECT * FROM exercises WHERE question_id = ? ORDER BY position, id", (qid,))
        return [_exercise(r) for r in rows]  # type: ignore[misc]

    def exercise(self, eid: int) -> dict[str, Any] | None:
        return _exercise(self.one("SELECT * FROM exercises WHERE id = ?", (eid,)))

    def add_exercises(self, qid: int, items: list[dict[str, Any]], *, replace_suggested: bool = False) -> list[int]:
        """Add exercises after the existing ones. `replace_suggested` first removes Claude's suggestions you
        haven't started; anything you started, finished, skipped or wrote yourself stays."""
        t = now()
        ids = []
        with self.lock:
            if replace_suggested:
                self.db.execute("DELETE FROM exercises WHERE question_id = ? AND status = 'suggested' AND origin = 'claude'",
                                (qid,))
            r = self.db.execute("SELECT COALESCE(MAX(position), -1) FROM exercises WHERE question_id = ?", (qid,)).fetchone()
            pos = int(r[0]) + 1
            for i, item in enumerate(items):
                v = self._exercise_values({**item, "position": pos + i})
                names = ", ".join(["question_id", *v, "created_at", "updated_at"])
                marks = ", ".join("?" * (len(v) + 3))
                cur = self.db.execute(f"INSERT INTO exercises({names}) VALUES ({marks})", [qid, *v.values(), t, t])
                ids.append(int(cur.lastrowid or 0))
            self.db.execute("UPDATE meta SET value = value + 1 WHERE key = 'revision'")
            self.db.commit()
        return ids

    def update_exercise(self, eid: int, values: dict[str, Any]) -> dict[str, Any] | None:
        self._update("exercises", eid, self._exercise_values(values))
        return self.exercise(eid)

    def delete_exercise(self, eid: int) -> None:
        self.write("DELETE FROM exercises WHERE id = ?", (eid,))

    # -- recall & teach attempts ---------------------------------------------------------------
    @staticmethod
    def _attempt(row: dict[str, Any] | None) -> dict[str, Any] | None:
        return _decode(row, {"marking": None}) if row else None

    def attempts(self, qid: int) -> list[dict[str, Any]]:
        rows = self.all("SELECT * FROM attempts WHERE question_id = ? ORDER BY id DESC", (qid,))
        return [self._attempt(r) for r in rows]  # type: ignore[misc]

    def attempt(self, aid: int) -> dict[str, Any] | None:
        return self._attempt(self.one("SELECT * FROM attempts WHERE id = ?", (aid,)))

    def add_attempt(self, qid: int, kind: str, text: str, persona: str = "") -> dict[str, Any]:
        if kind not in ("recall", "teach"):
            raise ValueError(f"unknown attempt kind {kind!r}")
        t = now()
        aid = self.write("INSERT INTO attempts(question_id, kind, persona, text, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                         (qid, kind, persona, text, t, t))
        return self.attempt(aid) or {}

    def set_marking(self, aid: int, marking: dict[str, Any]) -> None:
        self._update("attempts", aid, {"marking": json.dumps(marking)})

    def delete_attempt(self, aid: int) -> None:
        self.write("DELETE FROM attempts WHERE id = ?", (aid,))

    # -- recall cards & review -----------------------------------------------------------------
    @staticmethod
    def _card(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if not row:
            return None
        _decode(row, {"sources": []})
        row["suspended"] = bool(row["suspended"])
        return row

    def cards(self, qid: int) -> list[dict[str, Any]]:
        return [self._card(r) for r in self.all("SELECT * FROM cards WHERE question_id = ? ORDER BY id", (qid,))]  # type: ignore[misc]

    def card(self, cid: int) -> dict[str, Any] | None:
        return self._card(self.one("SELECT * FROM cards WHERE id = ?", (cid,)))

    def add_cards(self, qid: int, items: list[dict[str, Any]], due: str, attempt_id: int | None = None) -> list[int]:
        """[{front, back, sources, origin}], due from `due` (new cards are due straight away)."""
        t = now()
        ids = []
        with self.lock:
            for c in items:
                cur = self.db.execute(
                    "INSERT INTO cards(question_id, attempt_id, origin, front, back, sources, due, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (qid, attempt_id, c.get("origin", "recall"), c["front"], c["back"], json.dumps(c.get("sources") or []), due, t, t))
                ids.append(int(cur.lastrowid or 0))
            self.db.execute("UPDATE meta SET value = value + 1 WHERE key = 'revision'")
            self.db.commit()
        return ids

    def update_card(self, cid: int, values: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"front", "back", "suspended", "due", "stability", "difficulty", "reps", "lapses", "last_review"}
        out = {k: (int(v) if k == "suspended" else v) for k, v in values.items() if k in allowed}
        self._update("cards", cid, out)
        return self.card(cid)

    def delete_card(self, cid: int) -> None:
        self.write("DELETE FROM cards WHERE id = ?", (cid,))

    def record_review(self, cid: int, rating: int, answer: str, sched: dict[str, Any]) -> dict[str, Any] | None:
        with self.lock:
            self.db.execute("INSERT INTO reviews(card_id, rating, answer, elapsed_days, scheduled_days, reviewed_at)"
                            " VALUES (?, ?, ?, ?, ?, ?)",
                            (cid, rating, answer, sched["elapsed_days"], sched["scheduled_days"], now()))
            self.update_card(cid, {k: sched[k] for k in ("due", "stability", "difficulty", "reps", "lapses", "last_review")})
        return self.card(cid)

    def due_cards(self, today: str, *, topic_id: int | None = None, question_id: int | None = None,
                  limit: int = 100) -> list[dict[str, Any]]:
        """Cards due today or earlier, oldest due first (new cards last), with their question and topic."""
        where, params = ["c.due <= ?", "c.suspended = 0"], [today]
        if topic_id is not None:
            where.append("q.topic_id = ?")
            params.append(topic_id)
        if question_id is not None:
            where.append("c.question_id = ?")
            params.append(question_id)
        rows = self.all("SELECT c.*, q.title AS question_title, q.text AS question_text, t.name AS topic_name FROM cards c"
                        " JOIN questions q ON q.id = c.question_id JOIN topics t ON t.id = q.topic_id WHERE "
                        + " AND ".join(where) + " ORDER BY (c.reps = 0), c.due, c.id LIMIT ?", [*params, limit])
        for r in rows:
            r["question_title"] = r["question_title"] or r["question_text"]
        return [self._card(r) for r in rows]  # type: ignore[misc]

    def card_counts(self, today: str) -> dict[str, int]:
        r = self.one("SELECT COUNT(*) AS total, SUM(CASE WHEN due <= ? AND suspended = 0 THEN 1 ELSE 0 END) AS due,"
                     " SUM(CASE WHEN due <= ? AND suspended = 0 AND reps = 0 THEN 1 ELSE 0 END) AS new FROM cards",
                     (today, today)) or {}
        return {k: int(r.get(k) or 0) for k in ("total", "due", "new")}

    def reviewed_on(self, day: str) -> int:
        r = self.one("SELECT COUNT(*) AS n FROM reviews WHERE substr(reviewed_at, 1, 10) = ?", (day,))
        return int(r["n"]) if r else 0

    def planned_exercises(self, today: str) -> list[dict[str, Any]]:
        """Exercises in progress, or planned for today or earlier and not yet done."""
        return self.all(
            "SELECT e.id, e.title, e.kind, e.status, e.planned_for, e.minutes, e.question_id, q.title AS question_title,"
            " q.text AS question_text FROM exercises e JOIN questions q ON q.id = e.question_id"
            " WHERE e.status IN ('suggested', 'doing') AND (e.status = 'doing' OR (e.planned_for IS NOT NULL AND e.planned_for <= ?))"
            " ORDER BY (e.planned_for IS NULL), e.planned_for, e.id LIMIT 30", (today,))

    # -- notifications (read by MyHub) ---------------------------------------------------------
    def notify(self, key: str, title: str, body: str = "") -> None:
        """Add a notification once per key."""
        with self.lock:
            cur = self.db.execute("INSERT OR IGNORE INTO notifications(key, title, body, created_at) VALUES (?, ?, ?, ?)",
                                  (key, title, body, now()))
            if cur.rowcount:
                self.db.commit()

    def notifications(self, after: int = 0, limit: int = 50) -> list[dict[str, Any]]:
        return self.all("SELECT id, title, body, created_at FROM notifications WHERE id > ? ORDER BY id LIMIT ?", (after, limit))
