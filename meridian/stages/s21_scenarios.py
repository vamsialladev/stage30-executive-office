"""Scenarios 01, 02 and 03, each on a throwaway database."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from meridian.core.ids import canonical
from meridian.stages.s21_config import DISCLOSURE, _stand_in, config
from meridian.stages.s21_finance import pilot, review
from meridian.stages.s21_office import CASH, Office
from meridian.stages.s22_scenarios import answer
from meridian.stages.s23_pipeline import baseline, open_store
from meridian.stages.s23_scenarios import fixture

STAGE_SCENARIOS = ("01", "02", "03")
# The drills use the planning costs, so that a scenario never depends on another stage's file.
SERVING = {**_stand_in(), "problems": [], "digest": "drill", "source": "planning costs, for a drill only", "simulated_only": False}


@contextmanager
def sandbox(serving: dict[str, Any] | None = None) -> Iterator[Office]:
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        s = Office(open_store(Path(tmp) / "drill.db"), serving=lambda: serving or SERVING)
        try:
            s.set_up()
            yield s
        finally:
            s.db.close()


def _roi_miss(changed: dict[str, Any]) -> dict[str, Any]:
    """The first documents show far less cash than the model. The rule stops the expansion."""
    from meridian.stages.s21_pipeline import people

    p = people()
    with sandbox() as s:
        s.observe(p["reviewer"], "d:1", CASH, "invoice", "INV-1001", changed["verified_minor"])
        again = answer(lambda: s.observe(p["reviewer"], "d:2", CASH, "invoice", "INV-1001", changed["verified_minor"]))
        v = s.hold_review(p["reviewer"], "d:3", changed["quarter"], "One document in the first quarter")
        return {"roi_bp": s.bridge()["roi_bp"], "forecast_to_date_minor": v["forecast_to_date_minor"], "verified_minor": v["verified_minor"],
                "expansion": v["expansion"], "same_document_again": again}


def _cut(changed: dict[str, Any]) -> dict[str, Any]:
    from meridian.stages.s21_pipeline import people

    p = people()
    with sandbox() as s:
        v = s.what_if(p["caio"], changed["portfolio_ceiling_minor"])
        lost = {r["id"]: r["state"] for r in v["rows"] if r["id"] in v["loses"]}
        return {"funded": v["count"]["funded"], "inside_the_ceiling": v["funded_minor"] <= changed["portfolio_ceiling_minor"],
                "blocked": [k for k, x in lost.items() if x == "blocked"], "cancelled": [k for k, x in lost.items() if x == "cancelled"],
                "deferred_by_the_cut": sum(x == "deferred" for x in lost.values()),
                "place_of_the_blocked_one": next(r["rank"] for r in v["rows"] if r["state"] == "blocked")}


def _resistance(changed: dict[str, Any]) -> dict[str, Any]:
    g = pilot(changed["adoption_bp"])
    low = min(config()["departments"], key=lambda d: (d["active"] * 10_000 // d["eligible"], d["name"]))
    with sandbox() as s:
        owner = next(b["owner"] for b in s.benefits() if b["benefit_id"] == CASH)
    return {"hours": g["hours"], "modelled_cash_minor": g["modelled_cash_minor"], "roi_bp": g["roi_bp"], "benefit_owner": owner,
            "ask_first": low["name"], "why": low["bottleneck"], "expansion": review(g["modelled_cash_minor"], None)["expansion"]}


OBSERVE = {"01": _roi_miss, "02": _cut, "03": _resistance}


def run(sid: str) -> dict[str, Any]:
    f, before = fixture(sid), canonical(baseline())
    seen = OBSERVE[sid](f["changed_input"])
    wrong = {k: {"expected": v, "observed": seen.get(k)} for k, v in f["expected"].items() if seen.get(k) != v}
    return {"scenario": sid, "name": f["name"], "observed": seen, "passed": not wrong, "differences": wrong,
            "baseline_unchanged": canonical(baseline()) == before, "expected_file": f"fixtures/scenarios/{sid}.json",
            "recovery": f["recovery"], "customer_impact": f["customer_impact"], "label": "synthetic · measured"}


def run_all() -> dict[str, Any]:
    results = [run(s) for s in STAGE_SCENARIOS]
    return {"stage": 21, "results": results, "passed": sum(r["passed"] for r in results), "total": len(results), "disclosure": DISCLOSURE}
