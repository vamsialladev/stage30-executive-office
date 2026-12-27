"""Drills: the acceptance checks and every failure the runbook covers, run for real in throwaway databases.

Each drill returns what it saw as a list of checks. Nothing here decides what should have happened by looking at the
result: the expected value is written next to the observed one.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from meridian.core.approvals import TenantViolation
from meridian.core.events import ActionKeyConflict
from meridian.stages import s24_inputs, s24_store
from meridian.stages.s23_cases import InvalidState
from meridian.stages.s23_config import identify
from meridian.stages.s24_config import DISPUTE_AGENT, NEXT_POLICY
from meridian.stages.s24_desk import Desk, Refused, SimulatedCrash, WritesPaused
from meridian.stages.s24_pipeline import (
    approve,
    close,
    key_at_provider,
    open_desk,
    people,
    refundable,
    sandbox,
    send,
    set_up,
)
from meridian.stages.s24_recovery import reconcile, recover

LABEL = "synthetic · measured"


def answer(fn: Callable[[], Any]) -> str:
    """The name of the refusal, or 'done'."""
    try:
        fn()
    except (Refused, WritesPaused, ActionKeyConflict, TenantViolation, InvalidState) as exc:
        return type(exc).__name__
    return "done"


def codes(fn: Callable[[], Any]) -> list[str]:
    try:
        fn()
    except Refused as exc:
        return exc.codes
    return []


def crash_after_payment(desk: Desk, case_id: str, who: Any) -> Desk:
    """The provider pays, then our worker dies before it writes that down. Returns the worker that starts next."""
    def die(point: str) -> None:
        if point == "after_provider":
            raise SimulatedCrash(point)

    desk.fault = die
    try:
        send(desk, case_id, who)
    except SimulatedCrash:
        return Desk(desk.db, desk.provider, worker="worker-2")
    raise AssertionError("the crash did not happen")


def bank_record(desk: Desk, case_id: str, feed: str, amount_minor: int, record_id: str | None = None,
                payee: str = "Northgate Supplies") -> str:
    """One bank record for this case: feed A is the payment, feed B a settlement. A throwaway desk has none."""
    case = desk._case(case_id)
    rid = record_id or f"{feed}-{900000 + desk.db.count('feed_records')}"
    with desk.db.tx() as c:
        c.execute("INSERT INTO feed_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (rid, case["tenant"], feed, case["customer_id"], "{}", amount_minor, 0, case["currency"],
                   "2027-01-03", "", payee, desk.clock.now()))
    return rid


def rows(desk: Desk, case_id: str) -> int:
    return desk.db.one("SELECT COUNT(*) AS n FROM refund_ledger WHERE case_id = ?", (case_id,))["n"]


def clean(desk: Desk) -> bool:
    r = reconcile(desk, identify("u-operator-1"))
    return not (r["missing_from_ledger"] or r["missing_receipt"] or r["different_amount"])


class Checks(list):
    def add(self, what: str, expected: Any, observed: Any) -> None:
        self.append({"check": what, "expected": expected, "observed": observed, "passed": expected == observed})


# Acceptance ------------------------------------------------------------------------------------------------------


def a1_one_refund(ck: Checks) -> None:
    """Block without approval, approve once, replay, and refuse a conflicting payload."""
    p = people()
    with sandbox() as desk:
        c = refundable(desk, 1)[0]
        desk.start(p["a1"], c)
        ck.add("refund with no approval", ["needs_approval"], codes(lambda: send(desk, c, p["a1"])))
        ck.add("provider calls before approval", 0, desk.provider.refund_calls)
        ck.add("ledger rows before approval", 0, rows(desk, c))
        approve(desk, c, p["r1"])
        first = send(desk, c, p["a1"])
        with ThreadPoolExecutor(2) as pool:
            again = list(pool.map(lambda _: replay(desk, c, p["a1"]), range(6)))
        ck.add("receipts seen across six replays, two at a time", [first["receipt_id"]], sorted(set(again)))
        ck.add("ledger rows after the replays", 1, rows(desk, c))
        ck.add("provider receipts after the replays", 1, len(desk.provider.receipts("t-fins")))
        ck.add("provider calls in all", 1, desk.provider.refund_calls)
        amount = first["amount_minor"]
        ck.add("same key, other amount", "ActionKeyConflict",
               answer(lambda: send(desk, c, p["a1"], amount_minor=amount - 1)))
        ck.add("same key, other account", "ActionKeyConflict",
               answer(lambda: send(desk, c, p["a1"], account_ref="ACCT-999999")))
        ck.add("ledger rows after the conflicts", 1, rows(desk, c))


def replay(desk: Desk, case_id: str, who: Any) -> str:
    """A replay that meets another worker on the same case tries again, as a real queue would."""
    for _ in range(1000):
        try:
            return send(desk, case_id, who)["receipt_id"]
        except InvalidState:
            continue
    raise AssertionError("the case never became free")


def a2_authority_at_execution(ck: Checks) -> None:
    """Expire the delegation after approval, try another division, and run out of allowance."""
    p = people()
    with sandbox() as desk:
        c = refundable(desk, 1)[0]
        desk.registry.delegate(p["a2"], DISPUTE_AGENT, 2)
        desk.start(p["a2"], c)
        approve(desk, c, p["r1"])
        desk.clock.tick(3 * 60)
        ck.add("refund after the delegation ended", ["delegation_expired"], codes(lambda: send(desk, c, p["a2"])))
        ck.add("provider calls", 0, desk.provider.refund_calls)
        ck.add("ledger rows", 0, rows(desk, c))
        ck.add("the case says why", ["delegation_expired"], desk.view(p["a1"], c)["events"][-1]["payload"]["codes"])
        before = desk.db.count("agent_events")
        ck.add("another division sends the refund", "TenantViolation",
               answer(lambda: desk.execute(p["h1"], c, desk.key(c), 1, "ACCT-000001")))
        ck.add("another division reads the case", "TenantViolation", answer(lambda: desk.view(p["h1"], c)))
        ck.add("events written by the other division", 0, desk.db.count("agent_events") - before)
    with sandbox(allowance_minor=34) as desk:
        c = refundable(desk, 1)[0]
        desk.start(p["a1"], c)
        approve(desk, c, p["r1"])
        ck.add("refund with the allowance used up", ["over_allowance"], codes(lambda: send(desk, c, p["a1"])))
        ck.add("provider calls with the allowance used up", 0, desk.provider.refund_calls)


def outage(changed: dict[str, Any]) -> dict[str, Any]:
    """Three approved refunds: one crashes after payment, one is caught by the outage, one approval gets too old."""
    p = people()
    with sandbox() as desk:
        old, crashed, waiting, unread = refundable(desk, 4)
        for c in (old, crashed, waiting):
            desk.start(p["a1"], c)
        approve(desk, old, p["r1"])
        desk.clock.tick(changed["hours_since_first_approval"] * 60)
        for c in (crashed, waiting):
            approve(desk, c, p["r1"])
        if changed["crash_after_provider_paid"]:
            desk = crash_after_payment(desk, crashed, p["op"])
        desk.provider.switch(False)
        during = answer(lambda: send(desk, waiting, p["op"]))
        desk.start(p["a1"], unread)
        read = next(e for e in desk.view(p["a1"], unread)["events"] if e["type"] == "investigated")
        desk.clock.tick(changed["outage_hours"] * 60)
        desk.provider.switch(True)
        got = recover(desk, p["op"])
        return {"refund_during_outage": during, "read_during_outage": read["payload"]["read_from"],
                "recovered_from_receipt": len(got["recovered_from_receipt"]), "sent_again": len(got["sent_again"]),
                "manual_exceptions": len(got["manual_exceptions"]),
                "exception_codes": sorted({x for e in got["manual_exceptions"] for x in e["codes"]}),
                "duplicate_effects": got["duplicate_effects"], "ledger_equals_receipts": clean(desk),
                "detail": {"steps": got["steps"], "unresolved": got["unresolved"],
                           "manual_exceptions": got["manual_exceptions"]}}


def a3_outage(ck: Checks) -> None:
    """A 24-hour outage with a crash after the provider paid."""
    seen = outage({"outage_hours": 24, "crash_after_provider_paid": True, "hours_since_first_approval": 14})
    ck.add("refund asked for during the outage", "WritesPaused", seen["refund_during_outage"])
    ck.add("the crashed refund is recorded from its receipt", 1, seen["recovered_from_receipt"])
    ck.add("the waiting refund is sent once", 1, seen["sent_again"])
    ck.add("manual exceptions listed", ["approval_expired"], seen["exception_codes"])
    ck.add("unresolved cases listed", ["awaiting_approval"], sorted({u["state"] for u in seen["detail"]["unresolved"]}))
    ck.add("duplicate effects", 0, seen["duplicate_effects"])
    ck.add("ledger equals the provider's receipts", True, seen["ledger_equals_receipts"])


# Failure and recovery ----------------------------------------------------------------------------------------------


def r1_outage_and_crash(ck: Checks) -> None:
    """Provider down for 24 hours, with a crash after it paid and before we wrote that down."""
    a3_outage(ck)


def r2_approval_expires(ck: Checks) -> None:
    """An approval runs out while the provider is down."""
    p = people()
    with sandbox() as desk:
        c = refundable(desk, 1)[0]
        desk.start(p["a1"], c)
        approve(desk, c, p["r1"])
        desk.provider.switch(False)
        ck.add("refund during the outage", "WritesPaused", answer(lambda: send(desk, c, p["op"])))
        desk.clock.tick(37 * 60)
        desk.provider.switch(True)
        got = recover(desk, p["op"])
        ck.add("recovery gives it to a person", ["approval_expired"], got["manual_exceptions"][0]["codes"])
        ck.add("ledger rows", 0, rows(desk, c))
        approve(desk, c, p["r2"], "Checked again after the outage")
        ck.add("sent after a new approval", False, send(desk, c, p["a1"])["replayed"])
        ck.add("ledger rows after the new approval", 1, rows(desk, c))


def r3_policy_changes(ck: Checks) -> None:
    """The policy version changes between approval and refund."""
    p = people()
    with sandbox() as desk:
        c = refundable(desk, 1)[0]
        big = next(x["case_id"] for x in desk.list(p["a1"]) if x["reason"] == "no_settlement_found"
                   and 100000 <= x["value_minor"] < 200000)
        for x in (c, big):
            desk.start(p["a1"], x)
            approve(desk, x, p["r1"])
        desk.registry.activate_policy(p["risk"], NEXT_POLICY, "Two people from $1,000 instead of $2,000")
        ck.add("refund on the old approval", ["stale_policy"], codes(lambda: send(desk, c, p["a1"])))
        ck.add("the case goes back", "awaiting_approval", desk.view(p["a1"], c)["state"])
        approve(desk, c, p["r1"])
        ck.add("policy version on the receipt", NEXT_POLICY, send(desk, c, p["a1"])["policy_version"])
        approve(desk, big, p["r1"])
        ck.add("a case above the new line still waits for", ["risk_officer"], desk.view(p["a1"], big)["waiting_for"])
        ck.add("refund with one of two approvals", "Refused", answer(lambda: send(desk, big, p["a1"])))
        approve(desk, big, p["risk"])
        ck.add("refund with both approvals", "done", answer(lambda: send(desk, big, p["a1"])))


def r4_suspended_mid_run(ck: Checks) -> None:
    """Somebody stops the agent while it is working a case."""
    p = people()
    with sandbox() as desk:
        ready, c = refundable(desk, 2)
        desk.start(p["a1"], ready)
        approve(desk, ready, p["r1"])

        def stop(point: str) -> None:
            if point == "investigated":
                desk.registry.suspend(p["r1"], DISPUTE_AGENT, "The refund list looks wrong")

        desk.fault = stop
        ck.add("the next step", ["suspended"], codes(lambda: desk.start(p["a1"], c)))
        desk.fault = lambda point: None
        ck.add("an approved refund", ["suspended"], codes(lambda: send(desk, ready, p["a1"])))
        ck.add("provider calls", 0, desk.provider.refund_calls)
        desk.registry.reinstate(p["risk"], DISPUTE_AGENT, "Checked the list; it was right")
        ck.add("the stopped case continues", "awaiting_approval", desk.start(p["a1"], c)["state"])
        done = [e["type"] for e in desk.view(p["a1"], c)["events"]]
        ck.add("times the identity step ran", 1, done.count("identity_verified"))
        ck.add("the approved refund after release", "done", answer(lambda: send(desk, ready, p["a1"])))


def r5_duplicate_after_recovery(ck: Checks) -> None:
    """The queue delivers an old message again after recovery."""
    p = people()
    with sandbox() as desk:
        c = refundable(desk, 1)[0]
        desk.start(p["a1"], c)
        approve(desk, c, p["r1"])
        desk = crash_after_payment(desk, c, p["op"])
        recover(desk, p["op"])
        ck.add("the old message gets the first receipt", True, send(desk, c, p["op"])["replayed"])
        ck.add("starting the case again", True, desk.start(p["a1"], c)["replayed"])
        again = recover(desk, p["op"])
        ck.add("a second recovery changes nothing", [[], []], [again["recovered_from_receipt"], again["sent_again"]])
        ck.add("provider receipts", 1, len(desk.provider.receipts("t-fins")))
        ck.add("ledger rows", 1, rows(desk, c))


def r6_restore(ck: Checks) -> None:
    """The database is lost. The last good copy is older than two refunds."""
    p = people()
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        path = Path(tmp) / "main.db"
        desk = open_desk(path)
        set_up(desk, s24_inputs.disputes(s24_inputs.load()))
        desk.registry.delegate(p["a1"], DISPUTE_AGENT, 168)
        before, *after = refundable(desk, 3)
        for c in (before, *after):
            desk.start(p["a1"], c)
        approve(desk, before, p["r1"])
        send(desk, before, p["a1"])
        copy = s24_store.backup(desk.db, Path(tmp) / "last-good.db")
        for c in after:
            approve(desk, c, p["r1"])
            send(desk, c, p["a1"])
        close(desk)
        s24_store.restore(copy, path)
        desk = open_desk(path)
        try:
            r = reconcile(desk, p["op"])
            ck.add("refunds the copy does not know about", [desk.key(c) for c in after], r["missing_from_ledger"])
            got = recover(desk, p["op"])
            ck.add("recorded from receipts", after, got["recovered_from_receipt"])
            ck.add("approvals a person must confirm", 2,
                   sum(len(s.get("approvals_to_confirm", [])) for s in got["steps"]))
            ck.add("sent again", [], got["sent_again"])
            ck.add("asking for the refund again", [True, True], [send(desk, c, p["a1"])["replayed"] for c in after])
            ck.add("ledger equals the provider's receipts", True, clean(desk))
            ck.add("provider receipts", 3, len(desk.provider.receipts("t-fins")))
        finally:
            close(desk)


def r7_records_change(ck: Checks) -> None:
    """A late settlement arrives after the approval and before the refund."""
    p = people()
    with sandbox() as desk:
        c = refundable(desk, 1)[0]
        amount = desk._case(c)["value_minor"]
        bank_record(desk, c, "A", amount, desk._case(c)["evidence"]["records"][0])
        desk.start(p["a1"], c)
        approve(desk, c, p["r1"])
        page = desk.view(p["r2"], c)
        bank_record(desk, c, "B", amount // 2)
        ck.add("refund on the old approval", ["stale_evidence"], codes(lambda: send(desk, c, p["a1"])))
        ck.add("provider calls", 0, desk.provider.refund_calls)
        ck.add("the case goes back", "awaiting_approval", desk.view(p["a1"], c)["state"])
        ck.add("approval from a page opened before the change", ["stale_evidence"], codes(lambda: desk.approve(
            p["r2"], c, page["request"]["action_key"], page["request"]["payload_hash"], "Looks right", True,
            page["evidence_hash"])))
        ck.add("settlements the next reviewer sees", 1, len(desk.view(p["r2"], c)["settlements"]["nearby"]))
        approve(desk, c, p["r2"], "The new settlement belongs to another payment")
        ck.add("refund on the new approval", "done", answer(lambda: send(desk, c, p["a1"])))
        ck.add("ledger rows", 1, rows(desk, c))


def r8_daily_limit(ck: Checks) -> None:
    """The division reaches its daily limit on refunds."""
    p = people()
    with sandbox() as desk:
        amounts = {c: desk._case(c)["value_minor"] for c in refundable(desk, 3)}
    first, second, third = amounts
    with sandbox(daily_limit_minor=amounts[first] + amounts[second]) as desk:
        for c in amounts:
            desk.start(p["a1"], c)
            approve(desk, c, p["r1"])
        ck.add("two refunds that add up to exactly the limit", ["done", "done"],
               [answer(lambda c=c: send(desk, c, p["a1"])) for c in (first, second)])
        ck.add("a third refund the same day", ["over_daily_limit"], codes(lambda: send(desk, third, p["a1"])))
        ck.add("provider calls that day", 2, desk.provider.refund_calls)
        ck.add("the third case stays", "approved", desk.view(p["a1"], third)["state"])
        ck.add("repeating a finished refund", True, send(desk, first, p["a1"])["replayed"])
        desk.clock.tick(24 * 60)
        ck.add("the third refund a day later", "done", answer(lambda: send(desk, third, p["a1"])))
        ck.add("ledger equals the provider's receipts", True, clean(desk))


def r9_drafting_only(ck: Checks) -> None:
    """The agent only drafts, and people send the refunds by hand."""
    p = people()
    with sandbox(may_send=False) as desk:
        c = refundable(desk, 1)[0]
        key = desk.key(c)
        ck.add("the agent proposes", "awaiting_approval", desk.start(p["a1"], c)["state"])
        ck.add("a person sends without an approval", ["needs_approval"], codes(lambda: desk.take(p["a1"], c, key)))
        approve(desk, c, p["r1"])
        ck.add("the agent sends", ["drafts_only"], codes(lambda: send(desk, c, p["a1"])))
        ck.add("provider calls by the agent", 0, desk.provider.refund_calls)
        ck.add("one person says they will send it", "sending_by_hand", desk.take(p["a1"], c, key)["state"])
        ck.add("a second person says so too", "InvalidState", answer(lambda: desk.take(p["op"], c, key)))
        ck.add("recorded before it was sent", "InvalidState", answer(lambda: desk.confirm(p["a1"], c, key)))
        key_at_provider(desk, p["a1"], c)
        ck.add("recorded from the provider's receipt", "sent_by_hand", desk.confirm(p["a1"], c, key)["source"])
        ck.add("recorded a second time", True, desk.confirm(p["a1"], c, key)["replayed"])
        ck.add("ledger rows", 1, rows(desk, c))
        ck.add("provider receipts", 1, len(desk.provider.receipts("t-fins")))
        ck.add("money the agent spent on sending", 0, desk.db.one(
            "SELECT COUNT(*) AS n FROM agent_spend WHERE step = 'issue_refund'")["n"])
        ck.add("stop conditions", [], [k for k, v in desk.stop_conditions("t-fins").items() if v])


ACCEPTANCE = {"S24-A1": a1_one_refund, "S24-A2": a2_authority_at_execution, "S24-A3": a3_outage}
RECOVERY = {"R1": r1_outage_and_crash, "R2": r2_approval_expires, "R3": r3_policy_changes, "R4": r4_suspended_mid_run,
            "R5": r5_duplicate_after_recovery, "R6": r6_restore, "R7": r7_records_change,
            "R8": r8_daily_limit, "R9": r9_drafting_only}


def run(drills: dict[str, Callable[[Checks], None]]) -> dict[str, Any]:
    out = []
    for did, fn in drills.items():
        ck = Checks()
        fn(ck)
        out.append({"id": did, "what": (fn.__doc__ or "").strip(), "checks": list(ck),
                    "passed": all(c["passed"] for c in ck)})
    return {"stage": 24, "drills": out, "checks": sum(len(d["checks"]) for d in out),
            "checks_passed": sum(c["passed"] for d in out for c in d["checks"]),
            "passed": sum(d["passed"] for d in out), "total": len(out), "label": LABEL}
