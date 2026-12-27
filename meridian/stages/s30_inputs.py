"""Stage 30 configuration, and what it reads from Stages 21 to 29. A stage that is missing or damaged is "unavailable" and
never zero. A stand-in is "simulated input", also when an earlier stage was built on one."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from functools import lru_cache
from typing import Any

from meridian import paths
from meridian.core import exports, labels
from meridian.core.ids import payload_hash

GROUP = "t-group"
STAGES_READ = (21, 22, 23, 24, 25, 26, 27, 28, 29)
REAL, SIMULATED, MISSING = "real local export", "simulated input", "unavailable"
MADE_UP = labels.label("synthetic", "unverified", labels.ASSUMPTION)
PROJECTED = labels.label("synthetic", "projected")
MEASURED = labels.label("synthetic", "measured")
NOT_A_JOB = "None of these roles is part of anybody's employment history. The executives, the board and their approvals are simulated."
DISCLOSURE = ("The group, its figures and its invoices are made up. The page adds up what nine fictional case studies exported. It shows that every "
              "total can be traced, and nothing about a real company.")
WEAKEST_FIRST = ("unverified", "target", "projected", "measured")
NEEDS = {
    21: ("funding_decision", "portfolio_summary", "pilot_bridge", "decisions", "evidence"),
    22: ("inventory", "issues", "review_status", "decisions", "evidence"),
    23: ("product_economics", "outcome_counts", "decisions", "evidence"),
    24: ("agent_registry", "workflow_metrics", "decisions", "evidence"),
    25: ("capacity_plan", "deferred_work", "decisions", "evidence"),
    26: ("parity_results", "remaining_risks", "wave_plan", "decisions", "evidence"),
    27: ("cost_ledger", "feasibility_report", "decisions", "evidence"),
    28: ("division_summaries", "decisions", "evidence"),
    29: ("release_verdicts", "quality_constraints", "decisions", "evidence"),
}


@lru_cache(maxsize=1)
def config() -> dict[str, Any]:
    return json.loads((paths.CONFIG / "stage30.json").read_text(encoding="utf-8"))


def _stand_in(stage: int) -> dict[str, Any] | None:
    """Only for a stage that has published nothing at all. A damaged file is never replaced by a stand-in."""
    folder = paths.UPSTREAM_FIXTURES / f"stage-{stage}"
    records, files = {}, []
    for name in (n for n in NEEDS[stage] if n != "decisions"):  # a stand-in has decided nothing
        try:
            raw = (folder / f"{name}.json").read_bytes()
        except OSError:
            return None
        records[name] = json.loads(raw)["records"]
        files.append({"name": f"{name}.json", "count": len(records[name]), "sha256": hashlib.sha256(raw).hexdigest()})
    return {"records": records, "files": files}


def own_variant(problem: str) -> bool:
    """Stage 25 publishes the plan of its hiring freeze, under a variant of the base scenario. That is no error, and the page says so."""
    return re.fullmatch(r"Stage 25: scenario_id is 'SCN-FY27-V[0-9A-F]{8}', not 'SCN-FY27-BASE'", problem) is not None


def read_stage(stage: int) -> dict[str, Any]:
    got = exports.read(stage, NEEDS[stage])
    got["problems"] = [p for p in got["problems"] if not own_variant(p)]
    built_on = [p for p in got["problems"] if p.endswith("built on stand-in data")]
    if not got["problems"] or got["problems"] == built_on:
        return {"stage": stage, "state": SIMULATED if built_on else REAL, "source": f"exports/stage-{stage}", "problems": [],
                "why": f"Stage {stage} was built on stand-in data itself (SIMULATED ONLY)" if built_on else None, **{k: got[k] for k in ("records", "files", "code_revision")}}
    if stage == 26 and not any(paths.exports(stage).glob("*")) and (s := _stand_in(stage)):
        return {"stage": stage, "state": SIMULATED, "source": f"fixtures/upstream/stage-{stage}", "problems": [],
                "why": "Stage 26 has published nothing here, so this is a stand-in (SIMULATED ONLY)", "code_revision": None, **s}
    return {"stage": stage, "state": MISSING, "source": f"exports/stage-{stage}", "problems": got["problems"], "why": "; ".join(p.removeprefix(f"Stage {stage}: ") for p in got["problems"]),
            "records": {}, "files": [], "code_revision": None}


def read_all() -> dict[int, dict[str, Any]]:
    return {n: read_stage(n) for n in STAGES_READ}


def digest(inputs: dict[int, dict[str, Any]]) -> str:
    """Changes when one byte of one file changes, or when a stage comes or goes."""
    return payload_hash({str(n): [s["state"], [[f["name"], f["sha256"]] for f in s["files"]]] for n, s in inputs.items()})


def weakest(statuses: list[str]) -> str:
    return min(statuses, key=WEAKEST_FIRST.index) if statuses else "unverified"


def label(status: str) -> str:
    return labels.label("synthetic", status, labels.ASSUMPTION if status == "unverified" else None)


def days_old(seen_on: str, now: str) -> int:
    return (date.fromisoformat(now[:10]) - date.fromisoformat(seen_on[:10])).days


def watch_list() -> list[dict[str, Any]]:
    """Public policy from Stage 22's register, and research from our own list. An outside source without a check says so."""
    out = []
    try:
        rows = json.loads((paths.reports(22) / "applicability.json").read_text(encoding="utf-8"))["rows"]
        for r in rows:
            out.append({"kind": "Public policy", "what": r["source"], "source": r["source_url"] or "no source: the text is sold and nobody here has read it",
                        "seen_on": r["checked_on"] or "never", "review_by": r["review_by"] or "no date", "checked": bool(r["checked_on"]), "note": r["note"]})
    except (OSError, ValueError, KeyError, TypeError):
        out = [{"kind": "Public policy", "what": "Stage 22's register", "source": "unavailable", "seen_on": "never", "review_by": "no date", "checked": False,
                "note": "The file is missing or damaged."}]
    return out + [{"kind": "Research into products", "what": r["what"], "source": r["from"], "seen_on": r["seen_on"], "review_by": r["review_by"], "checked": True,
                   "note": f"First step: {r['first_step'][0].lower()}{r['first_step'][1:]}. Owner: {r['owner']}"} for r in config()["research_watch"]]
