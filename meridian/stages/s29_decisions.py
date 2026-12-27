"""Stage 29's evidence and its three decisions. Figures come from the run. The answers are made up and say so."""

from __future__ import annotations

from typing import Any

from meridian.core import decisions, evidence, labels
from meridian.core.db import Database
from meridian.core.ids import make_id
from meridian.core.money import fmt
from meridian.stages.s22_config import check_claims
from meridian.stages.s29_config import DISCLOSURE, SCORED, config

DATE, REVIEW = "2027-01-04", "2027-04-07"
STATUS = ("Recommendation drafted by an AI assistant from a plan that the owner of this project approved on "
          "2026-12-25. "
          "The wording is pending the owner's review. The simulated approvals inside the demo run are scripted. No "
          "independent person has reviewed it.")
ROLES = {"recommender": "the AI assistant that drafted it", "approver": "Model risk officer (simulated)",
         "operator": "Payments operations manager (simulated)", "appeal_owner": "AI governance committee (simulated)",
         "expiry": config()["verdict_ends"], "review_date": REVIEW, "approval_status": STATUS}
CARD = "reports/stage-29/scorecard.json"


def store_evidence(db: Database, r: dict[str, Any], old: dict[str, Any], new: dict[str, Any], rev: str) -> None:
    def ev(n: int, method: str, num: Any, den: Any, unit: str, limits: str, artifact: str, status: str) -> None:
        note = {"note": labels.ASSUMPTION} if status == "unverified" else {}
        evidence.store(db, {
            **note, "evidence_id": make_id("EV", 290000 + n), "stage": 29,
            "source": "python -m meridian demo --stage 29", "method": method, "numerator": num, "denominator": den,
            "unit": unit, "limitations": limits, "date": DATE, "permission": "public-safe", "artifact": artifact,
            "origin": "synthetic", "status": status, "data_version": config()["data_version"],
            "policy_version": config()["policy_version"], "code_version": rev, "model_version": None,
            "expires_at": config()["verdict_ends"]})
    n = 0
    for body in (old, new):
        for part, what in (("overall", "all cases"), ("critical", "critical cases")):
            n += 1
            x = body["score"][part]
            ev(n, f"Version {body['version']} on {body['set_id']}, {what}", x["passed"], x["cases"], "answers right",
               SCORED, CARD, "unverified")
    ev(5, "Cost of an attempt, new against old version", config()["attempt_cost_minor"]["1.2.0"],
       config()["attempt_cost_minor"]["1.1.0"], "US cents", "Two made-up prices. Nothing was bought.",
       "config/stage29.json", "unverified")
    s = r["first"]["spoiled_set"]
    ev(6, "Overlapping cases found in the first sealed set", len(s["found"]), 100, "cases",
       "Seven faults were planted, so finding them shows that the check works on these. The same case in other words "
       "is "
       "not found.", "reports/stage-29/story.json", "measured")
    tries = [s["without_a_rule"], s["recommendation_on_it"], *(r["second"][k] for k in (
        "scored_twice", "own_authorization", "against_the_rule", "after_the_permission_was_taken"))]
    ev(7, "Steps that must be refused, tried in the run", len(tries), len(tries), "tries refused",
       "Six planned tries on one computer. It is not a security test.", "reports/stage-29/story.json", "measured")


