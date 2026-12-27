"""Stage 26's evidence and decision records. The text is built from the results, so a number cannot drift from them."""

from __future__ import annotations

from typing import Any

from meridian.core import decisions, evidence
from meridian.core.db import Database
from meridian.core.money import fmt
from meridian.stages import s26_gate as gate
from meridian.stages.s26_config import config

DATE = "2027-01-06"
EXPIRES = "2027-07-05T00:00:00Z"
REVIEW = "2027-04-07"
RUN = "reports/stage-26/contract_run.json"
FAILURES = ("test_two_workers_post_once", "test_replay_after_crash", "test_directory_unavailable_posts_nothing",
            "test_malformed_batch_refused", "test_failed_migration_rolls_back", "test_previous_code_runs_on_new_schema",
            "test_expiry_and_a_batch_at_the_same_time")
PLATFORM, CTO = "Head of Platform (simulated)", "Chief Technology Officer (simulated)"
OPERATIONS, LOYALTY = "Engineering operations lead (simulated)", "Loyalty business owner (simulated)"
OPEN = f"Not decided yet. The {CTO} has the recommendation. Nothing is deployed and nothing has been spent."


def tally(run: dict[str, Any], *tests: str) -> tuple[int, int]:
    found = [c for c in run["checks"] if not tests or c["test"] in tests]
    if not found:
        raise ValueError(f"the saved run has no check for {', '.join(tests)}")
    return sum(c["passed"] for c in found), len(found)


def candidate(run: dict[str, Any], name: str) -> dict[str, Any]:
    return next(g for g in run["gate_history"] if g["candidate"] == name)


def same_answers(run: dict[str, Any], name: str, batch: str) -> tuple[int, int]:
    b = candidate(run, name)["batches"][batch]
    total = b["summary"]["old"]["records"]
    return total - len(b["records"]), total


def store_evidence(db: Database, r: dict[str, Any], rev: str) -> list[dict[str, Any]]:
    run, bc, plans = r["run"], r["business_case"], r["waves"]
    one = "One computer, synthetic records. An AI model wrote both services from the same two pages."
    plan = "Built from assumptions about effort and yearly cost."
    faults = [g for g in run["gate_history"] if g["candidate"].startswith("fault-")]
    half_up = candidate(run, "fault-half-up")["batches"]["batch_120"]
    pay = bc["as_planned"]["saving_needed_each_year_minor"]["3"]

    def ev(n: int, method: str, num: Any, den: Any, unit: str, limits: str, artifact: str = RUN,
           status: str = "measured", source: str = "python -m meridian contract") -> dict[str, Any]:
        return {"evidence_id": f"EV-{260000 + n:06d}", "stage": 26, "source": source, "method": method,
                "numerator": num, "denominator": den, "unit": unit, "limitations": limits, "date": DATE,
                "permission": "public-safe", "artifact": artifact, "origin": "synthetic", "status": status,
                "data_version": config()["data_version"], "policy_version": f"rules-{config()['rules_version']}",
                "code_version": rev, "model_version": None, "expires_at": EXPIRES}
    demo = "python -m meridian demo"
    items = [
        ev(1, "the fixed batch through both services", *same_answers(run, "version-2.0.0", "batch_120"),
           "records with the same answer in both services", one),
        ev(2, "records worked out by hand, through both services",
           *same_answers(run, "version-2.0.0", "hand_worked"), "records with the same answer in both services",
           "An AI model worked them out from the rules, before any service existed. " + one),
        ev(3, "the planted rounding mistake", len(half_up["records"]), half_up["summary"]["old"]["records"],
           "records that the gate named", "One planted mistake. " + one),
        ev(4, "planted faults in the release gate", sum(g["verdict"] == gate.STOPPED for g in faults), len(faults),
           "faults that stopped the release", "Five kinds of fault, not every kind. " + one),
        ev(5, "every check of the contract run", *tally(run), "checks passed", one),
        ev(6, "monthly expiry in both services", *tally(
            run, "test_eight_expiry_cases_in_both_services", "test_24_months_is_not_730_days",
            "test_expiry_runs_once_a_month"), "checks passed", one),
        ev(7, "a group of members moved and moved back", *tally(run, "test_wave_rollback_returns_to_old_service"),
           "checks passed", "A drill with 2 of 12 made-up members. " + one),
        ev(8, "crashes, two senders, missing parts and a broken migration", *tally(run, *FAILURES), "checks passed",
           one),
        ev(9, "engineer time for the whole move", bc["as_planned"]["engineer_time_minor"], None, "cents, one time",
           plan, "reports/stage-26/business_case.json", "projected", demo),
        ev(10, "saving that pays the move back in 3 years", pay, None, "cents a year that must be saved",
           "Nobody knows yet if this is saved. " + plan, "reports/stage-26/business_case.json", "projected", demo),
        ev(11, "capacity plans in which the parity tests keep their quarter",
           sum(not p["steps"][0]["moved"] for p in plans), len(plans), "capacity plans",
           "SIMULATED ONLY: a stand-in for the Stage 25 plan." if r["capacity"]["fixture"] else
           "Projected by the Stage 25 capacity plan.", "reports/stage-26/wave_plan.json", "projected", demo),
        ev(12, "scenario fixtures 16, 17 and 18", r["scenarios"]["passed"], r["scenarios"]["total"],
           "scenarios where every observed value matched the expected one", one,
           "reports/stage-26/scenarios_observed.json", source=demo)]
    return [evidence.store(db, e) for e in items]


