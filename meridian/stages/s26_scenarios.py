"""Scenario fixtures 16 to 18. Expected values live in fixtures/, observed values in reports/, and never mix.

The Java services ran in the saved contract run. What Python can work out again, it works out again here.
"""

from __future__ import annotations

from typing import Any

from meridian import paths
from meridian.core.ids import canonical
from meridian.stages import s26_gate as gate
from meridian.stages.s23_scenarios import fixture
from meridian.stages.s26_docker import CONTRACT
from meridian.stages.s26_release import retirement

STAGE_SCENARIOS = ("16", "17", "18")


def _run() -> dict[str, Any]:
    from meridian.stages.s26_pipeline import saved_run
    return saved_run()


def _generated(run: dict[str, Any]) -> dict[str, Any]:
    seen = next(g for g in run["gate_history"] if g["candidate"] == "generated-change")
    last, batch = run["gate_history"][-1], seen["batches"]["batch_120"]
    return {"verdict": seen["verdict"], "both_services_reconcile": all(batch["reconciled"].values()),
            "every_difference_named": all(r["member_id"] and r["old"] != r["new"] for r in batch["records"]),
            "after_going_back": last["verdict"], "differences_after_going_back": len(last["batches"]["batch_120"][
                "records"]), "stopped_run_is_kept": any(g["verdict"] == gate.STOPPED for g in run["gate_history"]),
            "detail": {"lines": [r["line"] for r in batch["records"]]}}


def _acquired(run: dict[str, Any], changed: dict[str, Any]) -> dict[str, Any]:
    text = (CONTRACT / changed["file"]).read_text(encoding="utf-8")
    seen = run["acquired_company"]
    from meridian.stages.s26_contract import sha
    return {"records": len(gate.record_lines(text)), "posted": seen["posted"], "reasons": sorted(set(seen["reasons"])),
            "rejected_with_a_reason": len(seen["reasons"]), "source_file_unchanged": seen["source_sha256"] == sha(text),
            "detail": {"reason_by_line": seen["reasons"]}}


def _retire(run: dict[str, Any], changed: dict[str, Any]) -> dict[str, Any]:
    now = retirement(run)
    one_open = retirement(run, told={**dict.fromkeys((r["criterion"] for r in now["criteria"]), True),
                                     changed["still_open"]: False})
    return {"today": now["verdict"], "with_one_open": one_open["verdict"], "open": one_open["open"],
            "archive_restored": run["archive"]["restored"],
            "archive_gives_saved_answers": run["archive"]["reproduces_saved_answers"],
            "detail": {"open_today": now["open"], "files_in_archive": run["archive"]["files"]}}


def observe(sid: str, changed: dict[str, Any]) -> dict[str, Any]:
    run = _run()
    if sid == "16":
        return _generated(run)
    if sid == "17":
        return _acquired(run, changed)
    if sid == "18":
        return _retire(run, changed)
    raise ValueError(f"scenario {sid} is not owned by Stage 26")


def run_one(sid: str) -> dict[str, Any]:
    f = fixture(sid)
    seen = observe(sid, f["changed_input"])
    detail = seen.pop("detail", {})
    wrong = {k: {"expected": f["expected"].get(k), "observed": seen.get(k)} for k in sorted({*f["expected"], *seen})
             if canonical(f["expected"].get(k)) != canonical(seen.get(k))}
    return {"scenario": sid, "name": f["name"], "passed": not wrong, "observed": seen, "differences": wrong,
            "detail": detail, "fixture": f"fixtures/scenarios/{sid}.json", "customer_impact": f["customer_impact"],
            "recovery": f["recovery"]}


def run_all() -> dict[str, Any]:
    results = [run_one(s) for s in STAGE_SCENARIOS]
    return {"label": "synthetic · measured", "from": f"{paths.reports(26).name}/contract_run.json, a saved run",
            "passed": sum(r["passed"] for r in results), "total": len(results), "results": results}
