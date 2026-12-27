"""The whole Stage 30 run over the files of the other stages: the story, the audit, the API, the pages and the documents."""

from __future__ import annotations

import http.client
import json
import re
import shutil

import pytest
from helpers import copy_db, running

from meridian import paths
from meridian.core import exports
from meridian.stages import s30_audit, s30_docs, s30_pipeline
from meridian.stages.s30_board import headlines, items
from meridian.stages.s30_inputs import DISCLOSURE, NOT_A_JOB, config, read_all
from meridian.web import snapshot

API = "/api/v1/stage30"
CAIO, BOARD, CFO, OPS, DIRECTOR, AUDIT = "u-group-caio", "u-group-board", "u-group-cfo", "u-group-ops", "u-group-program", "u-group-audit"
NOW = "2027-01-07T09:00:00Z"
SHOCK = {"changes": {"portfolio_ceiling_minor": 3_500_000_000, "vendor_price_change_bp": 7500}}


@pytest.fixture
def out(demo30_run, monkeypatch):
    monkeypatch.setenv("MERIDIAN_OUT", str(demo30_run[1]))
    return demo30_run


@pytest.fixture
def broken(out, tmp_path, monkeypatch):
    """The same files in a folder that a test may damage."""
    shutil.copytree(out[1], tmp_path / "out")
    monkeypatch.setenv("MERIDIAN_OUT", str(tmp_path / "out"))
    return tmp_path / "out"


def result(checks, name):
    return next(c for c in checks["checks"] if c["check"] == name)


def test_the_story_from_two_shocks_to_an_approval(demo30_run):
    t = demo30_run[0]["story"]
    assert (t["savings_before_minor"], t["after_three_recalculations_minor"]) == (115_000_000, [73_000_000] * 3)
    assert "needs board" in t["own_approval"] and "waiting for the CFO" in t["approval_during_the_challenge"] and "new version" in t["approval_of_the_old_version"]
    assert [p["state"] for p in demo30_run[0]["packs"]] == ["replaced", "approved"]
    c = demo30_run[0]["crisis"]
    assert "crisis to be closed" in c["start_during_the_crisis"] and "crisis" not in c["start_after_the_crisis"] and len(c["waiting_for"]) == 3


def test_scenarios_28_29_30(demo30_run):
    r = demo30_run[0]["scenarios"]
    assert (r["passed"], r["total"]) == (3, 3) and all(x["baseline_unchanged"] for x in r["results"])


def test_all_scenarios_of_these_stages_are_present(demo30_run):
    c = result(demo30_run[0]["audit"], "scenarios")
    assert c["result"] == "ok" and c["seen"] == c["of"] == 30


def test_the_audit_names_the_scenarios_of_a_missing_stage(broken, monkeypatch, tmp_path):
    """Without Stage 26 it counts 27 of 30 and says which three are not there."""
    fixtures = tmp_path / "scenarios"
    shutil.copytree(paths.SCENARIO_FIXTURES, fixtures, ignore=shutil.ignore_patterns("16.json", "17.json", "18.json"))
    monkeypatch.setattr(paths, "SCENARIO_FIXTURES", fixtures)
    (broken / "reports/stage-26/scenarios_observed.json").unlink()
    c = result(s30_audit.run(), "scenarios")
    assert c["result"] == "gap" and c["seen"] == 27 and all("Stage 26" in d for d in c["details"]) and len(c["details"]) == 3


def test_the_audit_is_complete(demo30_run):
    a = demo30_run[0]["audit"]
    assert a["count"]["failed"] == 0, [c for c in a["checks"] if c["result"] == "failed"]
    assert a["complete"] and a["count"]["gap"] == 0 and result(a, "lineage")["result"] == result(a, "decisions")["result"] == "ok"


def test_the_audit_notices_a_changed_file(broken):
    f = broken / "exports/stage-27/cost_ledger.json"
    f.write_text(f.read_text(encoding="utf-8").replace("17010000", "17010001"), encoding="utf-8")
    a = s30_audit.run()
    assert result(a, "manifests")["result"] == "failed" and result(a, "lineage")["result"] == "failed"


