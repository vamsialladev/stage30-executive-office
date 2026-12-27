"""Stage 24's evidence and decision records. The text is built from the results, so a number cannot drift from them."""

from __future__ import annotations

from typing import Any

from meridian.core import decisions, evidence, ledger
from meridian.core.db import Database
from meridian.core.ids import make_id
from meridian.core.money import fmt
from meridian.stages.s23_config import benchmarks
from meridian.stages.s24_business_case import TARGET_PAYBACK_MONTHS
from meridian.stages.s24_config import config, daily_limit, policy

DATE = "2027-01-06"
EXPIRES = "2027-07-05T00:00:00Z"
REVIEW = "2027-04-07"
REP = "reports/stage-24"
OWNER = "Head of Payments Operations (simulated)"


def _ev(n: int, method: str, num: Any, den: Any, unit: str, limits: str, artifact: str, revision: str, *,
        status: str = "measured", origin: str = "synthetic", source: str | None = None) -> dict[str, Any]:
    ours = origin == "synthetic"
    return {"evidence_id": f"EV-{240000 + n:06d}", "stage": 24, "source": source or "python -m meridian demo",
            "method": method, "numerator": num, "denominator": den, "unit": unit, "limitations": limits, "date": DATE,
            "permission": "public-safe", "artifact": artifact, "origin": origin, "status": status,
            "data_version": config()["data_version"] if ours else None,
            "policy_version": config()["initial_policy"] if ours else None, "code_version": revision if ours else None,
            "model_version": None, "expires_at": EXPIRES}


def store_evidence(db: Database, r: dict[str, Any], rev: str) -> list[dict[str, Any]]:
    m, bc = r["metrics"], r["business_case"]
    w, q, rec, o = m["t-fins"], m["proposal_quality"], m["recovery"], bc["options"]
    script = "One scripted run on synthetic cases. The script chose the paths."
    plan = "Built from assumptions, each with a reason and a range. The mix of cases is ours."
    b = benchmarks()

    def of(k: str) -> tuple[int, int]:
        return w[k]["numerator"], w[k]["denominator"]

    def drill(did: str) -> tuple[int, int]:
        d = next(x for x in r["acceptance"]["drills"] if x["id"] == did)
        return sum(c["passed"] for c in d["checks"]), len(d["checks"])

    done = rec["from_receipt"] + rec["sent_again"]
    items = [
        _ev(1, "second refunds caused by repeated requests", w["duplicate_effects"], m["replays"]["sent"],
            "repeats that led to a second refund", "Checked against the simulated provider's own receipts. " + script,
            f"{REP}/workflow_metrics.json", rev),
        _ev(2, "cases that reached a final answer", *of("completion"), "started cases refunded or declined", script,
            f"{REP}/workflow_metrics.json", rev),
        _ev(3, "cases handed to a person by policy", *of("escalation"), "started cases", script,
            f"{REP}/workflow_metrics.json", rev),
        _ev(4, "cases where a person stepped in beyond the planned approval", *of("intervention"), "started cases",
            script, f"{REP}/workflow_metrics.json", rev),
        _ev(5, "agent step cost per settled refund", w["agent_spend_minor"], w["successful_tasks"],
            "cents of fictional step cost per settled refund", "Step costs are fictional. Staff time is not in it.",
            f"{REP}/workflow_metrics.json", rev),
        _ev(6, "proposals scored against the answer key", q["wrong"], q["proposals"],
            "proposals for payments that had already settled in two parts",
            "One synthetic ledger. The mix of cases is ours, so this is not a real-world rate.",
            f"{REP}/workflow_metrics.json", rev),
        _ev(7, "recovery after a 24-hour outage", done, done + rec["manual_exceptions"],
            "interrupted or waiting refunds finished without a new decision by a person", script,
            f"{REP}/recovery_timeline.json", rev),
        _ev(8, "agent drafts and a person sends, monthly gain", o["agent_drafts"]["monthly_gain_minor"], None,
            "cents per month, time and cash together", plan, f"{REP}/business_case.json", rev, status="projected"),
        _ev(9, "agent also sends, extra monthly gain", bc["sending_step"]["monthly_gain_minor"], None,
            "cents per month, time and cash together", plan, f"{REP}/business_case.json", rev, status="projected"),
        _ev(10, "agent refunds with nobody approving, monthly gain", o["full_autonomy"]["monthly_gain_minor"], None,
            "cents per month, time and cash together", "Every wrong proposal would be paid. " + plan,
            f"{REP}/business_case.json", rev, status="projected"),
        _ev(11, "missed wrong proposals that cancel the gain from drafting",
            bc["drafting_break_even"]["reviewer_miss_bp"], 10000, "wrong proposals a reviewer lets through",
            "No reviewer has been tested. " + plan, f"{REP}/business_case.json", rev, status="projected"),
        _ev(12, "acceptance: one refund, replays and conflicts", *drill("S24-A1"), "checks passed", script,
            f"{REP}/acceptance.json", rev),
        _ev(13, "acceptance: expired delegation, other division, allowance", *drill("S24-A2"), "checks passed", script,
            f"{REP}/acceptance.json", rev),
        _ev(14, "acceptance: 24-hour outage with a crash after payment", *drill("S24-A3"), "checks passed", script,
            f"{REP}/acceptance.json", rev),
        _ev(15, "scenario fixtures 10, 11 and 12", r["scenarios"]["passed"], r["scenarios"]["total"],
            "scenarios where every observed value matched the expected one", "Synthetic cases, fixed seed.",
            f"{REP}/scenarios_observed.json", rev),
        _ev(16, "failure drills behind the runbook", r["recovery_drills"]["passed"], r["recovery_drills"]["total"],
            "drills passed", "Simulated failures on one computer.", f"{REP}/recovery_drills.json", rev),
        _ev(17, "top performers' duplicate or erroneous disbursements", 8, 1000, "disbursements",
            b["disbursement_error_rate"]["limitation"], "config/benchmarks.json", rev, origin="public",
            source=b["disbursement_error_rate"]["url"]),
        _ev(18, "time to correct one payment error", b["ach_error_correction_time"]["value"], 1, "minutes per error",
            b["ach_error_correction_time"]["limitation"], "config/benchmarks.json", rev, origin="public",
            source=b["ach_error_correction_time"]["url"]),
        _ev(19, "median hourly pay, bookkeeping, accounting and auditing clerks",
            b["wage_bookkeeping_clerk"]["value"]["hourly"], 1, "US dollars per hour",
            b["wage_bookkeeping_clerk"]["limitation"], "config/benchmarks.json", rev, origin="public",
            source=b["wage_bookkeeping_clerk"]["url"]),
        _ev(20, "median hourly pay, accountants and auditors", b["wage_accountant"]["value"]["hourly"], 1,
            "US dollars per hour", b["wage_accountant"]["limitation"], "config/benchmarks.json", rev, origin="public",
            source=b["wage_accountant"]["url"])]
    return [evidence.store(db, e) for e in items]


