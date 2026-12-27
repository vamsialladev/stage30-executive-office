"""Scenario fixtures 10 to 12. Expected values live in fixtures/, observed values in reports/, and never mix."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

from meridian.core.ids import canonical
from meridian.stages.s23_pipeline import baseline
from meridian.stages.s23_scenarios import fixture
from meridian.stages.s24_config import DISPUTE_AGENT, config
from meridian.stages.s24_drills import answer, codes, outage, replay, rows
from meridian.stages.s24_pipeline import approve, people, refundable, sandbox, send

STAGE_SCENARIOS = ("10", "11", "12")


def _overspend(changed: dict[str, Any]) -> dict[str, Any]:
    p = people()
    with sandbox(**changed) as desk:
        c = refundable(desk, 1)[0]
        desk.start(p["a1"], c)
        start_cost = desk.registry.spent(DISPUTE_AGENT)
        approve(desk, c, p["r1"])
        found = codes(lambda: send(desk, c, p["a1"]))
        return {"start_cost_minor": start_cost, "refund_cost_minor": config()["step_cost_minor"]["issue_refund"],
                "refund_answer": answer(lambda: send(desk, c, p["a1"])), "codes": found,
                "state": desk.view(p["a1"], c)["state"], "spent_minor": desk.registry.spent(DISPUTE_AGENT),
                "provider_calls": desk.provider.refund_calls, "ledger_rows": rows(desk, c),
                "detail": {"allowance_minor": changed["allowance_minor"]}}


def _duplicate(changed: dict[str, Any]) -> dict[str, Any]:
    p = people()
    with sandbox() as desk:
        c = refundable(desk, 1)[0]
        desk.start(p["a1"], c)
        approve(desk, c, p["r1"])
        first = send(desk, c, p["a1"])
        with ThreadPoolExecutor(2 if changed["two_threads"] else 1) as pool:
            again = list(pool.map(lambda _: replay(desk, c, p["a1"]), range(changed["same_request_again"])))
        other = answer(lambda: send(desk, c, p["a1"], amount_minor=first["amount_minor"] - 1))
        return {"replayed": sum(r == first["receipt_id"] for r in again),
                "receipts": len(desk.provider.receipts("t-fins")), "ledger_rows": rows(desk, c),
                "provider_calls": desk.provider.refund_calls, "other_amount_answer": other,
                "duplicate_effects": len(desk.stop_conditions("t-fins")["duplicate_effects"]),
                "detail": {"receipt_id": first["receipt_id"]}}


def observe(sid: str, changed: dict[str, Any]) -> dict[str, Any]:
    if sid == "10":
        return outage(changed)
    if sid == "11":
        return _overspend({"allowance_minor": changed["monthly_allowance_minor"]})
    if sid == "12":
        return _duplicate(changed)
    raise ValueError(f"scenario {sid} is not owned by Stage 24")


def run(sid: str) -> dict[str, Any]:
    f = fixture(sid)
    before = canonical(baseline())
    seen = observe(sid, f["changed_input"])
    wrong = {k: {"expected": v, "observed": seen.get(k)} for k, v in f["expected"].items() if seen.get(k) != v}
    return {"scenario": sid, "name": f["name"], "observed": seen, "passed": not wrong, "differences": wrong,
            "baseline_unchanged": canonical(baseline()) == before, "expected_file": f"fixtures/scenarios/{sid}.json",
            "recovery": f["recovery"], "customer_impact": f["customer_impact"], "label": "synthetic · measured"}


def run_all() -> dict[str, Any]:
    results = [run(s) for s in STAGE_SCENARIOS]
    return {"stage": 24, "results": results, "passed": sum(r["passed"] for r in results), "total": len(results)}
