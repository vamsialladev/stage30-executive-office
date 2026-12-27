"""The Stage 22 run from start to finish: inventory, two versions, one incident, two tools, one retirement."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from meridian import paths
from meridian.core import evidence, labels, revision, scenario
from meridian.core.approvals import AccessError
from meridian.core.db import Database
from meridian.stages import s22_applicability, s22_inputs, s23_pipeline
from meridian.stages.s22_config import candidate, config, fixture
from meridian.stages.s22_release import Governance
from meridian.stages.s22_store import InvalidState, ensure
from meridian.stages.s23_config import identify

WHO = {"engineer": "u-group-eng", "risk": "u-group-risk", "audit": "u-group-audit", "operator": "u-group-ops",
       "committee": "u-group-comm"}
LABEL = "synthetic · measured"
MADE_UP = {"label": labels.label("synthetic", "unverified", labels.ASSUMPTION),
           "meaning": "made-up counts, not the accuracy of a real model"}
BOT, HELP = "AST-220006", "AST-220007"


def people() -> dict[str, Any]:
    return {k: identify(v) for k, v in WHO.items()}


def open_office(path: Path | None = None, **kw: Any) -> Governance:
    return Governance(s23_pipeline.open_store(path or paths.db_path()), **kw)


def has_run(db: Database) -> bool:
    ensure(db)
    return db.count("s22_assets") > 0


def set_up(g: Governance, up: dict[int, dict[str, Any]] | None = None) -> None:
    """Policy, decision rights, inventory, rights and the rows of the notes. Version 1.1.0 is not submitted yet."""
    f, p = fixture("inventory"), people()
    g.set_policy(p["committee"], config()["policy"]["version"], "First release policy")
    for kind, user in config()["decision_rights"].items():
        g.assign(p["committee"].user_id, kind, user)
    for a in f["assets"] + (s22_inputs.assets(up) if up else []):
        g.inventory.put(p["operator"].user_id, a, "First inventory")
    for r in f["rights"]:
        g.record_right(p["engineer"], r["asset_id"], r["status"], r["basis"], r["until"])
    now = g.store.now()
    with g.db.tx() as c:
        c.executemany("INSERT INTO s22_rows VALUES (?,?,?)",
                      [(r["row_id"], r["asset_id"], s22_inputs.ago(now, r["age_days"])) for r in f["rows"]])


def submit(g: Governance, version: str, rev: str = "drill") -> str:
    body, t = candidate(version), fixture("candidates")
    case_id = g.submit(people()["engineer"], f"demo:submit:{version}", body)["case_id"]
    g.record_test(people()["engineer"], version, f"s22-payment-{version}", rev=rev, test_set=t["test_set"],
                  **t["tests"][version])
    return case_id


def restore_rights(g: Governance) -> None:
    r = fixture("inventory")["restored"]
    g.record_right(people()["engineer"], r["asset_id"], r["status"], r["basis"], r["until"])


def approve(g: Governance, version: str = "1.1.0") -> str:
    """The short way to an approved version, for drills and tests."""
    case_id = submit(g, version)
    restore_rights(g)
    g.validate(people()["engineer"], case_id, f"demo:check:{version}")
    g.review(people()["risk"], case_id, f"demo:approve:{version}", "approved", "Rights, test and verdict checked")
    return case_id


def refused(fn: Any) -> str:
    try:
        fn()
    except (AccessError, InvalidState) as exc:
        return str(exc.args[0])
    raise RuntimeError("this should have been refused")


def first_version(g: Governance, rev: str) -> dict[str, Any]:
    """1.1.0: blocked, approved by somebody else, released, paused by an incident, and back."""
    p, t = people(), fixture("candidates")
    i = submit(g, "1.1.0", rev)
    blocked = g.validate(p["engineer"], i, "demo:check:1")
    why = [x["text"] for x in g.view(p["risk"], i)["checks"] if x["key"] in blocked["open"]]
    restore_rights(g)
    ready = g.validate(p["engineer"], i, "demo:check:2")
    own = refused(lambda: g.review(p["engineer"], i, "demo:own", "approved", "I built it and it works"))
    g.review(p["risk"], i, "demo:approve", "approved", "Rights, test and verdict checked against the records")
    g.release(p["operator"], i, "demo:release")
    x = t["incident"]
    hit = g.open_incident(p["operator"], "demo:incident", i, x["severity"], x["source"], x["text"])
    paused = g.store.state(i)
    early = refused(lambda: g.close_incident(p["risk"], hit["incident_id"], "demo:early", "Looks fine again"))
    f = next(f for f in g.findings() if f["incident_id"] == hit["incident_id"])
    g.resolve_finding(p["engineer"], f["finding_id"], t["fix"]["cause"], t["fix"]["fix"])
    untested = refused(lambda: g.close_incident(p["risk"], hit["incident_id"], "demo:untested", "The fix is in"))
    g.record_test(p["engineer"], "1.1.0", "s22-payment-1.1.0-retest", rev=rev, test_set=t["test_set"],
                  **t["tests"]["retest"])
    g.close_incident(p["risk"], hit["incident_id"], "demo:close", "Fixed, tested again, and the customers were told")
    g.resume(p["operator"], i, "demo:resume")
    return {"case_id": i, "version": "1.1.0", "blocked_by": blocked["open"], "blocked_why": why,
            "after_the_right": ready["state"], "own_approval": own, "after_the_incident": paused,
            "early_close": early, "close_without_a_test": untested, "state": g.store.state(i)}


def second_version(g: Governance, rev: str) -> dict[str, Any]:
    """1.2.0 passes the same test and is refused, because its assurance verdict says no."""
    p = people()
    i = submit(g, "1.2.0", rev)
    open_ = g.validate(p["engineer"], i, "demo:check:b")["open"]
    tried = refused(lambda: g.review(p["risk"], i, "demo:try", "approved", "The test passed and it costs less"))
    g.review(p["risk"], i, "demo:refuse", "refused", "The critical cases miss their floor. "
             "A lower price does not change that")
    return {"case_id": i, "version": "1.2.0", "blocked_by": open_, "approval_tried": tried, "state": g.store.state(i),
            "verdict": next(r for r in g.verdicts()["records"] if r["version"] == "1.2.0")}


def other_work(g: Governance) -> dict[str, Any]:
    """A tool nobody approved, a tool that was taken in properly, and one retirement."""
    p, inv = people(), g.inventory
    a = inv.report_tool(p["operator"], "demo:tool:a", "Free note summarizer", "Shortens dispute notes", ["AST-220003"])
    b = inv.report_tool(p["operator"], "demo:tool:b", "Payment date finder", "Finds the date of a payment",
                        ["AST-220004"])
    for case, last, note in ((a, "removed", "Notes left the bank with no contract. Access is closed"),
                             (b, "onboarded", "Runs inside the bank, on data with a current right")):
        for step, said in (("limited", "Only test data until this is looked at"),
                           ("investigated", "Checked what it reads and where the data goes"),
                           ("guidance_sent", "Staff were told what they may use, and whom to ask"), (last, note)):
            inv.step_tool(p["audit"], case["case_id"], f"demo:{case['case_id']}:{step}", step, said)
    archive = fixture("inventory")["archive"]["answers"]
    f = g.open_finding(p["audit"], BOT, "minor", "Two answers of the bot are out of date")
    early = refused(lambda: inv.retire(p["operator"], BOT, "demo:retire:early", archive, True))
    inv.drop_dependency(p["operator"], HELP, BOT, "The help page now shows a phone number")
    g.resolve_finding(p["operator"], f["finding_id"], "Nobody owned the answers", "The answers go away with the bot")
    done = inv.retire(p["operator"], BOT, "demo:retire", archive, True)
    return {"tools": {x["body"]["name"]: g.store.state(x["case_id"]) for x in g.store.cases("tool")},
            "retired_too_early": early, "retirement": done}


def fresh(db_path: Path | None = None) -> int:
    """For a live demo: the inventory and the policy are there, and nobody has submitted a version."""
    g = open_office(db_path)
    try:
        if has_run(g.db):
            raise RuntimeError("Stage 22 has already run on this database. Run `python -m meridian reset` first.")
        set_up(g, s22_inputs.upstream())
        return len(g.inventory.all())
    finally:
        g.db.close()


def demo(db_path: Path | None = None) -> dict[str, Any]:
    from meridian.stages import s22_decisions, s22_export, s22_scenarios
    g = open_office(db_path)
    try:
        if has_run(g.db):
            raise RuntimeError("Stage 22 has already run on this database. Rebuild with `python -m meridian demo`.")
        evidence.version_changed(g.db, "data_version", config()["data_version"], "EV-22")
        rev, up = revision.code_revision(), s22_inputs.upstream()
        set_up(g, up)
        r = {"first": first_version(g, rev), "second": second_version(g, rev), "other": other_work(g),
             "verdict_source": {k: g.verdicts()[k] for k in ("source", "simulated_only")},
             "refusals": g.db.count("s22_refusals"), "scenarios": s22_scenarios.run_all(),
             "drill": s22_scenarios.pause_drill(),
             "applicability": s22_applicability.check(fixture("applicability")["rows"], g.store.now()[:10]),
             "problems": [x for u in up.values() for x in u["problems"]]}
        s22_decisions.store_evidence(g.db, r, rev)
        s22_decisions.record(g.db, r, scenario.get(g.db, scenario.BASELINE_ID)["scenario_id"])
        for name, body in {"release_story": {**{k: r[k] for k in ("first", "second", "verdict_source")}, "label": LABEL,
                                             "test_counts": MADE_UP},
                           "other_work": {**r["other"], "refusals": r["refusals"], "label": LABEL},
                           "pause_drill": r["drill"], "scenarios_observed": r["scenarios"],
                           "applicability": {"rows": r["applicability"]}}.items():
            s23_pipeline.write_json(paths.reports(22) / f"{name}.json", body)
        s22_export.write_lists(g)
        r["manifest"] = s22_export.write(g, r, up, rev)
        return r
    finally:
        g.db.close()
