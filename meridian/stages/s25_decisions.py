"""The four decisions, written from the plan's own figures so the words cannot drift from the numbers."""

from __future__ import annotations

from collections import Counter
from typing import Any

from meridian.core.money import fmt
from meridian.stages.s25_budget import roster
from meridian.stages.s25_config import LATER, MARGIN, QUARTER_START, config

IDS = ("DEC-250001", "DEC-250002", "DEC-250003", "DEC-250004")
EXPIRY, REVIEW = "2027-07-01T00:00:00Z", "2027-04-01"


def usd(minor: int) -> str:
    return fmt(minor, 0)


def both(c: dict[str, Any]) -> str:
    return f"{usd(c['full_year']['total_minor'])} in a full year and {usd(c['this_year']['total_minor'])} this year"


def moved(plan: dict[str, Any]) -> str:
    text = [f"{k} to {'after FY2027' if q == LATER else f'Q{q}'}" for k, q in plan["moved"].items()]
    return ", ".join(text) or "nothing moves"


def when(plan: dict[str, Any], objective: str) -> str:
    q = next(o["quarter"] for o in plan["objectives"] if o["objective_id"] == objective)
    return str(q) if q == LATER else f"in Q{q}"


def help_needed(cover: dict[str, dict[str, Any]]) -> str:
    return (
        "; ".join(
            f"{k}: " + " and ".join(f"{w:g} {config()['skills'][s]} weeks" for s, w in v.items())
            for k, v in cover.items()
        )
        or "none"
    )


def unassigned(plan: dict[str, Any], quarter: int) -> tuple[int, int]:
    """Engineer-weeks with no listed work, and all engineer-weeks, in one quarter."""
    skills = plan["quarters"][quarter - 1]["skills"].values()
    return round(sum(s["free_weeks"] for s in skills)), round(sum(s["gross_weeks"] for s in skills))


def waves(x: dict[str, int]) -> str:
    hires = Counter(r["starts"] for r in roster(x) if r["starts"] > 1)
    return (
        ", then ".join(
            f"{n} on {QUARTER_START[q]}" if q in QUARTER_START else f"{n} next year" for q, n in sorted(hires.items())
        )
        or "none"
    )


