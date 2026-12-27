"""What each way of serving costs, how it is shared out, and which ways are good enough and affordable.

Everything is worked out in whole cents with exact fractions and rounded once, at the end of a line.
"""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction
from typing import Any

from meridian.core.money import round_minor
from meridian.stages.s23_cases import InvalidRequest
from meridian.stages.s27_config import CATEGORIES, PROJECTED, config

BP = 10_000


def cents(x: Fraction) -> int:
    return round_minor(Decimal(x.numerator) / Decimal(x.denominator))


def largest_remainder(total: int, weights: list[int]) -> list[int]:
    """Whole parts that add up to the total exactly. Ties go to the first in the list. No weight at all gives nothing
    to anybody: the caller shows the total as unallocated."""
    if total < 0 or any(type(w) is not int or w < 0 for w in weights):
        raise InvalidRequest("an amount to share and its weights must be whole numbers of 0 or more")
    if not sum(weights):
        return [0] * len(weights)
    raw = [Fraction(total * w, sum(weights)) for w in weights]
    out = [int(x) for x in raw]
    order = sorted(range(len(raw)), key=lambda i: (-(raw[i] - out[i]), i))
    for i in order[: total - sum(out)]:
        out[i] += 1
    return out


def allocate(lines: dict[str, int], products: list[dict[str, Any]]) -> dict[str, Any]:
    """Each line is shared by the number of tasks. The parts add up to the line, so the products add up to the total."""
    volume = [p["tasks"] for p in products]
    shares = {k: largest_remainder(v, volume) for k, v in lines.items()}
    points = largest_remainder(BP, volume)
    rows = [
        {
            "product": p["id"],
            "name": p["name"],
            "tenant": p["tenant"],
            "tasks": p["tasks"],
            "share_bp": points[i],
            "lines": {k: s[i] for k, s in shares.items()},
            "total_minor": sum(s[i] for s in shares.values()),
        }
        for i, p in enumerate(products)
    ]
    left = sum(lines.values()) - sum(r["total_minor"] for r in rows)
    return {
        "rows": rows,
        "unallocated_minor": left,
        "share_bp_total": sum(points),
        "why_unallocated": "there were no tasks, so the platform team keeps the cost" if left else None,
    }


def check_change(bp: Any) -> int:
    if type(bp) is not int or not -9_000 <= bp <= 50_000:
        raise InvalidRequest("a price change must be a whole number of basis points from -9000 to 50000")
    return bp


def lines(option: str, price_changes_bp: list[int] | None = None, tasks: int | None = None) -> dict[str, int]:
    """A year of one option. A price change moves only the calls to the outside model."""
    c, o = config(), config()["options"].get(option)
    if o is None:
        raise InvalidRequest(f"option must be one of {', '.join(c['options'])}")
    n = c["tasks_a_year"] if tasks is None else tasks
    if type(n) is not int or n < 0:
        raise InvalidRequest("tasks must be a whole number of 0 or more")
    attempts = Fraction(n * o["api_share_bp"] * (BP + c["retries_bp"]), BP * BP)
    price = Fraction(c["attempt_minor"][o["price"]] if o["price"] else 0)
    for bp in price_changes_bp or []:
        price *= Fraction(BP + check_change(bp), BP)
    out = {k: o[k] for k in ("infrastructure", "idle", "support", "egress")}
    out["api_calls"] = cents(attempts * price)
    out["review"] = cents(Fraction(n * c["review"]["share_bp"] * c["review"]["each_minor"], BP))
    return {k: out[k] for k in CATEGORIES}


def per_success(total_minor: int, tasks: int, right_bp: int) -> dict[str, Any]:
    """Cost for each right answer, in hundredths of a cent. Without a success there is no such figure."""
    right = Fraction(tasks * right_bp, BP)
    if not right:
        return {"successes": 0, "cost_per_success_minor_x100": None, "why": "undefined: no successes"}
    return {
        "successes": int(right),
        "cost_per_success_minor_x100": cents(Fraction(total_minor * 100) / right),
        "why": None,
    }


