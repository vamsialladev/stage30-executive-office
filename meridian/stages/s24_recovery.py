"""Recovery after a provider outage, a crash or a restored database.

The order never changes: look for a receipt first, ask the gate second, send third. A receipt means the refund already
happened. No receipt, with authority still current, means it is safe to send again under the same key. Anything whose
authority ran out goes to a person.
"""

from __future__ import annotations

from typing import Any

from meridian.core import payments
from meridian.core.approvals import Identity, require_role
from meridian.core.clock import parse
from meridian.core.events import ActionKeyConflict
from meridian.stages.s24_desk import Desk, Refused, WritesPaused
from meridian.stages.s24_provider import ProviderUnavailable

UNRESOLVED = ("received", "identity_verified", "investigated", "policy_checked", "awaiting_approval", "approved",
              "refund_started", "sending_by_hand", "writes_paused", "with_a_person")


def cases_in(desk: Desk, who: Identity, *states: str) -> list[dict[str, Any]]:
    return [c for c in desk.list(who) if c["state"] in states]


def recover(desk: Desk, who: Identity) -> dict[str, Any]:
    """Finish what an outage or a crash interrupted. Safe to run twice: the second run finds nothing to do."""
    require_role(who, "operator")
    tenant = who.tenant
    began = desk.registry.tick()
    steps: list[dict[str, Any]] = []

    def note(step: str, case_id: str | None = None, **detail: Any) -> None:
        steps.append({"ts": desk.clock.now(), "step": step, "case_id": case_id, **detail})

    try:
        receipts = {r["action_key"]: r for r in desk.provider.receipts(tenant)
                    if not payments.known(desk.db, r)}
    except ProviderUnavailable as exc:
        raise WritesPaused("The payment provider is still down. Refunds stay paused.") from exc
    for r in receipts.values():  # after a restore our own clock can be behind the provider's
        desk.clock.advance_past(r["executed_at"])
    note("provider_answers", receipts_there=len(receipts))
    with desk.db.tx() as c:
        n = c.execute("DELETE FROM leases WHERE tenant = ?", (tenant,)).rowcount
    note("claims_released", count=n)

    recovered, resent, exceptions = [], [], []
    # 1. Every receipt we have no ledger row for. This covers a crash after payment and a restored database alike.
    for key, r in receipts.items():
        if desk.receipt(tenant, key):
            continue
        case = desk.authorized(who, r["case_id"])
        known = {a["approval_id"] for a in desk.approvals(case)}
        lost = sorted(set(r["approvals"]) - known)
        try:
            source = "sent_by_hand" if desk.by_hand(case) else \
                "receipt_after_restore" if lost or not desk._in_flight(case) else "receipt_after_crash"
            desk.settle(case, r, source, who.user_id)
        except ActionKeyConflict:  # the provider paid this case twice: stop the agent and show it to a person
            desk.check_stop_conditions(tenant)
            note("second_receipt_for_a_case", case["case_id"], receipt_id=r["receipt_id"])
            continue
        recovered.append(case["case_id"])
        note("recorded_from_receipt", case["case_id"], receipt_id=r["receipt_id"], approvals_to_confirm=lost)
    # 2. Only now may anything new be sent.
    if desk.writes_paused(tenant):
        desk.registry.log(tenant, "writes_resumed", who.user_id, {"because": "receipts_checked"})
        note("writes_resumed")
    # 3. The queue: refunds a person approved that were interrupted or waiting.
    for case in cases_in(desk, who, "refund_started", "writes_paused", "approved"):
        req = desk.request(case)
        if case["state"] == "approved" and desk.registry.agent(req["agent_id"])["mode"] == "drafts_only":
            continue  # it waits for a person to send it by hand, and is listed as unresolved
        p = req["payload"]
        try:
            out = desk.execute(who, case["case_id"], req["action_key"], p["amount_minor"], p["account_ref"],
                               p["currency"])
            resent.append(case["case_id"])
            note("sent_again", case["case_id"], receipt_id=out["receipt_id"])
        except Refused as exc:
            exceptions.append({"case_id": case["case_id"], "codes": exc.codes, "amount_minor": p["amount_minor"]})
            note("given_to_a_person", case["case_id"], codes=exc.codes)
    stop = desk.stop_conditions(tenant)
    ended = desk.clock.now()
    left = [{"case_id": c["case_id"], "state": c["state"], "amount_minor": c["value_minor"]}
            for c in cases_in(desk, who, *UNRESOLVED)]
    out = {"began_at": began, "ended_at": ended, "minutes": _minutes(began, ended), "steps": steps,
           "recovered_from_receipt": recovered, "sent_again": resent, "manual_exceptions": exceptions,
           "unresolved": left, "stop_conditions": stop, "duplicate_effects": len(stop["duplicate_effects"])}
    desk.registry.log(tenant, "recovered", who.user_id,
                      {k: len(out[k]) for k in ("recovered_from_receipt", "sent_again", "manual_exceptions",
                                                "unresolved")} | {"duplicate_effects": out["duplicate_effects"]})
    return out


def _minutes(a: str, b: str) -> int:
    return int((parse(b) - parse(a)).total_seconds() // 60)


def reconcile(desk: Desk, who: Identity) -> dict[str, Any]:
    """Compare our ledger with the provider's receipts, cent by cent. Changes nothing."""
    require_role(who, "operator", "risk_officer", "service")
    theirs = {r["action_key"]: r for r in desk.provider.receipts(who.tenant)
              if not payments.known(desk.db, r)}
    ours = {r["action_key"]: dict(r) for r in desk.db.rows("SELECT * FROM refund_ledger WHERE tenant = ?",
                                                          (who.tenant,))}
    both = theirs.keys() & ours.keys()
    return {"receipts": len(theirs), "ledger_rows": len(ours),
            "receipts_total_minor": sum(r["amount_minor"] for r in theirs.values()),
            "ledger_total_minor": -sum(r["amount_minor"] for r in ours.values()),
            "missing_from_ledger": sorted(theirs.keys() - ours.keys()),
            "missing_receipt": sorted(ours.keys() - theirs.keys()),
            "different_amount": sorted(k for k in both if theirs[k]["amount_minor"] != -ours[k]["amount_minor"])}
