"""Stage 25's export. Stage 26 reads the capacity plan, and Stage 30 the decisions. A stale plan is refused."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from meridian import paths
from meridian.core import decisions, evidence, revision, scenario
from meridian.core.clock import START, iso
from meridian.core.ids import make_id
from meridian.stages import s25_rights
from meridian.stages.s25_config import LATER, NotAllowedNow, config
from meridian.stages.s25_plan import CALM, CASES, Planner

SCHEMA_VERSION = "1.0"
RECORDS = ("capacity_plan", "deferred_work", "planning_inputs", "decisions", "evidence")
CASE_NAMES = {
    "freeze": "Hiring freeze at 12",
    "freeze_taught": "Hiring freeze, one data seat proficient in backend work",
    "two_leave": "Two senior seats leave and are replaced",
    "two_leave_in_a_freeze": "Two senior seats leave in a freeze",
}


def _plan(
    p: Planner,
    plan_id: str,
    name: str,
    scenario_id: str,
    parent: str | None,
    x: dict[str, int],
    active: bool,
    ids: list[str],
) -> dict[str, Any]:
    from meridian.stages.s25_budget import costs
    from meridian.stages.s25_capacity import work_out

    c, plan = costs(x), work_out(x)
    hidden = ("reason", "restart_condition", "missing_weeks", "needs", "deputy_seat")
    return {
        "plan_id": plan_id,
        "name": name,
        "scenario_id": scenario_id,
        "parent_id": parent,
        "active": active,
        "kind": "adopted" if active else "what_if",
        "tenant": p.tenant,
        "period": "FY2027",
        "currency": "USD",
        "ceiling_minor": c["ceiling_minor"],
        "full_year_minor": c["full_year"]["total_minor"],
        "this_year_minor": c["this_year"]["total_minor"],
        "seats_at_year_end": c["seats_at_year_end"],
        "quarters": [
            {"quarter": q["quarter"], "skills": [{"skill": s, **v} for s, v in q["skills"].items()]}
            for q in plan["quarters"]
        ],
        "objectives": [
            {k: v for k, v in o.items() if k not in hidden} | {"depends_on": o["needs"]} for o in plan["objectives"]
        ],
        "standby_pct": plan["standby_pct"],
        "standby_cover": plan["standby"],
        "critical_services": [
            {k: s[k] for k in ("service_id", "name", "owner", "backup", "backup_state")}
            | {"covered": not s["problems"]}
            for s in p.critical_services(scenario_id)
        ],
        "input_hash": p.input_hash(x),
        "evidence_ids": ids,
        "origin": "synthetic",
        "status": "projected",
    }


def _today(p: Planner, d: dict[str, Any]) -> dict[str, Any]:
    """A waiting decision names whoever may decide it now, also after a handover."""
    names = s25_rights.at(p.db, d["decision_id"], p.now())["names"]
    return {**d, **names, "recommender": d["recommender"]} if d["status"] == "proposed" else d


def _inputs(p: Planner, up: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """What the plan really used. A newer upstream file must be recorded and planned for before it is named here."""
    used, inputs, fixtures = p.upstream(), [], list(up["fixture_inputs"])
    for i in up["inputs"]:
        field, entry = i["field"], {k: v for k, v in i.items() if k != "field"}
        if up["values"][field] != used[field]:
            name = config()["inputs"][field]["name"].lower()
            if i["status"] == "real local export":
                raise NotAllowedNow(
                    f"nothing was exported: Stage {i['stage']} has a new {name}. The CFO records it, and then the "
                    "Director adopts a plan that uses it"
                )
            entry = {"stage": i["stage"], "source": f"{name} recorded by the CFO in the app", "files": []}
            entry["status"] = "recorded in the app"
            fixtures = [f for f in fixtures if f["replace_with_stage"] != i["stage"]]
        inputs.append(entry)
    return inputs, fixtures


def build(p: Planner) -> dict[str, list[dict[str, Any]]]:
    why = p.stale()
    if why:
        raise NotAllowedNow(f"nothing was exported: {'; '.join(why)}")
    a = p.active()
    base = scenario.get(p.db, a["scenario_id"])
    plans = [
        _plan(
            p,
            a["plan_id"],
            "The adopted plan",
            base["scenario_id"],
            base["parent_id"],
            base["assumptions"],
            True,
            a["evidence_ids"],
        )
    ]
    deferred = []
    for n, (key, change) in enumerate(CASES.items()):
        # The same prices, dates and seats as the adopted plan. Only the event differs.
        s = scenario.variant(p.db, p.base_id(), {**base["assumptions"], **CALM, **change}, p.now())
        if s["scenario_id"] != base["scenario_id"]:
            plans.append(
                _plan(
                    p,
                    make_id("WIF", 250001 + n),
                    CASE_NAMES[key],
                    s["scenario_id"],
                    s["parent_id"],
                    s["assumptions"],
                    False,
                    a["evidence_ids"],
                )
            )
    from meridian.stages.s25_capacity import work_out

    for plan in plans:
        for o in work_out(scenario.get(p.db, plan["scenario_id"])["assumptions"])["objectives"]:
            if o["quarter"] != o["planned_quarter"]:
                deferred.append(
                    {
                        "plan_id": plan["plan_id"],
                        "scenario_id": plan["scenario_id"],
                        "tenant": p.tenant,
                        **{
                            k: o[k]
                            for k in (
                                "objective_id",
                                "name",
                                "stage",
                                "planned_quarter",
                                "quarter",
                                "missing_weeks",
                                "owner_seat",
                                "reason",
                                "restart_condition",
                            )
                        },
                        "after_fiscal_year": o["quarter"] == LATER,
                        "origin": "synthetic",
                        "status": "projected",
                    }
                )
    now = p.now()
    out = {
        "capacity_plan": plans,
        "deferred_work": deferred,
        "planning_inputs": [
            {
                "input": k,
                **{f: v[f] for f in ("name", "value", "unit", "source", "why", "range", "origin", "status", "note")},
                "value_in_the_adopted_plan": base["assumptions"][k],
            }
            for k, v in config()["inputs"].items()
        ],
        "decisions": [_today(p, d) for d in decisions.all_latest(p.db, "DEC-25")],
        "evidence": [e for e in evidence.all_records(p.db, "EV-25") if evidence.is_current(e, now)],
    }
    cited = {i for r in (*plans, *out["decisions"]) for i in r["evidence_ids"]}
    old = sorted(cited - {e["evidence_id"] for e in out["evidence"]})
    if old:
        raise NotAllowedNow(f"nothing was exported: a record cites evidence that is not current: {', '.join(old)}")
    return out


def write(p: Planner, up: dict[str, Any]) -> dict[str, Any]:
    """Everything is built and checked in memory first. A refusal leaves the last good export as it was."""
    inputs, fixtures = _inputs(p, up)
    records, base, files, texts = build(p), scenario.get(p.db, p.active()["scenario_id"]), [], {}
    for name in RECORDS:
        body = {"schema_version": SCHEMA_VERSION, "stage": 25, "record_type": name, "records": records[name]}
        texts[name] = json.dumps(body, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
        files.append(
            {
                "name": f"{name}.json",
                "record_type": name,
                "count": len(records[name]),
                "sha256": hashlib.sha256(texts[name].encode("utf-8")).hexdigest(),
            }
        )
    manifest = {
        "stage": 25,
        "schema_version": SCHEMA_VERSION,
        "scenario_id": base["scenario_id"],
        "parent_id": base["parent_id"],
        "active_plan_id": p.active()["plan_id"],
        "period": base["period"],
        "currency": base["currency"],
        "boundary": base["boundary"],
        "division": base["division"],
        "seed": base["seed"],
        "generated_at": iso(START),
        "code_revision": revision.code_revision(),
        "code_dirty": revision.inputs_dirty(),
        "data_version": config()["data_version"],
        "policy_version": config()["policy_version"],
        "producer_command": "python -m meridian demo",
        "inputs": inputs,
        "fixture_inputs": fixtures,
        "files": files,
    }
    folder = paths.exports(25)
    folder.mkdir(parents=True, exist_ok=True)
    # The manifest goes last. After a crash in between, the checksums do not match and a reader refuses.
    for name, text in (
        *((f"{n}.json", t) for n, t in texts.items()),
        ("manifest.json", json.dumps(manifest, indent=1, ensure_ascii=False, sort_keys=True) + "\n"),
    ):
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    return manifest
