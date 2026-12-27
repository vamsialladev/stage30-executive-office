"""The Stage 24 run from start to finish: import the disputes, work them, break things, recover, measure, export."""

from __future__ import annotations

import csv
import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from meridian import paths
from meridian.core import evidence
from meridian.core.approvals import Identity
from meridian.core.db import Database, reset
from meridian.core.events import ActionKeyConflict
from meridian.core.ids import payload_hash
from meridian.stages import s23_pipeline, s24_inputs, s24_store
from meridian.stages.s23_cases import InvalidState
from meridian.stages.s23_config import identify
from meridian.stages.s24_config import DISPUTE_AGENT, LEGACY_AGENT, LOYALTY_AGENT, config
from meridian.stages.s24_desk import Desk, Refused, SimulatedCrash, WritesPaused
from meridian.stages.s24_provider import Provider, ProviderUnavailable
from meridian.stages.s24_recovery import reconcile, recover

WHO = {"a1": "u-analyst-1", "a2": "u-analyst-2", "r1": "u-reviewer-1", "r2": "u-reviewer-2", "op": "u-operator-1",
       "risk": "u-risk-1", "h1": "u-hosp-1", "h2": "u-hosp-2"}


def people() -> dict[str, Any]:
    return {k: identify(v) for k, v in WHO.items()}


def open_desk(path: Path | None = None, **kw: Any) -> Desk:
    """The store, the provider's own file and the agents. Safe to call on every start."""
    return desk_for(s23_pipeline.open_store(path or paths.db_path()), **kw)


def desk_for(db: Database, **kw: Any) -> Desk:
    s24_store.ensure(db)
    evidence.version_changed(db, "data_version", config()["data_version"], "EV-24")
    return Desk(db, Provider(paths.provider_path(db.path)), **kw)


def clear_provider(path: Path | None) -> None:
    """Only a new demo does this: receipts of an earlier one do not belong to it. Opening the app never deletes a
    receipt, because after a lost database the receipts are what is left to recover from."""
    db = s23_pipeline.open_store(path or paths.db_path())
    try:
        if not has_run(db):
            reset(paths.provider_path(db.path))
    finally:
        db.close()


def close(desk: Desk) -> None:
    desk.provider.close()
    desk.db.close()


def set_up(desk: Desk, disputes: list[dict[str, Any]], allowance_minor: int | None = None,
           daily_limit_minor: int | None = None, may_send: bool = True) -> None:
    """Register the three agents, retire the old one and open the cases. An agent starts by drafting only, so testing
    how it sends takes a risk officer's switch, which stays on record."""
    p = people()
    for spec in config()["agents"]:
        if allowance_minor is not None and spec["agent_id"] == DISPUTE_AGENT:
            spec = {**spec, "monthly_allowance_minor": allowance_minor}
        if daily_limit_minor is not None and spec["agent_id"] == DISPUTE_AGENT:
            spec = {**spec, "daily_refund_limit_minor": daily_limit_minor}
        desk.registry.register(p["op"] if spec["tenant"] == p["op"].tenant
                               else Identity("svc-setup", "Setup", "service", spec["tenant"]), spec)
    desk.registry.retire(p["op"], LEGACY_AGENT,
                         next(a["retired_because"] for a in config()["agents"] if a["agent_id"] == LEGACY_AGENT))
    if may_send:
        desk.registry.set_mode(p["risk"], DISPUTE_AGENT, "may_send", "Simulated test of sending. No real money moves")
    for d in disputes:
        desk.open_case(d)


@contextmanager
def sandbox(allowance_minor: int | None = None, daily_limit_minor: int | None = None, may_send: bool = True,
            **kw: Any) -> Iterator[Desk]:
    """A throwaway desk for one drill: same agents, same cases, its own files. The main database is not touched."""
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        desk = open_desk(Path(tmp) / "drill.db", **kw)
        try:
            set_up(desk, s24_inputs.disputes(s24_inputs.load()) + s24_inputs.hospitality(), allowance_minor,
                   daily_limit_minor, may_send)
            desk.registry.delegate(people()["a1"], DISPUTE_AGENT, 168)
            yield desk
        finally:
            close(desk)