def test_the_audit_notices_a_decision_without_its_evidence(broken):
    all_ = s30_audit.published()
    all_[24]["records"]["evidence"] = []
    assert "does not publish it" in " ".join(s30_audit.decisions(all_, NOW)["details"])
    all_[29]["records"]["decisions"][0] |= {"approver": "Same", "recommender": "same", "dissent": ""}
    all_[29]["records"]["decisions"][1]["evidence_ids"] = []
    all_[21]["records"]["decisions"] = []
    all_[28]["records"]["evidence"][0]["expires_at"] = "2020-01-01T00:00:00Z"
    said = " ".join(s30_audit.decisions(all_, NOW)["details"])
    assert all(x in said for x in ("same role", "no dissent", "rests on no evidence", "Stage 21 publishes no decision", "ended on 2020-01-01"))


def test_the_audit_notices_a_stage_that_is_gone_or_has_no_manifest(broken):
    (broken / "exports/stage-24/manifest.json").unlink()
    assert "Stage 24 has files and no manifest" in result(s30_audit.run(), "manifests")["details"]
    shutil.rmtree(broken / "exports/stage-24")
    assert "Stage 24 is part of this code and has published nothing" in result(s30_audit.run(), "manifests")["details"]


def test_the_audit_reads_our_own_export_and_survives_damage(broken):
    assert result(s30_audit.run(), "manifests")["result"] == "ok"
    f = broken / "exports/stage-30/headlines.json"
    f.write_text(f.read_text(encoding="utf-8") + " ", encoding="utf-8")
    assert result(s30_audit.run(), "manifests")["details"][0] == "Stage 30: headlines does not match its checksum"
    (broken / "exports/stage-24/manifest.json").write_text("[]", encoding="utf-8")
    a = s30_audit.run()
    assert any("Stage 24: no readable manifest" in x for x in result(a, "manifests")["details"]) and read_all()[24]["state"] == "unavailable"


def test_the_audit_does_not_believe_the_word_passed(broken):
    f = broken / "reports/stage-29/scenarios_observed.json"
    r = json.loads(f.read_text(encoding="utf-8"))
    r["results"][0]["baseline_unchanged"] = False
    f.write_text(json.dumps(r), encoding="utf-8")
    assert "a changed baseline" in result(s30_audit.run(), "scenarios")["details"][0]


def test_the_audit_notices_a_rise_that_is_booked_twice(out):
    all_ = s30_audit.published()
    rows = all_[27]["records"]["cost_ledger"]
    rows.append({**next(r for r in rows if r["entry_id"] == "FIN-270006"), "entry_id": "FIN-279999", "what": "vendor price increase"})
    assert s30_audit.one_entry_for_the_rise(all_)["result"] == "failed"


def test_private_files_never_exported(broken):
    assert s30_audit.private_data()["result"] == "ok"
    (broken / "reports/stage-30/leak.json").write_text('{"note": "see stage-21-30-plans/PROGRESS.md, ask jo.doe@gmail.com"}', encoding="utf-8")
    assert s30_audit.private_data()["result"] == "failed"


