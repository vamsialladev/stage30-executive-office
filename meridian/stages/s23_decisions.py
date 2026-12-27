"""Stage 23's evidence and decision records. The text is built from the results, so a number cannot drift from them."""

from __future__ import annotations

from typing import Any

from meridian.core import decisions, evidence
from meridian.core.db import Database
from meridian.core.money import fmt
from meridian.stages.s23_config import benchmarks, config

DATE = "2027-01-04"
EXPIRES = "2027-07-05T00:00:00Z"
REVIEW = "2027-02-15"


def _ev(n: int, method: str, num: Any, den: Any, unit: str, limits: str, artifact: str, revision: str, *,
        status: str = "measured", origin: str = "synthetic", source: str | None = None,
        model: str | None = None) -> dict[str, Any]:
    c = config()
    return {"evidence_id": f"EV-{230000 + n:06d}", "stage": 23, "source": source or "python -m meridian demo",
            "method": method, "numerator": num, "denominator": den, "unit": unit, "limitations": limits, "date": DATE,
            "permission": "public-safe", "artifact": artifact, "origin": origin, "status": status,
            "data_version": c["data_version"] if origin == "synthetic" else None,
            "policy_version": c["policy_version"] if origin == "synthetic" else None,
            "code_version": revision if origin == "synthetic" else None, "model_version": model, "expires_at": EXPIRES}


