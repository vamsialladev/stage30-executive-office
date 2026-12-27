"""The Stage 30 run from start to finish: both shocks once, a challenged saving, a second version, a crisis, and a company to buy."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from meridian import paths
from meridian.core import revision
from meridian.core.db import Database
from meridian.core.money import fmt
from meridian.stages import s23_pipeline
from meridian.stages.s27_pipeline import refused
from meridian.stages.s30_board import in_case
from meridian.stages.s30_inputs import DISCLOSURE, MEASURED, NOT_A_JOB, config, read_all, watch_list
from meridian.stages.s30_office import STARTS, Board, asset, ensure
from meridian.stages.s30_scenarios import people
from meridian.stages.s30_units import divisions

DUPLICATE = "FIN-300002"


def open_office(path: Path | None = None, **kw: Any) -> Board:
    return Board(s23_pipeline.open_store(path or paths.db_path()), **kw)


def has_run(db: Database) -> bool:
    ensure(db)
    return db.one("SELECT 1 FROM benefits WHERE benefit_id = 'BEN-300001'") is not None


def fresh(db_path: Path | None = None) -> int:
    """For a live demo: the headlines are there and nobody has recommended anything."""
    s = open_office(db_path)
    try:
        if has_run(s.db):
            raise RuntimeError("Stage 30 has already run on this database. Run `python -m meridian reset` first.")
        s.set_up()
        return len(s.dataset()["headlines"])
    finally:
        s.db.close()


def decide_twice(s: Board) -> dict[str, Any]:
    """Version 1 is challenged before the vote. The CFO withdraws one saving, version 1 is out of date, and version 2 is approved."""
    p = people()
    first = s.recommend(p["caio"], "demo:v1", "The list after the cut, with both shocks counted once")["version"]
    own = refused(lambda: s.decide(p["caio"], "demo:own", first, "approved", "I wrote it myself"))
    before = s.dataset()["headlines"]["H-09"]["value"]
    c = s.challenge(p["board"], "demo:challenge", DUPLICATE, "This invoice carries the date of last year")
    early = refused(lambda: s.decide(p["board"], "demo:early", first, "approved", "The rest looks right"))
    s.answer(p["cfo"], "demo:withdraw", c["challenge_id"], "withdrawn", "The invoice belongs to FY2026, so this year saved nothing with it")
    stale = refused(lambda: s.decide(p["board"], "demo:stale", first, "approved", "The rest looks right"))
    second = s.recommend(p["caio"], "demo:v2", "The same list, without the saving that the CFO withdrew")["version"]
    again = [s.dataset()["headlines"]["H-09"]["value"] for _ in range(3)]
    s.decide(p["board"], "demo:ok", second, "approved", "The totals open down to the records, and the dissent is on the page")
    return {"first": first, "second": second, "own_approval": own, "approval_during_the_challenge": early, "approval_of_the_old_version": stale, "challenge_id": c["challenge_id"],
            "savings_before_minor": before, "savings_after_minor": again[-1], "after_three_recalculations_minor": again}


def crisis_and_purchase(s: Board) -> dict[str, Any]:
    p, day = people(), "2027-01-07"
    s.open_crisis(p["recovery"], "demo:crisis", config()["crisis"]["what"])
    says = {
        "staff": ("One customer got a wrong reason for a large refund. The assistant may only draft now", "Whether other customers got one too", f"{day}T13:00"),
        "customers": ("One letter gave a wrong reason. No money was taken. A person checks every refund", "Whether your letter is right. You can ask, and a person answers", f"{day}T17:00"),
        "board": ("The assistant is on drafting only. The head of the desk leads, with a named deputy", "The number of wrong letters, and what the correction costs", f"{day}T18:00"),
    }
    for who, (known, unknown, at) in says.items():
        s.message(p["recovery"], f"demo:tell-{who}", who, known, unknown, at)
    early = refused(lambda: s.start_integration(p["director"], "demo:early-start", "The new team is ready"))
    s.close_crisis(p["recovery"], "demo:close", "Every letter was read again, and the one customer has a new answer")
    later = refused(lambda: s.start_integration(p["director"], "demo:later-start", "The crisis is over"))
    x = s.strategy()
    return {"crisis": s.crisis(), "start_during_the_crisis": early, "start_after_the_crisis": later, "waiting_for": s.integration()["waiting_for"], "acquisition": x["acquisition"], "facts": x["facts"]}


def demo(db_path: Path | None = None) -> dict[str, Any]:
    from meridian.stages import s30_audit, s30_decisions, s30_export, s30_scenarios

    s = open_office(db_path)
    try:
        if has_run(s.db):
            raise RuntimeError("Stage 30 has already run on this database. Rebuild with `python -m meridian demo`.")
        inputs = read_all()
        if inputs[21]["state"] == "unavailable" or inputs[27]["state"] == "unavailable":
            raise RuntimeError(f"There is no portfolio to put before the board. {inputs[21]['why'] or inputs[27]['why']}")
        rev, p, c = revision.code_revision(), people(), config()
        s.set_up()
        shock = s.shock(p["caio"], c["ceilings_minor"]["after"], 7500)
        r: dict[str, Any] = {"shock": {"scenario_id": shock["scenario_id"], **shock["compare"]}, "divisions": divisions()}
        first = s.dataset()
        r["story"] = decide_twice(s)
        s30_decisions.store_evidence(s, r, rev)
        r["scenarios"] = s30_scenarios.run_all()
        s.retire(p["caio"], "demo:retire", "AST-220302", "Payments operations manager (simulated)", "2027-06-30", "It overlaps with the work of the payment assistant")
        r["crisis"] = crisis_and_purchase(s)
        r["dataset"], r["packs"], r["strategy"] = s.dataset(), s.packs(), s.strategy()
        r["first_dataset_id"] = first["dataset_id"]
        s30_decisions.record(s, r)
        note = {"disclosure": DISCLOSURE, "roles": NOT_A_JOB}
        for name, body in {
            "board": {k: r["dataset"][k] for k in ("dataset_id", "headlines", "gaps", "items", "stages", "integrated")} | note,
            "combined_shock": {**r["shock"], **note}, "divisions": {**r["divisions"], "by_division": r["dataset"]["by_division"], "label": "synthetic · unverified (assumption)", **note},
            "story": {**r["story"], "label": MEASURED, **note}, "crisis_and_purchase": {**r["crisis"], "retirements": [{**x, "name": asset(inputs, x["asset_id"])["name"]} for x in s.retirements()], "label": MEASURED, **note},
            "automation": {**r["strategy"]["automation"], **note}, "watch_list": {"rows": watch_list(), **note}, "scenarios_observed": r["scenarios"],
        }.items():
            s23_pipeline.write_json(paths.reports(30) / f"{name}.json", body)
        r["audit"] = s30_audit.run(r["dataset"], s.now(), ours=False)
        s23_pipeline.write_json(paths.reports(30) / "audit.json", r["audit"])
        r["manifest"] = s30_export.write(s, r, rev, inputs)
        return r
    finally:
        s.db.close()


def audit() -> dict[str, Any]:
    """The same check at any time. It needs no database: without one, the headlines are left out."""
    from meridian.stages import s30_audit
    d, now = None, STARTS
    if paths.db_path().exists():
        s = open_office()
        try:
            if has_run(s.db):
                d, now = s.dataset(), s.now()
        finally:
            s.db.close()
    return s30_audit.run(d, now)


def summary(r: dict[str, Any]) -> list[str]:
    c, t, d, a = r["shock"], r["story"], r["dataset"], r["audit"]["count"]
    x, y = in_case(c, "before"), in_case(c, "both")
    states = [h["state"] for h in d["headlines"].values()]
    return [
        f"Both shocks in one variant, {c['scenario_id']}: the outlook goes from {fmt(x['outlook_minor'], 0)} to {fmt(y['outlook_minor'], 0)}, and the five-year value falls by {fmt(-c['five_year_change_minor'], 0)}",
        f"The price rise is one ledger entry ({', '.join(c['price_rise_entries'])}). Counted twice, the outlook would be {fmt(c['if_counted_twice_minor'], 0)}",
        f"Savings with an invoice: {fmt(t['savings_before_minor'], 0)}. After one challenge: {fmt(t['savings_after_minor'], 0)}. Version {t['second']} is approved and version {t['first']} stays readable",
        f"{states.count('integrated')} of {len(states)} headlines are integrated. {len(d['gaps'])} gaps are on every page",
        f"Audit: {a['ok']} checks ok, {a['gap']} with gaps, {a['failed']} failed",
    ]


__all__ = ["audit", "demo", "fresh", "has_run", "open_office", "people", "summary"]
