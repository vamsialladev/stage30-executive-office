"""One input changed at a time, against four plans. Every row runs the same rules as the plan itself."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from meridian.stages.s25_budget import costs, most_seats
from meridian.stages.s25_capacity import work_out
from meridian.stages.s25_config import PROJECTED

PLANS = {
    "39 seats": {},
    "Freeze at 12": {"freeze_from": 2},
    "Two leave, replaced": {"two_departures": 1},
    "Two leave in a freeze": {"freeze_from": 2, "two_departures": 1},
}
ROWS = (
    ("As planned", {}),
    ("Waves and replacements one quarter late", {"wave_delay": 1}),
    ("Two quarters late", {"wave_delay": 2}),
    ("All 27 hires on 1 April", {"single_wave": 1}),
    ("New hires give nothing in their first quarter", {"first_quarter_x100": 0}),
    ("11 weeks per seat, not 10", {"weeks_x100": 1100, "first_quarter_x100": 550}),
    ("9 weeks per seat", {"weeks_x100": 900, "first_quarter_x100": 450}),
    ("8 weeks per seat", {"weeks_x100": 800, "first_quarter_x100": 400}),
    ("Objectives take 20% less work", {"effort_pct": 80}),
    ("Objectives take 10% more", {"effort_pct": 110}),
    ("Objectives take 20% more", {"effort_pct": 120}),
    ("Migration waves planned one quarter later", {"wave_shift": 1}),
)
VENDORS = (("Vendors cost 25% more", 125), ("Vendors cost 75% more", 175))


def fewest_seats(x: dict[str, int]) -> int:
    """The fewest seats that give the same dates, and need no more help, than all the seats in `x`."""
    want = work_out(x)
    for n in range(12, x["positions_funded"]):
        r = work_out({**x, "positions_funded": n})
        if (r["moved"], r["cover_needed"]) == (want["moved"], want["cover_needed"]):
            return n
    return x["positions_funded"]


def table(base: dict[str, int]) -> dict[str, Any]:
    return json.loads(_table(json.dumps(base, sort_keys=True)))


@lru_cache(maxsize=32)
def _table(key: str) -> str:
    """The same inputs always give the same table, so a page does not work it out again."""
    return json.dumps(_work_out_table(json.loads(key)))


def _work_out_table(base: dict[str, int]) -> dict[str, Any]:
    objectives, money, fortieth = [], [], 0
    for name, change in ROWS:
        x = {**base, **change}
        cells = {}
        for plan, what in PLANS.items():
            r = work_out({**x, **what})
            cells[plan] = {"moved": r["moved"], "cover_needed": r["cover_needed"]}
        objectives.append({"change": name, "inputs": change, "plans": cells, "fewest_seats": fewest_seats(x)})
        fortieth += work_out({**x, "positions_funded": 40})["moved"] != cells["39 seats"]["moved"]
        if set(change) <= {"wave_delay", "single_wave"}:
            money.append(_cost(name, x))
    for name, pct in VENDORS:
        x = {**base, "vendor_minor": base["vendor_minor"] * pct // 100}
        money.append(_cost(name, {**x, "positions_funded": max(12, min(base["positions_funded"], most_seats(x)))}))
    return {
        "objectives": objectives,
        "costs": money,
        "rows": len(ROWS),
        "rows_where_seat_40_changes_an_objective": fortieth,
        "label": PROJECTED,
    }


def _cost(name: str, x: dict[str, int]) -> dict[str, Any]:
    c = costs(x)
    return {
        "change": name,
        "seats": c["full_year"]["seats"],
        "full_year_minor": c["full_year"]["total_minor"],
        "this_year_minor": c["this_year"]["total_minor"],
        "ceiling_minor": c["ceiling_minor"],
        "fits": c["fits"],
    }
