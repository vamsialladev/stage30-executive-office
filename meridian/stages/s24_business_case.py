"""Is it worth letting the agent send refunds? Four options, the same monthly volume, time and cash kept apart.

The first pair of numbers in every option is time: hours released are not cash until somebody uses them. The shares of
cases that become a proposal, a refund or a wrong proposal come from the measured run. The rest are assumptions in
`config/stage24.json`, each with a reason and a range.
"""

from __future__ import annotations

import json
from fractions import Fraction
from functools import lru_cache
from typing import Any

from meridian import paths
from meridian.core import scenario
from meridian.core.clock import START, iso
from meridian.core.db import Database
from meridian.core.ids import payload_hash
from meridian.stages.s23_config import benchmarks
from meridian.stages.s23_economics import cents
from meridian.stages.s24_config import config

BP = 10000
LABEL = "synthetic · projected"
TARGET_PAYBACK_MONTHS = 24


@lru_cache(maxsize=1)
def hourly() -> dict[str, Fraction]:
    """Loaded hourly cost in cents: public median wages times the public share that benefits add."""
    b, w = benchmarks(), config()["business_case"]["wage_benchmarks"]
    load = Fraction(str(b[w["loading"]]["derived"]["loaded_cost_multiplier"]))
    return {k: Fraction(str(b[w[k]]["value"]["hourly"])) * 100 * load for k in ("analyst", "reviewer")}


def shares(m: dict[str, Any]) -> dict[str, Fraction]:
    """From the measured run, as exact fractions."""
    started, q = m["t-fins"]["started"], m["proposal_quality"]
    return {"proposed": Fraction(q["proposals"], started), "wrong": Fraction(q["wrong"], started),
            "refund": Fraction(q["proposals"] - q["wrong"], started),
            "handed_over": Fraction(started - q["proposals"], started)}


def value(m: dict[str, Any], play: dict[str, Any], amounts: dict[str, int]) -> dict[str, Fraction]:
    good = [amounts[c] for c in play["proposals"] if c not in play["wrong_proposals"]]
    bad = [amounts[c] for c in play["wrong_proposals"]]
    return {"refund": Fraction(sum(good), len(good)), "split": Fraction(sum(bad), len(bad))}


def options(a: dict[str, Any], s: dict[str, Fraction], v: dict[str, Fraction]) -> dict[str, dict[str, Any]]:
    n, wage, step = a["monthly_disputes"], hourly(), config()["step_cost_minor"]
    refunds, proposals, handed, wrong = (n * s[k] for k in ("refund", "proposed", "handed_over", "wrong"))
    read = sum(step[k] for k in ("verify_identity", "investigate", "look_up_policy"))
    by_hand = a["manual_minutes_per_dispute"]
    after_hand_over = max(0, by_hand - a["minutes_saved_on_handed_over_case"])

    def one(analyst_min: Fraction, reviewer_min: Fraction, steps_minor: Fraction, fixed: int, slips: Fraction,
            splits_paid: Fraction, one_time: int) -> dict[str, Any]:
        """Wrong refunds cost what does not come back, plus the time to put them right. `slips` are sending mistakes,
        such as paying twice. `splits_paid` are refunds of payments that had already settled in two parts."""
        wrong_refunds = slips + splits_paid
        analyst_min = analyst_min + wrong_refunds * a["minutes_to_fix_wrong_payment"]
        gone = Fraction(BP - a["recovered_after_wrong_payment_bp"], BP)
        lost = (slips * v["refund"] + splits_paid * v["split"]) * gone
        time = analyst_min / 60 * wage["analyst"] + reviewer_min / 60 * wage["reviewer"]
        cash = steps_minor + fixed + lost
        return {"analyst_hours": analyst_min / 60, "reviewer_hours": reviewer_min / 60, "time_minor": time,
                "cash_minor": cash, "lost_minor": lost, "wrong_refunds": wrong_refunds, "total_minor": time + cash,
                "one_time_minor": Fraction(one_time)}

    train = a["training_hours_per_person"] * (config()["business_case"]["analysts"] * wage["analyst"]
                                              + config()["business_case"]["reviewers"] * wage["reviewer"])
    missed = wrong * Fraction(a["reviewer_miss_bp"], BP)
    people_after = (handed + wrong - missed) * after_hand_over
    paid = refunds + missed
    draft_steps = n * read + proposals * step["propose_refund"]
    manual_rate, agent_rate = (Fraction(a[k], BP) for k in ("manual_wrong_payment_bp", "agent_wrong_payment_bp"))
    return {
        "manual": one(Fraction(n * by_hand), refunds * a["review_minutes_manual"], Fraction(0), 0,
                      refunds * manual_rate, Fraction(0), 0),
        "agent_drafts": one(people_after + paid * a["minutes_to_send_a_refund"],
                            proposals * a["review_minutes_with_agent"], draft_steps, a["fixed_monthly_draft_minor"],
                            refunds * manual_rate, missed, a["one_time_draft_minor"] + train),
        "agent_sends": one(people_after, proposals * a["review_minutes_with_agent"],
                           draft_steps + paid * step["issue_refund"],
                           a["fixed_monthly_draft_minor"] + a["fixed_monthly_execute_minor"], refunds * agent_rate,
                           missed, a["one_time_draft_minor"] + a["one_time_execute_minor"] + train),
        "full_autonomy": one(handed * after_hand_over, Fraction(0), draft_steps + proposals * step["issue_refund"],
                             a["fixed_monthly_draft_minor"] + a["fixed_monthly_execute_minor"], refunds * agent_rate,
                             wrong,
                             a["one_time_draft_minor"] + a["one_time_execute_minor"] + train)}


