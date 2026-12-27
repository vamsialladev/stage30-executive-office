"""Invariants of the shared core: money, clock, events, approvals."""

from __future__ import annotations

import sqlite3

import pytest

from meridian.core import decisions, events, evidence, labels, ledger, scenario
from meridian.core.approvals import Identity, SeparationViolation, TenantViolation, require_independent, require_tenant
from meridian.core.db import Database, NotSynthetic, reset
from meridian.core.ids import make_id
from meridian.core.money import MoneyError, fmt, parse_amount, to_minor

TS = "2027-01-04T09:00:00Z"


def make_case(db, n=1):
    with db.tx() as c:
        c.execute("INSERT INTO cases VALUES (?,?,?,?,?,?,?)",
                  (f"CASE-{n:06d}", "t-fins", "CUS-000001", f"BNK-{n:06d}", 100, "USD", TS))
    return f"CASE-{n:06d}"


def event(db, case, key="k1", payload=None, actor="u-1"):
    return events.append(db, tenant="t-fins", case_id=case, action_key=key, actor=actor, ts=TS, state="s", type_="t",
                         payload=payload or {"x": 1})


def test_baseline_edit_creates_a_variant_and_leaves_the_baseline(db, base):
    v = scenario.variant(db, scenario.BASELINE_ID, {"candidate_cost_per_attempt_minor": 20}, TS)
    assert v["parent_id"] == scenario.BASELINE_ID
    assert v["assumptions"]["candidate_cost_per_attempt_minor"] == 20
    assert scenario.get(db, scenario.BASELINE_ID)["assumptions"] == base["assumptions"]
    again = scenario.variant(db, scenario.BASELINE_ID, {"candidate_cost_per_attempt_minor": 20}, TS)
    assert again["scenario_id"] == v["scenario_id"]


@pytest.mark.parametrize("changes", [{"period": "FY2028"}, {"currency": "EUR"}, {"boundary": "x"}, {"typo": 1}, {}])
def test_variant_refuses_locked_unknown_or_empty_changes(db, changes):
    with pytest.raises(scenario.ScenarioError):
        scenario.variant(db, scenario.BASELINE_ID, changes, TS)


def test_baseline_cannot_be_stored_with_other_assumptions(db, base):
    with pytest.raises(scenario.ScenarioError):
        scenario.store(db, {**base, "assumptions": {**base["assumptions"], "cases_per_arm": 1}}, TS)


