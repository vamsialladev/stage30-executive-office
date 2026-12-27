"""Stage 25's made-up inputs, personas and labels. A seat is a position: it never has a name, a rating or a note."""

from __future__ import annotations

import json
from functools import cache
from typing import Any

from meridian import paths
from meridian.stages.s23_cases import InvalidRequest, InvalidState, NotFound
from meridian.stages.s23_config import identify, identities

__all__ = ["InvalidRequest", "NotAllowedNow", "NotFound", "identify", "identities"]

ASSUMPTION = "synthetic · unverified (assumption)"
MARGIN = "That {}% margin is unverified (assumption)."  # follows the safety margin wherever it is shown (D-94)
PROJECTED = "synthetic · projected"
LATER = "after FY2027"
QUARTERS = (1, 2, 3, 4)
QUARTER_START = {1: "1 January", 2: "1 April", 3: "1 July", 4: "1 October"}


class NotAllowedNow(InvalidState):
    """The request is well formed, but a rule refuses it as things stand. The server answers 409."""


@cache
def config() -> dict[str, Any]:
    return json.loads((paths.CONFIG / "stage25.json").read_text(encoding="utf-8"))


def defaults() -> dict[str, int]:
    return {k: x["value"] for k, x in config()["inputs"].items()}


def check_inputs(changes: dict[str, Any]) -> dict[str, int]:
    """Whole numbers inside each input's range. Nothing is rounded or clipped: that would hide a typing mistake."""
    known = config()["inputs"]
    for k, v in changes.items():
        if k not in known:
            raise InvalidRequest(f"unknown input: {str(k)[:40]}")
        low, high = known[k]["range"]
        if type(v) is not int:
            raise InvalidRequest(f"{known[k]['name']} must be a whole number")
        if not low <= v <= high:
            raise InvalidRequest(f"{known[k]['name']} must be from {low} to {high} ({known[k]['unit']})")
    return changes


def skills() -> tuple[str, ...]:
    return tuple(config()["skills"])


def services() -> list[dict[str, Any]]:
    return config()["services"]["records"]


def objectives() -> list[dict[str, Any]]:
    return config()["objectives"]["records"]


def role_name(user_id: str) -> str:
    if user_id == "service-owners":  # a group, so it can run a decision but never make one
        return "Service owners (simulated)"
    return f"{identities()[user_id].name} (simulated)"


def weeks(hundredths: int) -> int | float:
    """Capacity is kept in whole hundredths of an engineer-week and shown in weeks."""
    return hundredths // 100 if hundredths % 100 == 0 else hundredths / 100
