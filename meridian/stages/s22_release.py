"""Release of one version: submit, check, review, release, pause, resume. The gate runs again at the last moment, inside
the same lock as the write, because a finding may have been opened since the last look."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from meridian.core import runs
from meridian.core.approvals import Identity, SeparationViolation, require_independent
from meridian.core.clock import SimClock, parse
from meridian.core.db import Database
from meridian.core.ids import payload_hash
from meridian.stages import s22_gate as gate
from meridian.stages import s22_inputs
from meridian.stages.s22_config import SUBJECT, check_claims, config
from meridian.stages.s22_inventory import Inventory
from meridian.stages.s22_store import Blocked, InvalidRequest, InvalidState, NotFound, Store, words

NEEDED = ("version", "change", "tier", "system", "datasets", "vendor", "artifacts", "human_review", "monitoring_plan")
SEVERITIES = ("critical", "serious", "minor")
SOURCES = ("monitoring", "customer_complaint", "audit")


class Governance:
    def __init__(self, db: Database, verdicts: Callable[[], dict[str, Any]] = s22_inputs.verdicts,
                 on_pause: Callable[[str], None] | None = None):
        self.db, self.store = db, Store(db)
        self.inventory = Inventory(self.store)
        self.verdicts, self.on_pause = verdicts, on_pause

    # Policy and who decides -------------------------------------------------------------------------------------

    def policy(self) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM s22_policies ORDER BY rowid DESC LIMIT 1")
        if row is None:
            raise NotFound("There is no release policy yet.")
        return json.loads(row["body"])

    def policies(self) -> list[dict[str, Any]]:
        return [{**json.loads(r["body"]), "from": r["ts"], "set_by": r["actor"], "reason": r["reason"]}
                for r in self.db.rows("SELECT * FROM s22_policies ORDER BY rowid")]

    def set_policy(self, who: Identity, version: str, reason: str, **changes: Any) -> dict[str, Any]:
        """Approvals made under the old policy stop counting. Nothing else has to be told."""
        self.store.allow(who, "set_policy", "committee")
        first = self.db.one("SELECT 1 FROM s22_policies") is None
        body = {**(config()["policy"] if first else self.policy()), **changes, "version": version}
        if set(body) != set(config()["policy"]) or not isinstance(version, str) or not 1 <= len(version) <= 60:
            raise InvalidRequest("unknown policy field, or no version")
        marks = body["marks_bp"]
        if not isinstance(marks, dict) or set(marks) != set(config()["policy"]["marks_bp"]) or any(
                type(v) is not int or not 0 < v <= 10000 for v in marks.values()):
            raise InvalidRequest("marks_bp needs moderate, elevated and high, each 1 to 10000")
        with self.db.tx() as c:
            if c.execute("SELECT 1 FROM s22_policies WHERE version = ?", (version,)).fetchone():
                raise InvalidState(f"{version} exists already. A change needs a new version")
            c.execute("INSERT INTO s22_policies VALUES (?,?,?,?,?)",
                      (version, self.store.tick(), who.user_id, words(reason, "reason"), json.dumps(body)))
        return self.policy()

    def assign(self, actor: str, right_kind: str, user_id: str) -> None:
        with self.db.tx() as c:
            c.execute("INSERT INTO s22_roles (right_kind, user_id, actor, ts) VALUES (?,?,?,?)",
                      (right_kind, user_id, actor, self.store.tick()))

    def decision_rights(self, on: str | None = None) -> dict[str, str]:
        """Who recommends, approves, operates and hears appeals: now, or on a past day."""
        return {r["right_kind"]: r["user_id"] for r in self.db.rows(
            "SELECT right_kind, user_id FROM s22_roles WHERE ts <= ? ORDER BY change_id", (on or "9999",))}

    # Submit -----------------------------------------------------------------------------------------------------

    def submit(self, who: Identity, action_key: str, body: dict[str, Any]) -> dict[str, Any]:
        self.store.allow(who, "submit", "engineering_lead")
        if not isinstance(body, dict):
            raise InvalidRequest("a submission is an object")
        lost = [k for k in NEEDED if body.get(k) in (None, "", [], {})]
        unknown = sorted(set(body) - set(NEEDED) - {"artifact_hash"})
        if lost or unknown:
            raise InvalidRequest("; ".join([f"missing {k}" for k in lost] + [f"unknown field {k}" for k in unknown]))
        marks = self.policy()["marks_bp"]
        if not isinstance(body["version"], str) or len(body["version"]) > 20 or str(body["tier"]) not in marks:
            raise InvalidRequest("version must be short text, and tier moderate, elevated or high")
        if not isinstance(body["datasets"], list) or not isinstance(body["artifacts"], dict):
            raise InvalidRequest("datasets must be a list and artifacts an object")
        for asset_id in (body["system"], body["vendor"], *body["datasets"]):
            self.inventory.get(asset_id)
        if "reviewed_until" not in self.inventory.get(body["vendor"]):
            raise InvalidRequest("vendor must be a reviewed vendor in the inventory")
        body = {**{k: body[k] for k in NEEDED}, "change": check_claims(words(body["change"], "change")),
                "artifact_hash": payload_hash(body["artifacts"])}
        have = self.store.about("release", body["version"])
        if have and self.store.replay(who, have["case_id"], action_key, "submitted", {"body_hash": payload_hash(body)}):
            return self._answer(have["case_id"], True)
        if have:
            raise InvalidState(f"Version {body['version']} is already submitted. A change needs a new version.")
        with self.db.tx():
            case = self.store.open("release", body["version"], body, who)
            self.store.emit(case["case_id"], who.user_id, action_key, "submitted", "submitted",
                            {"body_hash": payload_hash(body)})
        return self._answer(case["case_id"], False)

    def _answer(self, case_id: str, replayed: bool) -> dict[str, Any]:
        return {"case_id": case_id, "state": self.store.state(case_id), "replayed": replayed}

    def record_test(self, who: Identity, version: str, run_id: str, *, cases: int, passed: int, rev: str,
                    test_set: str) -> dict[str, Any]:
        """The counts come from outside. No model was run here, and the record says so."""
        self.store.allow(who, "record_test", "engineering_lead")
        if type(cases) is not int or type(passed) is not int or not 0 <= passed <= cases or cases < 1:
            raise InvalidRequest("cases and passed must be whole numbers, and passed no more than cases")
        return runs.record(self.db, {
            "run_id": run_id, "code_revision": rev, "dataset_version": test_set, "split": "payment test",
            "model": "simulated, no model was called", "configuration": {"version": version, "by": who.user_id},
            "attempts": cases, "errors": cases - passed, "cost": None, "latency_p50": None, "latency_p95": None,
            "environment": "made-up counts for a fictional assistant"}, stage=22, subject=f"{SUBJECT}@{version}",
            ts=self.store.tick())

    # The gate ---------------------------------------------------------------------------------------------------

    def tests(self, version: str) -> list[dict[str, Any]]:
        return [r for r in runs.for_subject(self.db, f"{SUBJECT}@{version}") if r["stage"] == 22]

    def _latest_test(self, version: str) -> dict[str, Any] | None:
        """The latest one counts, not the best one."""
        rows = self.db.rows("SELECT run_id FROM evaluation_runs WHERE subject = ? AND stage = 22 "
                            "ORDER BY recorded_at, rowid", (f"{SUBJECT}@{version}",))
        good = [r for r in (runs.get(self.db, x["run_id"]) for x in rows) if r["status"] == "current"]
        return good[-1] if good else None

    def content_hash(self, case: dict[str, Any]) -> str:
        """What an approval covers: this build, these rights, these data contracts and this policy."""
        b = case["body"]
        return payload_hash({
            "body": b, "policy": self.policy()["version"],
            "rights": [(self.inventory.right(d) or {}).get("right_id") for d in b["datasets"]],
            "contracts": [self.inventory.get(d).get("contract") for d in b["datasets"]]})

    def approval(self, case_id: str) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM s22_approvals WHERE case_id = ? ORDER BY approval_id DESC LIMIT 1", (case_id,))
        return dict(row) if row else None

    def standing(self, case: dict[str, Any]) -> str:
        """"valid", or why the approval does not count (any more)."""
        a = self.approval(case["case_id"])
        if a is None:
            return "Nobody has approved this version."
        if a["outcome"] != "approved":
            return "The reviewer refused this version."
        if a["policy_version"] != self.policy()["version"]:
            return "The policy changed after the approval. It needs a new review."
        if a["content_hash"] != self.content_hash(case):
            return "The version, its data rights or a data contract changed after the approval. It needs a new review."
        return "valid" if self.store.now() < a["expires_at"] else "The approval has expired. It needs a new review."

    def exceptions(self, case_id: str | None = None) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.rows(
            "SELECT * FROM s22_exceptions WHERE ? IS NULL OR case_id = ? ORDER BY exception_id", (case_id, case_id))]

    def incidents(self, case_id: str | None = None, only_open: bool = False) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.rows(
            "SELECT i.*, x.closed_by, x.note, x.ts AS closed_at FROM s22_incidents i LEFT JOIN s22_closures x "
            "ON x.incident_id = i.incident_id WHERE (? IS NULL OR i.case_id = ?) AND (? = 0 OR x.incident_id IS NULL) "
            "ORDER BY i.incident_id", (case_id, case_id, int(only_open)))]

    def findings(self, about: list[str] | None = None) -> list[dict[str, Any]]:
        rows = [dict(r) for r in self.db.rows(
            "SELECT f.*, x.cause, x.fix, x.resolved_by, x.ts AS resolved_at FROM s22_findings f LEFT JOIN s22_fixes x "
            "ON x.finding_id = f.finding_id ORDER BY f.finding_id")]
        return [r for r in rows if about is None or r["about"] in about]

    def gate(self, case: dict[str, Any]) -> list[dict[str, Any]]:
        """Every check, with its reason. Reads everything again each time."""
        b, now, p = case["body"], self.store.now(), self.policy()
        run, mark = self._latest_test(b["version"]), p["marks_bp"][b["tier"]]
        passed = run["attempts"] - run["errors"] if run else 0
        lost = [d for d in b["datasets"] if not self.inventory.right_is_current(d, now)]
        about = [case["case_id"], b["system"], *b["datasets"]]
        serious = [f["finding_id"] for f in self.findings(about) if f["severity"] != "minor" and not f["resolved_by"]]
        critical = [i["incident_id"] for i in self.incidents(case["case_id"], only_open=True)
                    if i["severity"] == "critical"]
        v = self.verdicts()
        ruling = next((r for r in reversed(v["records"]) if (r["subject"], r["version"], r["artifact_hash"]) ==
                       (SUBJECT, b["version"], b["artifact_hash"]) and now < r["expires_at"]), None)
        vendor = self.inventory.get(b["vendor"])
        standing = self.standing(case)
        facts = {"tests": bool(run) and gate.reaches(passed, run["attempts"], mark), "data_rights": not lost,
                 "human_review": b["human_review"] is True,
                 "assurance": bool(ruling and ruling["verdict"] == "allowed"), "findings": not serious + critical,
                 "policy": now < p["review_by"], "monitoring_plan": b["monitoring_plan"] is True,
                 "vendor_review": now < vendor["reviewed_until"], "approval": standing == "valid"}
        where = " (stand-in, SIMULATED ONLY)" if v["simulated_only"] else ""
        details = {
            "tests": f"{passed} of {run['attempts']} on {run['dataset_version']}, {mark / 100:g}% is needed." if run
            else "No test is recorded.",
            "data_rights": "Every dataset has a current right to use." if not lost else
            f"No current right to use the data. {'; '.join(self._why_not(d) for d in lost)}.",
            "assurance": f"{ruling['verdict'].capitalize()}{where}. {ruling['reason']}." if ruling else
            f"No verdict for this version{where}. {'; '.join(v['problems'])}".strip(),
            "findings": "Nothing serious is open." if facts["findings"] else f"Open: {', '.join(serious + critical)}.",
            "human_review": "A person decides every dispute." if facts["human_review"] else gate.TEXT["human_review"],
            "policy": f"{p['version']} is in force until {p['review_by'][:10]}." if facts["policy"] else
            gate.TEXT["policy"],
            "monitoring_plan": "The monitoring plan is approved." if facts["monitoring_plan"] else
            gate.TEXT["monitoring_plan"],
            "vendor_review": f"{vendor['name']}: reviewed until {vendor['reviewed_until'][:10]}.",
            "approval": f"Approved by somebody else than the submitter, until "
                        f"{self.approval(case['case_id'])['expires_at'][:10]}." if standing == "valid" else standing}
        excepted = {e["item"]: e["exception_id"] for e in self.exceptions(case["case_id"]) if now < e["ends_at"]}
        return gate.checks(facts, details, excepted)

    def _why_not(self, asset_id: str) -> str:
        r = self.inventory.right(asset_id)
        return f"{self.inventory.get(asset_id)['name']}: {r['basis'] if r else 'nothing recorded'}"

    def validate(self, who: Identity, case_id: str, action_key: str) -> dict[str, Any]:
        """Everything but the approval, so the reviewer only gets a version that could be released."""
        self.store.allow(who, "validate", "engineering_lead", "release_manager", "model_risk_officer")
        case = self.store.case(case_id, "release")
        with self.db.tx():
            missing = [i["key"] for i in gate.still_open(self.gate(case), ("approval",))]
            state, payload = "blocked" if missing else "ready", {"open": missing}
            if self.store.replay(who, case_id, action_key, "validated", payload):
                return self._answer(case_id, True)
            if self.store.state(case_id) not in ("submitted", "blocked", "ready"):
                raise InvalidState("this version is past validation")
            self.store.emit(case_id, who.user_id, action_key, "validated", state, payload)
        return {**self._answer(case_id, False), "open": missing}

    # Review -----------------------------------------------------------------------------------------------------

    def involved(self, case: dict[str, Any]) -> set[str]:
        """The submitter, and whoever recorded a right or a test it relies on, or granted it an exception."""
        rights = [self.inventory.right(d) for d in case["body"]["datasets"]]
        return ({case["opened_by"]} | {r["recorded_by"] for r in rights if r}
                | {r["configuration"]["by"] for r in self.tests(case["body"]["version"])}
                | {e["granted_by"] for e in self.exceptions(case["case_id"])})

    def review(self, who: Identity, case_id: str, action_key: str, outcome: str, reason: str) -> dict[str, Any]:
        case = self.store.case(case_id, "release")
        try:
            require_independent(who, *self.involved(case))
        except SeparationViolation:
            self.store.refused(who, f"review {case_id}", "took part in this version")
            raise SeparationViolation("The reviewer must be somebody who took no part in this version.") from None
        self.store.allow(who, "review", "model_risk_officer")
        if outcome not in ("approved", "refused"):
            raise InvalidRequest("outcome must be approved or refused")
        payload = {"outcome": outcome, "reason": check_claims(words(reason, "reason"))}
        if self.store.replay(who, case_id, action_key, "reviewed", payload):
            return self._answer(case_id, True)
        with self.db.tx() as c:
            state = self.store.state(case_id)
            if state in ("submitted", "refused") or (outcome == "refused" and state in ("released", "paused")):
                raise InvalidState(f"this version is {state}, so it cannot be {outcome} now")
            if outcome == "approved" and state != "blocked" and self.standing(case) == "valid":
                raise InvalidState("this approval is still valid")
            missing = gate.still_open(self.gate(case), ("approval", "findings") if state == "paused" else ("approval",))
            if outcome == "approved" and missing:
                raise Blocked(missing)
            now, p = self.store.now(), self.policy()
            c.execute("INSERT INTO s22_approvals VALUES (?,?,?,?,?,?,?,?,?,?)", (
                self.store.new_id("APR", "s22_approvals"), case_id, case["body"]["version"], outcome, who.user_id,
                payload["reason"], p["version"], self.content_hash(case), now,
                SimClock(now).tick(p["approval_days"] * 24 * 60)))
            self.store.emit(case_id, who.user_id, action_key, "reviewed",
                            None if state in ("released", "paused") else outcome, payload)
        return self._answer(case_id, False)

    def grant_exception(self, who: Identity, case_id: str, item: str, reason: str, owner: str,
                        days: int) -> dict[str, Any]:
        self.store.allow(who, "grant_exception", "audit_lead", "committee")
        case, p = self.store.case(case_id, "release"), self.policy()
        reviewers = {r["reviewer"] for r in self.db.rows("SELECT reviewer FROM s22_approvals WHERE case_id = ?",
                                                         (case_id,))}
        require_independent(who, case["opened_by"], *reviewers)
        if item not in p["may_be_excepted"]:
            raise InvalidRequest(f"No exception is possible for {item.replace('_', ' ')}.")
        if type(days) is not int or not 1 <= days <= p["longest_exception_days"]:
            raise InvalidRequest(f"an exception lasts 1 to {p['longest_exception_days']} days")
        reason, owner = words(reason, "reason"), words(owner, "owner", 80)
        with self.db.tx() as c:
            now, xid = self.store.now(), self.store.new_id("EXC", "s22_exceptions")
            ends, used = SimClock(now).tick(days * 24 * 60), 0
            for e in self.exceptions(case_id):
                if e["item"] == item:
                    lasted = (parse(e["ends_at"]) - parse(e["ts"])).days
                    if now < e["ends_at"] and (e["reason"], e["owner"], e["granted_by"], lasted) == (
                            reason, owner, who.user_id, days):
                        return {"exception_id": e["exception_id"], "ends_at": e["ends_at"], "replayed": True}
                    used += lasted
            if used + days > p["longest_exception_days"]:
                raise InvalidState(f"This version has already had {used} days of exceptions for this check. "
                                   f"The most is {p['longest_exception_days']} days in total.")
            c.execute("INSERT INTO s22_exceptions VALUES (?,?,?,?,?,?,?,?)", (
                xid, case_id, item, reason, owner, who.user_id, now, ends))
            self.store.emit(case_id, who.user_id, f"exception:{xid}", "exception_granted", None,
                            {"exception_id": xid, "item": item, "ends_at": ends})
        return {"exception_id": xid, "ends_at": ends}

    # Release, pause, resume -------------------------------------------------------------------------------------

    def release(self, who: Identity, case_id: str, action_key: str) -> dict[str, Any]:
        return self._go_live(who, case_id, action_key, "released", ("approved",))

    def resume(self, who: Identity, case_id: str, action_key: str) -> dict[str, Any]:
        return self._go_live(who, case_id, action_key, "resumed", ("paused",))

    def _go_live(self, who: Identity, case_id: str, action_key: str, type_: str,
                 from_: tuple[str, ...]) -> dict[str, Any]:
        self.store.allow(who, type_, "release_manager")
        case = self.store.case(case_id, "release")
        if self.store.replay(who, case_id, action_key, type_, {}):
            return self._answer(case_id, True)
        with self.db.tx():
            if self.store.state(case_id) not in from_:
                raise InvalidState(f"this version is {self.store.state(case_id)}, not {from_[0]}")
            missing = gate.still_open(self.gate(case))
            if missing:
                self.store.emit(case_id, who.user_id, action_key, "release_refused", None,
                                {"open": [i["key"] for i in missing]})
            else:
                self.store.emit(case_id, who.user_id, action_key, type_, "released", {})
        if missing:
            raise Blocked(missing)
        return self._answer(case_id, False)

    def _pause(self, case_id: str, actor: str, key: str, reason: str) -> bool:
        """Inside the caller's lock. Returns whether it was live."""
        if self.store.state(case_id) != "released":
            return False
        self.store.emit(case_id, actor, key, "paused", "paused", {"reason": reason})
        return True

    def _tell(self, paused: bool, reason: str) -> None:
        if paused and self.on_pause:
            self.on_pause(reason)

    def check_live(self, who: Identity) -> list[dict[str, Any]]:
        """The monitoring round. A right, a verdict or an exception can end with nobody touching anything."""
        self.store.allow(who, "check_live", "release_manager", "audit_lead")
        out = []
        for case in self.store.cases("release"):
            with self.db.tx():
                if self.store.state(case["case_id"]) != "released":
                    continue
                missing = gate.still_open(self.gate(case))
                hard = [i for i in missing if i["key"] in gate.PAUSES]
                why = " ".join(i["text"] for i in hard)
                n = len(self.store.history(case["case_id"]))
                paused = bool(hard) and self._pause(case["case_id"], who.user_id, f"round:{case['case_id']}:{n}", why)
            self._tell(paused, why)
            out.append({"case_id": case["case_id"], "paused": paused, "open": [i["key"] for i in missing]})
        return out

    def record_right(self, who: Identity, asset_id: str, status: str, basis: str,
                     until: str | None = None) -> dict[str, Any]:
        """If a right ends, every live version that uses the data stops in the same step."""
        self.store.allow(who, "record_right", "engineering_lead", "audit_lead")
        paused = False
        with self.db.tx():
            r = self.inventory.record_right(who.user_id, asset_id, status, basis, until)
            for case in self.store.cases("release") if status != "current" and "replayed" not in r else ():
                if asset_id in case["body"]["datasets"]:
                    key = f"right:{r['right_id']}:{case['case_id']}"
                    paused |= self._pause(case["case_id"], who.user_id, key, basis)
        self._tell(paused, basis)
        return r

    # Incidents and findings -------------------------------------------------------------------------------------

    def open_finding(self, who: Identity, about: str, severity: str, text: str,
                     incident_id: str | None = None) -> dict[str, Any]:
        if incident_id is None:
            self.store.allow(who, "open_finding", "audit_lead", "model_risk_officer")
        if severity not in SEVERITIES:
            raise InvalidRequest(f"severity must be {', '.join(SEVERITIES)}")
        if about.startswith("CASE-"):
            self.store.case(about)
        else:
            self.inventory.get(about)
        text = words(text, "text")
        with self.db.tx() as c:
            for f in self.findings([about]):
                if not f["resolved_by"] and (f["incident_id"], f["severity"], f["text"], f["opened_by"]) == (
                        incident_id, severity, text, who.user_id):
                    return {**f, "replayed": True}
            fid = self.store.new_id("FND", "s22_findings")
            c.execute("INSERT INTO s22_findings VALUES (?,?,?,?,?,?,?)",
                      (fid, about, incident_id, severity, text, who.user_id, self.store.now()))
        return next(f for f in self.findings() if f["finding_id"] == fid)

    def open_incident(self, who: Identity, action_key: str, case_id: str, severity: str, source: str,
                      text: str) -> dict[str, Any]:
        self.store.allow(who, "open_incident")
        case = self.store.case(case_id, "release")
        if severity not in SEVERITIES or source not in SOURCES:
            raise InvalidRequest(f"severity is {', '.join(SEVERITIES)}; source is {', '.join(SOURCES)}")
        payload = {"severity": severity, "source": source, "text": words(text, "text")}
        if self.store.replay(who, case_id, action_key, "incident_opened", payload):
            return self._answer(case_id, True)
        with self.db.tx() as c:
            if self.store.state(case_id) not in ("released", "paused"):
                raise InvalidState("an incident belongs to a version that is live")
            iid = self.store.new_id("INC", "s22_incidents")
            c.execute("INSERT INTO s22_incidents VALUES (?,?,?,?,?,?,?)",
                      (iid, case_id, severity, source, payload["text"], who.user_id, self.store.now()))
            self.open_finding(who, case_id, severity, payload["text"], iid)
            self.store.emit(case_id, who.user_id, action_key, "incident_opened", None, payload)
            paused = severity == "critical" and self._pause(case_id, who.user_id, f"incident:{iid}", payload["text"])
        self._tell(paused, payload["text"])
        return {**self._answer(case["case_id"], False), "incident_id": iid}

    def resolve_finding(self, who: Identity, finding_id: str, cause: str, fix: str) -> dict[str, Any]:
        self.store.allow(who, "resolve_finding", "engineering_lead", "release_manager")
        f = next((x for x in self.findings() if x["finding_id"] == finding_id), None)
        if f is None:
            raise NotFound(f"There is no finding {finding_id}.")
        cause, fix = words(cause, "cause"), words(fix, "fix")
        with self.db.tx() as c:
            if c.execute("SELECT 1 FROM s22_fixes WHERE finding_id = ?", (finding_id,)).fetchone():
                raise InvalidState(f"{finding_id} is already resolved")
            c.execute("INSERT INTO s22_fixes VALUES (?,?,?,?,?)",
                      (finding_id, cause, fix, who.user_id, self.store.tick()))
            if f["about"].startswith("CASE-"):
                self.store.emit(f["about"], who.user_id, f"fix:{finding_id}", "finding_resolved", None,
                                {"finding_id": finding_id, "cause": cause, "fix": fix})
        return next(x for x in self.findings() if x["finding_id"] == finding_id)

    def close_incident(self, who: Identity, incident_id: str, action_key: str, note: str) -> dict[str, Any]:
        """Needs a resolved finding and a test that passed after the fix, and somebody else than the fixer."""
        self.store.allow(who, "close_incident", "model_risk_officer")
        i = next((x for x in self.incidents() if x["incident_id"] == incident_id), None)
        if i is None:
            raise NotFound(f"There is no incident {incident_id}.")
        payload = {"incident_id": incident_id, "note": words(note, "note")}
        if self.store.replay(who, i["case_id"], action_key, "incident_closed", payload):
            return self._answer(i["case_id"], True)
        case = self.store.case(i["case_id"])
        with self.db.tx() as c:
            if c.execute("SELECT 1 FROM s22_closures WHERE incident_id = ?", (incident_id,)).fetchone():
                raise InvalidState(f"{incident_id} is already closed")
            mine = [f for f in self.findings() if f["incident_id"] == incident_id]
            if left := [f["finding_id"] for f in mine if not f["resolved_by"]]:
                raise InvalidState(f"Not closed. {', '.join(left)} is still open.")
            require_independent(who, *(f["resolved_by"] for f in mine))
            run, fixed = self._latest_test(case["body"]["version"]), max(f["resolved_at"] for f in mine)
            at = self.db.one("SELECT recorded_at AS ts FROM evaluation_runs WHERE run_id = ?",
                             (run["run_id"],))["ts"] if run else ""
            mark = self.policy()["marks_bp"][case["body"]["tier"]]
            if at <= fixed or not gate.reaches(run["attempts"] - run["errors"], run["attempts"], mark):
                raise InvalidState("Not closed. No test has passed since the fix.")
            c.execute("INSERT INTO s22_closures VALUES (?,?,?,?)",
                      (incident_id, who.user_id, payload["note"], self.store.now()))
            self.store.emit(i["case_id"], who.user_id, action_key, "incident_closed", None, payload)
        return self._answer(i["case_id"], False)

    # Views ------------------------------------------------------------------------------------------------------

    def view(self, who: Identity, case_id: str) -> dict[str, Any]:
        self.store.allow(who, "view", *("engineering_lead", "model_risk_officer", "audit_lead",
                                             "release_manager", "committee",
                                        "service"))
        case = self.store.case(case_id, "release")
        state, items = self.store.state(case_id), self.gate(case)
        missing = gate.still_open(items)
        live = state in ("released", "paused")
        return {**case, "state": state, "checks": items, "open": [i["key"] for i in missing],
                "verdict": gate.verdict("live" if live else "pre_release",
                                        not gate.still_open(items, () if live else ("approval",))),
                "standing": self.standing(case), "involved": sorted(self.involved(case)),
                "events": self.store.history(case_id), "exceptions": self.exceptions(case_id),
                "incidents": self.incidents(case_id), "findings": self.findings([case_id]),
                "tests": self.tests(case["body"]["version"]),
                "approvals": [dict(r) for r in self.db.rows(
                    "SELECT * FROM s22_approvals WHERE case_id = ? ORDER BY approval_id", (case_id,))]}
