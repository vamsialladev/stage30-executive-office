"""The shared code: the list of stages, logs, scenarios, evidence, ledger and evaluation runs."""

from __future__ import annotations

import json
import sqlite3
import threading

import pytest
from jsonschema import Draft202012Validator
from test_core import TS, ev, event, make_case

from meridian import cli, paths
from meridian.core import events, evidence, ledger, runs, scenario
from meridian.core.approvals import TenantViolation, require_tenant
from meridian.core.db import Database
from meridian.stages import index
from meridian.stages.s23_config import identities
from meridian.web import server

GROUP = paths.CONFIG / "group.json"


# 1. One list of stages

def test_every_stage_in_the_list_can_be_loaded():
    numbers = [s.number for s in index.STAGES]
    # The order is the order they run in: Stage 22 reads what Stage 28 published.
    assert len(numbers) == len(set(numbers)) and numbers[:2] == [23, 24]
    for s in index.STAGES:
        assert callable(index.function(s.demo)) and (s.snapshot is None or callable(index.function(s.snapshot)))
        assert callable(index.function(f"{s.scenarios}:run_all"))
        if s.web:
            m = server.WEB[s.number]
            assert m.PREFIX.startswith("/") and all(callable(getattr(m, f)) for f in ("api", "page", "site"))
    with pytest.raises(ValueError, match="no stage 99"):
        index.get(99)


def test_an_address_belongs_to_this_stage_or_to_nobody():
    assert server.owner_of(f"{server.OWN.PREFIX}/queue") is server.OWN
    assert server.owner_of(f"{server.OWN.PREFIX}x") is None and server.owner_of("/") is None


def test_a_new_stage_needs_only_one_entry(monkeypatch):
    ran = []
    monkeypatch.setattr(cli, "demo_23", lambda: ran.append(23))
    monkeypatch.setattr(cli, "demo_24", lambda: ran.append(24))
    monkeypatch.setattr(cli, "demo_99", lambda: ran.append(99), raising=False)
    extra = index.Stage(99, "Test", "meridian.cli:demo_99", "x:y", "x")
    monkeypatch.setattr(cli, "STAGES", (*index.STAGES[:2], extra))
    assert cli.main(["demo"]) == 0 and ran == [23, 24, 99]
    assert cli.main(["demo", "--stage", "99"]) == 0 and ran[-1] == 99 and len(ran) == 4


def test_a_failed_stage_stops_the_demo(monkeypatch):
    ran = []
    monkeypatch.setattr(cli, "demo_23", lambda: 1)
    monkeypatch.setattr(cli, "demo_24", lambda: ran.append(24))
    assert cli.main(["demo"]) == 1 and ran == []


# 2. Logs

def ops(db, key="k1", case="OPS-1", payload=None, log="ops_events"):
    return events.append(db, tenant="t-como", case_id=case, action_key=key, actor="u", ts=TS, state="s", type_="t",
                         payload=payload or {}, log=log)


def test_new_logs_have_their_own_numbers_and_are_append_only(db):
    seen = {event(db, make_case(db)).event["event_id"]}
    for log in events.SHARED_LOGS:
        events.ensure(db, log)
        events.ensure(db, log)
        first = ops(db, log=log).event
        assert ops(db, log=log).replayed and first["event_id"] not in seen
        assert first["event_id"] == f"EVT-{events.LOGS[log] + 1:06d}"
        seen.add(first["event_id"])
        for sql in (f"UPDATE {log} SET state = 'x'", f"DELETE FROM {log}"):
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                db.conn.execute(sql)
    with pytest.raises(events.ActionKeyConflict):
        ops(db, payload={"x": 2})
    for log in ("case_events", "agent_events", "x; DROP TABLE cases"):
        with pytest.raises(ValueError):
            events.ensure(db, log)


