"""Stage 30's own evidence and its four decisions. Every figure comes from the run."""

from __future__ import annotations

from typing import Any

from meridian.core import decisions, evidence, scenario
from meridian.core.ids import make_id
from meridian.core.money import fmt
from meridian.stages.s30_board import in_case
from meridian.stages.s30_inputs import DISCLOSURE, NOT_A_JOB, config
from meridian.stages.s30_office import ENDS

DATE, REVIEW = "2027-01-07", "2027-04-07"
STATUS = ("Recommendation drafted by an AI assistant from a plan that the owner of this project approved on 2026-12-25. The wording is "
          "pending the owner's review. The simulated approvals inside the demo run are scripted. No independent person has reviewed it.")
ROLES = {"recommender": "the AI assistant that drafted it, as Chief AI Officer (simulated)", "approver": "Board chair (simulated)",
         "appeal_owner": "CFO (simulated)", "expiry": ENDS, "review_date": REVIEW, "approval_status": STATUS}


def usd(minor: int) -> str:
    return fmt(minor, 0)


def store_evidence(s: Any, r: dict[str, Any], rev: str) -> None:
    def ev(n: int, method: str, num: int, den: int, unit: str, limits: str, artifact: str, status: str = "measured") -> None:
        evidence.store(s.db, {
            "evidence_id": make_id("EV", 300000 + n), "stage": 30, "source": "python -m meridian demo --stage 30", "method": method, "numerator": num, "denominator": den, "unit": unit,
            "limitations": limits, "date": DATE, "permission": "public-safe", "artifact": f"reports/stage-30/{artifact}.json", "origin": "synthetic", "status": status,
            "data_version": config()["data_version"], "policy_version": config()["policy_version"], "code_version": rev, "model_version": None, "expires_at": ENDS})
    c, t = r["shock"], r["story"]
    a, b, z = (in_case(c, k) for k in ("before", "both", "stop"))
    ev(3, "Outlook of the recommended set after both shocks, against funding everything", b["outlook_minor"], a["outlook_minor"], "US cents, one year", "It rests on made-up base figures and on a full year of benefit from day one.", "combined_shock", "projected")
    ev(4, "Five-year value of the recommended set after both shocks, against funding everything", b["five_year_minor"], a["five_year_minor"], "US cents at 10%", "Stage 21's projections, added and not calculated again.", "combined_shock", "projected")
    ev(5, "Ledger entries that carry the price rise", len(c["price_rise_entries"]), 1, "entries", "Read from Stage 27's file.", "combined_shock")
    ev(6, "Savings with an invoice after one challenge, against before", t["savings_after_minor"], t["savings_before_minor"], "US cents", "Made-up invoices.", "story")
    ev(7, "Approvals that must be refused, tried in the run", sum("allowed" not in t[k] for k in ("own_approval", "approval_during_the_challenge", "approval_of_the_old_version")), 3, "tries refused", "Scripted tries, one of each kind.", "story")
    ev(8, "Outlook if all AI spending stops, against the recommended set", z["outlook_minor"], b["outlook_minor"], "US cents, one year", "What it costs to stop is not in it.", "combined_shock", "projected")


