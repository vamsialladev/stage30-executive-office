"""Origin and status are two separate labels. A measured result on synthetic data shows both.

There are four statuses. A made-up planning input is not a fifth: it is "unverified" with the note "assumption".
"""

from __future__ import annotations

ORIGINS = ("synthetic", "public", "authorized enterprise")
STATUSES = ("measured", "projected", "target", "unverified")
ASSUMPTION = "assumption"


class LabelError(ValueError):
    pass


def check(origin: str, status: str) -> None:
    if origin not in ORIGINS:
        raise LabelError(f"unknown origin {origin!r}")
    if status not in STATUSES:
        raise LabelError(f"unknown status {status!r}")


def _check_note(status: str, note: str | None) -> None:
    if note is not None and (status, note) != ("unverified", ASSUMPTION):
        raise LabelError(f"only an unverified input takes a note, and the note is {ASSUMPTION!r}")


def label(origin: str, status: str, note: str | None = None) -> str:
    check(origin, status)
    _check_note(status, note)
    return f"{origin} · {status}" + (f" ({note})" if note else "")


def publishable(origin: str, status: str, note: str | None = None) -> bool:
    """An unverified figure stays private, unless it is a planning input that says so."""
    check(origin, status)
    _check_note(status, note)
    return status != "unverified" or note == ASSUMPTION