def record(db: Database, r: dict[str, Any], old: dict[str, Any], new: dict[str, Any], scenario_id: str) \
        -> list[dict[str, Any]]:
    out, m, a, b = [], r["money"], old["score"], new["score"]

    def add(n: int, **body: Any) -> None:
        check_claims(" ".join(str(x) for x in body.values()))
        out.append(decisions.record(db, {"decision_id": make_id("DEC", 290000 + n), "stage": 29, "tenant": "t-group",
                                         "scenario_id": scenario_id, "disclosure": DISCLOSURE, **ROLES, **body}))

    def of(x: dict[str, Any]) -> str:
        return f"{x['passed']} of {x['cases']}"
    add(1, question="Should the bank authorize the cheaper version 1.2.0?", alternatives=[
        {"name": "Refuse it and keep 1.1.0", "chosen": True,
         "reason": f"It got {b['critical']['cases'] - b['critical']['passed']} of {b['critical']['cases']} large "
                   f"refunds "
                   "wrong, and the floor is 95%."},
        {"name": "Authorize it, because the average is better", "chosen": False,
         "reason": f"{of(b['overall'])} against {of(a['overall'])} hides where the errors are."},
        {"name": "Authorize it and let a person catch the errors", "chosen": False,
         "reason": "A person does approve every refund. Nobody has measured how many wrong ones a reviewer misses."}],
        evidence_ids=["EV-290001", "EV-290002", "EV-290003", "EV-290004", "EV-290005"],
        recommendation="Do not authorize version 1.2.0.",
        rationale=f"It is right on {of(b['overall'])} cases, and today's version on {of(a['overall'])}. On the "
                  f"critical "
                  f"ones it is {of(b['critical'])} against {of(a['critical'])}. It costs {m['saving_percent']}% less "
                  f"an "
                  f"attempt, which is {fmt(m['saving_on_the_set_minor'])} on these cases. The two wrong refunds add up "
                  f"to {fmt(m['at_risk_minor'])}, before a person catches them. All of these figures are made up.",
        dissent="The engineering lead says that a person approves every refund, so the errors would be caught. The "
                "answer: that share was never measured.",
        customer_impact="Customers with large disputes keep the version that got those cases right.",
        rollback_trigger="Not authorized, so there is nothing to roll back. To reopen: "
                         + "; ".join(config()["to_reopen"]["conditions"]) + ".")
    add(2, question="May version 1.1.0 stay allowed on ten critical cases?", alternatives=[
        {"name": "Allow it, with the limit written on the verdict", "chosen": True,
         "reason": "It meets both floors of the frozen rule, and a person decides every dispute."},
        {"name": f"Stop it until {r['cases_needed']} critical cases exist", "chosen": False,
         "reason": "The rule was frozen without that condition. Changing it after the result would be the wrong "
                   "order."},
        {"name": "Allow it and say nothing about the ten cases", "chosen": False,
         "reason": "10 of 10 looks like proof, and it is not."}],
        evidence_ids=["EV-290001", "EV-290002"],
        recommendation="Keep version 1.1.0 allowed until the review, and collect more critical cases.",
        rationale=f"{of(a['critical'])} meets the floor as a count. The 95% interval still starts at "
                  f"{a['critical']['interval_bp'][0] / 100:.1f}%. It takes {r['cases_needed']} cases without a failure "
                  "before the interval clears 95%. The next version has to bring them.",
        dissent="The audit lead would stop it now. The answer: that is a new rule, and it should be frozen before the "
                "next run, not after this one.",
        customer_impact="Nothing changes. A person decides every dispute.",
        rollback_trigger="One critical failure in new cases, a change of the build, or the end date of the verdict.")
    s = r["first"]["spoiled_set"]
    dev = sum(f["where"] == "development" for f in s["found"])
    add(3, question="What happens to a result when its test cases overlap?", alternatives=[
        {"name": "Mark it invalid, keep it, replace the faulty cases and score once more", "chosen": True,
         "reason": "The mistake stays visible, and the new result rests on clean cases."},
        {"name": "Leave the seven cases out and count the rest", "chosen": False,
         "reason": "The groups would change size after the result was known."},
        {"name": "Delete the first report", "chosen": False, "reason": "Nobody could see that the check found "
                                                                       "something."}],
        evidence_ids=["EV-290006", "EV-290007"],
        recommendation="Invalidate, keep, rebuild and score again.",
        rationale=f"{len(s['found'])} of 100 cases overlapped: {dev} with development and {len(s['found']) - dev} were "
                  f"repeats. The report on them is unchanged and marked invalid. The new set has "
                  f"{s['faults_in_the_new_set']} overlaps.",
        dissent="The engineering lead wanted to keep the first result, because seven cases change little. The answer: "
                "that is easy to say once you know the result.",
        customer_impact="None. No version was allowed on the first result.",
        rollback_trigger="If the new set turns out to overlap as well, its verdicts stop counting in the same way.")
    return out
