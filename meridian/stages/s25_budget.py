"""Who is in which seat and when, and the two costs. Integer cents.

The full-year cost and this year's cost answer different questions. They are always returned together and never added.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from meridian.core.money import round_minor
from meridian.stages.s25_config import PROJECTED, config

REPLACEMENT_QUARTER = 3


def roster(x: dict[str, int]) -> list[dict[str, Any]]:
    """One row per spell in a seat. `starts` above 4 means after this fiscal year. `ends` is the last quarter worked."""
    delay, freeze = x["wave_delay"], x["freeze_from"]
    leaving = config()["departing"] if x["two_departures"] else []
    out = []
    for s in config()["seats"]["records"][: x["positions_funded"]]:
        starts = s["starts"]
        if starts > 1:
            starts = (2 if x["single_wave"] else starts) + delay
            if freeze and starts >= freeze:
                continue
        gone = s["position_id"] in leaving
        out.append({**s, "starts": starts, "ends": 1 if gone else None, "replacement": False})
        again = REPLACEMENT_QUARTER + delay
        if gone and not (freeze and again >= freeze):
            out.append({**s, "starts": again, "ends": None, "replacement": True})
    return out


def in_seat(rows: list[dict[str, Any]], quarter: int) -> list[dict[str, Any]]:
    return [r for r in rows if r["starts"] <= quarter and (r["ends"] is None or quarter <= r["ends"])]


def ceiling(x: dict[str, int]) -> int:
    return x["allocation_minor"] - round_minor(Decimal(x["allocation_minor"] * x["reserve_bp"]) / 10_000)


def seat_minor(x: dict[str, int]) -> int:
    return x["loaded_comp_minor"] + x["training_minor"]


def most_seats(x: dict[str, int]) -> int:
    """The most seats whose full-year cost stays inside the ceiling."""
    return max(0, (ceiling(x) - x["vendor_minor"]) // seat_minor(x))


def costs(x: dict[str, int]) -> dict[str, Any]:
    rows, limit = roster(x), ceiling(x)
    kept = [r for r in rows if r["ends"] is None]
    quarters = sum(len(in_seat(rows, q)) for q in (1, 2, 3, 4))
    trained = sum(r["starts"] <= 4 for r in rows)
    full = {
        "seats": len(kept),
        "compensation_minor": len(kept) * x["loaded_comp_minor"],
        "training_minor": len(kept) * x["training_minor"],
        "vendor_minor": x["vendor_minor"],
    }
    year = {
        "seat_quarters": quarters,
        "people_trained": trained,
        "compensation_minor": round_minor(Decimal(quarters * x["loaded_comp_minor"]) / 4),
        "training_minor": trained * x["training_minor"],
        "vendor_minor": x["vendor_minor"],
    }
    for part in (full, year):
        part["total_minor"] = part["compensation_minor"] + part["training_minor"] + part["vendor_minor"]
        part["left_minor"] = limit - part["total_minor"]
    return {
        "ceiling_minor": limit,
        "ceiling_applies_to": "full_year",
        "full_year": full,
        "this_year": year,
        "fits": full["left_minor"] >= 0,
        "most_seats": most_seats(x),
        "seats_now": len(in_seat(rows, 1)),
        "seats_at_year_end": len(in_seat(rows, 4)),
        "label": PROJECTED,
    }


def starter_verdict(
    target: int, comp: int, training: int, budget: int, reserve_pct: int, vendor: int, event: str = ""
) -> str:
    """The starter kit's screen gave one of three answers. The brief's cases must still get the same ones."""
    usable = Decimal(budget) * (100 - reserve_pct) / 100
    cloud = Decimal(vendor) * (Decimal("1.25") if event == "vendor price rises" else 1)
    fit = max(0, int((usable - cloud) // (comp + training)))
    if event == "hiring freeze":
        fit = min(fit, 12)
    if target <= fit and event not in ("release slips", "quality gate fails", "new review requirement"):
        return "Fund hiring in waves"
    return "Escalate the funding gap" if fit < (10 if event == "two departures" else 12) else "Revise the plan"
