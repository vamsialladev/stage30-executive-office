"""The inventory, its history, data rights, retention, unapproved tools and retirement."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from meridian.core import evidence, labels
from meridian.core.approvals import Identity, require_independent
from meridian.core.clock import SimClock
from meridian.core.ids import canonical, payload_hash
from meridian.stages.s22_config import config
from meridian.stages.s22_inputs import ago
from meridian.stages.s22_store import InvalidRequest, InvalidState, NotFound, Store, words

NEXT = {"registered": ("limited",), "limited": ("investigated",), "investigated": ("guidance_sent",),
        "guidance_sent": ("removed", "onboarded")}


class Inventory:
    def __init__(self, store: Store):
        self.store, self.db = store, store.db

    # Assets -----------------------------------------------------------------------------------------------------

    def put(self, actor: str, body: dict[str, Any], reason: str) -> None:
        with self.db.tx() as c:
            c.execute("INSERT INTO s22_assets (asset_id, ts, actor, reason, body) VALUES (?,?,?,?,?)",
                      (body["asset_id"], self.store.tick(), actor, reason, canonical(body)))

    def all(self, on: str | None = None) -> list[dict[str, Any]]:
        """The inventory now, or as it stood at a past moment."""
        rows = self.db.rows("SELECT body FROM s22_assets WHERE change_id IN (SELECT MAX(change_id) FROM s22_assets "
                            "WHERE ts <= ? GROUP BY asset_id) ORDER BY asset_id", (on or "9999",))
        return [json.loads(r["body"]) for r in rows]

    def get(self, asset_id: str) -> dict[str, Any]:
        found = next((a for a in self.all() if a["asset_id"] == asset_id), None)
        if found is None:
            raise NotFound(f"There is no asset {asset_id}.")
        return found

    def changes(self, asset_id: str | None = None) -> list[dict[str, Any]]:
        rows = self.db.rows("SELECT * FROM s22_assets WHERE ? IS NULL OR asset_id = ? ORDER BY change_id",
                            (asset_id, asset_id))
        return [{**dict(r), "body": json.loads(r["body"])} for r in rows]

    # Data rights ------------------------------------------------------------------------------------------------

    def right(self, asset_id: str) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM s22_rights WHERE asset_id = ? AND purpose = ? ORDER BY right_id DESC LIMIT 1",
                          (asset_id, config()["purpose"]))
        return dict(row) if row else None

    def right_is_current(self, asset_id: str, now: str) -> bool:
        """No record, "uncertain", withdrawn and out of date all mean no."""
        r = self.right(asset_id)
        return bool(r and r["status"] == "current" and r["until"] and now < r["until"])

    def record_right(self, actor: str, asset_id: str, status: str, basis: str, until: str | None) -> dict[str, Any]:
        self.get(asset_id)
        if status not in ("current", "uncertain", "withdrawn"):
            raise InvalidRequest("status must be current, uncertain or withdrawn")
        now = self.store.now()
        if status == "current" and not (isinstance(until, str) and len(until) == len(now) and until > now):
            raise InvalidRequest("a current right needs an end date that lies ahead")
        basis = words(basis, "basis")
        before = self.right(asset_id)
        if before and (before["status"], before["basis"], before["until"], before["recorded_by"]) == (
                status, basis, until, actor):
            return {**before, "replayed": True}
        with self.db.tx() as c:
            rid = self.store.new_id("RGT", "s22_rights")
            c.execute("INSERT INTO s22_rights VALUES (?,?,?,?,?,?,?,?)",
                      (rid, asset_id, config()["purpose"], status, basis, until, actor, now))
            if before and before["status"] == "current" and status != "current":
                evidence.withdraw(self.db, self.evidence_id(before), basis)
            if status == "current":
                evidence.store(self.db, {
                    "evidence_id": self.evidence_id({"right_id": rid}), "stage": 22, "source": "Written permission "
                    "(simulated)", "method": basis, "numerator": None, "denominator": None, "unit": "right to use",
                    "limitations": "A made-up permission from a simulated person.", "date": now[:10],
                    "permission": "public-safe", "artifact": f"exports/stage-22/inventory.json#{asset_id}",
                    "origin": "synthetic", "status": "unverified", "note": labels.ASSUMPTION,
                    "data_version": config()["data_version"],
                    "policy_version": None, "code_version": None, "model_version": None, "expires_at": until})
        return self.right(asset_id)

    @staticmethod
    def evidence_id(right: dict[str, Any]) -> str:
        return f"EV-{int(right['right_id'][4:]) + 500:06d}"

    # Retention --------------------------------------------------------------------------------------------------

    def too_old(self, asset_id: str) -> list[str]:
        """Counted in whole days: a note that is exactly as old as the limit is still kept."""
        limit = ago(self.store.now(), self.get(asset_id)["contract"]["retention_days"])[:10]
        return [r["row_id"] for r in self.db.rows(
            "SELECT row_id FROM s22_rows WHERE asset_id = ? AND substr(created_at, 1, 10) < ? ORDER BY row_id",
            (asset_id, limit))]

    def set_retention(self, who: Identity, asset_id: str, days: int, reason: str) -> dict[str, Any]:
        self.store.allow(who, "set_retention", "audit_lead", "committee")
        a = self.get(asset_id)
        if "contract" not in a or type(days) is not int or not 1 <= days <= 3650:
            raise InvalidRequest("this needs a dataset with a contract, and 1 to 3650 days")
        self.put(who.user_id, {**a, "contract": {**a["contract"], "retention_days": days}}, words(reason, "reason"))
        return self.get(asset_id)

    def delete_old(self, who: Identity, asset_id: str) -> dict[str, Any]:
        """Delete, then count again. The record keeps how many and a hash of their numbers, never the notes."""
        self.store.allow(who, "delete_old", "release_manager")
        with self.db.tx() as c:
            old = self.too_old(asset_id)
            c.executemany("DELETE FROM s22_rows WHERE row_id = ?", [(i,) for i in old])
            did = self.store.new_id("DEL", "s22_deletions")
            c.execute("INSERT INTO s22_deletions VALUES (?,?,?,?,?,?,?)", (
                did, asset_id, len(old), payload_hash(old), len(self.too_old(asset_id)), who.user_id, self.store.now()))
        return dict(self.db.one("SELECT * FROM s22_deletions WHERE deletion_id = ?", (did,)))

    # Unapproved tools -------------------------------------------------------------------------------------------

    def report_tool(self, who: Identity, action_key: str, name: str, used_for: str,
                    datasets: list[str]) -> dict[str, Any]:
        self.store.allow(who, "report_tool")
        body = {"name": words(name, "name", 80), "used_for": words(used_for, "used_for"),
                "datasets": [self.get(d)["asset_id"] for d in datasets]}
        have = self.store.about("tool", body["name"])
        if have and self.store.replay(who, have["case_id"], action_key, "tool_registered", body):
            return {"case_id": have["case_id"], "state": self.store.state(have["case_id"]), "replayed": True}
        if have:
            raise InvalidState(f"{body['name']} is already registered as {have['case_id']}")
        with self.db.tx():
            case = self.store.open("tool", body["name"], body, who)
            self.store.emit(case["case_id"], who.user_id, action_key, "tool_registered", "registered", body)
        return {"case_id": case["case_id"], "state": "registered", "replayed": False}

    def step_tool(self, who: Identity, case_id: str, action_key: str, step: str, note: str) -> dict[str, Any]:
        self.store.allow(who, "step_tool", "audit_lead", "model_risk_officer")
        case, payload = self.store.case(case_id, "tool"), {"note": words(note, "note")}
        if self.store.replay(who, case_id, action_key, f"tool_{step}", payload):
            return {"case_id": case_id, "state": self.store.state(case_id), "replayed": True}
        with self.db.tx():
            state = self.store.state(case_id)
            if step not in NEXT.get(state, ()):
                raise InvalidState(f"after {state.replace('_', ' ')} comes "
                                   f"{' or '.join(NEXT.get(state, ('nothing',))).replace('_', ' ')}")
            if step in ("removed", "onboarded"):
                require_independent(who, case["opened_by"])
            if step == "onboarded":
                bad = [d for d in case["body"]["datasets"] if not self.right_is_current(d, self.store.now())]
                if bad:
                    raise InvalidState(f"no current right to use {', '.join(self.get(d)['name'] for d in bad)}")
                n = 220300 + int(case_id[-3:])
                self.put(who.user_id, {"asset_id": f"AST-{n}", "kind": "system", "name": case["body"]["name"],
                                       "owner": "Payments operations manager", "use": case["body"]["used_for"],
                                       "tier": "moderate", "geography": ["US"], "status": "active",
                                       "depends_on": case["body"]["datasets"], "source": case_id}, "Tool onboarded")
            self.store.emit(case_id, who.user_id, action_key, f"tool_{step}", step, payload)
        return {"case_id": case_id, "state": step, "replayed": False}

    # Retirement -------------------------------------------------------------------------------------------------

    def open_findings(self, about: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.rows(
            "SELECT f.* FROM s22_findings f LEFT JOIN s22_fixes x ON x.finding_id = f.finding_id "
            "WHERE f.about = ? AND x.finding_id IS NULL ORDER BY f.finding_id", (about,))]

    def retirement_checks(self, asset_id: str) -> list[dict[str, Any]]:
        users = [a["name"] for a in self.all() if asset_id in a["depends_on"] and a["status"] == "active"]
        found = [f["finding_id"] for f in self.open_findings(asset_id)]
        return [{"key": "dependencies", "ok": not users, "text": "Nothing depends on it." if not users else
                 f"Still used by {', '.join(users)}."},
                {"key": "findings", "ok": not found, "text": "No finding is open." if not found else
                 f"Open: {', '.join(found)}."}]

    def drop_dependency(self, who: Identity, asset_id: str, on: str, reason: str) -> None:
        self.store.allow(who, "drop_dependency", "release_manager", "engineering_lead")
        a = self.get(asset_id)
        if on not in a["depends_on"]:
            raise InvalidState(f"{a['name']} does not depend on {on}")
        self.put(who.user_id, {**a, "depends_on": [d for d in a["depends_on"] if d != on]}, words(reason, "reason"))

    def retire(self, who: Identity, asset_id: str, action_key: str, archive: list[Any],
               access_revoked: bool) -> dict[str, Any]:
        """Archive first, read it back, then mark it retired. The next duty and its date are part of the record."""
        self.store.allow(who, "retire", "release_manager")
        a, text = self.get(asset_id), canonical(archive)
        sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        case, payload = self.store.about("asset", asset_id), {"sha256": sha}
        if case and self.store.replay(who, case["case_id"], action_key, "retired", payload):
            return {"case_id": case["case_id"], "state": "retired", "replayed": True, **self.archived(asset_id)}
        with self.db.tx() as c:
            if a["status"] != "active" or case:
                raise InvalidState(f"{a['name']} is already retired")
            bad = [x["text"] for x in self.retirement_checks(asset_id) if not x["ok"]]
            if access_revoked is not True:
                bad.append("Access is not revoked.")
            if not archive:
                bad.append("There is nothing in the archive.")
            if bad:
                raise InvalidState("Not retired. " + " ".join(bad))
            now = self.store.now()
            due = SimClock(now).tick(365 * 24 * 60)
            c.execute("INSERT INTO s22_archives VALUES (?,?,?,?,?,?)",
                      (asset_id, text, sha, "Delete the archive and record it", due, now))
            if self.archived(asset_id)["records"] != len(archive):
                raise InvalidState("the archive could not be read back")
            case = self.store.open("asset", asset_id, {"name": a["name"]}, who)
            self.put(who.user_id, {**a, "status": "retired"}, "Retired, archive tested")
            self.store.emit(case["case_id"], who.user_id, action_key, "retired", "retired", payload)
        return {"case_id": case["case_id"], "state": "retired", "replayed": False, **self.archived(asset_id)}

    def archived(self, asset_id: str) -> dict[str, Any]:
        """Restores the archive: reads it back and checks it against its hash."""
        row = self.db.one("SELECT * FROM s22_archives WHERE asset_id = ?", (asset_id,))
        if row is None:
            raise NotFound(f"There is no archive of {asset_id}.")
        if hashlib.sha256(row["body"].encode("utf-8")).hexdigest() != row["sha256"]:
            raise InvalidState("the archive does not match its hash")
        return {"asset_id": asset_id, "records": len(json.loads(row["body"])), "sha256": row["sha256"],
                "next_step": row["next_step"], "due": row["due"], "archived_at": row["ts"]}
