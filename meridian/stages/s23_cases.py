"""The case workflow: match, review, challenge, correct.

State is never stored on its own. It is always the state of the last event, so a restart recovers it from the log.
The original decision is never edited: a review adds a new match version and a correction adds a correction record.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import replace
from typing import Any

from meridian.core import approvals, events
from meridian.core.approvals import Identity
from meridian.core.clock import SimClock
from meridian.core.db import Database
from meridian.core.ids import canonical, make_id
from meridian.stages import s23_controls as controls
from meridian.stages import s23_matching as matching
from meridian.stages.s23_config import config

CHALLENGE_REASONS = ("wrong_payment", "wrong_amount", "already_paid", "other")
OPEN_STATES = ("in_review", "exception", "challenged", "correction_approved")
CHALLENGEABLE = ("matched", "resolved", "corrected", "upheld", "exception", "duplicate_closed")
RETRY_REASONS = ("feed_b_missing", "no_settlement_found", "reversal_without_settlement")
MATCHER = "svc-matcher"


class InvalidRequest(ValueError):
    """The server answers 400."""


class InvalidState(RuntimeError):
    """The server answers 409."""


class NotFound(KeyError):
    """The server answers 404."""


_NUMBER_WORDS = r"account|acct|card|routing|iban|phone|tel|cuenta|tarjeta|tel[eé]fono|m[oó]vil|celular"
REDACTIONS = ((re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email removed]"),
              (re.compile(r"(?i)\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,4})?\b"),
               "[account number removed]"),
              (re.compile(r"(?<![\w-])\+?\(?\d(?:[\s()./-]{0,3}\d){8,18}(?!\d)"), "[number removed]"),
              # Shorter numbers go when a word beside them says what they are, or when they look like a phone number.
              (re.compile(rf"(?i)(\b(?:{_NUMBER_WORDS})\D{{0,20}}?)(?!\d{{4}}-\d\d-\d\d)\d[\d\s()./-]{{2,}}\d"),
               r"\1[number removed]"),
              (re.compile(r"(?<![\w$.,-])(?:\d{8,}|\d{3}[-. ]\d{4})(?![\w-])"), "[number removed]"))


def redact(note: str) -> str:
    """Personal details a customer types into the note are removed before anything is stored or logged."""
    for pattern, replacement in REDACTIONS:
        note = pattern.sub(replacement, note)
    return note


def initial_state(d: matching.Decision) -> str:
    if d.route == matching.AUTO:
        return "matched"
    if d.route == matching.REVIEW:
        return "in_review"
    return "duplicate_closed" if d.reason in matching.SETTLED_EXCEPTIONS else "exception"


class Cases:
    def __init__(self, db: Database, clock: SimClock | None = None):
        self.db = db
        self.tenant = config()["tenant"]
        self.cfg = config()["matching"]
        last = db.one("SELECT MAX(ts) AS ts FROM case_events")["ts"]
        self.clock = clock or SimClock(last)

    # Reading ---------------------------------------------------------------------------------------------------

    def _feed(self, feed: str) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.rows(
            "SELECT * FROM feed_records WHERE tenant = ? AND feed = ? ORDER BY record_id", (self.tenant, feed))]

    def matches(self, case_id: str) -> list[dict[str, Any]]:
        return [self._match(r) for r in
                self.db.rows("SELECT * FROM matches WHERE case_id = ? ORDER BY version", (case_id,))]

    @staticmethod
    def _match(row) -> dict[str, Any]:
        return {**dict(row), "b_ids": json.loads(row["b_ids"]), "evidence": json.loads(row["evidence"])}

    def _case(self, case_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM cases WHERE case_id = ?", (case_id,))
        if row is None:
            raise NotFound(case_id)
        return dict(row)

    def _authorized_case(self, who: Identity, case_id: str) -> dict[str, Any]:
        case = self._case(case_id)
        approvals.require_tenant(who, case["tenant"])
        if who.role == "customer" and who.customer_id != case["customer_id"]:
            raise approvals.TenantViolation("this case belongs to another customer")
        return case

    def allocations(self) -> dict[str, str]:
        """Settlement record -> the case that holds it now, after reviews and corrections."""
        out: dict[str, str] = {}
        for row in self.db.rows(
                "SELECT m.* FROM matches m JOIN (SELECT case_id, MAX(version) v FROM matches GROUP BY case_id) l "
                "ON l.case_id = m.case_id AND l.v = m.version WHERE m.route IN ('auto_matched', 'analyst_matched') "
                "AND m.case_id NOT IN (SELECT case_id FROM corrections)"):
            out.update(dict.fromkeys(json.loads(row["b_ids"]), row["case_id"]))
        for row in self.db.rows("SELECT c.* FROM corrections c JOIN (SELECT case_id, MAX(correction_id) i FROM "
                                "corrections GROUP BY case_id) l ON l.i = c.correction_id"):
            out.update(dict.fromkeys(json.loads(row["corrected_b_ids"]), row["case_id"]))
        return out

    def list(self, who: Identity, route: str | None = None, state: str | None = None) -> list[dict[str, Any]]:
        approvals.require_tenant(who, self.tenant)
        sql = """
          SELECT c.*, m1.route, m1.reason, m1.score_bp, (SELECT type FROM case_events z WHERE
                 z.case_id = c.case_id
                 AND z.type IN ('escalated', 'answered') ORDER BY z.event_id DESC LIMIT 1) AS last_ask,
                 e.state, e.ts AS updated_at, e.event_id AS last_event_id
          FROM cases c
          JOIN matches m1 ON m1.case_id = c.case_id AND m1.version = (
               SELECT MAX(version) FROM matches x WHERE x.case_id = c.case_id AND x.actor = ?)
          JOIN case_events e ON e.event_id = (SELECT MAX(event_id) FROM case_events y WHERE y.case_id = c.case_id)
          WHERE c.tenant = ?"""
        args: list[Any] = [MATCHER, who.tenant]
        if who.role == "customer":
            sql += " AND c.customer_id = ?"
            args.append(who.customer_id)
        if route:
            sql += " AND m1.route = ?"
            args.append(route)
        if state:
            sql += " AND e.state = ?"
            args.append(state)
        hidden = {"score_bp"} if who.role == "customer" else set()
        hidden.add("last_ask")
        return [{**{k: r[k] for k in r.keys() if k not in hidden},  # noqa: SIM118  a Row iterates over values
                 "wants_person": r["last_ask"] == "escalated"}
                for r in self.db.rows(sql + " ORDER BY c.case_id", tuple(args))]

    def view(self, who: Identity, case_id: str) -> dict[str, Any]:
        case = self._authorized_case(who, case_id)
        ms = self.matches(case_id)
        log = events.history(self.db, case["tenant"], case_id)
        corr = [{**dict(r), "corrected_b_ids": json.loads(r["corrected_b_ids"])} for r in self.db.rows(
            "SELECT * FROM corrections WHERE case_id = ? ORDER BY correction_id", (case_id,))]
        ids = {case["a_id"]} | {b for m in ms for b in m["b_ids"]} | {b for c in corr for b in c["corrected_b_ids"]}
        ids |= {c["record_id"] for m in ms for c in m["evidence"].get("candidates", [])}
        marks = ",".join("?" * len(ids))
        records = {r["record_id"]: {**dict(r), "raw": json.loads(r["raw"])} for r in self.db.rows(
            f"SELECT * FROM feed_records WHERE record_id IN ({marks}) ORDER BY record_id", tuple(sorted(ids)))}
        current = corr[-1]["corrected_b_ids"] if corr else (
            ms[-1]["b_ids"] if ms[-1]["route"] in ("auto_matched", "analyst_matched") else [])
        out = {**case, "state": log[-1]["state"], "original_decision": ms[0], "decisions": ms, "corrections": corr,
               "current_b_ids": current, "events": log, "records": records,
               "escalated": self._waiting_for_person(log)}
        return self._for_customer(out) if who.role == "customer" else out

    @staticmethod
    def _waiting_for_person(log: list[dict[str, Any]]) -> bool:
        asks = [e["type"] for e in log if e["type"] in ("escalated", "answered")]
        return bool(asks) and asks[-1] == "escalated"

    @staticmethod
    def _for_customer(v: dict[str, Any]) -> dict[str, Any]:
        """What a customer may read: their records and the steps. Not who decided, staff notes or thresholds."""
        shown = {v["a_id"], *v["current_b_ids"], *v["original_decision"]["b_ids"]}
        keep = ("match_id", "version", "route", "reason", "b_ids", "ts")
        steps = []
        for e in v["events"]:
            own = e["type"] in ("challenged", "escalated", "answered")
            payload = e["payload"] if own else {k: x for k, x in e["payload"].items() if k in ("outcome", "b_ids")}
            steps.append({k: e[k] for k in ("event_id", "ts", "state", "type")} | {"payload": payload})
        return {**v, "original_decision": {k: x for k, x in v["original_decision"].items() if k in keep},
                "decisions": [{k: x for k, x in m.items() if k in keep} for m in v["decisions"]],
                "corrections": [{k: c[k] for k in ("correction_id", "outcome", "corrected_b_ids")}
                                for c in v["corrections"]],
                "events": steps, "records": {k: r for k, r in v["records"].items() if k in shown}}

    # Matching --------------------------------------------------------------------------------------------------

    def run_matching(self, arm: str = "baseline") -> dict[str, int]:
        """Open a case for every new bank row. Try again on cases that were only waiting for a settlement."""
        a_rows, b_rows = self._feed("A"), self._feed("B")
        ds = controls.decide(a_rows, b_rows, arm, self.cfg)
        counts = {"opened": 0, "rematched": 0}
        with self.db.tx() as c:
            held = self.allocations()
            for a, d in zip(a_rows, ds, strict=True):
                case_id = make_id("CASE", int(a["record_id"].split("-")[1]))
                if not c.execute("SELECT 1 FROM cases WHERE case_id = ?", (case_id,)).fetchone():
                    taken = [b for b in d.b_ids if b in held]
                    if taken:
                        # Someone already used this settlement for another payment. A person sorts that out.
                        d = replace(d, route=matching.REVIEW, reason="settlement_already_used", b_ids=(),
                                    candidates=tuple({"record_id": b, "score_bp": d.score_bp} for b in taken))
                    ts = self.clock.now()
                    c.execute("INSERT INTO cases VALUES (?,?,?,?,?,?,?)",
                              (case_id, self.tenant, a["customer_id"], a["record_id"], abs(a["amount_minor"]),
                               a["currency"], ts))
                    self._add_match(case_id, d, arm, 1)
                    counts["opened"] += 1
                    continue
                ms = self.matches(case_id)
                state = events.history(self.db, self.tenant, case_id)[-1]["state"]
                last = ms[-1]
                stuck = state == "exception" and last["actor"] == MATCHER and last["reason"] in RETRY_REASONS
                if stuck and d.reason != last["reason"] and not any(b in held for b in d.b_ids):
                    self._add_match(case_id, d, arm, last["version"] + 1)
                    counts["rematched"] += 1
        self.clock.tick()
        return counts

    def _add_match(self, case_id: str, d: matching.Decision, arm: str, version: int) -> None:
        model = self.cfg[arm]["model_version"]
        self._insert_match(case_id, version, d.route, d.reason, d.b_ids, d.score_bp,
                           {"candidates": list(d.candidates), "arm": arm, "model_version": model,
                            "policy_version": config()["policy_version"], "thresholds": self.cfg[arm]}, MATCHER)
        events.append(self.db, tenant=self.tenant, case_id=case_id, action_key=f"match:{case_id}:v{version}",
                      actor=MATCHER, ts=self.clock.now(), state=initial_state(d), type_="match_decided",
                      payload={"route": d.route, "reason": d.reason, "b_ids": list(d.b_ids), "version": version})

    def _insert_match(self, case_id: str, version: int, route: str, reason: str, b_ids: Iterable[str],
                      score_bp: int | None, evidence: dict[str, Any], actor: str) -> None:
        with self.db.tx() as c:
            c.execute("INSERT INTO matches VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                      (make_id("MAT", self.db.count("matches") + 1), case_id, self.tenant, version, route, reason,
                       canonical(list(b_ids)), score_bp, canonical(evidence), actor, self.clock.now()))

    # Acting ----------------------------------------------------------------------------------------------------

    def _act(self, who: Identity, case: dict[str, Any], action_key: str, type_: str, state: str,
             payload: dict[str, Any]) -> events.Appended:
        return events.append(self.db, tenant=case["tenant"], case_id=case["case_id"], action_key=action_key,
                             actor=who.user_id, ts=self.clock.tick(), state=state, type_=type_, payload=payload)

    def _replay(self, who: Identity, case: dict[str, Any], action_key: str, type_: str,
                payload: dict[str, Any]) -> events.Appended | None:
        """Checked before the state rules, so repeating a finished request returns its receipt, not an error."""
        return events.replay_or_none(self.db, tenant=case["tenant"], action_key=action_key, case_id=case["case_id"],
                                     actor=who.user_id, type_=type_, payload=payload)

    def challenge(self, who: Identity, case_id: str, action_key: str, reason: str, note: str = "",
                  lang: str = "en") -> dict[str, Any]:
        approvals.require_role(who, "customer")
        case = self._authorized_case(who, case_id)
        if reason not in CHALLENGE_REASONS:
            raise InvalidRequest(f"reason must be one of {', '.join(CHALLENGE_REASONS)}")
        if lang not in ("en", "es"):
            raise InvalidRequest("lang must be en or es")
        if not isinstance(note, str) or len(note) > 500:
            raise InvalidRequest("note must be text of at most 500 characters")
        payload = {"reason": reason, "note": redact(note.strip()), "lang": lang}
        with self.db.tx():
            replay = self._replay(who, case, action_key, "challenged", payload)
            if replay:
                return self._receipt(replay)
            log = events.history(self.db, case["tenant"], case_id)
            if log[-1]["state"] in ("challenged", "correction_approved"):
                first = [e for e in log if e["type"] == "challenged"][-1]
                return {**self._receipt(events.Appended(first, True)), "already_open": True}
            if log[-1]["state"] not in CHALLENGEABLE:
                raise InvalidState("a person is already looking at this payment; the first decision is not out yet")
            return self._receipt(self._act(who, case, action_key, "challenged", "challenged", payload))

    def escalate(self, who: Identity, case_id: str, action_key: str, lang: str = "en") -> dict[str, Any]:
        """Ask for a person. It does not change the case state: it adds a request that support must answer."""
        approvals.require_role(who, "customer")
        case = self._authorized_case(who, case_id)
        payload = {"lang": lang if lang in ("en", "es") else "en", "queue": "customer-resolution"}
        with self.db.tx():
            replay = self._replay(who, case, action_key, "escalated", payload)
            if replay:
                return self._receipt(replay)
            state = events.history(self.db, case["tenant"], case_id)[-1]["state"]
            return self._receipt(self._act(who, case, action_key, "escalated", state, payload))

    def answer(self, who: Identity, case_id: str, action_key: str, message: str) -> dict[str, Any]:
        """A person replies to a customer who asked for one. The customer reads the message on the payment page."""
        approvals.require_role(who, "analyst", "reviewer")
        case = self._authorized_case(who, case_id)
        if not isinstance(message, str) or not 5 <= len(message.strip()) <= 500:
            raise InvalidRequest("a message of 5 to 500 characters is required")
        payload = {"message": redact(message.strip())}
        with self.db.tx():
            replay = self._replay(who, case, action_key, "answered", payload)
            if replay:
                return self._receipt(replay)
            log = events.history(self.db, case["tenant"], case_id)
            if not self._waiting_for_person(log):
                raise InvalidState("nobody is waiting for an answer on this case")
            return self._receipt(self._act(who, case, action_key, "answered", log[-1]["state"], payload))

    def _current(self, case_id: str) -> list[str]:
        """The settlements this case holds now."""
        return sorted(b for b, holder in self.allocations().items() if holder == case_id)

    def _check_records(self, case: dict[str, Any], b_ids: list[str]) -> None:
        """A person's match must balance to the cent and may not take a settlement another case holds."""
        if (not isinstance(b_ids, list) or not all(isinstance(b, str) for b in b_ids)
                or len(set(b_ids)) != len(b_ids)):
            raise InvalidRequest("b_ids must be a list of different settlement record IDs")
        total = net = 0
        held = self.allocations()
        for b in b_ids:
            r = self.db.one("SELECT * FROM feed_records WHERE record_id = ? AND feed = 'B' AND tenant = ? "
                            "AND customer_id = ?", (b, case["tenant"], case["customer_id"]))
            if r is None:
                raise InvalidRequest(f"{b} is not a settlement record of this customer")
            if held.get(b, case["case_id"]) != case["case_id"]:
                raise InvalidState(f"{b} is already matched to {held[b]}")
            total += r["amount_minor"]
            net += r["amount_minor"] - r["fee_minor"]
        want = self.db.one("SELECT amount_minor FROM feed_records WHERE record_id = ?", (case["a_id"],))["amount_minor"]
        if b_ids and want not in (total, net):
            raise InvalidRequest("those settlement records do not add up to the bank amount")

    def review(self, who: Identity, case_id: str, action_key: str, outcome: str, reason: str,
               b_ids: list[str] | None = None) -> dict[str, Any]:
        """First review of an uncertain case (`match`, `no_match`) or review of a challenge (`uphold`, `correct`)."""
        approvals.require_role(who, "analyst", "reviewer")
        case = self._authorized_case(who, case_id)
        b_ids = [] if b_ids is None else b_ids
        if not isinstance(reason, str) or not 5 <= len(reason.strip()) <= 500:
            raise InvalidRequest("a reason of 5 to 500 characters is required")
        payload = {"outcome": outcome, "reason": redact(reason.strip()), "b_ids": b_ids}
        with self.db.tx():
            replay = self._replay(who, case, action_key, "review_recorded", payload)
            if replay:
                return self._receipt(replay)
            log = events.history(self.db, case["tenant"], case_id)
            state, ms = log[-1]["state"], self.matches(case_id)
            if state in ("in_review", "exception"):
                if outcome not in ("match", "no_match"):
                    raise InvalidRequest("a first review must be match or no_match")
                if (outcome == "match") != bool(b_ids):
                    raise InvalidRequest("match needs settlement records; no_match must not have any")
                self._check_records(case, b_ids)
                route = "analyst_matched" if outcome == "match" else "analyst_no_match"
                self._insert_match(case_id, ms[-1]["version"] + 1, route, "analyst_decision", b_ids, None,
                                   {"note": payload["reason"], "policy_version": config()["policy_version"]},
                                   who.user_id)
                new = "resolved" if outcome == "match" else "exception"
            elif state in ("challenged", "correction_approved"):
                # An approved correction can be ruled on again: its settlement may have been used elsewhere since.
                approvals.require_role(who, "reviewer")
                approvals.require_independent(who, *self._participants(log, ms))
                if outcome not in ("uphold", "correct"):
                    raise InvalidRequest("a challenge review must be uphold or correct")
                if outcome == "uphold" and b_ids:
                    raise InvalidRequest("uphold keeps the current match; send no records")
                if outcome == "correct" and sorted(b_ids) == self._current(case_id):
                    raise InvalidRequest("that is the current match, so there is nothing to correct")
                self._check_records(case, b_ids)
                new = "upheld" if outcome == "uphold" else "correction_approved"
            else:
                raise InvalidState(f"nothing to review: the case is {state}")
            return self._receipt(self._act(who, case, action_key, "review_recorded", new, payload))

    @staticmethod
    def _participants(log: list[dict[str, Any]], ms: list[dict[str, Any]]) -> set[str]:
        """Everyone whose work is under review: who decided, who challenged, and who ruled on earlier challenges."""
        last_challenge = max(i for i, e in enumerate(log) if e["type"] == "challenged")
        return ({m["actor"] for m in ms} | {e["actor"] for e in log if e["type"] == "challenged"}
                | {e["actor"] for e in log[:last_challenge] if e["type"] in ("review_recorded", "corrected")})

    def correct(self, who: Identity, case_id: str, action_key: str) -> dict[str, Any]:
        """Apply the approved correction. High-value cases need a second reviewer (four eyes)."""
        approvals.require_role(who, "reviewer")
        case = self._authorized_case(who, case_id)
        with self.db.tx() as c:
            log = events.history(self.db, case["tenant"], case_id)
            prior = next((e for e in log if e["action_key"] == action_key), None)
            if prior and prior["type"] == "corrected" and prior["actor"] == who.user_id:
                return self._receipt(events.Appended(prior, True))
            if log[-1]["state"] not in ("challenged", "correction_approved"):
                raise InvalidState(f"nothing to correct: the case is {log[-1]['state']}")
            ms = self.matches(case_id)
            approvals.require_independent(who, *self._participants(log, ms))
            if log[-1]["state"] == "challenged":
                raise InvalidState("record a review of the challenge first")
            finding = next(e for e in reversed(log) if e["type"] == "review_recorded")
            if case["value_minor"] >= self.cfg["high_value_minor"] and finding["actor"] == who.user_id:
                raise approvals.SeparationViolation("a high-value correction must be applied by a second reviewer")
            b_ids = finding["payload"]["b_ids"]
            self._check_records(case, b_ids)
            cid = make_id("COR", self.db.count("corrections") + 1)
            outcome = "rematched" if b_ids else "unmatched"
            payload = {"correction_id": cid, "original_match_id": ms[0]["match_id"], "outcome": outcome,
                       "b_ids": b_ids, "review_event_id": finding["event_id"]}
            done = self._act(who, case, action_key, "corrected", "corrected", payload)
            c.execute("INSERT INTO corrections VALUES (?,?,?,?,?,?,?,?,?,?)",
                      (cid, case_id, case["tenant"], ms[0]["match_id"], outcome, canonical(b_ids),
                       finding["payload"]["reason"], finding["actor"], who.user_id, done.event["ts"]))
            return self._receipt(done)

    @staticmethod
    def _receipt(a: events.Appended) -> dict[str, Any]:
        e = a.event
        return {"event_id": e["event_id"], "case_id": e["case_id"], "state": e["state"], "ts": e["ts"],
                "type": e["type"], "replayed": a.replayed}

    # Totals ----------------------------------------------------------------------------------------------------

    def outcome_counts(self) -> dict[str, Any]:
        who = Identity("svc-report", "Report", "service", self.tenant)
        rows = self.list(who)
        still_unmatched = {r["case_id"] for r in self.db.rows("SELECT case_id FROM corrections WHERE outcome = "
                                                              "'unmatched'")}
        open_rows = [r for r in rows if r["state"] in OPEN_STATES
                     or (r["state"] in ("corrected", "upheld") and r["case_id"] in still_unmatched)]
        first = {r["case_id"]: r["route"] for r in self.db.rows("SELECT case_id, route FROM matches WHERE version = 1")}
        by_state: dict[str, int] = {}
        for r in rows:
            by_state[r["state"]] = by_state.get(r["state"], 0) + 1
        reviewed = {r["case_id"] for r in self.db.rows(
            "SELECT DISTINCT case_id FROM case_events WHERE type = 'review_recorded'")}
        return {"cases": len(rows), "matched_automatically": sum(v == "auto_matched" for v in first.values()),
                "routed_to_review": sum(v == "analyst_review" for v in first.values()),
                "exceptions": sum(v == "exception" for v in first.values()), "reviewed": len(reviewed),
                "challenged": self.db.one("SELECT COUNT(DISTINCT case_id) n FROM case_events WHERE type = "
                                          "'challenged'")["n"],
                "corrected": self.db.one("SELECT COUNT(DISTINCT case_id) n FROM corrections")["n"],
                "upheld": sum(r["state"] == "upheld" for r in rows),
                "unresolved_cases": len(open_rows), "unresolved_value_minor": sum(r["value_minor"] for r in open_rows),
                "total_value_minor": sum(r["value_minor"] for r in rows), "by_state": dict(sorted(by_state.items())),
                "rejected_rows": self.db.count("rejected_rows")}