def test_two_threads_with_one_key_leave_one_event(db):
    events.ensure(db, "ops_events")
    got = []
    threads = [threading.Thread(target=lambda: got.append(ops(db).replayed)) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(got) == [False] + [True] * 7 and db.count("ops_events") == 1


# 3. The group scenario

def test_group_scenario_is_a_child_of_the_baseline_and_carries_the_shared_levers(db, base):
    g = scenario.store_group(db, GROUP, TS)
    assert g["parent_id"] == scenario.BASELINE_ID and g["division"] == "Group office"
    assert {k: g[k] for k in scenario.SAME_AS_BASELINE} == {k: base[k] for k in scenario.SAME_AS_BASELINE}
    schema = json.loads((paths.CONTRACTS / "scenario.schema.json").read_text(encoding="utf-8"))
    both = {"portfolio_ceiling_minor": 3_500_000_000, "vendor_price_change_bp": 7500}
    v = scenario.variant(db, scenario.GROUP_ID, both, TS)
    assert not [e.message for s in (g, v) for e in Draft202012Validator(schema).iter_errors(s)]
    assert v["parent_id"] == scenario.GROUP_ID and v["assumptions"]["funded_seats"] == 39
    assert scenario.variant(db, scenario.GROUP_ID, dict(reversed(both.items())), TS)["scenario_id"] == v["scenario_id"]
    assert scenario.get(db, scenario.BASELINE_ID)["assumptions"] == base["assumptions"]
    assert scenario.store_group(db, GROUP, TS) == g


@pytest.mark.parametrize("change", [{"period": "FY2028"}, {"currency": "EUR"}, {"boundary": "x"}, {"seed": 1},
                                    {"parent_id": None}, {"scenario_id": "SCN-X"}])
def test_group_scenario_refuses_another_basis(db, tmp_path, change):
    f = tmp_path / "group.json"
    f.write_text(json.dumps(json.loads(GROUP.read_text(encoding="utf-8")) | change), encoding="utf-8")
    with pytest.raises(scenario.ScenarioError):
        scenario.store_group(db, f, TS)


# 4. The group office

def test_group_people_belong_to_no_division():
    group = [i for i in identities().values() if i.tenant == "t-group"]
    assert len({i.user_id for i in group}) == len(group) >= 3
    assert not {i.role for i in group} & {"analyst", "reviewer", "product", "operator", "risk_officer", "customer"}
    for who in group:
        for tenant in ("t-fins", "t-hosp", "t-etec", "t-como"):
            with pytest.raises(TenantViolation):
                require_tenant(who, tenant)


# 5. Evidence

def test_evidence_id_holds_one_result(db):
    evidence.store(db, ev(1))
    evidence.store(db, ev(1))
    with pytest.raises(evidence.EvidenceError, match="new ID"):
        evidence.store(db, ev(1, numerator=2))
    evidence.version_changed(db, "data_version", "d2")
    with pytest.raises(evidence.EvidenceError, match="new ID"):
        evidence.store(db, ev(1, data_version="d2"))
    evidence.store(db, ev(1))  # storing the old result again does not make it current
    kept = evidence.get(db, "EV-000001")
    assert (kept["validity"], kept["numerator"]) == ("invalidated", 1)


# 6. The ledger

def observed(db, n, amount, type_="cash_saved", **kw):
    ledger.add_benefit(db, benefit_id=f"BEN-{n:06d}", owner="Ops lead", initiative_id="INI-000001", type_=type_,
                       process=f"p{n}", metric="m", population="all", period="FY2027")
    ledger.add_entry(db, {"entry_id": f"FIN-{n:06d}", "benefit_id": f"BEN-{n:06d}", "owner": "Ops lead",
                          "period": "FY2027", "amount_minor": amount, "currency": "USD", "unit": "cents",
                          "cost_category": "x", "kind": "observation", "evidence_id": f"EV-{n:06d}",
                          "status": "measured", "scenario_id": scenario.BASELINE_ID} | kw)


def verified(db, type_="cash_saved", now=TS):
    return ledger.verified_total(db, scenario_id=scenario.BASELINE_ID, type_=type_, now=now)


def test_verified_total_drops_a_withdrawn_saving_and_keeps_the_entry(db):
    evidence.store(db, ev(1))
    evidence.store(db, ev(2))
    observed(db, 1, 73_000_000)
    observed(db, 2, 42_000_000)
    observed(db, 3, 5)  # no evidence record at all
    evidence.store(db, ev(4))
    observed(db, 4, 7, type_="time_released")
    observed(db, 5, 9, kind="forecast", status="projected", evidence_id="EV-000001")
    assert verified(db)["total_minor"] == 115_000_000
    evidence.withdraw(db, "EV-000002", "the invoice is for another period")
    for _ in range(3):
        out = verified(db)
        assert out["total_minor"] == 73_000_000
        assert {x["entry_id"]: x["reason"] for x in out["left_out"]} == {
            "FIN-000002": "withdrawn: the invoice is for another period", "FIN-000003": "no evidence record"}
    assert db.count("financial_entries") == 5 and verified(db, "time_released")["total_minor"] == 7


def test_verified_total_needs_measured_evidence_that_has_not_expired(db):
    evidence.store(db, ev(1, status="projected"))
    observed(db, 1, 100)
    assert verified(db)["left_out"][0]["reason"] == "not measured"
    evidence.store(db, ev(2))
    observed(db, 2, 50)
    end = ev()["expires_at"]
    assert verified(db)["total_minor"] == 50
    assert verified(db, now=end)["total_minor"] == 0 and verified(db, now=end)["left_out"][1]["reason"] == "expired"
    for wrong in ("all", "", None):
        with pytest.raises(ledger.LedgerError, match="never summed"):
            verified(db, wrong)


@pytest.mark.parametrize("table", ["financial_entries", "benefits"])
def test_ledger_tables_refuse_edits(db, table):
    observed(db, 1, 1)
    for sql in (f"UPDATE {table} SET owner = 'x'", f"DELETE FROM {table}"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.conn.execute(sql)


# 7. Evaluation runs

def run_body(n=1, **kw):
    return {"run_id": f"RUN-{n:06d}", "code_revision": "c", "dataset_version": "d-1", "split": "final",
            "model": "rules", "configuration": {"x": 1}, "attempts": 100, "errors": 2, "cost": None,
            "latency_p50": None, "latency_p95": None, "environment": "test"} | kw


def record(db, body):
    return runs.record(db, body, stage=29, subject="assistant@1.2.0", ts=TS)


def test_runs_match_the_contract_and_invalid_ones_are_kept(db):
    schema = json.loads((paths.CONTRACTS / "evaluation-run.schema.json").read_text(encoding="utf-8"))
    record(db, run_body())
    record(db, run_body(2, errors=0))
    bad = runs.invalidate(db, "RUN-000001", "four cases were also in development", "u-1", TS)
    assert bad["status"] == "invalidated" and runs.invalidate(db, "RUN-000001", "again", "u-1", TS) == bad
    assert record(db, run_body())["status"] == "invalidated"  # sending it again does not bring it back
    kept = runs.for_subject(db, "assistant@1.2.0")
    assert [(r["run_id"], r["status"]) for r in kept] == [("RUN-000001", "invalidated"), ("RUN-000002", "current")]
    for r in kept:
        errors = list(Draft202012Validator(schema).iter_errors(r))
        assert not errors, errors


@pytest.mark.parametrize("body", [run_body(errors=3), run_body(5, errors=101), run_body(5, attempts=1.0),
                                  run_body(5, status="current"), {"run_id": "RUN-000005"}])
def test_runs_refuse_a_changed_or_broken_body(db, body):
    record(db, run_body())
    with pytest.raises(runs.RunError):
        record(db, body)
    assert db.count("evaluation_runs") == 1


def test_run_tables_refuse_edits(db):
    record(db, run_body())
    runs.invalidate(db, "RUN-000001", "why", "u-1", TS)
    for table in ("evaluation_runs", "evaluation_run_changes"):
        for sql in (f"UPDATE {table} SET run_id = run_id", f"DELETE FROM {table}"):
            with pytest.raises(sqlite3.IntegrityError, match="append-only"):
                db.conn.execute(sql)


def test_an_older_database_gets_the_new_tables_and_keeps_its_data(tmp_path):
    path = tmp_path / "old.db"
    old = Database(path)
    event(old, make_case(old))
    for t in ("evaluation_run_changes", "evaluation_runs"):
        old.conn.execute(f"DROP TABLE {t}")
    for t in ("financial_entries", "benefits"):
        for op in ("update", "delete"):
            old.conn.execute(f"DROP TRIGGER {t}_no_{op}")
    old.close()
    new = Database(path)
    try:
        assert new.count("case_events") == 1 and new.count("evaluation_runs") == 0
        assert new.one("SELECT 1 FROM sqlite_master WHERE name = 'financial_entries_no_update'")
    finally:
        new.close()
