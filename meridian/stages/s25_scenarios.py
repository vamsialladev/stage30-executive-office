"""Scenarios 13 to 15 and the acceptance checks. The expected values live in files; the observed are worked out here."""

from __future__ import annotations

import json
from typing import Any

from meridian.stages import s25_acquisition, s25_cover
from meridian.stages.s23_scenarios import fixture
from meridian.stages.s25_budget import costs, roster
from meridian.stages.s25_capacity import work_out
from meridian.stages.s25_config import LATER, PROJECTED, config, defaults

NUMBERS = ("13", "14", "15")


def _observe(number: str, x: dict[str, int], change: dict[str, int]) -> dict[str, Any]:
    after = {**x, **change}
    plan = work_out(after)
    if number == "13":
        seats = s25_cover.steady_seats(roster(after))
        lost = s25_cover.problems(s25_cover.first_names(), seats)
        named = {k: tuple(v) for k, v in config()["cover_after_departures"].items()}
        return {
            "unowned_before_reassignment": [k for k, v in lost.items() if any(e.startswith("the owner") for e in v)],
            "covered_after": sum(not v for v in s25_cover.problems(named, seats).values()),
            "moved": plan["moved"],
            "cover_needed": plan["cover_needed"],
        }
    if number == "14":
        return {
            "year_end_seats": costs(after)["seats_at_year_end"],
            "moved": plan["moved"],
            "protected_kept": [
                o["objective_id"] for o in plan["objectives"] if o["protected"] and o["quarter"] == o["planned_quarter"]
            ],
            "standby": plan["standby"],
        }
    good = work_out({**after, "reskill": 2})["moved"]
    return {
        "with_proficiency": good,
        "moved": plan["moved"],
        "objectives_lost_by_the_failure": [k for k, q in plan["moved"].items() if q == LATER and good.get(k) != LATER],
    }


def run(number: str) -> dict[str, Any]:
    """The expected values stay in the fixture. A difference is written down and never hidden."""
    from meridian.stages.s25_pipeline import load_upstream

    f = fixture(number)
    x = {**defaults(), **load_upstream()["values"]}
    seen = json.loads(json.dumps(_observe(number, x, f["changed_input"])))
    wrong = {k: {"expected": v, "observed": seen.get(k)} for k, v in f["expected"].items() if seen.get(k) != v}
    return {
        "scenario": number,
        "name": f["name"],
        "observed": seen,
        "passed": not wrong,
        "differences": wrong,
        "expected_file": f"fixtures/scenarios/{number}.json",
        "evidence": ["reports/stage-25/quarterly_plan.json", "reports/stage-25/budget.json"],
        "recovery": f["recovery"],
        "label": PROJECTED,
    }


def run_all() -> dict[str, Any]:
    results = [run(n) for n in NUMBERS]
    return {"stage": 25, "results": results, "passed": sum(r["passed"] for r in results), "total": len(results)}


def acceptance(p: Any) -> list[dict[str, Any]]:
    x = p.scenario(p.base_id())["assumptions"]
    forty, ours = costs({**x, "positions_funded": 40}), costs(x)
    freeze = work_out({**x, "freeze_from": 2})
    gone = roster({**x, "freeze_from": 2, "two_departures": 1})
    named = {k: tuple(v) for k, v in config()["cover_after_departures"].items()}
    acq = s25_acquisition.plan(x)

    def money(c: dict[str, Any]) -> list[int]:
        return [c[k]["total_minor"] // 100 for k in ("full_year", "this_year")] + [c["ceiling_minor"] // 100]

    rows = [
        ("S25-A1", "40 positions: full year, this year, ceiling", [9_560_000, 6_852_500, 9_500_000], money(forty)),
        ("S25-A1", "39 positions: full year, this year, ceiling", [9_366_000, 6_801_000, 9_500_000], money(ours)),
        ("S25-A1", "the most positions that fit", 39, ours["most_seats"]),
        (
            "S25-A2",
            "a freeze at 12 delays these commitments",
            {"OBJ-05": 3, "OBJ-06": LATER, "OBJ-07": LATER, "OBJ-08": LATER},
            freeze["moved"],
        ),
        (
            "S25-A2",
            "critical tests kept in their quarter in a freeze",
            3,
            sum(o["protected"] and o["quarter"] == o["planned_quarter"] for o in freeze["objectives"]),
        ),
        ("S25-A2", "QA weeks to agree in advance in a freeze", {"OBJ-03": {"qa": 2.4}}, freeze["standby"]),
        (
            "S25-A2",
            "critical services covered after two departures",
            5,
            sum(not v for v in s25_cover.problems(named, s25_cover.steady_seats(gone)).values()),
        ),
        (
            "S25-A3",
            "100-day plan: workstreams and dates",
            [4, 4],
            [len({m[k] for m in acq["milestones"]}) for k in ("workstream", "by")],
        ),
        (
            "S25-A3",
            "integration cost, low, mid and high",
            [414_000, 1_167_000, 2_334_000],
            [v["total_minor"] // 100 for v in acq["integration"].values()],
        ),
    ]
    return [{"acceptance": a, "check": c, "expected": e, "observed": o, "passed": e == o} for a, c, e, o in rows]
