"""Stage 22's evidence and its three decisions. Figures come from the run. The test counts are made up and say so."""

from __future__ import annotations

from typing import Any

from meridian.core import decisions, evidence, labels
from meridian.core.db import Database
from meridian.core.ids import make_id
from meridian.stages.s22_config import check_claims, config, fixture

DATE, EXPIRES, REVIEW = "2027-01-04", "2027-07-05T00:00:00Z", "2027-04-07"
STATUS = ("Recommendation approved by the owner of this project on 2026-12-25. The simulated model risk officer has "
          "not decided on it yet, and no independent person has reviewed it. The approvals inside the demo run are "
          "scripted.")
MADE_UP = "Made-up counts for a fictional assistant. No model was run, so this is not the accuracy of any model."
STAND_IN = {True: "A stand-in until Stage 29 is built (SIMULATED ONLY).", False: "Counted by Stage 29."}
WHERE = {True: "The verdict is a stand-in until Stage 29 is built.",
         False: "The verdict comes from Stage 29, which has the same author as this stage."}
ROLES = {"recommender": "Engineering lead (simulated)", "approver": "Model risk officer (simulated)",
         "operator": "Payments operations manager (simulated)", "appeal_owner": "AI governance committee (simulated)",
         "expiry": EXPIRES, "review_date": REVIEW, "approval_status": STATUS}


def store_evidence(db: Database, r: dict[str, Any], rev: str) -> None:
    def ev(n: int, method: str, num: Any, den: Any, unit: str, limits: str, artifact: str, status: str) -> None:
        note = {"note": labels.ASSUMPTION} if status == "unverified" else {}
        evidence.store(db, {
            **note,
            "evidence_id": make_id("EV", 220000 + n), "stage": 22, "source": "python -m meridian demo --stage 22",
            "method": method, "numerator": num, "denominator": den, "unit": unit, "limitations": limits, "date": DATE,
            "permission": "public-safe", "artifact": artifact, "origin": "synthetic", "status": status,
            "data_version": config()["data_version"], "policy_version": config()["policy_version"], "code_version": rev,
            "model_version": None, "expires_at": EXPIRES})
    story, t, v = "reports/stage-22/release_story.json", fixture("candidates")["tests"], r["second"]["verdict"]
    for n, version in enumerate(("1.1.0", "1.2.0"), 1):
        ev(n, f"Payment test of version {version}", t[version]["passed"], t[version]["cases"], "cases passed", MADE_UP,
           "fixtures/stage-22/candidates.json", "unverified")
    for n, part in enumerate(("overall", "critical"), 3):
        ev(n, f"Stage 29's sealed set, version 1.2.0, {part} cases", v[part]["passed"], v[part]["cases"],
           "cases passed", f"{MADE_UP} {STAND_IN[r['verdict_source']['simulated_only']]}",
           "fixtures/upstream/stage-29/release_verdicts.json" if r["verdict_source"]["simulated_only"] else
           "exports/stage-29/release_verdicts.json", "unverified")
    tries = [r["first"]["own_approval"], r["first"]["early_close"], r["first"]["close_without_a_test"],
             r["second"]["approval_tried"], r["other"]["retired_too_early"]]
    ev(5, "Steps that must be refused, tried in the run", len(tries), len(tries), "tries refused",
       "Five planned tries on one computer. It is not a security test.",
       f"{story} and reports/stage-22/other_work.json", "measured")
    ev(6, "Records in the FAQ bot's archive, read back after it was stored", r["other"]["retirement"]["records"],
       len(fixture("inventory")["archive"]["answers"]), "records", "Two short records.",
       "reports/stage-22/other_work.json", "measured")


def record(db: Database, r: dict[str, Any], scenario_id: str) -> list[dict[str, Any]]:
    out, second = [], r["second"]["verdict"]

    def add(n: int, **body: Any) -> None:
        check_claims(" ".join(str(x) for x in body.values()))
        out.append(decisions.record(db, {"decision_id": make_id("DEC", 220000 + n), "stage": 22, "tenant": "t-group",
                                         "scenario_id": scenario_id, **ROLES, **body}))
    add(1, question="May the bank release version 1.1.0 of the payment assistant?", alternatives=[
        {"name": "Release only with current data rights, an independent approval, no serious finding and an allowing "
                 "verdict", "chosen": True, "reason": "Each of the four can fail while the test still passes."},
        {"name": "Release on the 98% test alone", "chosen": False,
         "reason": "Nobody could show the right to use the dispute notes."},
        {"name": "Release for 30 days while the right is traced", "chosen": False,
         "reason": "If the right turns out not to exist, the use cannot be undone."}],
        evidence_ids=["EV-220001", "EV-220005"],
        recommendation="Release version 1.1.0, now that all four conditions hold.",
        rationale="98 of 100 reached the pass mark of 98%, and the version was still blocked. "
                  + r["first"]["blocked_why"][0] + " It was released only after the right was on record and somebody "
                  "else had approved it.",
        dissent="The engineering lead wanted a 30-day release while the right was traced. The answer: a use of "
                "customers' notes cannot be taken back.",
        customer_impact="A person decides every dispute. A complaint can open an incident and stop the assistant.",
        rollback_trigger="A critical incident, a right that ends, or a verdict that changes: back to version 1.0.0, "
                         "which uses no model.")
    add(2, question="May the bank release the cheaper version 1.2.0?", alternatives=[
        {"name": "Refuse it and keep 1.1.0", "chosen": True, "reason": second["reason"] + "."},
        {"name": "Release it, because 98 of 100 pass overall", "chosen": False,
         "reason": "The average hides the refunds of $2,000 or more."},
        {"name": "Release it for small refunds only", "chosen": False,
         "reason": "That is another product. It needs its own version, test and verdict."}],
        evidence_ids=["EV-220002", "EV-220003", "EV-220004"], recommendation="Do not release version 1.2.0.",
        rationale=f"{second['overall']['passed']} of {second['overall']['cases']} pass overall, and "
                  f"{second['critical']['passed']} of {second['critical']['cases']} of the critical ones. An approval "
                  f"of 1.1.0 does not cover 1.2.0. {WHERE[r['verdict_source']['simulated_only']]}",
        dissent="The payments operations manager wanted the saving now. The answer: a saving per case does not pay for "
                "wrong large refunds.",
        customer_impact="Customers with large disputes keep the version that passed those cases.",
        rollback_trigger="Not released, so there is nothing to roll back. A new version starts again from the test.")
    add(3, question="May the legacy FAQ bot be switched off?", alternatives=[
        {"name": "Retire it after its dependency, its finding and its archive are dealt with", "chosen": True,
         "reason": "Nothing points to it, and its answers can still be read."},
        {"name": "Switch it off today", "chosen": False, "reason": "The help page would send visitors nowhere."},
        {"name": "Leave it running", "chosen": False, "reason": "Two answers are out of date and nobody owns them."}],
        evidence_ids=["EV-220006"], recommendation="Retire the bot and keep its archive for one year.",
        rationale=f"The first try was refused: {r['other']['retired_too_early']} After that the archive was read back. "
                  f"Next duty: {r['other']['retirement']['next_step'].lower()}, by "
                  f"{r['other']['retirement']['due'][:10]}.",
        dissent="The auditor asked for a two-year archive. The answer: the bot kept no customer data.",
        customer_impact="Visitors see a phone number and reach a person.",
        rollback_trigger="If calls about the same questions cannot be answered, publish the answers as a page.")
    return out
