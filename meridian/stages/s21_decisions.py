"""Stage 21's evidence and its four decisions. Every figure comes from the run."""

from __future__ import annotations

from typing import Any

from meridian.core import decisions, evidence, labels, scenario
from meridian.core.ids import make_id
from meridian.core.money import fmt
from meridian.stages.s21_config import DISCLOSURE, config

DATE, REVIEW, ENDS = "2027-01-06", "2027-04-07", "2027-07-06T00:00:00Z"
STATUS = ("Recommendation drafted by an AI assistant from a plan that the owner of this project approved on 2026-12-25. The wording is "
          "pending the owner's review. The simulated approvals inside the demo run are scripted. No independent person has reviewed it.")
ROLES = {"recommender": "the AI assistant that drafted it, as Chief AI Officer (simulated)",
         "approver": "investment committee, chaired by the CFO (simulated)", "operator": "Transformation director (simulated)",
         "appeal_owner": "Board chair (simulated)", "expiry": ENDS, "review_date": REVIEW, "approval_status": STATUS}


def usd(minor: int) -> str:
    return fmt(minor, 0)


def pc(bp: int) -> str:
    return f"{bp / 100:g}%"


def store_evidence(s: Any, r: dict[str, Any], rev: str) -> None:
    def ev(n: int, method: str, num: Any, den: Any, unit: str, limits: str, artifact: str, status: str = "projected") -> None:
        evidence.store(s.db, {
            **({"note": labels.ASSUMPTION} if status == "unverified" else {}), "evidence_id": make_id("EV", 210000 + n), "stage": 21,
            "source": "python -m meridian demo --stage 21", "method": method, "numerator": num, "denominator": den, "unit": unit,
            "limitations": limits, "date": DATE, "permission": "public-safe", "artifact": f"reports/stage-21/{artifact}.json",
            "origin": "synthetic", "status": status, "data_version": s.inputs(r["serving"]), "policy_version": config()["policy_version"],
            "code_version": rev, "model_version": None, "expires_at": ENDS})
    made = "All 50 proposals are made up. The author chose eight of them so that the cut has something to show."
    g, a, b, k = r["bridge"], r["before"], r["after"], r["claim"]
    ev(1, "Modelled first-year cash of the hotel pilot against its cost", g["modelled_cash_minor"], g["cost_minor"], "US cents",
       "One year, not discounted. Nobody has seen an invoice for a saving.", "pilot")
    ev(2, "Proposals funded at the lower ceiling", b["count"]["funded"], len(b["rows"]), "proposals", made, "portfolio")
    ev(3, "Money for the funded proposals against the lower ceiling", b["funded_minor"], b["ceiling_minor"], "US cents", made, "portfolio")
    ev(4, "Five-year value of the funded proposals, after and before the cut", b["npv_minor"], a["npv_minor"], "US cents at 10%", made, "portfolio")
    same = sum(w["cancelled"] == ["P-08"] and w["blocked"] == ["P-06"] for w in r["weights"])
    f = r["platform_first"]
    ev(10, "Five-year value if P-07 and P-06 go first, against the list by points", f["npv_minor"], b["npv_minor"], "US cents at 10%",
       "Both values rest on made-up benefits, and the author chose the numbers of P-06 and P-07.", "portfolio")
    m = r["best_by_value"]
    ev(11, "Five-year value of the best list by value alone, against the list by points", m["npv_minor"], b["npv_minor"], "US cents at 10%",
       "An exact search over made-up benefits.", "portfolio")
    g2 = r["monthly"]
    ev(12, "Modelled first-year cash of the pilot with the monthly counts of users, against its cost", g2["modelled_cash_minor"], g["cost_minor"], "US cents",
       "The monthly counts are inputs too. Nobody was counted.", "pilot")
    ev(5, "Sets of weights that cancel P-08 and block P-06", same, len(r["weights"]), "sets of weights",
       "The author chose the sets too.", "portfolio")
    ev(6, "Cash in the sponsor's claim against the money spent", k["cash_minor"], k["spent_minor"], "US cents", "A made-up claim.", "pilot")
    ev(7, "Five-year value lost by Stage 27's price rise", r["price_rise"]["npv_minor"], b["npv_minor"], "US cents at 10%",
       "It uses Stage 27's ledger entry once. The price is made up.", "portfolio")
    ev(8, "People who use the pilot, of those who may", g["active"], g["people"], "people", "An input. Nobody was counted.", "adoption", "unverified")
    ev(9, "Documents that confirm a saving, six days into the first quarter", 0, 1, "documents, of at least one", "Made-up world: none was entered.", "pilot", "measured")


