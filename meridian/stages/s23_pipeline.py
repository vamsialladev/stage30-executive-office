"""The Stage 23 run from start to finish: seed, import, match, work the cases, analyse, decide, export."""

from __future__ import annotations

import hashlib
import json
import random
import statistics
from fractions import Fraction
from pathlib import Path
from typing import Any

from meridian import paths
from meridian.core import evidence, ledger, revision, scenario
from meridian.core.clock import START, SimClock, iso
from meridian.core.db import Database, reset
from meridian.core.ids import make_id
from meridian.stages import (
    s23_business_case,
    s23_decisions,
    s23_experiment,
    s23_export,
    s23_feeds,
    s23_scenarios,
)
from meridian.stages import s23_cohorts as cohorts
from meridian.stages import s23_controls as controls
from meridian.stages import s23_economics as econ
from meridian.stages import s23_matching as matching
from meridian.stages.s23_cases import Cases
from meridian.stages.s23_config import config, customers, identify, identities


def write_json(path: Path, body: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8",
                    newline="\n")


def baseline() -> dict[str, Any]:
    return scenario.load_baseline(paths.CONFIG / "baseline.json")


def seed(folder: Path | None = None) -> Path:
    """Write the two feeds and the separate ground truth from the fixed seed. The same seed gives the same bytes."""
    folder = folder or paths.FEEDS
    s23_feeds.write(s23_feeds.generate(config()["ledger_seeds"]["reported"], config()["customers"]), folder)
    return folder


def load_feeds(db: Database, folder: Path, ts: str, feeds: str = "AB") -> dict[str, dict[str, int]]:
    names = {"A": "feed_a_bank.csv", "B": "feed_b_processor.csv"}
    return {f: s23_feeds.import_feed(db, f, (folder / names[f]).read_text(encoding="utf-8"), config()["tenant"],
                                     set(customers()), ts) for f in feeds}


def load_truth(folder: Path) -> dict[str, Any]:
    return json.loads((folder / "ground_truth.json").read_text(encoding="utf-8"))


def open_store(path: Path | None = None) -> Database:
    db = Database(path or paths.db_path())
    scenario.store(db, baseline(), iso(START))
    # Results stored under an older data set or policy stop being current as soon as the store is opened.
    evidence.version_changed(db, "data_version", config()["data_version"], "EV-23")
    evidence.version_changed(db, "policy_version", config()["policy_version"], "EV-23")
    return db


def evaluate_arms(db: Database, truth: dict[str, Any]) -> dict[str, Any]:
    """Score both arms on the same imported rows. Only this function sees the ground truth."""
    c = Cases(db)
    a_rows, b_rows = c._feed("A"), c._feed("B")
    values = {a["record_id"]: a["amount_minor"] for a in a_rows}
    out: dict[str, Any] = {}
    for arm in matching.ARMS:
        ds = controls.decide(a_rows, b_rows, arm, config()["matching"])
        e = matching.evaluate(ds, truth, values)
        e["high_value_false_matches"] = sum(
            matching.grade(d, truth[d.a_id]) == "false_match"
            and abs(values[d.a_id]) >= config()["matching"]["high_value_minor"] for d in ds)
        out[arm] = {**e, "resolved_rate": round(e["resolved"] / e["cases"], 4),
                    "model_version": config()["matching"][arm]["model_version"], "label": "synthetic · measured"}
    return out


def threshold_table() -> list[dict[str, Any]]:
    """How the automatic threshold behaves on the development ledger. It was chosen here, not on the reported one."""
    led = s23_feeds.generate(config()["ledger_seeds"]["development"], config()["customers"])
    known = set(customers())
    a = [s23_feeds.validate_row("A", r, known) for r in led.a]
    b = [s23_feeds.validate_row("B", r, known) for r in led.b]
    values = {r["record_id"]: r["amount_minor"] for r in a}
    rows = []
    for arm in matching.ARMS:
        for auto in (7000, 7600, 8200, 8800, 9400):
            cfg = {**config()["matching"], arm: {**config()["matching"][arm], "auto_bp": auto}}
            e = matching.evaluate(matching.match_all(a, b, arm, cfg), led.truth, values)
            rows.append({"arm": arm, "auto_bp": auto, "cases": e["cases"], "resolved": e["resolved"],
                         "false_matches": e["false_matches"],
                         "chosen": auto == config()["matching"][arm]["auto_bp"],
                         "label": "synthetic · measured"})
    return rows


