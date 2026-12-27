"""Seed, demo and reports. Everything is worked out offline from fixed inputs, so each run gives the same files."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any

from meridian import paths
from meridian.core import scenario
from meridian.core.approvals import AccessError
from meridian.core.clock import START, iso
from meridian.core.db import Database
from meridian.stages import s25_org
from meridian.stages.s23_pipeline import write_json
from meridian.stages.s25_config import ASSUMPTION, PROJECTED, NotAllowedNow, check_inputs, config, identify
from meridian.stages.s25_decisions import both
from meridian.stages.s25_plan import CASES, UPSTREAM, Planner
from meridian.stages.s25_store import open_store

FILES = {21: ("funding_limits", "allocation_minor"), 27: ("cost_assumptions", "vendor_minor")}


class UpstreamError(ValueError):
    pass


def _read(folder: Path, name: str, need_manifest: bool) -> tuple[dict[str, Any], str]:
    raw = (folder / f"{name}.json").read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    body = json.loads(raw)
    if need_manifest:
        listed = {f["name"]: f["sha256"] for f in json.loads((folder / "manifest.json").read_bytes())["files"]}
        if listed.get(f"{name}.json") != digest:
            raise UpstreamError("the checksum does not match the manifest")
    if body["schema_version"] != "1.0":
        raise UpstreamError(f"schema {body['schema_version']} is not 1.0")
    return body, digest


def _row(body: dict[str, Any], stage: int, field: str) -> dict[str, Any]:
    want = {"division": config()["division"], **({"line": "cloud and vendors"} if stage == 27 else {})}
    row = next(r for r in body["records"] if all(r.get(k) == v for k, v in want.items()))
    check_inputs({field: row[field]})
    return row


def load_upstream() -> dict[str, Any]:
    """Stages 21 and 27's figures. A labelled fixture stands in if a file is missing or damaged."""
    values, inputs, fixtures = {}, [], []
    for stage, (name, field) in FILES.items():
        why = "Stage has not been built"
        source, status = f"exports/stage-{stage}/{name}.json", "real local export"
        try:
            body, digest = _read(paths.exports(stage), name, True)
            row = _row(body, stage, field)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration, RecursionError) as exc:
            if not isinstance(exc, FileNotFoundError):
                why = f"the real file could not be used: {exc or type(exc).__name__}"
            folder = paths.UPSTREAM_FIXTURES / f"stage-{stage}"
            body, digest = _read(folder, name, False)
            row = _row(body, stage, field)
            source, status = f"fixtures/upstream/stage-{stage}/{name}.json", "SIMULATED ONLY"
            fixtures.append({"file": source, "replace_with_stage": stage, "why": why})
        values[field] = row[field]
        inputs.append(
            {
                "stage": stage,
                "field": field,
                "source": source,
                "status": status,
                "files": [{"name": f"{name}.json", "count": len(body["records"]), "sha256": digest}],
            }
        )
    return {"values": values, "inputs": inputs, "fixture_inputs": fixtures}


def open_planner(path: Path | None = None) -> Planner:
    return Planner(open_store(path))


def seed(db: Database, up: dict[str, Any] | None = None) -> dict[str, Any]:
    up = up or load_upstream()
    scenario.store_group(db, paths.CONFIG / "group.json", iso(START))
    p = Planner(db)
    p.seed(up["values"], ", ".join(i["status"] for i in up["inputs"])[:200])
    return up


def play(p: Planner) -> list[dict[str, Any]]:
    """One scripted hour. Refusals are part of the story, so they are written down too."""
    director, ops, cto = identify("u-etec-director"), identify("u-etec-ops"), identify("u-etec-cto")
    base, story = p.base_id(), []

    def step(what: str, call: Any) -> None:
        before = p.now()
        try:
            state = call()["state"]
            story.append({"ts": before, "step": what, "result": "done", "detail": state})
        except (NotAllowedNow, AccessError) as exc:
            story.append({"ts": before, "step": what, "result": "refused", "detail": str(exc)})

    forty = p.what_if(director, {"positions_funded": 40})["scenario_id"]
    for change in CASES.values():
        p.what_if(director, change)
    step("The Director tries to adopt 40 positions", lambda: p.adopt(director, "demo:adopt-40", forty))
    step("The Director tries to adopt 39 positions", lambda: p.adopt(director, "demo:adopt-early", base))
    step(
        "The operations lead names POS-04 as backup for identity",
        lambda: p.name_cover(ops, "demo:cover-identity", "SVC-05", "POS-09", "POS-04"),
    )
    step("The Director adopts 39 positions", lambda: p.adopt(director, "demo:adopt-39", base))
    step(
        "The Director tries to approve their own plan",
        lambda: p.decide(director, "demo:self", "DEC-250001", "approved", "It is a good plan"),
    )
    step(
        "The CTO approves the owners and backups",
        lambda: p.decide(cto, "demo:cover-ok", "DEC-250003", "approved", "All five services have two different seats"),
    )
    step(
        "The CTO hands the acquisition decision to an acting CTO from 1 February",
        lambda: p.hand_over(
            cto, "demo:hand-over", "DEC-250004", "approver", "u-etec-cto-2", "2027-02-01", "The CTO is away in February"
        ),
    )
    return story


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def up_to(p: Planner) -> int:
    return p.scenario(p.base_id())["assumptions"]["positions_funded"]


