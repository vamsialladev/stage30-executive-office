"""Stage 24's export: requests, receipts and the recovery timeline for Stage 28, and records for 22, 27, 29 and 30."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from meridian import paths
from meridian.core import decisions, evidence, revision, scenario
from meridian.core.clock import START, iso
from meridian.core.ids import make_id
from meridian.stages.s23_export import verify
from meridian.stages.s24_config import DISPUTE_AGENT, config, look_up
from meridian.stages.s24_desk import Desk
from meridian.stages.s24_pipeline import people

SCHEMA_VERSION = "1.0"
RECORDS = ("action_requests", "receipts", "recovery_timeline", "agent_registry", "workflow_metrics",
           "representative_tasks", "decisions", "evidence")
__all__ = ["RECORDS", "SCHEMA_VERSION", "build", "verify", "write"]


def _requests(desk: Desk, common: dict[str, Any]) -> list[dict[str, Any]]:
    who, out = people()["op"], []
    versions = {a["agent_id"]: a["version"] for a in desk.registry.agents()}
    for case in desk.list(who):
        rows = desk.db.rows("SELECT * FROM action_requests WHERE case_id = ? ORDER BY version", (case["case_id"],))
        approvals = desk.approvals(case)
        for r in rows:
            out.append({**common, "tenant": case["tenant"], "action_key": r["action_key"],
                        "request_version": r["version"], "latest": r["version"] == len(rows),
                        "case_id": r["case_id"], "proposal_id": case["proposal_id"], "agent_id": r["agent_id"],
                        "agent_version": versions[r["agent_id"]], "action": r["action"],
                        "payload": json.loads(r["payload"]), "payload_hash": r["payload_hash"],
                        "policy_version": r["policy_version"], "on_behalf_of": r["on_behalf_of"],
                        "requested_by": r["requested_by"], "requested_at": r["ts"], "case_state": case["state"],
                        "approvals": [{k: a[k] for k in ("approval_id", "approver", "role", "outcome", "payload_hash",
                                                         "policy_version", "evidence_hash", "reason", "ts",
                                                         "expires_at")}
                                      for a in approvals if a["request_version"] == r["version"]],
                        "status": "measured"})
    return out


def _receipts(desk: Desk, common: dict[str, Any]) -> list[dict[str, Any]]:
    return [{**common, "tenant": r["tenant"], "receipt_id": r["receipt_id"], "action_key": r["action_key"],
             "case_id": r["case_id"], "amount_minor": r["amount_minor"], "currency": r["currency"],
             "account_ref": r["account_ref"], "payload_hash": r["payload_hash"], "policy_version": r["policy_version"],
             "approvals": json.loads(r["approvals"]), "executed_at": r["executed_at"],
             "ledger_entry_id": r["entry_id"], "ledger_amount_minor": r["ledger_amount"], "ledger_source": r["source"],
             "posted_at": r["posted_at"], "simulated_provider": True, "status": "measured"}
            for r in desk.db.rows("SELECT r.*, l.entry_id, l.amount_minor AS ledger_amount, l.source, l.posted_at FROM "
                                  "refund_receipts r JOIN refund_ledger l ON l.receipt_id = r.receipt_id "
                                  "ORDER BY r.receipt_id")]


def timeline(play: dict[str, Any]) -> list[dict[str, Any]]:
    """The outage in order, then what a person still had to do. One flat list, so a reader can follow it down."""
    t, crash = play["timeline"], play["crash"]
    down = [r for r in play["refused"] if "provider is down" in r["what"]]
    out = [{"phase": "outage", "ts": crash["crashed_at"], "what": "worker_crashed_after_the_provider_paid",
            "case_id": crash["case_id"]}]
    out += [{"phase": "outage", "ts": r["ts"], "what": r["what"].replace(" ", "_"), "case_id": r["case_id"]}
            for r in down]
    out += [{"phase": "recovery", "ts": s["ts"], "what": s["step"], "case_id": s["case_id"],
             "codes": s.get("codes", []), "receipt_id": s.get("receipt_id")} for s in t["steps"]]
    out += [{"phase": "manual_exception", "ts": t["ended_at"], "what": "needs_a_person", "case_id": e["case_id"],
             "codes": e["codes"], "amount_minor": e["amount_minor"],
             "worked_later": e["case_id"] in play["worked_by_a_person"]} for e in t["manual_exceptions"]]
    out += [{"phase": "unresolved", "ts": t["ended_at"], "what": u["state"], "case_id": u["case_id"],
             "amount_minor": u["amount_minor"]} for u in t["unresolved"]]
    return [{"entry_id": make_id("RTL", 240001 + i), "receipt_id": None, "amount_minor": None, "codes": [],
             "worked_later": None, **e} for i, e in enumerate(out)]


def _metrics(m: dict[str, Any], common: dict[str, Any]) -> list[dict[str, Any]]:
    w, rec, q = m["t-fins"], m["recovery"], m["proposal_quality"]
    rows = [(k, w[k]["numerator"], w[k]["denominator"], "started cases", ev)
            for k, ev in (("completion", "EV-240002"), ("escalation", "EV-240003"), ("intervention", "EV-240004"))]
    rows += [("cost_per_successful_task", w["agent_spend_minor"], w["successful_tasks"],
              "cents of fictional step cost per settled refund", "EV-240005"),
             ("duplicate_effects", w["duplicate_effects"], m["replays"]["sent"], "repeated requests", "EV-240001"),
             ("wrong_proposals", q["wrong"], q["proposals"], "proposals", "EV-240006"),
             ("recovery_time", rec["simulated_minutes"], 1, "simulated minutes, one per recorded step", "EV-240007"),
             ("recovered_without_a_person", rec["from_receipt"] + rec["sent_again"],
              rec["from_receipt"] + rec["sent_again"] + rec["manual_exceptions"], "interrupted or waiting refunds",
              "EV-240007")]
    return [{**common, "tenant": "t-fins", "agent_id": DISPUTE_AGENT, "metric": k, "numerator": n, "denominator": d,
             "unit": u, "evidence_id": e, "status": "measured"} for k, n, d, u, e in rows]


def _tasks(desk: Desk, play: dict[str, Any], kinds: dict[str, str], common: dict[str, Any],
           per_kind: int = 3) -> list[dict[str, Any]]:
    """Up to three disputes of each kind with the right answer, so Stage 27 can benchmark on the same work."""
    seen: dict[str, int] = {}
    out = []
    who = people()["op"]
    for case in desk.list(who):
        kind = kinds.get(case["case_id"], "unknown")
        if seen.get(kind, 0) >= per_kind:
            continue
        seen[kind] = seen.get(kind, 0) + 1
        rule = look_up(config()["initial_policy"], case["reason"])
        right = "hand_over" if not rule["eligible"] else \
            "no_refund" if case["case_id"] in play["wrong_proposals"] else "refund"
        cost = desk.db.one("SELECT COALESCE(SUM(amount_minor), 0) AS n FROM agent_spend WHERE case_id = ?",
                           (case["case_id"],))["n"]
        out.append({**common, "tenant": case["tenant"], "task_id": make_id("TSK", 240001 + len(out)), "kind": kind,
                    "case_id": case["case_id"], "reason": case["reason"], "amount_minor": case["value_minor"],
                    "currency": case["currency"], "clause": rule["clause"],
                    "agent_answer": "propose_refund" if case["case_id"] in play["proposals"] else "hand_over",
                    "right_answer": right, "steps": sum(e["actor"] == DISPUTE_AGENT for e in desk.events(case)),
                    "agent_cost_minor": cost, "status": "measured"})
    return out


def build(desk: Desk, r: dict[str, Any], play: dict[str, Any],
          kinds: dict[str, str]) -> dict[str, list[dict[str, Any]]]:
    base = scenario.get(desk.db, scenario.BASELINE_ID)
    common = {"scenario_id": base["scenario_id"], "tenant": "t-fins", "origin": "synthetic"}
    protocols = [{"protocol": k, "claim": v} for k, v in config()["protocols"].items()]
    agents = [{**common, "tenant": a["tenant"], "status": "measured", "agent_status": a["status"],
               "status_reason": a["status_reason"], "mode": a["mode"], "protocols": protocols,
               "delegations": [{k: d[k] for k in ("delegation_id", "delegator", "granted_at", "expires_at", "live")}
                               for d in a["delegations"]],
               "history": [{k: e[k] for k in ("control_id", "type", "actor", "ts")} for e in a["history"]],
               **{k: a[k] for k in ("agent_id", "name", "version", "purpose", "owner", "policy", "actions", "tools",
                                    "human_approval", "monthly_allowance_minor", "spent_minor",
                                    "daily_refund_limit_minor", "registered_at")}}
              for a in desk.registry.agents()]
    now = iso(START)
    out = {"action_requests": _requests(desk, common), "receipts": _receipts(desk, common),
           "recovery_timeline": [{**common, **e, "status": "measured"} for e in timeline(play)],
           "agent_registry": agents, "workflow_metrics": _metrics(r["metrics"], common),
           "representative_tasks": _tasks(desk, play, kinds, common),
           "decisions": decisions.all_latest(desk.db, "DEC-24"),
           "evidence": [e for e in evidence.all_records(desk.db, "EV-24") if evidence.is_current(e, now)]}
    cited = {i for d in out["decisions"] for i in d["evidence_ids"]} | {x["evidence_id"] for x in
                                                                        out["workflow_metrics"]}
    stale = sorted(cited - {e["evidence_id"] for e in out["evidence"]})
    if stale:
        raise evidence.EvidenceError(f"a record cites evidence that is not current: {', '.join(stale)}")
    return out


def write(records: dict[str, list[dict[str, Any]]], up: dict[str, Any], rev: str) -> dict[str, Any]:
    from meridian.stages.s23_pipeline import baseline
    folder, base, files = paths.exports(24), baseline(), []
    folder.mkdir(parents=True, exist_ok=True)
    for name in RECORDS:
        body = {"schema_version": SCHEMA_VERSION, "stage": 24, "record_type": name, "records": records[name]}
        text = json.dumps(body, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
        (folder / f"{name}.json").write_text(text, encoding="utf-8", newline="\n")
        files.append({"name": f"{name}.json", "record_type": name, "count": len(records[name]),
                      "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()})
    manifest = {"stage": 24, "schema_version": SCHEMA_VERSION, "scenario_id": base["scenario_id"],
                "period": base["period"], "currency": base["currency"], "boundary": base["boundary"],
                "seed": base["seed"], "generated_at": iso(START), "code_revision": rev,
                "code_dirty": revision.inputs_dirty(), "data_version": config()["data_version"],
                "policy_version": config()["initial_policy"], "producer_command": "python -m meridian demo",
                "inputs": [{"stage": 23, "source": up["source"], "status": up["status"], "files": up["files"]}],
                "fixture_inputs": up["fixture_inputs"], "files": files}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False, sort_keys=True) + "\n",
                                          encoding="utf-8", newline="\n")
    return manifest
