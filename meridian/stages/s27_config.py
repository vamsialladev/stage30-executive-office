"""Stage 27 configuration, its labels, and the quality floor that comes from Stage 29."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from meridian import paths
from meridian.core import exports, labels

ETEC = "t-etec"
DIVISION = "Enterprise Technology"
MADE_UP = labels.label("synthetic", "unverified", labels.ASSUMPTION)
PROJECTED = labels.label("synthetic", "projected")
MEASURED = labels.label("synthetic", "measured")
DISCLOSURE = (
    "Prices, volumes, budgets and quality figures are made up. No AI model was called and no vendor was asked. "
    "Every dollar is a projection from those inputs."
)
SOFTWARE = "ordinary Python on a CPU. No GPU and no hosted model was used"
CATEGORIES = ("api_calls", "infrastructure", "idle", "support", "review", "egress")
NAMES = {
    "api_calls": "Calls to the outside model, with retries",
    "infrastructure": "Machines and storage",
    "idle": "Capacity that waits unused",
    "support": "People who run it",
    "review": "People who check 5% of tasks",
    "egress": "Moving data out",
}


@lru_cache(maxsize=1)
def config() -> dict[str, Any]:
    return json.loads((paths.CONFIG / "stage27.json").read_text(encoding="utf-8"))


def quality_floor() -> dict[str, Any]:
    """Stage 29's floors and refused versions. Without its export, a labelled stand-in, never a silent default."""
    got = exports.read(29, ("quality_constraints",))
    if not got["problems"]:
        r = got["records"]["quality_constraints"][0]
        return {
            "floors_bp": r["floors_bp"],
            "allowed_versions": r["allowed_versions"],
            "refused_versions": r["refused_versions"],
            "source": "exports/stage-29/quality_constraints.json",
            "simulated_only": False,
            "problems": [],
            "read": got,
        }
    return {
        **config()["floor_stand_in"],
        "source": "config/stage27.json, floor_stand_in",
        "simulated_only": True,
        "problems": got["problems"],
        "read": got,
    }