@pytest.mark.parametrize("table", ["scenarios", "case_events", "cases"])
def test_append_only_tables_refuse_update_and_delete(db, table):
    event(db, make_case(db))
    key = db.one(f"SELECT * FROM {table}").keys()[0]
    for sql in (f"UPDATE {table} SET {key} = {key}", f"DELETE FROM {table}"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.conn.execute(sql)


def test_action_key_replay_and_conflict(db):
    case = make_case(db)
    first, second = event(db, case), event(db, case)
    assert not first.replayed and second.replayed
    assert first.event["event_id"] == second.event["event_id"] and db.count("case_events") == 1
    for change in ({"payload": {"x": 2}}, {"actor": "u-2"}):
        with pytest.raises(events.ActionKeyConflict):
            event(db, case, **change)


def test_events_are_chained(db):
    case = make_case(db)
    a, b = event(db, case, "k1"), event(db, case, "k2")
    assert a.event["prior_event_id"] is None and b.event["prior_event_id"] == a.event["event_id"]


def benefit(db, n, **kw):
    args = {"benefit_id": make_id("BEN", n), "owner": "Ops lead", "initiative_id": "INI-000001",
            "type_": "time_released", "process": "Recon", "metric": "rework", "population": "all",
            "period": "FY2027"} | kw
    return ledger.add_benefit(db, **args)


def test_benefit_has_one_owner_and_no_duplicate(db):
    benefit(db, 1)
    with pytest.raises(ledger.LedgerError, match="duplicate benefit"):
        benefit(db, 2, process=" recon ")
    for owner in ("", "A and B", "A, B", None):
        with pytest.raises(ledger.LedgerError, match="one owner"):
            benefit(db, 3, owner=owner, metric="other")


def entry(n, **kw):
    return {"entry_id": make_id("FIN", n), "benefit_id": None, "owner": "Ops lead", "period": "FY2027",
            "amount_minor": -100, "currency": "USD", "unit": "cents", "cost_category": "x", "kind": "forecast",
            "evidence_id": "EV-000001", "status": "projected", "scenario_id": scenario.BASELINE_ID} | kw


def test_ledger_takes_integer_cents_and_keeps_kinds_apart(db):
    ledger.add_entry(db, entry(1))
    ledger.add_entry(db, entry(2, kind="observation", amount_minor=-7))
    assert ledger.total(db, kind="forecast", scenario_id=scenario.BASELINE_ID) == -100
    assert ledger.total(db, kind="observation", scenario_id=scenario.BASELINE_ID) == -7
    for bad in ({"amount_minor": 1.5}, {"kind": "both"}, {"benefit_id": "BEN-999999"}):
        with pytest.raises(ledger.LedgerError):
            ledger.add_entry(db, entry(3, **bad))
    with pytest.raises(ledger.LedgerError):
        ledger.total(db, kind="all", scenario_id=scenario.BASELINE_ID)


def ev(n=1, **kw):
    return {"evidence_id": make_id("EV", n), "source": "s", "method": "m", "numerator": 1, "denominator": 2,
            "unit": "u", "limitations": "l", "date": "2027-01-04", "permission": "public-safe", "artifact": "a",
            "origin": "synthetic", "status": "measured", "data_version": "d1", "policy_version": "p1",
            "code_version": "c1", "model_version": None, "expires_at": "2027-07-05T00:00:00Z"} | kw


def test_version_change_invalidates_only_dependent_evidence(db):
    evidence.store(db, ev(1))
    evidence.store(db, ev(2, data_version="d2"))
    assert evidence.version_changed(db, "data_version", "d2") == ["EV-000001"]
    assert [e["evidence_id"] for e in evidence.current(db, TS)] == ["EV-000002"]
    assert "data_version changed" in evidence.get(db, "EV-000001")["validity_reason"]


def test_expired_or_withdrawn_evidence_is_never_current(db):
    evidence.store(db, ev(1))
    assert evidence.current(db, TS)
    assert not evidence.current(db, "2027-07-05T00:00:00Z")
    evidence.withdraw(db, "EV-000001", "source retracted")
    assert not evidence.current(db, TS)
    with pytest.raises(evidence.EvidenceError):
        evidence.store(db, {"evidence_id": "EV-000009"})


def decision(**kw):
    return {"decision_id": "DEC-000001", "question": "q", "recommendation": "r", "recommender": "Analyst",
            "approver": "Head", "operator": "Ops", "appeal_owner": "Support", "rationale": "because",
            "dissent": "none raised", "expiry": "2027-07-05T00:00:00Z", "review_date": "2027-02-15",
            "rollback_trigger": "t", "evidence_ids": ["EV-000001"],
            "alternatives": [{"name": "a", "chosen": True, "reason": "x"},
                             {"name": "b", "chosen": False, "reason": "y"}]} | kw


def test_decision_approver_is_not_the_recommender(db):
    with pytest.raises(decisions.DecisionError, match="different role"):
        decisions.record(db, decision(approver=" ANALYST "))
    with pytest.raises(decisions.DecisionError, match="exactly one"):
        decisions.record(db, decision(alternatives=[{"name": "a", "chosen": False, "reason": "x"}]))


def test_changed_decision_is_a_new_version(db):
    one = decisions.record(db, decision())
    assert decisions.record(db, decision())["version"] == 1
    two = decisions.record(db, decision(recommendation="other"))
    assert (one["version"], two["version"], two["supersedes"]) == (1, 2, "DEC-000001@v1")
    assert [d["recommendation"] for d in decisions.history(db, "DEC-000001")] == ["r", "other"]


def test_money():
    assert parse_amount("1234.5") == 123450 and parse_amount("-0.07") == -7
    for bad in ("1,250.00", "$5", "1.234", "1e3", "", "NaN", None):
        with pytest.raises(MoneyError):
            parse_amount(bad)
    assert (to_minor("0.005"), to_minor("-0.005")) == (1, -1)
    with pytest.raises(MoneyError):
        to_minor(0.1)
    assert (fmt(-123456), fmt(525000, 0), fmt(None)) == ("-$1,234.56", "$5,250", "not available")


def test_labels_are_separate():
    assert labels.label("synthetic", "measured") == "synthetic · measured"
    assert not labels.publishable("synthetic", "unverified")
    assert labels.publishable("synthetic", "unverified", "assumption")
    assert labels.label("synthetic", "unverified", "assumption") == "synthetic · unverified (assumption)"
    assert labels.STATUSES == ("measured", "projected", "target", "unverified"), "a made-up input is not a fifth status"
    for status, note in (("projected", "assumption"), ("unverified", "guess")):
        with pytest.raises(labels.LabelError):
            labels.publishable("synthetic", status, note)
    with pytest.raises(labels.LabelError):
        labels.label("measured", "synthetic")


def test_tenant_and_independence_rules():
    who = Identity("u-1", "A", "reviewer", "t-fins")
    with pytest.raises(TenantViolation):
        require_tenant(who, "t-hosp")
    with pytest.raises(SeparationViolation):
        require_independent(who, "u-2", "u-1")
    require_independent(who, "u-2", None)


def test_reset_refuses_anything_not_synthetic(tmp_path):
    other = tmp_path / "photos.db"
    conn = sqlite3.connect(other)
    conn.execute("CREATE TABLE meta (key TEXT, value TEXT)")
    conn.commit()
    conn.close()
    text = tmp_path / "notes.txt"
    text.write_text("not a database, and long enough to look like something")
    for f in (other, text):
        with pytest.raises(NotSynthetic):
            reset(f)
        with pytest.raises(NotSynthetic):
            Database(f)
        assert f.exists()
    assert reset(tmp_path / "missing.db") is False
    mine = tmp_path / "mine.db"
    Database(mine).close()
    assert reset(mine) is True and not mine.exists()


def test_withdrawn_evidence_stays_withdrawn(db):
    body = dict.fromkeys(evidence.REQUIRED, "x") | {"evidence_id": "EV-000007", "origin": "synthetic",
                                                    "status": "measured"}
    evidence.store(db, body)
    evidence.withdraw(db, "EV-000007", "wrong source")
    with pytest.raises(evidence.EvidenceError, match="withdrawn"):
        evidence.store(db, body)
    assert evidence.get(db, "EV-000007")["validity"] == "withdrawn"