def refundable(desk: Desk, n: int, below: int = 100000) -> list[str]:
    """The first cases that policy lets the agent propose, all small enough for one approval under either policy."""
    rows = [c["case_id"] for c in desk.list(identify(WHO["a1"]))
            if c["reason"] == "no_settlement_found" and c["value_minor"] < below]
    return rows[:n]


def approve(desk: Desk, case_id: str, who: Any, reason: str = "No settlement and no split payment found",
            ) -> dict[str, Any]:
    v = desk.view(who, case_id)
    return desk.approve(who, case_id, v["request"]["action_key"], v["request"]["payload_hash"], reason, checked=True,
                        evidence_hash=v["evidence_hash"])


def key_at_provider(desk: Desk, who: Any, case_id: str, **typed: Any) -> dict[str, Any]:
    """Stands in for the provider's own screen, where a person keys in a refund with the action key as its reference.
    The app has no part in this step: it only looks for the receipt afterwards."""
    case = desk.authorized(who, case_id, "analyst", "operator")
    if desk.by_hand(case) != who.user_id:
        raise InvalidState("say first that you will send it")
    last, p = desk._last_send(case)["payload"], {**desk.request(case)["payload"], **typed}
    try:
        return desk.provider.refund(tenant=case["tenant"], action_key=desk.key(case_id), case_id=case_id, payload=p,
                                    payload_hash=payload_hash(p), approvals=last["approvals"],
                                    policy_version=last["policy_version"], ts=desk.registry.tick())
    except ProviderUnavailable as exc:
        raise WritesPaused("The provider's screen does not answer. Nothing was sent.") from exc


def send(desk: Desk, case_id: str, who: Any, **changed: Any) -> dict[str, Any]:
    p = {**desk.view(who, case_id)["request"]["payload"], **changed}
    return desk.execute(who, case_id, desk.key(case_id), p["amount_minor"], p["account_ref"], p["currency"])


def truth_of(d: dict[str, Any], truth: dict[str, Any]) -> str:
    """The kind of case in the answer key. Only the demo script and the scoring read it; the agent never does."""
    return next((truth[r]["kind"] for r in d["evidence"]["records"] if r in truth), "unknown")


