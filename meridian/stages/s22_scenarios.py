"""Scenarios 04, 05 and 06, and the drill that pauses Stage 24's agent. All on throwaway databases."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from meridian.core.ids import canonical
from meridian.stages import s22_gate as gate
from meridian.stages.s22_release import Governance
from meridian.stages.s23_pipeline import baseline, open_store
from meridian.stages.s23_scenarios import fixture

STAGE_SCENARIOS = ("04", "05", "06")
NOTES = "AST-220003"


@contextmanager
def sandbox(**kw: Any) -> Iterator[Governance]:
    from meridian.stages.s22_pipeline import set_up
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        g = Governance(open_store(Path(tmp) / "drill.db"), **kw)
        try:
            set_up(g)
            yield g
        finally:
            g.db.close()


def answer(fn: Any) -> str:
    try:
        fn()
    except Exception as exc:  # noqa: BLE001  the name of the refusal is the observation
        return type(exc).__name__
    return "allowed"


def _open(g: Governance, case_id: str) -> list[str]:
    return [i["key"] for i in gate.still_open(g.gate(g.store.case(case_id)))]


def _policy(changed: dict[str, Any]) -> dict[str, Any]:
    from meridian.stages.s22_pipeline import approve, people
    p = people()
    with sandbox() as g:
        case_id = approve(g)
        before = _open(g, case_id)
        g.set_policy(p["committee"], "release-policy-2.0", "The committee wants a higher mark",
                     marks_bp={**g.policy()["marks_bp"], "elevated": changed["elevated_mark_bp"]})
        after = _open(g, case_id)
        release = answer(lambda: g.release(p["operator"], case_id, "t:go"))
        g.record_test(p["engineer"], "1.1.0", "s22-drill-2", rev="drill", test_set="payment-test-1.0",
                      **changed["retest"])
        better = _open(g, case_id)
        g.review(p["risk"], case_id, "t:again", "approved", "Checked again under the new policy")
        return {"before": before, "after_the_change": after, "release": release, "after_a_better_test": better,
                "after_a_new_review": _open(g, case_id)}


def _audit(changed: dict[str, Any]) -> dict[str, Any]:
    from meridian.stages.s22_pipeline import approve, people
    p = people()
    with sandbox() as g:
        case_id = approve(g)
        f = g.open_finding(p["audit"], NOTES, changed["severity"], "Nobody can show who may read the notes")
        blocked = answer(lambda: g.release(p["operator"], case_id, "t:go"))
        still = _open(g, case_id)
        g.resolve_finding(p["engineer"], f["finding_id"], "The access list was never written down",
                          "The list is written, and it is checked every month")
        return {"release_while_open": blocked, "open_item": still,
                "release_after_fix": answer(lambda: g.release(p["operator"], case_id, "t:go2"))}


def _retention(changed: dict[str, Any]) -> dict[str, Any]:
    from meridian.stages.s22_pipeline import approve, people
    p = people()
    with sandbox() as g:
        case_id, inv = approve(g), g.inventory
        before = len(inv.too_old(NOTES))
        inv.set_retention(p["audit"], NOTES, changed["retention_days"], "The new limit is one year")
        after = len(inv.too_old(NOTES))
        gone = inv.delete_old(p["operator"], NOTES)
        return {"too_old_before": before, "too_old_after": after, "deleted": gone["deleted"],
                "left_too_old": gone["left_too_old"], "kept": g.db.count("s22_rows"),
                "approval_still_covers_it": g.standing(g.store.case(case_id)) == "valid"}


OBSERVE = {"04": _policy, "05": _audit, "06": _retention}


def run(sid: str) -> dict[str, Any]:
    f, before = fixture(sid), canonical(baseline())
    seen = OBSERVE[sid](f["changed_input"])
    wrong = {k: {"expected": v, "observed": seen.get(k)} for k, v in f["expected"].items() if seen.get(k) != v}
    return {"scenario": sid, "name": f["name"], "observed": seen, "passed": not wrong, "differences": wrong,
            "baseline_unchanged": canonical(baseline()) == before, "expected_file": f"fixtures/scenarios/{sid}.json",
            "recovery": f["recovery"], "customer_impact": f["customer_impact"], "label": "synthetic · measured"}


def run_all() -> dict[str, Any]:
    results = [run(s) for s in STAGE_SCENARIOS]
    return {"stage": 22, "results": results, "passed": sum(r["passed"] for r in results), "total": len(results)}


def pause_drill() -> dict[str, Any]:
    """A critical incident here stops Stage 24's agent there, on a copy. Only its own risk officer lets it back."""
    from meridian.stages import s24_pipeline
    from meridian.stages.s22_pipeline import approve, people
    from meridian.stages.s24_config import DISPUTE_AGENT
    p = people()
    with s24_pipeline.sandbox() as desk:
        who = s24_pipeline.people()
        todo = s24_pipeline.refundable(desk, 2)
        before = answer(lambda: desk.start(who["a1"], todo[0]))
        with sandbox(on_pause=lambda why: desk.registry.suspend_automatically(DISPUTE_AGENT, why)) as g:
            case_id = approve(g)
            g.release(p["operator"], case_id, "t:go")
            g.open_incident(p["operator"], "t:stop", case_id, "critical", "monitoring", "Three wrong reasons in a day")
            state = g.store.state(case_id)
        stopped = answer(lambda: desk.start(who["a1"], todo[1]))
        agent = desk.registry.agent(DISPUTE_AGENT)["status"]
        desk.registry.reinstate(who["risk"], DISPUTE_AGENT, "The finding is resolved and the test passed")
        return {"status": "run", "agent_before": before, "version": state, "agent_status": agent,
                "agent_after_the_pause": stopped, "agent_after_reinstating": answer(
                    lambda: desk.start(who["a1"], todo[1])), "label": "synthetic · measured"}
