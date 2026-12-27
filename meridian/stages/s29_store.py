"""Stage 29's tables, its log and its permissions. Nothing here is ever edited or deleted."""

from __future__ import annotations

import json
from typing import Any

from meridian.core import events
from meridian.core.approvals import Identity, RoleViolation, SeparationViolation, require_tenant
from meridian.core.clock import SimClock
from meridian.core.db import Database, protect
from meridian.core.ids import canonical, make_id
from meridian.stages.s22_config import GROUP
from meridian.stages.s22_store import words
from meridian.stages.s23_cases import InvalidRequest, InvalidState, NotFound
from meridian.stages.s23_config import identities

LOG = "assurance_events"
OWN_KEYS = ("invalid:", "gap:", "received:")
STAFF = ("engineering_lead", "model_risk_officer", "audit_lead", "release_manager", "committee", "service")
# What each person's role may hold at most. A grant cannot go beyond it.
MAY_HOLD = {"run": ("engineering_lead",), "recommend": ("engineering_lead",),
            "freeze_rule": ("model_risk_officer",), "decide": ("model_risk_officer", "audit_lead"),
            "check_set": ("audit_lead", "model_risk_officer"), "adjudicate": ("audit_lead",),
            "change_permissions": ("committee",), "answer_appeal": ("committee",)}
