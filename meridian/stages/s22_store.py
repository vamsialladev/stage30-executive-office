"""Stage 22's tables and its log. History is append-only. Only dataset rows can be deleted, and that is counted."""

from __future__ import annotations

import json
from typing import Any

from meridian.core import events
from meridian.core.approvals import Identity, TenantViolation, require_role, require_tenant
from meridian.core.clock import SimClock
from meridian.core.db import Database, protect
from meridian.core.ids import canonical, make_id
from meridian.stages.s22_config import GROUP
from meridian.stages.s23_cases import InvalidRequest, InvalidState, NotFound, redact

LOG = "governance_events"
STAFF = ("engineering_lead", "model_risk_officer", "audit_lead", "release_manager", "committee")
SCHEMA = """
CREATE TABLE IF NOT EXISTS s22_cases (
  case_id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('release','tool','asset')), subject TEXT NOT NULL,
  body TEXT NOT NULL, opened_by TEXT NOT NULL, opened_at TEXT NOT NULL, UNIQUE (kind, subject));
CREATE TABLE IF NOT EXISTS s22_assets (
  change_id INTEGER PRIMARY KEY AUTOINCREMENT, asset_id TEXT NOT NULL, ts TEXT NOT NULL, actor TEXT NOT NULL,
  reason TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s22_rights (
  right_id TEXT PRIMARY KEY, asset_id TEXT NOT NULL, purpose TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('current','uncertain','withdrawn')), basis TEXT NOT NULL, until TEXT,
  recorded_by TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s22_policies (
  version TEXT PRIMARY KEY, ts TEXT NOT NULL, actor TEXT NOT NULL, reason TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s22_approvals (
  approval_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES s22_cases(case_id), version TEXT NOT NULL,
  outcome TEXT NOT NULL CHECK (outcome IN ('approved','refused')), reviewer TEXT NOT NULL, reason TEXT NOT NULL,
  policy_version TEXT NOT NULL, content_hash TEXT NOT NULL, ts TEXT NOT NULL, expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s22_exceptions (
  exception_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES s22_cases(case_id), item TEXT NOT NULL,
  reason TEXT NOT NULL, owner TEXT NOT NULL, granted_by TEXT NOT NULL, ts TEXT NOT NULL, ends_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s22_incidents (
  incident_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES s22_cases(case_id), severity TEXT NOT NULL,
  source TEXT NOT NULL, text TEXT NOT NULL, opened_by TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s22_closures (
  incident_id TEXT PRIMARY KEY REFERENCES s22_incidents(incident_id), closed_by TEXT NOT NULL, note TEXT NOT NULL,
  ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s22_findings (
  finding_id TEXT PRIMARY KEY, about TEXT NOT NULL, incident_id TEXT, severity TEXT NOT NULL, text TEXT NOT NULL,
  opened_by TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s22_fixes (
  finding_id TEXT PRIMARY KEY REFERENCES s22_findings(finding_id), cause TEXT NOT NULL, fix TEXT NOT NULL,
  resolved_by TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s22_roles (
  change_id INTEGER PRIMARY KEY AUTOINCREMENT, right_kind TEXT NOT NULL, user_id TEXT NOT NULL, actor TEXT NOT NULL,
  ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s22_archives (
  asset_id TEXT PRIMARY KEY, body TEXT NOT NULL, sha256 TEXT NOT NULL, next_step TEXT NOT NULL, due TEXT NOT NULL,
  ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s22_deletions (
  deletion_id TEXT PRIMARY KEY, asset_id TEXT NOT NULL, deleted INTEGER NOT NULL, rows_hash TEXT NOT NULL,
  left_too_old INTEGER NOT NULL, actor TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s22_refusals (
  refusal_id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, user_id TEXT NOT NULL, what TEXT NOT NULL,
  why TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s22_rows (row_id TEXT PRIMARY KEY, asset_id TEXT NOT NULL, created_at TEXT NOT NULL);
"""
TABLES = ("s22_cases", "s22_assets", "s22_rights", "s22_policies", "s22_approvals", "s22_exceptions", "s22_incidents",
          "s22_closures", "s22_findings", "s22_fixes", "s22_roles", "s22_archives", "s22_deletions", "s22_refusals")
FIRST = {"release": 220001, "tool": 221001, "asset": 222001}


class Blocked(InvalidState):
    """409. The release gate said no. `items` holds the open checks."""

    def __init__(self, items: list[dict[str, Any]]):
        super().__init__("The release gate says no. Still open: " + " ".join(i["text"] for i in items))
        self.items = items


