"""The Stage 26 demo. It needs no Docker: it reads the saved contract run, places the waves, records and exports.

A saved run that belongs to other code is refused, so an old result cannot stand in for a new program.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from meridian import paths
from meridian.core import evidence, scenario
from meridian.core.db import Database
from meridian.stages import s23_pipeline
from meridian.stages.s23_config import identify
from meridian.stages.s26_config import config
from meridian.stages.s26_release import Releases, retirement

RECOMMENDER, APPROVER = "u-platform-1", "u-cto-1"
AGAIN = "Run `python -m meridian contract` (it needs Docker)."


class NoRun(RuntimeError):
    pass


def run_path() -> Path:
    return paths.ROOT / "reports" / "stage-26" / "contract_run.json"


def saved_run(check: bool = True) -> dict[str, Any]:
    from meridian.stages.s26_contract import sources
    if not run_path().exists():
        raise NoRun(f"There is no saved contract run. {AGAIN}")
    run = json.loads(run_path().read_text(encoding="utf-8"))
    if run["checks_passed"] != run["checks_total"]:
        raise NoRun(f"The saved contract run has failed checks. {AGAIN}")
    if check and run["sources"] != (now := sources()):
        other = ", ".join(k for k in now if run["sources"].get(k) != now[k])
        raise NoRun(f"The saved contract run is out of date: {other} changed since. {AGAIN}")
    return run


def open_all(path: Path | None = None) -> tuple[Database, Releases]:
    db = s23_pipeline.open_store(path or paths.db_path())
    evidence.version_changed(db, "data_version", config()["data_version"], "EV-26")
    evidence.version_changed(db, "policy_version", f"rules-{config()['rules_version']}", "EV-26")
    return db, Releases(db)


def acceptance(run: dict[str, Any]) -> dict[str, Any]:
    """The checks of the saved run, by test."""
    tests: dict[str, list[dict[str, Any]]] = {}
    for c in run["checks"]:
        tests.setdefault(c["test"], []).append({"check": c["check"], "passed": c["passed"]})
    return {"label": "synthetic · measured", "recorded_at": run["recorded_at"], "checks": run["checks_total"],
            "checks_passed": run["checks_passed"],
            "tests": [{"test": t, "passed": sum(c["passed"] for c in rows), "total": len(rows), "checks": rows}
                      for t, rows in sorted(tests.items())]}


def case_in_batch(run: dict[str, Any], case: dict[str, Any]) -> dict[str, Any]:
    """The missing credit of the loyalty case is one purchase in the fixed batch. Both services must post it."""
    from meridian.stages.s26_contract import SAVED
    rows = csv.DictReader(io.StringIO((SAVED / "batch_120" / "postings.csv").read_text(encoding="utf-8")))
    hit = [r for r in rows if int(r["points"]) == case["points"]]
    if len(hit) != 1:
        raise RuntimeError(f"exactly one posting should have {case['points']} points, and {len(hit)} have")
    return {**{k: case[k] for k in ("case_id", "points", "status", "source", "fixture")}, "line": int(hit[0]["line"]),
            "txn_id": hit[0]["txn_id"], "member_id": hit[0]["member_id"]}


def results(run: dict[str, Any]) -> dict[str, Any]:
    from meridian.stages import s26_devstudy, s26_inputs, s26_scenarios, s26_waves
    up, case = s26_inputs.capacity(), s26_inputs.loyalty_case()
    return {"run": run, "capacity": up, "case": case, "case_in_batch": case_in_batch(run, case),
            "waves": s26_waves.place(up), "business_case": s26_waves.business_case(), "retirement": retirement(run),
            "developer_study": s26_devstudy.public(s26_devstudy.summary()), "scenarios": s26_scenarios.run_all(),
            "acceptance": acceptance(run)}


def demo(db_path: Path | None = None) -> dict[str, Any]:
    from meridian.core import revision
    from meridian.stages import s26_decisions, s26_export
    run = saved_run()
    db, releases = open_all(db_path)
    try:
        if evidence.all_records(db, "EV-26"):
            raise RuntimeError("Stage 26 has already run on this database. Rebuild every stage with "
                               "`python -m meridian demo`.")
        r, rev = results(run), revision.code_revision()
        scenario_id = scenario.get(db, scenario.BASELINE_ID)["scenario_id"]
        releases.import_run(run)
        ready = releases.list(identify(RECOMMENDER))[-1]
        releases.recommend(identify(RECOMMENDER), ready["release_id"], "demo-recommend",
                           "Both services give the same answers, and the way back works")
        s26_decisions.store_evidence(db, r, rev)
        s26_decisions.record(db, r, scenario_id)
        reports = {"acceptance": r["acceptance"], "business_case": r["business_case"],
                   "scenarios_observed": r["scenarios"], "retirement": r["retirement"],
                   "wave_plan": {"label": "synthetic · projected", "input": {k: r["capacity"][k] for k in (
                       "status", "source", "active_plan_id")}, "plans": r["waves"]},
                   "developer_study": r["developer_study"], "loyalty_case": r["case_in_batch"],
                   "releases": {"label": "synthetic · measured", "releases": releases.list(identify(RECOMMENDER))}}
        for name, body in reports.items():
            s23_pipeline.write_json(paths.reports(26) / f"{name}.json", body)
        manifest = s26_export.write(s26_export.build(db, r, releases), r, rev)
        return {"results": r, "manifest": manifest}
    finally:
        db.close()