def payback(one_time: Fraction, monthly: Fraction) -> float | None:
    return round(float(one_time / monthly), 1) if monthly > 0 else None


def compare(a: dict[str, Any], s: dict[str, Fraction], v: dict[str, Fraction]) -> dict[str, Any]:
    o = options(a, s, v)
    base = o["manual"]
    drafts = base["total_minor"] - o["agent_drafts"]["total_minor"]
    sends = o["agent_drafts"]["total_minor"] - o["agent_sends"]["total_minor"]
    extra = o["agent_sends"]["one_time_minor"] - o["agent_drafts"]["one_time_minor"]
    return {"options": o, "drafting_gain": drafts, "sending_gain": sends, "sending_one_time": extra}


def _money(o: dict[str, Any]) -> dict[str, Any]:
    return {k: round(float(x), 1) if k.endswith("hours") or k == "wrong_refunds" else cents(x) for k, x in o.items()}


def _summary(a: dict[str, Any], s: dict[str, Fraction], v: dict[str, Fraction]) -> dict[str, Any]:
    c = compare(a, s, v)
    o, base = c["options"], c["options"]["manual"]
    out = {}
    for name, x in o.items():
        saved = base["total_minor"] - x["total_minor"]
        out[name] = {**_money(x), "monthly_gain_minor": cents(saved),
                     "analyst_hours_released": round(float(base["analyst_hours"] - x["analyst_hours"]), 1),
                     "extra_reviewer_hours": round(float(x["reviewer_hours"] - base["reviewer_hours"]), 1),
                     "cash_change_minor": cents(base["cash_minor"] - x["cash_minor"]),
                     "payback_months": payback(x["one_time_minor"], saved) if name != "manual" else None}
    return {"options": out, "sending_step": {
        "monthly_gain_minor": cents(c["sending_gain"]), "one_time_minor": cents(c["sending_one_time"]),
        "payback_months": payback(c["sending_one_time"], c["sending_gain"]),
        "pays_back_in_24_months": c["sending_gain"] * TARGET_PAYBACK_MONTHS >= c["sending_one_time"],
        "meaning": "The extra gain from letting the agent send approved refunds, on top of letting it draft them."}}


def break_even(a: dict[str, Any], s: dict[str, Fraction], v: dict[str, Fraction], key: str, step: int,
               top: int) -> int | None:
    """The first value of one assumption at which the sending step pays back in 24 months, the rest unchanged."""
    for x in range(step, top + 1, step):
        c = compare({**a, key: x}, s, v)
        if c["sending_gain"] * TARGET_PAYBACK_MONTHS >= c["sending_one_time"]:
            return x
    return None


def with_split_check(s: dict[str, Fraction]) -> dict[str, Fraction]:
    """If Ledgerline flagged possible split settlements, the agent would hand those cases over instead."""
    return {**s, "proposed": s["proposed"] - s["wrong"], "handed_over": s["handed_over"] + s["wrong"],
            "wrong": Fraction(0)}


def miss_that_wipes_out_drafting(a: dict[str, Any], s: dict[str, Fraction], v: dict[str, Fraction]) -> int | None:
    """The most wrong proposals in 10,000 that may slip past reviewers while drafting still saves money, in steps of
    0.1%. One step more and it loses."""
    kept = None
    for bp in range(0, BP + 1, 10):
        if compare({**a, "reviewer_miss_bp": bp}, s, v)["drafting_gain"] <= 0:
            return kept
        kept = bp
    return None


