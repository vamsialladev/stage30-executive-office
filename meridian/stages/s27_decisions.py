"""Stage 27's evidence and its four decisions. Every figure comes from the run."""

from __future__ import annotations

from typing import Any

from meridian.core import decisions, evidence, labels, scenario
from meridian.core.ids import make_id
from meridian.core.money import fmt
from meridian.stages.s27_config import DISCLOSURE, SOFTWARE, config

DATE, REVIEW, ENDS = "2027-01-05", "2027-04-07", "2027-07-05T00:00:00Z"
STATUS = (
    "Recommendation drafted by an AI assistant from a plan that the owner of this project approved on "
    "2026-12-25. The wording is pending the owner's review. The simulated approvals inside the demo run are "
    "scripted. No independent person has reviewed it."
)
ROLES = {
    "recommender": "the AI assistant that drafted it, as head of platform (simulated)",
    "approver": "CFO (simulated)",
    "operator": "Platform operations lead (simulated)",
    "appeal_owner": "CTO (simulated)",
    "expiry": ENDS,
    "review_date": REVIEW,
    "approval_status": STATUS,
}


def usd(minor: int) -> str:
    return fmt(minor, 0)


def store_evidence(s: Any, r: dict[str, Any], rev: str) -> None:
    def ev(n: int, method: str, num: Any, den: Any, unit: str, limits: str, artifact: str, status: str) -> None:
        note = {"note": labels.ASSUMPTION} if status == "unverified" else {}
        evidence.store(
            s.db,
            {
                **note,
                "evidence_id": make_id("EV", 270000 + n),
                "stage": 27,
                "source": "python -m meridian demo --stage 27",
                "method": method,
                "numerator": num,
                "denominator": den,
                "unit": unit,
                "limitations": limits,
                "date": DATE,
                "permission": "public-safe",
                "artifact": f"reports/stage-27/{artifact}.json",
                "origin": "synthetic",
                "status": status,
                "data_version": s.data_version(),
                "policy_version": config()["policy_version"],
                "code_version": rev,
                "model_version": None,
                "expires_at": ENDS,
            },
        )

    today, after = ({o["option"]: o for o in r[k]["options"]} for k in ("today", "after"))
    made = "From made-up prices and volumes. No vendor was asked."
    ev(
        1,
        "Yearly cost of option D against the budget, today",
        today["D"]["total_minor"],
        r["today"]["budget_minor"],
        "US cents",
        made,
        "options",
        "projected",
    )
    ev(
        2,
        "Yearly cost of the cheapest good enough option against the lower budget, prices up 75%",
        after["E"]["total_minor"],
        r["after"]["budget_minor"],
        "US cents",
        made,
        "options",
        "projected",
    )
    ev(
        3,
        "Yearly cost of option D, before and after the price rise",
        after["D"]["total_minor"],
        today["D"]["total_minor"],
        "US cents",
        made,
        "options",
        "projected",
    )
    ev(
        4,
        "Quality of option E on critical tasks",
        config()["options"]["E"]["critical_bp"],
        10_000,
        "basis points",
        "An input, not a test result. Our own small classifier was tested and is a different thing.",
        "options",
        "unverified",
    )
    ev(
        5,
        "Quality of option F on critical tasks, as Stage 29 counted it",
        config()["options"]["F"]["critical_bp"],
        10_000,
        "basis points",
        "The answers behind it are made up, and Stage 29 says so.",
        "options",
        "unverified",
    )
    for n, arm in ((6, "rules"), (7, "local"), (8, "rules_local")):
        a = next(x for x in r["bench"]["arms"] if x["arm"] == arm)
        ev(
            n,
            f"{a['name']} on the shared held-out payments",
            a["overall"]["right"],
            a["overall"]["of"],
            "answers right",
            f"Synthetic payments, most of them made by the author of the rule. {SOFTWARE}.",
            "benchmark",
            "measured",
        )
    with_, without = r["outage"]["drills"]
    ev(
        11,
        "Payments that the rules left open",
        r["share"]["undecided"],
        r["share"]["of"],
        "held-out payments",
        "The author chose the mix of cases. It is not the mix of a real month.",
        "benchmark",
        "measured",
    )
    ev(
        9,
        "Minutes without the outside model, with capacity reserved elsewhere",
        with_["minutes_away"],
        with_["goal"]["back_within_minutes"],
        "minutes",
        "Sum of made-up step times on a simulated clock.",
        "outage",
        "projected",
    )
    ev(
        10,
        "Accepted tasks that were lost in both drills",
        with_["lost"] + without["lost"],
        with_["accepted"] + without["accepted"],
        "tasks",
        "A real file and one planned restart, on one computer.",
        "outage",
        "measured",
    )


