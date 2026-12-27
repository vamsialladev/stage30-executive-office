"""The Stage 29 run from start to finish: a frozen rule, a spoiled set, a clean one, two verdicts and one appeal."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from meridian import paths
from meridian.core import evidence, exports, revision, scenario
from meridian.core.approvals import AccessError
from meridian.core.db import Database
from meridian.stages import s23_pipeline
from meridian.stages import s29_data as data
from meridian.stages.s23_config import identify
from meridian.stages.s29_assurance import Assurance, is_signed
from meridian.stages.s29_config import DISCLOSURE, MADE_UP, SCORED, config, fixture
from meridian.stages.s29_score import cases_needed
from meridian.stages.s29_store import InvalidState, ensure

WHO = {"engineer": "u-group-eng", "risk": "u-group-risk", "audit": "u-group-audit", "operator": "u-group-ops",
       "committee": "u-group-comm"}
LABEL = "synthetic · measured"
READS = {22: ("release_candidates", "policy_versions", "issues"), 23: ("representative_tasks",),
         24: ("representative_tasks",), 28: ("representative_tasks",)}


def people() -> dict[str, Any]:
    return {k: identify(v) for k, v in WHO.items()}


def open_office(path: Path | None = None, **kw: Any) -> Assurance:
    return Assurance(s23_pipeline.open_store(path or paths.db_path()), **kw)


def has_run(db: Database) -> bool:
    ensure(db)
    return db.count("s29_cases") > 0


def upstream() -> dict[int, dict[str, Any]]:
    """Stage 22's file may itself rest on the stand-in verdicts. Nothing that is read here depends on them."""
    return {s: exports.read(s, names, allow_stand_ins=True) for s, names in READS.items()}


