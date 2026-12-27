"""Stage 27's published records: the ledger for Stages 21 and 30, the vendor line for Stage 25."""

from __future__ import annotations

from typing import Any

from meridian.core import decisions, evidence, exports, scenario
from meridian.stages.s27_config import DISCLOSURE, DIVISION, MADE_UP, PROJECTED, config
from meridian.stages.s27_costs import allocate

RECORDS = ("cost_ledger", "unit_costs", "feasibility_report", "cost_assumptions", "decisions", "evidence")


def build(s: Any, r: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    end = {"origin": "synthetic", "currency": "USD", "label": PROJECTED, "disclosure": DISCLOSURE}
    vendor, sid = config()["vendor_line_minor"], r["stress_test"]["scenario_id"]
    names = {p["id"]: p["name"] for p in config()["products"]}
    ledger = []
    for e in s.entries():
        shares = allocate({"x": e["amount_minor"]}, config()["products"])["rows"]
        ledger.append(
            {
                **{
                    k: e[k]
                    for k in (
                        "entry_id",
                        "scenario_id",
                        "option",
                        "cost_category",
                        "amount_minor",
                        "owner",
                        "period",
                        "kind",
                        "evidence_id",
                    )
                },
                "what": e["what"],
                "by_product": [
                    {
                        "product": x["product"],
                        "name": names[x["product"]],
                        "share_bp": x["share_bp"],
                        "amount_minor": x["total_minor"],
                    }
                    for x in shares
                ],
                **end,
            }
        )
    units, feasible = [], []
    for name, o in (("today", r["today"]), ("prices up 75%, budget down 20%", r["after"])):
        for x in o["options"]:
            units.append(
                {
                    "scenario_id": o["scenario_id"],
                    "option": x["option"],
                    "name": x["name"],
                    "total_minor": x["total_minor"],
                    "tasks": config()["tasks_a_year"],
                    "successes": x["successes"],
                    "cost_per_success_minor_x100": x["cost_per_success_minor_x100"],
                    "why_undefined": x["why"],
                    **end,
                }
            )
        feasible.append(
            {
                "scenario_id": o["scenario_id"],
                "case": name,
                "budget_minor": o["budget_minor"],
                "floors_bp": o["floors_bp"],
                "floor_source": o["floor_source"],
                "options": [
                    {
                        k: x[k]
                        for k in (
                            "option",
                            "name",
                            "total_minor",
                            "good_enough",
                            "misses",
                            "fits",
                            "over_minor",
                            "overall_bp",
                            "critical_bp",
                        )
                    }
                    for x in o["options"]
                ],
                "works": o["works"],
                "choice": o["choice"],
                "least_budget_minor": o["least_budget_minor"],
                "short_by_minor": o["short_by_minor"],
                "one_time_minor": config()["one_time_move_minor"]["E"] if o["nearest"] == "E" else 0,
                **end,
            }
        )
    calls = next(e for e in ledger if e["cost_category"] == "api_calls" and e["what"] == "approved plan")
    change = r["stress_test"]["change_minor"]
    row = {"division": DIVISION, "serving_part": "calls to the outside model, option D", **end}
    lines = [
        {
            **row,
            "line": "cloud and vendors",
            "scenario_id": scenario.GROUP_ID,
            "vendor_minor": vendor,
            "serving_calls_minor": calls["amount_minor"],
            "entry_ids": [calls["entry_id"]],
            "inputs": MADE_UP,
        },
        {
            **row,
            "line": "cloud and vendors, if prices rise 75%",
            "scenario_id": sid,
            "vendor_minor": vendor + change,
            "serving_calls_minor": calls["amount_minor"] + change,
            "entry_ids": [calls["entry_id"], r["stress_test"]["entry_id"]],
            "inputs": MADE_UP,
        },
    ]
    return {
        "cost_ledger": ledger,
        "unit_costs": units,
        "feasibility_report": feasible,
        "cost_assumptions": lines,
        "decisions": decisions.all_latest(s.db, "DEC-27"),
        "evidence": [e for e in evidence.all_records(s.db, "EV-27") if evidence.is_current(e, s.now())],
    }


def write(s: Any, r: dict[str, Any], tasks: dict[str, Any], rev: str) -> dict[str, Any]:
    records, floor = build(s, r), s.floor()
    lost = sorted(
        {i for d in records["decisions"] for i in d["evidence_ids"]} - {e["evidence_id"] for e in records["evidence"]}
    )
    if lost:
        raise evidence.EvidenceError(f"a decision cites evidence that is not current: {', '.join(lost)}")
    inputs = [
        {
            "stage": n,
            "source": f"exports/stage-{n}",
            "code_revision": got["code_revision"],
            "status": "incomplete" if got["problems"] else "real local export",
            "files": got["files"],
        }
        for n, got in ((23, tasks), (29, floor["read"]))
    ]
    return exports.write(
        27,
        records,
        scenario=scenario.get(s.db, scenario.BASELINE_ID),
        inputs=inputs,
        data_version=s.data_version(),
        policy_version=config()["policy_version"],
        rev=rev,
    )
