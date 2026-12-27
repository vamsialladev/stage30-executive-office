"""Stage 22's published records, for Stage 29 (what to judge) and Stage 30 (what is owned, open and decided)."""

from __future__ import annotations

import csv
import io
from typing import Any

from meridian import paths
from meridian.core import decisions, evidence, exports, scenario
from meridian.stages import s22_inputs
from meridian.stages.s22_config import SUBJECT, config
from meridian.stages.s22_pipeline import people

RECORDS = ("inventory", "release_candidates", "policy_versions", "review_status", "issues", "decisions", "evidence")
LINE = ("asset_id", "kind", "name", "owner", "use", "tier", "geography", "status", "depends_on", "source")
REVIEWS = ("approval_id", "case_id", "version", "outcome", "reviewer", "reason", "policy_version", "ts", "expires_at")
EXCEPTIONS = ("exception_id", "case_id", "item", "reason", "owner", "granted_by", "ts", "ends_at")


def build(g: Any) -> dict[str, list[dict[str, Any]]]:
    common = {"scenario_id": scenario.BASELINE_ID, "origin": "synthetic"}
    now, risk = g.store.now(), people()["risk"]
    views = [g.view(risk, c["case_id"]) for c in g.store.cases("release")]
    inventory = []
    for a in g.inventory.all():
        r = g.inventory.right(a["asset_id"])
        inventory.append({**common, **{k: a[k] for k in LINE},
                          "version": a.get("version"), "contract": a.get("contract"),
                          "right_to_use": {k: r[k] for k in ("right_id", "status", "basis", "until")} if r else None,
                          "changes": len(g.inventory.changes(a["asset_id"]))})
    issues = [{**common, "issue_id": f["finding_id"], "about": f["about"], "incident_id": f["incident_id"],
               "severity": f["severity"], "text": f["text"], "status": "resolved" if f["resolved_by"] else "open",
               "cause": f["cause"], "fix": f["fix"]} for f in g.findings()]
    return {
        "inventory": inventory,
        "release_candidates": [{**common, "case_id": v["case_id"], "subject": SUBJECT, "version": v["body"]["version"],
                                "change": v["body"]["change"], "tier": v["body"]["tier"],
                                "artifact_hash": v["body"]["artifact_hash"], "datasets": v["body"]["datasets"],
                                "test_runs": [{"run_id": t["run_id"], "test_set": t["dataset_version"],
                                               "cases": t["attempts"], "passed": t["attempts"] - t["errors"]}
                                              for t in v["tests"]],
                                "test_label": "made-up counts, no model was run"} for v in views],
        "policy_versions": [{**common, "policy_version": p["version"], "in_force_from": p["from"],
                             "set_by": p["set_by"], "reason": p["reason"], "review_by": p["review_by"],
                             "marks_bp": p["marks_bp"], "may_be_excepted": p["may_be_excepted"]} for p in g.policies()],
        "review_status": [{**common, "case_id": v["case_id"], "subject": SUBJECT, "version": v["body"]["version"],
                           "state": v["state"], "verdict": v["verdict"], "open_checks": v["open"],
                           "submitted_by": v["opened_by"], "reviewer": v["approvals"][-1]["reviewer"]
                           if v["approvals"] else None, "approval_counts": v["standing"] == "valid",
                           "why": None if v["standing"] == "valid" else v["standing"], "as_of": now} for v in views],
        "issues": issues, "decisions": decisions.all_latest(g.db, "DEC-22"),
        "evidence": [e for e in evidence.all_records(g.db, "EV-22") if evidence.is_current(e, now)]}


def write(g: Any, r: dict[str, Any], up: dict[int, dict[str, Any]], rev: str) -> dict[str, Any]:
    records = build(g)
    lost = sorted({i for d in records["decisions"] for i in d["evidence_ids"]}
                  - {e["evidence_id"] for e in records["evidence"]})
    if lost:
        raise evidence.EvidenceError(f"a decision cites evidence that is not current: {', '.join(lost)}")
    inputs = [{"stage": s, "source": f"exports/stage-{s}", "code_revision": u["code_revision"],
               "status": "incomplete" if u["problems"] else "real local export", "files": u["files"]}
              for s, u in up.items()]
    v, stand_in = g.verdicts(), []
    if v["simulated_only"]:
        stand_in = [{"file": s22_inputs.STAND_IN, "replace_with_stage": 29}]
    else:
        inputs.append({"stage": 29, "source": v["source"], "code_revision": v["code_revision"],
                       "status": "incomplete" if v["problems"] else "real local export", "files": v["files"]})
    return exports.write(22, records, scenario=scenario.get(g.db, scenario.BASELINE_ID), inputs=inputs,
                         data_version=config()["data_version"], policy_version=config()["policy_version"], rev=rev,
                         fixture_inputs=stand_in)


def _csv(rows: list[dict[str, Any]], keys: tuple[str, ...]) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(keys)
    w.writerows([[row[k] for k in keys] for row in rows])
    return out.getvalue()


def write_lists(g: Any) -> None:
    """The reviewer log and the list of exceptions with their end dates, for a spreadsheet."""
    reviews = [dict(r) for r in g.db.rows("SELECT * FROM s22_approvals ORDER BY approval_id")]
    for name, rows, keys in (("reviewer_log", reviews, REVIEWS), ("exceptions", g.exceptions(), EXCEPTIONS)):
        (paths.reports(22) / f"{name}.csv").write_text(_csv(rows, keys), encoding="utf-8", newline="\n")