def sensitivity(a: dict[str, Any], s: dict[str, Fraction], v: dict[str, Fraction]) -> list[dict[str, Any]]:
    rows = []
    for key, (low, high) in config()["business_case"]["ranges"].items():
        ends = {}
        for name, x in (("low", low), ("high", high)):
            c = compare({**a, key: x}, s, v)
            ends[name] = {"value": x, "drafting_gain_minor": cents(c["drafting_gain"]),
                          "sending_gain_minor": cents(c["sending_gain"]),
                          "sending_payback_months": payback(c["sending_one_time"], c["sending_gain"])}
        rows.append({"assumption": key, "planned": a[key], **ends})
    return sorted(rows, key=lambda r: -abs(r["high"]["drafting_gain_minor"] - r["low"]["drafting_gain_minor"]))


def assumptions() -> dict[str, int]:
    return dict(config()["business_case"]["assumptions"])


def store_scenario(db: Database) -> dict[str, Any]:
    """Stage 24's own assumptions, as a child of the shared baseline. The baseline itself is not touched."""
    parent = scenario.get(db, scenario.BASELINE_ID)
    a = assumptions()
    sid = f"SCN-FY27-V{payload_hash({'parent': parent['scenario_id'], 'assumptions': a})[:8].upper()}"
    scenario.store(db, {**{k: parent[k] for k in scenario.LOCKED}, "scenario_id": sid,
                        "parent_id": parent["scenario_id"], "assumptions": a}, iso(START))
    return scenario.get(db, sid)


def measured() -> dict[str, Any]:
    """The shares and average amounts the last demo saved, for the live what-if page."""
    b = json.loads((paths.reports(24) / "business_case.json").read_text(encoding="utf-8"))["measured_inputs"]
    return {k: {x: Fraction(*n) for x, n in b[k].items()} for k in ("shares", "average_minor")}


def what_if(changes: dict[str, int]) -> dict[str, Any]:
    m = measured()
    return _summary({**assumptions(), **changes}, m["shares"], m["average_minor"])


def build(m: dict[str, Any], play: dict[str, Any], amounts: dict[str, int], scenario_id: str) -> dict[str, Any]:
    a, s, v = assumptions(), shares(m), value(m, play, amounts)
    bc = config()["business_case"]
    summary, checked = _summary(a, s, v), _summary(a, with_split_check(s), v)
    hours = summary["options"]["manual"]["analyst_hours"]

    def pairs(d: dict[str, Fraction]) -> dict[str, list[int]]:
        return {k: [x.numerator, x.denominator] for k, x in d.items()}

    return {
        "scenario_id": scenario_id, "assumptions": a, "reasons": bc["reasons"], "ranges": bc["ranges"],
        "measured_inputs": {"shares": pairs(s), "average_minor": pairs(v),
                            "note": "From the measured run on synthetic cases. The mix of cases is ours."},
        "hourly_minor": {k: cents(x) for k, x in hourly().items()},
        "problem": {"monthly_disputes": a["monthly_disputes"], "analyst_hours": hours,
                    "analysts_busy": round(hours / bc["productive_hours_per_month"], 1), "analysts": bc["analysts"],
                    "cycle_days": bc["cycle_days"]},
        **summary,
        "sending_break_even": {
            "monthly_disputes": break_even(a, s, v, "monthly_disputes", 100, 20000),
            "manual_wrong_payment_bp": break_even(a, s, v, "manual_wrong_payment_bp", 5, 2000),
            "minutes_to_send_a_refund": break_even(a, s, v, "minutes_to_send_a_refund", 1, 60),
            "meaning": f"Each alone would make the sending step pay back in {TARGET_PAYBACK_MONTHS} months."},
        "drafting_break_even": {
            "reviewer_miss_bp": miss_that_wipes_out_drafting(a, s, v),
            "meaning": "If reviewers miss more than this share of wrong proposals, drafting costs more than it saves."},
        "with_split_check": {
            **{k: checked[k] for k in ("options", "sending_step")},
            "note": "The same volume if Ledgerline flags possible split settlements first. Building that check is "
                    "Ledgerline's work and its cost has not been estimated."},
        "sensitivity": sensitivity(a, s, v), "label": LABEL}