def v1_0_config() -> dict[str, Any]:
    """Candidate v1.0: the same matcher without the whole-word check. Kept so its failure stays reproducible."""
    cfg = config()["matching"]
    return {**cfg, "candidate": {**cfg["candidate"], "whole_word_guard": False,
                                 "model_version": "matcher-candidate-1.0"}}


def _ledger_rows(led: s23_feeds.Ledger) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    known = set(customers())
    a = [s23_feeds.validate_row("A", r, known) for r in led.a]
    b = [s23_feeds.validate_row("B", r, known) for r in led.b]
    return a, b, {r["record_id"]: r["amount_minor"] for r in a}


# Each variant: (name, arm, v1.0 settings?, twin-payee control on?). "Alone" means the matcher without the control.
VARIANTS = (("baseline", "baseline", False, False), ("baseline_twin_control", "baseline", False, True),
            ("candidate_v1_0", "candidate", True, False), ("candidate_v1_1", "candidate", False, False),
            ("candidate_v1_1_twin_control", "candidate", False, True))


def _variants(a: list[dict[str, Any]], b: list[dict[str, Any]]) -> dict[str, list[matching.Decision]]:
    """Each matcher runs once. The control is applied afterwards, so with and without see the same matches."""
    alone = {(arm, old): matching.match_all(a, b, arm, v1_0_config() if old else config()["matching"])
             for _, arm, old, _ in VARIANTS}
    return {v: controls.apply(alone[(arm, old)], b) if twin else alone[(arm, old)]
            for v, arm, old, twin in VARIANTS}


def _fell_for(ds: list[matching.Decision], truth: dict[str, Any], kinds: tuple[str, ...]) -> list[str]:
    return [d.a_id for d in ds if truth[d.a_id]["kind"] in kinds and matching.grade(d, truth[d.a_id]) == "false_match"]


def _lookalikes(e: dict[str, Any]) -> int:
    return e["by_kind"].get("lookalike", {}).get("false_match", 0)


def ledger_spread(count: int = 40) -> dict[str, Any]:
    """Both matchers on many fresh ledgers whose mix of cases also varies. The thresholds were not tuned on any.

    The main columns are the product as configured: each matcher with the twin-payee control. The v1.0 columns are
    v1.0 as it was, with no control, against today's matcher with no control.
    """
    first = config()["ledger_seeds"]["spread_first"]
    rows, totals = [], {v: {"cases": 0, "resolved": 0, "needs_person": 0} for v, *_ in VARIANTS}
    for seed_ in range(first, first + count):
        rng = random.Random(f"mix-{seed_}")
        mix = {k: max(1, round(v * rng.uniform(0.5, 1.5))) for k, v in s23_feeds.MIX.items()}
        mix["lookalike"] = rng.randrange(0, 13)
        led = s23_feeds.generate(seed_, config()["customers"], mix)
        a, b, values = _ledger_rows(led)
        e = {v: matching.evaluate(ds, led.truth, values) for v, ds in _variants(a, b).items()}
        for v, x in e.items():
            for k in totals[v]:
                totals[v][k] += x[k]
        old, new = e["baseline_twin_control"], e["candidate_v1_1_twin_control"]
        old_alone, v10 = e["baseline"], e["candidate_v1_0"]
        n, left = old["cases"], old["cases"] - old["decided_by_rules"]
        gain = new["resolved"] - old["resolved"]
        rows.append({"seed": seed_, "cases": n, "lookalikes": mix["lookalike"],
                     "decided_by_rules_pct": round(100 * old["decided_by_rules"] / n, 1),
                     "baseline_resolved_pct": round(100 * old["resolved"] / n, 1),
                     "candidate_resolved_pct": round(100 * new["resolved"] / n, 1),
                     "ceiling_pct": round(100 * old["ceiling_cases"] / n, 1),
                     "gain_pp": round(100 * gain / n, 1), "gain_per_100_leftovers": round(100 * gain / left, 1),
                     "baseline_false_matches": old["false_matches"], "candidate_false_matches": new["false_matches"],
                     "baseline_alone_false_matches": old_alone["false_matches"],
                     "candidate_v1_0_gain_pp": round(100 * (v10["resolved"] - old_alone["resolved"]) / n, 1),
                     "candidate_v1_0_false_matches": v10["false_matches"],
                     "candidate_v1_1_alone_false_matches": e["candidate_v1_1"]["false_matches"],
                     "lookalikes_fallen_for": {v: _lookalikes(x) for v, x in e.items()}})

    def spread(key: str) -> dict[str, float]:
        v = [r[key] for r in rows]
        return {"min": min(v), "median": round(statistics.median(v), 1), "max": max(v)}

    keys = [k for k in rows[0] if k not in ("seed", "cases", "lookalikes", "lookalikes_fallen_for")]
    return {"ledgers": count, "summary": {k: spread(k) for k in keys},
            "ledgers_where_candidate_settles_more": sum(r["gain_pp"] > 0 for r in rows),
            "ledgers_where_candidate_has_more_wrong": sum(
                r["candidate_false_matches"] > r["baseline_false_matches"] for r in rows),
            "ledgers_where_candidate_v1_0_had_more_wrong": sum(
                r["candidate_v1_0_false_matches"] > r["baseline_alone_false_matches"] for r in rows),
            "ledgers_where_candidate_v1_1_alone_had_more_wrong": sum(
                r["candidate_v1_1_alone_false_matches"] > r["baseline_alone_false_matches"] for r in rows),
            "lookalikes_planted": sum(r["lookalikes"] for r in rows),
            "lookalikes_fallen_for": {v: sum(r["lookalikes_fallen_for"][v] for r in rows) for v, *_ in VARIANTS},
            "settled_pct": {v: round(100 * t["resolved"] / t["cases"], 1) for v, t in totals.items()},
            "needs_person_pct": {v: round(100 * t["needs_person"] / t["cases"], 1) for v, t in totals.items()},
            "rows": rows, "label": "synthetic · measured",
            "note": "Each kind of case varies from half to one and a half times its usual count, lookalikes from none "
                    "to twelve. The same generator wrote them all, so this is not evidence about real payments."}


