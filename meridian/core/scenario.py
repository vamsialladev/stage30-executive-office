"""Scenarios. The baseline is never edited: a change creates a variant whose parent is the baseline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from meridian.core.db import Database
from meridian.core.ids import canonical, payload_hash

BASELINE_ID = "SCN-FY27-BASE"
GROUP_ID = "SCN-FY27-GROUP"
LOCKED = ("seed", "division", "period", "currency", "boundary")
SAME_AS_BASELINE = ("seed", "period", "currency", "boundary")


class ScenarioError(ValueError):
    pass


def load_baseline(path: Path) -> dict[str, Any]:
    body = json.loads(path.read_text(encoding="utf-8"))
    if body["scenario_id"] != BASELINE_ID or body["parent_id"] is not None:
        raise ScenarioError("the baseline file must describe SCN-FY27-BASE with no parent")
    return body


def store(db: Database, s: dict[str, Any], ts: str) -> None:
    with db.tx() as c:
        have = c.execute("SELECT assumptions FROM scenarios WHERE scenario_id = ?", (s["scenario_id"],)).fetchone()
        if have:
            if have["assumptions"] != canonical(s["assumptions"]):
                raise ScenarioError(f"{s['scenario_id']} already exists with different assumptions; create a variant")
            return
        c.execute("INSERT INTO scenarios VALUES (?,?,?,?,?,?,?,?,?)",
                  (s["scenario_id"], s["parent_id"], s["seed"], s["division"], s["period"], s["currency"],
                   s["boundary"], canonical(s["assumptions"]), ts))


def store_group(db: Database, path: Path, ts: str) -> dict[str, Any]:
    """The levers that several stages share, as a child of the baseline. One change then has one variant ID, and every
    stage calculates under it. The child may add assumptions, but not another period, currency or boundary."""
    body, base = json.loads(path.read_text(encoding="utf-8")), get(db, BASELINE_ID)
    if body["scenario_id"] != GROUP_ID or body["parent_id"] != BASELINE_ID:
        raise ScenarioError(f"the group file must describe {GROUP_ID}, a child of {BASELINE_ID}")
    other = [k for k in SAME_AS_BASELINE if body[k] != base[k]]
    if other:
        raise ScenarioError(f"the group scenario must keep the baseline's {', '.join(other)}")
    store(db, body, ts)
    return get(db, GROUP_ID)


def get(db: Database, scenario_id: str) -> dict[str, Any]:
    row = db.one("SELECT * FROM scenarios WHERE scenario_id = ?", (scenario_id,))
    if row is None:
        raise ScenarioError(f"unknown scenario {scenario_id}")
    out = dict(row)
    out["assumptions"] = json.loads(out["assumptions"])
    return out


def variant(db: Database, parent_id: str, changes: dict[str, Any], ts: str) -> dict[str, Any]:
    """Return a variant of `parent_id`. The same changes always give the same ID, so a repeat is a replay."""
    parent = get(db, parent_id)
    if not changes:
        raise ScenarioError("a variant needs at least one changed assumption")
    locked = [k for k in changes if k in LOCKED]
    if locked:
        raise ScenarioError(f"{', '.join(locked)} cannot change in a variant")
    unknown = sorted(set(changes) - set(parent["assumptions"]))
    if unknown:
        raise ScenarioError(f"unknown assumption: {', '.join(unknown)}")
    body = {k: parent[k] for k in LOCKED}
    body["assumptions"] = {**parent["assumptions"], **changes}
    if body["assumptions"] == parent["assumptions"]:
        return parent
    digest = payload_hash({"parent": parent_id, "assumptions": body["assumptions"]})[:8].upper()
    store(db, {"scenario_id": f"SCN-FY27-V{digest}", "parent_id": parent_id, **body}, ts)
    return get(db, f"SCN-FY27-V{digest}")
