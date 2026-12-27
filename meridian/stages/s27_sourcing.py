"""Three ways to buy. The region is a gate, not a score: a disallowed region is out, whatever its price."""

from __future__ import annotations

import csv
import io
from typing import Any

from meridian.stages.s27_config import MADE_UP, config

WORDS = {
    "price_protection": "Protection from price rises",
    "reserved_capacity": "Capacity kept for us",
    "exit": "Ease of leaving",
    "replacement_time": "Time to replace it",
}


def scorecard(offers: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    s = config()["sourcing"]
    rows = []
    for o in offers or s["offers"]:
        allowed = o["region"] in s["regions_allowed"]
        points = sum(w * o["scores"][k] for k, w in s["criteria"].items())
        rows.append(
            {
                **o,
                "allowed": allowed,
                "points": points if allowed else None,
                "why_out": None
                if allowed
                else f"It works {o['region']}, and our data must stay in the {' or '.join(s['regions_allowed'])}",
            }
        )
    ranked = sorted((r for r in rows if r["allowed"]), key=lambda r: (-r["points"], r["id"]))
    return {
        "rows": rows,
        "criteria": s["criteria"],
        "order": [r["id"] for r in ranked],
        "most_points": 500,
        "label": MADE_UP,
    }


def to_csv(card: dict[str, Any]) -> str:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(
        ("offer", "region", "allowed", *card["criteria"], "points of 500", "exit_cost_minor", "replace_days", "label")
    )
    for r in card["rows"]:
        w.writerow(
            (
                r["name"],
                r["region"],
                "yes" if r["allowed"] else "no",
                *(r["scores"][k] for k in card["criteria"]),
                "" if r["points"] is None else r["points"],
                r["exit_cost_minor"],
                r["replace_days"],
                card["label"],
            )
        )
    return out.getvalue()
