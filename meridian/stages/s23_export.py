"""Stage 23's export: the contract later stages read. One JSON file per record type plus a manifest with checksums."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from meridian import paths
from meridian.core import decisions, evidence, ledger, revision, scenario
from meridian.core.approvals import Identity
from meridian.core.clock import START, iso
from meridian.core.db import Database
from meridian.core.ids import make_id
from meridian.stages.s23_cases import OPEN_STATES, Cases
from meridian.stages.s23_config import config

SCHEMA_VERSION = "1.0"
RECORDS = ("disputed_exceptions", "resolution_proposals", "cost_entries", "appeals", "outcome_counts",
           "product_economics", "representative_tasks", "decisions", "evidence")
PUBLIC_RECORD = ("record_id", "feed", "customer_id", "amount_minor", "fee_minor", "currency", "booked_on",
                 "reference", "payee")


def _clean(r: dict[str, Any]) -> dict[str, Any]:
    return {k: r[k] for k in PUBLIC_RECORD}


def build(db: Database, r: dict[str, Any], truth: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    cases = Cases(db)
    who = Identity("svc-export", "Export", "service", cases.tenant)
    views = [cases.view(who, row["case_id"]) for row in cases.list(who)]
    base = scenario.get(db, scenario.BASELINE_ID)
    common = {"scenario_id": base["scenario_id"], "tenant": cases.tenant, "origin": "synthetic"}
    out: dict[str, list[dict[str, Any]]] = {k: [] for k in RECORDS}
    for v in views:
        first, latest = v["original_decision"], v["decisions"][-1]
        challenged = any(e["type"] == "challenged" for e in v["events"])
        if first["route"] == "auto_matched" and not challenged:
            continue
        out["disputed_exceptions"].append(
            {**common, "case_id": v["case_id"], "customer_id": v["customer_id"], "route": first["route"],
             "reason": first["reason"], "state": v["state"], "disputed": challenged, "open": v["state"] in OPEN_STATES,
             "value_minor": v["value_minor"], "currency": v["currency"], "status": "measured",
             "source_records": [_clean(x) for x in v["records"].values()],
             "events": [{k: e[k] for k in ("event_id", "action_key", "actor", "ts", "state", "prior_event_id", "type",
                                           "payload_hash")} for e in v["events"]]})
        if v["state"] in OPEN_STATES:
            suggested = first["b_ids"] if first["route"] == "analyst_review" else []
            ruling = next((e for e in reversed(v["events"]) if e["type"] == "review_recorded"), None)
            action = ("await_reviewer" if v["state"] in ("challenged", "correction_approved")
                      else "confirm_match" if suggested and not ruling else "request_settlement")
            out["resolution_proposals"].append(
                {**common, "proposal_id": make_id("PRP", 230000 + len(out["resolution_proposals"]) + 1),
                 "case_id": v["case_id"], "action": action, "b_ids": suggested if action == "confirm_match" else [],
                 "amount_minor": v["value_minor"], "currency": v["currency"], "proposed_by": latest["actor"],
                 "reason": latest["reason"], "requires_human_approval": True, "status": "projected",
                 "blocked_approvers": sorted({e["actor"] for e in v["events"]
                                              if e["type"] in ("challenged", "review_recorded", "corrected")})})
        if challenged:
            ch = [e for e in v["events"] if e["type"] == "challenged"][-1]
            after = [e for e in v["events"] if e["event_id"] > ch["event_id"]]
            ruling = next((e for e in reversed(after) if e["type"] == "review_recorded"), None)
            fix = v["corrections"][-1] if v["corrections"] else None
            contested = [m for m in v["decisions"] if m["decided_at"] <= ch["ts"]][-1]
            out["appeals"].append(
                {**common, "appeal_id": make_id("APL", 230000 + len(out["appeals"]) + 1), "case_id": v["case_id"],
                 "customer_id": v["customer_id"], "raised_at": ch["ts"], "reason": ch["payload"]["reason"],
                 "language": ch["payload"]["lang"], "escalated_to_person": v["escalated"],
                 "original_decision": {k: contested[k] for k in ("match_id", "route", "reason", "b_ids", "actor",
                                                                 "decided_at")},
                 "outcome": ruling["payload"]["outcome"] if ruling else None,
                 "outcome_reason": ruling["payload"]["reason"] if ruling else "still open: no reviewer has ruled yet",
                 "reviewer": ruling["actor"] if ruling else None,
                 "correction": {k: fix[k] for k in ("correction_id", "outcome", "corrected_b_ids", "applied_by",
                                                    "applied_at")} if fix else None,
                 "value_minor": v["value_minor"], "currency": v["currency"], "status": "measured"})
    units = {f"{kind}_{arm}": (arm, base["assumptions"][f"{arm}_cost_per_attempt_minor"] if kind == "model_attempts"
                               else base["assumptions"]["rework_per_failure_minor"],
                               r["comparison"][arm]["attempts" if kind == "model_attempts" else "failures"])
             for kind in ("model_attempts", "rework") for arm in ("baseline", "candidate")}
    for e in ledger.entries(db, base["scenario_id"]):
        arm, unit_cost, qty = units.get(e["cost_category"], (None, None, None))
        out["cost_entries"].append({**e, "origin": "synthetic", "arm": arm, "unit_cost_minor": unit_cost,
                                    "quantity": qty})
    out["outcome_counts"].append({**common, **{k: v for k, v in r["outcome"].items() if k != "label"},
                                  "period": base["period"], "currency": base["currency"],
                                  "evidence_id": "EV-230012", "status": "measured",
                                  "ledger": "one synthetic ledger, one scripted working day"})
    econ_plans = [*r["book"]["plans"], r["premium"]["proposed"]]
    out["product_economics"] = [
        {**common, **{k: v for k, v in p.items() if k != "label"}, "period_basis": "one month",
         "currency": base["currency"], "proposed": p["plan_id"] == "premium", "status": "projected",
         "evidence_id": "EV-230010" if p["plan_id"] == "premium" else "EV-230009"} for p in econ_plans]
    out["representative_tasks"] = _tasks(cases, truth, common)
    out["decisions"] = decisions.all_latest(db, "DEC-23")
    now = iso(START)
    out["evidence"] = [e for e in evidence.all_records(db, "EV-23") if evidence.is_current(e, now)]
    cited = {i for d in out["decisions"] for i in d["evidence_ids"]}
    stale = sorted(cited - {e["evidence_id"] for e in out["evidence"]})
    if stale:
        raise evidence.EvidenceError(f"a decision cites evidence that is not current: {', '.join(stale)}")
    return out


def _tasks(cases: Cases, truth: dict[str, Any], common: dict[str, Any], per_kind: int = 5) -> list[dict[str, Any]]:
    """Up to five matching tasks of each kind, with the answer, so another stage can benchmark on the same work."""
    a_rows, b_rows = cases._feed("A"), cases._feed("B")
    seen: dict[str, int] = {}
    out = []
    for a in a_rows:
        t = truth[a["record_id"]]
        if seen.get(t["kind"], 0) >= per_kind:
            continue
        seen[t["kind"]] = seen.get(t["kind"], 0) + 1
        pool = [b for b in b_rows if b["customer_id"] == a["customer_id"]
                and (b["record_id"] in t["b_ids"] or b["amount_minor"] == a["amount_minor"]
                     or (a["reference"] and b["reference"] == a["reference"]))]
        out.append({**common, "task_id": make_id("TSK", 230000 + len(out) + 1), "kind": t["kind"],
                    "bank_record": _clean(a), "settlement_records": [_clean(b) for b in pool],
                    "expected_b_ids": t["b_ids"], "status": "measured"})
    return out


def write(db: Database, r: dict[str, Any], truth: dict[str, Any], rev: str) -> dict[str, Any]:
    folder = paths.exports()
    folder.mkdir(parents=True, exist_ok=True)
    base = scenario.get(db, scenario.BASELINE_ID)
    files = []
    for name, records in build(db, r, truth).items():
        body = {"schema_version": SCHEMA_VERSION, "stage": 23, "record_type": name, "records": records}
        text = json.dumps(body, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
        (folder / f"{name}.json").write_text(text, encoding="utf-8", newline="\n")
        files.append({"name": f"{name}.json", "record_type": name, "count": len(records),
                      "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()})
    manifest = {"stage": 23, "schema_version": SCHEMA_VERSION, "scenario_id": base["scenario_id"],
                "period": base["period"], "currency": base["currency"], "boundary": base["boundary"],
                "seed": base["seed"], "generated_at": iso(START), "code_revision": rev,
                "code_dirty": revision.inputs_dirty(), "data_version": config()["data_version"],
                "policy_version": config()["policy_version"], "producer_command": "python -m meridian demo",
                "fixture_inputs": [], "files": files}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False, sort_keys=True) + "\n",
                                          encoding="utf-8", newline="\n")
    return manifest


def verify(folder: Path | None = None) -> list[str]:
    """Recompute every checksum in the manifest. Returns the problems found."""
    folder = folder or paths.exports()
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    bad = []
    for f in manifest["files"]:
        p = folder / f["name"]
        if not p.exists():
            bad.append(f"{f['name']} is missing")
        elif hashlib.sha256(p.read_bytes()).hexdigest() != f["sha256"]:
            bad.append(f"{f['name']} does not match its checksum")
    return bad