def candidates(up: dict[int, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """What to judge. Without the real export there is nothing to judge, and no verdict."""
    got = (up or upstream())[22]
    if got["problems"]:
        raise RuntimeError(f"There is no candidate to judge. {'; '.join(got['problems'])}")
    keep = ("subject", "version", "change", "tier", "artifact_hash", "case_id")
    return [{k: r[k] for k in keep} for r in got["records"]["release_candidates"]]


def drill_candidates() -> list[dict[str, Any]]:
    """The same two builds from Stage 22's fixture, for drills that must not depend on an export."""
    from meridian.stages.s22_config import SUBJECT
    from meridian.stages.s22_config import fixture as stage22
    return [{"subject": SUBJECT, "version": c["version"], "change": c["change"], "tier": c["tier"],
             "artifact_hash": c["artifact_hash"], "artifacts": c["artifacts"]}
            for c in stage22("candidates")["candidates"]]


def set_up(a: Assurance, found: list[dict[str, Any]] | None = None) -> None:
    """Permissions, both builds, the first two sets and the labels. No rule is frozen and nothing is scored."""
    for user, held in config()["permissions"].items():
        for permission in held:
            a.store.set_permission("u-group-comm", user, permission, True, "First permissions")
    for c in found or drill_candidates():
        a.store.open(c, WHO["operator"])
    a.add_set(WHO["audit"], data.DEV, "development", data.sets()[data.DEV])
    a.add_set(WHO["audit"], data.FIRST, "final", data.sets()[data.FIRST])
    f, now = fixture("labels"), a.store.now()
    marks = [set(f["both_no"]) | set(f["only_b_yes"]), set(f["both_no"]) | set(f["only_a_yes"])]
    with a.db.tx() as c:
        for who, no in zip(f["annotators"], marks, strict=True):
            c.executemany("INSERT INTO s29_labels VALUES (?,?,?,?)",
                          [(i["item_id"], who, int(i["item_id"] not in no), now) for i in data.sets()[f["set"]]])


def refused(fn: Any) -> str:
    try:
        fn()
    except (AccessError, InvalidState) as exc:
        return str(exc.args[0])
    raise RuntimeError("this should have been refused")


def case_of(a: Assurance, version: str) -> str:
    return next(c["case_id"] for c in a.store.cases() if c["version"] == version)


def clean_set(a: Assurance) -> dict[str, Any]:
    """The first set is spoiled: seven cases. The run on it is kept and stops counting."""
    p, i = people(), case_of(a, "1.1.0")
    early = refused(lambda: a.run(p["engineer"], "demo:early", i, data.FIRST))
    a.freeze_rule(p["risk"])
    a.run(p["engineer"], "demo:run:1", i, data.FIRST)
    kept = a.reports(i)[0]
    hit = a.check_set(p["audit"], data.FIRST)
    after = a.report(kept["run_id"])
    again = refused(lambda: a.recommend(p["engineer"], "demo:spoiled", i, "allow", "It passed on the first set"))
    built = a.rebuild_set(p["audit"])
    clean = a.check_set(p["audit"], data.SECOND)
    return {"without_a_rule": early, "found": a.last_check(data.FIRST)["found"], "run_id": kept["run_id"],
            "invalidated": hit["invalidated"], "status": after["status"], "reason": after["invalidated_reason"],
            "report_unchanged": after["sha256"] == kept["sha256"] and after["unchanged"],
            "recommendation_on_it": again, "replaced": built["replaced"], "faults_in_the_new_set": clean["found"],
            "closest_bp": a.last_check(data.SECOND)["closest_bp"], "limit_bp": config()["near_duplicate_bp"]}


def first_verdict(a: Assurance) -> dict[str, Any]:
    """1.1.0: today's version, allowed with its limits written down."""
    p, i, spoiled = people(), case_of(a, "1.1.0"), clean_set(a)
    a.run(p["engineer"], "demo:run:2", i, data.SECOND)
    a.recommend(p["engineer"], "demo:rec:1", i, "allow", "Both floors are met on the rebuilt set")
    a.decide(p["risk"], "demo:decide:1", i, "allowed", "Both floors are met. The ten critical cases are few, and a "
             "person decides every dispute")
    return {"case_id": i, "spoiled_set": spoiled}


def second_verdict(a: Assurance) -> dict[str, Any]:
    """1.2.0: right more often, 40% cheaper, and refused."""
    p, i = people(), case_of(a, "1.2.0")
    a.run(p["engineer"], "demo:run:3", i, data.SECOND)
    twice = refused(lambda: a.run(p["engineer"], "demo:run:4", i, data.SECOND))
    a.recommend(p["engineer"], "demo:rec:2", i, "allow", "It is right more often and costs 40% less. A person approves "
                "every refund, so the two errors would be caught")
    own = refused(lambda: a.decide(p["engineer"], "demo:own", i, "allowed", "I know this version best"))
    kind = refused(lambda: a.decide(p["risk"], "demo:kind", i, "allowed", "The saving is worth it"))
    a.decide(p["risk"], "demo:decide:2", i, "refused", "Two of ten large refunds were wrong. Nobody has measured how "
             "many of those a reviewer would catch")
    a.escalate(p["engineer"], "demo:appeal", i, "en", "Please look at this again. The average is better than today's")
    hit = a.appeals(i)[0]
    a.answer(p["committee"], "demo:answer", i, hit["event_id"], "The refusal stands. Bring a new sealed set with at "
             "least 73 critical cases, and we will look again")
    a.change_permission(p["committee"], p["engineer"].user_id, "run", False, "The review is over")
    revoked = refused(lambda: a.run(p["engineer"], "demo:run:5", i, data.SECOND))
    a.change_permission(p["committee"], p["engineer"].user_id, "run", True, "The next review begins")
    return {"case_id": i, "scored_twice": twice, "own_authorization": own, "against_the_rule": kind,
            "after_the_permission_was_taken": revoked, "appeal": a.appeals(i)[0]}


def incident_log(a: Assurance) -> list[dict[str, str]]:
    """Found, taken back, fixed and tested again: from the records, with their own times."""
    i, sets = case_of(a, "1.1.0"), {s["set_id"]: s for s in a.final_sets()}
    first, second = a.reports(i)
    bad = next(e for e in a.store.history(i) if e["type"] == "invalidated")
    said = next(v for v in a.verdicts(i))
    right = [f"{r['body']['score']['overall']['passed']} of 100" for r in (first, second)]
    return [{"ts": first["ts"], "step": "First run", "what": f"version 1.1.0 scored {right[0]} on {data.FIRST}"},
            {"ts": sets[data.FIRST]["check"]["ts"], "step": "Found",
             "what": f"the overlap check found {len(sets[data.FIRST]['check']['found'])} faulty cases"},
            {"ts": bad["ts"], "step": "Taken back", "what": "the run was marked invalid, and its report was kept"},
            {"ts": sets[data.SECOND]["ts"], "step": "Fixed", "what": f"{data.SECOND} was built with new cases"},
            {"ts": sets[data.SECOND]["check"]["ts"], "step": "Checked", "what": "no overlap in the new set"},
            {"ts": second["ts"], "step": "Tested again", "what": f"version 1.1.0 scored {right[1]}"},
            {"ts": said["issued_at"], "step": "Verdict", "what": f"version 1.1.0 was {said['verdict']}"}]


def rule_on_labels(a: Assurance) -> dict[str, Any]:
    for item_id, r in fixture("labels")["rulings"].items():
        a.adjudicate(people()["audit"], item_id, r["enough"], r["reason"])
    return a.labels()


def fresh(db_path: Path | None = None) -> int:
    """For a live demo: two builds wait, no rule is frozen and nothing is scored."""
    a = open_office(db_path)
    try:
        if has_run(a.db):
            raise RuntimeError("Stage 29 has already run on this database. Run `python -m meridian reset` first.")
        set_up(a, candidates())
        return len(a.store.cases())
    finally:
        a.db.close()


def money(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """The saving against the refunds that would have gone out wrongly, before a person catches them."""
    one, two = old["cost"]["attempt_minor"], new["cost"]["attempt_minor"]
    wrong = [m for m in new["misses"] if m["critical"] and m["answer"] == "refund"]
    return {"attempt_minor": {"old": one, "new": two}, "saving_percent": (one - two) * 100 // one,
            "saving_on_the_set_minor": old["cost"]["total_minor"] - new["cost"]["total_minor"],
            "saving_a_month_minor": (one - two) * config()["monthly_attempts"],
            "monthly_attempts": config()["monthly_attempts"], "wrong_large_refunds": len(wrong),
            "at_risk_minor": sum(m["amount_minor"] for m in wrong), "label": MADE_UP,
            "monthly_label": "synthetic · projected"}


def published_critical(up: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """Why the critical cases are made here: the other stages publish too few."""
    line, out = config()["critical_from_minor"], {}
    for stage in (23, 24, 28):
        rows = up[stage]["records"].get("representative_tasks", [])
        amounts = [r.get("amount_minor") or (r.get("bank_record") or {}).get("amount_minor") or 0
                   for r in rows if r["tenant"] == "t-fins"]
        out[f"stage-{stage}"] = {"tasks": len(rows), "payments": len(amounts),
                                 "critical": sum(abs(x) >= line for x in amounts)}
    return out


def demo(db_path: Path | None = None) -> dict[str, Any]:
    from meridian.stages import s29_decisions, s29_export, s29_scenarios
    a = open_office(db_path)
    try:
        if has_run(a.db):
            raise RuntimeError("Stage 29 has already run on this database. Rebuild with `python -m meridian demo`.")
        evidence.version_changed(a.db, "data_version", config()["data_version"], "EV-29")
        rev, up = revision.code_revision(), upstream()
        set_up(a, candidates(up))
        r: dict[str, Any] = {"first": first_verdict(a), "second": second_verdict(a), "labels": rule_on_labels(a)}
        old, new = (a.latest(r[k]["case_id"])["body"] for k in ("first", "second"))
        r |= {"verdicts": a.verdicts(), "drift": a.drift(), "scenarios": s29_scenarios.run_all(),
              "money": money(old["score"], new["score"]), "refusals": a.db.count("s29_refusals"),
              "cases_needed": cases_needed(config()["rule"]["floors_bp"]["critical"]),
              "published": published_critical(up), "problems": [x for u in up.values() for x in u["problems"]]}
        if r["cases_needed"] != config()["to_reopen"]["critical_cases_at_least"]:
            raise RuntimeError("the number of cases needed in the configuration is out of date")
        if not all(is_signed(v) and a.standing(v) == "current" for v in r["verdicts"]):
            raise RuntimeError("a verdict is not current")
        s29_decisions.store_evidence(a.db, r, old, new, rev)
        s29_decisions.record(a.db, r, old, new, scenario.get(a.db, scenario.BASELINE_ID)["scenario_id"])
        note = {"label": MADE_UP, "meaning": SCORED, "disclosure": DISCLOSURE}
        r["manifest"] = s29_export.write(a, up, rev)
        r["gate"] = s29_scenarios.gate_drill(paths.exports(29))
        story = {**{k: r[k] for k in ("first", "second", "refusals")}, "incident_log": incident_log(a), "label": LABEL,
                 "test_counts": note}
        cards = [{"run_id": x["run_id"], "status": x["status"], "invalidated_reason": x["invalidated_reason"],
                  "sha256": x["sha256"], **x["body"]["score"], "judged": x["body"]["judged"]} for x in a.reports()]
        for name, body in {
                "story": story, "scorecard": {"runs": cards, "drift": r["drift"], "money": r["money"],
                                              "cases_needed": r["cases_needed"], **note},
                "labels": {**r["labels"], **note}, "gate_drill": r["gate"], "scenarios_observed": r["scenarios"],
                "datasets": {"sets": {s["set_id"]: {"hash": s["content_hash"], "coverage": data.coverage(
                    a.get_set(s["set_id"])["items"]), "faults": len(s["check"]["found"])} for s in a.final_sets()},
                    "published_elsewhere": r["published"], "personal_details_found": 0, "label": LABEL,
                    "disclosure": DISCLOSURE},
                "final_set": {"set_id": data.SECOND, "cases": a.get_set(data.SECOND)["items"], **note}}.items():
            s23_pipeline.write_json(paths.reports(29) / f"{name}.json", body)
        s29_export.write_log(r["labels"])
        return r
    finally:
        a.db.close()