def play(desk: Desk, disputes: list[dict[str, Any]], truth: dict[str, Any]) -> dict[str, Any]:
    """Two scripted days. Reviewers use the answer key, so this shows the paths and not how good a real reviewer is."""
    p = people()
    a1, a2, r1, r2, op, risk, h1 = (p[k] for k in ("a1", "a2", "r1", "r2", "op", "risk", "h1"))
    refused: list[dict[str, Any]] = []

    def expect(what: str, case_id: str, err: type[BaseException], fn: Any) -> None:
        try:
            fn()
        except err as exc:
            refused.append({"what": what, "case_id": case_id, "answer": str(exc), "ts": desk.clock.now()})
            return
        raise AssertionError(f"{what} should have been refused")

    kinds = {d["case_id"]: truth_of(d, truth) for d in disputes}
    can = [d["case_id"] for d in disputes if d["reason"] in config()["eligible"]]
    split = [c for c in can if kinds[c] == "partial_noref"]
    good = [c for c in can if c not in split]
    first, early, later, waiting = good[:8], good[8:11], good[11:17], good[17:]
    during_outage = waiting[-1]
    second_analyst = set(later[-2:]) | {d["case_id"] for d in disputes if d["case_id"] not in can[:]} & {
        d["case_id"] for d in disputes[1::4]}

    desk.registry.delegate(a1, DISPUTE_AGENT, 168)
    desk.registry.delegate(a2, DISPUTE_AGENT, 30)
    desk.registry.delegate(h1, LOYALTY_AGENT, 168)
    for d in disputes:
        if d["case_id"] != during_outage:
            desk.start(a2 if d["case_id"] in second_analyst else a1, d["case_id"])
    for d in s24_inputs.hospitality():
        desk.start(h1, d["case_id"], LOYALTY_AGENT)

    # Before any approval: nothing moves, whoever asks.
    expect("refund before approval", first[0], Refused, lambda: send(desk, first[0], a1))
    expect("another division reads the case", first[0], Exception, lambda: desk.view(h1, first[0]))

    # The reviewer looks for payments settled in two parts, which the agent cannot see.
    for i, c in enumerate(split):
        v = desk.view(r1, c)["request"]
        if v["payload"]["amount_minor"] >= 200000:  # the first reviewer misses it; the second person catches it
            approve(desk, c, r1)
            desk.decline(risk, c, v["action_key"], "Two settlements add up to this payment, so nothing is owed")
        else:
            desk.decline(r1 if i % 2 else r2, c, v["action_key"],
                         "Two settlements add up to this payment, so nothing is owed")

    appealed, revised = first[1], first[2]
    desk.decline(r1, appealed, desk.key(appealed), "The remittance date is missing from the file")
    desk.appeal(a1, appealed, "The customer sent the remittance advice")
    full = desk.view(a1, revised)["request"]["payload"]["amount_minor"]
    approve(desk, revised, r1)
    desk.revise(a1, revised, desk.key(revised), full - 1500, "A $15.00 bank fee was already returned")
    expect("refund on an approval for the old amount", revised, Refused, lambda: send(desk, revised, a1))
    for c in first:
        approve(desk, c, r2, "I confirmed the earlier payment in the bank records" if c == first[0]
                else "No settlement and no split payment found")
        send(desk, c, a1)
    replays = 0
    for c in first:
        for _ in range(3):
            replays += send(desk, c, a1)["replayed"]
    expect("same key, different amount", first[0], ActionKeyConflict,
           lambda: send(desk, first[0], a1, amount_minor=full + 1))

    for c in early:
        approve(desk, c, r1)
    desk.clock.tick(14 * 60)
    for c in later:
        approve(desk, c, r2)

    # The provider pays the first one, then our worker dies before it can write that down.
    crashed, paused = later[0], later[1]

    def die(point: str) -> None:
        if point == "after_provider":
            raise SimulatedCrash(point)

    desk.fault = die
    try:
        send(desk, crashed, op)
        raise AssertionError("the crash did not happen")
    except SimulatedCrash:
        pass
    crashed_at = desk.clock.now()
    desk = Desk(desk.db, desk.provider, worker="worker-2")
    desk.provider.switch(False)
    expect("refund while the provider is down", paused, WritesPaused, lambda: send(desk, paused, op))
    expect("recovery while the provider is down", crashed, WritesPaused, lambda: recover(desk, op))
    desk.start(a1, during_outage)  # reads carry on from the imported records
    desk.clock.tick(24 * 60)
    desk.provider.switch(True)
    timeline = recover(desk, op)

    # A person works two of the exceptions. The agent could not have done this for itself.
    by_code = {e["case_id"]: e["codes"] for e in timeline["manual_exceptions"]}
    expired = next(c for c, codes in by_code.items() if codes == ["approval_expired"])
    undelegated = next(c for c, codes in by_code.items() if "delegation_expired" in codes)
    approve(desk, expired, r2, "Checked again after the outage: still no settlement")
    send(desk, expired, a1)
    desk.registry.delegate(a2, DISPUTE_AGENT, 24)
    send(desk, undelegated, a2)
    for c in (crashed, expired, undelegated):  # the provider's queue delivers old messages twice
        replays += send(desk, c, op)["replayed"]
    again = recover(desk, op)
    desk.registry.set_mode(risk, DISPUTE_AGENT, "drafts_only", "The test of sending is over. The decision is open")
    return {"timeline": timeline, "second_recovery": {k: again[k] for k in (
        "recovered_from_receipt", "sent_again", "duplicate_effects", "stop_conditions")},
        "crash": {"case_id": crashed, "crashed_at": crashed_at}, "replays": replays, "refused": refused,
        "worked_by_a_person": [expired, undelegated], "reconciliation": reconcile(desk, op),
        "wrong_proposals": split, "proposals": can, "desk": desk}


