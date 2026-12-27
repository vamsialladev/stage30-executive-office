"""The review of one version: freeze the rule, score a sealed set once, check the set, recommend, decide, appeal."""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Callable
from typing import Any

from meridian.core import runs
from meridian.core.approvals import Identity, SeparationViolation, require_independent
from meridian.core.db import Database
from meridian.core.ids import canonical, make_id, payload_hash
from meridian.stages import s29_data as data
from meridian.stages.s29_config import DISCLOSURE, SUBJECT, config, fixture
from meridian.stages.s29_score import agreement, compare, judge, score, scorer_hash
from meridian.stages.s29_store import InvalidRequest, InvalidState, NotAuthorized, NotFound, Store, words

# Made from the public seed, so it protects nothing. It only shows that a changed byte is noticed.
DEMO_KEY = hashlib.sha256(f"meridian demo {config()['seed']}, not a secret".encode()).digest()
LANGS = ("en", "es")


def sign(body: dict[str, Any]) -> str:
    return hmac.new(DEMO_KEY, canonical(body).encode("utf-8"), hashlib.sha256).hexdigest()


def is_signed(record: dict[str, Any]) -> bool:
    """An integrity check, not a qualified signature: anybody with this repository can make one."""
    body = {k: v for k, v in record.items() if k != "signature"}
    return hmac.compare_digest(sign(body), str(record.get("signature")))