def lookalike_versions(spread: dict[str, Any], a: dict[str, Any], ledgers: int = 20,
                       per_shape: int = 3) -> dict[str, Any]:
    """v1.0 fell for all 6 planted lookalikes, v1.1 for 2 of them. Then v1.1 met held-out shapes it never saw."""
    hv = config()["matching"]["high_value_minor"]
    names = [v for v, *_ in VARIANTS]
    led = s23_feeds.generate(config()["ledger_seeds"]["reported"], config()["customers"])
    rows_a, rows_b, values = _ledger_rows(led)
    reported = {}
    for v, ds in _variants(rows_a, rows_b).items():
        e = matching.evaluate(ds, led.truth, values)
        fell = _fell_for(ds, led.truth, ("lookalike",))
        reported[v] = {"resolved": e["resolved"], "needs_person": e["needs_person"],
                       "false_matches": e["false_matches"], "lookalikes": s23_feeds.MIX["lookalike"],
                       "lookalikes_fallen_for": len(fell),
                       "high_value_lookalikes_fallen_for": sum(abs(values[x]) >= hv for x in fell)}
    n_reported = len(rows_a)
    first = config()["ledger_seeds"]["holdout_first"]
    shapes = {k: {v: {"cases": 0, "fallen_for": 0, "high_value_fallen_for": 0} for v in names}
              for k in s23_feeds.HOLDOUT_SHAPES}
    every = {v: {"payments": 0, "false_matches": 0} for v in names}
    for seed_ in range(first, first + ledgers):
        led = s23_feeds.generate(seed_, config()["customers"], holdout=per_shape)
        rows_a, rows_b, values = _ledger_rows(led)
        for v, ds in _variants(rows_a, rows_b).items():
            e = matching.evaluate(ds, led.truth, values)
            every[v]["payments"] += e["cases"]
            every[v]["false_matches"] += e["false_matches"]
            for k in s23_feeds.HOLDOUT_SHAPES:
                fell = _fell_for(ds, led.truth, (k,))
                shapes[k][v]["cases"] += per_shape
                shapes[k][v]["fallen_for"] += len(fell)
                shapes[k][v]["high_value_fallen_for"] += sum(abs(values[x]) >= hv for x in fell)

    def per_1000(v: str) -> Fraction:
        return Fraction(every[v]["false_matches"] * 1000, every[v]["payments"])

    # The business case uses v1.1 alone against today's matcher alone, as approved. With the control on both
    # matchers the gap is smaller; that figure is shown but not credited, so the case does not flatter v1.1.
    rate = per_1000("candidate_v1_1") - per_1000("baseline")
    rate_with_control = per_1000("candidate_v1_1_twin_control") - per_1000("baseline_twin_control")
    minutes = s23_business_case.minutes_for(a["rework_per_failure_minor"])
    control_cost = {}
    for arm in ("baseline", "candidate_v1_1"):
        extra = reported[f"{arm}_twin_control"]["needs_person"] - reported[arm]["needs_person"]
        control_cost[arm] = {"extra_to_a_person": extra, "minutes_per_case": round(float(minutes), 1),
                             "monthly_analyst_hours": round(float(
                                 Fraction(extra, n_reported) * a["monthly_cases"] * minutes / 60)),
                             "label": "synthetic · projected"}
    frozen = {"matcher_code_sha256": hashlib.sha256((Path(matching.__file__)).read_bytes()).hexdigest(),
              "matching_config_sha256": hashlib.sha256(
                  json.dumps(config()["matching"], sort_keys=True).encode()).hexdigest()}
    return {"versions": {"baseline": config()["matching"]["baseline"]["model_version"],
                         "candidate_v1_0": "matcher-candidate-1.0",
                         "candidate_v1_1": config()["matching"]["candidate"]["model_version"],
                         "twin_control": "twin-payee review on score-based matches; rule matches untouched"},
            "reported_ledger": reported,
            "forty_ledgers": {"lookalikes_planted": spread["lookalikes_planted"],
                              "lookalikes_fallen_for": spread["lookalikes_fallen_for"],
                              "settled_pct": spread["settled_pct"],
                              "ledgers_with_more_wrong_than_baseline": {
                                  "candidate_v1_0_alone": spread["ledgers_where_candidate_v1_0_had_more_wrong"],
                                  "candidate_v1_1_alone": spread["ledgers_where_candidate_v1_1_alone_had_more_wrong"],
                                  "both_with_twin_control": spread["ledgers_where_candidate_has_more_wrong"]}},
            "holdout": {"ledgers": ledgers, "cases_per_shape": ledgers * per_shape, "shapes": shapes,
                        "fallen_for": {v: sum(shapes[k][v]["fallen_for"] for k in shapes) for v in names},
                        "cases": ledgers * per_shape * len(shapes), "all_payments": every,
                        "wrong_matches_per_1000": {v: round(float(per_1000(v)), 1) for v in names}},
            "business_case_rate": {"extra_wrong_per_1000": round(float(rate), 1), "exact": [rate.numerator,
                                                                                         rate.denominator],
                                   "source": "held-out ledgers: candidate v1.1 alone minus today's matcher alone",
                                   "with_twin_control_on_both": round(float(rate_with_control), 1)},
            "twin_control_cost": control_cost,
            "frozen": frozen, "label": "synthetic · measured",
            "note": "v1.0 fell for every planted lookalike, so the controls blocked it. v1.1 was designed after that, "
                    "by the author of the lookalikes, so its planted result is not independent. The held-out shapes "
                    "were written after v1.1 was frozen, and v1.1 fell for many of them. The correct outcome for "
                    "every lookalike is a person, because the true settlement has not arrived."}