ROLES = {"recommender": "Payments automation lead (simulated)", "approver": OWNER,
         "operator": "Agent operations manager (simulated)", "appeal_owner": "Customer resolution lead (simulated)"}
# A real person approved the recommendation. The simulated decision owner in the story has still to act on it.
APPROVED = (f"Recommendation approved by the owner of this project on 2026-12-25. The {OWNER} has not decided yet, and "
            "nothing has been spent.")


def record(db: Database, r: dict[str, Any], scenario_id: str) -> list[dict[str, Any]]:
    m, bc = r["metrics"], r["business_case"]
    q, o, send, be = m["proposal_quality"], bc["options"], bc["sending_step"], bc["sending_break_even"]
    miss = bc["drafting_break_even"]["reviewer_miss_bp"] / 100
    checked = bc["with_split_check"]["options"]
    cheaper = checked["full_autonomy"]["monthly_gain_minor"] - checked["agent_sends"]["monthly_gain_minor"]
    high = fmt(policy(config()["initial_policy"])["high_value_minor"], 0)
    refunds = {
        "decision_id": "DEC-240001", "stage": 24, "scenario_id": scenario_id,
        "question": "May an agent send dispute refunds after a person approves each one?",
        "alternatives": [
            {"name": "Yes, in two steps: the agent drafts once reviewers pass a test, and sends when all "
                     "conditions are met", "chosen": True,
             "reason": f"Drafting is worth {fmt(o['agent_drafts']['monthly_gain_minor'], 0)} a month. Sending adds "
                       f"{fmt(send['monthly_gain_minor'], 0)}, so it waits until it is shown to be worth its cost."},
            {"name": "Let the agent send approved refunds from day one", "chosen": False,
             "reason": f"The controls passed every test. The money does not: {fmt(send['one_time_minor'], 0)} more to "
                       f"build for {fmt(send['monthly_gain_minor'], 0)} a month pays back in "
                       f"{send['payback_months']} months."},
            {"name": "Keep all the work manual", "chosen": False,
             "reason": f"It ties up {bc['problem']['analysts_busy']} of {bc['problem']['analysts']} analysts, and "
                       "nothing but care stops a refund from being sent twice."},
            {"name": "Let the agent refund with nobody approving", "chosen": False,
             "reason": f"Refused by policy. {q['wrong']} of its {q['proposals']} proposals were wrong, which would "
                       f"cost {fmt(-o['full_autonomy']['monthly_gain_minor'], 0)} a month more than today."}],
        "evidence_ids": [f"EV-{240000 + i}" for i in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16)],
        "approval_status": APPROVED,
        "recommendation": "Test the reviewers first. If they pass, approve drafting. Approve sending when the "
                          "conditions are met.",
        "conditions_for_sending": [
            "Ledgerline flags payments that may have settled in two parts, so the agent hands them over",
            f"A test with planted cases shows that reviewers miss no more than {miss:.1f}% of wrong proposals. This "
            "test comes first, before money is spent on drafting",
            f"Measured figures show that sending pays back in {TARGET_PAYBACK_MONTHS} months. It does at "
            f"{be['monthly_disputes']:,} disputes a month, or if {be['manual_wrong_payment_bp'] / 100:.1f}% of refunds "
            "sent by hand go wrong"],
        **ROLES,
        "rationale": f"The one-refund rule held in every replay, crash and outage we ran: {m['replays']['sent']} "
                     f"repeats, {m['t-fins']['duplicate_effects']} second refunds. The weak point is the proposal, not "
                     f"the payment. {q['wrong']} of {q['proposals']} proposals were for payments that had already "
                     "settled in two parts, and the agent cannot see that.",
        "dissent": "The risk officer did not want an agent to touch the provider at all: a person who clicks 'approve' "
                   "all day stops reading. The answer: the reviewer must confirm a named check, the approval ends "
                   f"after {policy(config()['initial_policy'])['approval_hours']} hours, and sending waits for a test "
                   "of reviewers. The risk officer accepts drafting after that test and wants a veto on "
                   "sending.",
        "guardrails": ["No refund without a current approval of the exact amount and account. It ends if the records "
                       "behind it change",
                       "The agent only drafts until a risk officer lets it send, and then stops at "
                       f"{fmt(daily_limit()['amount_minor'], 0)} of refunds a day",
                       f"Two people at {high} or more",
                       "One refund per case, checked after every refund against the provider's receipts",
                       "Any duplicate, unapproved refund or cross-division read suspends the agent"],
        "customer_impact": "Every refund is decided by a named person, and one the agent sends is paid once. "
                           "If it is declined, the customer can appeal and a different reviewer decides.",
        "reopen_trigger": "Any of the three conditions is measured, or disputes pass "
                          f"{be['monthly_disputes']:,} a month.",
        "expiry": EXPIRES, "review_date": REVIEW,
        "rollback_trigger": "Suspend the agent on any stop condition, or if reviewers miss more than "
                            f"{miss:.1f}% of wrong proposals. Analysts go on by hand from the same case list."}
    small = {
        "decision_id": "DEC-240002", "stage": 24, "scenario_id": scenario_id,
        "question": "Should small refunds skip the approval?",
        "alternatives": [
            {"name": "No. Every refund needs a person, whatever the amount", "chosen": True,
             "reason": "A small refund can be just as wrong as a large one, and nobody would see a pattern of them."},
            {"name": "Let the agent send refunds below $100 alone", "chosen": False,
             "reason": f"Few disputes are that small: {r['below_100']['count']} of {q['proposals']} proposals in the "
                       "test run, so it saves little review time."},
            {"name": "Approve small refunds in batches", "chosen": False,
             "reason": "One click for many refunds is approval in name only. An approval covers one exact payload."}],
        "approval_status": APPROVED,
        "evidence_ids": ["EV-240006", "EV-240010"], "recommendation": "Keep the approval on every refund.", **ROLES,
        "rationale": "The agent's mistakes do not depend on the amount: it cannot see a split settlement at any size.",
        "dissent": "Operations wanted the agent to pay refunds below $100 alone, to shorten the queue. The answer: "
                   "reviewing takes minutes, waiting takes days, so approvals get a fixed slot twice a day instead. "
                   "Operations accepted that and asked to raise it again at the review.",
        "customer_impact": "Small refunds wait for a person like all others.",
        "reopen_trigger": "Reviewers have been tested, and the split check has run for a quarter.",
        "expiry": EXPIRES, "review_date": REVIEW,
        "rollback_trigger": "None needed: this keeps today's rule. With the split check, the same model shows autonomy "
                            f"{fmt(cheaper, 0)} a month cheaper, because it counts only the mistakes we planted. That "
                            "is not proof that there are no others."}
    return [decisions.record(db, d) for d in (refunds, small)]


