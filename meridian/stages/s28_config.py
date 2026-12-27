"""Stage 28 configuration, the event dictionary, and the one rule that picks an approach."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from meridian import paths

FINS, HOSP, COMO, ETEC = "t-fins", "t-hosp", "t-como", "t-etec"


@lru_cache(maxsize=1)
def config() -> dict[str, Any]:
    return json.loads((paths.CONFIG / "stage28.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def event_types() -> dict[str, Any]:
    return json.loads((paths.CONFIG / "event_types.json").read_text(encoding="utf-8"))["types"]


def choose(options: list[dict[str, Any]], floor_bp: int | None = None) -> dict[str, Any]:
    """Options run from simplest to most complex, each with cases, right and wrong. The rule was written first:
    reach the floor, then fewest wrong, then most right, and a tie goes to the simpler one."""
    floor = config()["choice_rule"]["floor_right_bp"] if floor_bp is None else floor_bp
    able = [(o["wrong"], -o["right"], i) for i, o in enumerate(options)
            if o["cases"] and o["right"] * 10000 >= floor * o["cases"]]
    if not able:
        return {"winner": None, "simplest_wins": False, "why": "No option reaches the floor, so people decide."}
    i = min(able)[2]
    best = options[i]
    beaten = [o for j, o in enumerate(options) if j != i]
    tie = [o["name"] for o in beaten if (o["wrong"], o["right"]) == (best["wrong"], best["right"])]
    why = f"{best['wrong']} wrong and {best['right']} right of {best['cases']}."
    if tie:
        why += f" Same result as {', '.join(tie)}, so the simpler one wins."
    return {"winner": best["name"], "simplest_wins": i == 0, "why": why}
