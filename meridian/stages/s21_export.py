"""Stage 21's published records: the funding decision and the benefits for Stage 30, the limits for Stage 25."""

from __future__ import annotations

from typing import Any

from meridian.core import decisions, evidence, exports, scenario
from meridian.stages.s21_config import DISCLOSURE, MADE_UP, PROJECTED, config

RECORDS = ("funding_decision", "portfolio_summary", "pilot_bridge", "consolidated_benefits", "funding_limits", "decisions", "evidence")
FIELDS = ("id", "name", "division_name", "rank", "score_x100", "state", "why", "cost_minor", "run_minor", "benefit_minor", "npv_minor",
          "mandatory", "needs", "chosen_by_author")
TOTALS = ("ceiling_minor", "asked_minor", "funded_minor", "left_minor", "net_minor", "npv_minor", "loses", "with_price_rise")


def build(s: Any, r: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    end = {"origin": "synthetic", "currency": "USD", "label": PROJECTED, "disclosure": DISCLOSURE}
    views = (("before the cut", r["before"]), ("after the cut", r["after"]), ("after the cut, prices up 75%", r["after_with_price_rise"]))
    rows = [{"case": name, "scenario_id": v["scenario_id"], **{k: x[k] for k in FIELDS}, **end} for name, v in views[:2] for x in v["rows"]]
    totals = [{"case": name, "scenario_id": v["scenario_id"], **{k: v[k] for k in TOTALS}, "count": v["count"],
               "serving_entry_ids": v["serving_entries"], **end} for name, v in views]
    keep = ("adoption_bp", "cash_bp", "people", "active", "hours", "time_value_minor", "time_value_is", "modelled_cash_minor", "cost_minor",
            "first_year_minor", "roi_bp", "verified_cash_minor", "verified")
    bridge = [{"case": name, "scenario_id": scenario.GROUP_ID, **{k: g[k] for k in keep}, **end}
              for name, g in (("plan", r["bridge"]), ("half of the time becomes cash", r["bridge_at_half"]))]
    benefits = []
    for b in s.benefits():
        entries = [{k: e[k] for k in ("entry_id", "amount_minor", "unit", "cost_category", "kind", "status", "scenario_id", "evidence_id")}
                   for e in b["forecasts"] + b["observations"]]
        benefits.append({**{k: b[k] for k in ("benefit_id", "stage", "owner", "initiative_id", "type", "process", "metric", "population", "period")},
                         "is_cash": b["type"] in ("cash_saved", "revenue"), "entries": entries,
                         "verified": any(e["kind"] == "observation" for e in entries), "origin": "synthetic", "disclosure": DISCLOSURE})
    funded = {d["name"]: sum(x["cost_minor"] for x in r["after"]["rows"] if x["state"] == "funded" and x["division_name"] == d["name"])
              for d in config()["divisions"]}
    limits = [{"division": k, "allocation_minor": config()["running_budgets_minor"].get(k), "change_funding_minor": v,
               "what": "The allocation is the yearly running budget of the department. The funding for change is a second, separate sum",
               "why_missing": None if k in config()["running_budgets_minor"] else "Stage 21 sets no running budget for this division",
               "scenario_id": r["cut"]["scenario_id"], "inputs": MADE_UP, **end} for k, v in funded.items()]
    return {"funding_decision": rows, "portfolio_summary": totals, "pilot_bridge": bridge, "consolidated_benefits": benefits,
            "funding_limits": limits, "decisions": decisions.all_latest(s.db, "DEC-21"),
            "evidence": [e for e in evidence.all_records(s.db, "EV-21") if evidence.is_current(e, s.now())]}


def write(s: Any, r: dict[str, Any], rev: str) -> dict[str, Any]:
    records = build(s, r)
    lost = {i for d in records["decisions"] for i in d["evidence_ids"]} - {e["evidence_id"] for e in records["evidence"]}
    if lost:
        raise evidence.EvidenceError(f"a decision cites evidence that is not current: {', '.join(sorted(lost))}")
    reads = ((23, r["volumes"]["read"][23]), (27, r["serving"]["read"]), (28, r["volumes"]["read"][28]))
    inputs = [{"stage": n, "source": f"exports/stage-{n}", "code_revision": got["code_revision"], "status": "real local export",
               "files": got["files"]} for n, got in reads]
    return exports.write(21, records, scenario=scenario.get(s.db, scenario.BASELINE_ID), inputs=inputs,
                         data_version=s.inputs(r["serving"]), policy_version=config()["policy_version"], rev=rev)
