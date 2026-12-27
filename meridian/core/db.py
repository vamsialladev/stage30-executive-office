"""One SQLite file. Everything in APPEND_ONLY refuses edits and deletions (triggers).

The connection is shared by a threaded local server, so every use goes through one re-entrant lock.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = "1.0"

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS scenarios (
  scenario_id TEXT PRIMARY KEY, parent_id TEXT REFERENCES scenarios(scenario_id), seed INTEGER NOT NULL,
  division TEXT NOT NULL, period TEXT NOT NULL, currency TEXT NOT NULL, boundary TEXT NOT NULL,
  assumptions TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS feed_records (
  record_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, feed TEXT NOT NULL CHECK (feed IN ('A','B')),
  customer_id TEXT NOT NULL, raw TEXT NOT NULL, amount_minor INTEGER NOT NULL, fee_minor INTEGER NOT NULL DEFAULT 0,
  currency TEXT NOT NULL, booked_on TEXT NOT NULL, reference TEXT NOT NULL, payee TEXT NOT NULL,
  imported_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rejected_rows (
  rejected_id INTEGER PRIMARY KEY AUTOINCREMENT, feed TEXT NOT NULL, line INTEGER NOT NULL, raw TEXT NOT NULL,
  reason TEXT NOT NULL, imported_at TEXT NOT NULL, UNIQUE (feed, line, raw));
CREATE TABLE IF NOT EXISTS cases (
  case_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, customer_id TEXT NOT NULL, a_id TEXT NOT NULL UNIQUE,
  value_minor INTEGER NOT NULL, currency TEXT NOT NULL, opened_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS matches (
  match_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(case_id), tenant TEXT NOT NULL,
  version INTEGER NOT NULL, route TEXT NOT NULL, reason TEXT NOT NULL, b_ids TEXT NOT NULL, score_bp INTEGER,
  evidence TEXT NOT NULL, actor TEXT NOT NULL, decided_at TEXT NOT NULL, UNIQUE (case_id, version));
CREATE TABLE IF NOT EXISTS case_events (
  event_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(case_id), tenant TEXT NOT NULL,
  action_key TEXT NOT NULL, actor TEXT NOT NULL, ts TEXT NOT NULL, state TEXT NOT NULL, prior_event_id TEXT,
  type TEXT NOT NULL, payload TEXT NOT NULL, payload_hash TEXT NOT NULL, UNIQUE (tenant, action_key));
CREATE INDEX IF NOT EXISTS ix_events_case ON case_events (tenant, case_id);
CREATE TABLE IF NOT EXISTS corrections (
  correction_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(case_id), tenant TEXT NOT NULL,
  original_match_id TEXT NOT NULL REFERENCES matches(match_id), outcome TEXT NOT NULL, corrected_b_ids TEXT NOT NULL,
  reason TEXT NOT NULL, reviewer TEXT NOT NULL, applied_by TEXT NOT NULL, applied_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS plans (
  plan_id TEXT NOT NULL, scenario_id TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY (plan_id, scenario_id));
CREATE TABLE IF NOT EXISTS cohorts (
  account_id TEXT PRIMARY KEY, segment TEXT NOT NULL, week INTEGER NOT NULL, activated INTEGER NOT NULL,
  weeks_active INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS financial_entries (
  entry_id TEXT PRIMARY KEY, benefit_id TEXT, owner TEXT NOT NULL, period TEXT NOT NULL,
  amount_minor INTEGER NOT NULL, currency TEXT NOT NULL, unit TEXT NOT NULL, cost_category TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('forecast','observation')), evidence_id TEXT NOT NULL, status TEXT NOT NULL,
  scenario_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS benefits (
  benefit_id TEXT PRIMARY KEY, owner TEXT NOT NULL, initiative_id TEXT NOT NULL, type TEXT NOT NULL,
  fingerprint TEXT NOT NULL UNIQUE, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evidence (
  evidence_id TEXT PRIMARY KEY, body TEXT NOT NULL, validity TEXT NOT NULL, validity_reason TEXT);
CREATE TABLE IF NOT EXISTS decisions (
  decision_id TEXT NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL, supersedes TEXT,
  PRIMARY KEY (decision_id, version));
CREATE TABLE IF NOT EXISTS experiments (
  experiment_id TEXT PRIMARY KEY, plan TEXT NOT NULL, plan_hash TEXT NOT NULL, registered_at TEXT NOT NULL,
  status TEXT NOT NULL, result TEXT);
CREATE TABLE IF NOT EXISTS evaluation_runs (
  run_id TEXT PRIMARY KEY, stage INTEGER NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL,
  recorded_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evaluation_run_changes (
  run_id TEXT PRIMARY KEY REFERENCES evaluation_runs(run_id), reason TEXT NOT NULL, actor TEXT NOT NULL,
  ts TEXT NOT NULL);
"""

APPEND_ONLY = ("case_events", "matches", "corrections", "decisions", "scenarios", "feed_records", "cases",
               "financial_entries", "benefits", "evaluation_runs", "evaluation_run_changes")


class NotSynthetic(RuntimeError):
    pass


class Database:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        existed = self.path.exists() and self.path.stat().st_size > 0
        if existed:
            assert_synthetic(self.path)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.execute("PRAGMA synchronous = NORMAL")
        if not existed or not self.one("SELECT 1 FROM sqlite_master WHERE name = 'evaluation_run_changes'"):
            self._create()  # also adds tables and triggers that an older database of ours does not have yet

    def _create(self) -> None:
        self.conn.executescript(SCHEMA)
        protect(self.conn, APPEND_ONLY)
        self.conn.executemany("INSERT OR IGNORE INTO meta VALUES (?, ?)",
                              [("origin", "synthetic"), ("schema_version", SCHEMA_VERSION)])

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        """One writer at a time. All of a workflow step commits, or none of it."""
        with self.lock:
            if self.conn.in_transaction:
                yield self.conn
                return
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            self.conn.execute("COMMIT")

    def rows(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self.lock:
            return self.conn.execute(sql, args).fetchall()

    def one(self, sql: str, args: tuple = ()) -> sqlite3.Row | None:
        with self.lock:
            return self.conn.execute(sql, args).fetchone()

    def count(self, table: str) -> int:
        return self.one(f"SELECT COUNT(*) AS n FROM {table}")["n"]

    def close(self) -> None:
        with self.lock:
            self.conn.close()


def protect(conn: sqlite3.Connection, tables: tuple[str, ...]) -> None:
    """Triggers that refuse edits and deletions. Later stages use this for their own append-only tables."""
    for t in tables:
        for op in ("UPDATE", "DELETE"):
            conn.execute(f"CREATE TRIGGER IF NOT EXISTS {t}_no_{op.lower()} BEFORE {op} ON {t} "
                         f"BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END")


def assert_synthetic(path: Path) -> None:
    """Refuse any file that is not one of our own disposable synthetic databases."""
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            row = conn.execute("SELECT value FROM meta WHERE key = 'origin'").fetchone()
        finally:
            conn.close()
    except sqlite3.DatabaseError as exc:
        raise NotSynthetic(f"{path} is not a Meridian synthetic database: {exc}") from exc
    if row is None or row[0] != "synthetic":
        raise NotSynthetic(f"{path} has no origin=synthetic marker")


def reset(path: Path) -> bool:
    """Delete the synthetic database. Returns False if there was nothing to delete."""
    if not path.exists():
        return False
    assert_synthetic(path)
    for suffix in ("", "-wal", "-shm"):
        Path(str(path) + suffix).unlink(missing_ok=True)
    return True
