"""What Stage 26 takes from other stages: the capacity plan of Stage 25 and one loyalty case of Stage 28.

Each is read from `exports/` once that stage is merged. Until then a labelled stand-in is used, and every result that
rests on it says SIMULATED ONLY. A plan that was changed, is out of date or is not clear is refused, never repaired.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from meridian import paths
from meridian.core.clock import START, iso
from meridian.stages.s26_config import config

PLAN_FILES = ("capacity_plan.json", "evidence.json")


class BadInput(ValueError):
    pass


def source(stage: int) -> tuple[Path, bool]:
    """The folder of an earlier stage's export, and whether it is only a stand-in."""
    real = paths.exports(stage)
    if (real / "manifest.json").exists():
        return real, False
    return paths.UPSTREAM_FIXTURES / f"stage-{stage}", True


def capacity(folder: Path | None = None, now: str | None = None) -> dict[str, Any]:
    """Stage 25's plans, checked in the order that its interface page gives."""
    folder, stand_in = (folder, True) if folder else source(25)
    now = now or iso(START)
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        if (manifest["stage"], manifest["schema_version"]) != (25, "1.0"):
            raise BadInput("this is not a Stage 25 export with schema 1.0")
        listed, body = {f["name"]: f for f in manifest["files"]}, {}
        for name in PLAN_FILES:
            raw = (folder / name).read_bytes().replace(b"\r\n", b"\n")
            if hashlib.sha256(raw).hexdigest() != listed[name]["sha256"]:
                raise BadInput(f"{name} was changed: it does not match its checksum")
            body[name] = json.loads(raw)["records"]
        plans = body["capacity_plan.json"]
        proof = {e["evidence_id"]: e for e in body["evidence.json"]}
        for p in plans:
            old = [i for i in p["evidence_ids"] if i not in proof or proof[i]["validity"] != "current"
                   or proof[i]["expires_at"] <= now]
            if old or not p["evidence_ids"]:
                raise BadInput(f"{p['plan_id']} is out of date: {', '.join(old) or 'it names no evidence'}")
        active = [p["plan_id"] for p in plans if p["active"]]
        if len(active) != 1:
            raise BadInput(f"exactly one plan must be active, and {len(active)} are")
        for p in plans:
            goals = {o["objective_id"]: o for o in p["objectives"] if o["stage"] == 26}
            if set(goals) != set(config()["wave_objectives"]):
                raise BadInput(f"{p['plan_id']} does not have the three loyalty objectives")
            if not goals["OBJ-03"]["protected"]:
                raise BadInput(f"{p['plan_id']} does not protect the parity tests")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, BadInput):
            raise
        raise BadInput(f"the capacity plan cannot be read: {type(exc).__name__}") from exc
    fixture = stand_in or bool(manifest.get("fixture"))
    where = f"fixtures/upstream/stage-25/{PLAN_FILES[0]}" if fixture else "exports/stage-25"
    return {"plans": plans, "active_plan_id": active[0], "fixture": fixture,
            "status": "SIMULATED ONLY" if fixture else "real local export", "source": where,
            "files": [{k: listed[n][k] for k in ("name", "count", "sha256")} for n in PLAN_FILES]}


def loyalty_case() -> dict[str, Any]:
    """Only the case ID and its points are taken. The generator of the fixed batch reads the same file."""
    folder, _ = source(28)
    if not (folder / "loyalty_cases.json").exists():
        folder = paths.UPSTREAM_FIXTURES / "stage-28"
    raw = (folder / "loyalty_cases.json").read_bytes().replace(b"\r\n", b"\n")
    body = json.loads(raw)
    found = [r for r in body["records"] if (r["cause"], r["state"]) == ("failed_posting_job", "credited")]
    if not found or type(found[0]["points"]) is not int or found[0]["points"] <= 0:
        raise BadInput("there is no credited case with a failed posting job")
    fixture = bool(body.get("fixture")) or folder.parent == paths.UPSTREAM_FIXTURES
    return {"case_id": found[0]["case_id"], "points": found[0]["points"], "fixture": fixture,
            "status": "SIMULATED ONLY" if fixture else "real local export",
            "source": f"{'fixtures/upstream' if fixture else 'exports'}/stage-28/loyalty_cases.json",
            "files": [{"name": "loyalty_cases.json", "count": len(body["records"]),
                       "sha256": hashlib.sha256(raw).hexdigest()}]}
