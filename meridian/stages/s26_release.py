"""Who may let a version of the loyalty service go live. The gate can stop a release. Only a person can approve one.

Every step is an event in a log of its own that refuses edits and deletions, so a stopped run stays on record.
"""

from __future__ import annotations

from typing import Any

from meridian.core import events
from meridian.core.approvals import Identity, require_independent, require_role, require_tenant
from meridian.core.clock import SimClock
from meridian.core.db import Database, protect
from meridian.core.ids import canonical, make_id, payload_hash
from meridian.stages.s23_cases import InvalidRequest, InvalidState, NotFound
from meridian.stages.s26_config import config
from meridian.stages.s26_gate import READY, STOPPED

READERS = ("platform_lead", "cto", "engineering_operations_lead", "loyalty_owner", "engineering_lead",
           "model_risk_officer", "audit_lead", "service")
GATE = "svc-release-gate"
TABLE = """CREATE TABLE IF NOT EXISTS release_events (
  event_id TEXT PRIMARY KEY, release_id TEXT NOT NULL, candidate TEXT NOT NULL, action_key TEXT NOT NULL UNIQUE,
  actor TEXT NOT NULL, ts TEXT NOT NULL, state TEXT NOT NULL, type TEXT NOT NULL, payload TEXT NOT NULL,
  payload_hash TEXT NOT NULL)"""