def record_finance(db: Database, r: dict[str, Any], scenario_id: str) -> None:
    """Every projected cost and benefit of the recommended step, once, with one owner and an evidence reference."""
    draft, a = r["business_case"]["options"]["agent_drafts"], r["business_case"]["assumptions"]
    owner = OWNER.replace(" and ", " ")
    ledger.add_benefit(db, benefit_id="BEN-240001", owner=owner, initiative_id="INI-240001", type_="time_released",
                       process="payment disputes", metric="analyst hours per month", population="t-fins disputes",
                       period="FY2027")
    rows = (("analyst_and_reviewer_time_released", r["business_case"]["options"]["manual"]["time_minor"]
             - draft["time_minor"], "cents per month, time not cash", "BEN-240001"),
            ("agent_hosting_and_support", -a["fixed_monthly_draft_minor"], "cents per month", None),
            ("build_drafting_and_train", -draft["one_time_minor"], "cents, one time", None))
    for i, (category, amount, unit, benefit) in enumerate(rows, 1):
        ledger.add_entry(db, {"entry_id": make_id("FIN", 240000 + i), "benefit_id": benefit, "owner": owner,
                              "period": "FY2027", "amount_minor": amount, "currency": "USD", "unit": unit,
                              "cost_category": category, "kind": "forecast", "evidence_id": "EV-240008",
                              "status": "projected", "scenario_id": scenario_id})