def play_cases(db: Database, truth: dict[str, Any]) -> None:
    """A scripted working day. It uses the ground truth to pick cases that exercise every path, mistakes included."""
    c = Cases(db)
    a1, a2 = identify("u-analyst-1"), identify("u-analyst-2")
    r1, r2 = identify("u-reviewer-1"), identify("u-reviewer-2")
    by_customer = {i.customer_id: i for i in identities().values() if i.customer_id}
    kinds: dict[str, list[dict[str, Any]]] = {}
    for row in c.list(a1):
        kinds.setdefault(truth[row["a_id"]]["kind"], []).append(row)

    def key(case: dict[str, Any], step: str) -> str:
        return f"demo:{case['case_id']}:{step}"

    wrong: list[dict[str, Any]] = []
    for i, case in enumerate([x for x in kinds["ambiguous"] if x["state"] == "in_review"][:10]):
        right = truth[case["a_id"]]["b_ids"]
        pick = right
        if i in (2, 6):
            shown = c.matches(case["case_id"])[0]["evidence"]["candidates"]
            pick = [next(x["record_id"] for x in shown if x["record_id"] not in right)]
            wrong.append(case)
        c.review(a1, case["case_id"], key(case, "review"), "match", "Closest date to the remittance advice", pick)
    for i, case in enumerate([x for x in kinds["stripped"] if x["state"] == "in_review"][:30]):
        c.review(a1 if i % 2 else a2, case["case_id"], key(case, "review"), "match",
                 "Same amount and payee, name shortened by the bank", truth[case["a_id"]]["b_ids"])
    for case in [x for x in kinds["decoy"] if x["state"] == "in_review"][:4]:
        c.review(a2, case["case_id"], key(case, "review"), "no_match", "Different payee, same amount by chance")

    lookalikes = [x for x in kinds["lookalike"] if x["state"] == "matched"]
    for i, case in enumerate(wrong + lookalikes):
        who = by_customer[case["customer_id"]]
        spanish = i % 2 == 1
        c.challenge(who, case["case_id"], key(case, "challenge"), "wrong_payment",
                    "Este pago corresponde a otra factura." if spanish else "This payment belongs to another invoice.",
                    "es" if spanish else "en")
        c.review(r1, case["case_id"], key(case, "ruling"), "correct",
                 "The customer is right: the settlement belongs to another payment", truth[case["a_id"]]["b_ids"])
        c.correct(r2, case["case_id"], key(case, "correct"))
    exact = [x for x in kinds["exact"] if x["state"] == "matched"]
    c.challenge(by_customer[exact[0]["customer_id"]], exact[0]["case_id"], key(exact[0], "challenge"), "wrong_amount",
                "The amount looks wrong to us.")
    c.review(r1, exact[0]["case_id"], key(exact[0], "ruling"), "uphold",
             "Reference and amount both agree with the settlement file")
    who = by_customer[exact[1]["customer_id"]]
    c.challenge(who, exact[1]["case_id"], key(exact[1], "challenge"), "already_paid",
                "Ya pagamos esta factura en diciembre.", "es")
    c.escalate(who, exact[1]["case_id"], key(exact[1], "escalate"), "es")