def forecast(facts: dict[str, Any]) -> list[dict[str, Any]]:
    from meridian.stages.s25_budget import in_seat, roster

    out = []
    names = {
        "fund": "39 seats, hired in waves",
        "freeze": "Freeze at 12",
        "two_leave": "Two leave, replaced",
        "two_leave_in_a_freeze": "Two leave in a freeze",
    }
    for k, name in names.items():
        c, rows = facts[k]["costs"], roster(facts[k]["inputs"])
        out.append(
            {
                "plan": name,
                **{f"q{q}_seats": len(in_seat(rows, q)) for q in (1, 2, 3, 4)},
                "full_year_usd": c["full_year"]["total_minor"] // 100,
                "this_year_usd": c["this_year"]["total_minor"] // 100,
                "ceiling_usd": c["ceiling_minor"] // 100,
                "label": PROJECTED,
            }
        )
    return out


def reports(p: Planner, story: list[dict[str, Any]] | None = None) -> None:
    from meridian.stages import s25_scenarios

    x = p.scenario(p.base_id())["assumptions"]
    f, out = p.facts(x), paths.reports(25)
    head = {"stage": 25, "scenario_id": p.base_id(), "label": PROJECTED, "inputs": ASSUMPTION}
    write_json(
        out / "budget.json",
        {**head, "plans": {k: f[k]["costs"] for k in ("fund", "forty", *CASES)}, "summary": both(f["fund"]["costs"])},
    )
    write_json(out / "quarterly_plan.json", {**head, "plans": {k: f[k]["plan"] for k in ("fund", *CASES)}})
    write_json(out / "sensitivity.json", {**head, **f["sensitivity"]})
    write_json(out / "acquisition.json", {**head, **f["acquisition"]})
    write_json(
        out / "organization.json",
        {
            **head,
            "models": f["organization"],
            "learning": s25_org.learning(),
            "team_health": s25_org.team_health(p.cover()),
        },
    )
    write_json(out / "critical_services.json", {**head, "services": p.critical_services()})
    write_json(out / "acceptance.json", {**head, "checks": s25_scenarios.acceptance(p)})
    write_json(out / "scenarios_observed.json", s25_scenarios.run_all())
    if story is not None:
        write_json(out / "timeline.json", {"stage": 25, "label": "synthetic · measured", "steps": story})
    write_csv(out / "skills_matrix.csv", s25_org.skills_matrix())
    write_csv(out / "workforce_forecast.csv", forecast(f))


def has_run(p: Planner) -> bool:
    return p.db.count("decision_rights") > 0


def demo(path: Path | None = None) -> dict[str, Any]:
    """Run Stage 25 on the shared database. It adds its own rows and changes none of the other stages'."""
    from meridian.stages import s25_export, s25_scenarios

    up, p = load_upstream(), open_planner(path)
    try:
        if has_run(p):
            raise RuntimeError("Stage 25 has already run on this database. Rebuild the stages with "
                               "`python -m meridian demo`.")
        seed(p.db, up)
        story = play(p)
        reports(p, story)
        manifest = s25_export.write(p, up)
        checks, seen = s25_scenarios.acceptance(p), s25_scenarios.run_all()
        return {
            "acceptance": f"{sum(c['passed'] for c in checks)} of {len(checks)}",
            "scenarios": f"{seen['passed']} of {seen['total']}",
            "steps": len(story),
            "records": sum(f["count"] for f in manifest["files"]),
            "summary": f"{up_to(p)} seats cost {both(p.result(p.base_id())['costs'])}",
            "fixture_inputs": len(up["fixture_inputs"]),
        }
    finally:
        p.db.close()


__all__ = ["UPSTREAM", "demo", "load_upstream", "open_planner", "reports", "seed"]
