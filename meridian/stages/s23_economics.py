"""Contribution, break-evens, plans and sensitivity.

contribution = successes x price - attempts x cost per attempt - failures x rework

Contribution leaves out support, acquisition cost and fixed overhead. `book` shows what is left after them. Every
figure here is an assumption or a projection on synthetic inputs, never an observed result.
"""

from __future__ import annotations

import math
from fractions import Fraction
from typing import Any

from meridian.stages.s23_config import config

BP = 10000
Z95 = 1.959964


class InvalidAssumption(ValueError):
    pass


def cents(x: Fraction | int | float) -> int:
    """Half away from zero, once, at the end."""
    x = Fraction(x)
    whole = int((abs(x) * 2 + 1) // 2)
    return -whole if x < 0 else whole


LIMITS = {"cases_per_arm": (1, 1_000_000), "baseline_success_bp": (0, BP), "candidate_success_bp": (0, BP),
          "price_per_success_minor": (0, 100_000), "baseline_cost_per_attempt_minor": (0, 100_000),
          "candidate_cost_per_attempt_minor": (0, 100_000), "rework_per_failure_minor": (0, 100_000),
          "monthly_cases": (0, 100_000_000), "monthly_overhead_minor": (0, 10_000_000_000),
          "minimum_margin_bp": (0, BP)}


def check(a: dict[str, Any]) -> None:
    for k, v in a.items():
        if k not in LIMITS:
            raise InvalidAssumption(f"unknown assumption {k}")
        lo, hi = LIMITS[k]
        if type(v) is not int or not lo <= v <= hi:
            raise InvalidAssumption(f"{k} must be a whole number from {lo} to {hi}")


def _count(x: Fraction) -> int | float:
    return int(x) if x.denominator == 1 else float(x)


def arm(n: int, success_bp: int, price: int, cost: Fraction | int, rework: int) -> dict[str, Any]:
    good = Fraction(n * success_bp, BP)
    bad = n - good
    revenue, attempts, redo = good * price, n * Fraction(cost), bad * rework
    c = revenue - attempts - redo
    return {"attempts": n, "successes": _count(good), "failures": _count(bad), "revenue_minor": cents(revenue),
            "attempt_cost_minor": cents(attempts), "rework_cost_minor": cents(redo), "contribution_minor": cents(c),
            "contribution_per_success_minor": round(float(c / good), 2) if good else None,
            "contribution_per_success_reason": None if good else "no successful cases, so the unit value is undefined",
            "margin_bp": cents(c / revenue * BP) if revenue else None}


def lift_interval_pp(n: int, b_bp: int, c_bp: int) -> tuple[float, float]:
    """Normal approximation for the difference of two independent proportions, in percentage points."""
    p, q = b_bp / BP, c_bp / BP
    half = Z95 * math.sqrt((p * (1 - p) + q * (1 - q)) / n)
    return round(100 * (q - p - half), 2), round(100 * (q - p + half), 2)


VERDICTS = {"limited_pilot": "Run a limited pilot, subject to quality checks", "rework_both": "Rework both offers",
            "hold": "Hold the upgrade"}


def compare(a: dict[str, Any]) -> dict[str, Any]:
    """Both arms on the same workload, with the verdict and the points at which it would change."""
    check(a)
    n, price, rework = a["cases_per_arm"], a["price_per_success_minor"], a["rework_per_failure_minor"]
    base = arm(n, a["baseline_success_bp"], price, a["baseline_cost_per_attempt_minor"], rework)
    cand = arm(n, a["candidate_success_bp"], price, a["candidate_cost_per_attempt_minor"], rework)
    lift = Fraction(a["candidate_success_bp"] - a["baseline_success_bp"], BP)
    lo, hi = lift_interval_pp(n, a["baseline_success_bp"], a["candidate_success_bp"])
    extra_cost = a["candidate_cost_per_attempt_minor"] - a["baseline_cost_per_attempt_minor"]
    worth = price + rework
    delta = cand["contribution_minor"] - base["contribution_minor"]
    margin_ok = cand["margin_bp"] is not None and cand["margin_bp"] >= a["minimum_margin_bp"]
    # The gain must survive the low end of its range, the same rule that sets the pilot trigger below.
    safe = Fraction(str(lo)) / 100 * worth - extra_cost >= 0
    if price > 0 and margin_ok and delta > 0 and lo > 0 and safe:
        verdict, why = "limited_pilot", "The candidate contributes more, even at the low end of its quality range."
    elif base["contribution_minor"] <= 0 and cand["contribution_minor"] <= 0:
        verdict, why = "rework_both", "Neither arm makes a contribution at this price. Fix the offer before the model."
    else:
        verdict = "hold"
        why = ("The candidate does not increase contribution." if delta <= 0
               else "The candidate misses the minimum margin." if not margin_ok
               else "The quality gain is within the noise." if lo <= 0
               else "The gain could vanish at the low end of the quality range.")
    return {"baseline": base, "candidate": cand, "delta_minor": delta, "lift_pp": float(lift * 100),
            "lift_interval_pp": [lo, hi], "verdict": verdict, "recommendation": VERDICTS[verdict], "why": why,
            "break_even": {
                "candidate_cost_minor": round(float(a["baseline_cost_per_attempt_minor"] + lift * worth), 2),
                "pilot_trigger_cost_minor": max(0, math.floor(a["baseline_cost_per_attempt_minor"]
                                                              + Fraction(str(lo)) / 100 * worth)),
                "rework_minor": round(float(extra_cost / lift - price), 2) if lift > 0 else None,
                "lift_pp": round(float(Fraction(extra_cost, worth) * 100), 2) if worth else None},
            "label": "synthetic · projected"}


def leftover_share(evaluation: dict[str, Any]) -> Fraction:
    """Share of cases the rules cannot settle: the only ones a costlier model could help with."""
    return Fraction(evaluation["cases"] - evaluation["decided_by_rules"], evaluation["cases"])


def selective_cost(a: dict[str, Any], share: Fraction) -> Fraction:
    """Every case still pays the baseline. Only the leftovers also pay the candidate. Conservative on purpose."""
    return a["baseline_cost_per_attempt_minor"] + share * a["candidate_cost_per_attempt_minor"]


def per_case_delta(a: dict[str, Any], lift: Fraction, cost: Fraction | int) -> dict[str, Fraction]:
    """Split the gain into money that arrives (price) and analyst time (rework). Time is not cash."""
    revenue = lift * a["price_per_success_minor"]
    time = lift * a["rework_per_failure_minor"]
    extra = Fraction(cost) - a["baseline_cost_per_attempt_minor"]
    return {"revenue": revenue, "time": time, "extra_cost": extra, "cash": revenue - extra,
            "total": revenue + time - extra}


def plan_economics(plan: dict[str, Any], a: dict[str, Any], *, week4_bp: int | None = None) -> dict[str, Any]:
    n = plan["cases_per_customer"]
    s = Fraction(a[f"{plan['arm']}_success_bp"], BP)
    billable = max(Fraction(0), n * s - plan["included_cases"])
    revenue = plan["fixed_fee_minor"] + billable * plan["price_per_success_minor"]
    contribution = (revenue - n * a[f"{plan['arm']}_cost_per_attempt_minor"]
                    - n * (1 - s) * a["rework_per_failure_minor"])
    after = contribution - plan["support_per_customer_minor"]
    churn = Fraction(plan["monthly_churn_bp"], BP)
    acquisition = plan["acquisition_per_registration_minor"] / Fraction(week4_bp, BP) if week4_bp else None
    k = plan["customers"]
    return {"plan_id": plan["plan_id"], "name": plan["name"], "segment": plan["segment"], "arm": plan["arm"],
            "customers": k, "monthly_cases": k * n, "revenue_minor": cents(k * revenue),
            "contribution_minor": cents(k * contribution), "support_minor": k * plan["support_per_customer_minor"],
            "contribution_after_support_minor": cents(k * after), "revenue_per_customer_minor": cents(revenue),
            "contribution_per_customer_minor": cents(contribution),
            "contribution_after_support_per_customer_minor": cents(after),
            "contribution_per_resolved_case_minor": round(float(contribution / (n * s)), 2) if n * s else None,
            "margin_bp": cents(contribution / revenue * BP) if revenue else None,
            "monthly_churn_bp": plan["monthly_churn_bp"],
            "acquisition_per_registration_minor": plan["acquisition_per_registration_minor"],
            "week4_retention_bp": week4_bp,
            "acquisition_per_retained_customer_minor": cents(acquisition) if acquisition else None,
            "payback_months": round(float(acquisition / after), 1) if acquisition and after > 0 else None,
            "lifetime_contribution_minor": cents(after / churn) if churn else None,
            "label": "synthetic · projected"}


def premium_plan() -> dict[str, Any]:
    offer = config()["book"]["premium_offer"]
    base = next(p for p in config()["book"]["plans"] if p["plan_id"] == offer["replaces"])
    return {**base, **{k: v for k, v in offer.items() if k != "replaces"}}


def book(a: dict[str, Any], week4: dict[str, int] | None = None) -> dict[str, Any]:
    """The whole product for one month: contribution, then support, then the fixed overhead a P&L must carry."""
    week4 = week4 or {}
    plans = [plan_economics(p, a, week4_bp=week4.get(p["segment"])) for p in config()["book"]["plans"]]
    after = sum(p["contribution_after_support_minor"] for p in plans)
    cases = sum(p["monthly_cases"] for p in plans)
    unit = Fraction(after, cases) if cases else Fraction(0)
    over = a["monthly_overhead_minor"]
    return {"plans": plans, "monthly_cases": cases, "revenue_minor": sum(p["revenue_minor"] for p in plans),
            "contribution_minor": sum(p["contribution_minor"] for p in plans),
            "support_minor": sum(p["support_minor"] for p in plans), "contribution_after_support_minor": after,
            "overhead_minor": over, "operating_result_minor": after - over,
            "break_even_monthly_cases": math.ceil(over / unit) if unit > 0 else None,
            "break_even_reason": None if unit > 0 else "each case loses money, so no volume breaks even",
            "label": "synthetic · projected"}


def premium_case(a: dict[str, Any]) -> dict[str, Any]:
    """The growth lead's argument, stated fairly: what a 20% price rise adds, and how many refusals erase it."""
    offer = premium_plan()
    now = next(p for p in config()["book"]["plans"] if p["plan_id"] == config()["book"]["premium_offer"]["replaces"])
    k, key, after = now["customers"], "contribution_per_customer_minor", "contribution_after_support_per_customer_minor"
    old, new = plan_economics(now, a), plan_economics(offer, a)
    model_only = plan_economics({**offer, "price_per_success_minor": now["price_per_success_minor"]}, a)
    price_only = plan_economics({**now, "price_per_success_minor": offer["price_per_success_minor"]}, a)
    return {"today": old, "proposed": new, "customers": k, "monthly_gain_minor": k * (new[key] - old[key]),
            "gain_from_model_alone_minor": k * (model_only[key] - old[key]),
            "gain_from_price_alone_minor": k * (price_only[key] - old[key]),
            "break_even_loss_bp": cents(Fraction(new[after] - old[after], new[after]) * BP) if new[after] > 0 else None,
            "customers_asked": 0, "label": "synthetic · projected"}


def competitor(a: dict[str, Any], their_price: int) -> dict[str, Any]:
    """Match the price, or hold and lose some volume? The break-even says how much volume holding can cost."""
    args = (a["baseline_cost_per_attempt_minor"], a["rework_per_failure_minor"])
    hold = arm(a["cases_per_arm"], a["baseline_success_bp"], a["price_per_success_minor"], *args)
    cut = arm(a["cases_per_arm"], a["baseline_success_bp"], their_price, *args)
    x, y = hold["contribution_minor"], cut["contribution_minor"]
    return {"their_price_minor": their_price, "hold_price": hold, "match_price": cut, "cost_of_matching_minor": x - y,
            "break_even_volume_loss_bp": cents(Fraction(x - y, x) * BP) if x > 0 else None,
            "label": "synthetic · projected"}


def minimum_price(a: dict[str, Any], which: str = "baseline") -> int | None:
    """Lowest whole-cent price at which an arm stops losing money."""
    s = Fraction(a[f"{which}_success_bp"], BP)
    if not s:
        return None
    return math.ceil((a[f"{which}_cost_per_attempt_minor"] + (1 - s) * a["rework_per_failure_minor"]) / s)


def sensitivity(a: dict[str, Any]) -> dict[str, Any]:
    """Change one assumption at a time and see whether the verdict moves; then cost against rework in a grid."""
    cfg = config()["sensitivity"]
    base = a["baseline_success_bp"]
    rows = []
    for name, key, values in (
            ("Quality gain (points)", "candidate_success_bp", [base + 100 * p for p in cfg["lift_pp"]]),
            ("Rework per failure", "rework_per_failure_minor", cfg["rework_minor"]),
            ("Candidate cost per attempt", "candidate_cost_per_attempt_minor", cfg["candidate_cost_minor"]),
            ("Price per success", "price_per_success_minor", cfg["price_minor"])):
        cells = []
        for v in values:
            r = compare({**a, key: v})
            cells.append({"value": (v - base) // 100 if key == "candidate_success_bp" else v,
                          "delta_minor": r["delta_minor"], "verdict": r["verdict"]})
        deltas = [c["delta_minor"] for c in cells]
        rows.append({"assumption": name, "key": key, "cases": cells, "swing_minor": max(deltas) - min(deltas),
                     "changes_verdict": len({c["verdict"] for c in cells}) > 1})
    rows.sort(key=lambda r: -r["swing_minor"])
    grid = []
    for rework in (150, 300, 450, 600):
        cells = []
        for cost in (20, 35, 50, 65, 80):
            r = compare({**a, "rework_per_failure_minor": rework, "candidate_cost_per_attempt_minor": cost})
            cells.append({"candidate_cost_minor": cost, "delta_minor": r["delta_minor"], "verdict": r["verdict"]})
        grid.append({"rework_minor": rework, "cells": cells})
    return {"one_way": rows, "grid": grid, "label": "synthetic · projected"}