def record_finance(db: Database, r: dict[str, Any], scenario_id: str) -> None:
    """Every projected cost and benefit, once, with one owner and an evidence reference."""
    owner = "Reconciliation operations manager (simulated)"
    n = 0

    def add(amount: int, unit: str, category: str, ev: str, benefit: str | None = None) -> None:
        nonlocal n
        n += 1
        ledger.add_entry(db, {"entry_id": make_id("FIN", 230000 + n), "benefit_id": benefit, "owner": owner,
                              "period": "FY2027", "amount_minor": amount, "currency": "USD", "unit": unit,
                              "cost_category": category, "kind": "forecast", "evidence_id": ev,
                              "status": "projected", "scenario_id": scenario_id})

    cmp_ = r["comparison"]
    for arm, ev in (("baseline", "EV-230001"), ("candidate", "EV-230001")):
        unit = f"cents per {cmp_[arm]['attempts']} attempts, {arm} arm"
        add(-cmp_[arm]["attempt_cost_minor"], unit, f"model_attempts_{arm}", ev)
        add(-cmp_[arm]["rework_cost_minor"], unit, f"rework_{arm}", ev)
    bc = r["business_case"]
    add(-bc["shadow_test"]["model_cost_minor"], "cents, one time", "shadow_test_model_calls", "EV-230008")
    add(-bc["shadow_test"]["validation_minor"], "cents, one time", "shadow_test_validation", "EV-230008")
    add(-bc["onboarding"]["one_time_minor"], "cents, one time", "onboarding_experiment", "EV-230015")
    ledger.add_benefit(db, benefit_id="BEN-230001", owner=owner, initiative_id="INI-230001", type_="time_released",
                       process="payment reconciliation", metric="analyst rework", population="Ledgerline customers",
                       period="FY2027")
    ledger.add_benefit(db, benefit_id="BEN-230002", owner="Head of Product (simulated)", initiative_id="INI-230001",
                       type_="revenue", process="payment reconciliation", metric="billable resolved cases",
                       population="Ledgerline customers", period="FY2027")


