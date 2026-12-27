"""Correcting a refund that was already paid.

The rule: the first entry is never touched. A reversal cancels it, a corrected entry replaces it, and only the
difference is paid. That payment is new money, so it needs its own approval and has its own action key.

1. The customer appeals. 2. A reviewer who took no part sets the right amount. 3. Another person approves paying the
exact difference. 4. A person sends it. The receipt is looked for first, so a repeat or a crash cannot pay twice.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from meridian.core import payments
from meridian.core.approvals import Identity, SeparationViolation, require_independent
from meridian.core.clock import SimClock
from meridian.core.events import ActionKeyConflict
from meridian.core.ids import make_id, payload_hash
from meridian.stages.s23_cases import InvalidRequest, InvalidState, redact
from meridian.stages.s24_desk import WritesPaused
from meridian.stages.s24_provider import Provider, ProviderUnavailable
from meridian.stages.s28_config import config
from meridian.stages.s28_inputs import first_path, involved
from meridian.stages.s28_store import StaleData, Store

READERS = ("customer", "analyst", "reviewer", "operator", "risk_officer", "service", "product")
APPROVERS = ("reviewer", "risk_officer")


def text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not 5 <= len(value.strip()) <= 500:
        raise InvalidRequest(f"{name} must be 5 to 500 characters")
    return redact(value.strip())  # before anything is stored or logged


def whole(value: Any, name: str) -> int:
    if type(value) is not int or value <= 0:
        raise InvalidRequest(f"{name} must be a whole number of cents above zero")
    return value


class Corrections:
    def __init__(self, store: Store, provider: Provider, upstream: Callable[[], dict[str, Any]],
                 fault: Callable[[str], None] | None = None):
        self.s, self.provider, self.upstream = store, provider, upstream
        self.fault = fault or (lambda point: None)
        payments.ensure(store.db)

    # Reading ----------------------------------------------------------------------------------------------------

    def bring_in(self, case_id: str) -> dict[str, Any]:
        """Open a case from the published records of Stages 23 and 24."""
        p = first_path(self.upstream(), case_id)
        self.s.open(case_id, p["case"]["tenant"], "payment", {"source": "exports of Stages 23 and 24"},
                    p["case"]["customer_id"])
        return self.s.snapshot(case_id, p, "svc-operations")

    def refresh(self, who: Identity, case_id: str) -> dict[str, Any]:
        """Read the records again. If they changed after a ruling, the reviewer has to look again."""
        case = self.s.case(who, case_id, "payment", "analyst", "reviewer", "operator", "risk_officer")
        return self.s.reread(case, who, first_path(self.upstream(), case_id))

    def entries(self, case: dict[str, Any]) -> list[dict[str, Any]]:
        """The first refund as Stage 24 posted it, then every correction. Oldest first."""
        r = self.s.latest(case["case_id"])["body"]["receipt"]
        first = {"entry_id": r["ledger_entry_id"], "kind": "first_refund", "amount_minor": r["ledger_amount_minor"],
                 "refers_to": None, "receipt_id": r["receipt_id"], "action_key": r["action_key"], "round": 0,
                 "paid_minor": r["amount_minor"], "posted_at": r["posted_at"], "stage": 24}
        return [first] + [{**dict(x), "stage": 28} for x in self.s.db.rows(
            "SELECT * FROM s28_corrections WHERE case_id = ? ORDER BY round, kind DESC", (case["case_id"],))]

    def balance(self, case: dict[str, Any]) -> dict[str, int]:
        """Added up from the rows every time. What we booked must equal what the receipts say was paid."""
        rows = self.entries(case)
        booked = sum(e["amount_minor"] for e in rows)
        paid = sum({e["action_key"]: e["paid_minor"] for e in rows}.values())  # one payment per key
        return {"booked_minor": booked, "paid_minor": paid, "difference_minor": booked + paid}

    def _round(self, case: dict[str, Any]) -> list[dict[str, Any]]:
        """The events since the last appeal was opened."""
        log = self.s.history(case)
        start = max((i for i, e in enumerate(log) if e["type"] == "appeal_opened"), default=len(log))
        return log[start:]

    def _last(self, case: dict[str, Any], type_: str) -> dict[str, Any] | None:
        return next((e for e in reversed(self._round(case)) if e["type"] == type_), None)

    def key(self, case: dict[str, Any]) -> str:
        n = sum(e["type"] == "correction_posted" for e in self.s.history(case))
        return f"correction:{case['case_id']}:{n + (self.s.state(case) != 'corrected')}"

    def payment(self, case: dict[str, Any]) -> dict[str, Any] | None:
        """Exactly what would be paid now: the difference, and nothing else."""
        ruling = self._last(case, "correction_ruled")
        if ruling is None:
            return None
        r = self.s.latest(case["case_id"])["body"]["receipt"]
        p = {"case_id": case["case_id"], "account_ref": r["account_ref"], "currency": "USD",
             "amount_minor": ruling["payload"]["corrected_minor"] - ruling["payload"]["before_minor"]}
        return {**p, "payload_hash": payload_hash(p), "action_key": ruling["payload"]["correction_key"]}

    def needed_roles(self, case: dict[str, Any]) -> tuple[str, ...]:
        """The whole refund counts, not the difference, so a small correction of a large refund has two approvers."""
        ruling = self._last(case, "correction_ruled")
        large = ruling and ruling["payload"]["corrected_minor"] >= config()["payments"]["second_approver_from_minor"]
        return APPROVERS if large else ()

    def approvals(self, case: dict[str, Any], now: str) -> list[dict[str, Any]]:
        """Only those for this exact payment, on the records as they are now, that have not run out."""
        p, seen = self.payment(case), self.s.latest(case["case_id"])["source_hash"]
        return [e for e in self._round(case) if e["type"] == "payment_approved" and p
                and e["payload"]["payload_hash"] == p["payload_hash"] and e["payload"]["source_hash"] == seen
                and now < e["payload"]["expires_at"]]

    def approved(self, case: dict[str, Any], now: str) -> bool:
        have = self.approvals(case, now)
        need = self.needed_roles(case)
        return set(need) <= {e["payload"]["role"] for e in have} if need else bool(have)

    def view(self, who: Identity, case_id: str) -> dict[str, Any]:
        case = self.s.case(who, case_id, "payment", *READERS)
        snap, now = self.s.latest(case_id), self.s.now()
        out = {"case_id": case_id, "tenant": case["tenant"], "state": self.s.state(case),
               "balance": self.balance(case), "entries": self.entries(case)}
        if who.role == "customer":  # their own case and its result, without the names of our staff
            ruling = self._last(case, "correction_ruled") or self._last(case, "appeal_upheld")
            return {**out, "answer": ruling["payload"]["reason"] if ruling else None}
        return {**out, "path": snap["body"], "events": self.s.history(case), "payment": self.payment(case),
                "approvals": [e["event_id"] for e in self.approvals(case, now)],
                "needs_roles": list(self.needed_roles(case)), "involved": sorted(self.took_part(case)),
                "data": self.s.reading(case_id)}

    # Steps ------------------------------------------------------------------------------------------------------

    def took_part(self, case: dict[str, Any]) -> set[str]:
        """Everyone from the earlier stages, and everyone who decided anything here."""
        return involved(self.s.latest(case["case_id"])["body"]) | {
            e["actor"] for e in self.s.history(case) if e["type"] != "data_refreshed"}

    def appeal(self, who: Identity, case_id: str, action_key: str, claim: str, claimed_minor: int,
               reason: str) -> dict[str, Any]:
        case = self.s.case(who, case_id, "payment", "customer")
        limits = config()["payments"]
        if claim not in limits["claims"]:
            raise InvalidRequest(f"claim must be one of {', '.join(limits['claims'])}")
        if whole(claimed_minor, "claimed_minor") > limits["max_claim_minor"]:
            raise InvalidRequest("a claim this large needs a new dispute, not an appeal")
        payload = {"claim": claim, "claimed_minor": claimed_minor, "reason": text(reason, "reason")}
        with self.s.db.tx():
            if again := self.s.replay(case, who, action_key, "appeal_opened", payload):
                return {**self.view(who, case_id), "event": again, "replayed": True}
            if self.s.state(case) not in ("open", "corrected", "upheld"):
                raise InvalidState("your earlier appeal is still being worked on")
            if any(e["type"] == "appeal_opened" and e["payload"]["claim"] == claim for e in self.s.history(case)):
                raise InvalidState("this claim has already been decided")
            event = self.s.emit(case, who.user_id, action_key, "appeal_opened", "appealed", payload)
        return {**self.view(who, case_id), "event": event, "replayed": False}

    def review(self, who: Identity, case_id: str, action_key: str, outcome: str, reason: str,
               corrected_minor: int | None = None) -> dict[str, Any]:
        """The reviewer decides what is right. This does not pay anything."""
        case = self.s.case(who, case_id, "payment", "reviewer")
        if outcome not in ("uphold", "correct"):
            raise InvalidRequest("outcome must be uphold or correct")
        payload: dict[str, Any] = {"reason": text(reason, "reason")}
        type_, state = ("appeal_upheld", "upheld") if outcome == "uphold" else ("correction_ruled", "ruled")
        with self.s.db.tx():
            if outcome == "correct":
                done = next((e for e in self.s.history(case) if e["action_key"] == action_key), None)
                payload |= {"corrected_minor": whole(corrected_minor, "corrected_minor")} | (
                    {k: done["payload"].get(k) for k in ("before_minor", "correction_key", "source_hash")} if done else
                    {"before_minor": -self.balance(case)["booked_minor"], "correction_key": self.key(case),
                     "source_hash": self.s.latest(case_id)["source_hash"]})
            if again := self.s.replay(case, who, action_key, type_, payload):
                return {**self.view(who, case_id), "event": again, "replayed": True}
            before = self._last(case, "correction_ruled")
            again_needed = self._outdated(case, before) and not self._receipt_exists(case)
            if self.s.state(case) != "appealed" and not again_needed:
                raise InvalidState("there is no open appeal to review")
            # The reviewer who ruled may look again when the records changed. Nobody else who took part may.
            require_independent(who, *(self.took_part(case) - ({before["actor"]} if again_needed else set())))
            self.s.fresh(case_id)
            if outcome == "correct":
                claimed = self._last(case, "appeal_opened")["payload"]["claimed_minor"]
                more = payload["corrected_minor"] - payload["before_minor"]
                if more <= 0:
                    raise InvalidRequest("the corrected refund must be larger. Taking money back from a customer is "
                                         "not built, so give such a case to a person")
                if more > claimed:
                    raise InvalidRequest("the correction is larger than the customer's claim")
            event = self.s.emit(case, who.user_id, action_key, type_, state, payload)
        return {**self.view(who, case_id), "event": event, "replayed": False}

    def approve_payment(self, who: Identity, case_id: str, action_key: str, payload_hash: str) -> dict[str, Any]:
        """A separate yes for the money. It covers one exact amount and account, and it runs out."""
        case = self.s.case(who, case_id, "payment", *APPROVERS)
        with self.s.db.tx():
            done = next((e for e in self.s.history(case) if e["action_key"] == action_key), None)
            if done:
                if (done["actor"], done["type"], done["payload"].get("payload_hash")) != (
                        who.user_id, "payment_approved", payload_hash):
                    raise ActionKeyConflict("this action key was already used for a different request")
                return {**self.view(who, case_id), "event": done, "replayed": True}
            if self.s.state(case) not in ("ruled", "payment_approved", "payment_started") or self._receipt_exists(case):
                raise InvalidState("there is no payment waiting for approval")
            snap, p = self.s.fresh(case_id), self.payment(case)
            ruling = self._last(case, "correction_ruled")
            if self._outdated(case, ruling):
                raise StaleData("The records changed after the ruling. The reviewer must look again.")
            if payload_hash != p["payload_hash"]:
                raise InvalidState("the payment is not the one you were shown")
            mine = {e["actor"] for e in self._round(case) if e["type"] == "payment_approved"}
            current = {e["actor"] for e in self.approvals(case, self.s.now())}
            require_independent(who, *(self.took_part(case) - (mine - current)))  # one that ran out can be renewed
            need = self.needed_roles(case)
            if need and who.role in {e["payload"]["role"] for e in self.approvals(case, self.s.now())}:
                raise SeparationViolation("this role has already approved; the other role must approve too")
            body = {"payload_hash": payload_hash, "role": who.role, "difference_minor": p["amount_minor"],
                    "source_hash": snap["source_hash"],
                    "expires_at": SimClock(self.s.now()).tick(config()["payments"]["approval_hours"] * 60)}
            event = self.s.emit(case, who.user_id, action_key, "payment_approved", "payment_approved", body)
        return {**self.view(who, case_id), "event": event, "replayed": False}

    def pay(self, who: Identity, case_id: str, action_key: str, amount_minor: int) -> dict[str, Any]:
        """A person sends the difference. Everything is checked again under the write lock, next to the payment."""
        case = self.s.case(who, case_id, "payment", "operator", "analyst")
        with self.s.db.tx():
            done = next((e for e in self.s.history(case) if e["type"] == "correction_posted"
                         and e["payload"]["correction_key"] == action_key), None)
            if done:
                if done["payload"]["paid_minor"] != amount_minor:
                    raise ActionKeyConflict("this key has already paid a different amount")
                return {**self.view(who, case_id), "event": done, "replayed": True}
            p = self._checked(case, action_key, amount_minor)
            if self.s.state(case) == "payment_approved":
                self.s.emit(case, who.user_id, f"start:{action_key}:{p['payload_hash'][:8]}",
                            "payment_started", "payment_started",
                            {"payload_hash": p["payload_hash"], "correction_key": action_key})
            for a in self.approvals(case, self.s.now()):
                payments.allow(self.s.db, tenant=case["tenant"], action_key=action_key, case_id=case_id, stage=28,
                               payload_hash=p["payload_hash"], amount_minor=p["amount_minor"],
                               approved_by=a["actor"], ts=self.s.now())
        self.fault("after_intent")
        with self.s.db.tx():  # the intent is safe on disk; from here a crash can be recovered
            if self.s.state(case) == "corrected":  # another worker finished in between
                return {**self.pay(who, case_id, action_key, amount_minor), "replayed": True}
            try:
                receipt, source = self.provider.look_up(case["tenant"], action_key), "receipt_after_crash"
                if receipt is None:
                    p, source = self._checked(case, action_key, amount_minor), "execution"
                    receipt = self.provider.refund(
                        tenant=case["tenant"], action_key=action_key, case_id=case_id,
                        payload={k: p[k] for k in ("case_id", "account_ref", "currency", "amount_minor")},
                        payload_hash=p["payload_hash"], ts=self.s.tick(),
                        approvals=[e["event_id"] for e in self.approvals(case, self.s.now())],
                        policy_version=config()["policy_version"])
            except ProviderUnavailable as exc:
                raise WritesPaused("The provider does not answer. Nothing was booked. Try again later: a repeat is "
                                   "safe.") from exc
            self.fault("after_provider")
            if receipt["payload_hash"] != p["payload_hash"]:
                raise ActionKeyConflict("the provider's receipt is for a different payment; give this to a person")
            event = self._post(case, who, receipt, source)
        return {**self.view(who, case_id), "event": event, "replayed": False}

    def _checked(self, case: dict[str, Any], action_key: str, amount_minor: int) -> dict[str, Any]:
        state, p = self.s.state(case), self.payment(case)
        if state not in ("payment_approved", "payment_started") or p is None:
            raise InvalidState("no approved payment is waiting")
        if (action_key, amount_minor) != (p["action_key"], p["amount_minor"]):
            raise ActionKeyConflict("the key or the amount is not the approved one")
        started = self._receipt_exists(case)
        if not started:
            self.s.fresh(case["case_id"])
            if not self.approved(case, self.s.now()):
                raise InvalidState("the approval is missing, has run out, or was given before the records changed")
        return p

    def _outdated(self, case: dict[str, Any], ruling: dict[str, Any] | None) -> bool:
        """The records behind the case are not the ones the reviewer ruled on."""
        return (ruling is not None and self.s.state(case) != "corrected"
                and ruling["payload"]["source_hash"] != self.s.latest(case["case_id"])["source_hash"])

    def _receipt_exists(self, case: dict[str, Any]) -> bool:
        """Only after an intent can the provider have paid. If it does not answer, nobody may assume it did not."""
        if self.s.state(case) != "payment_started":
            return False
        try:
            return self.provider.look_up(case["tenant"], self.payment(case)["action_key"]) is not None
        except ProviderUnavailable as exc:
            raise WritesPaused("The provider does not answer, so it is not known whether this was paid.") from exc

    def _post(self, case: dict[str, Any], who: Identity, receipt: dict[str, Any], source: str) -> dict[str, Any]:
        ruling, before = self._last(case, "correction_ruled")["payload"], self.entries(case)[-1]
        now, n = self.s.tick(), int(receipt["action_key"].rsplit(":", 1)[1])
        ids = []
        for kind, amount in (("reversal", ruling["before_minor"]), ("corrected", -ruling["corrected_minor"])):
            entry = make_id("COR", 280001 + self.s.db.count("s28_corrections"))
            self.s.db.conn.execute(f"INSERT INTO s28_corrections VALUES ({','.join('?' * 14)})", (
                entry, case["tenant"], case["case_id"], n, kind, amount, receipt["currency"], before["entry_id"],
                receipt["action_key"], receipt["receipt_id"], receipt["amount_minor"], receipt["executed_at"], source,
                now))
            ids.append(entry)
        b = self.balance(case)
        if b["difference_minor"]:
            raise RuntimeError("the books and the receipts do not agree, so nothing was saved")
        return self.s.emit(case, who.user_id, f"posted:{receipt['action_key']}", "correction_posted", "corrected", {
            "receipt_id": receipt["receipt_id"], "entries": ids, "balance_minor": b["booked_minor"],
            "correction_key": receipt["action_key"], "paid_minor": receipt["amount_minor"], "source": source})
