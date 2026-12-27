"""Five days with three times the work. A calculation from planning inputs, not a simulation study."""

from __future__ import annotations

from typing import Any

from meridian.stages.s28_config import config

BP = 10000


def plan(per_day: int, capacity: int, multiplier: int, days: int, overtime_bp: int, high_impact_bp: int) \
        -> dict[str, Any]:
    """Day by day, high-impact work first. Overtime starts when the surge is over. In units times 10,000, so that no
    fraction of a case is lost."""
    high = low = worst_high = day = 0
    peak, table = 0, []
    while day < days or high + low > 0:
        day += 1
        if day > 1000:
            return {"clears": False, "table": table[:days]}
        surge = day <= days
        arrivals = per_day * (multiplier if surge else 1) * BP
        room = capacity * (BP if surge else BP + overtime_bp)
        if not surge and room <= arrivals:
            return {"clears": False, "peak_backlog": peak // BP, "table": table}
        first = arrivals * high_impact_bp // BP
        high, low = high + first, low + arrivals - first
        done = min(room, high)
        high -= done
        low -= min(room - done, low)
        worst_high = max(worst_high, high)
        peak = max(peak, high + low)
        table.append({"day": day, "arrived": arrivals / BP, "high_impact": first / BP,
                      "high_impact_waiting": high / BP, "waiting": (high + low) / BP})
    return {"clears": True, "peak_backlog": peak // BP,
            "high_impact_per_day": per_day * multiplier * high_impact_bp / BP,
            "high_impact_waiting": worst_high / BP, "high_impact_protected": worst_high == 0,
            "days_to_clear": day - days, "table": table}


def all_divisions(**changed: int) -> dict[str, Any]:
    s = {**config()["surge"], **changed}
    return {t: {"division": d["name"], "unit": d["unit"], **d["surge"],
                **plan(d["surge"]["per_day"], d["surge"]["capacity"], s["multiplier"], s["days"], s["overtime_bp"],
                       s["high_impact_bp"])} for t, d in config()["divisions"].items()}
