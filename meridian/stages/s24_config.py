"""Stage 24 configuration, loaded once, and the policy versions."""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from typing import Any

from meridian import paths

DISPUTE_AGENT, LOYALTY_AGENT, LEGACY_AGENT = "AGT-240001", "AGT-240002", "AGT-240003"
FIRST_POLICY, NEXT_POLICY = "refund-policy-1.0", "refund-policy-1.1"


@lru_cache(maxsize=1)
def config() -> dict[str, Any]:
    return json.loads((paths.CONFIG / "stage24.json").read_text(encoding="utf-8"))


def daily_limit() -> dict[str, int]:
    """The setting for a day's refunds. It is read each time, so a change counts from the next refund.
    The environment wins over config/stage24.json. A value that makes no sense stops the app: it must
    never mean "no limit"."""
    base = config()["daily_refund_limit"]
    amount, percent = base["amount_minor"], base["alert_percent"]
    if (text := os.environ.get("MERIDIAN_DAILY_REFUND_LIMIT")) is not None:
        if not re.fullmatch(r"[0-9]{1,9}(\.[0-9]{2})?", text):
            raise RuntimeError("MERIDIAN_DAILY_REFUND_LIMIT must be dollars, such as 8000 or 8000.00")
        amount = int(text.replace(".", "")) if "." in text else int(text) * 100
    if (text := os.environ.get("MERIDIAN_DAILY_REFUND_ALERT_PERCENT")) is not None:
        if not re.fullmatch(r"[0-9]{1,3}", text) or not 1 <= int(text) <= 100:
            raise RuntimeError("MERIDIAN_DAILY_REFUND_ALERT_PERCENT must be a whole number from 1 to 100")
        percent = int(text)
    return {"amount_minor": amount, "alert_percent": percent}


def policy(version: str) -> dict[str, Any]:
    p = config()["policies"][version]
    clauses = p["clauses"]
    return {**p, "version": version,
            "clauses": config()["policies"][clauses]["clauses"] if isinstance(clauses, str) else clauses}


def look_up(version: str, reason: str) -> dict[str, Any] | None:
    """The clause that covers this kind of case, word for word, or None. Nothing is guessed: no clause, no refund."""
    c = config()
    eligible = reason in c["eligible"]
    clause = c["eligible"].get(reason) or c["not_eligible"].get(reason)
    if clause is None:
        return None
    return {"eligible": eligible, "clause": clause, "text": policy(version)["clauses"][clause],
            "policy_version": version}


def required_roles(version: str, amount_minor: int) -> tuple[str, ...]:
    return ("reviewer", "risk_officer") if amount_minor >= policy(version)["high_value_minor"] else ("reviewer",)
