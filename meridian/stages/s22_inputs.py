"""What Stage 22 reads from other stages: exports of 23, 24 and 28, and the assurance verdicts of Stage 29.

Stage 29 runs after this stage and judges what this stage submits. On an empty output folder its export does not exist
yet, and a stand-in marked SIMULATED ONLY is used. An export that exists and is broken blocks the release: it is never
replaced by the stand-in.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from meridian import paths
from meridian.core import exports
from meridian.core.clock import SimClock
from meridian.core.ids import make_id

STAND_IN = "fixtures/upstream/stage-29/release_verdicts.json"


def upstream(root: Path | None = None) -> dict[int, dict[str, Any]]:
    return {s: exports.read(s, folder=root / f"stage-{s}" if root else None) for s in (23, 24, 28)}


def verdicts(folder: Path | None = None) -> dict[str, Any]:
    folder = folder or paths.exports(29)
    if folder.exists():
        from meridian.stages.s29_assurance import is_signed  # Stage 29 imports Stage 22, so not at the top
        got = exports.read(29, ("release_verdicts",), folder)
        records = [] if got["problems"] else got["records"]["release_verdicts"]
        problems = got["problems"] + [f"Stage 29: the integrity code for version {r['version']} does not fit"
                                      for r in records if not is_signed(r)]
        return {"source": "exports/stage-29", "simulated_only": False, "problems": problems,
                "code_revision": got["code_revision"], "files": got["files"], "records": [] if problems else records}
    body = json.loads((paths.ROOT / STAND_IN).read_text(encoding="utf-8"))
    return {"source": STAND_IN, "simulated_only": True, "problems": [], "records": body["records"]}


def assets(up: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    """One inventory line for each export and each registered agent. A stage that cannot be read is listed as such."""
    out = []
    for n, (stage, got) in enumerate(sorted(up.items()), 101):
        ok = not got["problems"]
        out.append({"asset_id": make_id("AST", 220000 + n), "kind": "dataset", "name": f"Stage {stage} export",
                    "owner": f"Stage {stage} team (simulated)", "use": "Read by other stages", "tier": "moderate",
                    "geography": ["US"], "status": "active" if ok else "not_readable", "depends_on": [],
                    "source": f"exports/stage-{stage}", "version": got["versions"].get("data_version"),
                    "files": got["files"], "problems": got["problems"]})
    for n, a in enumerate(up[24]["records"].get("agent_registry", []), 201):
        out.append({"asset_id": make_id("AST", 220000 + n), "kind": "system", "name": a["name"],
                    "owner": f"{a['owner']} (simulated)", "use": a["purpose"], "tier": "elevated", "geography": ["US"],
                    "status": "retired" if a["agent_status"] == "retired" else "active", "depends_on": [],
                    "source": "exports/stage-24", "version": a["version"], "agent_id": a["agent_id"]})
    return out


def ago(now: str, days: int) -> str:
    return SimClock(now).tick(-days * 24 * 60)