def store_evidence(db: Database, r: dict[str, Any], revision: str) -> list[dict[str, Any]]:
    base, cheap, ev, bc = r["comparison"], r["cheaper"], r["matching"], r["business_case"]
    w4 = r["cohorts"]["segments"]["selfserve"]["week4"]
    spread, lk = r["ledger_spread"], r["lookalikes"]
    models = "+".join(config()["matching"][x]["model_version"] for x in ("baseline", "candidate"))
    b = benchmarks()
    rep = "reports/stage-23"
    items = [
        _ev(1, "contribution formula, both arms", base["candidate"]["contribution_minor"],
            base["baseline"]["contribution_minor"], "cents of contribution per 5,000 cases (candidate over baseline)",
            "Uses the brief's success rates as inputs. They are assumptions.", f"{rep}/comparison.json", revision,
            status="projected"),
        _ev(2, "contribution formula, candidate at $0.20", cheap["candidate"]["contribution_minor"],
            cheap["baseline"]["contribution_minor"], "cents of contribution per 5,000 cases (candidate over baseline)",
            "Assumes the same quality at the lower cost.", f"{rep}/comparison_cheaper.json", revision,
            status="projected"),
        _ev(3, "week-four retention, self-serve", w4["numerator"], w4["denominator"], "registered accounts",
            "Synthetic accounts from chosen rates. No interviews. Segment differences are not causal.",
            f"{rep}/cohorts.json", revision),
        _ev(4, "candidate matcher scored against ground truth", ev["candidate"]["resolved"], ev["candidate"]["cases"],
            "cases settled correctly with no person", "One synthetic ledger. The mix of cases is ours.",
            f"{rep}/matching.json", revision, model=models),
        _ev(5, "baseline matcher scored against ground truth", ev["baseline"]["resolved"], ev["baseline"]["cases"],
            "cases settled correctly with no person", "One synthetic ledger. The mix of cases is ours.",
            f"{rep}/matching.json", revision, model=models),
        _ev(6, "candidate wrong matches", ev["candidate"]["false_matches"], ev["candidate"]["cases"],
            "wrong automatic matches, matcher v1.1 with the twin-payee control",
            "Six lookalikes were planted to test the controls. v1.0 fell for all six; v1.1 was designed after that. "
            "Not a real-world rate.",
            f"{rep}/matching.json", revision, model=models),
        _ev(7, "pre-registered seeded simulation", r["experiment"]["arms"]["candidate"]["successes"],
            r["experiment"]["arms"]["candidate"]["attempts"], "successful cases, candidate arm",
            "Drawn at the brief's rates. Tests the method, not the market.", f"{rep}/experiment.json", revision),
        _ev(8, "leftovers-only routing, monthly gain", bc["options"]["selective_planned"]["monthly_total_minor"], None,
            "cents per month, time and cash together, before fixing extra wrong matches",
            "Needs the vendor to price per call and the gain to hold on leftovers. Neither is confirmed. After fixing "
            "wrong matches at the held-out lookalike rate it falls to "
            f"{fmt(bc['options']['selective_planned']['monthly_after_wrong_matches_minor'], 0)} a month.",
            f"{rep}/business_case.json", revision, status="projected"),
        _ev(9, "one month of the product, after support and overhead", r["book"]["operating_result_minor"], None,
            "cents per month", "Synthetic customers, prices and overhead.", f"{rep}/book.json", revision,
            status="projected"),
        _ev(10, "premium offer: share of the gain that comes from the model alone",
            r["premium"]["gain_from_model_alone_minor"], r["premium"]["monthly_gain_minor"], "cents per month",
            "No customer has been asked to pay more.", f"{rep}/premium.json", revision, status="projected"),
        _ev(11, "cost of rework today", bc["problem"]["monthly_failures"], bc["problem"]["monthly_cases"],
            "cases that need a person, per month", "Rework per case is an assumption, tested from 3 to 15 minutes.",
            f"{rep}/business_case.json", revision, status="projected"),
        _ev(12, "customer challenges corrected", r["outcome"]["corrected"], r["outcome"]["challenged"],
            "challenged cases", "A scripted demonstration of the correction path. Not a customer challenge rate.",
            f"{rep}/outcome_counts.json", revision),
        _ev(13, "median hourly pay, bookkeeping, accounting and auditing clerks",
            b["wage_bookkeeping_clerk"]["value"]["hourly"], 1, "US dollars per hour",
            b["wage_bookkeeping_clerk"]["limitation"], "config/benchmarks.json", revision, origin="public",
            source=b["wage_bookkeeping_clerk"]["url"]),
        _ev(14, "wages as a share of employer compensation cost", b["ecec_wage_share"]["value"]["wages_per_hour"],
            b["ecec_wage_share"]["value"]["total_compensation_per_hour"], "US dollars per hour worked",
            b["ecec_wage_share"]["limitation"], "config/benchmarks.json", revision, origin="public",
            source=b["ecec_wage_share"]["url"]),
        _ev(15, "guided onboarding, first-year value of a ten-point gain", bc["onboarding"]["first_year_minor"], None,
            "cents", "Ten points is the effect the experiment can detect, not a forecast.",
            f"{rep}/business_case.json", revision, status="target"),
        _ev(16, "today's model on leftovers only, monthly saving", bc["options"]["route_today"]["monthly_cash_minor"],
            None, "cents of cash per month", "Only if the vendor bills today's model per call. Nobody has asked yet.",
            f"{rep}/business_case.json", revision, status="projected"),
        _ev(17, "both matchers on ledgers with varied mixes", spread["ledgers_where_candidate_settles_more"],
            spread["ledgers"], "ledgers where the candidate settled more",
            f"Gain from {spread['summary']['gain_pp']['min']} to {spread['summary']['gain_pp']['max']} points, with "
            "the twin-payee control on both matchers. v1.0, with no control, made more wrong matches on "
            f"{spread['ledgers_where_candidate_v1_0_had_more_wrong']} ledgers. One generator wrote them all.",
            f"{rep}/ledger_spread.json", revision, model=models),
        _ev(18, "held-out lookalike shapes, matcher v1.1", lk["holdout"]["fallen_for"]["candidate_v1_1"],
            lk["holdout"]["cases"], "held-out lookalikes matched wrongly",
            f"Written after v1.1 was frozen. Today's matcher fell for {lk['holdout']['fallen_for']['baseline']}. "
            "Planted shapes, so this tests the controls. It is not a forecast.",
            f"{rep}/lookalikes.json", revision, model=models)]
    return [evidence.store(db, e) for e in items]


ROLES = {"recommender": "Product analytics lead (simulated)", "approver": "Head of Product, Ledgerline (simulated)",
         "operator": "Reconciliation operations manager (simulated)",
         "appeal_owner": "Customer resolution lead (simulated)"}