def record(s: Any, r: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    c, t, d = r["shock"], r["story"], r["dataset"]
    a, k, b, z = c["cases"]
    first, last = r["packs"][0], r["packs"][-1]
    x = r["strategy"]["acquisition"]
    auto = r["strategy"]["automation"]
    left = [i for i in d["items"] if not i["can_decide"]]

    def add(n: int, scenario_id: str, **body: Any) -> None:
        out.append(decisions.record(s.db, {"decision_id": make_id("DEC", 300000 + n), "stage": 30, "tenant": "t-group", "scenario_id": scenario_id, "disclosure": f"{DISCLOSURE} {NOT_A_JOB}", **ROLES, **body}))

    def option(name: str, reason: str, chosen: bool = False) -> dict[str, Any]:
        return {"name": name, "chosen": chosen, "reason": reason}

    def main(p: dict[str, Any], saved: int, note: str, *more: str) -> None:
        add(1, c["scenario_id"], question="What should the board fund, pause or retire next year?",
            alternatives=[option("The recommended set", f"It fits the lower ceiling and keeps the mandatory controls. Outlook {usd(b['outlook_minor'])}, five-year value {usd(b['five_year_minor'])}.", True),
                          option("Fund everything that fits $50,000,000", f"The board has cut the money. Outlook {usd(a['outlook_minor'])}, five-year value {usd(a['five_year_minor'])}, both without the price rise. With the cut alone it is {usd(k['outlook_minor'])} and {usd(k['five_year_minor'])}."),
                          option("Stop all spending on AI", f"It gives the best single year, {usd(z['outlook_minor'])}. It gives up the five-year value and leaves {', '.join(c['mandatory_without_money'])} without money.")],
            evidence_ids=["EV-300002", "EV-300003", "EV-300004", "EV-300005", "EV-300008", *more], recommendation=p["recommendation"],
            rationale=f"Page version {p['version']}, dataset {p['dataset_id']}. Savings with an invoice: {usd(saved)}. {note} Each line rests on the decision of the stage that owns it.",
            dissent=p["dissent"], operator="the owner named on each line (simulated)",
            customer_impact="Nothing that customers use today is switched off. A person still approves every refund.",
            rollback_trigger="One of the records behind the page changes. Then this version is out of date, and a new one is needed.")
    main(first, t["savings_before_minor"], "The board challenged one of them.")
    main(last, t["savings_after_minor"], f"The CFO withdrew one of {usd(t['savings_before_minor'] - t['savings_after_minor'])}, because its invoice belongs to another year."
         + ("" if not left else " Not up for approval: " + " ".join(f"{i['what']}. {i['why_not']}." for i in left)), "EV-300006")
    add(2, scenario.GROUP_ID, question=auto["question"],
        alternatives=[option("No. The agent drafts and a person approves", "Stage 24 gives the direct reason: a person stopped wrong refunds. Stages 22 and 29 share one test of another system, the payment assistant.", True), option("Yes, for every refund", auto["reasons"][0]["text"] + "."),
                      option("Yes, for small refunds only", "Stage 24 looked at that and kept the approval on every refund (DEC-240002).")],
        evidence_ids=["EV-240006", "EV-240010", "EV-290004", "EV-220004"], recommendation="No. Keep a person on every refund.", rationale=" ".join(f"Stage {q['stage']}: {q['text']}." for q in auto["reasons"]),
        dissent="A division head (simulated) says that waiting for a person costs time. That is true, and the time is in Stage 24's business case.", operator="Payments operations manager (simulated)",
        customer_impact="A customer waits for a person, and does not get a wrong refund from a machine.", rollback_trigger=f"To look again: {'; '.join(auto['to_reopen'])}.")
    add(3, scenario.GROUP_ID, question=f"Should the group buy {x['company']} with its {x['engineers']} engineers?",
        alternatives=[option("Prepare to buy, and sign nothing yet", "Three questions are open: who owns the software, the price, and who stays.", True),
                      option("Work with it as a partner", "Nobody moves, and one more supplier can raise its price."), option("Build it ourselves", "The code would be ours. The people are not there: Stage 25 hires until October.")],
        evidence_ids=["EV-250008", "EV-250009"], recommendation="Prepare to buy, and sign nothing yet.",
        rationale=(f"Stage 25 says: {x['stage25']['recommendation']} " if x["stage25"] else "") + "The price of the company is not known, so no return can be stated.",
        dissent="The CTO (simulated) says that a year of talks loses the best people. The answer: then ask them now, because that is one of the three questions.", operator="Integration lead (simulated)",
        customer_impact="None before 1 July 2027.", rollback_trigger="One of the three answers is no, or a crisis is open again.")
    add(4, scenario.GROUP_ID, question="May the integration start while the payment crisis is open?",
        alternatives=[option("No. First the crisis, then the integration", "The same people run both.", True), option("Yes, with another team", "There is no other team: Stage 25 names one owner and one backup for each service.")],
        evidence_ids=["EV-300007", "EV-250007"], recommendation="No. The recovery owner closes the crisis first.",
        rationale=f"The run tried it. The answer was: {r['crisis']['start_during_the_crisis']}", dissent="The integration lead (simulated) says that day 1 is a fixed date. The answer: day 1 is in July, and the crisis has a next message today.",
        operator="Payments operations manager (simulated)", customer_impact="The customers with a wrong letter come first.", rollback_trigger="None. The rule only delays work.")
    return out