def _different(options: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The chosen option comes first. Another option with the same cost is the same plan, so it is left out."""
    cost = options[0]["reason"].split(" this year")[0]
    return [options[0], *(o for o in options[1:] if o["reason"].split(" this year")[0] != cost)]


def bodies(f: dict[str, Any], ev: dict[str, str]) -> dict[str, dict[str, Any]]:
    """`f` holds the worked-out plans, and `ev` the evidence IDs by name."""
    fund, forty, freeze, taught, acq = f["fund"], f["forty"], f["freeze"], f["freeze_taught"], f["acquisition"]
    n, limit = fund["costs"]["full_year"]["seats"], usd(fund["costs"]["ceiling_minor"])
    left = forty["costs"]["full_year"]["left_minor"]
    over = usd(abs(left)) + (" under" if left >= 0 else " over")
    needed, idle = f["needed"]["costs"], unassigned(fund["plan"], 4)
    cases = {r["change"]: r["fewest_seats"] for r in f["sensitivity"]["objectives"]}
    more, changed = cases["Objectives take 10% more"], f["sensitivity"]["rows_where_seat_40_changes_an_objective"]
    total = {k: usd(v["total_minor"]) for k, v in acq["integration"].items()}
    joint, qa = acq["with_our_plan"], freeze["plan"]["quarters"][1]["skills"]["qa"]
    return {
        "DEC-250001": {
            "question": "How many positions do we fund, and how fast?",
            "alternatives": _different(
                [
                    {
                        "name": f"Fund {n} positions, hired in waves"
                        if waves(fund["inputs"]) != "none"
                        else f"Fund {n} positions",
                        "chosen": True,
                        "reason": f"It costs {both(fund['costs'])}, {'inside' if fund['costs']['fits'] else 'over'} the {limit} full-year ceiling.",
                    },
                    {
                        "name": "Fund 40 positions",
                        "chosen": False,
                        "reason": f"It costs {both(forty['costs'])}. The full year is {over} the {limit} ceiling. The 40th "
                        f"seat changed an objective in {changed} of {len(cases)} cases.",
                    },
                    {
                        "name": f"Fund {needed['full_year']['seats']} positions and stop",
                        "chosen": False,
                        "reason": f"It costs {both(needed)}, and it keeps the same dates for the listed work. It leaves little "
                        f"margin: if objectives take 10% more work, that needs {more} seats.",
                    },
                    {
                        "name": "Stay at 12",
                        "chosen": False,
                        "reason": f"It costs {both(freeze['costs'])}. These move: {moved(freeze['plan'])}.",
                    },
                    {
                        "name": "Cut vendor spending to pay for the 40th seat",
                        "chosen": False,
                        "reason": "Nobody has found the cuts yet.",
                    },
                ]
            ),
            "recommendation": f"Fund up to {n} positions in waves: {waves(fund['inputs'])}. Release each wave after the first "
            "only for named work.",
            "rationale": "The ceiling limits the full-year cost, because every seat must still be paid for next year. This "
            f"year's lower cost is not room for one more seat. {n} is the most this plan may fund, not what the listed work needs: "
            f"in the fourth quarter {idle[0]} of {idle[1]} engineer-weeks have no work assigned.",
            "dissent": "The CTO wanted all 40, because the overrun is small. Answer: the reserve is not a hiring fund. "
            "The 40th seat can come back when vendor spending falls.",
            "rollback_trigger": "The full-year cost passes the ceiling, or a vendor price rises. Stop the next wave.",
            "conditions": [
                "The first wave goes ahead once the plan is approved",
                "Each later wave needs an owner and named work for its seats, reviewed a month before it starts",
            ],
            "evidence_ids": [ev["forty"], ev["fund"], ev["needed"], ev["sensitivity"]],
        },
        "DEC-250002": {
            "question": "What do we do if hiring freezes at 12, or two senior engineers leave?",
            "alternatives": [
                {
                    "name": "Keep every critical test, delay other work in a fixed order, and agree QA help in advance",
                    "chosen": True,
                    "reason": f"The three critical tests stay in their quarter. Work that moves: "
                    f"{moved(freeze['plan'])}.",
                },
                {
                    "name": "Cut test time to keep the dates",
                    "chosen": False,
                    "reason": "The critical tests protect guest balances. They are not spare capacity.",
                },
                {
                    "name": "Keep every date and work longer hours",
                    "chosen": False,
                    "reason": "The plan would depend on overtime. That hides the shortage and wears people out.",
                },
            ],
            "recommendation": "Keep the critical tests. Move the rest in order. Offer one data seat backend training, by "
            f"choice. If it works, wave 2 of the migration finishes {when(taught['plan'], 'OBJ-06')} instead of "
            f"{when(freeze['plan'], 'OBJ-06')}.",
            "rationale": f"In a freeze, the critical tests need {qa['protected_test_weeks']:g} QA weeks in the second quarter, and "
            f"{qa['gross_weeks'] - qa['run_weeks']:g} are free. If work takes {freeze['plan']['standby_pct']}% longer, the outside "
            f"help they need is: {help_needed(freeze['plan']['standby'])}. {MARGIN.format(freeze['plan']['standby_pct'])} "
            "The price of help is not known.",
            "dissent": "The HR partner did not want anybody retrained without a choice. Answer: the person in the seat may "
            "decline, and the plan then uses the slower dates.",
            "rollback_trigger": "A critical test is short of people, or the freeze ends. Work out the plan again.",
            "conditions": [
                "QA help is agreed before the freeze starts",
                "Retraining is offered, never assigned",
                "Training counts only after proficiency is shown",
            ],
            "evidence_ids": [ev["freeze"], ev["tests"], ev["sensitivity"]],
        },
        "DEC-250003": {
            "question": "Who owns each critical service, and who backs it up?",
            "alternatives": [
                {
                    "name": "Name an owner and a different backup for all five now",
                    "chosen": True,
                    "reason": "The identity service started with no backup. One departure would have left it with nobody.",
                },
                {
                    "name": "Name backups only when somebody resigns",
                    "chosen": False,
                    "reason": "A handover after the resignation has no time for a succession exercise.",
                },
            ],
            "recommendation": "Approve the named owners and backups, and run a succession exercise for each backup.",
            "rationale": "Being named is not being ready. A backup is ready only after running the service without the owner.",
            "dissent": "The platform lead worries that backup work lands on the same few seats. Answer: a seat owns at most "
            "one service and backs up at most two.",
            "rollback_trigger": "An owner or a backup leaves or changes role.",
            "evidence_ids": [ev["cover"]],
        },
        "DEC-250004": {
            "question": f"How do we bring in {acq['engineers']} acquired engineers?",
            "alternatives": [
                {
                    "name": "A separate budget line and a 100-day plan",
                    "chosen": True,
                    "reason": f"With our plan the cost is {usd(joint['full_year_minor'])} in a full year and "
                    f"{usd(joint['this_year_minor'])} this year, against a ceiling of {limit}.",
                },
                {
                    "name": "Take them into the current budget",
                    "chosen": False,
                    "reason": "It does not fit, in a full year or this year.",
                },
                {
                    "name": "Leave the team as it is",
                    "chosen": False,
                    "reason": f"{acq['services_without_documents']} of its {acq['services']} critical services has no "
                    "instructions, so nobody else could run it.",
                },
            ],
            "recommendation": f"Approve a separate line. Plan {total['low']} to {total['high']} for the one-time integration, "
            f"with {total['mid']} in the middle.",
            "rationale": "Continuity comes first: owners, backups and the missing instructions, before any change of "
            "structure.",
            "dissent": "The finance partner says the outside-advice figures rest on nothing. Agreed: ask for quotes before "
            "the line is approved.",
            "rollback_trigger": "Spending passes the high figure, or a service fails its day-100 recovery drill.",
            "evidence_ids": [ev["acquisition"], ev["organization"]],
        },
    }
