"""The money rules: the pilot bridge, discounting, payback and a rate of return that is only given when there is one.

Whole cents and exact fractions. Time is never turned into cash without saying so."""

from __future__ import annotations

from fractions import Fraction
from typing import Any

from meridian.stages.s21_config import NOT_CASH, PROJECTED, config
from meridian.stages.s23_cases import InvalidRequest

NO_CASH = "not verified yet"


def whole(x: Fraction) -> int:
    """Half away from zero, once, at the end."""
    n = abs(x)
    return (-1 if x < 0 else 1) * ((2 * n.numerator + n.denominator) // (2 * n.denominator))


def share(value: Any, what: str) -> int:
    if type(value) is not int or not 0 <= value <= 10_000:
        raise InvalidRequest(f"{what} must be whole basis points from 0 to 10000")
    return value


def pilot(adoption_bp: int | None = None, cash_bp: int | None = None, verified_minor: int | None = None) -> dict[str, Any]:
    """Hours, the value of that time, the part that may become cash, and what Finance has really seen."""
    p = config()["pilot"]
    adoption = share(p["adoption_bp"] if adoption_bp is None else adoption_bp, "adoption")
    cash = share(p["cash_bp"] if cash_bp is None else cash_bp, "the cash share")
    hours = Fraction(p["people"] * adoption * p["days"] * p["minutes"], 10_000 * 60)
    value = hours * p["rate_minor"]
    modelled = value * cash / 10_000
    cost = p["cost_minor"]
    need = Fraction(cost, 1) / value * 10_000 if value else None
    return {
        "adoption_bp": adoption, "cash_bp": cash, "people": p["people"], "active": p["people"] * adoption // 10_000,
        "hours": whole(hours), "time_value_minor": whole(value), "time_value_is": NOT_CASH,
        "modelled_cash_minor": whole(modelled), "cost_minor": cost,
        "first_year_minor": whole(modelled) - cost, "roi_bp": whole((modelled - cost) / cost * 10_000),
        "break_even_cash_bp_x100": whole(need * 100) if need is not None else None,
        "break_even_reachable": need is not None and need <= 10_000,
        "verified_cash_minor": verified_minor, "verified": NO_CASH if verified_minor is None else "from documents",
        "label": PROJECTED,
    }


def with_monthly_counts(cash_bp: int | None = None) -> dict[str, Any]:
    """The same bridge with the people who use it month by month, instead of the full number from the first day."""
    c = config()
    p, months = c["pilot"], c["months_active"]
    cash = share(p["cash_bp"] if cash_bp is None else cash_bp, "the cash share")

    def hours(ms: list[int]) -> Fraction:
        return Fraction(sum(ms) * p["days"] * p["minutes"], 12 * 60)

    def money(ms: list[int]) -> Fraction:
        return hours(ms) * p["rate_minor"] * cash / 10_000
    modelled = money(months)
    return {"cash_bp": cash, "average_active": sum(months) // 12, "hours": whole(hours(months)), "time_value_minor": whole(hours(months) * p["rate_minor"]),
            "modelled_cash_minor": whole(modelled), "roi_bp": whole((modelled - p["cost_minor"]) / p["cost_minor"] * 10_000),
            "first_quarter_cash_minor": whole(money(months[:3])), "label": PROJECTED}


def lowest_use_bp() -> int:
    """Below this share of people the pilot cannot pay for itself in a year, even if every minute became cash."""
    p = config()["pilot"]
    return whole(Fraction(p["cost_minor"] * 60 * 10_000, p["people"] * p["days"] * p["minutes"] * p["rate_minor"]))


def check_claim(claimed_minor: int, spent_minor: int, cash_minor: int) -> dict[str, Any]:
    """A sponsor's claim against the part of it that is cash."""
    if min(claimed_minor, cash_minor) < 0 or spent_minor <= 0 or cash_minor > claimed_minor:
        raise InvalidRequest("a claim needs a cost above zero, and its cash part cannot be larger than the claim")

    def roi(gain: int) -> int:
        return whole(Fraction((gain - spent_minor) * 10_000, spent_minor))
    return {"claimed_minor": claimed_minor, "spent_minor": spent_minor, "cash_minor": cash_minor,
            "claimed_roi_bp": roi(claimed_minor), "cash_roi_bp": roi(cash_minor),
            "unsupported_minor": claimed_minor - cash_minor, "flagged": claimed_minor > cash_minor, "label": PROJECTED}


def npv(flows: list[int], rate_bp: int) -> int:
    """The first flow is today. The others come at the end of each year."""
    grow = 1 + Fraction(rate_bp, 10_000)
    return whole(sum((Fraction(f) / grow**t for t, f in enumerate(flows)), Fraction(0)))


def payback_months(flows: list[int]) -> int | None:
    """Whole months until the money is back, each year spread evenly. None if it never is."""
    left = -flows[0]
    for year, f in enumerate(flows[1:]):
        if f > 0 and f >= left:
            return year * 12 + -(-left * 12 // f)
        left -= f
    return None


def irr(flows: list[int]) -> dict[str, Any]:
    """One rate, or the reason why we show none. More than one change of sign can give several rates."""
    signs = [f > 0 for f in flows if f]
    turns = sum(a != b for a, b in zip(signs, signs[1:], strict=False))
    if turns != 1:
        why = "The money changes direction more than once, so there may be more than one rate, and we show none." if turns else (
            "The money never changes direction, so there is no rate.")
        return {"irr_bp": None, "why": why}
    low, high, up = -9_999, 100_000, npv(flows, -9_999) > 0
    if (npv(flows, high) > 0) == up:
        return {"irr_bp": None, "why": "The rate is outside -99.99% to 1,000%."}
    while high - low > 1:
        mid = (low + high) // 2
        low, high = (mid, high) if (npv(flows, mid) > 0) == up else (low, mid)
    return {"irr_bp": low, "why": None}


def flows(cost: int, net_a_year: int) -> list[int]:
    return [-cost] + [net_a_year] * config()["years"]


def quarter(year_minor: int, quarters: int = 1) -> int:
    return whole(Fraction(year_minor * quarters, 4))


def review(forecast_year_minor: int, verified_minor: int | None, quarters: int = 1) -> dict[str, Any]:
    """The stop rule: verified cash below half of the forecast to date stops expansion."""
    due, seen, limit = quarter(forecast_year_minor, quarters), verified_minor or 0, config()["pilot"]["stop_below_bp"]
    return {"quarters": quarters, "forecast_to_date_minor": due, "verified_minor": verified_minor,
            "verified": NO_CASH if verified_minor is None else "from documents",
            "needed_minor": whole(Fraction(due * limit, 10_000)), "expansion": "go on" if seen * 10_000 >= due * limit
            and verified_minor is not None else "stop"}
