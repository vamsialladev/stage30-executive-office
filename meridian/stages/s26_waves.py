"""Places the migration inside Stage 25's capacity plan. A freeze moves the waves. It never moves or cuts the tests."""

from __future__ import annotations

import hashlib
from typing import Any

from meridian import paths
from meridian.core.money import fmt
from meridian.stages.s26_config import config

LABEL = "synthetic · projected"


def critical_tests() -> list[dict[str, str]]:
    """The files that decide a release, with their checksums. Every plan gets this same list."""
    folder = paths.ROOT / "loyalty" / "contract"
    return [{"file": f"loyalty/contract/{n}",
             "sha256": hashlib.sha256((folder / n).read_bytes().replace(b"\r\n", b"\n")).hexdigest()}
            for n in config()["critical_tests"]]


def _this_year(o: dict[str, Any]) -> bool:
    return isinstance(o["quarter"], int)


def _scope(wave_1: dict[str, Any], wave_2: dict[str, Any]) -> tuple[str, str]:
    if _this_year(wave_1) and _this_year(wave_2):
        return "all_members", "Every member is on the new service by year-end. The old one is not retired yet."
    if _this_year(wave_1):
        return "wave_1_only", "Stop after wave 1. Both services run, each member has one writer. Nothing is retired."
    return "tests_only", "Only the parity tests are done. The old service stays the writer for everybody."


def place(up: dict[str, Any]) -> list[dict[str, Any]]:
    tests, out = critical_tests(), []
    for p in up["plans"]:
        goals = {o["objective_id"]: o for o in p["objectives"] if o["stage"] == 26}
        parity, one, two = (goals[k] for k in ("OBJ-03", "OBJ-05", "OBJ-06"))
        scope, what = _scope(one, two)
        spare = {s["skill"]: s["free_weeks"] for q in p["quarters"] if q["quarter"] == parity["quarter"]
                 for s in q["skills"]}
        out.append({"plan_id": p["plan_id"], "plan_name": p["name"], "active": p["active"], "scope": scope,
                    "what_happens": what,
                    "steps": [{"step": config()["wave_objectives"][k], "objective_id": k, "protected": g["protected"],
                               "planned_quarter": g["planned_quarter"], "quarter": g["quarter"], "status": g["status"],
                               "moved": g["quarter"] != g["planned_quarter"], "weeks_by_skill": g["weeks_by_skill"]}
                              for k, g in (("OBJ-03", parity), ("OBJ-05", one), ("OBJ-06", two))],
                    "requests_for_approval": {"cover_needed_now": parity["cover_needed"],
                                              "cover_to_agree_in_advance": p["standby_cover"],
                                              "if_work_takes_longer_pct": p["standby_pct"]},
                    "free_weeks_in_the_test_quarter": spare,
                    "retirement": "Not this year. The capacity plan has no engineer-weeks for it.",
                    "critical_tests": tests})
    return out


def business_case() -> dict[str, Any]:
    """What must be true. The running cost of the old service is not known, so there is no saving here."""
    a = config()["inputs"]
    weeks = sum(a["weeks"].values())
    rows = []
    for pct in a["effort_range_pct"]:
        w = weeks * (100 + pct) // 100
        cost = round(w * a["annual_cost_per_engineer_minor"] / a["weeks_a_year"])
        rows.append({"effort_pct": pct, "weeks": w, "engineer_time_minor": cost,
                     "saving_needed_each_year_minor": {str(y): round(cost / y) for y in a["payback_years"]}})
    plan = next(r for r in rows if r["effort_pct"] == 0)
    return {"label": LABEL, "inputs": a, "weeks": weeks, "rows": rows, "as_planned": plan,
            "saving": None,
            "saving_note": "Whether it does is not known, because nobody has the running cost of the old service.",
            "not_included": ["Hosting", "Running both services at once", "Retirement", "Support training"],
            "summary": f"{weeks} engineer-weeks are worth {fmt(plan['engineer_time_minor'], 0)} of engineer time. To "
                       "pay back in 3 years, the move must save "
                       f"{fmt(plan['saving_needed_each_year_minor']['3'], 0)} a year."}
