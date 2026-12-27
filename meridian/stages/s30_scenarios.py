"""Scenarios 28, 29 and 30, each on a throwaway database, with the published files of the other stages."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from meridian.core.ids import canonical
from meridian.stages.s22_scenarios import answer
from meridian.stages.s23_config import identify
from meridian.stages.s23_pipeline import baseline, open_store
from meridian.stages.s23_scenarios import fixture
from meridian.stages.s30_board import Inputs
from meridian.stages.s30_inputs import DISCLOSURE, read_all
from meridian.stages.s30_office import Board

STAGE_SCENARIOS = ("28", "29", "30")
WHO = {"caio": "u-group-caio", "board": "u-group-board", "cfo": "u-group-cfo", "recovery": "u-group-ops", "director": "u-group-program", "audit": "u-group-audit"}


def people() -> dict[str, Any]:
    return {k: identify(v) for k, v in WHO.items()}


@contextmanager
def sandbox(read: Callable[[], Inputs] = read_all) -> Iterator[Board]:
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        db = open_store(Path(tmp) / "drill.db")
        try:
            s = Board(db, read)
            s.set_up()
            yield s
        finally:
            db.close()


def _challenged(changed: dict[str, Any]) -> dict[str, Any]:
    p = people()
    with sandbox() as s:
        before = s.dataset()["headlines"]["H-09"]["value"]
        s.recommend(p["caio"], "d:1", "The first version of the page")
        c = s.challenge(p["board"], "d:2", changed["entry_id"], "The invoice is for another year")
        s.answer(p["cfo"], "d:3", c["challenge_id"], "withdrawn", "The invoice belongs to FY2026")
        old = answer(lambda: s.decide(p["board"], "d:4", 1, "approved", "It looks fine to me"))
        v = s.recommend(p["caio"], "d:5", "The page without the withdrawn saving")["version"]
        after = [s.dataset()["headlines"]["H-09"]["value"] for _ in range(3)]
        kept = [x["entry_id"] for x in s.dataset()["headlines"]["H-09"]["left_out"]]
        return {"before_minor": before, "after_minor": after[0], "same_after_three_times": len(set(after)) == 1, "old_version_approved": old, "new_version": v, "still_on_record": kept}


def _retire(changed: dict[str, Any]) -> dict[str, Any]:
    p = people()
    with sandbox() as s:
        def go(key: str, **more: str) -> str:
            return answer(lambda: s.retire(p["caio"], key, changed["asset_id"], **{"owner": "Payments operations manager (simulated)", "until": "2027-06-30", "reason": "The vendor ends it", **more}))
        nobody = go("d:1", owner="", moves_to="An analyst picks the reason by hand")
        nowhere = go("d:2")
        planned = go("d:3", moves_to="An analyst picks the reason by hand")
        return {"without_an_owner": nobody, "without_a_place_for_the_work": nowhere, "with_both": planned, "planned": [r["asset_id"] for r in s.retirements()], "owner": s.retirements()[0]["owner"]}


def _automation(changed: dict[str, Any]) -> dict[str, Any]:
    with sandbox() as s:
        a = s.strategy()["automation"]
        return {"answer": a["answer"], "stages_that_say_no": [r["stage"] for r in a["reasons"] if r["blocks"]], "every_reason_has_evidence": all(r["evidence_ids"] for r in a["reasons"])}


OBSERVE = {"28": _challenged, "29": _retire, "30": _automation}


def run(sid: str) -> dict[str, Any]:
    f, before = fixture(sid), canonical(baseline())
    seen = OBSERVE[sid](f["changed_input"])
    wrong = {k: {"expected": v, "observed": seen.get(k)} for k, v in f["expected"].items() if seen.get(k) != v}
    return {"scenario": sid, "name": f["name"], "observed": seen, "passed": not wrong, "differences": wrong, "baseline_unchanged": canonical(baseline()) == before,
            "expected_file": f"fixtures/scenarios/{sid}.json", "recovery": f["recovery"], "customer_impact": f["customer_impact"], "label": "synthetic · measured"}


def run_all() -> dict[str, Any]:
    results = [run(s) for s in STAGE_SCENARIOS]
    return {"stage": 30, "results": results, "passed": sum(r["passed"] for r in results), "total": len(results), "disclosure": DISCLOSURE}
