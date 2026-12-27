"""Scenarios 22, 23 and 24 on throwaway databases, against saved expectations. The winner in 24
was written into its file after the first comparison, so that file guards the result and did not predict it."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from meridian.core.ids import canonical
from meridian.stages.s23_pipeline import baseline
from meridian.stages.s23_scenarios import fixture
from meridian.stages.s28_decisions import summary
from meridian.stages.s28_inputs import load
from meridian.stages.s28_pipeline import FIRST_CASE, Office, bring_in, compare, open_office, people

STAGE_SCENARIOS = ("22", "23", "24")


@contextmanager
def sandbox(**kw: Any) -> Iterator[Office]:
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        office = open_office(Path(tmp) / "drill.db", **kw)
        try:
            yield office
        finally:
            office.close()


def answer(fn: Any) -> str:
    try:
        fn()
    except Exception as exc:  # noqa: BLE001  the name of the refusal is the observation
        return type(exc).__name__
    return "allowed"


def ruled(office: Office) -> dict[str, Any]:
    p, pay = people(), office.payments
    pay.bring_in(FIRST_CASE)
    pay.appeal(p["customer"], FIRST_CASE, "t:appeal", "bank_fee", 1500, "My bank charged a fee")
    pay.review(p["reviewer"], FIRST_CASE, "t:review", "correct", "The fee followed from our mistake", 150500)
    return pay.view(p["risk"], FIRST_CASE)["payment"]


def _stale(changed: dict[str, Any]) -> dict[str, Any]:
    p = people()
    with sandbox() as office:
        due = ruled(office)
        office.store.clock.tick(changed["hours_pass"] * 60)

        def approve() -> Any:
            return office.payments.approve_payment(p["risk"], FIRST_CASE, "t:yes", due["payload_hash"])
        before = answer(approve)
        office.payments.refresh(p["reviewer"], FIRST_CASE)
        after = answer(approve)
        return {"before_refresh": before, "after_refresh": after, "provider_calls": office.provider.refund_calls,
                "readings_kept": len(office.store.snapshots(FIRST_CASE))}


def _disputed(changed: dict[str, Any]) -> dict[str, Any]:
    p = people()
    with sandbox() as office:
        pay = office.payments
        pay.bring_in(FIRST_CASE)
        first = pay.view(p["reviewer"], FIRST_CASE)["entries"][0]
        pay.appeal(p["customer"], FIRST_CASE, "t:appeal", "bank_fee", changed["claimed_minor"], "My bank charged a fee")
        same = answer(lambda: pay.review(p["involved"], FIRST_CASE, "t:no", "correct", "I decided this before", 150500))
        pay.review(p["reviewer"], FIRST_CASE, "t:review", "correct", "The fee followed from our mistake", 150500)
        due = pay.view(p["risk"], FIRST_CASE)["payment"]
        unapproved = answer(lambda: pay.pay(p["operator"], FIRST_CASE, due["action_key"], due["amount_minor"]))
        pay.approve_payment(p["risk"], FIRST_CASE, "t:yes", due["payload_hash"])
        for _ in range(changed["sent"]):
            pay.pay(p["operator"], FIRST_CASE, due["action_key"], due["amount_minor"])
        v = pay.view(p["reviewer"], FIRST_CASE)
        return {"involved_reviewer": same, "payment_without_approval": unapproved,
                "entries": [e["amount_minor"] for e in v["entries"]], "balance_minor": v["balance"]["booked_minor"],
                "receipts": len(office.provider.receipts("t-fins")), "first_entry_unchanged": v["entries"][0] == first}


def _simple(changed: dict[str, Any]) -> dict[str, Any]:
    c = compare()["loyalty"]
    with sandbox() as office:
        bring_in(office)
        waiting = next(x["case_id"] for x in office.store.cases("t-hosp") if office.store.state(x) == "request_replay")
        alone = answer(lambda: office.loyalty.approve_replay(people()["hosp_manager"], waiting, "t:alone"))
        credits = office.db.count("s28_credits")
    lost = summary({"loyalty": {**c, "simplest_wins": False, "winner": "classifier on notes and records"}})["text"]
    return {"same_held_out_cases": len({o["cases"] for o in c["options"]}) == 1, "winner": c["winner"],
            "credits_without_a_request": credits, "credit_nobody_asked_for": alone,
            "says_so_when_it_loses": lost.startswith("No simple rule won"),
            "detail": {o["name"]: [o["right"], o["wrong"], o["to_a_person"]] for o in c["options"]}}


OBSERVE = {"22": _stale, "23": _disputed, "24": _simple}


def run(sid: str) -> dict[str, Any]:
    f, before = fixture(sid), canonical(baseline())
    seen = OBSERVE[sid](f["changed_input"])
    wrong = {k: {"expected": v, "observed": seen.get(k)} for k, v in f["expected"].items() if seen.get(k) != v}
    return {"scenario": sid, "name": f["name"], "observed": seen, "passed": not wrong, "differences": wrong,
            "baseline_unchanged": canonical(baseline()) == before, "expected_file": f"fixtures/scenarios/{sid}.json",
            "recovery": f["recovery"], "customer_impact": f["customer_impact"], "label": "synthetic · measured"}


def not_run(sid: str, why: str) -> dict[str, Any]:
    f = fixture(sid)
    return {"scenario": sid, "name": f["name"], "observed": {}, "passed": False, "differences": {"not_run": why},
            "baseline_unchanged": True, "expected_file": f"fixtures/scenarios/{sid}.json", "recovery": f["recovery"],
            "customer_impact": f["customer_impact"], "label": "not measured"}


def run_all() -> dict[str, Any]:
    """22 and 23 need the exports of Stages 23 and 24. Without them they count as not passed, with the reason."""
    lost = "; ".join(load()["problems"])
    results = [not_run(s, lost) if lost and s != "24" else run(s) for s in STAGE_SCENARIOS]
    return {"stage": 28, "results": results, "passed": sum(r["passed"] for r in results), "total": len(results)}
