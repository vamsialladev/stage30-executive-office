"""Stage 28's tables and its case log. A correction never edits a posted row, so everything here is append-only."""

from __future__ import annotations

import json
from typing import Any

from meridian.core import events
from meridian.core.approvals import Identity, TenantViolation, require_role, require_tenant
from meridian.core.clock import SimClock, parse
from meridian.core.db import Database, protect
from meridian.core.ids import canonical, make_id, payload_hash
from meridian.stages.s23_cases import InvalidRequest, InvalidState, NotFound
from meridian.stages.s28_config import config, event_types

LOG = "ops_events"
SCHEMA = """
CREATE TABLE IF NOT EXISTS ops_cases (
  case_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, kind TEXT NOT NULL, customer_id TEXT, body TEXT NOT NULL,
  opened_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ops_snapshots (
  snapshot_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES ops_cases(case_id), as_of TEXT NOT NULL,
  expires_at TEXT NOT NULL, body TEXT NOT NULL, source_hash TEXT NOT NULL, read_by TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ops_refusals (
  refusal_id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, user_id TEXT NOT NULL, tenant TEXT NOT NULL,
  case_id TEXT NOT NULL, why TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s28_corrections (
  entry_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, case_id TEXT NOT NULL REFERENCES ops_cases(case_id),
  round INTEGER NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('reversal','corrected')), amount_minor INTEGER NOT NULL,
  currency TEXT NOT NULL, refers_to TEXT NOT NULL, action_key TEXT NOT NULL, receipt_id TEXT NOT NULL,
  paid_minor INTEGER NOT NULL, executed_at TEXT NOT NULL, source TEXT NOT NULL, posted_at TEXT NOT NULL,
  UNIQUE (tenant, case_id, round, kind), UNIQUE (receipt_id, kind));
CREATE TABLE IF NOT EXISTS s28_credits (
  credit_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, case_id TEXT NOT NULL UNIQUE REFERENCES ops_cases(case_id),
  points INTEGER NOT NULL CHECK (points > 0), member TEXT NOT NULL, posted_at TEXT NOT NULL);
"""
TABLES = ("ops_cases", "ops_snapshots", "ops_refusals", "s28_corrections", "s28_credits")


class StaleData(InvalidState):
    """409. The records behind the case are too old, or have changed. Read them again first."""


def ensure(db: Database) -> None:
    if db.one("SELECT 1 FROM sqlite_master WHERE name = 's28_credits'"):
        return
    events.ensure(db, LOG)
    with db.lock:
        db.conn.executescript(SCHEMA)
        protect(db.conn, TABLES)


def check_event(tenant: str, type_: str, payload: dict[str, Any]) -> None:
    """The shared schema, with each division's own list of allowed types."""
    spec = event_types().get(type_)
    if spec is None:
        raise InvalidRequest(f"{type_} is not in the event dictionary")
    if tenant not in spec["divisions"]:
        raise InvalidRequest(f"{tenant} may not use {type_}")
    missing = [k for k in spec["required"] if payload.get(k) in (None, "")]
    if missing:
        raise InvalidRequest(f"{type_} needs {', '.join(missing)}")