def record(s: Any, r: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    g, half, a, b, k, q = r["bridge"], r["bridge_at_half"], r["before"], r["after"], r["claim"], r["review"]
    row = {x["id"]: x for x in b["rows"]}
    years, f, m, m2 = r["roadmap"]["years"], r["platform_first"], r["best_by_value"], r["best_without_platform"]
    slow, slow_half, p8 = r["monthly"], r["monthly_at_half"], row["P-08"]

    def add(n: int, scenario_id: str, **body: Any) -> None:
        out.append(decisions.record(s.db, {"decision_id": make_id("DEC", 210000 + n), "stage": 21, "tenant": "t-group",
                                           "scenario_id": scenario_id, "disclosure": DISCLOSURE, **ROLES, **body}))

    def option(name: str, reason: str, chosen: bool = False) -> dict[str, Any]:
        return {"name": name, "chosen": chosen, "reason": reason}
    base, tested = scenario.GROUP_ID, r["cut"]["scenario_id"]
    add(1, base, question="Should the hotel assistant go to more hotels?",
        alternatives=[option("Keep the pilot as it is until Finance has seen documents", "No dollar is verified yet.", True),
                      option("Expand now", f"The model says the first year loses {usd(-g['first_year_minor'])}."),
                      option("Stop the pilot", "One quarter is too short to know, and the staff use it.")],
        evidence_ids=["EV-210001", "EV-210008", "EV-210009", "EV-210012"],
        recommendation="Do not expand the hotel assistant yet.",
        rationale=f"It frees {g['hours']:,} hours a year. They are worth {usd(g['time_value_minor'])}, and that is time, not cash. If "
        f"{pc(g['cash_bp'])} of it becomes cash, that is {usd(g['modelled_cash_minor'])} against a cost of {usd(g['cost_minor'])}, a first-year return of "
        f"{pc(g['roi_bp'])}. It breaks even at {g['break_even_cash_bp_x100'] / 10000:.2f}%. These figures count all {g['active']:,} users from the first day, "
        f"which is generous. With the monthly counts it is {slow['hours']:,} hours and {pc(slow['roi_bp'])}. By 31 March the plan expects "
        f"{usd(q['forecast_to_date_minor'])}. Today is {q['held_on']}, and Finance has seen no document.",
        dissent=f"The Hospitality lead says that half of the time will become cash, which gives {pc(half['roi_bp'])}. The answer: with the monthly counts "
        f"even that is {pc(slow_half['roi_bp'])}. Show one document that spending stopped, and we look again.",
        customer_impact="None. The hotels in the pilot keep the assistant.",
        rollback_trigger="Verified cash stays below half of the forecast at two reviews in a row. Then the pilot itself is in question.")
    add(2, tested, question="Which proposals keep their money after a 30% cut?",
        alternatives=[option(f"Go down the ranking and fund what fits: {b['count']['funded']} of {len(b['rows'])}", "One rule for everybody, with a reason for each loss.", True),
                      option("Take 30% from every proposal", "Then nobody can finish, and the mandatory controls lose money too."),
                      option("Fund P-06 without P-07", r["cut"]["forecasting_alone"]),
                      option("Fund P-07 and P-06 first", f"On paper this is worth {usd(f['npv_change_minor'])} more over five years. It stops {len(f['stops'])} proposals with a better place than P-07, "
                      "and all of the extra value depends on one platform that does not exist yet."),
                      option("Take the list with the highest five-year value", f"{m['funded']} proposals, and {usd(m['npv_change_minor'])} more over five years. Without P-06 and P-07 it is still {usd(m2['npv_change_minor'])} more. "
                      "It gives no points for fit, readiness or low risk, and the value rests on forecasts that nobody has checked.")],
        evidence_ids=["EV-210002", "EV-210003", "EV-210004", "EV-210005", "EV-210007", "EV-210010", "EV-210011"],
        recommendation=f"Fund {b['count']['funded']} proposals for {usd(b['funded_minor'])}.",
        rationale=f"Their value over five years falls from {usd(a['npv_minor'])} to {usd(b['npv_minor'])}. {len(b['loses'])} proposals lose their money. "
        f"P-06, {row['P-06']['name'].lower()}, is number {row['P-06']['rank']} and loses, because the platform it needs is number {row['P-07']['rank']} and does not fit. "
        f"Stage 27's price rise would take {usd(-r['price_rise']['npv_minor'])} more, and the same proposals would stay funded.",
        dissent="The Commerce lead wanted P-06 funded alone. The answer: without the platform it has no data to work on. The board let the decision stand. "
        f"The stronger objection is about the rule. The best list by value is worth {usd(m['npv_change_minor'])} more on paper, and {usd(m2['npv_change_minor'])} of that needs no new platform. "
        f"The rule counts value for only 30 of 100 points. It funds {', '.join(x['id'] for x in r['funded_below_zero'])}, which never pay back in five years, and it cancels P-08, which does. "
        "The committee may change single proposals with an override, or ask for other weights.",
        customer_impact="Better stock forecasts come later. Nothing that customers use today is switched off.",
        rollback_trigger="The ceiling changes, a running cost changes, or a funded proposal misses two milestones. Then the list is worked out again.")
    gone = config()["written_off"]["P-08"]
    add(3, tested, question="What happens to the call-centre bot upgrade, which has already started?",
        alternatives=[option("Cancel it", f"It is number {row['P-08']['rank']}, and money already spent is no reason to spend more.", True),
                      option("Pause it for a year", "The old bot changes meanwhile, so most of the work would be done twice."),
                      option("Finish it because it has started", f"It would pay: {usd(p8['npv_minor'])} over five years, with the money back in {p8['payback_months']} months. It has the lowest place of the started projects.")],
        evidence_ids=["EV-210003", "EV-210005"],
        recommendation="Cancel P-08 and write off what was spent.",
        rationale=f"{usd(gone)} is written off (made up). The {usd(row['P-08']['cost_minor'])} it still asked for goes to work with a higher place. That is a choice for the rule and against {usd(p8['npv_minor'])} of value. The result is the "
        f"same with all {len(r['weights'])} sets of weights we tried.",
        dissent=f"The Hospitality lead says that the project pays for itself, while {', '.join(x['id'] for x in r['funded_below_zero'])} are funded and do not. That is true. The answer: they have more points for fit, "
        "readiness and low risk, and one rule holds for everybody.",
        customer_impact="Guests keep the old bot. Guest request drafts (P-05) stay funded.",
        rollback_trigger="None. A new proposal can compete next year.")
    add(4, base, question=f"A sponsor claims {usd(k['claimed_minor'])} of benefit on {usd(k['spent_minor'])}. Do we count it?",
        alternatives=[option("Send it back to be split", "Time, cash and revenue each need an owner.", True),
                      option("Count all of it", f"Only {usd(k['cash_minor'])} is supported as cash."),
                      option("Count nothing", "The supported part is real enough to keep.")],
        evidence_ids=["EV-210006"],
        recommendation=f"Count {usd(k['cash_minor'])} and send {usd(k['unsupported_minor'])} back.",
        rationale=f"The claim looks like a return of {pc(k['claimed_roi_bp'])}. On the cash alone it is {pc(k['cash_roi_bp'])}.",
        dissent="The sponsor says that productivity is real. The answer: it is, and it belongs on the line for time.",
        customer_impact="None.", rollback_trigger="The sponsor brings documents for more of it.")
    assert len(years) == config()["years"]  # noqa: S101
    return out