def misses(o: dict[str, Any], floor: dict[str, Any]) -> list[str]:
    """Why an option is not good enough. The cost is not an input."""
    out = [
        f"{name} {o[key] / 100:g}%, and {floor['floors_bp'][part] / 100:g}% is needed"
        for key, part, name in (("overall_bp", "overall", "All tasks"), ("critical_bp", "critical", "Critical tasks"))
        if o[key] < floor["floors_bp"][part]
    ]
    if o["version"] in floor["refused_versions"]:
        out.append(f"Stage 29 refused version {o['version']}")
    elif o["version"] and o["version"] not in floor["allowed_versions"]:
        out.append(f"Stage 29 has not allowed version {o['version']}")
    return out


def compare(budget_minor: int, floor: dict[str, Any], price_changes_bp: list[int] | None = None) -> dict[str, Any]:
    """All options at the same prices. The answer is the cheapest one that is good enough, if it fits."""
    if type(budget_minor) is not int or budget_minor < 0:
        raise InvalidRequest("the budget must be whole cents of 0 or more")
    c, rows = config(), []
    for key, o in c["options"].items():
        parts = lines(key, price_changes_bp)
        total, why = sum(parts.values()), misses(o, floor)
        rows.append(
            {
                "option": key,
                "name": o["name"],
                "overall_bp": o["overall_bp"],
                "critical_bp": o["critical_bp"],
                "version": o["version"],
                "lines": parts,
                "total_minor": total,
                "good_enough": not why,
                "misses": why,
                "needs_a_test": not why and o["version"] is None,
                "fits": total <= budget_minor,
                "over_minor": max(0, total - budget_minor),
                **per_success(total, c["tasks_a_year"], o["overall_bp"]),
            }
        )
    good = sorted((r for r in rows if r["good_enough"]), key=lambda r: (r["total_minor"], r["option"]))
    best = good[0] if good else None
    works = [r["option"] for r in good if r["fits"]]
    return {
        "budget_minor": budget_minor,
        "price_changes_bp": price_changes_bp or [],
        "floors_bp": floor["floors_bp"],
        "options": rows,
        "works": works,
        "choice": best["option"] if best and best["fits"] else None,
        "least_budget_minor": best["total_minor"] if best else None,
        "nearest": best["option"] if best else None,
        "short_by_minor": max(0, best["total_minor"] - budget_minor) if best else None,
        "label": PROJECTED,
    }


def payback(old_minor: int, new_minor: int, once_minor: int) -> dict[str, Any]:
    """Months until a one-time cost is earned back, to one decimal. None when the new way does not save."""
    saves = old_minor - new_minor
    tenths = cents(Fraction(once_minor * 120, saves)) if saves > 0 else None
    return {
        "saves_a_year_minor": saves,
        "once_minor": once_minor,
        "months_x10": tenths,
        "first_year_minor": new_minor + once_minor,
        "first_year_saving_minor": saves - once_minor,
    }


def break_even_share(one: str = "D", other: str = "E", extra_minor: int = 0) -> int:
    """The share of tasks that may go to the outside model before `other` costs less than `one`, in basis points. The
    calls and the data that goes out grow with the share. `extra_minor` is a yearly cost that `one` needs besides."""
    whole = sum(lines("C")[k] for k in ("api_calls", "egress"))  # every task goes out
    a, b = lines(one), lines(other)
    fixed = sum(v for k, v in a.items() if k not in ("api_calls", "egress")) + extra_minor
    return int(Fraction((sum(b.values()) - fixed) * BP, whole))


def energy() -> dict[str, Any]:
    """An estimate for our own machines. Nobody metered anything."""
    e = config()["energy"]
    busy = Fraction(e["watts_each"] * e["utilization_bp"], BP)
    rest = Fraction(e["idle_watts_each"] * (BP - e["utilization_bp"]), BP)
    return {
        "kwh_a_year": cents(Fraction(e["machines"] * e["hours"], 1000) * (busy + rest)),
        "unit": "kWh a year",
        "utilization_bp": e["utilization_bp"],
        "source": e["source"],
        "status": "unverified",
        "note": "assumption",
        "origin": "synthetic",
        "meaning": "an estimate. No energy was measured",
    }
