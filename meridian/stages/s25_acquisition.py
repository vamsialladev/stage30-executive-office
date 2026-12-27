"""The 60-engineer acquisition: yearly cost, a integration range and a 100-day plan, on its own budget line."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from meridian.core.money import round_minor
from meridian.stages.s25_budget import costs
from meridian.stages.s25_config import ASSUMPTION, PROJECTED, InvalidRequest, config


def integration(engineers: int, x: dict[str, int]) -> dict[str, dict[str, Any]]:
    a = config()["acquisition"]
    out = {}
    for level, r in a["ranges"].items():
        tools = round_minor(Decimal(engineers * x["vendor_minor"] * r["tool_months"]) / (a["tools_basis_seats"] * 12))
        offers = -(-engineers * r["retention_share_pct"] // 100)
        retention = round_minor(Decimal(offers * x["loaded_comp_minor"] * r["retention_pay_pct"]) / 100)
        out[level] = {
            "tools_minor": tools,
            "tool_months": r["tool_months"],
            "retention_minor": retention,
            "retention_seats": offers,
            "retention_pay_pct": r["retention_pay_pct"],
            "advice_minor": r["advice_minor"],
            "total_minor": tools + retention + r["advice_minor"],
            "inputs": ASSUMPTION,
        }
    return out


def plan(x: dict[str, int], engineers: int | None = None) -> dict[str, Any]:
    a = config()["acquisition"]
    n = a["engineers"] if engineers is None else engineers
    if type(n) is not int or not 1 <= n <= 500:
        raise InvalidRequest("the number of engineers must be a whole number from 1 to 500")
    ours, one_time = costs(x), integration(n, x)
    training = n * x["training_minor"]
    full = n * x["loaded_comp_minor"] + training
    year = round_minor(Decimal(n * x["loaded_comp_minor"] * (5 - a["join_quarter"])) / 4) + training
    both = ours["this_year"]["total_minor"] + year
    transfer = n * a["transfer_weeks_each"]
    day_one = date.fromisoformat(a["day_one"])
    on = {f"Day {d}": (day_one + timedelta(days=d - 1)).isoformat() for d in (1, 30, 60, 100)}
    return {
        "engineers": n,
        "seats_by_skill": a["seats"] if n == a["engineers"] else None,
        "services": a["services"],
        "services_without_documents": a["services_without_documents"],
        "day_one": on["Day 1"],
        "day_100": on["Day 100"],
        "ceiling_minor": ours["ceiling_minor"],
        "cost": {"full_year_minor": full, "this_year_minor": year, "training_included_minor": training},
        "with_our_plan": {
            "full_year_minor": ours["full_year"]["total_minor"] + full,
            "this_year_minor": both,
            "this_year_with_integration_minor": {k: both + v["total_minor"] for k, v in one_time.items()},
        },
        "integration": one_time,
        "knowledge_transfer": {
            "engineer_weeks": transfer,
            "worth_minor": round_minor(Decimal(transfer * x["loaded_comp_minor"]) / 52),
            "note": "Time, not cash. Not in any total",
        },
        "fits_current_budget": ours["full_year"]["total_minor"] + full <= ours["ceiling_minor"],
        "milestones": [{**m, "date": on[m["by"]]} for m in a["plan"]],
        "label": PROJECTED,
    }
