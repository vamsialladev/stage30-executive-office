"""`python -m meridian audit`: one local check over the exports of all stages. It is a self-review. Nobody from outside has looked.

A check is "ok", a "gap" (something is missing, and it says so) or "failed". Only "failed" stops the command."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from meridian import paths
from meridian.core import exports
from meridian.stages.index import STAGES
from meridian.stages.s30_inputs import MEASURED, REAL, STAGES_READ, own_variant, read_all

OK, GAP, FAILED = "ok", "gap", "failed"
OWNERS = {n: tuple(f"{3 * (n - 21) + k:02d}" for k in (1, 2, 3)) for n in range(21, 31)}  # three scenarios for each of ten stages
NOTE = "A self-review by the author's own code. Nobody from outside has checked it."


def _result(ident: str, what: str, problems: list[str], gaps: list[str] | None = None) -> dict[str, Any]:
    return {"check": ident, "what": what, "result": FAILED if problems else GAP if gaps else OK, "details": problems + (gaps or []), "label": MEASURED}


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def published(stages: tuple[int, ...] = STAGES_READ) -> dict[int, dict[str, Any]]:
    """Every file of every export, not only the ones that the board page needs."""
    return {n: exports.read(n, allow_stand_ins=True) for n in stages if (paths.exports(n) / "manifest.json").exists()}


def files_and_versions(all_: dict[int, dict[str, Any]]) -> dict[str, Any]:
    here, gaps, bad = {s.number for s in STAGES}, [], [p for got in all_.values() for p in got["problems"] if not own_variant(p)]
    for n in (n for n in STAGES_READ if n not in all_):
        if any(paths.exports(n).glob("*")):
            bad.append(f"Stage {n} has files and no manifest")
        elif n in here:
            bad.append(f"Stage {n} is part of this code and has published nothing")
        else:
            gaps.append(f"Stage {n} has published nothing yet")
    return _result("manifests", "Every file matches its checksum, with the same period and currency. Stage 25 plans under its own variant of the scenario", bad, gaps)


def lineage(all_: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """A stage may only have used the files that are here now. An older copy means that it must run again."""
    bad, gaps = [], []
    for n in all_:
        m = _json(paths.exports(n) / "manifest.json") or {}
        for i in m.get("inputs", []):
            if not i["source"].startswith("exports/"):
                gaps.append(f"Stage {n} used {i['source']}, a stand-in")
                continue
            for f in i["files"]:
                there = paths.out_root() / i["source"].removesuffix(f["name"]) / f["name"]
                if not there.exists() or hashlib.sha256(there.read_bytes()).hexdigest() != f["sha256"]:
                    bad.append(f"Stage {n} used another version of {there.relative_to(paths.out_root()).as_posix()}")
    return _result("lineage", "Every stage used the files that its neighbours publish today", bad, gaps)


def decisions(all_: dict[int, dict[str, Any]], now: str) -> dict[str, Any]:
    bad = [f"Stage {n} publishes no decision" for n, got in all_.items() if not got["records"].get("decisions")]
    have = {e["evidence_id"]: e for got in all_.values() for e in got["records"].get("evidence", [])}
    for got in all_.values():
        for d in got["records"].get("decisions", []):
            if d["approver"].casefold() == d["recommender"].casefold():
                bad.append(f"{d['decision_id']}: the same role recommends and approves")
            if not d["evidence_ids"]:
                bad.append(f"{d['decision_id']} rests on no evidence")
            for e in d["evidence_ids"]:
                if e not in have and int(e[3:5]) in all_:
                    bad.append(f"{d['decision_id']} rests on {e}, and Stage {e[3:5]} does not publish it")
                elif e in have and have[e].get("validity", "current") != "current":
                    bad.append(f"{d['decision_id']} rests on {e}, and it no longer counts")
                elif e in have and have[e]["expires_at"] <= now:
                    bad.append(f"{d['decision_id']} rests on {e}, and it ended on {have[e]['expires_at'][:10]}")
            if not d["dissent"] or not d["rollback_trigger"]:
                bad.append(f"{d['decision_id']} has no dissent or no way back")
    return _result("decisions", "Every decision has two roles, evidence that counts, a dissent and a way back", bad)


def one_entry_for_the_rise(all_: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """Everything in the ledger outside the approved plan is a change, whatever it is called. There must be one."""
    rows = [e for e in all_.get(27, {"records": {}})["records"].get("cost_ledger", []) if e["what"] != "approved plan"]
    if not rows:
        return _result("price rise", "The price rise is in the ledger once", [], ["Stage 27 has published no ledger"])
    return _result("price rise", "The price rise is in the ledger once", [] if len(rows) == 1 else [f"{len(rows)} entries: {', '.join(r['entry_id'] for r in rows)}"])


def scenarios() -> dict[str, Any]:
    """Three for each stage. Expected in a file, observed in a report, and the baseline untouched."""
    bad, gaps, seen = [], [], 0
    for n, ids in OWNERS.items():
        report = _json(paths.reports(n) / "scenarios_observed.json")
        rows = {r["scenario"]: r for r in report["results"]} if isinstance(report, dict) and isinstance(report.get("results"), list) else {}
        for i in ids:
            f = _json(paths.SCENARIO_FIXTURES / f"{i}.json")
            if f is None and i not in rows:
                gaps.append(f"Scenario {i} of Stage {n} is not here yet")
            elif f is None or i not in rows:
                bad.append(f"Scenario {i} of Stage {n} has only {'an observed' if f is None else 'an expected'} result")
            elif not rows[i]["passed"]:
                bad.append(f"Scenario {i} of Stage {n} did not pass")
            elif rows[i].get("differences") or rows[i].get("baseline_unchanged") is False:
                bad.append(f"Scenario {i} of Stage {n} says that it passed, and it lists a difference or a changed baseline")
            else:
                seen += 1
    out = _result("scenarios", "30 scenarios, three for each stage, each with an expected and an observed result", bad, gaps)
    return {**out, "seen": seen, "of": 30}


def private_data(folders: list[Path] | None = None) -> dict[str, Any]:
    """The same scan that guards the public pages, here over every export and report."""
    from meridian.web.snapshot import scan
    root = paths.out_root()
    files = [p for f in (folders or [root / "exports", root / "reports"]) if f.exists() for p in sorted(f.rglob("*"))
             if p.suffix in (".json", ".csv", ".md") and p.name != "hygiene_scan.json"]  # that one is the result of the same scan, and `export` writes it later
    texts = {p.name if folders else p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in files}
    # Exports keep the bare status word on purpose. The rule about it is for public pages, and `export` applies it there.
    found = [p for p in scan(texts) if "unverified figure" not in p]
    return {**_result("private data", "No private file name, credential, personal address or invented experience in any export or report", found), "files": len(texts)}


def board(d: dict[str, Any]) -> dict[str, Any]:
    from meridian.stages.s30_board import INTEGRATED, WRONG
    bad = [f"{h['id']} {h['title']}: {h['why']}" for h in d["headlines"].values() if h["state"] == WRONG]
    gaps = [f"{h['id']} {h['title']}: {h['why']}" for h in d["headlines"].values() if h["state"] not in (WRONG, INTEGRATED)]
    return _result("headlines", "Every headline is the sum of its records", bad, gaps)


def _checked(name: str, build: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return build()
    except (KeyError, TypeError, AttributeError, IndexError, ValueError) as exc:
        return _result(name, "The records have the expected shape", [f"A record has another shape than expected ({type(exc).__name__})"])


def run(d: dict[str, Any] | None = None, now: str = "2027-01-07T09:00:00Z", ours: bool = True) -> dict[str, Any]:
    """`ours` adds Stage 30's own export. The demo leaves it out, because it writes that export after this check."""
    all_ = published()
    files = all_ | (published((30,)) if ours else {})
    checks = [_checked("manifests", lambda: files_and_versions(files)), _checked("lineage", lambda: lineage(files)), _checked("decisions", lambda: decisions(files, now)),
              _checked("price rise", lambda: one_entry_for_the_rise(all_)), _checked("scenarios", scenarios), _checked("private data", private_data)]
    if d:
        checks.append(board(d))
    n = {r: sum(c["result"] == r for c in checks) for r in (OK, GAP, FAILED)}
    real = [s for s, x in read_all().items() if x["state"] == REAL]
    return {"checks": checks, "count": n, "stages_with_real_exports": real, "complete": n[GAP] == n[FAILED] == 0, "note": NOTE, "command": "python -m meridian audit"}
