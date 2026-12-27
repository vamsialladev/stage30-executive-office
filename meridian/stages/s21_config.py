"""Stage 21 configuration, its labels, and what it reads from Stages 23, 27 and 28."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from meridian import paths
from meridian.core import exports, labels
from meridian.core.ids import payload_hash
from meridian.core.scenario import GROUP_ID
from meridian.stages.s27_config import config as serving_config

GROUP = "t-group"
MADE_UP = labels.label("synthetic", "unverified", labels.ASSUMPTION)
PROJECTED = labels.label("synthetic", "projected")
MEASURED = labels.label("synthetic", "measured")
DISCLOSURE = ("The 50 proposals, their scores and every dollar are made up. The author chose eight of the proposals so that "
              "the cut has something to show. It proves that the rule works, and nothing about a real portfolio.")
NOT_CASH = "time, not cash"


@lru_cache(maxsize=1)
def config() -> dict[str, Any]:
    return json.loads((paths.CONFIG / "stage21.json").read_text(encoding="utf-8"))


def division(tenant: str) -> dict[str, Any] | None:
    return next((d for d in config()["divisions"] if d["tenant"] == tenant), None)


def _stand_in() -> dict[str, Any]:
    """The planning figures, in whole thousands. Never zero, and always labelled."""
    run = {p["id"]: p["run"] * 100_000 for p in config()["named"] if p.get("serving")}
    return {"run_minor": run, "rise_minor": dict.fromkeys(run, 0), "entry_ids": [], "rise_entry_ids": [],
            "rise_bp": 0, "source": "config/stage21.json", "simulated_only": True}


def serving_costs() -> dict[str, Any]:
    """What the shared serving platform costs each proposal, by ledger entry of Stage 27. The entry IDs travel with the
    figures, so that one price rise cannot be counted twice."""
    got = exports.read(27, ("cost_ledger", "unit_costs"), allow_stand_ins=True)
    if got["problems"]:
        out = _stand_in()
    else:
        rows = [r for r in got["records"]["cost_ledger"] if r["cost_category"] != "one_time"]
        plan = [r for r in rows if r["scenario_id"] == GROUP_ID]
        tested = [r for r in rows if r["scenario_id"] != GROUP_ID]

        def by_product(entries: list[dict[str, Any]]) -> dict[str, int]:
            total: dict[str, int] = {}
            for e in entries:
                for p in e["by_product"]:
                    total[p["product"]] = total.get(p["product"], 0) + p["amount_minor"]
            return total
        out = {"run_minor": by_product(plan), "rise_minor": by_product(tested),
               "entry_ids": [e["entry_id"] for e in plan], "rise_entry_ids": [e["entry_id"] for e in tested],
               "rise_bp": serving_config()["stress"]["vendor_price_change_bp"] if tested else 0,
               "source": "exports/stage-27/cost_ledger.json", "simulated_only": False}
    keys = ("run_minor", "rise_minor", "entry_ids", "rise_entry_ids", "simulated_only")
    return {**out, "problems": got["problems"], "read": got, "digest": payload_hash({k: out[k] for k in keys})[:12]}


def volumes() -> dict[str, Any]:
    """What Stages 23 and 28 counted. They are cases of work and never money."""
    a, b = exports.read(23, ("outcome_counts",)), exports.read(28, ("outcome_counts",), allow_stand_ins=True)
    rows = []
    if not a["problems"]:
        r = a["records"]["outcome_counts"][0]
        rows.append({"stage": 23, "what": "Payments in one scripted day", "count": r["cases"]})
        rows.append({"stage": 23, "what": "Of those, matched without a person", "count": r["matched_automatically"]})
    if not b["problems"]:
        for t in ("t-hosp", "t-fins", "t-etec", "t-como"):
            n = sum(r["count"] for r in b["records"]["outcome_counts"] if r["tenant"] == t)
            rows.append({"stage": 28, "what": f"Cases in the trial, {division(t)['name']}", "count": n})
    return {"rows": rows, "problems": a["problems"] + b["problems"], "read": {23: a, 28: b}}
