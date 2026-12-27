"""Evidence, the honest summary and one decision per division. Every figure is taken from the results of this run."""

from __future__ import annotations

from typing import Any

from meridian.core import decisions, evidence
from meridian.core.db import Database
from meridian.core.ids import make_id
from meridian.core.money import fmt
from meridian.stages.s28_config import COMO, ETEC, FINS, HOSP, config

DATE, EXPIRES, REVIEW = "2027-01-06", "2027-07-05T00:00:00Z", "2027-04-07"
REP = "reports/stage-28"
STATUS = ("Recommendation approved by the owner of this project on 2026-12-25. The simulated approver has "
          "not decided yet, and no independent person has reviewed it.")


def summary(comparisons: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Says plainly how often the simplest option won, also when the answer is never."""
    won = [k for k, c in comparisons.items() if c["simplest_wins"]]
    lost = [k for k, c in comparisons.items() if not c["simplest_wins"] and c["winner"]]
    none = [k for k, c in comparisons.items() if not c["winner"]]
    if not won:
        text = f"No simple rule won. The simplest option lost in all {len(comparisons)} comparisons."
    elif len(won) == len(comparisons):
        text = f"The simplest option won in all {len(won)} comparisons."
    else:
        text = f"The simplest option won in {len(won)} of {len(comparisons)} comparisons: {', '.join(won)}."
    if lost and won:
        text += f" It lost in {', '.join(lost)}."
    if none:
        text += f" Nothing was good enough in {', '.join(none)}, so people decide there."
    return {"text": text, "simplest_won": won, "simplest_lost": lost, "nothing_good_enough": none}


def option(c: dict[str, Any], name: str) -> dict[str, Any]:
    return next(o for o in c["options"] if o["name"] == name)


def store_evidence(db: Database, r: dict[str, Any], rev: str) -> None:
    c, s, pay = r["comparisons"], r["surge"], r["payments"]
    small = "One synthetic data set written by the author, so it shows the method and not a real rate."

    def ev(n: int, method: str, num: Any, den: Any, unit: str, limits: str, artifact: str,
           status: str = "measured") -> None:
        evidence.store(db, {
            "evidence_id": make_id("EV", 280000 + n), "stage": 28, "source": "python -m meridian demo --stage 28",
            "method": method, "numerator": num, "denominator": den, "unit": unit, "limitations": limits, "date": DATE,
            "permission": "public-safe", "artifact": f"{REP}/{artifact}.json", "origin": "synthetic", "status": status,
            "data_version": config()["data_version"], "policy_version": config()["policy_version"], "code_version": rev,
            "model_version": None, "expires_at": EXPIRES})
    if pay["status"] == "complete":
        ev(1, "The same correction sent again and again; receipts at the simulated provider", pay["receipts"],
           pay["times_sent"], "receipts per request sent", "A simulated provider that is idempotent by design.",
           "first_path")
    for n, (key, name) in enumerate((("loyalty", "posting steps"), ("loyalty", "classifier on notes"),
                                     ("loyalty", "classifier on notes and records"), ("invoices", "exact match"),
                                     ("invoices", "2% tolerance")), 2):
        o = option(c[key], name)
        ev(n, f"{name}: right answers on {'held-out' if key == 'loyalty' else 'all'} cases", o["right"],
           o["cases"], "cases", small + (
               "" if key == "loyalty" else " The tolerance is the policy itself, so it cannot lose here."),
           "comparisons")
    for n, o in enumerate(c["demand"]["options"], 7):
        ev(n, f"{o['name']}: units wrong in the final 26 weeks", o["final_error"], c["demand"]["units_sold"], "units",
           small, "comparisons")
    for n, o in enumerate(c["stock"]["options"], 9):
        ev(n, f"{o['name']}: margin lost and holding cost over 26 weeks", o["cost_minor"], 1, "cents",
           small + " Margins and holding cost are assumptions.", "comparisons", "projected")
    for n, (tenant, x) in enumerate(s.items(), 11):
        ev(n, f"Three times the work for five days, {config()['divisions'][tenant]['name']}: days to clear afterwards",
           x["days_to_clear"], 1, "days", "A calculation from planning inputs, not a simulation study.", "surge",
           "projected")


def _roles(tenant: str) -> dict[str, str]:
    d = config()["divisions"][tenant]
    return {"recommender": d["analyst"], "approver": d["owner"], "operator": d["operator"],
            "appeal_owner": "Customer resolution lead (simulated)", "expiry": EXPIRES, "review_date": REVIEW,
            "approval_status": STATUS}


def pick(yes: bool, a: Any, b: Any) -> Any:
    return a if yes else b


def record(db: Database, r: dict[str, Any], scenario_id: str) -> list[dict[str, Any]]:
    c, out = r["comparisons"], []

    def add(n: int, tenant: str, **body: Any) -> None:
        out.append(decisions.record(db, {"decision_id": make_id("DEC", 280000 + n), "stage": 28, "tenant": tenant,
                                         "scenario_id": scenario_id, **_roles(tenant), **body}))
    if r["payments"]["status"] == "complete":
        p = r["payments"]
        add(1, FINS, question="How do we correct a refund that was already paid?", alternatives=[
            {"name": "Keep the first entry, add a reversal and a corrected entry, and pay only the difference",
             "chosen": True, "reason": "Anybody can follow the money from the first refund to the balance."},
            {"name": "Change the first entry", "chosen": False,
             "reason": "The books would no longer show what was paid that day."},
            {"name": "Pay the full corrected amount again", "chosen": False,
             "reason": f"The customer would receive {fmt(p['first_minor'] + p['corrected_minor'])} in total."}],
            evidence_ids=["EV-280001", "EV-280011"],
            recommendation="Correct with a reversal and a new entry, and approve the difference separately.",
            rationale=f"The first refund was {fmt(p['first_minor'])}. The right amount was "
                      f"{fmt(p['corrected_minor'])}, so {fmt(p['difference_minor'])} was paid. The same request was "
                      f"sent {p['times_sent']} times and the provider holds {p['receipts']} receipt for it.",
            dissent="The payments operator found two separate people too slow for a small amount. The answer: the "
                    "person who decides what is right must not also release the money, whatever the amount.",
            customer_impact="The customer gets the missing amount and a written reason.",
            rollback_trigger="Any second receipt for one correction, or a balance that does not match the receipts: "
                             "stop corrections and check by hand.")
    x, steps = c["loyalty"], option(c["loyalty"], "posting steps")
    both = option(x, "classifier on notes and records")
    simple = x["winner"] == "posting steps"
    add(2, HOSP, question="Should a classifier decide which missing credits to post?", alternatives=[
        {"name": "Posting steps, and a manager approves each credit", "chosen": simple or not x["winner"],
         "reason": f"{steps['right']} of {steps['cases']} right, {steps['wrong']} wrong, "
                   f"{steps['to_a_person']} to a person."},
        {"name": "A classifier suggests, and a manager approves each credit",
         "chosen": bool(x["winner"]) and not simple,
         "reason": f"With notes and records: {both['right']} right, {both['wrong']} wrong, "
                   f"{both['wrong_replays']} of them credits nobody should get."},
        {"name": "The classifier posts credits alone", "chosen": False,
         "reason": "A credit changes a guest's balance, so a person approves it whatever the score."}],
        evidence_ids=["EV-280002", "EV-280003", "EV-280004", "EV-280012"],
        recommendation=pick(simple, "Use the posting steps. Do not use the classifier.",
                            "No simple rule won here. Test the classifier as a suggestion only."),
        rationale=f"On the same {steps['cases']} held-out cases. {x['why']}",
        dissent="The loyalty lead wanted the classifier to post clear cases alone, to shorten the queue. The answer: "
                "a manager still approves every credit.",
        customer_impact="A member gets a reason that names the step that failed.",
        rollback_trigger="More than 5 wrong actions in 100 checked cases, or one credit posted without approval.")
    f, s = c["demand"], c["stock"]
    fixed, margin = option(s, "fixed shares"), option(s, "margin first")
    saved = fixed["cost_minor"] - margin["cost_minor"]
    worst = max(margin["short_bp_by_store"], key=lambda k: margin["short_bp_by_store"][k])
    a, b = (o["short_bp_by_store"][worst] / 100 for o in (fixed, margin))
    add(3, COMO, question="Who gets the stock when there is not enough?", alternatives=[
        {"name": "Keep fixed shares, with the better forecast", "chosen": True,
         "reason": f"{worst} goes short on {a:.1f}% of its demand, and not on {b:.1f}%."},
        {"name": "Margin first, with a minimum for every store", "chosen": False,
         "reason": f"{pick(saved > 0, 'Cheaper', 'Dearer')} by {fmt(abs(saved), 0)} over 26 weeks, but {worst} loses "
                   f"{b:.1f}% of its demand."}],
        evidence_ids=["EV-280007", "EV-280008", "EV-280009", "EV-280010", "EV-280013"],
        recommendation=f"Use the forecast “{f['winner']}”. Keep fixed shares for now.",
        rationale=pick(saved > 0, f"Margin first won the comparison on cost: {fmt(saved, 0)} over 26 weeks "
                                  "(synthetic · projected). We advise against it, because that is "
                                  f"{fmt(saved // 26, 0)} a week for a store that would miss {b:.1f}% of its demand. ",
                       "Fixed shares cost less in this comparison. ") + f"For the forecast: {f['why']}",
        dissent="The store replenishment desk wanted margin first at once, because it costs less. The answer: the "
                "comparison leaves out customers who stop coming to a store that is often empty.",
        customer_impact="Shoppers in every store find some stock. Shortages are shown per store and never netted "
                        "against leftovers.",
        rollback_trigger="The forecast is worse than last year's sales for 8 weeks in a row: go back to last year's.")
    i = c["invoices"]
    exact, tol = option(i, "exact match"), option(i, "2% tolerance")
    add(4, ETEC, question="Which invoices need a person?", alternatives=[
        {"name": "Pass within 2% of the order, everything else to a person", "chosen": True,
         "reason": f"{tol['to_a_person']} of {tol['cases']} need a person, {tol['missed_faults']} faults missed."},
        {"name": "Pass only an exact match", "chosen": False,
         "reason": f"{exact['needless_exceptions']} invoices would wait for a person for no reason."},
        {"name": "Pay matched invoices with nobody releasing the payment", "chosen": False,
         "reason": "Money leaves only when a person releases it."}],
        evidence_ids=["EV-280005", "EV-280006", "EV-280014"],
        recommendation="Use the 2% tolerance, and let a person release every payment run.",
        rationale=f"{i['why']} The sample is made of three layouts that the reader knows, so a perfect score here "
                  "says little about real invoices.",
        dissent="The accounts payable desk wanted a missing goods receipt to pass below a small amount. The answer: "
                "a missing receipt is how a false invoice looks.",
        customer_impact="A supplier hears which field is wrong, and not only that the invoice was refused.",
        rollback_trigger="One paid invoice with a wrong supplier or order: every invoice goes to a person again.")
    return out
