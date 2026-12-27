"""Stage 26's export for Stage 30: parity results, the risks that remain, the wave plan, decisions and evidence."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from meridian import paths
from meridian.core import decisions, evidence, revision, scenario
from meridian.core.clock import START, iso
from meridian.core.db import Database
from meridian.core.ids import make_id
from meridian.stages.s23_export import verify
from meridian.stages.s26_config import config
from meridian.stages.s26_decisions import LOYALTY, OPERATIONS, PLATFORM, REVIEW
from meridian.stages.s26_release import Releases

SCHEMA_VERSION = "1.0"
RECORDS = ("parity_results", "remaining_risks", "wave_plan", "decisions", "evidence")
__all__ = ["RECORDS", "SCHEMA_VERSION", "build", "verify", "write"]

RISKS = (
    ("same_author", "An AI model wrote both services from the same two pages, so both could share one mistake",
     "Records worked out by hand first, two separate builders, a third check in Python, five planted faults",
     "A person who did not build this checks the hand-worked cases", PLATFORM, "EV-260002"),
    ("unknown_readers", "Somebody may read the old service's files without anybody knowing",
     "The old service stays until every reader is listed", "List the readers", OPERATIONS, "EV-260012"),
    ("no_running_cost", "Nobody knows what the old service costs to run, so the move may never pay back",
     "No saving is claimed, and wave 2 waits for an invoice", "Get one year of invoices", OPERATIONS, "EV-260010"),
    ("retirement_not_funded", "Two services may run side by side for longer than planned",
     "The six conditions and the missing engineer-weeks are on record", "Ask for the weeks in the next capacity plan",
     OPERATIONS, "EV-260011"),
    ("not_tried_at_scale", "Only 170 records and 12 members were tried, on one computer",
     "No claim is made about speed or size", "Shadow a full day of records before wave 1", PLATFORM, "EV-260005"),
    ("two_systems_for_support", "Support staff use two systems during the waves",
     "Both give the same reject codes", "Train the staff before wave 1", LOYALTY, "EV-260001"))
# A risk is not a figure, so it has no status word: measured, projected, target and unverified are for figures.


def _parity(r: dict[str, Any], releases: list[dict[str, Any]], common: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for g, rel in zip(r["run"]["gate_history"], releases, strict=True):
        for batch, b in g["batches"].items():
            old, new = b["summary"]["old"], b["summary"]["new"]
            out.append({**common, "result_id": make_id("PAR", 260001 + len(out)), "release_id": rel["release_id"],
                        "candidate": g["candidate"], "what": g["what"], "batch": f"loyalty/contract/{batch}.csv",
                        "rules_version": r["run"]["rules_version"], "verdict": b["verdict"], "reasons": b["reasons"],
                        "records": old["records"], "records_that_differ": len(b["records"]),
                        "files_that_differ": b["files_that_differ"], "both_reconcile": all(b["reconciled"].values()),
                        "old": {k: old[k] for k in ("posted", "ignored", "rejected", "points_posted")},
                        "new": {k: new[k] for k in ("posted", "ignored", "rejected", "points_posted")},
                        "differences": [{k: x[k] for k in ("line", "txn_id", "member_id")} for x in b["records"]],
                        "planted": g["candidate"].startswith(("fault-", "generated-")), "status": "measured",
                        "evidence_id": "EV-260001" if batch == "batch_120" else "EV-260002",
                        "recorded_at": r["run"]["recorded_at"]})
    return out


def build(db: Database, r: dict[str, Any], releases: Releases) -> dict[str, list[dict[str, Any]]]:
    from meridian.stages.s23_config import identify
    base = scenario.get(db, scenario.BASELINE_ID)
    common = {"scenario_id": base["scenario_id"], "tenant": config()["tenant"], "origin": "synthetic"}
    now = iso(START)
    out = {"parity_results": _parity(r, releases.list(identify("u-platform-1")), common),
           "remaining_risks": [{**common, "risk_id": make_id("RSK", 260001 + i), "risk": k, "what": what,
                                "response": done, "next_step": step, "owner": owner, "review_date": REVIEW,
                                "state": "open", "evidence_id": ev}
                               for i, (k, what, done, step, owner, ev) in enumerate(RISKS)],
           "wave_plan": [{**common, **p, "input_status": r["capacity"]["status"], "evidence_id": "EV-260011",
                          "status": "projected"} for p in r["waves"]],
           "decisions": decisions.all_latest(db, "DEC-26"),
           "evidence": [e for e in evidence.all_records(db, "EV-26") if evidence.is_current(e, now)]}
    cited = {i for d in out["decisions"] for i in d["evidence_ids"]} | {
        x["evidence_id"] for k in ("parity_results", "remaining_risks", "wave_plan") for x in out[k]}
    if stale := sorted(cited - {e["evidence_id"] for e in out["evidence"]}):
        raise evidence.EvidenceError(f"a record cites evidence that is not current: {', '.join(stale)}")
    return out


def write(records: dict[str, list[dict[str, Any]]], r: dict[str, Any], rev: str) -> dict[str, Any]:
    from meridian.stages.s23_pipeline import baseline
    folder, base, files = paths.exports(26), baseline(), []
    folder.mkdir(parents=True, exist_ok=True)
    for name in RECORDS:
        body = {"schema_version": SCHEMA_VERSION, "stage": 26, "record_type": name, "records": records[name]}
        text = json.dumps(body, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
        (folder / f"{name}.json").write_text(text, encoding="utf-8", newline="\n")
        files.append({"name": f"{name}.json", "record_type": name, "count": len(records[name]),
                      "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()})
    inputs = [{"stage": n, **{k: r[key][k] for k in ("source", "status", "files")}}
              for n, key in ((25, "capacity"), (28, "case"))]
    stand_ins = [{"file": r[key]["source"], "replace_with_stage": n}
                 for n, key in ((25, "capacity"), (28, "case")) if r[key]["fixture"]]
    manifest = {"stage": 26, "schema_version": SCHEMA_VERSION, "scenario_id": base["scenario_id"],
                "period": base["period"], "currency": base["currency"], "boundary": base["boundary"],
                "seed": base["seed"], "generated_at": iso(START), "code_revision": rev,
                "code_dirty": revision.inputs_dirty(), "data_version": config()["data_version"],
                "policy_version": f"rules-{config()['rules_version']}", "producer_command": "python -m meridian demo",
                "contract_run": {"recorded_at": r["run"]["recorded_at"], "sources": r["run"]["sources"],
                                 "producer_command": "python -m meridian contract"},
                "inputs": inputs, "fixture_inputs": stand_ins, "files": files}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False, sort_keys=True) + "\n",
                                          encoding="utf-8", newline="\n")
    return manifest
