"""The business case: what the problem costs today, what each option is worth, and what would change the answer.

Two rules shape every number here. Analyst time released is not cash until someone stops paying for it, so the two
are always shown apart. And the model's extra wrong matches are priced, not footnoted.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any

from meridian.stages import s23_economics as econ
from meridian.stages.s23_config import benchmarks, config

BP = 10000


def loaded_hourly_minor() -> Fraction:
    o = config()["operations"]
    return Fraction(o["wage_minor_per_hour"] * o["loaded_multiplier_bp"], BP)


def minutes_for(cost_minor: int) -> Fraction:
    return Fraction(cost_minor) / loaded_hourly_minor() * 60


def problem_cost(a: dict[str, Any], outcome: dict[str, Any], cohorts: dict[str, Any]) -> dict[str, Any]:
    o = config()["operations"]
    failures = Fraction(a["monthly_cases"] * (BP - a["baseline_success_bp"]), BP)
    hours = failures * minutes_for(a["rework_per_failure_minor"]) / 60
    return {"monthly_cases": a["monthly_cases"], "monthly_failures": econ.cents(failures),
            "monthly_rework_minor": econ.cents(failures * a["rework_per_failure_minor"]),
            "annual_rework_minor": econ.cents(12 * failures * a["rework_per_failure_minor"]),
            "monthly_analyst_hours": round(float(hours)),
            "analysts_needed": round(float(hours / o["productive_hours_per_month"]), 1), "analysts": o["analysts"],
            "minutes_per_failure": round(float(minutes_for(a["rework_per_failure_minor"])), 1),
            "loaded_hourly_minor": econ.cents(loaded_hourly_minor()),
            "ledger_unresolved_cases": outcome["unresolved_cases"], "ledger_cases": outcome["cases"],
            "ledger_unresolved_value_minor": outcome["unresolved_value_minor"],
            "ledger_total_value_minor": outcome["total_value_minor"],
            "registrations": cohorts["registrations"], "lost_by_week4": cohorts["lost_by_week4"],
            "label": "synthetic · projected"}


def wrong_match_handling_minor() -> int:
    return econ.cents(loaded_hourly_minor() * benchmarks()["ach_error_correction_time"]["value"] / 60)


def _option(name: str, a: dict[str, Any], lift: Fraction, cost: Fraction | int, one_time: int,
            extra_wrong: Fraction) -> dict[str, Any]:
    """`total` is before the cost of fixing extra wrong matches; `after_wrong` is after it, at the held-out rate."""
    d = econ.per_case_delta(a, lift, cost)
    n = a["monthly_cases"]
    total, cash = n * d["total"], n * d["cash"]
    wrong = n * extra_wrong
    after = total - wrong * wrong_match_handling_minor()
    return {"name": name, "lift_pp": round(float(lift * 100), 2), "cost_per_attempt_minor": round(float(cost), 2),
            "monthly_revenue_minor": econ.cents(n * d["revenue"]), "monthly_time_minor": econ.cents(n * d["time"]),
            "monthly_extra_cost_minor": econ.cents(n * d["extra_cost"]), "monthly_total_minor": econ.cents(total),
            "monthly_cash_minor": econ.cents(cash), "annual_total_minor": econ.cents(12 * total),
            "annual_cash_minor": econ.cents(12 * cash), "one_time_minor": one_time,
            "payback_months": round(float(one_time / total), 1) if total > 0 else None,
            "cash_payback_months": round(float(one_time / cash), 1) if cash > 0 else None,
            "monthly_hours_released": round(float(n * lift * minutes_for(a["rework_per_failure_minor"]) / 60)),
            "extra_wrong_matches_per_month": round(float(wrong)),
            "monthly_wrong_match_cost_minor": econ.cents(wrong * wrong_match_handling_minor()),
            "monthly_after_wrong_matches_minor": econ.cents(after),
            "payback_after_wrong_matches_months": round(float(one_time / after), 1) if after > 0 else None,
            "break_even_cost_per_wrong_match_minor": econ.cents(total / wrong) if wrong > 0 and total > 0 else None}


def onboarding_value(a: dict[str, Any], cohorts: dict[str, Any], book: dict[str, Any], target_pp: int = 10) \
        -> dict[str, Any]:
    """What a ten-point rise in week-four retention would be worth. Ten points is a target, not a forecast."""
    plan = next(p for p in book["plans"] if p["segment"] == "selfserve")
    seg = cohorts["segments"]["selfserve"]
    monthly_regs = Fraction(seg["registrations"], config()["cohorts"]["weeks"]) * 52 / 12
    extra = monthly_regs * target_pp / 100
    each = plan["contribution_after_support_per_customer_minor"]
    keep = 1 - Fraction(plan["monthly_churn_bp"], BP)
    cost = config()["change_costs"]["onboarding_experiment_minor"]
    stock = running = Fraction(0)
    payback = None
    year = Fraction(0)
    for month in range(1, 37):
        stock = stock * keep + extra
        running += stock * each
        if month == 12:
            year = running
        if payback is None and running >= cost:
            payback = month
    w4 = Fraction(seg["week4"]["numerator"], seg["week4"]["denominator"])
    per_reg = plan["acquisition_per_registration_minor"]
    return {"target_pp": target_pp, "extra_customers_per_month": round(float(extra), 1),
            "value_per_customer_month_minor": each, "first_year_minor": econ.cents(year), "one_time_minor": cost,
            "payback_months": payback, "lifetime_per_customer_minor": plan["lifetime_contribution_minor"],
            "acquisition_per_kept_now_minor": econ.cents(per_reg / w4),
            "acquisition_per_kept_target_minor": econ.cents(per_reg / (w4 + Fraction(target_pp, 100))),
            "break_even_first_year_pp": round(float(cost / (year / target_pp)), 1) if year else None,
            "label": "synthetic · projected", "status_note": "target effect, not measured yet"}


def build(a: dict[str, Any], evals: dict[str, Any], outcome: dict[str, Any], cohorts: dict[str, Any],
          book: dict[str, Any], lookalikes: dict[str, Any]) -> dict[str, Any]:
    """`lookalikes` supplies the wrong-match rate: v1.1 on held-out ledgers it was not designed on."""
    cc = config()["change_costs"]
    base, cand = evals["baseline"], evals["candidate"]
    n = base["cases"]
    share = econ.leftover_share(base)
    blended = econ.selective_cost(a, share)
    plan_lift = Fraction(a["candidate_success_bp"] - a["baseline_success_bp"], BP)
    ledger_lift = Fraction(cand["resolved"] - base["resolved"], n)
    held_out = lookalikes["business_case_rate"]
    extra_wrong = Fraction(*held_out["exact"]) / 1000
    shadow = econ.cents(a["monthly_cases"] * share * a["candidate_cost_per_attempt_minor"]
                        * Fraction(cc["shadow_weeks"] * 12, 52))
    launch_once = cc["integration_minor"] + cc["validation_minor"]
    full = a["candidate_cost_per_attempt_minor"]
    today = a["baseline_cost_per_attempt_minor"]
    routed = launch_once + shadow + cc["routing_minor"]
    options = {
        "route_today": _option("Today's model on leftovers only", a, Fraction(0), share * today, cc["routing_minor"],
                               Fraction(0)),
        "route_both": _option("New model replaces today's on leftovers", a, plan_lift, share * full, routed,
                              extra_wrong),
        "launch_planned": _option("New model on every payment, planning rates", a, plan_lift, full, launch_once,
                                  extra_wrong),
        "launch_ledger": _option("New model on every payment, measured rates", a, ledger_lift, full, launch_once,
                                 extra_wrong),
        "selective_low": _option("New model on leftovers, 5-point gain overall", a, Fraction(5, 100), blended,
                                 launch_once + shadow,
                                 extra_wrong),
        "selective_planned": _option("New model on leftovers, planning rates", a, plan_lift, blended,
                                     launch_once + shadow,
                                     extra_wrong),
        "selective_ledger": _option("New model on leftovers, measured rates", a, ledger_lift, blended,
                                    launch_once + shadow,
                                    extra_wrong)}
    minutes = []
    for m in config()["sensitivity"]["rework_minutes_tested"]:
        rework = econ.cents(loaded_hourly_minor() * m / 60)
        b = {**a, "rework_per_failure_minor": rework}
        minutes.append({"minutes": m, "rework_minor": rework, "launch_monthly_minor": econ.cents(
            a["monthly_cases"] * econ.per_case_delta(b, plan_lift, full)["total"]), "selective_monthly_minor":
            econ.cents(a["monthly_cases"] * econ.per_case_delta(b, plan_lift, blended)["total"])})
    sel = options["selective_planned"]
    conversion = [{"share_of_time_turned_into_cash_pct": p, "monthly_minor": sel["monthly_cash_minor"]
                   + econ.cents(Fraction(sel["monthly_time_minor"] * p, 100)),
                   "payback_months": round(float(Fraction(sel["one_time_minor"]) / (
                       sel["monthly_cash_minor"] + Fraction(sel["monthly_time_minor"] * p, 100))), 1)
                   if sel["monthly_cash_minor"] + Fraction(sel["monthly_time_minor"] * p, 100) > 0 else None}
                  for p in (0, 50, 100)]
    route, both = options["route_today"], options["route_both"]
    extra = blended - today
    price = a["price_per_success_minor"]
    measured_bp = round(Fraction(base["resolved"] * BP, n))
    at_ledger = {**a, "baseline_success_bp": measured_bp}
    measured_book = econ.book(at_ledger)
    measured_problem = problem_cost(at_ledger, outcome, cohorts)
    offer = econ.premium_case(a)
    levers = [{"name": "Send today's model only the leftovers", "monthly_minor": route["monthly_cash_minor"],
               "needs": "the vendor bills per call"},
              {"name": "Raise the enterprise price 20%", "monthly_minor": offer["gain_from_price_alone_minor"],
               "needs": "customers accept it. None has been asked"},
              {"name": "Then use the new model on the leftovers",
               "monthly_minor": both["monthly_cash_minor"] - route["monthly_cash_minor"],
               "needs": "the shadow test passes and wrong matches stay at today's level"}]
    fix_minutes = benchmarks()["ach_error_correction_time"]["value"]
    per_wrong = wrong_match_handling_minor()
    training = config()["operations"]
    return {
        "problem": problem_cost(a, outcome, cohorts), "options": options,
        "leftover_share": {"numerator": base["cases"] - base["decided_by_rules"], "denominator": n,
                           "rate": round(float(share), 4)},
        "gates": {
            "note": "One point across all payments is a much larger gain on the leftovers alone.",
            "cash_break_even_pp_all": round(float(extra / price * 100), 1),
            "cash_break_even_per_100_leftovers": round(float(extra / price * 100 / share), 1),
            "planned_per_100_leftovers": round(float(plan_lift * 100 / share), 1),
            "low_case_per_100_leftovers": round(float(5 / share), 1),
            "measured_per_100_leftovers": round(float(ledger_lift * 100 / share), 1),
            "leftovers_in_shadow": econ.cents(a["monthly_cases"] * share * Fraction(cc["shadow_weeks"] * 12, 52))},
        "one_time": {"integration_minor": cc["integration_minor"], "validation_minor": cc["validation_minor"],
                     "shadow_model_calls_minor": shadow, "routing_minor": cc["routing_minor"],
                     "note": "The shadow test pays for validation and model calls. Integration is paid only if it "
                             "passes."},
        "at_measured_rates": {"baseline_success_bp": measured_bp,
                              "monthly_failures": measured_problem["monthly_failures"],
                              "monthly_analyst_hours": measured_problem["monthly_analyst_hours"],
                              "operating_result_minor": measured_book["operating_result_minor"],
                              "note": "The test ledger is harder than the planning mix: it holds more payments that "
                                      "nobody could match alone."},
        "path_to_break_even": {"gap_minor": -book["operating_result_minor"], "levers": levers,
                               "total_minor": sum(x["monthly_minor"] for x in levers)},
        "blended_cost_minor": round(float(blended), 2),
        "ceiling": {"numerator": base["ceiling_cases"], "denominator": n,
                    "rate": round(base["ceiling_cases"] / n, 4),
                    "note": "Share of cases any matcher could finish alone. In the rest the settlement is missing or "
                            "two candidates are identical."},
        "wrong_match": {"extra_per_1000": round(float(extra_wrong * 1000), 1),
                        "handling_minutes": fix_minutes, "handling_cost_minor": per_wrong,
                        "monthly_handling_minor": econ.cents(a["monthly_cases"] * extra_wrong * per_wrong),
                        "source": held_out["source"],
                        "with_twin_control_on_both_per_1000": held_out["with_twin_control_on_both"],
                        "note": "Measured on held-out lookalike shapes that matcher v1.1 was not designed on. They "
                                "were planted, so the rate tests the controls. It is not a forecast. The twin control "
                                "would lower it, but is not credited here. The handling time is a public expert "
                                "estimate for correcting an ACH payment error."},
        "rework_minutes": minutes, "cash_conversion": conversion,
        "shadow_test": {"weeks": cc["shadow_weeks"], "model_cost_minor": shadow,
                        "validation_minor": cc["validation_minor"], "total_minor": shadow + cc["validation_minor"]},
        "onboarding": onboarding_value(a, cohorts, book),
        "ask_minor": shadow + cc["validation_minor"] + cc["onboarding_experiment_minor"],
        "people": {"analysts": training["analysts"], "reviewers": training["reviewers"],
                   "training_hours": (training["analysts"] + training["reviewers"])
                   * training["training_hours_per_person"],
                   "training_cost_minor": econ.cents(loaded_hourly_minor() * (training["analysts"]
                                                                             + training["reviewers"])
                                                     * training["training_hours_per_person"]),
                   "hours_released_if_piloted": sel["monthly_hours_released"],
                   "analysts_equivalent": round(sel["monthly_hours_released"]
                                                / training["productive_hours_per_month"], 1)},
        "label": "synthetic · projected"}