CAN = {"run": "score a version", "recommend": "recommend a version", "freeze_rule": "freeze the rule",
       "decide": "give the verdict", "check_set": "check and rebuild a test set", "adjudicate": "settle a disagreement",
       "change_permissions": "change permissions", "answer_appeal": "answer an appeal"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS s29_cases (
  case_id TEXT PRIMARY KEY, version TEXT NOT NULL, artifact_hash TEXT NOT NULL, body TEXT NOT NULL, ts TEXT NOT NULL,
  UNIQUE (version, artifact_hash));
CREATE TABLE IF NOT EXISTS s29_sets (
  set_id TEXT PRIMARY KEY, role TEXT NOT NULL CHECK (role IN ('development','final')), content_hash TEXT NOT NULL,
  body TEXT NOT NULL, actor TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s29_checks (
  check_id TEXT PRIMARY KEY, set_id TEXT NOT NULL REFERENCES s29_sets(set_id), found TEXT NOT NULL,
  closest_bp INTEGER NOT NULL, actor TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s29_rules (
  version TEXT PRIMARY KEY, rule_hash TEXT NOT NULL, body TEXT NOT NULL, actor TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s29_reports (
  run_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES s29_cases(case_id),
  set_id TEXT NOT NULL REFERENCES s29_sets(set_id), rule_hash TEXT NOT NULL, scorer_hash TEXT NOT NULL,
  body TEXT NOT NULL, sha256 TEXT NOT NULL, actor TEXT NOT NULL, ts TEXT NOT NULL, UNIQUE (case_id, set_id));
CREATE TABLE IF NOT EXISTS s29_verdicts (
  verdict_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES s29_cases(case_id), run_id TEXT NOT NULL,
  body TEXT NOT NULL, signature TEXT NOT NULL, actor TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s29_labels (
  item_id TEXT NOT NULL, annotator TEXT NOT NULL, enough INTEGER NOT NULL, ts TEXT NOT NULL,
  PRIMARY KEY (item_id, annotator));
CREATE TABLE IF NOT EXISTS s29_rulings (
  item_id TEXT PRIMARY KEY, enough INTEGER NOT NULL, reason TEXT NOT NULL, actor TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s29_permissions (
  change_id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, permission TEXT NOT NULL,
  held INTEGER NOT NULL, reason TEXT NOT NULL, actor TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s29_refusals (
  refusal_id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, user_id TEXT NOT NULL, what TEXT NOT NULL,
  why TEXT NOT NULL);
"""
TABLES = ("s29_cases", "s29_sets", "s29_checks", "s29_rules", "s29_reports", "s29_verdicts", "s29_labels",
          "s29_rulings", "s29_permissions", "s29_refusals")


class NotAuthorized(InvalidState):
    """409. The frozen rule does not let this version through."""


def ensure(db: Database) -> None:
    if db.one("SELECT 1 FROM sqlite_master WHERE name = 's29_refusals'"):
        return
    events.ensure(db, LOG)
    with db.lock:
        db.conn.executescript(SCHEMA)
        protect(db.conn, TABLES)


class Store:
    def __init__(self, db: Database):
        ensure(db)
        self.db = db
        # Its own simulated clock: the review comes before Stage 22's release, whatever ran first on this computer.
        self.clock = SimClock(self._last())

    def _last(self) -> str | None:
        return self.db.one(f"SELECT MAX(ts) AS ts FROM {LOG}")["ts"]

    def now(self) -> str:
        """Another worker may be ahead of us, so its time counts too."""
        if last := self._last():
            self.clock.advance_past(last)
        return self.clock.now()

    def tick(self, minutes: int = 1) -> str:
        self.now()
        return self.clock.tick(minutes)

    # Who may do what ---------------------------------------------------------------------------------------------

    def come_in(self, who: Identity, what: str = "open a page") -> None:
        """Only the group office. A refused try leaves a trace."""
        try:
            require_tenant(who, GROUP)
            if who.role not in STAFF:
                raise RoleViolation(f"role {who.role} may not do this")
        except Exception as exc:
            self.refused(who, what, str(exc))
            raise

    def holds(self, user_id: str, permission: str) -> bool:
        row = self.db.one("SELECT held FROM s29_permissions WHERE user_id = ? AND permission = ? "
                          "ORDER BY change_id DESC LIMIT 1", (user_id, permission))
        return bool(row and row["held"])

    def need(self, who: Identity, permission: str) -> None:
        """Read again on every request, so a permission that was taken back stops the next step of every worker."""
        self.come_in(who, permission)
        if not self.holds(who.user_id, permission):
            self.refused(who, permission, "does not hold this permission")
            raise RoleViolation(f"You do not hold the permission to {CAN[permission]}.")

    def refused(self, who: Identity, what: str, why: str) -> None:
        with self.db.tx() as c:
            c.execute("INSERT INTO s29_refusals (ts, user_id, what, why) VALUES (?,?,?,?)",
                      (self.now(), who.user_id, what, why))

    def permissions(self) -> dict[str, list[str]]:
        rows = self.db.rows("SELECT DISTINCT user_id, permission FROM s29_permissions ORDER BY user_id, permission")
        out: dict[str, list[str]] = {}
        for r in rows:
            out.setdefault(r["user_id"], [])
            if self.holds(r["user_id"], r["permission"]):
                out[r["user_id"]].append(r["permission"])
        return out

    def permission_log(self) -> list[dict[str, Any]]:
        return [{**dict(r), "held": bool(r["held"])} for r in
                self.db.rows("SELECT * FROM s29_permissions ORDER BY change_id")]

    def set_permission(self, actor: str, user_id: str, permission: str, held: bool, reason: str) -> dict[str, Any]:
        who = identities().get(user_id)
        if permission not in MAY_HOLD or who is None or who.tenant != GROUP:
            raise InvalidRequest("unknown person or permission")
        if held and who.role not in MAY_HOLD[permission]:
            raise SeparationViolation(f"{who.name} may not hold the permission to {CAN[permission]}.")
        reason = words(reason, "reason")
        with self.db.tx() as c:
            same = self.holds(user_id, permission) == held
            if not same:
                c.execute("INSERT INTO s29_permissions (user_id, permission, held, reason, actor, ts) "
                          "VALUES (?,?,?,?,?,?)", (user_id, permission, int(held), reason, actor, self.now()))
        return {"user_id": user_id, "permission": permission, "held": held, "replayed": same}

    # Cases and their log -----------------------------------------------------------------------------------------

    @staticmethod
    def _load(row: Any) -> dict[str, Any]:
        return {**dict(row), "body": json.loads(row["body"])}

    def open(self, body: dict[str, Any], actor: str) -> dict[str, Any]:
        with self.db.tx() as c:
            row = c.execute("SELECT * FROM s29_cases WHERE version = ? AND artifact_hash = ?",
                            (body["version"], body["artifact_hash"])).fetchone()
            if row:
                return self._load(row)
            case_id = make_id("CASE", 290001 + self.db.count("s29_cases"))
            c.execute("INSERT INTO s29_cases VALUES (?,?,?,?,?)",
                      (case_id, body["version"], body["artifact_hash"], canonical(body), self.now()))
            self.emit(case_id, actor, f"received:{case_id}", "received", "waiting", {"version": body["version"]})
        return self.case(case_id)

    def case(self, case_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM s29_cases WHERE case_id = ?", (case_id,))
        if row is None:
            raise NotFound(f"There is no case {case_id}.")
        return self._load(row)

    def cases(self) -> list[dict[str, Any]]:
        return [self._load(r) for r in self.db.rows("SELECT * FROM s29_cases ORDER BY case_id")]

    def history(self, case_id: str) -> list[dict[str, Any]]:
        return events.history(self.db, GROUP, case_id, LOG)

    def state(self, case_id: str) -> str:
        log = self.history(case_id)
        return log[-1]["state"] if log else "waiting"

    def replay(self, who: Identity, case_id: str, key: str, type_: str, payload: dict[str, Any]) -> bool:
        """Every key that a caller chose comes through here first. The app's own keys are not for callers."""
        if str(key).startswith(OWN_KEYS):
            raise InvalidRequest(f"action_key must not start with {', '.join(OWN_KEYS)}")
        return events.replay_or_none(self.db, tenant=GROUP, action_key=key, case_id=case_id, actor=who.user_id,
                                     type_=type_, payload=payload, log=LOG) is not None

    def emit(self, case_id: str, actor: str, key: str, type_: str, state: str | None,
             payload: dict[str, Any]) -> dict[str, Any]:
        """`state` None keeps the state the case is in."""
        return events.append(self.db, tenant=GROUP, case_id=case_id, action_key=key, actor=actor, ts=self.tick(),
                             state=state or self.state(case_id), type_=type_, payload=payload, log=LOG).event


__all__ = ["CAN", "InvalidRequest", "InvalidState", "MAY_HOLD", "NotAuthorized", "NotFound", "Store", "words"]
