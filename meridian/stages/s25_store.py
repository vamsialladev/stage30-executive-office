"""Stage 25's own tables. All are append-only. There is no column for a person's name, rating or pay."""

from __future__ import annotations

from pathlib import Path

from meridian.core.db import Database, protect
from meridian.stages import s23_pipeline

SCHEMA = """
CREATE TABLE IF NOT EXISTS workforce_events (
  event_id TEXT PRIMARY KEY, case_id TEXT NOT NULL, tenant TEXT NOT NULL, action_key TEXT NOT NULL, actor TEXT NOT NULL,
  ts TEXT NOT NULL, state TEXT NOT NULL, prior_event_id TEXT, type TEXT NOT NULL, payload TEXT NOT NULL,
  payload_hash TEXT NOT NULL, UNIQUE (tenant, action_key));
CREATE TABLE IF NOT EXISTS workforce_answers (event_id TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS workforce_plans (
  version INTEGER PRIMARY KEY, plan_id TEXT NOT NULL UNIQUE,
  scenario_id TEXT NOT NULL REFERENCES scenarios(scenario_id),
  input_hash TEXT NOT NULL, evidence_ids TEXT NOT NULL, cover_agreed INTEGER NOT NULL, adopted_by TEXT NOT NULL,
  adopted_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS service_cover (
  entry INTEGER PRIMARY KEY, service_id TEXT NOT NULL, owner TEXT, backup TEXT, named_by TEXT NOT NULL,
  ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS succession_exercises (
  entry INTEGER PRIMARY KEY, service_id TEXT NOT NULL, seat TEXT NOT NULL,
  passed INTEGER NOT NULL CHECK (passed IN (0, 1)),
  recorded_by TEXT NOT NULL, ts TEXT NOT NULL, cover_entry INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS upstream_figures (
  entry INTEGER PRIMARY KEY, name TEXT NOT NULL, value INTEGER NOT NULL, source TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS decision_rights (
  entry INTEGER PRIMARY KEY, decision_id TEXT NOT NULL, recommender TEXT NOT NULL, approver TEXT NOT NULL,
  operator TEXT NOT NULL, appeal_owner TEXT NOT NULL, valid_from TEXT NOT NULL, reason TEXT NOT NULL,
  recorded_by TEXT NOT NULL, recorded_at TEXT NOT NULL,
  CHECK (recommender <> approver AND appeal_owner <> recommender AND appeal_owner <> approver));
"""
TABLES = (
    "workforce_events",
    "workforce_answers",
    "workforce_plans",
    "service_cover",
    "succession_exercises",
    "upstream_figures",
    "decision_rights",
)


def ensure(db: Database) -> None:
    """Add the tables to the shared database. Safe to call on every start."""
    with db.lock:
        db.conn.executescript(SCHEMA)
        protect(db.conn, TABLES)
        # Without this, INSERT OR REPLACE would delete a row and slip past the append-only triggers.
        db.conn.execute("PRAGMA recursive_triggers = ON")


def open_store(path: Path | None = None) -> Database:
    db = s23_pipeline.open_store(path)
    ensure(db)
    return db