def analyse(db: Database, truth: dict[str, Any]) -> dict[str, Any]:
    base = scenario.get(db, scenario.BASELINE_ID)
    a, sd = base["assumptions"], base["seed"]
    cheap = scenario.variant(db, scenario.BASELINE_ID, {"candidate_cost_per_attempt_minor": 20}, iso(START))
    if not db.count("cohorts"):
        cohorts.store(db, cohorts.generate(sd))
    cohort_report = cohorts.report(cohorts.load(db))
    evals = evaluate_arms(db, truth)
    outcome = {**Cases(db).outcome_counts(), "label": "synthetic · measured",
               "note": "After one scripted working day. The script chose which cases people worked."}
    book = econ.book(a, s23_scenarios.week4_bp(cohort_report))
    plan = s23_experiment.matcher_plan(sd, a["cases_per_arm"])
    s23_experiment.register(db, plan, iso(START))
    seg = cohort_report["segments"]["selfserve"]
    onboarding = s23_experiment.onboarding_plan(sd, seg["week4"]["rate"],
                                                seg["registrations"] // config()["cohorts"]["weeks"])
    s23_experiment.register(db, onboarding, iso(START))
    r = {"comparison": {**econ.compare(a), "scenario_id": base["scenario_id"], "assumptions": a},
         "cheaper": {**econ.compare(cheap["assumptions"]), "scenario_id": cheap["scenario_id"],
                     "parent_id": cheap["parent_id"], "assumptions": cheap["assumptions"]},
         "matching": evals, "thresholds": threshold_table(), "ledger_spread": (spread := ledger_spread()),
         "lookalikes": (lookalikes := lookalike_versions(spread, a)),
         "cohorts": cohort_report, "outcome": outcome,
         "book": book, "premium": econ.premium_case(a), "sensitivity": econ.sensitivity(a),
         "competitor": econ.competitor(a, config()["competitor"]["price_per_success_minor"]),
         "experiment": s23_experiment.run_matcher(db, plan, a, evals), "onboarding_plan": onboarding}
    r["business_case"] = s23_business_case.build(a, evals, outcome, cohort_report, book, lookalikes)
    return r


REPORT_FILES = {"comparison": "comparison", "cheaper": "comparison_cheaper", "matching": "matching",
                "thresholds": "thresholds", "ledger_spread": "ledger_spread",
                "cohorts": "cohorts", "outcome": "outcome_counts", "book": "book",
                "premium": "premium", "sensitivity": "sensitivity", "competitor": "competitor",
                "experiment": "experiment", "onboarding_plan": "onboarding_plan", "business_case": "business_case",
                "lookalikes": "lookalikes"}


def demo(db_path: Path | None = None) -> dict[str, Any]:
    """Rebuild everything from the seed. The previous synthetic database is replaced."""
    path = db_path or paths.db_path()
    reset(path)
    folder = seed()
    truth = load_truth(folder)
    db = open_store(path)
    try:
        clock = SimClock()
        imported = load_feeds(db, folder, clock.now())
        Cases(db, clock).run_matching()
        play_cases(db, truth)
        r = analyse(db, truth)
        rev = revision.code_revision()
        for p in config()["book"]["plans"]:
            with db.tx() as c:
                c.execute("INSERT OR REPLACE INTO plans VALUES (?,?,?)",
                          (p["plan_id"], scenario.BASELINE_ID, json.dumps(p, sort_keys=True)))
        s23_decisions.store_evidence(db, r, rev)
        s23_decisions.record(db, r)
        record_finance(db, r, scenario.BASELINE_ID)
        for name, file in REPORT_FILES.items():
            write_json(paths.reports() / f"{file}.json", r[name])
        write_json(paths.reports() / "scenarios_observed.json", s23_scenarios.run_all())
        write_json(paths.reports() / "import.json", imported)
        manifest = s23_export.write(db, r, truth, rev)
        evidence_ids = [e["evidence_id"] for e in evidence.all_records(db)]
        return {"imported": imported, "results": r, "manifest": manifest, "evidence": evidence_ids}
    finally:
        db.close()
