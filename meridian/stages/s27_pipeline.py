"""The Stage 27 run from start to finish: a choice, a stress test in which nothing fits, and one open question."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from meridian import paths
from meridian.core import evidence, exports, revision, runs, scenario
from meridian.core.approvals import AccessError
from meridian.core.db import Database
from meridian.core.money import fmt
from meridian.stages import s23_pipeline, s25_config
from meridian.stages import s27_capacity as capacity
from meridian.stages.s23_config import identify
from meridian.stages.s27_config import DISCLOSURE, MADE_UP, MEASURED, PROJECTED, SOFTWARE, config
from meridian.stages.s27_costs import break_even_share, energy, payback
from meridian.stages.s27_office import InvalidState, Serving, ensure
from meridian.stages.s27_sourcing import scorecard, to_csv
from meridian.stages.s27_workload import benchmark, workload

WHO = {
    "platform": "u-etec-platform",
    "cfo": "u-etec-cfo",
    "cto": "u-etec-cto",
    "ops": "u-etec-ops",
    "hospitality": "u-hosp-2",
}


def people() -> dict[str, Any]:
    return {k: identify(v) for k, v in WHO.items()}


def open_office(path: Path | None = None, **kw: Any) -> Serving:
    return Serving(s23_pipeline.open_store(path or paths.db_path()), **kw)


def has_run(db: Database) -> bool:
    ensure(db)
    return db.count("s27_tariffs") > 0


def refused(fn: Any) -> str:
    try:
        fn()
    except (AccessError, InvalidState) as exc:
        return str(exc.args[0])
    raise RuntimeError("this should have been refused")


def choose_today(s: Serving) -> dict[str, Any]:
    p, base = people(), scenario.GROUP_ID
    best = refused(lambda: s.recommend(p["platform"], "demo:f", base, "F", 0, "It costs less and has the best average"))
    i = s.recommend(p["platform"], "demo:d", base, "D", 0, "The cheapest way that is good enough")["case_id"]
    own = refused(lambda: s.decide(p["platform"], "demo:own", i, "approved", "I know the platform best"))
    s.decide(p["cfo"], "demo:ok", i, "approved", "It is good enough and inside the budget")
    return {"case_id": i, "cheaper_model": best, "own_approval": own, "booked": len(s.entries(base))}


def stress(s: Serving) -> dict[str, Any]:
    """Prices up 75% and the budget down 20%. The recommendation waits for the CFO: it asks for real money."""
    p, x = people(), config()["stress"]
    first = s.what_if(p["cfo"], **x)
    s.what_if(p["cfo"], **x)
    sid = first["scenario_id"]
    short = refused(lambda: s.recommend(p["platform"], "demo:e0", sid, "E", 0, "It is almost inside the budget"))
    i = s.recommend(
        p["platform"],
        "demo:e",
        sid,
        "E",
        first["short_by_minor"],
        "The only way back under control that keeps the quality floor",
    )["case_id"]
    change = s.entries(sid)
    return {
        "scenario_id": sid,
        "case_id": i,
        "without_the_money": short,
        "ledger_changes": len(change),
        "change_minor": sum(e["amount_minor"] for e in change),
        "entry_id": change[0]["entry_id"],
    }


def disagree(s: Serving) -> dict[str, Any]:
    p = people()
    s.dispute(p["hospitality"], "demo:dispute", "We send few long requests. Why do we pay by the number of tasks?")
    s.answer(
        p["cto"],
        "demo:answer",
        s.disputes()[0]["event_id"],
        "Tasks are the only count we have for all three "
        "products. We will add the size of a request when it is measured.",
    )
    return s.disputes()[0]


def seats(change_minor: int, move_minor: int) -> dict[str, Any]:
    """What it means for Stage 25: the calls are inside its $1.8M line for cloud and vendors."""
    c = {k: v["value"] for k, v in s25_config.config()["inputs"].items()}
    ceiling = c["allocation_minor"] * (10_000 - c["reserve_bp"]) // 10_000
    seat, vendors = c["loaded_comp_minor"] + c["training_minor"], config()["vendor_line_minor"]

    def fit(extra: int) -> int:
        return (ceiling - vendors - extra) // seat

    return {
        "today": fit(0),
        "after_the_price_rise": fit(change_minor),
        "after_moving_to_local": fit(move_minor),
        "whole_line_up_75_percent": fit(vendors * 3 // 4),
        "seat_minor": seat,
        "label": PROJECTED,
    }


def record_runs(s: Serving, bench: dict[str, Any], rev: str) -> list[dict[str, Any]]:
    out = []
    for n, a in enumerate(bench["arms"], 1):
        x = a["overall"]
        out.append(
            runs.record(
                s.db,
                {
                    "run_id": f"RUN-27000{n}",
                    "code_revision": rev,
                    "dataset_version": bench["workload"]["hash"][:16],
                    "split": "held_out",
                    "model": "none, plain Python" if a["measured"] else "simulated, no model was called",
                    "configuration": {"arm": a["name"]},
                    "attempts": x["of"],
                    "errors": x["of"] - x["right"],
                    "cost": 0,
                    "latency_p50": None,
                    "latency_p95": None,
                    "environment": SOFTWARE,
                },
                stage=27,
                subject=f"payment-matching/{a['arm']}",
                ts=s.now(),
            )
        )
    return out


def fresh(db_path: Path | None = None) -> int:
    """For a live demo: the first price list is there and nobody has recommended anything."""
    s = open_office(db_path)
    try:
        if has_run(s.db):
            raise RuntimeError("Stage 27 has already run on this database. Run `python -m meridian reset` first.")
        s.set_up()
        return len(config()["options"])
    finally:
        s.db.close()


def demo(db_path: Path | None = None) -> dict[str, Any]:
    from meridian.stages import s27_decisions, s27_export, s27_scenarios

    s = open_office(db_path)
    try:
        if has_run(s.db):
            raise RuntimeError("Stage 27 has already run on this database. Rebuild with `python -m meridian demo`.")
        rev = revision.code_revision()
        s.set_up()
        evidence.version_changed(s.db, "data_version", s.data_version(), "EV-27")
        goal = dict(config()["outage"]["goal"])
        tasks = exports.read(23, ("representative_tasks",))
        if tasks["problems"]:
            raise RuntimeError(f"There is no shared workload. {'; '.join(tasks['problems'])}")
        if s.floor()["simulated_only"]:
            raise RuntimeError(f"There is no quality floor from Stage 29. {'; '.join(s.floor()['problems'])}")
        r: dict[str, Any] = {
            "today": s.options(),
            "choice": choose_today(s),
            "stress_test": stress(s),
            "dispute": disagree(s),
        }
        r["after"] = s.options(r["stress_test"]["scenario_id"])
        old, new = (next(o for o in r["after"]["options"] if o["option"] == k) for k in ("D", "E"))
        now = next(o for o in r["today"]["options"] if o["option"] == "D")
        once, alder = config()["one_time_move_minor"]["E"], config()["sourcing"]["offers"][0]
        leave, reserve = alder["exit_cost_minor"], alder["reserved_capacity_minor"]
        r |= {
            "move": payback(old["total_minor"], new["total_minor"], once)
            | {"months_x10_with_exit_cost": payback(old["total_minor"], new["total_minor"], once + leave)["months_x10"],
               "exit_cost_minor": leave},
            "seats": seats(r["stress_test"]["change_minor"], new["total_minor"] - now["total_minor"]),
            "outage": {
                "goal": goal,
                "by_hand": capacity.people_by_hand(),
                "drills": [capacity.drill(goal, reserved) for reserved in (True, False)],
            },
            "capacity": capacity.forecast(),
            "sourcing": scorecard(),
            "energy": energy(),
            "shares": s.shares(),
            "bench": benchmark(workload(tasks["records"]["representative_tasks"])),
            "scenarios": s27_scenarios.run_all(),
        }
        held = r["bench"]["workload"]["held_out"]
        r["share"] = {
            "planned_bp": config()["options"]["D"]["api_share_bp"],
            "break_even_bp": break_even_share(),
            "in_the_benchmark_bp": r["bench"]["undecided_by_rules"] * 10_000 // held,
            "undecided": r["bench"]["undecided_by_rules"],
            "of": held,
            "reserve_minor": reserve,
            "with_reserve_minor": now["total_minor"] + reserve,
            "lead_minor": new["total_minor"] - now["total_minor"],
            "lead_with_reserve_minor": new["total_minor"] - now["total_minor"] - reserve,
            "break_even_with_reserve_bp": break_even_share(extra_minor=reserve),
        }
        r["shares_of_the_change"] = change_shares(r["stress_test"]["change_minor"])
        least = config()["benchmark"]["least_critical_held_out"]
        if r["bench"]["workload"]["critical_held_out"] < least:
            raise RuntimeError(f"the workload needs at least {least} critical held-out tasks")
        r["runs"] = record_runs(s, r["bench"], rev)
        s27_decisions.store_evidence(s, r, rev)
        s27_decisions.record(s, r)
        r["manifest"] = s27_export.write(s, r, tasks, rev)
        note = {"label": PROJECTED, "inputs": MADE_UP, "disclosure": DISCLOSURE}
        for name, body in {
            "options": {
                "today": r["today"],
                "after_the_shock": r["after"],
                "move_to_local": r["move"],
                "effect_on_stage_25": r["seats"],
                "share_sent_out": r["share"],
                **note,
            },
            "story": {
                **{k: r[k] for k in ("choice", "stress_test", "dispute")},
                "disclosure": DISCLOSURE,
                "label": MEASURED,
            },
            "allocation": {"approved_plan": r["shares"], "price_change": r["shares_of_the_change"], **note},
            "outage": {**r["outage"], "disclosure": DISCLOSURE},
            "capacity_forecast": {**r["capacity"], "disclosure": DISCLOSURE},
            "sourcing": {**r["sourcing"], "disclosure": DISCLOSURE},
            "energy": r["energy"],
            "benchmark": {**r["bench"], "environment": SOFTWARE, "disclosure": DISCLOSURE},
            "scenarios_observed": r["scenarios"],
        }.items():
            s23_pipeline.write_json(paths.reports(27) / f"{name}.json", body)
        (paths.reports(27) / "sourcing.csv").write_text(to_csv(r["sourcing"]), encoding="utf-8", newline="\n")
        return r
    finally:
        s.db.close()


def change_shares(minor: int) -> dict[str, Any]:
    from meridian.stages.s27_costs import allocate

    return allocate({"api_calls": minor}, config()["products"])


def summary(r: dict[str, Any]) -> list[str]:
    t, a, m = r["today"], r["after"], r["stress_test"]
    b = {x["arm"]: x for x in r["bench"]["arms"]}
    return [
        f"Today: option {t['choice']} at {fmt(t['least_budget_minor'], 0)} is the cheapest that is good enough",
        f"Prices up 75%, budget down 20%: {len(a['works'])} options fit. The least that works is "
        f"{fmt(a['least_budget_minor'], 0)}, {fmt(a['short_by_minor'], 0)} more than the budget",
        f"The price rise is in the ledger {m['ledger_changes']} time: {fmt(m['change_minor'], 0)}",
        f"Same {b['rules']['overall']['of']} held-out payments: rules {b['rules']['overall']['right']} right, "
        f"local classifier {b['local']['overall']['right']}, both {b['rules_local']['overall']['right']} (measured)",
    ]


__all__ = ["demo", "fresh", "has_run", "open_office", "people", "summary"]