def record(db: Database, r: dict[str, Any]) -> list[dict[str, Any]]:
    c, bc, pr, ev = r["comparison"], r["business_case"], r["premium"], r["matching"]
    be, sel = c["break_even"], bc["options"]["selective_planned"]
    trigger, lk = be["pilot_trigger_cost_minor"], r["lookalikes"]
    v11 = lk["reported_ledger"]["candidate_v1_1"]
    per_arm = f"{c['baseline']['attempts']:,}"
    onb = bc["onboarding"]
    high_value = fmt(config()["matching"]["high_value_minor"], 0)
    wrong_customer = ("If a payment is matched wrongly, the customer sees it on the case page, challenges it in "
                      "English or Spanish, and a reviewer who did not make the match decides. The first decision "
                      "stays on record and the correction is added beside it.")
    launch = {
        "decision_id": "DEC-230001", "stage": 23, "scenario_id": "SCN-FY27-BASE",
        "question": "Should Ledgerline sell a more accurate matching model at a premium?",
        "alternatives": [
            {"name": "Hold the upgrade, and test it unseen on the cases rules cannot decide", "chosen": True,
             "reason": f"At $0.65 an attempt both models contribute {fmt(c['baseline']['contribution_minor'], 0)} per "
                       f"{per_arm} cases. A {bc['shadow_test']['weeks']}-week shadow test costs "
                       f"{fmt(bc['shadow_test']['total_minor'], 0)} and settles the two unknowns: the gain on "
                       "leftovers, and the wrong matches."},
            {"name": "Send today's model only the payments rules cannot decide", "chosen": False,
             "reason": f"Worth {fmt(bc['options']['route_today']['monthly_cash_minor'], 0)} a month in cash with no "
                       "change in quality, if the vendor bills per call. It does not need the new model, so it goes "
                       "first, as soon as the vendor confirms."},
            {"name": "Launch the premium model now, on every case", "chosen": False,
             "reason": f"It adds {fmt(c['delta_minor'], 0)} of contribution at the planning rates and "
                       f"{fmt(bc['options']['launch_ledger']['monthly_total_minor'], 0)} a month at measured rates, "
                       "before one-time costs. It also fails the held-out lookalike test."},
            {"name": f"Limited pilot once the cost per attempt is {fmt(trigger)} or less", "chosen": False,
             "reason": "This is the re-open rule, not today's action: the price today is above the trigger."},
            {"name": "Drop the candidate model", "chosen": False,
             "reason": "Saves nothing now and gives up an option worth " + (
                 f"{fmt(sel['monthly_total_minor'], 0)} a month."
                 if sel["monthly_after_wrong_matches_minor"] == sel["monthly_total_minor"] else
                 f"{fmt(sel['monthly_after_wrong_matches_minor'], 0)} to {fmt(sel['monthly_total_minor'], 0)} a "
                 "month, depending on the wrong matches.")},
            {"name": "Change the price instead of the model", "chosen": False,
             "reason": f"{fmt(pr['gain_from_price_alone_minor'], 0)} of the premium offer's "
                       f"{fmt(pr['monthly_gain_minor'], 0)} a month comes from the price rise alone, and no customer "
                       "has been asked. It gets its own test, in DEC-230003."}],
        "evidence_ids": ["EV-230001", "EV-230002", "EV-230004", "EV-230005", "EV-230006", "EV-230007", "EV-230008",
                         "EV-230016", "EV-230017", "EV-230018"],
        "recommendation": "Hold the upgrade.", "verdict": "hold", **ROLES,
        "rationale": f"The extra quality is worth exactly what it costs. {ev['baseline']['decided_by_rules']} of "
                     f"{ev['baseline']['cases']} test payments were decided by rules alone, so paying for the model on "
                     "every payment buys nothing on most of them. The controls also hold it: matcher v1.0 fell for "
                     f"every planted lookalike, v1.1 stopped {v11['lookalikes'] - v11['lookalikes_fallen_for']} of the "
                     f"{v11['lookalikes']} and still fell for {v11['lookalikes_fallen_for']}, then fell for "
                     f"{lk['holdout']['fallen_for']['candidate_v1_1']} of {lk['holdout']['cases']} held-out lookalikes "
                     "it had never seen.",
        "dissent": f"The growth lead wanted the premium now for its {fmt(pr['monthly_gain_minor'], 0)} a month. The "
                   "answer: that gain is a price rise, not a model gain, and it can be tested on its own. The growth "
                   "lead accepted a dated price test and kept the objection on record that waiting costs a quarter.",
        "guardrails": ["Failure rate not above baseline", "No more wrong matches than baseline",
                       f"No wrong match on a case of {high_value} or more",
                       "Challenge rate up by at most 0.5 points"],
        "customer_impact": wrong_customer,
        "reopen_trigger": f"Break-even is {fmt(round(be['candidate_cost_minor']))} an attempt. Re-open for a limited "
                          f"pilot at {fmt(trigger)} or less, which still pays if the quality gain is at the low end of "
                          "its range. That range treats payments as independent. The shadow test sets it again, "
                          "and a pilot also needs no more wrong matches than today. The held-out lookalike test "
                          "fails that today.",
        "expiry": EXPIRES, "review_date": REVIEW,
        "rollback_trigger": "In the shadow test nothing reaches a customer, so a wrong match is counted and not rolled "
                            "back. In a pilot, any guardrail breach stops it the same day: the baseline matcher takes "
                            "over new payments, and people check the matches the pilot already made."}
    onboarding = {
        "decision_id": "DEC-230002", "stage": 23, "scenario_id": "SCN-FY27-BASE",
        "question": "Where should the next product dollar go: a better model or a better first month?",
        "alternatives": [
            {"name": "Run the guided bank-feed onboarding experiment", "chosen": True,
             "reason": f"{r['cohorts']['segments']['selfserve']['lost_by_week4']} of the "
                       f"{r['cohorts']['lost_by_week4']} accounts lost by week four are self-serve. Each point of "
                       f"retention lowers a {fmt(onb['acquisition_per_kept_now_minor'], 0)} cost per kept customer."},
            {"name": "Spend more on sign-ups", "chosen": False,
             "reason": "Sign-ups already doubled over twelve weeks. More of them would mostly add to the loss."},
            {"name": "Cut the self-serve price", "chosen": False,
             "reason": "Nothing in the usage data points at price, and the plan earns only "
                       f"{fmt(onb['value_per_customer_month_minor'], 0)} per customer a month."}],
        "evidence_ids": ["EV-230003", "EV-230009", "EV-230015"], "recommendation": "Run the onboarding experiment.",
        **ROLES, "operator": "Customer onboarding manager (simulated)",
        "rationale": "The loss is concentrated in one segment and most of it is accounts that never got a first "
                     "reconciled statement. That shows where to look, not why they left, so the answer is a test.",
        "dissent": "The finance partner noted that ten points is the size the test can detect, not a forecast, and "
                   f"that first-year value ({fmt(onb['first_year_minor'], 0)}) only just covers the "
                   f"{fmt(onb['one_time_minor'], 0)} cost.",
        "customer_impact": "Customers can skip the bank step and keep uploading files. Nobody loses a feature.",
        "reopen_trigger": f"The May review checks safety only. The result needs "
                          f"{r['onboarding_plan']['enrolment_weeks']} weeks of sign-ups and 4 weeks of follow-up.",
        "expiry": EXPIRES, "review_date": "2027-05-10",
        "rollback_trigger": "Stop if more than 15% of new accounts leave at the bank step."}
    pricing = {
        "decision_id": "DEC-230003", "stage": 23, "scenario_id": "SCN-FY27-BASE",
        "question": "Should enterprise customers pay 20% more per resolved case?",
        "alternatives": [
            {"name": "Ask first: an opt-in price test at renewal", "chosen": True,
             "reason": f"The rise pays unless more than {pr['break_even_loss_bp'] / 100:.0f}% of these "
                       f"{pr['customers']} customers leave. We have asked none of them."},
            {"name": "Raise the price now", "chosen": False,
             "reason": "With this few customers, one or two departures would teach us more than we want to pay for."},
            {"name": "Leave prices alone", "chosen": False,
             "reason": "The product does not cover its overhead yet, so price has to be on the table."}],
        "evidence_ids": ["EV-230009", "EV-230010"], "recommendation": "Test the price separately from the model.",
        **ROLES, "recommender": "Growth lead (simulated)", "operator": "Customer success manager (simulated)",
        "rationale": "Keeping the price test apart from the model test means either answer can be read on its own.",
        "dissent": "Customer success expects renewal talks to get harder. They asked for a script and a floor price.",
        "customer_impact": "Nobody is moved to a new price without agreeing to it.",
        "expiry": EXPIRES, "review_date": "2027-04-05",
        "rollback_trigger": "Stop the test if two customers give notice and name the price."}
    return [decisions.record(db, d) for d in (launch, onboarding, pricing)]
