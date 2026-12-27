"""Capacity against objectives, by skill and quarter, in whole hundredths of an engineer-week.

The order each quarter: keep critical services running, then critical tests, then other work in its listed order.
A critical test never moves. If it runs short, the plan says how much outside help it needs.
"""

from __future__ import annotations

from typing import Any

from meridian.stages.s25_budget import in_seat, roster
from meridian.stages.s25_config import LATER, PROJECTED, QUARTERS, config, objectives, services, skills, weeks


def gross(x: dict[str, int], quarter: int) -> dict[str, int]:
    out = dict.fromkeys(skills(), 0)
    for r in in_seat(roster(x), quarter):
        new = r["starts"] == quarter and quarter > 1
        out[r["skill"]] += min(x["first_quarter_x100"], x["weeks_x100"]) if new else x["weeks_x100"]
    if x["reskill"]:
        seat = next(s for s in config()["seats"]["records"] if s["position_id"] == config()["reskill_seat"])
        if quarter == 3:  # half of the quarter goes to training
            out[seat["skill"]] -= x["weeks_x100"] // 2
        if quarter == 4:
            out[seat["skill"]] -= x["weeks_x100"]
            if x["reskill"] == 2:  # training completed is not enough: only shown proficiency adds capacity
                out[config()["reskill_to"]] += x["weeks_x100"]
    return out


def running(skill: str) -> int:
    return 100 * sum(s["run_weeks"] for s in services() if s["run_skill"] == skill)


def _allocate(x: dict[str, int], effort_x100: int) -> dict[str, Any]:
    """`effort_x100` is percent times 100, so a safety margin on top of the effort stays exact."""
    todo = sorted(objectives(), key=lambda o: not o["protected"])
    need = {o["objective_id"]: {s: -(-w * effort_x100 // 100) for s, w in o["weeks"].items()} for o in todo}
    due = {
        o["objective_id"]: o["quarter"] + (x["wave_shift"] if o["stage"] == 26 and not o["protected"] else 0)
        for o in todo
    }
    protected = {o["objective_id"] for o in todo if o["protected"]}
    done: dict[str, int] = {}
    cover: dict[str, dict[str, int]] = {}
    why: dict[str, dict[str, Any]] = {}
    quarters = []
    for q in QUARTERS:
        total = gross(x, q)
        left = {s: total[s] - running(s) for s in skills()}
        row = {
            s: {"gross": total[s], "running": running(s), "tests": 0, "committed": 0, "service_short": max(0, -left[s])}
            for s in skills()
        }
        for o in todo:
            oid, wait = o["objective_id"], o["needs"]
            if oid in done or due[oid] > q:
                continue
            short = {s: w - max(0, left[s]) for s, w in need[oid].items() if w > left[s]}
            blocked = wait and not (wait in done and (done[wait] < q or wait in protected))
            if not o["protected"] and (blocked or short):
                why[oid] = {"short": short, "waits_for": wait if blocked else None}  # the latest quarter's reason stays
                continue
            if short:
                cover[oid] = short
            for s, w in need[oid].items():
                used = min(w, max(0, left[s]))
                left[s] -= used
                row[s]["tests" if o["protected"] else "committed"] += used
            done[oid] = q
        quarters.append({"quarter": q, "skills": {s: {**row[s], "free": max(0, left[s])} for s in skills()}})
    return {"done": done, "cover": cover, "why": why, "need": need, "quarters": quarters}


def _in_weeks(x: dict[str, int]) -> dict[str, int | float]:
    return {s: weeks(w) for s, w in x.items()}


def _lower(skill: str) -> str:
    return skill if skill.isupper() else skill.lower()


def _words(short: dict[str, int]) -> str:
    return " and ".join(f"{weeks(w):g} more {_lower(config()['skills'][s])} engineer-weeks" for s, w in short.items())


def _present(x: dict[str, int], quarter: int, owner: str, deputy: str) -> str:
    """The deputy answers for the work if the owner's seat is empty in that quarter."""
    filled = {r["position_id"] for r in in_seat(roster(x), quarter)}
    return owner if owner in filled or deputy not in filled else deputy


def work_out(x: dict[str, int]) -> dict[str, Any]:
    r = _allocate(x, x["effort_pct"] * 100)
    safe = _allocate(x, x["effort_pct"] * (100 + x["standby_pct"]))
    rows = []
    for o in objectives():
        oid = o["objective_id"]
        quarter = r["done"].get(oid, LATER)
        moved = quarter != o["quarter"]
        why = r["why"].get(oid, {"short": {}, "waits_for": None})
        reasons, restart = [], []
        if why["waits_for"]:
            reasons.append(f"{why['waits_for']} was not finished in an earlier quarter")
            restart.append(f"{why['waits_for']} is finished")
        if why["short"]:
            reasons.append(f"it needed {_words(why['short'])}")
            restart.append(f"{_words(why['short'])} are free in one quarter")
        if moved and not reasons:
            reasons.append("its planned date was moved")
        rows.append(
            {
                "objective_id": oid,
                "name": o["name"],
                "stage": o["stage"],
                "protected": o["protected"],
                "planned_quarter": o["quarter"],
                "quarter": quarter,
                "needs": o["needs"],
                "status": "later"
                if quarter == LATER
                else "moved"
                if moved
                else "needs_cover"
                if oid in r["cover"]
                else "kept",
                "weeks_by_skill": _in_weeks(r["need"][oid]),
                "cover_needed": _in_weeks(r["cover"].get(oid, {})),
                "missing_weeks": _in_weeks(why["short"]) if moved else {},
                "owner_seat": _present(x, 4 if quarter == LATER else quarter, o["owner"], o["deputy"]),
                "deputy_seat": o["deputy"],
                "quality_measure": o["quality_measure"],
                "reason": ("Moved because " + "; and ".join(reasons)) if moved else None,
                "restart_condition": (f"Restart when {'; and '.join(restart)}" if restart else None)
                if quarter == LATER
                else None,
            }
        )
    quarters = [
        {
            "quarter": q["quarter"],
            "skills": {
                s: {
                    "gross_weeks": weeks(v["gross"]),
                    "run_weeks": weeks(v["running"]),
                    "protected_test_weeks": weeks(v["tests"]),
                    "committed_weeks": weeks(v["committed"]),
                    "free_weeks": weeks(v["free"]),
                    "service_shortfall_weeks": weeks(v["service_short"]),
                }
                for s, v in q["skills"].items()
            },
        }
        for q in r["quarters"]
    ]
    return {
        "quarters": quarters,
        "objectives": rows,
        "moved": {o["objective_id"]: o["quarter"] for o in rows if o["quarter"] != o["planned_quarter"]},
        "cover_needed": {k: _in_weeks(v) for k, v in r["cover"].items()},
        # Outside help to agree in advance: what the critical tests would lack if all work took a little longer.
        "standby": {k: _in_weeks(v) for k, v in safe["cover"].items()},
        "standby_pct": x["standby_pct"],
        "services_short": [
            {"quarter": q["quarter"], "skill": s, "weeks": v["service_shortfall_weeks"]}
            for q in quarters
            for s, v in q["skills"].items()
            if v["service_shortfall_weeks"]
        ],
        "label": PROJECTED,
    }
