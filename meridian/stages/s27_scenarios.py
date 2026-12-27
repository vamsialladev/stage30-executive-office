"""Scenarios 19, 20 and 21, each on a throwaway database."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from meridian.core import scenario
from meridian.core.ids import canonical
from meridian.stages import s27_capacity as capacity
from meridian.stages.s22_scenarios import answer
from meridian.stages.s23_pipeline import baseline, open_store
from meridian.stages.s23_scenarios import fixture
from meridian.stages.s27_config import DISCLOSURE, config
from meridian.stages.s27_costs import lines
from meridian.stages.s27_office import Serving

STAGE_SCENARIOS = ("19", "20", "21")
# The drills use the plan's floor, so that a scenario never depends on another stage's file.
FLOOR = {**config()["floor_stand_in"], "source": "config/stage27.json", "simulated_only": False, "problems": []}


@contextmanager
def sandbox() -> Iterator[Serving]:
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        s = Serving(open_store(Path(tmp) / "drill.db"), floor=lambda: FLOOR)
        try:
            s.set_up()
            yield s
        finally:
            s.db.close()


def _higher_prices(changed: dict[str, Any]) -> dict[str, Any]:
    """The vendor really raises its price, while a recommendation waits for the CFO."""
    from meridian.stages.s27_pipeline import people

    p, base = people(), scenario.GROUP_ID
    with sandbox() as s:
        first = s.recommend(p["platform"], "d:1", base, "D", 0, "The cheapest way that is good enough")["case_id"]
        s.decide(p["cfo"], "d:2", first, "approved", "Inside the budget")
        waiting = s.recommend(p["platform"], "d:3", base, "D", 0, "Keep it for the next year")["case_id"]
        for _ in range(2):
            s.record_prices(p["platform"], "d:4", changed["price_change_bp"], "The vendor wrote to us")
        found, moved = s.options(), [e for e in s.entries() if e["what"] == "price change"]
        return {
            "price_lists": s.tariff(),
            "ledger_changes": len(moved),
            "change_minor": moved[0]["amount_minor"],
            "approving_the_old_recommendation": answer(
                lambda: s.decide(p["cfo"], "d:5", waiting, "approved", "It was fine last week")
            ),
            "choice": found["choice"],
            "works": found["works"],
        }


def _shortage(changed: dict[str, Any]) -> dict[str, Any]:
    c = config()["capacity"]
    normal, short = (capacity.queue(c["planned_peak"], workers=n) for n in (c["workers"], changed["workers"]))
    return {
        "normal_refused": normal["refused"],
        "tasks_are_refused": short["refused"] > 0,
        "limit_an_hour": short["limit_an_hour"],
        "slower_p95": short["p95_s"] > normal["p95_s"],
        "people_for_critical_tasks": capacity.people_by_hand()["people"],
    }


def _private(changed: dict[str, Any]) -> dict[str, Any]:
    """A division wants its own private machines. All fixed costs would be its own."""
    n, o = changed["tasks"], config()["options"]["E"]
    alone = lines("E", tasks=n)
    shared = (
        lines("D", tasks=n)["api_calls"]
        + sum(lines("D")[k] for k in ("infrastructure", "support", "egress")) * n // config()["tasks_a_year"]
        + lines("D", tasks=n)["review"]
    )
    return {
        "private_minor": sum(alone.values()),
        "share_of_the_common_way_minor": shared,
        "cheaper": "private" if sum(alone.values()) < shared else "common",
        "good_enough": o["overall_bp"] >= 9500 and o["critical_bp"] >= 9500,
    }


OBSERVE = {"19": _higher_prices, "20": _shortage, "21": _private}


def run(sid: str) -> dict[str, Any]:
    f, before = fixture(sid), canonical(baseline())
    seen = OBSERVE[sid](f["changed_input"])
    wrong = {k: {"expected": v, "observed": seen.get(k)} for k, v in f["expected"].items() if seen.get(k) != v}
    return {
        "scenario": sid,
        "name": f["name"],
        "observed": seen,
        "passed": not wrong,
        "differences": wrong,
        "baseline_unchanged": canonical(baseline()) == before,
        "expected_file": f"fixtures/scenarios/{sid}.json",
        "recovery": f["recovery"],
        "customer_impact": f["customer_impact"],
        "label": "synthetic · measured",
    }


def run_all() -> dict[str, Any]:
    results = [run(s) for s in STAGE_SCENARIOS]
    return {
        "stage": 27,
        "results": results,
        "passed": sum(r["passed"] for r in results),
        "total": len(results),
        "disclosure": DISCLOSURE,
    }
