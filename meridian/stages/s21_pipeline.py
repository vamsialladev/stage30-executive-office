"""The Stage 21 run from start to finish: a pilot that loses money, a cut from $50M to $35M, and an appeal."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from meridian import paths
from meridian.core import evidence, revision
from meridian.core.db import Database
from meridian.core.money import fmt
from meridian.stages import s23_pipeline
from meridian.stages.s21_config import DISCLOSURE, MEASURED, PROJECTED, config, serving_costs, volumes
from meridian.stages.s21_finance import check_claim, irr, lowest_use_bp, npv, payback_months, pilot, with_monthly_counts
from meridian.stages.s21_office import Office, ensure
from meridian.stages.s21_portfolio import (
    below_zero,
    best_by_value,
    fewer_people,
    needed_first,
    other_weights,
    proposals,
    roadmap,
)
from meridian.stages.s23_config import identify
from meridian.stages.s27_pipeline import refused

WHO = {
    "caio": "u-group-caio",
    "committee": "u-group-invest",
    "director": "u-group-program",
    "reviewer": "u-group-benefits",
    "board": "u-group-board",
    "commerce": "u-como-2",
}


def people() -> dict[str, Any]:
    return {k: identify(v) for k, v in WHO.items()}


def open_office(path: Path | None = None, **kw: Any) -> Office:
    return Office(s23_pipeline.open_store(path or paths.db_path()), **kw)


def has_run(db: Database) -> bool:
    ensure(db)
    return db.one("SELECT 1 FROM benefits WHERE benefit_id = 'BEN-210001'") is not None


def cut(s: Office) -> dict[str, Any]:
    """The cut, who may approve it, and why the third best proposal cannot be saved alone."""
    p = people()
    v = s.what_if(p["caio"], config()["ceilings_minor"]["after"])
    i = s.recommend(p["caio"], "demo:cut", v["scenario_id"], "Fund what fits, from the top of the list")["case_id"]
    own = refused(lambda: s.decide(p["caio"], "demo:own", i, 1, "approved", "I wrote it myself"))
    alone = refused(lambda: s.override(p["committee"], "demo:alone", i, "P-06", "fund", "It is third on the list", "2027-04-07"))
    s.decide(p["committee"], "demo:ok", i, 1, "approved", "The rule is the same for everybody")
    return {"case_id": i, "scenario_id": v["scenario_id"], "own_approval": own, "forecasting_alone": alone, "view": v}


def appeal(s: Office, case_id: str) -> dict[str, Any]:
    p = people()
    s.appeal(p["commerce"], "demo:appeal", case_id, "P-06", "It is third on the list. Fund it alone and we find the data ourselves.")
    s.answer(p["board"], "demo:answer", case_id, s.appeals(case_id)[0]["event_id"], "stands",
             "Without the shared platform it has no stock data to work on. Both come back in year two.")
    return s.appeals(case_id)[0]


def count_twice(s: Office) -> str:
    """Somebody records the pilot's hours again, in other capitals."""
    return refused(lambda: s.add_benefit(people()["director"], "demo:twice", "Hotel operations director (simulated)", "time_released",
                                         "Hotel Staff Assistant", "Hours released", "Hotel staff who use it"))


def fresh(db_path: Path | None = None) -> int:
    """For a live demo: the proposals are ranked and nobody has recommended anything."""
    s = open_office(db_path)
    try:
        if has_run(s.db):
            raise RuntimeError("Stage 21 has already run on this database. Run `python -m meridian reset` first.")
        s.set_up()
        return len(s.view()["rows"])
    finally:
        s.db.close()


def examples() -> dict[str, Any]:
    """Two sets of flows with answers that anybody can check."""
    a, b = [-100_000_000] + [30_000_000] * 5, [-10_000, 23_000, -13_200]
    return {
        "steady": {"flows_minor": a, "npv_minor": npv(a, 1000), "payback_months": payback_months(a), **irr(a)},
        "two_rates": {"flows_minor": b, "npv_at_10_percent": npv(b, 1000), "npv_at_20_percent": npv(b, 2000), **irr(b)},
    }


