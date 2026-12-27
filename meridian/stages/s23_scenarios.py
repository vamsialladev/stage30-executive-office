"""Scenario fixtures 07 to 09. Expected values live in fixtures/, observed values in reports/, and never mix."""

from __future__ import annotations

import json
from typing import Any

from meridian import paths
from meridian.core import scenario
from meridian.core.ids import canonical
from meridian.stages import s23_cohorts as cohorts
from meridian.stages import s23_economics as econ

STAGE_SCENARIOS = ("07", "08", "09")


def fixture(sid: str) -> dict[str, Any]:
    return json.loads((paths.SCENARIO_FIXTURES / f"{sid}.json").read_text(encoding="utf-8"))


def week4_bp(report: dict[str, Any]) -> dict[str, int]:
    return {k: econ.cents(10000 * s["week4"]["numerator"] / s["week4"]["denominator"])
            for k, s in report["segments"].items() if s["week4"]["denominator"]}


def observe(sid: str, changed: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]:
    a, seed = base["assumptions"], base["seed"]
    if sid == "07":
        before = cohorts.report(cohorts.generate(seed))
        after = cohorts.report(cohorts.generate(seed, changed["cohorts"]))
        plan = next(p for p in econ.book(a, week4_bp(after))["plans"] if p["segment"] == "selfserve")
        pays = plan["lifetime_contribution_minor"] > plan["acquisition_per_retained_customer_minor"]
        return {"registration_growing": after["registrations_per_week"][-1] > after["registrations_per_week"][0],
                "week4_falls": after["week4"]["rate"] < before["week4"]["rate"],
                "largest_loss_segment": after["largest_loss_segment"], "acquisition_pays_back": pays,
                "response": "keep acquiring" if pays
                else "pause paid self-serve sign-ups and run the onboarding experiment",
                "interviews_cited": 0,
                "detail": {"week4_before": before["segments"]["selfserve"]["week4"],
                           "week4_after": after["segments"]["selfserve"]["week4"],
                           "acquisition_per_kept_minor": plan["acquisition_per_retained_customer_minor"],
                           "lifetime_contribution_minor": plan["lifetime_contribution_minor"]}}
    if sid == "08":
        changed_a = {**a, **changed["assumptions"]}
        r = econ.compare(changed_a)
        x, y = r["baseline"]["contribution_minor"], r["candidate"]["contribution_minor"]
        return {"baseline_contribution_negative": x < 0, "candidate_contribution_negative": y < 0,
                "verdict": r["verdict"], "minimum_price_minor": econ.minimum_price(changed_a),
                "response": "stop selling at this price and fix price or rework first" if r["verdict"] == "rework_both"
                else "keep selling",
                "detail": {"baseline_contribution_minor": x, "candidate_contribution_minor": y}}
    if sid == "09":
        r = econ.competitor(a, changed["competitor_price_minor"])
        holds = r["break_even_volume_loss_bp"] is not None and r["break_even_volume_loss_bp"] >= 1000
        return {"cost_of_matching_minor": r["cost_of_matching_minor"],
                "break_even_volume_loss_bp": r["break_even_volume_loss_bp"],
                "still_positive_if_matched": r["match_price"]["contribution_minor"] > 0,
                "response": "hold the price unless volume loss nears the break-even; compete on the correction path"
                if holds else "match the price",
                "detail": {"hold_minor": r["hold_price"]["contribution_minor"],
                           "match_minor": r["match_price"]["contribution_minor"]}}
    raise ValueError(f"scenario {sid} is not owned by Stage 23")


def run(sid: str) -> dict[str, Any]:
    f = fixture(sid)
    base = scenario.load_baseline(paths.CONFIG / "baseline.json")
    before = canonical(base)
    seen = observe(sid, f["changed_input"], base)
    wrong = {k: {"expected": v, "observed": seen.get(k)} for k, v in f["expected"].items() if seen.get(k) != v}
    return {"scenario": sid, "name": f["name"], "observed": seen, "passed": not wrong, "differences": wrong,
            "baseline_unchanged": canonical(base) == before, "expected_file": f"fixtures/scenarios/{sid}.json",
            "recovery": f["recovery"], "customer_impact": f["customer_impact"], "label": "synthetic · projected"}


def run_all() -> dict[str, Any]:
    results = [run(s) for s in STAGE_SCENARIOS]
    return {"stage": 23, "results": results, "passed": sum(r["passed"] for r in results), "total": len(results)}