def _ids(*n: int) -> list[str]:
    return [f"EV-{260000 + i:06d}" for i in n]


def record(db: Database, r: dict[str, Any], scenario_id: str) -> list[dict[str, Any]]:
    run, bc = r["run"], r["business_case"]
    same, total = same_answers(run, "version-2.0.0", "batch_120")
    half_up = candidate(run, "fault-half-up")["batches"]["batch_120"]
    named = len(half_up["records"])
    drift = half_up["summary"]["new"]["points_posted"] - half_up["summary"]["old"]["points_posted"]
    cost = fmt(bc["as_planned"]["engineer_time_minor"], 0)
    pay = fmt(bc["as_planned"]["saving_needed_each_year_minor"]["3"], 0)
    active = next(p for p in r["waves"] if p["active"])
    worst = next((p for p in r["waves"] if p["scope"] == "tests_only"), None)
    common = {"stage": 26, "scenario_id": scenario_id, "approval_status": OPEN, "approver": CTO,
              "appeal_owner": LOYALTY, "expiry": EXPIRES, "review_date": REVIEW}
    waves = {
        **common, "decision_id": "DEC-260001",
        "question": "How should the store's loyalty points move to the new service?",
        "alternatives": [
            {"name": "Prove the same answers first, then move members in two waves", "chosen": True,
             "reason": f"Both services gave the same answer for {same} of {total} records, and a group of members "
                       "was moved and moved back without a wrong balance."},
            {"name": "Move everybody in one night", "chosen": False,
             "reason": "There is no small way back. One mistake would reach every member at once."},
            {"name": "Keep the old service, and run it on Java 21", "chosen": False,
             "reason": "It gave the same answers to the 120 records there, with no change to the program. But it takes "
                       "one sender at a time, and its file keeps no batch, order or reject reason. It is the fallback "
                       "if no yearly saving can be shown."}],
        "evidence_ids": _ids(1, 2, 5, 7, 8, 9, 10, 11), "recommendation": "Move in two waves, by member. Approve wave "
        "1 only. Approve wave 2 once invoices show what the old service costs.",
        "recommender": PLATFORM, "operator": OPERATIONS,
        "rationale": f"The move takes {bc['weeks']} engineer-weeks, worth {cost} of engineer time. To pay back in 3 "
                     f"years it must save {pay} a year. Nobody has shown that saving yet. So the first wave buys "
                     "proof, and the second waits for an invoice.",
        "dissent": "The loyalty business owner wants one cutover, because support staff would have to learn two "
                   "systems. The answer: one cutover has no small way back, and both services use the same reject "
                   "codes, so staff see the same words. The owner accepted wave 1 and may appeal wave 2.",
        "guardrails": ["Each member has one writer at any time", "No wave without the same answers in both services",
                       "The way back is tried before each wave"],
        "customer_impact": "Members see the same points on the day of the move. If a wave goes back, their points go "
                           "back with them.",
        "reopen_trigger": "The capacity plan changes, or the yearly cost of the old service is known.",
        "rollback_trigger": "One wrong balance, or one record with two answers. The old service becomes the writer for "
                            "that group again.",
        "capacity": {"active_plan": active["plan_name"], "scope": active["scope"],
                     "if_worst": worst["what_happens"] if worst else None, "input": r["capacity"]["status"]}}
    parity = {
        **common, "decision_id": "DEC-260002",
        "question": "How many differences between the two services may a release have?",
        "alternatives": [
            {"name": "None. Every record and every file must match", "chosen": True,
             "reason": f"The planted rounding mistake changed {named} of {total} answers. Both services still "
                       "agreed with their own totals."},
            {"name": "Allow a small share of differences", "chosen": False,
             "reason": "Each difference is a member with the wrong points. A share hides who that is."},
            {"name": "Compare only the totals", "chosen": False,
             "reason": f"Mistakes hide each other: with {named} wrong answers, the total moved by "
                       f"{drift:+,} points."}],
        "evidence_ids": _ids(1, 3, 4, 5), "recommendation": "Allow no difference.", "recommender": PLATFORM,
        "operator": OPERATIONS,
        "rationale": "Points are exact arithmetic with one right answer, so any difference is a mistake in one of the "
                     "two services or in the rules.",
        "dissent": "The loyalty business owner said that a member will not miss one point. The answer: a member with "
                   "one point too few can be refused a reward. The owner agreed, but wants differences decided in a "
                   "day.",
        "customer_impact": "No member gains or loses points because of the move.",
        "reopen_trigger": "The rules change. Then both services get the same new version first.",
        "rollback_trigger": "None needed: the gate only stops releases."}
    retire = {
        **common, "decision_id": "DEC-260003",
        "question": "When may the old service be switched off?",
        "alternatives": [
            {"name": "When all six conditions are met", "chosen": True,
             "reason": f"Today {len(r['retirement']['open'])} of {len(r['retirement']['criteria'])} are open."},
            {"name": "Right after the last wave", "chosen": False,
             "reason": "Unknown readers of its files would break, and nobody would have the old answers."},
            {"name": "Never", "chosen": False, "reason": "Two services for one program cost more every year."}],
        "evidence_ids": _ids(7, 11, 12), "recommendation": "Keep the old service this year. Give its retirement an "
        "owner, a date and engineer-weeks in the next capacity plan.", "recommender": OPERATIONS, "operator": PLATFORM,
        "rationale": "The archive was restored and gave the saved answers. The other conditions need members to have "
                     "moved, and the capacity plan has no time for retirement.",
        "dissent": "Finance wants a date now, to stop paying for two services. The answer: a date without engineers is "
                   "a wish. Finance accepted conditions, and asked for the cost of running both by the next review.",
        "customer_impact": "None while both services run.",
        "reopen_trigger": "Every member has moved, or a quarter-end has passed with the same answers.",
        "rollback_trigger": "Restore the archive and run it on Java 8."}
    coding = {
        **common, "decision_id": "DEC-260004",
        "question": "May AI write the code of the loyalty service?",
        "alternatives": [
            {"name": "Yes, with the same gate as for people, and a person who owns each change", "chosen": True,
             "reason": "A wrong change that an AI model wrote, planted on purpose, was stopped by the gate. The "
                       "service still agreed with its own totals."},
            {"name": "Yes, and trust its own tests", "chosen": False,
             "reason": "The same writer makes the same mistake in the code and in its test."},
            {"name": "No", "chosen": False, "reason": "The gate checks the answers, whoever wrote the code."}],
        "evidence_ids": _ids(3, 4, 12), "recommendation": "Allow it with the coding standards. Make no claim about "
        "speed.", "recommender": PLATFORM, "operator": OPERATIONS,
        "rationale": f"{r['developer_study']['wording']} What was shown is that the gate finds mistakes.",
        "dissent": "The engineering operations lead expects review to become the slow part. The answer: writing time "
                   "and review time are two figures and are never added up. The lead wants both measured before any "
                   "target is set.",
        "customer_impact": "None. The service itself calls no AI model.",
        "reopen_trigger": "A fair comparison was run, or a mistake got past the gate.",
        "rollback_trigger": "One wrong answer in use from a change that AI wrote. Such changes stop until it is "
                            "understood."}
    return [decisions.record(db, d) for d in (waves, parity, retire, coding)]