class Store:
    """What the four divisions share: cases, their log, fresh data, and who may see what."""

    def __init__(self, db: Database):
        ensure(db)
        self.db = db
        logs = ["SELECT MAX(ts) AS ts FROM ops_events", "SELECT MAX(as_of) FROM ops_snapshots",
                "SELECT MAX(ts) FROM ops_refusals", "SELECT MAX(ts) FROM case_events"]
        if db.one("SELECT 1 FROM sqlite_master WHERE name = 'agent_events'"):
            logs += ["SELECT MAX(ts) FROM agent_events", "SELECT MAX(ts) FROM agent_control"]
        self.clock = SimClock(db.one(f"SELECT MAX(ts) AS ts FROM ({' UNION ALL '.join(logs)})")["ts"])

    def now(self) -> str:
        """Another worker may be ahead of us, so its time counts too."""
        last = self.db.one("SELECT MAX(ts) AS ts FROM ops_events")["ts"]
        if last:
            self.clock.advance_past(last)
        return self.clock.now()

    def tick(self, minutes: int = 1) -> str:
        self.now()
        return self.clock.tick(minutes)

    # Cases ------------------------------------------------------------------------------------------------------

    def open(self, case_id: str, tenant: str, kind: str, body: dict[str, Any], customer_id: str | None = None) -> None:
        with self.db.tx() as c:
            c.execute("INSERT INTO ops_cases VALUES (?,?,?,?,?,?)",
                      (case_id, tenant, kind, customer_id, canonical(body), self.now()))

    def case(self, who: Identity, case_id: str, kind: str, *roles: str) -> dict[str, Any]:
        """Another division gets 403 and leaves a trace. Another customer learns nothing, not even that it exists."""
        row = self.db.one("SELECT * FROM ops_cases WHERE case_id = ?", (case_id,))
        if row is None:
            raise NotFound(case_id)
        try:
            require_tenant(who, row["tenant"])
        except TenantViolation:
            with self.db.tx() as c:
                c.execute("INSERT INTO ops_refusals (ts, user_id, tenant, case_id, why) VALUES (?,?,?,?,?)",
                          (self.now(), who.user_id, who.tenant, case_id, "another division's case"))
            raise
        if row["kind"] != kind or (who.role == "customer" and who.customer_id != row["customer_id"]):
            raise NotFound(case_id)
        if roles:
            require_role(who, *roles)
        return {**dict(row), "body": json.loads(row["body"])}

    def cases(self, tenant: str) -> list[dict[str, Any]]:
        return [{**dict(r), "body": json.loads(r["body"])} for r in
                self.db.rows("SELECT * FROM ops_cases WHERE tenant = ? ORDER BY case_id", (tenant,))]

    # Log --------------------------------------------------------------------------------------------------------

    def history(self, case: dict[str, Any]) -> list[dict[str, Any]]:
        return events.history(self.db, case["tenant"], case["case_id"], LOG)

    def state(self, case: dict[str, Any]) -> str:
        """The last event that changed the state. Reading the records again does not."""
        return next((e["state"] for e in reversed(self.history(case)) if e["type"] != "data_refreshed"), "open")

    def replay(self, case: dict[str, Any], who: Identity, key: str, type_: str,
               payload: dict[str, Any]) -> dict[str, Any] | None:
        got = events.replay_or_none(self.db, tenant=case["tenant"], action_key=key, case_id=case["case_id"],
                                    actor=who.user_id, type_=type_, payload=payload, log=LOG)
        return got.event if got else None

    def emit(self, case: dict[str, Any], actor: str, key: str, type_: str, state: str,
             payload: dict[str, Any]) -> dict[str, Any]:
        check_event(case["tenant"], type_, payload)
        row = self.db.one("SELECT tenant FROM ops_cases WHERE case_id = ?", (case["case_id"],))
        if row is None or row["tenant"] != case["tenant"]:
            raise TenantViolation("this event belongs to another division's case")
        return events.append(self.db, tenant=case["tenant"], case_id=case["case_id"], action_key=key, actor=actor,
                             ts=self.tick(), state=state, type_=type_, payload=payload, log=LOG).event

    # Fresh data -------------------------------------------------------------------------------------------------

    def snapshot(self, case_id: str, body: dict[str, Any], actor: str) -> dict[str, Any]:
        """What was read about the case, and until when it may be used."""
        now = self.now()
        end = SimClock(now).tick(config()["fresh_hours"] * 60)
        with self.db.tx() as c:
            sid = make_id("SNP", 280001 + self.db.count("ops_snapshots"))
            c.execute("INSERT INTO ops_snapshots VALUES (?,?,?,?,?,?,?)",
                      (sid, case_id, now, end, canonical(body), payload_hash(body), actor))
        return self.latest(case_id)

    def snapshots(self, case_id: str) -> list[dict[str, Any]]:
        return [{**dict(r), "body": json.loads(r["body"])} for r in
                self.db.rows("SELECT * FROM ops_snapshots WHERE case_id = ? ORDER BY snapshot_id", (case_id,))]

    def latest(self, case_id: str) -> dict[str, Any]:
        rows = self.snapshots(case_id)
        if not rows:
            raise StaleData("nothing has been read about this case yet")
        return rows[-1]

    def fresh(self, case_id: str) -> dict[str, Any]:
        """The records behind the case, or a refusal if they are too old."""
        s, now = self.latest(case_id), self.now()
        if now >= s["expires_at"]:
            old = int((parse(now) - parse(s["as_of"])).total_seconds() // 3600)
            raise StaleData(f"The records behind this case were read {old} hours ago. Read them again first.")
        return s

    def unchanged(self, case_id: str) -> dict[str, Any]:
        """Fresh, and the same as when the case was checked. A finding about other records is no basis to decide."""
        s = self.fresh(case_id)
        if s["source_hash"] != self.snapshots(case_id)[0]["source_hash"]:
            raise StaleData("The records changed after this case was checked, so it cannot be decided here. "
                            "A person has to look at the source.")
        return s

    def reread(self, case: dict[str, Any], who: Identity, body: dict[str, Any]) -> dict[str, Any]:
        """Keep a new reading. The old one stays, so anybody can see what a decision was based on."""
        before = self.latest(case["case_id"])
        with self.db.tx():
            new = self.snapshot(case["case_id"], body, who.user_id)
            self.emit(case, who.user_id, f"refresh:{new['snapshot_id']}", "data_refreshed", "refreshed",
                      {"as_of": new["as_of"], "source_hash": new["source_hash"],
                       "changed": new["source_hash"] != before["source_hash"]})
        return new

    def reading(self, case_id: str) -> dict[str, Any]:
        """What a page says about the records: when they were read, and whether they still count."""
        s = self.latest(case_id)
        return {k: s[k] for k in ("snapshot_id", "as_of", "expires_at", "source_hash")} | {
            "fresh": self.now() < s["expires_at"], "readings": len(self.snapshots(case_id))}
