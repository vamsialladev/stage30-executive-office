"""The dispute workflow: verify, investigate, look up the policy, ask a person, refund once.

Three rules carry the design:

1. Every step is stored before the next one starts, so a restart continues from the last recorded step.
2. Authority is checked when the refund is about to happen, not when it was asked for.
3. The intent is written before the provider is called. If anything goes wrong after that, the receipt is looked up
   first. The provider is never asked to pay again while the answer is unknown.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from meridian.core import events, payments
from meridian.core.approvals import AccessError, Identity, require_independent, require_role, require_tenant
from meridian.core.clock import SimClock
from meridian.core.db import Database
from meridian.core.events import ActionKeyConflict
from meridian.core.ids import canonical, make_id, payload_hash
from meridian.stages.s23_cases import InvalidRequest, InvalidState, NotFound
from meridian.stages.s23_config import identities
from meridian.stages.s24_config import DISPUTE_AGENT, config, daily_limit, look_up, policy, required_roles
from meridian.stages.s24_gate import NEXT_STATE, WORDS, Facts, problems
from meridian.stages.s24_provider import Provider, ProviderUnavailable
from meridian.stages.s24_registry import MONITOR, STAFF, Registry, reason_text

LOG = "agent_events"
READERS = (*STAFF, "product", "service")
STEPS = ("identity_verified", "investigated", "policy_checked")
OPEN = ("received", "identity_verified", "investigated", "policy_checked", "awaiting_approval", "approved",
        "refund_started", "sending_by_hand", "writes_paused", "manual_exception", "with_a_person")
CLOSED = ("settled", "declined")
STARTED = ("refund_started", "hand_send_started")
ENDED = ("refund_settled", "receipt_not_found", "hand_send_given_back")


class Refused(AccessError):
    """403, with every reason the gate found."""

    def __init__(self, codes: list[str], state: str):
        super().__init__(f"Not done: {'; '.join(WORDS[c] for c in codes)}.")
        self.codes, self.state = codes, state


class WritesPaused(RuntimeError):
    """503. Nothing is lost: the case waits and `recover` picks it up."""


class ScopeViolation(AccessError):
    """Memory of another tenant, user or case. This is an error, never an empty answer."""


class SimulatedCrash(BaseException):
    """Stands for the process dying. Nothing that would run after a real crash runs after this."""


class Memory:
    """What the agent remembers, tied to one tenant, one user and one case. It holds findings and record IDs only."""

    def __init__(self, db: Database, tenant: str, user_id: str, case_id: str):
        self.db, self.scope = db, (tenant, user_id, case_id)

    def _check(self, tenant: str | None, user_id: str | None, case_id: str | None) -> None:
        asked = tuple(mine if a is None else a
                      for a, mine in zip((tenant, user_id, case_id), self.scope, strict=True))
        if asked != self.scope:
            raise ScopeViolation("this memory belongs to another division, person or case")

    def remember(self, key: str, value: Any, ts: str) -> None:
        with self.db.tx() as c:
            c.execute("INSERT OR REPLACE INTO agent_memory VALUES (?,?,?,?,?,?)",
                      (*self.scope, key, canonical(value), ts))

    def recall(self, key: str, *, tenant: str | None = None, user_id: str | None = None,
               case_id: str | None = None) -> Any:
        self._check(tenant, user_id, case_id)
        row = self.db.one("SELECT value FROM agent_memory WHERE tenant = ? AND user_id = ? AND case_id = ? AND key = ?",
                          (*self.scope, key))
        if row is None:
            raise NotFound(f"nothing remembered as {key}")
        return json.loads(row["value"])


class Desk:
    def __init__(self, db: Database, provider: Provider, clock: SimClock | None = None, worker: str = "worker-1",
                 fault: Callable[[str], None] | None = None):
        self.db, self.provider, self.worker = db, provider, worker
        last = db.one("SELECT MAX(ts) AS ts FROM (SELECT MAX(ts) AS ts FROM agent_events UNION ALL SELECT MAX(ts) FROM "
                      "agent_control UNION ALL SELECT MAX(ts) FROM case_events)")["ts"]
        self.clock = clock or SimClock(last)
        self.registry = Registry(db, self.clock)
        daily_limit()  # a bad setting stops the app here, not at the first refund
        self.fault = fault or (lambda point: None)

    # Reading ---------------------------------------------------------------------------------------------------

    def _case(self, case_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM dispute_cases WHERE case_id = ?", (case_id,))
        if row is None:
            raise NotFound(case_id)
        return {**dict(row), "blocked_approvers": json.loads(row["blocked_approvers"]),
                "evidence": json.loads(row["evidence"]), "fixture": bool(row["fixture"])}

    def authorized(self, who: Identity, case_id: str, *roles: str) -> dict[str, Any]:
        case = self._case(case_id)
        require_tenant(who, case["tenant"])
        require_role(who, *(roles or READERS))
        return case

    def events(self, case: dict[str, Any]) -> list[dict[str, Any]]:
        return events.history(self.db, case["tenant"], case["case_id"], LOG)

    def state(self, case: dict[str, Any]) -> str:
        log = self.events(case)
        return log[-1]["state"] if log else "not_started"

    def request(self, case: dict[str, Any]) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM action_requests WHERE tenant = ? AND case_id = ? "
                          "ORDER BY version DESC LIMIT 1", (case["tenant"], case["case_id"]))
        return {**dict(row), "payload": json.loads(row["payload"])} if row else None

    def approvals(self, case: dict[str, Any]) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.rows("SELECT * FROM approvals WHERE tenant = ? AND case_id = ? "
                                              "ORDER BY approval_id", (case["tenant"], case["case_id"]))]

    def receipt(self, tenant: str, action_key: str) -> dict[str, Any] | None:
        row = self.db.one("SELECT r.*, l.entry_id, l.source, l.posted_at FROM refund_receipts r JOIN refund_ledger l "
                          "ON l.receipt_id = r.receipt_id WHERE r.tenant = ? AND r.action_key = ?",
                          (tenant, action_key))
        return {**dict(row), "approvals": json.loads(row["approvals"])} if row else None

    def list(self, who: Identity) -> list[dict[str, Any]]:
        require_role(who, *READERS)
        out = []
        for r in self.db.rows("SELECT case_id FROM dispute_cases WHERE tenant = ? ORDER BY case_id", (who.tenant,)):
            case = self._case(r["case_id"])
            log = self.events(case)
            last = log[-1] if log else None
            out.append({**case, "state": last["state"] if last else "not_started",
                        "updated_at": last["ts"] if last else case["opened_at"],
                        "why": (last["payload"].get("why") or last["payload"].get("codes")) if last else None,
                        "high_value": case["value_minor"] >= policy(
                            self.registry.active_policy(case["tenant"]))["high_value_minor"]})
        return out

    def view(self, who: Identity, case_id: str) -> dict[str, Any]:
        case = self.authorized(who, case_id)
        req = self.request(case)
        version = self.registry.active_policy(case["tenant"])
        needs = self._roles(version, case, req["payload"]["amount_minor"]) if req else ()
        have = self._current_approvals(case, req, self.registry.sync()) if req else {}
        return {**case, "state": self.state(case), "events": self.events(case), "request": req,
                "approvals": self.approvals(case), "policy_version": version, "evidence_hash": self.evidence_hash(case),
                "approval": self.approval_status(case, req, self.clock.now()) if req else "none",
                "sending_by_hand": self.by_hand(case),
                "agent_mode": self.registry.agent(req["agent_id"])["mode"] if req else None,
                "waiting_for": [r for r in needs if r not in have], "writes_paused": self.writes_paused(case["tenant"]),
                "receipt": self.receipt(case["tenant"], self.key(case_id)), "settlements": self.settlements(case)}

    def settlements(self, case: dict[str, Any]) -> dict[str, Any]:
        """What the reviewer needs to do the check themself: the payment, and this customer's settlements for a similar
        payee within a few days of it. It lists them and draws no conclusion."""
        ids = case["evidence"].get("records", [])
        paid = self.db.one("SELECT * FROM feed_records WHERE tenant = ? AND feed = 'A' AND record_id = ?",
                           (case["tenant"], ids[0])) if ids else None
        if paid is None:
            return {"payment": None, "nearby": [], "days": 0}
        days = config()["review_window_days"]
        cols = ("record_id", "booked_on", "payee", "reference", "amount_minor")
        near = self.db.rows(
            "SELECT * FROM feed_records WHERE tenant = ? AND feed = 'B' AND customer_id = ? "
            "AND upper(substr(payee, 1, 5)) = ? AND ABS(julianday(booked_on) - julianday(?)) <= ? "
            "ORDER BY booked_on, record_id",
            (case["tenant"], case["customer_id"], paid["payee"][:5].upper(), paid["booked_on"], days))
        return {"payment": {k: paid[k] for k in cols}, "nearby": [{k: r[k] for k in cols} for r in near], "days": days}

    def evidence_hash(self, case: dict[str, Any]) -> str:
        """A fingerprint of what the reviewer looked at: the payment, the settlements near it and everything Ledgerline
        has recorded on the case. A late settlement or a new ruling changes it, and old approvals stop counting."""
        log = self.db.rows("SELECT event_id FROM case_events WHERE tenant = ? AND case_id = ? ORDER BY event_id",
                           (case["tenant"], case["case_id"]))
        return payload_hash({"records": self.settlements(case), "ledgerline": [r["event_id"] for r in log]})

    def refunded_today(self, tenant: str, day: str, besides: str = "") -> int:
        """The day's refunds in this division, by the agent or by hand. One that may have gone out counts too, so two
        workers cannot each take the last of the limit."""
        paid = self.db.one("SELECT COALESCE(SUM(amount_minor), 0) AS n FROM refund_receipts WHERE tenant = ? "
                           "AND substr(executed_at, 1, 10) = ? AND case_id != ?", (tenant, day, besides))["n"]
        return paid + self.db.one(
            "SELECT COALESCE(SUM(json_extract(e.payload, '$.amount_minor')), 0) AS n FROM agent_events e "
            f"WHERE e.tenant = ? AND e.type IN {STARTED} AND substr(e.ts, 1, 10) = ? AND e.case_id != ? "
            "AND NOT EXISTS (SELECT 1 FROM agent_events x WHERE x.tenant = e.tenant AND x.case_id = e.case_id "
            f"AND x.rowid > e.rowid AND x.type IN {(*ENDED, 'refused')})", (tenant, day, besides))["n"]

    def daily_use(self, tenant: str, agent_id: str, day: str) -> dict[str, Any]:
        """How much of the day's limit is gone, and whether that is enough to warn people."""
        limit, percent = self.registry.agent(agent_id)["daily_refund_limit_minor"], daily_limit()["alert_percent"]
        used = self.refunded_today(tenant, day)
        return {"day": day, "refunded_minor": used, "limit_minor": limit, "alert_percent": percent,
                "alert": limit > 0 and used * 100 >= limit * percent}

    def _daily_alert(self, tenant: str, agent_id: str, day: str, ts: str) -> None:
        """One line in the control log when the day's refunds reach the alert level. A changed limit may warn again."""
        use = self.daily_use(tenant, agent_id, day)
        told = {(e["detail"]["day"], e["detail"]["limit_minor"])
                for e in self.registry.history(tenant, agent_id, ("daily_limit_alert",))}
        if use["alert"] and (day, use["limit_minor"]) not in told:
            self.registry.log(tenant, "daily_limit_alert", MONITOR, use, agent_id, ts)

    # Recording -------------------------------------------------------------------------------------------------

    @staticmethod
    def key(case_id: str) -> str:
        """One action key for the life of a case. However often the request changes, the case can be paid once."""
        return f"refund:{case_id}"

    def record(self, case: dict[str, Any], type_: str, state: str, actor: str, payload: dict[str, Any],
               ts: str | None = None) -> dict[str, Any]:
        with self.db.tx():
            n = len(self.events(case)) + 1
            return events.append(self.db, tenant=case["tenant"], case_id=case["case_id"],
                                 action_key=f"s24:{case['case_id']}:{n}:{type_}", actor=actor,
                                 ts=ts or self.registry.tick(), state=state, type_=type_,
                                 payload={"policy_version": self.registry.active_policy(case["tenant"]), **payload},
                                 log=LOG).event

    def open_case(self, d: dict[str, Any]) -> None:
        """One case per bank payment. The action key belongs to the case, so a second case could pay a second time."""
        with self.db.tx() as c:
            mine = set(d["evidence"].get("records", []))
            sql = "SELECT case_id, evidence FROM dispute_cases WHERE tenant = ?"
            for r in c.execute(sql, (d["tenant"],)).fetchall():
                if mine & set(json.loads(r["evidence"]).get("records", [])):
                    raise InvalidState(f"{r['case_id']} already covers this payment")
            c.execute("INSERT INTO dispute_cases VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (d["case_id"], d["tenant"], d["customer_id"], d["account_ref"], d["value_minor"], d["currency"],
                       d["reason"], d["upstream_reason"], d["source"], d["proposal_id"],
                       canonical(d["blocked_approvers"]), canonical(d["evidence"]), int(d["fixture"]),
                       self.clock.now()))

    @contextmanager
    def lease(self, case: dict[str, Any]) -> Iterator[None]:
        """One claimant per case. The loser stops before any side effect. A lease left by a crash runs out by itself."""
        me = f"{self.worker}:{threading.get_ident()}"
        now = self.clock.now()
        with self.db.tx() as c:
            row = c.execute("SELECT * FROM leases WHERE tenant = ? AND case_id = ?",
                            (case["tenant"], case["case_id"])).fetchone()
            nested = row is not None and row["holder"] == me
            if row is not None and not nested and row["expires_at"] > now:
                raise InvalidState("another worker has claimed this case; try again in a few minutes")
            end = SimClock(now).tick(config()["lease_minutes"])
            c.execute("INSERT OR REPLACE INTO leases VALUES (?,?,?,?)", (case["tenant"], case["case_id"], me, end))
        try:
            yield
        except Exception:
            self._release(case, me, nested)
            raise
        self._release(case, me, nested)

    def _release(self, case: dict[str, Any], me: str, nested: bool) -> None:
        if not nested:
            with self.db.tx() as c:
                c.execute("DELETE FROM leases WHERE tenant = ? AND case_id = ? AND holder = ?",
                          (case["tenant"], case["case_id"], me))

    # The gate --------------------------------------------------------------------------------------------------

    @staticmethod
    def _roles(version: str, case: dict[str, Any], amount_minor: int) -> tuple[str, ...]:
        """Who must approve. The larger of the payment and the refund counts, so a smaller refund on a large payment
        still needs the second approver."""
        return required_roles(version, max(case["value_minor"], amount_minor))

    def _current_approvals(self, case: dict[str, Any], req: dict[str, Any], now: str) -> dict[str, dict[str, Any]]:
        """Role -> approval, counting only those for this exact version, payload, policy and evidence that have not run
        out."""
        active, seen = self.registry.active_policy(case["tenant"]), self.evidence_hash(case)
        return {a["role"]: a for a in self.approvals(case)
                if a["outcome"] == "approved" and a["request_version"] == req["version"]
                and a["action"] == req["action"] and a["payload_hash"] == req["payload_hash"]
                and a["policy_version"] == active and a["evidence_hash"] == seen and now < a["expires_at"]}

    def approval_status(self, case: dict[str, Any], req: dict[str, Any], now: str) -> str:
        active = self.registry.active_policy(case["tenant"])
        have = self._current_approvals(case, req, now)
        missing = [r for r in self._roles(active, case, req["payload"]["amount_minor"]) if r not in have]
        if not missing:
            return "current"
        old = [a for a in self.approvals(case) if a["outcome"] == "approved" and a["role"] in missing]
        if not old:
            return "none"
        last = old[-1]
        if last["payload_hash"] != req["payload_hash"] or last["request_version"] != req["version"]:
            return "stale_payload"
        if last["policy_version"] != active:
            return "stale_policy"
        return "stale_evidence" if last["evidence_hash"] != self.evidence_hash(case) else "approval_expired"

    def facts(self, case: dict[str, Any], agent_id: str, delegator: str, action: str,
              req: dict[str, Any] | None = None, minutes: int = 0) -> Facts:
        """Everything the gate needs, read now. Nothing is carried over from when the step was planned. `minutes` asks
        about a moment just ahead, so a step is not started on an approval that ends before the step is stamped."""
        now = SimClock(self.registry.sync()).tick(minutes)
        a = self.registry.agent(agent_id)
        person = identities().get(delegator)
        refund = action == "issue_refund"
        today = self.refunded_today(case["tenant"], now[:10], case["case_id"]) if refund else 0
        same = a["tenant"] == case["tenant"] and person is not None and person.tenant == case["tenant"]
        return Facts(suspended=a["status"] == "suspended", retired=a["status"] == "retired",
                     delegation_live=self.registry.delegation_live(agent_id, delegator, now),
                     in_scope=same and action in a["actions"], needs_approval=refund,
                     approval=self.approval_status(case, req, now) if req else "none",
                     spent_minor=a["spent_minor"], cost_minor=config()["step_cost_minor"][action],
                     allowance_minor=a["monthly_allowance_minor"], drafts_only=refund and a["mode"] == "drafts_only",
                     refund_minor=req["payload"]["amount_minor"] if refund and req else 0,
                     refunded_today_minor=today, daily_limit_minor=a["daily_refund_limit_minor"] if refund else 0)

    def _allow(self, case: dict[str, Any], agent_id: str, who: Identity, delegator: str, action: str,
               req: dict[str, Any] | None = None) -> None:
        """Ask the gate. A refusal is written to the case with every reason, then raised."""
        found = problems(self.facts(case, agent_id, delegator, action, req))
        if found:
            self._refuse(case, agent_id, who, delegator, action, found)

    def _refuse(self, case: dict[str, Any], agent_id: str, who: Identity, delegator: str, action: str,
                found: list[str]) -> None:
        states = [NEXT_STATE[c] for c in found]
        state = "manual_exception" if "manual_exception" in states else states[0]
        self.record(case, "refused", state, who.user_id, {"action": action, "agent_id": agent_id, "codes": found,
                                                          "on_behalf_of": delegator})
        raise Refused(found, state)

    # Work the case up to a proposal --------------------------------------------------------------------------------

    def start(self, who: Identity, case_id: str, agent_id: str = DISPUTE_AGENT) -> dict[str, Any]:
        """Run the read-only steps and, if the policy allows a refund, ask for approval. Safe to call again: finished
        steps are not repeated or charged twice."""
        case = self.authorized(who, case_id, "analyst")
        agent = self.registry.agent(agent_id)
        require_tenant(who, agent["tenant"])
        with self.lease(case):
            if not self.events(case):
                self.record(case, "received", "received", who.user_id,
                            {"agent_id": agent_id, "source": case["source"], "proposal_id": case["proposal_id"]})
                self.fault("received")
            first = self.events(case)[0]
            if first["actor"] != who.user_id or first["payload"]["agent_id"] != agent_id:
                raise InvalidState("somebody else has already started this case")
            done = {e["type"] for e in self.events(case)}
            memory = Memory(self.db, case["tenant"], who.user_id, case_id)
            for step, action in zip(STEPS, ("verify_identity", "investigate", "look_up_policy"), strict=True):
                if step in done:
                    continue
                self._allow(case, agent_id, who, who.user_id, action)
                with self.db.tx():
                    ts = self.registry.tick()
                    finding = getattr(self, f"_{step}")(case, who)
                    self.registry.charge(agent, case_id, action, ts)
                    memory.remember(step, finding, ts)
                    self.record(case, step, step, agent_id, {**finding, "on_behalf_of": who.user_id}, ts)
                self.fault(step)
            if "refund_proposed" in done or "handed_over" in done:
                return self._result(case, replayed=True)
            rule = memory.recall("policy_checked")
            if not rule["eligible"] or "propose_refund" not in agent["actions"]:
                why = rule["clause"] if not rule["eligible"] else "agent_may_only_read"
                self.record(case, "handed_over", "with_a_person", agent_id, {"why": why, "on_behalf_of": who.user_id})
            else:
                self._allow(case, agent_id, who, who.user_id, "propose_refund")
                with self.db.tx():
                    ts = self.registry.tick()
                    self.registry.charge(agent, case_id, "propose_refund", ts)
                    self._propose(case, agent_id, who.user_id, agent_id, case["value_minor"], rule["clause"], ts)
            return self._result(case)

    def _identity_verified(self, case: dict[str, Any], who: Identity) -> dict[str, Any]:
        return {"delegator_role": who.role, "customer_id": case["customer_id"], "division_matches": True}

    def _investigated(self, case: dict[str, Any], who: Identity) -> dict[str, Any]:
        """Read-only. If the provider does not answer, the imported records are used, and that is written down."""
        key = self.key(case["case_id"])
        try:
            earlier = self.provider.look_up(case["tenant"], key)
            source, paid = "provider", earlier is not None
        except ProviderUnavailable:
            source, paid = "fallback: imported records", self.receipt(case["tenant"], key) is not None
        return {"records_read": case["evidence"]["records"], "read_from": source, "already_refunded": paid,
                "reason": case["reason"]}

    def _policy_checked(self, case: dict[str, Any], who: Identity) -> dict[str, Any]:
        version = self.registry.active_policy(case["tenant"])
        rule = look_up(version, case["reason"])
        if rule is None:
            return {"eligible": False, "clause": "no_clause", "text": "No clause covers this. A person decides."}
        return {k: rule[k] for k in ("eligible", "clause", "text")}

    def _propose(self, case: dict[str, Any], agent_id: str, on_behalf_of: str, by: str, amount_minor: int,
                 why: str, ts: str) -> None:
        prior = self.request(case)
        p = {"case_id": case["case_id"], "amount_minor": amount_minor, "currency": case["currency"],
             "account_ref": case["account_ref"]}
        version = prior["version"] + 1 if prior else 1
        with self.db.tx() as c:
            c.execute("INSERT INTO action_requests VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                      (case["tenant"], self.key(case["case_id"]), version, case["case_id"], agent_id, "issue_refund",
                       canonical(p), payload_hash(p), self.registry.active_policy(case["tenant"]), on_behalf_of, by,
                       ts))
            self.record(case, "refund_proposed", "awaiting_approval", by,
                        {"request_version": version, "amount_minor": amount_minor, "payload_hash": payload_hash(p),
                         "why": why, "on_behalf_of": on_behalf_of}, ts)

    def _result(self, case: dict[str, Any], replayed: bool = False) -> dict[str, Any]:
        req = self.request(case)
        last = self.events(case)[-1]
        return {"case_id": case["case_id"], "state": last["state"], "event_id": last["event_id"], "ts": last["ts"],
                "type": last["type"], "replayed": replayed,
                "action_key": req["action_key"] if req else None, "payload": req["payload"] if req else None,
                "payload_hash": req["payload_hash"] if req else None}

    # People decide ---------------------------------------------------------------------------------------------

    def _open_request(self, case: dict[str, Any], action_key: str) -> dict[str, Any]:
        req = self.request(case)
        if req is None:
            raise InvalidState("no refund has been proposed for this case")
        if action_key != req["action_key"]:
            raise ActionKeyConflict("that action key does not belong to this case")
        if self.state(case) in CLOSED:
            raise InvalidState(f"this case is already {self.state(case)}")
        return req

    def _independent(self, who: Identity, case: dict[str, Any], req: dict[str, Any]) -> None:
        """Nobody approves their own request, their own challenge, or a case they already declined."""
        declined_by = [a["approver"] for a in self.approvals(case) if a["outcome"] == "declined"]
        require_independent(who, req["on_behalf_of"], req["requested_by"], *case["blocked_approvers"], *declined_by)

    def _new_approval_id(self) -> str:
        """After a restore, receipts can name approvals that our own copy has lost. Those numbers are not used again."""
        named = [int(a[4:]) for r in self.db.rows("SELECT approvals FROM refund_receipts") for a in json.loads(r[0])]
        return make_id("APR", max([240000 + self.db.count("approvals"), *named]) + 1)

    def _decide(self, who: Identity, case: dict[str, Any], req: dict[str, Any], outcome: str, reason: str) -> None:
        version = self.registry.active_policy(case["tenant"])
        with self.db.tx() as c:
            ts = self.registry.tick()
            end = SimClock(ts).tick(policy(version)["approval_hours"] * 60)
            aid = self._new_approval_id()
            c.execute("INSERT INTO approvals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (aid, case["tenant"], case["case_id"], req["action_key"], req["action"], req["version"],
                       req["payload_hash"], version, who.user_id, who.role, outcome, reason, ts, end,
                       self.evidence_hash(case)))
            waiting = [r for r in self._roles(version, case, req["payload"]["amount_minor"])
                       if r not in self._current_approvals(case, req, ts)]
            state = "declined" if outcome == "declined" else "awaiting_approval" if waiting else "approved"
            self.record(case, f"refund_{outcome}", state, who.user_id,
                        {"approval_id": aid, "payload_hash": req["payload_hash"], "expires_at": end, "reason": reason,
                         "still_needs": waiting}, ts)

    def approve(self, who: Identity, case_id: str, action_key: str, payload_hash: str, reason: str,
                checked: bool = False, evidence_hash: str = "") -> dict[str, Any]:
        """The reviewer sends back the hash of the request and of the records they saw. If either changed meanwhile,
        the approval fails.

        `checked` is the reviewer's statement that they did the check this kind of case needs. The agent cannot do it:
        its evidence is one side of the ledger, and a payment settled in two parts looks the same as one never settled.
        """
        case = self.authorized(who, case_id, "reviewer", "risk_officer")
        with self.db.tx():  # read and write as one step, so a refund cannot start in between
            req = self._open_request(case, action_key)
            self._independent(who, case, req)
            if checked is not True:
                raise InvalidRequest(f"confirm the check first: {config()['checks'][case['reason']]}")
            if payload_hash != req["payload_hash"]:
                raise Refused(["stale_payload"], self.state(case))
            if evidence_hash != self.evidence_hash(case):
                raise Refused(["stale_evidence"], self.state(case))
            if self.by_hand(case):
                raise InvalidState("somebody is sending this refund by hand; it must be finished or given back first")
            needed = self._roles(self.registry.active_policy(case["tenant"]), case, req["payload"]["amount_minor"])
            if who.role not in needed:
                raise AccessError("this amount needs a reviewer, not a risk officer")
            if who.role in self._current_approvals(case, req, self.clock.now()):
                return self._result(case, replayed=True)
            self._decide(who, case, req, "approved", reason_text(reason))
            return self._result(case)

    def decline(self, who: Identity, case_id: str, action_key: str, reason: str) -> dict[str, Any]:
        case = self.authorized(who, case_id, "reviewer", "risk_officer")
        with self.db.tx():  # read and write as one step, so a refund cannot start in between
            req = self._open_request(case, action_key)
            self._independent(who, case, req)
            if self._in_flight(case):
                raise InvalidState("a refund may already have been sent; recover first, then decide")
            self._decide(who, case, req, "declined", reason_text(reason))
            return self._result(case)

    def appeal(self, who: Identity, case_id: str, reason: str) -> dict[str, Any]:
        """The customer disagrees with a decline. An analyst records it, and a different reviewer must decide."""
        case = self.authorized(who, case_id, "analyst")
        with self.db.tx():
            if self.state(case) != "declined":
                raise InvalidState("only a declined refund can be appealed")
            req = self.request(case)
            ts = self.registry.tick()
            self.record(case, "appealed", "awaiting_approval", who.user_id, {"reason": reason_text(reason)}, ts)
            self._propose(case, req["agent_id"], req["on_behalf_of"], who.user_id, req["payload"]["amount_minor"],
                          "appeal", self.registry.tick())
        return self._result(case)

    def revise(self, who: Identity, case_id: str, action_key: str, amount_minor: int, reason: str) -> dict[str, Any]:
        """An analyst changes the amount. Any approval given for the old amount stops counting at once."""
        case = self.authorized(who, case_id, "analyst")
        with self.db.tx():  # read and write as one step, so a refund cannot start in between
            req = self._open_request(case, action_key)
            if self._in_flight(case):
                raise InvalidState("a refund may already have been sent; recover first")
            if type(amount_minor) is not int or not 0 < amount_minor <= case["value_minor"]:
                raise InvalidRequest("amount_minor must be whole cents, above zero and no more than the payment")
            if amount_minor == req["payload"]["amount_minor"]:
                return self._result(case, replayed=True)
            text = reason_text(reason)
            with self.db.tx():
                self._propose(case, req["agent_id"], req["on_behalf_of"], who.user_id, amount_minor, text,
                              self.registry.tick())
            return self._result(case)

    # The refund ------------------------------------------------------------------------------------------------

    def _in_flight(self, case: dict[str, Any]) -> bool:
        """True if the provider may have been asked and we never recorded the answer."""
        last = self._last_send(case)
        return last is not None and last["type"] in STARTED

    def _last_send(self, case: dict[str, Any]) -> dict[str, Any] | None:
        return next((e for e in reversed(self.events(case)) if e["type"] in (*STARTED, *ENDED)), None)

    def by_hand(self, case: dict[str, Any]) -> str | None:
        """Who said they are sending this refund by hand, if nobody has recorded the end of it."""
        last = self._last_send(case)
        return last["actor"] if last and last["type"] == "hand_send_started" else None

    def writes_paused(self, tenant: str) -> bool:
        log = self.registry.history(tenant, types=("writes_paused", "writes_resumed"))
        return bool(log) and log[-1]["type"] == "writes_paused"

    def _pause(self, case: dict[str, Any], who: Identity) -> None:
        with self.db.tx():
            if not self.writes_paused(case["tenant"]):
                self.registry.log(case["tenant"], "writes_paused", who.user_id, {"because": "provider_unavailable",
                                                                                "first_case": case["case_id"]})
            self.record(case, "paused", "writes_paused", who.user_id, {"why": "provider_unavailable"})

    def execute(self, who: Identity, case_id: str, action_key: str, amount_minor: int, account_ref: str,
                currency: str = "USD") -> dict[str, Any]:
        """Send the approved refund. However often this is called, there is one receipt and one ledger row."""
        case = self.authorized(who, case_id, "analyst", "operator")
        if type(amount_minor) is not int or amount_minor <= 0 or not isinstance(account_ref, str) \
                or not isinstance(currency, str):
            raise InvalidRequest("amount_minor must be whole cents above zero, with account_ref and currency as text")
        if action_key != self.key(case_id):
            raise ActionKeyConflict("that action key does not belong to this case")
        asked = payload_hash({"case_id": case_id, "amount_minor": amount_minor, "currency": currency,
                              "account_ref": account_ref})
        with self.lease(case):
            done = self.receipt(case["tenant"], action_key)
            if done:
                if done["payload_hash"] != asked:
                    self._conflict(case, who, asked)
                return self._receipt_answer(done, replayed=True)
            req = self.request(case)
            if req is None:
                raise InvalidState("no refund has been proposed for this case")
            if req["payload_hash"] != asked:
                self._conflict(case, who, asked)
            if self.state(case) == "declined":
                raise InvalidState("this refund was declined")
            if holder := self.by_hand(case):
                raise InvalidState(f"{holder} is sending this refund by hand")
            if self._in_flight(case):
                found = self._ask_for_receipt(case, who)
                if found:
                    return self._receipt_answer(self.settle(case, found, "receipt_after_crash", who.user_id))
            if self.writes_paused(case["tenant"]):
                raise WritesPaused("Refunds are paused while the payment provider is down. This one will be picked up "
                                   "when it is back.")
            return self._receipt_answer(self._send(case, req, who))

    # A person sends it -------------------------------------------------------------------------------------------

    def take(self, who: Identity, case_id: str, action_key: str) -> dict[str, Any]:
        """"I will send this one." Recorded before the person goes to the provider's own screen, so nobody else sends
        it meanwhile. It needs the same current approval, but no agent, delegation or allowance."""
        case = self.authorized(who, case_id, "analyst", "operator")
        with self.lease(case):
            with self.db.tx():
                req = self._open_request(case, action_key)
                if self.by_hand(case) == who.user_id:
                    return self._result(case, replayed=True)
                if self._in_flight(case):
                    raise InvalidState("this refund may already have been sent; look at the case again")
                if self.writes_paused(case["tenant"]):
                    raise WritesPaused("Refunds are paused while the payment provider is down.")
                status = self.approval_status(case, req, self.registry.sync())
                if status == "current":
                    ts = self.registry.tick()
                    used = sorted(a["approval_id"] for a in self._current_approvals(case, req, ts).values())
                    self.record(case, "hand_send_started", "sending_by_hand", who.user_id,
                                {"payload_hash": req["payload_hash"], "amount_minor": req["payload"]["amount_minor"],
                                 "evidence_hash": self.evidence_hash(case), "approvals": used}, ts)
            if status != "current":
                self._refuse(case, req["agent_id"], who, req["on_behalf_of"], "send_by_hand",
                             ["needs_approval" if status == "none" else status])
            return self._result(case)

    def _held(self, who: Identity, case: dict[str, Any], action_key: str) -> dict[str, Any] | None:
        """The provider's receipt for a refund that this person is sending by hand, or None if it has none."""
        if action_key != self.key(case["case_id"]):
            raise ActionKeyConflict("that action key does not belong to this case")
        holder = self.by_hand(case)
        if holder is None:
            raise InvalidState("nobody is sending this refund by hand")
        if who.user_id != holder and who.role != "operator":
            raise AccessError("only the person who is sending it, or an operator, can do this")
        try:
            return self.provider.look_up(case["tenant"], action_key)
        except ProviderUnavailable as exc:
            raise WritesPaused("The provider is down, so its receipt cannot be checked yet. Nothing was "
                               "recorded.") from exc

    def confirm(self, who: Identity, case_id: str, action_key: str) -> dict[str, Any]:
        """"I have sent it." The provider's receipt decides, not the person's word. A different amount is recorded as it
        was paid, and the stop condition then suspends the agent until somebody has looked."""
        case = self.authorized(who, case_id, "analyst", "operator")
        with self.lease(case):
            done = self.receipt(case["tenant"], action_key)
            if done:
                return self._receipt_answer(done, replayed=True)
            found = self._held(who, case, action_key)
            if found is None:
                raise InvalidState("the provider has no receipt for this refund yet")
            return self._receipt_answer(self.settle(case, found, "sent_by_hand", who.user_id))

    def give_back(self, who: Identity, case_id: str, action_key: str, reason: str) -> dict[str, Any]:
        """"I did not send it." Checked with the provider first: if there is a receipt, the refund is recorded."""
        case = self.authorized(who, case_id, "analyst", "operator")
        with self.lease(case), self.db.tx():
            found = self._held(who, case, action_key)
            if found:
                return self._receipt_answer(self.settle(case, found, "sent_by_hand", who.user_id))
            self.record(case, "hand_send_given_back", "approved", who.user_id, {"reason": reason_text(reason)})
            return self._result(case)

    def _conflict(self, case: dict[str, Any], who: Identity, asked: str) -> None:
        self.registry.log(case["tenant"], "conflict_refused", who.user_id, {"case_id": case["case_id"],
                                                                           "payload_hash": asked})
        raise ActionKeyConflict("this action key belongs to a refund with a different amount or account")

    def _ask_for_receipt(self, case: dict[str, Any], who: Identity) -> dict[str, Any] | None:
        try:
            with self.db.tx():  # no other worker can pay between the question and the answer we write down
                found = self.provider.look_up(case["tenant"], self.key(case["case_id"]))
                if found is None:
                    self.record(case, "receipt_not_found", "approved", who.user_id, {"why": "safe_to_send_again"})
        except ProviderUnavailable as exc:
            self._pause(case, who)
            raise WritesPaused("The provider is down and this refund may already have gone out. Nothing is sent again "
                               "until its receipt can be checked.") from exc
        return found

    def _still_sendable(self, case: dict[str, Any], req: dict[str, Any]) -> None:
        """What another worker may have changed since this one read the case."""
        latest, state = self.request(case), self.state(case)
        if latest is None or (latest["version"], latest["payload_hash"]) != (req["version"], req["payload_hash"]):
            raise InvalidState("the refund was changed while it was being sent; look at the case again")
        if state in CLOSED or self._in_flight(case):
            raise InvalidState(f"another worker moved this case to {state.replace('_', ' ')}; look at it again")

    def _send(self, case: dict[str, Any], req: dict[str, Any], who: Identity) -> dict[str, Any]:
        """Start, then pay. Each half checks everything again under the database's write lock, so no worker can pay on
        an approval that has ended, was replaced or was followed by a decline."""
        agent, person, action = req["agent_id"], req["on_behalf_of"], "issue_refund"
        with self.db.tx():
            self._still_sendable(case, req)
            found = problems(self.facts(case, agent, person, action, req, minutes=1))
            if not found:
                ts = self.registry.tick()
                self.registry.charge(self.registry.agent(agent), case["case_id"], action, ts)
                used = sorted(a["approval_id"] for a in self._current_approvals(case, req, ts).values())
                started = self.record(case, "refund_started", "refund_started", agent,
                                      {"payload_hash": req["payload_hash"], "evidence_hash": self.evidence_hash(case),
                                       "amount_minor": req["payload"]["amount_minor"], "approvals": used,
                                       "daily_limit_minor": self.registry.agent(agent)["daily_refund_limit_minor"],
                                       "sent_by": who.user_id, "on_behalf_of": person}, ts)["event_id"]
        if found:
            self._refuse(case, agent, who, person, action, found)
        self.fault("before_provider")
        receipt = None
        try:
            with self.db.tx():
                if self.events(case)[-1]["event_id"] != started:
                    raise InvalidState("another worker took this case over; look at it again")
                # The step is already charged, so the allowance is not asked a second time.
                found = [p for p in problems(self.facts(case, agent, person, action, req)) if p != "over_allowance"]
                if not found:
                    receipt = self.provider.refund(
                        tenant=case["tenant"], action_key=req["action_key"], case_id=case["case_id"],
                        payload=req["payload"], payload_hash=req["payload_hash"], approvals=used,
                        policy_version=self.registry.active_policy(case["tenant"]), ts=self.clock.now())
        except ProviderUnavailable as exc:
            self._pause(case, who)
            raise WritesPaused("The payment provider did not answer. The refund waits; nothing is lost.") from exc
        if receipt is None:
            self._refuse(case, agent, who, person, action, found)
        self.fault("after_provider")
        return self.settle(case, receipt, "execution", agent)

    def settle(self, case: dict[str, Any], r: dict[str, Any], source: str, actor: str) -> dict[str, Any]:
        """The receipt, its ledger row and the event commit together or not at all. Settling twice changes nothing."""
        with self.db.tx() as c:
            have = self.receipt(r["tenant"], r["action_key"])
            if have:
                return have
            ts = self.registry.tick()
            try:
                c.execute("INSERT INTO refund_receipts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          (r["receipt_id"], r["tenant"], r["action_key"], r["case_id"], r["amount_minor"],
                           r["currency"], r["account_ref"], r["payload_hash"], canonical(r["approvals"]),
                           r["policy_version"], r["executed_at"]))
                c.execute("INSERT INTO refund_ledger VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (make_id("LGR", 240001 + self.db.count("refund_ledger")), r["tenant"], r["action_key"],
                           r["case_id"], -r["amount_minor"], r["currency"], r["payload_hash"], r["receipt_id"],
                           source, ts))
            except sqlite3.IntegrityError as exc:
                raise ActionKeyConflict("this case already has a refund in the ledger") from exc
            self.record(case, "refund_settled", "settled", actor, {"receipt_id": r["receipt_id"], "source": source,
                                                                   "amount_minor": r["amount_minor"]}, ts)
            self._daily_alert(case["tenant"], self.request(case)["agent_id"], r["executed_at"][:10], ts)
        self.check_stop_conditions(case["tenant"])
        return self.receipt(r["tenant"], r["action_key"])

    @staticmethod
    def _receipt_answer(r: dict[str, Any], replayed: bool = False) -> dict[str, Any]:
        return {**r, "state": "settled", "replayed": replayed}

    # Stop conditions -------------------------------------------------------------------------------------------

    def stop_conditions(self, tenant: str) -> dict[str, list[str]]:
        """The three things that must never happen, looked for in what was actually recorded, not in what the code
        intended. The provider's own receipts are used for duplicates, because our ledger cannot hold one. While the
        provider is down, duplicates cannot be looked for: `Provider.available` says so, and the queue shows it. The
        third looks at what the agent wrote down as read, not at requests from people, which are refused."""
        paid: dict[str, list[str]] = {}
        try:
            for r in self.provider.receipts(tenant):
                if payments.known(self.db, r):  # approved and booked by another stage, for example a correction
                    continue
                paid.setdefault(r["case_id"], []).append(r["receipt_id"])
        except ProviderUnavailable:
            paid = {}
        known = {r["approval_id"] for r in self.db.rows("SELECT approval_id FROM approvals")}
        unapproved = []
        for r in self.db.rows("SELECT r.*, d.value_minor FROM refund_receipts r JOIN dispute_cases d ON d.case_id = "
                              "r.case_id WHERE r.tenant = ? ORDER BY r.receipt_id", (tenant,)):
            sent = self.db.one(  # a restore can lose this event, but never the receipt
                f"SELECT json_extract(payload, '$.evidence_hash') AS seen FROM agent_events WHERE tenant = ? "
                f"AND case_id = ? AND type IN {STARTED} ORDER BY rowid DESC LIMIT 1", (tenant, r["case_id"]))
            ok = {a["role"] for a in map(dict, self.db.rows(
                "SELECT * FROM approvals WHERE tenant = ? AND action_key = ? AND payload_hash = ? "
                "AND policy_version = ? AND outcome = 'approved' AND ts <= ? AND expires_at > ?",
                (tenant, r["action_key"], r["payload_hash"], r["policy_version"], r["executed_at"], r["executed_at"])))
                  if sent is None or a["evidence_hash"] == sent["seen"]}
            lost = set(json.loads(r["approvals"])) - known  # after a restore: listed for a person, see s24_recovery
            if not lost and set(self._roles(r["policy_version"], dict(r), r["amount_minor"])) - ok:
                unapproved.append(r["receipt_id"])
        crossed = [r["event_id"] for r in self.db.rows(
            "SELECT e.event_id FROM agent_events e JOIN agents a ON a.agent_id = e.actor WHERE a.tenant != e.tenant "
            "AND (a.tenant = ? OR e.tenant = ?)", (tenant, tenant))]
        crossed += [r["event_id"] for r in self.db.rows(  # a record the agent says it read, from another division
            "SELECT DISTINCT e.event_id FROM agent_events e, json_each(e.payload, '$.records_read') x "
            "JOIN feed_records f ON f.record_id = x.value WHERE e.tenant = ? AND f.tenant != e.tenant", (tenant,))]
        return {"duplicate_effects": [i for ids in paid.values() if len(ids) > 1 for i in ids],
                "without_current_approval": unapproved, "cross_tenant_reads": crossed}

    def check_stop_conditions(self, tenant: str) -> bool:
        hit = {k: v for k, v in self.stop_conditions(tenant).items() if v}
        if hit:
            for a in self.registry.agents(tenant):
                self.registry.suspend_automatically(a["agent_id"], f"stop condition: {', '.join(sorted(hit))}")
        return bool(hit)