def demo(db_path: Path | None = None) -> dict[str, Any]:
    from meridian.stages import s21_decisions, s21_export, s21_scenarios

    s = open_office(db_path)
    try:
        if has_run(s.db):
            raise RuntimeError("Stage 21 has already run on this database. Rebuild with `python -m meridian demo`.")
        serving, counted = serving_costs(), volumes()
        if problems := serving["problems"] + counted["problems"]:
            raise RuntimeError(f"There are no costs or counts to work with. {'; '.join(problems)}")
        rev, p, c = revision.code_revision(), people(), config()
        s.set_up()
        evidence.version_changed(s.db, "data_version", s.inputs(serving), "EV-21")
        before = s.view()
        first = cut(s)
        after = first.pop("view")
        risen = s.what_if(p["caio"], c["ceilings_minor"]["after"], serving["rise_bp"])
        r: dict[str, Any] = {
            "before": before, "after": after, "after_with_price_rise": risen, "cut": first, "appeal": appeal(s, first["case_id"]),
            "duplicate_benefit": count_twice(s), "bridge": s.bridge(), "bridge_at_half": s.bridge(cash_bp=5000),
            "claim": check_claim(**c["claim"]),
            "review": s.hold_review(p["reviewer"], "demo:q1", 1, "No invoice, statement or payroll record has reached us"),
            "platform_first": needed_first(serving, after["ceiling_minor"], "P-06"), "weights": other_weights(serving),
            "best_by_value": best_by_value(serving, after["ceiling_minor"]), "best_without_platform": best_by_value(serving, after["ceiling_minor"], ("P-06", "P-07")),
            "funded_below_zero": below_zero(after), "monthly": with_monthly_counts(), "monthly_at_half": with_monthly_counts(5000), "lowest_use_bp": lowest_use_bp(),
            "roadmap": roadmap(serving, after["ceiling_minor"]),
            "fewer_people": fewer_people(serving, 1, 200, c["ceilings_minor"]["before"]),
            "volumes": counted, "serving": serving, "examples": examples(), "scenarios": s21_scenarios.run_all(),
        }
        r["price_rise"] = {
            "entry_ids": serving["rise_entry_ids"], "by_proposal": serving["rise_minor"],
            "a_year_minor": sum(serving["rise_minor"].values()), "net_minor": risen["net_minor"] - after["net_minor"],
            "npv_minor": risen["npv_minor"] - after["npv_minor"],
            "same_proposals": [x["state"] for x in risen["rows"]] == [x["state"] for x in after["rows"]], "label": PROJECTED}
        s21_decisions.store_evidence(s, r, rev)
        s21_decisions.record(s, r)
        r["manifest"] = s21_export.write(s, r, rev)
        note = {"disclosure": DISCLOSURE, "label": PROJECTED}
        adoption = {"departments": c["departments"], "months_active": c["months_active"], "eligible": c["pilot"]["people"],
                    "at_30_percent": pilot(3000)}
        for name, body in {
            "portfolio": {"before": before, "after": after, "after_with_price_rise": {k: v for k, v in risen.items() if k != "rows"},
                          "price_rise": r["price_rise"], "platform_first": r["platform_first"], "best_by_value": r["best_by_value"],
                          "best_without_platform": r["best_without_platform"], "funded_below_zero": r["funded_below_zero"], "other_weights": r["weights"], "fewer_people": r["fewer_people"], **note},
            "pilot": {"bridge": r["bridge"], "at_50_percent_cash": r["bridge_at_half"], "with_monthly_counts": r["monthly"],
                      "with_monthly_counts_at_50_percent": r["monthly_at_half"], "lowest_use_bp": r["lowest_use_bp"], "claim": r["claim"], "review": r["review"], **note},
            "adoption": {**adoption, "disclosure": DISCLOSURE, "label": "synthetic · unverified (assumption)"},
            "roadmap": {**r["roadmap"], **note},
            "discounting": {**r["examples"], "disclosure": DISCLOSURE, "label": MEASURED},
            "story": {"cut": first, "appeal": r["appeal"], "duplicate_benefit": r["duplicate_benefit"], "disclosure": DISCLOSURE, "label": MEASURED},
            "scenarios_observed": r["scenarios"],
        }.items():
            s23_pipeline.write_json(paths.reports(21) / f"{name}.json", body)
        return r
    finally:
        s.db.close()


def summary(r: dict[str, Any]) -> list[str]:
    f = r["platform_first"]
    a, b, g, x = r["before"], r["after"], r["bridge"], r["price_rise"]
    p6 = next(y for y in b["rows"] if y["id"] == "P-06")
    return [
        f"Pilot: {g['hours']:,} hours are worth {fmt(g['time_value_minor'], 0)}, which is not cash. Modelled cash is "
        f"{fmt(g['modelled_cash_minor'], 0)}, so the first year returns {g['roi_bp'] / 100:g}%. Verified cash: {g['verified']}",
        f"From {fmt(a['ceiling_minor'], 0)} to {fmt(b['ceiling_minor'], 0)}: {a['count']['funded']} funded, then {b['count']['funded']}. "
        f"{len(b['loses'])} lose their money",
        f"{p6['id']} {p6['name']} is number {p6['rank']} and loses. {p6['why']}",
        f"Funding {' and '.join(f['first'])} first would stop {len(f['stops'])} others and be worth {fmt(f['npv_change_minor'], 0)} more over five "
        "years. The rule ranks by points, so this is a choice for the committee",
        f"The best list by value alone would be worth {fmt(r['best_by_value']['npv_change_minor'], 0)} more, and {fmt(r['best_without_platform']['npv_change_minor'], 0)} more without P-06 and P-07",
        f"With the monthly counts of users, the pilot returns {r['monthly']['roi_bp'] / 100:g}% in the first year, and {r['monthly_at_half']['roi_bp'] / 100:g}% if half of the time became cash",
        f"Stage 27's price rise is used once ({', '.join(x['entry_ids'])}): {fmt(x['a_year_minor'], 0)} a year, "
        f"{fmt(x['npv_minor'], 0)} over five years",
    ]


__all__ = ["demo", "fresh", "has_run", "open_office", "people", "proposals", "summary"]
