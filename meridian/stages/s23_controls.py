"""Controls that run after a matcher, the same for every matcher.

They live apart from `s23_matching`, so the frozen matcher v1.1 stays byte for byte as it was when the held-out
lookalikes were written.

Twin-payee review: if the settlement file holds two payees whose names differ only by legal suffix ("Harbor Logistics
LLC" and "Harbor Logistics Inc"), a bank line cannot tell them apart, because banks drop the suffix. So no score-based
match to either is settled automatically: it goes to an analyst. Rule matches (reference and amount agree) are left
alone, because the reference, not the name, decides them.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from meridian.stages import s23_matching as matching
from meridian.stages.s23_config import config

TWIN_PAYEE = "twin_payee_in_file"


def twin_payees(b_rows: list[dict[str, Any]]) -> set[str]:
    """Payee names, lower case, that share every word but the legal suffix with another payee in the file."""
    cores: dict[tuple[str, ...], set[str]] = {}
    for b in b_rows:
        cores.setdefault(tuple(matching.words(b["payee"])), set()).add(b["payee"].lower())
    return {name for names in cores.values() if len(names) > 1 for name in names}


def apply(ds: list[matching.Decision], b_rows: list[dict[str, Any]],
          controls: dict[str, Any] | None = None) -> list[matching.Decision]:
    controls = config()["controls"] if controls is None else controls
    if not controls.get("twin_payee_review"):
        return ds
    twins = twin_payees(b_rows)
    payee = {b["record_id"]: b["payee"].lower() for b in b_rows}
    return [replace(d, route=matching.REVIEW, reason=TWIN_PAYEE)
            if d.route == matching.AUTO and not d.reason.startswith("rule_") and any(payee[x] in twins for x in d.b_ids)
            else d for d in ds]


def decide(a_rows: list[dict[str, Any]], b_rows: list[dict[str, Any]], arm: str, cfg: dict[str, Any],
           controls: dict[str, Any] | None = None) -> list[matching.Decision]:
    """The matcher's decisions after the controls. Pass `controls={}` to see the matcher alone."""
    return apply(matching.match_all(a_rows, b_rows, arm, cfg), b_rows, controls)