def test_a_real_stage_26_export_replaces_the_stand_in(broken):
    """The same reader takes both. The stand-in is only for a folder where Stage 26 has published nothing."""
    shutil.rmtree(broken / "exports/stage-26")
    was = read_all()[26]
    """Its real export says "Not decided yet" and runs one batch twice."""
    records = {k: [{kk: vv for kk, vv in r.items() if kk != "note"} | {"status": "measured"} for r in v] for k, v in was["records"].items()}
    records["decisions"] = [{"decision_id": "DEC-260003", "approver": "CTO (simulated)", "approval_status": "Not decided yet. The CTO (simulated) has it.", "recommendation": "Keep the old service this year.",
                             "expiry": "2027-07-05T00:00:00Z", "evidence_ids": ["EV-260001"]}]
    records["parity_results"].append({**records["parity_results"][0], "result_id": "PAR-260002"} | {"batch": "again"})
    exports.write(26, records, scenario=json.loads((paths.CONFIG / "baseline.json").read_text(encoding="utf-8")), inputs=[], data_version="d", policy_version="p", rev="0" * 40, fixture_inputs=[])
    now = read_all()[26]
    h = headlines(read_all(), [], {}, "2027-01-07T09:00:00Z")["H-13"]
    assert h["state"] == "integrated" and h["value"] == 0, h["why"]
    line = next(i for i in items(read_all(), {}, NOW) if i["decision_id"] == "DEC-260003")
    assert not line["can_decide"] and "has not decided" in line["why_not"] and "Keep the old service this year" in line["what"]
    assert (was["state"], now["state"]) == ("simulated input", "real local export") and now["source"] == "exports/stage-26"


@pytest.mark.parametrize("stage", (21, 27))
def test_without_a_portfolio_nothing_runs(broken, demo30_ready, tmp_path, stage):
    shutil.rmtree(broken / f"exports/stage-{stage}")
    before = (broken / "exports/stage-30/manifest.json").read_bytes()
    with pytest.raises(RuntimeError, match="no portfolio"):
        s30_pipeline.demo(copy_db(demo30_ready[1], tmp_path / "x.db"))
    assert (broken / "exports/stage-30/manifest.json").read_bytes() == before


def test_a_second_run_on_the_same_database_is_refused(out, tmp_path):
    db = copy_db(out[2], tmp_path / "x.db")
    for again in (s30_pipeline.demo, s30_pipeline.fresh):
        with pytest.raises(RuntimeError, match="already run"):
            again(db)


def test_snapshot_is_clean_and_read_only(out):
    files = snapshot.build_30(out[2])
    assert snapshot.scan(files) == [] and "<form" not in "".join(files.values())
    pages = {k: v for k, v in files.items() if k.endswith(".html")}
    assert all(NOT_A_JOB in v for v in pages.values()) and sum(k.startswith("role-") for k in pages) == 13
    assert "$91,736,700" in pages["index.html"] and "Not everything is integrated" not in pages["index.html"]
    assert "$1,150,000" in pages["version-1.html"] and "$730,000" in pages["version-2.html"]
    assert "RSK-260001" in pages["gaps.html"] and "SIMULATED ONLY" not in pages["gaps.html"] and "$114,000,000" in pages["compare.html"]


def test_the_documents_match_the_results(out):
    """The dataset ID contains the code revision of every stage, so a test run has another one. The committed documents must name the committed one."""
    ids = {p["dataset_id"] for p in json.loads((paths.ROOT / "exports/stage-30/board_pack.json").read_text(encoding="utf-8"))["records"]}
    for name, text in s30_docs.build().items():
        there = (s30_docs.FOLDER / name).read_text(encoding="utf-8")
        assert set(re.findall(r"DS-[0-9a-f]{12}", there)) <= ids, name
        assert DISCLOSURE in text and NOT_A_JOB in text
        assert re.sub(r"DS-[0-9a-f]{12}", "DS", there) == re.sub(r"DS-[0-9a-f]{12}", "DS", text), f"run the docs command: {name}"


@pytest.fixture
def ask(demo30_ready, tmp_path, monkeypatch):
    monkeypatch.setenv("MERIDIAN_OUT", str(demo30_ready[0]))
    db = copy_db(demo30_ready[1], tmp_path / "api.db")
    s30_pipeline.fresh(db)
    with running(db) as srv:
        def go(method, path, user, body=None):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=20)
            headers = {"X-Meridian-User": user, **({"Content-Type": "application/json"} if body is not None else {})}
            c.request(method, API + path, json.dumps(body) if body is not None else None, headers)
            r = c.getresponse()
            found = (r.status, json.loads(r.read()))
            c.close()
            return found
        yield go


def recommend(ask, key="a:1"):
    return ask("POST", "/recommendations", CAIO, {"action_key": key, "reason": "Both shocks are in it"})