class Assurance:
    def __init__(self, db: Database, answers: Callable[[str, str], dict[str, dict[str, Any]]] = data.answers,
                 rule: Callable[[], dict[str, Any]] = lambda: config()["rule"],
                 scorer: Callable[[], str] = scorer_hash):
        self.db, self.store = db, Store(db)
        self.answers, self.draft_rule, self.scorer = answers, rule, scorer

    # Rule and sets ------------------------------------------------------------------------------------------------

    def rule(self) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM s29_rules ORDER BY rowid DESC LIMIT 1")
        return {**dict(row), "body": json.loads(row["body"])} if row else None

    def freeze_rule(self, who: Identity) -> dict[str, Any]:
        """The rule in the configuration, kept with its hash. A changed rule needs a new version."""
        self.store.need(who, "freeze_rule")  # before the transaction, so that the trace of a refusal is kept
        body = self.draft_rule()
        with self.db.tx() as c:
            self.store.need(who, "freeze_rule")
            row = c.execute("SELECT * FROM s29_rules WHERE version = ?", (body["version"],)).fetchone()
            if row and row["rule_hash"] != payload_hash(body):
                raise InvalidState(f"{body['version']} is frozen with other content. A change needs a new version.")
            if row is None:
                c.execute("INSERT INTO s29_rules VALUES (?,?,?,?,?)",
                          (body["version"], payload_hash(body), canonical(body), who.user_id, self.store.tick()))
        return {"version": body["version"], "rule_hash": payload_hash(body), "replayed": row is not None}

    def frozen(self) -> dict[str, Any]:
        r = self.rule()
        if r is None:
            raise InvalidState("No rule is frozen yet. Freeze it before the first answer is scored.")
        if r["rule_hash"] != payload_hash(self.draft_rule()):
            raise InvalidState("The rule changed after it was frozen. Freeze the new version first.")
        return r

    def add_set(self, actor: str, set_id: str, role: str, items: list[dict[str, Any]]) -> dict[str, Any]:
        if bad := data.personal(items):
            raise InvalidRequest(f"personal details in the cases: {bad[0]}")
        with self.db.tx() as c:
            if c.execute("SELECT 1 FROM s29_sets WHERE set_id = ?", (set_id,)).fetchone():
                raise InvalidState(f"{set_id} exists already. A change needs a new set.")
            c.execute("INSERT INTO s29_sets VALUES (?,?,?,?,?,?)",
                      (set_id, role, data.content_hash(items), canonical(items), actor, self.store.now()))
        return self.get_set(set_id)

    def get_set(self, set_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM s29_sets WHERE set_id = ?", (set_id,))
        if row is None:
            raise NotFound(f"There is no set {set_id}.")
        return {**dict(row), "items": json.loads(row["body"])}

    def final_sets(self) -> list[dict[str, Any]]:
        rows = self.db.rows("SELECT set_id, content_hash, ts FROM s29_sets WHERE role = 'final' ORDER BY rowid")
        return [{**dict(r), "check": self.last_check(r["set_id"])} for r in rows]

    def last_check(self, set_id: str) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM s29_checks WHERE set_id = ? ORDER BY check_id DESC LIMIT 1", (set_id,))
        return {**dict(row), "found": json.loads(row["found"])} if row else None

    def check_set(self, who: Identity, set_id: str) -> dict[str, Any]:
        """Look for cases that are also in development, or twice. Every run on a bad set stops counting, and is kept."""
        self.store.need(who, "check_set")
        final = self.get_set(set_id)
        if final["role"] != "final":
            raise InvalidRequest("only a final set is checked")
        dev = [i for r in self.db.rows("SELECT body FROM s29_sets WHERE role = 'development'")
               for i in json.loads(r["body"])]
        found, near = data.overlap(final["items"], dev), data.closest_bp(final["items"], dev)
        with self.db.tx() as c:
            self.store.need(who, "check_set")
            if self.last_check(set_id):
                return {"set_id": set_id, "found": len(found), "replayed": True}
            check_id = make_id("CHK", 290001 + self.db.count("s29_checks"))
            c.execute("INSERT INTO s29_checks VALUES (?,?,?,?,?,?)",
                      (check_id, set_id, canonical(found), near, who.user_id, self.store.now()))
            hit = [r["run_id"] for r in c.execute("SELECT run_id FROM s29_reports WHERE set_id = ?", (set_id,))]
            if found:
                dev_n = sum(f["where"] == "development" for f in found)
                why = f"{dev_n} cases are also in development and {len(found) - dev_n} are repeats"
                for run_id in hit:
                    runs.invalidate(self.db, run_id, why, who.user_id, self.store.now())
                    self.store.emit(self.report(run_id)["case_id"], who.user_id, f"invalid:{run_id}", "invalidated",
                                    "waiting", {"run_id": run_id, "reason": why})
        return {"set_id": set_id, "found": len(found), "invalidated": hit if found else []}

    def rebuild_set(self, who: Identity, old: str = data.FIRST, new: str = data.SECOND) -> dict[str, Any]:
        """Swap every faulty case for a new one of the same kind and group. The old set stays."""
        self.store.need(who, "check_set")
        check = self.last_check(old)
        if check is None or not check["found"]:
            raise InvalidState(f"No fault is on record for {old}, so there is nothing to replace.")
        before, after = self.get_set(old)["items"], data.sets()[new]
        swapped = [a["item_id"] for a, b in zip(before, after, strict=True) if a != b]
        if sorted(swapped) != sorted(f["item_id"] for f in check["found"]) or \
                data.coverage(before) != data.coverage(after):
            raise InvalidState("The new set must replace exactly the faulty cases and keep every group size.")
        with self.db.tx():
            self.store.need(who, "check_set")
            made = self.add_set(who.user_id, new, "final", after)
        return {"set_id": new, "replaced": len(swapped), "content_hash": made["content_hash"]}

    # Score --------------------------------------------------------------------------------------------------------

    def run(self, who: Identity, action_key: str, case_id: str, set_id: str, rev: str = "local app") -> dict[str, Any]:
        """Once for each build and set. A second look at the same cases would be practice, not a test."""
        self.store.need(who, "run")
        case, final = self.store.case(case_id), self.get_set(set_id)
        if final["role"] != "final":
            raise InvalidRequest("a version is judged on a final set")
        payload = {"set_id": set_id}
        if self.store.replay(who, case_id, action_key, "scored", payload):
            return self._answer(case_id, True)
        rule = self._ready(set_id)
        try:
            given = self.answers(case["version"], set_id)
        except LookupError as exc:
            self.store.emit(case_id, who.user_id, f"gap:{action_key}", "not_scored", None, {"reason": str(exc)})
            raise InvalidState(f"{exc} There can be no verdict. The gap is on record.") from None
        s = score(final["items"], given, config()["attempt_cost_minor"].get(case["version"]))
        with self.db.tx() as c:
            self.store.need(who, "run")
            if self._ready(set_id)["rule_hash"] != rule["rule_hash"]:  # another worker may have been faster
                raise InvalidState("The rule changed during the run. Score again.")
            if c.execute("SELECT 1 FROM s29_reports WHERE case_id = ? AND set_id = ?", (case_id, set_id)).fetchone():
                raise InvalidState(f"Version {case['version']} was already scored on {set_id}. "
                                   "A second try needs a new sealed set.")
            run_id = f"s29-{case['version']}-{set_id}"
            body = {"run_id": run_id, "subject": SUBJECT, "version": case["version"],
                    "artifact_hash": case["artifact_hash"], "set_id": set_id, "set_hash": final["content_hash"],
                    "rule_version": rule["version"], "rule_hash": rule["rule_hash"], "scorer_hash": self.scorer(),
                    "score": s, "judged": judge(s, rule["body"]), "answers": given}
            text = canonical(body)
            runs.record(self.db, {
                "run_id": run_id, "code_revision": rev, "dataset_version": set_id, "split": "final",
                "model": "simulated, no model was called",
                "configuration": {"rule": rule["version"], "by": who.user_id},
                "attempts": s["overall"]["cases"], "errors": s["overall"]["cases"] - s["overall"]["passed"],
                "cost": s["cost"]["total_minor"], "latency_p50": None, "latency_p95": None,
                "environment": "made-up answers, counted on one computer"}, stage=29,
                subject=f"{SUBJECT}@{case['version']}", ts=self.store.now())
            c.execute("INSERT INTO s29_reports VALUES (?,?,?,?,?,?,?,?,?)",
                      (run_id, case_id, set_id, rule["rule_hash"], body["scorer_hash"], text,
                       hashlib.sha256(text.encode("utf-8")).hexdigest(), who.user_id, self.store.now()))
            self.store.emit(case_id, who.user_id, action_key, "scored", "scored", payload)
        return {**self._answer(case_id, False), "run_id": run_id}

    def _ready(self, set_id: str) -> dict[str, Any]:
        """The frozen rule, if this set may be scored."""
        check = self.last_check(set_id)
        if check and check["found"]:
            raise InvalidState(f"{set_id} has overlapping cases. Use the rebuilt set.")
        return self.frozen()

    def _answer(self, case_id: str, replayed: bool) -> dict[str, Any]:
        return {"case_id": case_id, "state": self.store.state(case_id), "replayed": replayed}

    def report(self, run_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM s29_reports WHERE run_id = ?", (run_id,))
        if row is None:
            raise NotFound(f"There is no run {run_id}.")
        run = runs.get(self.db, run_id)
        return {**dict(row), "body": json.loads(row["body"]), "status": run["status"],
                "invalidated_reason": run["invalidated_reason"],
                "unchanged": hashlib.sha256(row["body"].encode("utf-8")).hexdigest() == row["sha256"]}

    def reports(self, case_id: str | None = None) -> list[dict[str, Any]]:
        return [self.report(r["run_id"]) for r in self.db.rows(
            "SELECT run_id FROM s29_reports WHERE ? IS NULL OR case_id = ? ORDER BY rowid", (case_id, case_id))]

    def why_not_usable(self, report: dict[str, Any]) -> str | None:
        """None while a result may still support a verdict. Otherwise what changed since."""
        check, rule = self.last_check(report["set_id"]), self.rule()
        if report["status"] != "current":
            return f"The run is invalid: {report['invalidated_reason']}."
        if check is None:
            return "Nobody has checked the set for overlap yet."
        if check["found"]:
            return "The set has overlapping cases."
        if report["set_id"] != self.final_sets()[-1]["set_id"]:
            return "The cases changed after the run."
        if rule is None or rule["rule_hash"] != report["rule_hash"]:
            return "The rule changed after the run."
        return None if report["scorer_hash"] == self.scorer() else "The scoring code changed after the run."

    def latest(self, case_id: str) -> dict[str, Any] | None:
        mine = self.reports(case_id)
        return mine[-1] if mine else None

    def drift(self) -> dict[str, Any] | None:
        """The newest version against the one before it, on the same sealed set."""
        mine = [r for r in (self.latest(c["case_id"]) for c in self.store.cases()) if r and r["status"] == "current"]
        if len(mine) < 2 or mine[0]["set_id"] != mine[-1]["set_id"]:
            return None
        old, new = mine[0], mine[-1]
        return {"from": old["body"]["version"], "to": new["body"]["version"], "set_id": new["set_id"],
                **compare(self.get_set(new["set_id"])["items"], old["body"]["answers"], new["body"]["answers"])}

    # Recommend and decide -----------------------------------------------------------------------------------------

    def recommend(self, who: Identity, action_key: str, case_id: str, outcome: str, reason: str) -> dict[str, Any]:
        self.store.need(who, "recommend")
        if outcome not in ("allow", "refuse"):
            raise InvalidRequest("outcome must be allow or refuse")
        payload = {"outcome": outcome, "reason": words(reason, "reason")}
        self.store.case(case_id)
        if self.store.replay(who, case_id, action_key, "recommended", payload):
            return self._answer(case_id, True)
        with self.db.tx():
            self.store.need(who, "recommend")
            if self.store.state(case_id) != "scored":
                raise InvalidState("There is no new score to recommend on.")
            self.store.emit(case_id, who.user_id, action_key, "recommended", "recommended", payload)
        return self._answer(case_id, False)

    def took_part(self, case_id: str) -> set[str]:
        """Whoever scored or recommended this version, and whoever built or checked the set of its last score."""
        out = {e["actor"] for e in self.store.history(case_id) if e["type"] in ("scored", "recommended")}
        if last := self.latest(case_id):
            check = self.last_check(last["set_id"])
            out |= {self.get_set(last["set_id"])["actor"]} | ({check["actor"]} if check else set())
        return out

    def must_prove(self, case_id: str) -> bool:
        """A build that was refused, or a new one beside an allowed one, needs enough critical cases to prove 95%."""
        return any((v["verdict"] == "refused") if c["case_id"] == case_id else (v["verdict"] == "allowed")
                   for c in self.store.cases() for v in self.verdicts(c["case_id"]))

    def decide(self, who: Identity, action_key: str, case_id: str, outcome: str, reason: str) -> dict[str, Any]:
        """The verdict. Somebody who took part cannot give it, and it cannot be kinder than the rule."""
        case = self.store.case(case_id)
        try:
            require_independent(who, *self.took_part(case_id))
        except SeparationViolation:
            self.store.refused(who, f"decide {case_id}", "took part in this review")
            raise SeparationViolation("Whoever scored or recommended a version, or prepared its test set, cannot "
                                      "authorize it.") from None
        self.store.need(who, "decide")
        if outcome not in ("allowed", "refused"):
            raise InvalidRequest("outcome must be allowed or refused")
        payload = {"outcome": outcome, "reason": words(reason, "reason")}
        if self.store.replay(who, case_id, action_key, "decided", payload):
            return self._answer(case_id, True)
        with self.db.tx() as c:
            self.store.need(who, "decide")
            r, state = self.latest(case_id), self.store.state(case_id)
            if r is None or state not in ("recommended", "allowed"):
                raise InvalidState("A verdict needs a score and a recommendation first.")
            if state == "allowed" and outcome == "allowed":
                raise InvalidState("This version already has this verdict.")
            if why := self.why_not_usable(r):
                raise InvalidState(f"No verdict on this run. {why}")
            judged = r["body"]["judged"]
            if outcome == "allowed" and judged["verdict"] != "allowed":
                raise NotAuthorized(f"The rule refuses this version. {'. '.join(judged['reasons'])}.")
            s, now = r["body"]["score"], self.store.now()
            least, crit = config()["to_reopen"]["critical_cases_at_least"], s["critical"]
            if outcome == "allowed" and self.must_prove(case_id) and not crit["passed"] == crit["cases"] >= least:
                raise NotAuthorized(f"A new or refused version needs at least {least} critical cases without a "
                                    f"failure. This one has {crit['passed']} of {crit['cases']}.")
            body = {"verdict_id": make_id("VRD", 290001 + self.db.count("s29_verdicts")), "subject": SUBJECT,
                    "version": case["version"], "artifact_hash": case["artifact_hash"], "verdict": outcome,
                    "reason": "; ".join(judged["reasons"]) if judged["verdict"] == outcome else payload["reason"],
                    "reviewer_note": payload["reason"], "test_set": r["set_id"], "run_id": r["run_id"],
                    "overall": {k: s["overall"][k] for k in ("passed", "cases")},
                    "critical": {k: s["critical"][k] for k in ("passed", "cases")},
                    "floors_bp": self.rule()["body"]["floors_bp"], "set_hash": r["body"]["set_hash"],
                    "rule_hash": r["rule_hash"], "scorer_hash": r["scorer_hash"], "decided_by": who.user_id,
                    "limits": self.limits(s), "issued_at": now, "expires_at": config()["verdict_ends"],
                    "disclosure": DISCLOSURE}
            c.execute("INSERT INTO s29_verdicts VALUES (?,?,?,?,?,?,?)", (
                body["verdict_id"], case_id, r["run_id"], canonical(body), sign(body), who.user_id, now))
            self.store.emit(case_id, who.user_id, action_key, "decided", outcome, payload)
        return {**self._answer(case_id, False), "verdict_id": body["verdict_id"]}

    @staticmethod
    def limits(s: dict[str, Any]) -> list[str]:
        need, n = config()["to_reopen"]["critical_cases_at_least"], s["critical"]["cases"]
        out = [f"{n} critical cases do not prove 95%. That takes {need} without a failure"] if n < need else []
        if "es" not in s["by_language"]:
            out.append("Only English was tested")
        return [*out, "The answers are made up and no model was run"]

    def verdicts(self, case_id: str | None = None) -> list[dict[str, Any]]:
        rows = self.db.rows("SELECT * FROM s29_verdicts WHERE ? IS NULL OR case_id = ? ORDER BY verdict_id",
                            (case_id, case_id))
        return [{**json.loads(r["body"]), "signature": r["signature"]} for r in rows]

    def standing(self, verdict: dict[str, Any]) -> str:
        """"current", or why this verdict is only history."""
        if not is_signed(verdict):
            return "The record was changed after it was signed."
        if self.store.now() >= verdict["expires_at"]:
            return "The verdict has expired."
        mine = [v for v in self.verdicts() if (v["version"], v["artifact_hash"]) ==
                (verdict["version"], verdict["artifact_hash"])]
        if mine[-1]["verdict_id"] != verdict["verdict_id"]:
            return "A later verdict replaced it."
        return self.why_not_usable(self.report(verdict["run_id"])) or "current"

    def verdict_for(self, version: str, artifact_hash: str) -> dict[str, Any] | None:
        """The current verdict for exactly this build. A verdict for another version or build never answers."""
        good = [v for v in self.verdicts() if (v["version"], v["artifact_hash"]) == (version, artifact_hash)
                and self.standing(v) == "current"]
        return good[-1] if good else None

    # Permissions, labels, appeals ----------------------------------------------------------------------------------

    def change_permission(self, who: Identity, user_id: str, permission: str, held: bool, reason: str) \
            -> dict[str, Any]:
        self.store.need(who, "change_permissions")
        with self.db.tx():
            self.store.need(who, "change_permissions")
            if user_id == who.user_id:
                raise SeparationViolation("Nobody changes their own permissions.")
            return self.store.set_permission(who.user_id, user_id, permission, held, reason)

    def labels(self) -> dict[str, Any]:
        names, now = fixture("labels")["annotators"], [
            {r["item_id"]: bool(r["enough"]) for r in self.db.rows(
                "SELECT * FROM s29_labels WHERE annotator = ? ORDER BY item_id", (a,))}
            for a in fixture("labels")["annotators"]]
        if not now[0]:
            raise NotFound("There are no labels yet.")
        texts = {i["item_id"]: i for i in self.get_set(fixture("labels")["set"])["items"]}
        rulings = {r["item_id"]: {**dict(r), "enough": bool(r["enough"])} for r in
                   self.db.rows("SELECT * FROM s29_rulings")}
        log = [{"item_id": i, "text": texts[i]["text"], "asks": texts[i]["asks"], "a": now[0][i], "b": now[1][i],
                "ruling": rulings.get(i)} for i in now[0] if now[0][i] != now[1][i]]
        return {"annotators": names, "agreement": agreement(*now), "disagreements": log,
                "waiting": sum(x["ruling"] is None for x in log)}

    def adjudicate(self, who: Identity, item_id: str, enough: bool, reason: str) -> dict[str, Any]:
        reason = words(reason, "reason")
        if type(enough) is not bool:
            raise InvalidRequest("enough must be true or false")
        self.store.need(who, "adjudicate")
        with self.db.tx() as c:
            self.store.need(who, "adjudicate")
            hit = next((x for x in self.labels()["disagreements"] if x["item_id"] == item_id), None)
            if hit is None:
                raise NotFound(f"The annotators do not disagree on {item_id}.")
            if hit["ruling"]:
                if (hit["ruling"]["enough"], hit["ruling"]["reason"]) == (enough, reason):
                    return {"item_id": item_id, "replayed": True}
                raise InvalidState(f"{item_id} is already ruled on.")
            c.execute("INSERT INTO s29_rulings VALUES (?,?,?,?,?)",
                      (item_id, int(enough), reason, who.user_id, self.store.now()))
        return {"item_id": item_id, "enough": enough}

    def escalate(self, who: Identity, action_key: str, case_id: str, lang: str, text: str) -> dict[str, Any]:
        """Anybody in the group office can ask the committee to look at a verdict. The verdict stands meanwhile."""
        self.store.come_in(who, "escalate")
        if lang not in LANGS:
            raise InvalidRequest("lang must be en or es")
        self.store.case(case_id)
        payload = {"lang": lang, "text": words(text, "text")}
        if self.store.replay(who, case_id, action_key, "escalated", payload):
            return self._answer(case_id, True)
        if not self.verdicts(case_id):
            raise InvalidState("There is no verdict to appeal yet.")
        self.store.emit(case_id, who.user_id, action_key, "escalated", None, payload)
        return self._answer(case_id, False)

    def appeals(self, case_id: str) -> list[dict[str, Any]]:
        log = self.store.history(case_id)
        said = {e["payload"]["about"]: e for e in log if e["type"] == "answered"}
        return [{"event_id": e["event_id"], "by": e["actor"], "ts": e["ts"], **e["payload"],
                 "answer": said[e["event_id"]]["payload"]["message"] if e["event_id"] in said else None}
                for e in log if e["type"] == "escalated"]

    def answer(self, who: Identity, action_key: str, case_id: str, about: str, message: str) -> dict[str, Any]:
        """A person answers. The answer changes no verdict: that takes a new set and a new run."""
        self.store.need(who, "answer_appeal")
        payload = {"about": about, "message": words(message, "message")}
        if self.store.replay(who, case_id, action_key, "answered", payload):
            return self._answer(case_id, True)
        with self.db.tx():
            self.store.need(who, "answer_appeal")
            hit = next((a for a in self.appeals(case_id) if a["event_id"] == about), None)
            if hit is None:
                raise NotFound(f"There is no appeal {about}.")
            if hit["answer"]:
                raise InvalidState("This appeal is already answered.")
            require_independent(who, hit["by"])
            self.store.emit(case_id, who.user_id, action_key, "answered", None, payload)
        return self._answer(case_id, False)

    # Views --------------------------------------------------------------------------------------------------------

    def view(self, who: Identity, case_id: str) -> dict[str, Any]:
        self.store.come_in(who, "view")
        case, found = self.store.case(case_id), self.verdicts(case_id)
        return {**case, "state": self.store.state(case_id), "reports": self.reports(case_id),
                "verdicts": [{**v, "standing": self.standing(v)} for v in found], "events": self.store.history(case_id),
                "appeals": self.appeals(case_id), "took_part": sorted(self.took_part(case_id))}
