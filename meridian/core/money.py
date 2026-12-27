"""Money is stored as signed integer cents. Decimal is used at the edges; floats are never accepted as money.

Rounding: an amount read from a feed must already have at most two decimals (anything else is rejected, not rounded).
A computed amount rounds half-up, away from zero, once, at the end of the calculation.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

AMOUNT_RE = re.compile(r"^-?\d{1,12}(\.\d{1,2})?$")


class MoneyError(ValueError):
    pass


def parse_amount(text: str) -> int:
    """'1234.50' -> 123450. Rejects commas, currency signs, exponents and three decimals instead of guessing."""
    if not isinstance(text, str) or not AMOUNT_RE.match(text.strip()):
        raise MoneyError(f"amount {text!r} is not a plain decimal with at most 2 places")
    return int(Decimal(text.strip()) * 100)


def to_minor(value: Decimal | int | str) -> int:
    """Dollars to cents, half-up."""
    if isinstance(value, float):
        raise MoneyError("floats are not accepted as money")
    return round_minor(Decimal(value) * 100)


def round_minor(cents: Decimal) -> int:
    return int(cents.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def fmt(cents: int | None, places: int = 2) -> str:
    if cents is None:
        return "not available"
    sign = "-" if cents < 0 else ""
    if places == 0:
        return f"{sign}${round_minor(Decimal(abs(cents)) / 100):,}"
    return f"{sign}${abs(cents) // 100:,}.{abs(cents) % 100:02d}"