def ensure(db: Database) -> None:
    if db.one("SELECT 1 FROM sqlite_master WHERE name = 's22_rows'"):
        return
    events.ensure(db, LOG)
    with db.lock:
        db.conn.executescript(SCHEMA)
        protect(db.conn, TABLES)


def words(value: Any, what: str, longest: int = 500) -> str:
    if not isinstance(value, str) or not 5 <= len(value.strip()) <= longest:
        raise InvalidRequest(f"{what} must be 5 to {longest} characters")
    return redact(value.strip())  # before anything is stored or logged


class Store:
    """Cases, their log, the clock, and who may come in."""

    def __init__(self, db: Database):
        ensure(db)
        self.db = db
        last = db.one("SELECT MAX(ts) AS ts FROM (SELECT MAX(ts) AS ts FROM governance_events UNION ALL "
                      "SELECT MAX(ts) FROM s22_assets UNION ALL SELECT MAX(ts) FROM case_events)")["ts"]
        self.clock = SimClock(last)

    def now(self) -> str:
        """Another worker may be ahead of us, so its time counts too."""
        last = self.db.one("SELECT MAX(ts) AS ts FROM governance_events")["ts"]
        if last:
            self.clock.advance_past(last)
        return self.clock.now()

    def tick(self, minutes: int = 1) -> str:
        self.now()
        return self.clock.tick(minutes)

    def allow(self, who: Identity, what: str, *roles: str) -> None:
        """Only the group office. A refused try leaves a trace."""
        try:
            require_tenant(who, GROUP)
            require_role(who, *(roles or STAFF))
        except Exception as exc:
            self.refused(who, what, str(exc))
            raise

    def refused(self, who: Identity, what: str, why: str) -> None:
        with self.db.tx() as c:
            c.execute("INSERT INTO s22_refusals (ts, user_id, what, why) VALUES (?,?,?,?)",
                      (self.now(), who.user_id, what, why))

    def new_id(self, prefix: str, table: str, first: int = 220001) -> str:
        return make_id(prefix, first + self.db.count(table))

    def open(self, kind: str, subject: str, body: dict[str, Any], who: Identity) -> dict[str, Any]:
        with self.db.tx() as c:
            n = c.execute("SELECT COUNT(*) AS n FROM s22_cases WHERE kind = ?", (kind,)).fetchone()["n"]
            case_id = make_id("CASE", FIRST[kind] + n)
            c.execute("INSERT INTO s22_cases VALUES (?,?,?,?,?,?)",
                      (case_id, kind, subject, canonical(body), who.user_id, self.now()))
        return self.case(case_id)

    @staticmethod
    def _case(row: Any) -> dict[str, Any]:
        return {**dict(row), "body": json.loads(row["body"])}

    def case(self, case_id: str, kind: str | None = None) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM s22_cases WHERE case_id = ?", (case_id,))
        if row is None or (kind and row["kind"] != kind):
            raise NotFound(f"There is no case {case_id}.")
        return self._case(row)

    def cases(self, kind: str) -> list[dict[str, Any]]:
        return [self._case(r) for r in
                self.db.rows("SELECT * FROM s22_cases WHERE kind = ? ORDER BY case_id", (kind,))]

    def about(self, kind: str, subject: str) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM s22_cases WHERE kind = ? AND subject = ?", (kind, subject))
        return self._case(row) if row else None

    def history(self, case_id: str) -> list[dict[str, Any]]:
        return events.history(self.db, GROUP, case_id, LOG)

    def state(self, case_id: str) -> str:
        log = self.history(case_id)
        return log[-1]["state"] if log else "open"

    def replay(self, who: Identity, case_id: str, key: str, type_: str, payload: dict[str, Any]) -> bool:
        return events.replay_or_none(self.db, tenant=GROUP, action_key=key, case_id=case_id, actor=who.user_id,
                                     type_=type_, payload=payload, log=LOG) is not None

    def emit(self, case_id: str, actor: str, key: str, type_: str, state: str | None,
             payload: dict[str, Any]) -> dict[str, Any]:
        """`state` None keeps the state the case is in."""
        return events.append(self.db, tenant=GROUP, case_id=case_id, action_key=key, actor=actor, ts=self.tick(),
                             state=state or self.state(case_id), type_=type_, payload=payload, log=LOG).event


__all__ = ["Blocked", "InvalidRequest", "InvalidState", "NotFound", "Store", "TenantViolation", "words"]
