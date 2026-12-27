"""Stage 30's published records: every version of the page, the headlines with their records, the gaps, the audit and the decisions."""

from __future__ import annotations

from typing import Any

from meridian.core import decisions, evidence, exports, scenario
from meridian.stages.s30_inputs import DISCLOSURE, NOT_A_JOB, REAL, SIMULATED, config, digest

RECORDS = ("board_pack", "headlines", "gaps", "audit_report", "decisions", "evidence")


def build(s: Any, r: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    end = {"origin": "synthetic", "disclosure": f"{DISCLOSURE} {NOT_A_JOB}"}
    d = r["dataset"]
    packs = [{**{k: p[k] for k in ("version", "dataset_id", "state", "recommendation", "dissent", "items", "owner", "review_date", "integrated")}, "scenario_id": r["shock"]["scenario_id"],
              "headlines": [{k: h[k] for k in ("id", "title", "unit", "value", "of", "state", "label")} for h in p["headlines"].values()], "gaps": len(p["gaps"]),
              "decided_by": p["decision"]["actor"] if p["decision"] else None, **end} for p in r["packs"]]
    heads = [{**{k: h[k] for k in ("id", "title", "unit", "value", "of", "added_up", "state", "why", "label", "note", "oldest_days")}, "dataset_id": d["dataset_id"],
              "rows": [{k: x[k] for k in ("record_id", "what", "amount", "stage", "file", "evidence_id", "evidence", "status")} | ({"note": "assumption"} if x["status"] == "unverified" else {}) for x in h["rows"]], **end} for h in d["headlines"].values()]
    return {"board_pack": packs, "headlines": heads, "gaps": [{**g, "dataset_id": d["dataset_id"], **end} for g in d["gaps"]],
            "audit_report": [{**{k: c[k] for k in ("check", "what", "result", "details", "label")}, "note": r["audit"]["note"], **end} for c in r["audit"]["checks"]],
            "decisions": [v for n in range(1, 5) for v in decisions.history(s.db, f"DEC-30000{n}")], "evidence": evidence.all_records(s.db, "EV-30")}


def write(s: Any, r: dict[str, Any], rev: str, inputs: dict[int, dict[str, Any]]) -> dict[str, Any]:
    records = build(s, r)
    now, have = s.now(), {e["evidence_id"]: e for e in records["evidence"]}
    for d in records["decisions"]:
        for i in d["evidence_ids"]:
            if i.startswith("EV-30") and (i not in have or not evidence.is_current(have[i], now)):
                raise evidence.EvidenceError(f"{d['decision_id']} cites {i}, which is not current")
    used = [{"stage": n, "source": x["source"], "code_revision": x["code_revision"], "status": REAL if x["state"] == REAL else "SIMULATED ONLY", "files": x["files"]}
            for n, x in inputs.items() if x["files"]]
    stand_ins = [{"file": f"{x['source']}/{f['name']}", "replace_with_stage": n} for n, x in inputs.items() if x["state"] == SIMULATED for f in x["files"]]
    return exports.write(30, records, scenario=scenario.get(s.db, scenario.BASELINE_ID), inputs=used, data_version=f"{config()['data_version']}+{digest(inputs)[:12]}",
                         policy_version=config()["policy_version"], rev=rev, fixture_inputs=stand_ins)