def test_the_api_follows_the_rules(ask):
    status, x = ask("POST", "/scenarios/combined-shock", CAIO, SHOCK)
    assert status == 201 and x["case"]["outlook_minor"] == 9_173_670_000
    assert ask("GET", f"/board?scenario={x['scenario_id']}", BOARD)[1]["case"] == x["case"]
    assert recommend(ask)[0] == 201 and recommend(ask)[0] == 200
    yes = {"action_key": "a:2", "reason": "I opened the records"}
    assert ask("POST", "/decisions/1/approve", CAIO, yes)[0] == 403
    made = ask("POST", "/challenges", BOARD, {"action_key": "c:1", "entry_id": "FIN-300002", "reason": "Another year"})[1]
    assert ask("POST", "/decisions/1/approve", BOARD, yes)[0] == 409
    done = ask("POST", f"/challenges/{made['challenge_id']}", CFO, {"action_key": "c:2", "outcome": "withdrawn", "message": "It belongs to FY2026"})
    assert done[1]["verified_minor"] == 73_000_000
    assert recommend(ask, "a:3")[1]["version"] == 2
    assert ask("POST", "/decisions/2/approve", BOARD, yes)[1]["state"] == "approved"
    h = ask("GET", "/drill/H-09", AUDIT)[1]
    assert h["value"] == sum(r["amount"] for r in h["rows"]) == 73_000_000
    assert ask("GET", "/packs/1", AUDIT)[1]["state"] == "replaced"


def test_every_role_gets_the_same_dataset(ask):
    ids = {ask("GET", f"/roles/{r['id']}", BOARD)[1]["dataset_id"] for r in config()["roles"]}
    assert ids == {ask("GET", "/board", CAIO)[1]["dataset_id"]}


def test_crisis_and_integration_over_the_api(ask):
    assert ask("POST", "/crisis", CAIO, {"action_key": "x:1", "what": "A wrong reason"})[0] == 403
    assert ask("POST", "/crisis", OPS, {"action_key": "x:1", "what": "A wrong reason"})[0] == 201
    start = {"action_key": "x:2", "reason": "We are ready"}
    status, no = ask("POST", "/integration/start", DIRECTOR, start)
    assert status == 409 and "crisis to be closed" in no["error"]["message"]


def test_invalid_input_and_failed_dependency(ask, tmp_path, monkeypatch):
    for bad in ({}, {"changes": 3}, {"changes": {"portfolio_ceiling_minor": 1}}, {"changes": {**SHOCK["changes"], "extra": 1}},
                *({"changes": {**SHOCK["changes"], "vendor_price_change_bp": v}} for v in (-1, 0.5, "5", True, float("inf"), float("nan"), 10**15))):
        assert ask("POST", "/scenarios/combined-shock", CAIO, bad)[0] == 400, bad
    for bad in ({"action_key": "b:1"}, {"action_key": "b:1", "reason": 5}, {"action_key": "b:1", "reason": "x" * 700}, {"action_key": "b:1", "reason": "Fine", "more": "1"}):
        assert ask("POST", "/recommendations", CAIO, bad)[0] == 400, bad
    for path in ("/board?scenario=SCN-FY27-V00000000", "/drill/H-99", "/roles/king", "/packs/99", "/nothing", "/export"):
        assert ask("GET", path, CAIO)[0] == 404, path
    assert ask("GET", "/board", "nobody")[0] == 401 and ask("GET", "/board", "u-como-2")[0] == 403
    recommend(ask)
    monkeypatch.setenv("MERIDIAN_OUT", str(tmp_path / "empty"))
    d = ask("GET", "/board", CAIO)[1]
    assert d["compare"] is None and d["headlines"]["H-03"]["value"] is None and not d["integrated"]
    assert ask("POST", "/decisions/1/approve", BOARD, {"action_key": "b:2", "reason": "Looks fine"})[0] == 409
    assert recommend(ask, "b:3")[0] == 409