def record(s: Any, r: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    t, a = ({o["option"]: o for o in r[k]["options"]} for k in ("today", "after"))
    x, move, seats, sh = r["stress_test"], r["move"], r["seats"], r["share"]
    arms = {b["arm"]: b for b in r["bench"]["arms"]}

    def add(n: int, scenario_id: str, **body: Any) -> None:
        out.append(
            decisions.record(
                s.db,
                {
                    "decision_id": make_id("DEC", 270000 + n),
                    "stage": 27,
                    "tenant": "t-etec",
                    "scenario_id": scenario_id,
                    "disclosure": DISCLOSURE,
                    **ROLES,
                    **body,
                },
            )
        )

    def option(rows: dict[str, Any], k: str, chosen: bool = False) -> dict[str, Any]:
        o = rows[k]
        why = (
            "; ".join(o["misses"])
            if o["misses"]
            else (
                "good enough and inside the budget"
                if chosen
                else f"good enough and inside the budget, {usd(o['total_minor'] - rows['D']['total_minor'])} more than D"
                if o["fits"]
                else f"good enough, {usd(o['over_minor'])} over the budget"
            )
        )
        return {
            "name": f"{k}. {o['name']}, {usd(o['total_minor'])}",
            "chosen": chosen,
            "reason": f"{why[0].upper()}{why[1:]}.",
        }

    months = f"{move['months_x10'] / 10:g}"
    add(
        1,
        scenario.GROUP_ID,
        question="Which way of serving is good enough and costs least today?",
        alternatives=[option(t, k, k == "D") for k in t],
        evidence_ids=["EV-270001", "EV-270005", "EV-270006", "EV-270011"],
        recommendation="Send easy tasks through rules and the rest to an outside model (option D).",
        rationale=f"It costs {usd(t['D']['total_minor'])} a year against a budget of {usd(r['today']['budget_minor'])}"
        ". Three cheaper options miss the quality floor. Option F has the best average and still gets 2 of 10 "
        "critical cases wrong. The answer turns when more than "
        f"{r['share']['break_even_bp'] / 100:.1f}% of the tasks go out: then option E costs less. The plan "
        f"assumes {r['share']['planned_bp'] / 100:g}%. In our benchmark the rules left {r['share']['undecided']} "
        f"of {r['share']['of']} payments open, but we chose that mix ourselves. So count the real share first. "
        f"The reserve in DEC-270004 is not in this figure. With it, option D costs {usd(sh['with_reserve_minor'])}, its lead "
        f"over option E falls from {usd(sh['lead_minor'])} to {usd(sh['lead_with_reserve_minor'])}, and the answer "
        f"already turns at {sh['break_even_with_reserve_bp'] / 100:.1f}%.",
        dissent="The CFO's analyst wanted option F, because it fits the budget and has the best average. The answer: "
        "the average hides the cases that matter most.",
        customer_impact="No change in quality. Critical disputes stay with the version that got them right.",
        rollback_trigger="Stage 29 withdraws the version in use, the yearly forecast passes the budget, or more than "
        f"{r['share']['break_even_bp'] / 100:.1f}% of the real tasks go to the outside model.",
    )
    add(
        2,
        x["scenario_id"],
        question="Prices rise 75% and the budget falls 20%. What still works?",
        alternatives=[
            {
                "name": f"E. Serve it ourselves and ask for {usd(r['after']['short_by_minor'])} more a year",
                "chosen": True,
                "reason": f"The least that keeps the quality. It also needs {usd(move['once_minor'])} once.",
            },
            {
                "name": "D. Stay and pay",
                "chosen": False,
                "reason": f"{usd(a['D']['over_minor'])} over the budget, every year.",
            },
            {"name": "F. Take the cheaper model", "chosen": False, "reason": "It fits, and Stage 29 refused it."},
            {
                "name": "Lower the quality floor",
                "chosen": False,
                "reason": "The floor protects customers. It does not move because money is short.",
            },
        ],
        evidence_ids=["EV-270002", "EV-270003", "EV-270004", "EV-270007", "EV-270008"],
        recommendation=f"If it happens, nothing fits. Ask for {usd(r['after']['short_by_minor'])} more a year and "
        f"{usd(move['once_minor'])} once, and move to local serving after it passes the quality test.",
        rationale=f"Option D would cost {usd(a['D']['total_minor'])} and option E {usd(a['E']['total_minor'])}"
        f", against {usd(r['after']['budget_minor'])}. The move saves {usd(move['saves_a_year_minor'])} a year and pays "
        f"back in {months} months, or in {move['months_x10_with_exit_cost'] / 10:g} if leaving the vendor also costs what the "
        f"exit plan says. A move on the first day would save {usd(move['first_year_saving_minor'])} in the first year. Staying "
        f"would take {seats['today'] - seats['after_the_price_rise']} of the {seats['today']} seats in Stage 25's plan. "
        "Moving would take none.",
        dissent=f"The platform operations lead does not believe the quality figure of option E, because it is an "
        "input. "
        f"Our own small classifier got {arms['local']['overall']['right']} of {arms['local']['overall']['of']} "
        "right, which is under the floor. The answer: agreed. The money is asked for now, "
        "and the move waits for a test by Stage 29.",
        customer_impact="None until the move. After it, the same floor holds.",
        rollback_trigger="Local serving misses either floor on at least 73 critical cases, or costs more than "
        "option D.",
    )
    add(
        3,
        scenario.GROUP_ID,
        question="May the cheaper model be used, because it is right more often?",
        alternatives=[
            {"name": "No", "chosen": True, "reason": "Critical tasks 80%, and 95% is needed. Stage 29 refused it."},
            {
                "name": "Yes, for small payments only",
                "chosen": False,
                "reason": "Nobody tested that split. It would need its own verdict from Stage 29.",
            },
            {
                "name": "Yes, a person checks 5% anyway",
                "chosen": False,
                "reason": "Those 5% are not chosen by risk, so most errors would pass.",
            },
        ],
        evidence_ids=["EV-270005"],
        recommendation="Do not use the cheaper model.",
        rationale=f"It would save {usd(t['D']['total_minor'] - t['F']['total_minor'])} a year. Cost is not a reason to "
        "go below the floor.",
        dissent="Head of platform (simulated): the saving would pay for the reserve in DEC-270004. The answer: ask for "
        "that money openly.",
        customer_impact="Customers with large disputes keep the version that got those cases right.",
        rollback_trigger="Nothing to roll back. It opens again with a verdict from Stage 29.",
    )
    o, rows = r["outage"], {y["id"]: y for y in r["sourcing"]["rows"]}
    cost = rows["alder"]["reserved_capacity_minor"]
    room = r["today"]["budget_minor"] - t["D"]["total_minor"]
    add(
        4,
        scenario.GROUP_ID,
        question="Should we pay for capacity that waits for an outage?",
        alternatives=[
            {
                "name": f"Reserve it, {usd(cost)} a year",
                "chosen": True,
                "reason": f"Back in {o['drills'][0]['minutes_away']} minutes, and the goal is "
                f"{o['goal']['back_within_minutes']}.",
            },
            {
                "name": "Do not reserve it",
                "chosen": False,
                "reason": f"Back in {o['drills'][1]['minutes_away']} minutes. That misses the goal.",
            },
            {
                "name": "Buy from Birch Compute, which costs less",
                "chosen": False,
                "reason": rows["birch"]["why_out"] + ".",
            },
        ],
        evidence_ids=["EV-270009", "EV-270010"],
        recommendation="Reserve capacity for the outside model.",
        rationale=f"Today's plan leaves {usd(room)} of the budget, so it fits. After a price rise of 75% it would not. "
        f"It takes most of option D's lead over option E: {usd(sh['lead_with_reserve_minor'])} a year is left. "
        f"Critical work needs {o['by_hand']['people']} people by hand meanwhile.",
        dissent="The CFO asks whether an hour matters. The answer: nobody has measured what an hour costs. The goal is "
        "a proposal, and it stands in the configuration.",
        customer_impact="A late answer instead of a lost one. Critical cases get a person.",
        rollback_trigger="Two quarters in which it was not used, or a vendor that promises the same at no cost.",
    )
    return out