def load_truth() -> dict[str, Any]:
    return json.loads((paths.FEEDS / "ground_truth.json").read_text(encoding="utf-8"))


def has_run(db: Database) -> bool:
    return bool(db.one("SELECT 1 FROM sqlite_master WHERE name = 'agents'")) and db.count("agents") > 0


def fresh(db_path: Path | None = None, daily_limit_minor: int | None = None) -> int:
    """For a live demo: the disputes have arrived and the agents are registered, but nobody has started work."""
    clear_provider(db_path)
    desk = open_desk(db_path)
    try:
        disputes = s24_inputs.disputes(s24_inputs.load())
        set_up(desk, disputes + s24_inputs.hospitality(), daily_limit_minor=daily_limit_minor)
        return len(disputes)
    finally:
        close(desk)


def demo(db_path: Path | None = None) -> dict[str, Any]:
    """Run Stage 24 on the database that Stage 23's demo just built. It writes the reports and the export."""
    from meridian.core import revision
    from meridian.stages import s24_business_case, s24_decisions, s24_drills, s24_export, s24_metrics, s24_scenarios
    clear_provider(db_path)
    desk = open_desk(db_path)
    try:
        if has_run(desk.db):
            raise RuntimeError("Stage 24 has already run on this database. Rebuild both stages with "
                               "`python -m meridian demo`.")
        up = s24_inputs.load()
        disputes, truth = s24_inputs.disputes(up), load_truth()
        set_up(desk, disputes + s24_inputs.hospitality())
        run = play(desk, disputes, truth)
        desk = run["desk"]
        p = people()
        amounts = {d["case_id"]: d["value_minor"] for d in disputes}
        scenario_id = s24_business_case.store_scenario(desk.db)["scenario_id"]
        metrics = s24_metrics.build(desk, p["op"], p["h1"], run)
        small = [c for c in run["proposals"] if amounts[c] < 10000]
        r = {"metrics": metrics, "business_case": s24_business_case.build(metrics, run, amounts, scenario_id),
             "acceptance": s24_drills.run(s24_drills.ACCEPTANCE), "scenarios": s24_scenarios.run_all(),
             "recovery_drills": s24_drills.run(s24_drills.RECOVERY),
             "below_100": {"count": len(small), "amount_minor": sum(amounts[c] for c in small)}}
        rev = revision.code_revision()
        s24_decisions.store_evidence(desk.db, r, rev)
        s24_decisions.record(desk.db, r, scenario_id)
        s24_decisions.record_finance(desk.db, r, scenario_id)
        kinds = {d["case_id"]: truth_of(d, truth) for d in disputes}
        reports = {"workflow_metrics": {**metrics, "refused_requests": run["refused"],
                                        "reconciliation": run["reconciliation"]},
                   "business_case": r["business_case"], "acceptance": r["acceptance"],
                   "recovery_drills": r["recovery_drills"], "scenarios_observed": r["scenarios"],
                   "recovery_timeline": {"entries": s24_export.timeline(run), **{k: run["timeline"][k] for k in (
                       "began_at", "ended_at", "minutes", "recovered_from_receipt", "sent_again", "manual_exceptions",
                       "unresolved", "stop_conditions")}, "second_recovery": run["second_recovery"],
                       "label": s24_metrics.LABEL},
                   "spending": s24_metrics.spending(desk),
                   "permissions": {"agents": s24_metrics.permissions(desk), "people": s24_metrics.people_permissions()}}
        for name, body in reports.items():
            s23_pipeline.write_json(paths.reports(24) / f"{name}.json", body)
        with (paths.reports(24) / "permission_matrix.csv").open("w", encoding="utf-8", newline="") as fh:
            out = csv.DictWriter(fh, list(reports["permissions"]["agents"][0]), lineterminator="\n")
            out.writeheader()
            out.writerows(reports["permissions"]["agents"])
        manifest = s24_export.write(s24_export.build(desk, r, run, kinds), up, rev)
        return {"results": r, "manifest": manifest, "upstream": up["status"], "play": {
            k: v for k, v in run.items() if k != "desk"}}
    finally:
        close(desk)