class Releases:
    def __init__(self, db: Database):
        self.db = db
        with db.tx() as c:
            c.execute(TABLE)
            protect(c, ("release_events",))

    def _append(self, release: str, candidate: str, key: str, actor: str, state: str, type_: str,
                payload: dict[str, Any], from_states: tuple[str, ...] = ()) -> dict[str, Any]:
        """The state is read and the event is written in one transaction, so two people cannot both be first."""
        if not isinstance(key, str) or not 1 <= len(key) <= 128:
            raise InvalidRequest("action_key must be 1 to 128 characters")
        with self.db.tx() as c:
            if c.execute("SELECT 1 FROM release_events WHERE action_key = ?", (key,)).fetchone():
                raise events.ActionKeyConflict(f"action key {key!r} was used by another request a moment ago")
            last = c.execute("SELECT state FROM release_events WHERE release_id = ? ORDER BY event_id DESC LIMIT 1",
                             (release,)).fetchone()
            if from_states and last["state"] not in from_states:
                raise InvalidState(f"this release is {last['state'].replace('_', ' ')} now")
            newest = c.execute("SELECT ts FROM release_events ORDER BY event_id DESC LIMIT 1").fetchone()
            n = 260001 + c.execute("SELECT COUNT(*) AS n FROM release_events").fetchone()["n"]
            c.execute("INSERT INTO release_events VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (make_id("EVT", n), release, candidate, key, actor,
                       SimClock(newest["ts"] if newest else None).tick(), state, type_, canonical(payload),
                       payload_hash(payload)))
        return {**self.view(release), "replayed": False}

    def _repeat(self, release: str, key: Any, actor: str, type_: str,
                payload: dict[str, Any]) -> dict[str, Any] | None:
        """The same key and content is a repeat and changes nothing. The same key and other content is refused."""
        if not isinstance(key, str):
            return None
        have = self.db.one("SELECT * FROM release_events WHERE action_key = ?", (key,))
        if not have:
            return None
        if (have["release_id"], have["actor"], have["type"], have["payload_hash"]) != (
                release, actor, type_, payload_hash(payload)):
            raise events.ActionKeyConflict(f"action key {key!r} was already used for a different request")
        return {**self.view(release), "replayed": True}

    def import_run(self, run: dict[str, Any]) -> None:
        """One release request for each version that the gate looked at, in the order of the run."""
        for i, g in enumerate(run["gate_history"]):
            rid = make_id("REL", 260001 + i)
            named = {b: [r["line"] for r in x["records"]] for b, x in g["batches"].items()}
            body = {"verdict": g["verdict"], "what": g["what"], "records_that_differ": named,
                    "run": run["recorded_at"], "source": run["sources"]["modern"]}
            if not self._repeat(rid, f"gate:{rid}", GATE, "gate_finished", body):
                self._append(rid, g["candidate"], f"gate:{rid}", GATE,
                             "stopped" if g["verdict"] == STOPPED else "ready", "gate_finished", body)

    def view(self, release: str) -> dict[str, Any]:
        rows = [events.as_dict(r) for r in self.db.rows(
            "SELECT * FROM release_events WHERE release_id = ? ORDER BY event_id", (release,))]
        if not rows:
            raise NotFound(f"there is no release {release}")
        return {"release_id": release, "candidate": rows[0]["candidate"], "state": rows[-1]["state"],
                "gate": rows[0]["payload"], "gate_hash": rows[0]["payload_hash"], "events": rows,
                "updated_at": rows[-1]["ts"]}

    def list(self, who: Identity) -> list[dict[str, Any]]:
        require_role(who, *READERS)
        return [self.view(r["release_id"]) for r in self.db.rows(
            "SELECT DISTINCT release_id FROM release_events ORDER BY release_id")]

    @staticmethod
    def _reason(reason: Any) -> str:
        if not isinstance(reason, str) or not 5 <= len(reason.strip()) <= 500:
            raise InvalidRequest("reason must be 5 to 500 characters")
        return reason.strip()

    def recommend(self, who: Identity, release: str, action_key: str, reason: str) -> dict[str, Any]:
        require_role(who, config()["release"]["recommender_role"])
        require_tenant(who, config()["tenant"])
        v, body = self.view(release), {"reason": self._reason(reason)}
        if again := self._repeat(release, action_key, who.user_id, "recommended", body):
            return again
        if v["gate"]["verdict"] != READY:
            raise InvalidState("the gate stopped this version, so it cannot be recommended")
        return self._append(release, v["candidate"], action_key, who.user_id, "awaiting_approval", "recommended", body,
                            ("ready", "declined", "appealed"))

    def _decide(self, who: Identity, release: str, action_key: str, reason: str, gate_hash: str,
                kind: str) -> dict[str, Any]:
        """The approver names the gate run that they read. The person who recommended may never decide."""
        v = self.view(release)
        by = next((e["actor"] for e in reversed(v["events"]) if e["type"] == "recommended"), None)
        if by:
            require_independent(who, by)
        require_role(who, config()["release"]["approver_role"])
        body = {"reason": self._reason(reason), "gate_hash": gate_hash}
        if again := self._repeat(release, action_key, who.user_id, kind, body):
            return again
        if v["gate"]["verdict"] != READY:
            raise InvalidState("the gate stopped this version. Nobody can approve it")
        if gate_hash != v["gate_hash"]:
            raise InvalidState("this names another gate run. Read the current one first")
        return self._append(release, v["candidate"], action_key, who.user_id, kind, kind, body, ("awaiting_approval",))

    def approve(self, who: Identity, release: str, action_key: str, reason: str, gate_hash: str) -> dict[str, Any]:
        return self._decide(who, release, action_key, reason, gate_hash, "approved")

    def decline(self, who: Identity, release: str, action_key: str, reason: str, gate_hash: str) -> dict[str, Any]:
        return self._decide(who, release, action_key, reason, gate_hash, "declined")

    def appeal(self, who: Identity, release: str, action_key: str, reason: str) -> dict[str, Any]:
        """The owner of the points program may stop an approved release. It then needs a new recommendation."""
        require_role(who, config()["release"]["appeal_role"])
        require_tenant(who, config()["data_owner_tenant"])
        v, body = self.view(release), {"reason": self._reason(reason)}
        if again := self._repeat(release, action_key, who.user_id, "appealed", body):
            return again
        return self._append(release, v["candidate"], action_key, who.user_id, "appealed", "appealed", body,
                            ("approved", "awaiting_approval"))


def retirement(run: dict[str, Any], told: dict[str, bool] | None = None) -> dict[str, Any]:
    """May the old service be retired? Every criterion must hold. What nobody has shown counts as open."""
    drill, last = run.get("wave_drill") or {}, run["gate_history"][-1]
    shown = {"every_member_moved": False, "parity_held_a_quarter_end": False, "every_reader_moved": False,
             "nothing_open": last["verdict"] == READY, "rollback_tried": bool(drill.get("steps")),
             "archive_restored": bool((run.get("archive") or {}).get("reproduces_saved_answers")), **(told or {})}
    names = config()["retirement_criteria"]
    if set(shown) != set(names):
        raise InvalidRequest("unknown retirement criterion")
    rows = [{"criterion": k, "text": names[k], "met": shown[k] is True} for k in names]
    still = [r["criterion"] for r in rows if not r["met"]]
    return {"label": "synthetic · measured", "verdict": "refused" if still else "may be proposed", "open": still,
            "criteria": rows, "funded": False,
            "note": "What counts as shown was shown in a drill or on the fixed records. The rest is open because "
                    "nobody has shown it. The capacity plan has no engineer-weeks for retirement."}
