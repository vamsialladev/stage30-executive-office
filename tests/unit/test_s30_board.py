"""The rules of the board office: each total from its records, both shocks once, versions, challenges, a crisis and the start after it."""

from __future__ import annotations

import copy
from concurrent.futures import ThreadPoolExecutor

import pytest

from meridian.core.approvals import RoleViolation, SeparationViolation, TenantViolation
from meridian.core.db import Database
from meridian.core.events import ActionKeyConflict
from meridian.stages import s30_units
from meridian.stages.s23_cases import InvalidRequest, InvalidState, NotFound
from meridian.stages.s23_config import identify
from meridian.stages.s30_board import dissent, in_case, role_view
from meridian.stages.s30_inputs import MISSING, SIMULATED, config, read_all
from meridian.stages.s30_office import Board, NotFeasible
from meridian.stages.s30_scenarios import people, sandbox

P = people()
CUT, RISE = 3_500_000_000, 7500


@pytest.fixture
def inputs(demo30_inputs):
    return copy.deepcopy(demo30_inputs)


@pytest.fixture
def s(inputs):
    with sandbox(lambda: inputs) as office:
        yield office


def recommend(s, key="r"):
    return s.recommend(P["caio"], key, "Both shocks are in it")["version"]


def approve(s, version, key="a", who=None):
    return s.decide(who or P["board"], key, version, "approved", "I opened the records")


def challenge(s, entry="FIN-300002", key="c"):
    return s.challenge(P["board"], key, entry, "The date is wrong")["challenge_id"]


def tell(s, who, key):
    return s.message(P["recovery"], key, who, "What we know", "What we do not know", "2027-01-07T17:00")


# Totals --------------------------------------------------------------------------------------------------------------


def test_all_headlines_reconcile_to_records(s):
    for h in s.dataset()["headlines"].values():
        if h["rows"]:
            assert h["added_up"] == h["value"] == sum(r["amount"] for r in h["rows"]), h["id"]
        assert h["value"] is not None, f"{h['id']}: {h['why']}"


def test_combined_shock_counts_everything_once(s):
    """114.0M - 34.95M + 15.2768M - 2.42M - 0.1701M. By hand."""
    x = s.shock(P["caio"], CUT, RISE)
    assert x["case"]["outlook_minor"] == 11_400_000_000 - 3_495_000_000 + 1_527_680_000 - 242_000_000 - 17_010_000 == 9_173_670_000
    c = x["compare"]
    assert [k["key"] for k in c["cases"]] == ["before", "cut", "both", "stop"]
    assert c["cases"][0]["outlook_minor"] == 8_355_780_000 and c["change_minor"] == 817_890_000
    assert (c["year_from_the_cut_minor"], c["year_from_the_rise_minor"]) == (834_900_000, -17_010_000)
    assert "the cut alone lifts this year's outlook by $8,349,000 and takes $10,352,062" in dissent(s.dataset())
    assert c["five_year_change_minor"] == c["five_year_from_the_cut_minor"] + c["five_year_from_the_rise_minor"]
    assert s.dataset()["headlines"]["H-08"]["value"] == x["case"]["outlook_minor"]


def test_vendor_increase_appears_once(s):
    c = s.dataset()["compare"]
    assert c["price_rise_entries"] == ["FIN-270006"]
    assert in_case(c, "both")["outlook_minor"] - c["if_counted_twice_minor"] == 17_010_000


def test_a_second_entry_for_the_rise_is_noticed(inputs):
    """Somebody books the same rise again in Stage 27. The office does not choose one of the two: it shows no figure."""
    rows = inputs[27]["records"]["cost_ledger"]
    again = {**next(r for r in rows if r["entry_id"] == "FIN-270006"), "entry_id": "FIN-279999"}
    rows.append(again)
    with sandbox(lambda: inputs) as s:
        h = s.dataset()["headlines"]["H-06"]
        assert h["value"] is None and h["state"] == "unavailable" and "2 records" in h["why"]
        with pytest.raises(NotFeasible, match="2 records"):
            recommend(s)


@pytest.mark.parametrize("ceiling, rise", [(3_000_000_000, RISE), (CUT, 5000), (5_000_000_000, RISE)])
def test_a_case_that_stage_21_did_not_work_out_is_refused(s, ceiling, rise):
    with pytest.raises(NotFeasible, match="never calculates it again"):
        s.shock(P["caio"], ceiling, rise)


@pytest.mark.parametrize("ceiling, rise", [(-1, 0), (1.5, 0), (True, 0), (None, 0), (CUT, -1), (CUT, "7500"), (CUT, float("nan")), (10**13, 0)])
def test_the_two_numbers_have_limits(s, ceiling, rise):
    with pytest.raises(InvalidRequest):
        s.shock(P["caio"], ceiling, rise)


def test_internal_transfer_eliminated(monkeypatch):
    d = s30_units.divisions()
    outside = sum(x["revenue_k"] for x in config()["divisions"]) * 100_000
    assert d["group"]["revenue_minor"] == outside == 100_000_000_000 and d["group"]["charged_minor"] == d["group"]["paid_minor"]
    assert d["group"]["result_minor"] == sum(r["result_minor"] for r in d["rows"])
    broken = copy.deepcopy(config())
    broken["charges"][0]["paid_k"] += 1
    monkeypatch.setattr(s30_units, "config", lambda: broken)
    with pytest.raises(s30_units.DoesNotBalance):
        s30_units.divisions()


# A saving that is challenged ------------------------------------------------------------------------------------------


def test_invalid_savings_reduce_total(s):
    """Three invoices of 480,000, 420,000 and 250,000. One goes. It does not come back, also not after a restart."""
    assert s.dataset()["headlines"]["H-09"]["value"] == 115_000_000
    s.answer(P["cfo"], "w", challenge(s), "withdrawn", "The invoice belongs to FY2026")
    assert [s.dataset()["headlines"]["H-09"]["value"] for _ in range(3)] == [73_000_000] * 3
    other = Board(Database(s.db.path), s.read)
    try:
        other.set_up()
        h = other.dataset()["headlines"]["H-09"]
        assert h["value"] == 73_000_000 and [x["entry_id"] for x in h["left_out"]] == ["FIN-300002"] and "FY2026" in h["left_out"][0]["reason"]
    finally:
        other.db.close()


def test_an_invoice_of_another_year_cannot_stand(s):
    """The page shows the year of each invoice. A person has to notice it, and then the app allows one answer only."""
    assert any("FY2026" in r["what"] for r in s.dataset()["headlines"]["H-09"]["rows"])
    i = challenge(s)
    with pytest.raises(NotFeasible, match="invoice is for FY2026"):
        s.answer(P["cfo"], "w", i, "stands", "I think it is fine")
    assert s.answer(P["cfo"], "w2", i, "withdrawn", "Another year")["verified_minor"] == 73_000_000


def test_who_challenges_does_not_answer(s):
    i = challenge(s)
    same = type(P["cfo"])(P["board"].user_id, "Both", "group_cfo", "t-group")
    with pytest.raises(SeparationViolation):
        s.answer(same, "w", i, "withdrawn", "My own challenge")


def test_a_challenge_that_fails_changes_no_total(s):
    i = challenge(s, "FIN-300001")
    assert s.answer(P["cfo"], "w", i, "stands", "The invoice is right")["verified_minor"] == 115_000_000
    with pytest.raises(InvalidState, match="already has an answer"):
        s.answer(P["cfo"], "w2", i, "withdrawn", "After all it is wrong")


def test_a_challenge_has_limits(s):
    i = challenge(s)
    assert s.challenge(P["board"], "c", "FIN-300002", "The date is wrong") == {"challenge_id": i, "state": "waiting", "replayed": True}
    for entry, wrong in (("FIN-300002", InvalidState), ("FIN-399999", NotFound), ("BEN-1", InvalidRequest), (5, InvalidRequest)):
        with pytest.raises(wrong):
            challenge(s, entry, "c2")
    with pytest.raises(RoleViolation):
        s.challenge(P["cfo"], "x", "FIN-300001", "My own saving")
    with pytest.raises(RoleViolation):
        s.answer(P["board"], "x", i, "withdrawn", "I decide it alone")
    with pytest.raises(NotFound):
        s.answer(P["cfo"], "x", "CHL-399999", "stands", "There is none")
    s.answer(P["cfo"], "w", i, "withdrawn", "Another year")
    assert s.challenge(P["board"], "c", "FIN-300002", "The date is wrong")["state"] == "answered"
    with pytest.raises(InvalidState, match="does not count any more"):
        challenge(s, "FIN-300002", "c3")


def test_an_entry_of_another_stage_is_challenged_there(s):
    from meridian.stages.s21_office import Office
    from meridian.stages.s21_scenarios import SERVING
    Office(s.db, serving=lambda: SERVING).set_up()
    with pytest.raises(NotFeasible, match="belongs to Stage 21. Challenge it there"):
        challenge(s, "FIN-210001")


# The approval --------------------------------------------------------------------------------------------------------


def test_recommender_cannot_approve(s):
    v = recommend(s)
    with pytest.raises(RoleViolation):
        approve(s, v, who=P["caio"])
    both = type(P["caio"])(P["caio"].user_id, "Both", "board", "t-group")
    with pytest.raises(SeparationViolation):
        approve(s, v, who=both)
    assert approve(s, v)["state"] == "approved" and approve(s, v)["replayed"]
    with pytest.raises(InvalidState, match="already approved"):
        approve(s, v, "again")


def test_nobody_approves_while_a_challenge_waits(s):
    v = recommend(s)
    i = challenge(s)
    with pytest.raises(InvalidState, match="changed after it was written|waiting for the CFO"):
        approve(s, v)
    with pytest.raises(InvalidState, match="waiting for the CFO"):
        recommend(s, "r2")
    s.answer(P["cfo"], "w", i, "withdrawn", "Another year")
    with pytest.raises(InvalidState, match="Ask for a new version"):
        approve(s, v)
    new = recommend(s, "r3")
    with pytest.raises(InvalidState, match="version 2 is the latest"):
        approve(s, v)
    assert approve(s, new)["state"] == "approved"
    assert [(p["version"], p["state"], p["headlines"]["H-09"]["value"]) for p in s.packs()] == [(1, "replaced", 115_000_000), (2, "approved", 73_000_000)]


def test_changed_evidence_invalidates_approval(s, inputs):
    """Another worker sees the changed file too."""
    v = recommend(s)
    other = Board(Database(s.db.path), s.read)
    try:
        inputs[29]["files"][0]["sha256"] = "0" * 64
        with pytest.raises(InvalidState, match="changed after it was written"):
            approve(other, v)
        assert other.decide(P["board"], "no", v, "declined", "The records moved")["state"] == "declined"
    finally:
        other.db.close()


def test_the_same_page_is_recommended_once(s):
    v = recommend(s)
    assert s.recommend(P["caio"], "r", "Both shocks are in it") == {"version": v, "state": "waiting", "replayed": True}
    with pytest.raises(InvalidState, match="already says this"):
        recommend(s, "r2")
    with pytest.raises(ActionKeyConflict):
        s.recommend(P["caio"], "r", "Another reason")
    approve(s, v)
    assert recommend(s) == v and s.recommend(P["caio"], "r", "Both shocks are in it")["state"] == "approved"


def test_two_clicks_at_the_same_time_decide_once(s):
    v = recommend(s)

    def click(n):
        try:
            return approve(s, v, f"c:{n}")["state"]
        except InvalidState:
            return "late"
    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(click, range(4))) == ["approved", "late", "late", "late"]


def test_the_board_does_not_decide_what_is_open_or_made_up(s):
    items = {i["decision_id"]: i for i in s.dataset()["items"]}
    assert not items["DEC-260003"]["can_decide"] and "has not decided" in items["DEC-260003"]["why_not"]
    assert items["DEC-260003"]["action"] == "pause" and "Keep the old service" in items["DEC-260003"]["what"]
    assert not items["DEC-250001"]["can_decide"] and "has not decided" in items["DEC-250001"]["why_not"]
    recommend(s)
    said = s.packs()[-1]["recommendation"]
    assert "loyalty" not in said and "seats" not in said and "30 proposals" in said


def set_decision(inputs, stage, ident, **change):
    d = next(x for x in inputs[stage]["records"]["decisions"] if x["decision_id"] == ident)
    d.update(change)


@pytest.mark.parametrize("change, says", [
    ({"status": "proposed"}, "has not decided"), ({"approval_status": "Not decided yet. Somebody has it."}, "has not decided"), ({"status": "declined"}, "is declined"), ({"status": "expired"}, "is expired"),
    ({"expiry": "2027-01-06T00:00:00Z"}, "ended on 2027-01-06"), ({"evidence_ids": []}, "no longer counts"), ({"evidence_ids": ["EV-219999"]}, "EV-219999 is missing"), ({"decision_id": "DEC-219999"}, "0 records")])
def test_a_line_needs_a_decision_that_counts(s, inputs, change, says):
    set_decision(inputs, 21, "DEC-210001", **change)
    line = next(i for i in s.dataset()["items"] if i["decision_id"] == "DEC-210001")
    assert not line["can_decide"] and says in line["why_not"]


def test_a_line_closes_with_its_evidence_or_its_stage(s, inputs):
    for e in inputs[29]["records"]["evidence"]:
        e["validity"] = "withdrawn"
    line = next(i for i in s.dataset()["items"] if i["decision_id"] == "DEC-290001")
    assert not line["can_decide"] and "is withdrawn" in line["why_not"]
    recommend(s)
    assert "1.2.0" not in s.packs()[-1]["recommendation"]
    inputs[25] |= {"state": SIMULATED, "why": "Made up"}
    assert next(i for i in s.dataset()["items"] if i["decision_id"] == "DEC-250001")["why_not"] == "Made up"
    inputs[29] |= {"state": MISSING, "records": {}, "files": [], "why": "No readable manifest"}
    assert next(i for i in s.dataset()["items"] if i["decision_id"] == "DEC-290001")["why_not"] == "No readable manifest"


def test_a_withheld_figure_stays_away_everywhere(s, inputs):
    """One cent in one record of Stage 21: no headline, no outlook, no comparison and no recommendation."""
    r = next(r for r in inputs[21]["records"]["funding_decision"] if r["case"] == "after the cut" and r["state"] == "funded")
    r["cost_minor"] += 1
    d = s.dataset()
    assert d["headlines"]["H-03"]["state"] == "does not add up" and d["headlines"]["H-08"]["value"] is None
    assert d["compare"] is None and d["items"] == [] and "add up" in d["why_not"]
    for act in (lambda: recommend(s), lambda: s.shock(P["caio"], CUT, RISE)):
        with pytest.raises(NotFeasible, match="add up"):
            act()


def test_a_charge_that_one_side_did_not_book_is_named(s, monkeypatch):
    from meridian.stages import s30_board
    broken = copy.deepcopy(config())
    broken["charges"][0]["paid_k"] += 1
    monkeypatch.setattr(s30_board, "divisions", lambda: s30_units.divisions(broken))
    d = s.dataset()
    assert "IC-01" in d["headlines"]["H-02"]["why"] and "IC-01" in d["why_not"] and d["compare"] is None


# Missing and simulated stages ----------------------------------------------------------------------------------------


def test_a_batch_of_stage_26_that_ran_twice_counts_once(inputs):
    """The worse of the two runs counts."""
    one = inputs[26]["records"]["parity_results"][0]
    inputs[26]["records"]["parity_results"] = [{**one, "batch": "a"}, {**one, "batch": "a", "result_id": "PAR-260009", "records_that_differ": 1, "differences": [{"line": 3}]}, {**one, "batch": "b", "records": 50}]
    with sandbox(lambda: inputs) as s:
        h = s.dataset()["headlines"]["H-13"]
        assert (h["value"], h["of"], len(h["rows"])) == (1, 170, 2)


@pytest.mark.parametrize("stage, headline", [(21, "H-04"), (23, "H-15"), (25, "H-10"), (27, "H-06"), (29, "H-12")])
def test_missing_stage_shows_unavailable_not_zero(inputs, stage, headline):
    inputs[stage] |= {"state": MISSING, "records": {}, "files": [], "why": "No readable manifest"}
    with sandbox(lambda: inputs) as s:
        d = s.dataset()
        h = d["headlines"][headline]
        assert h["value"] is None and h["state"] == "unavailable" and not d["integrated"]
        assert any(g["stage"] == stage and g["kind"] == "Missing" for g in d["gaps"])
        if stage in (21, 27):
            assert d["compare"] is None and d["why_not"]
            with pytest.raises(NotFeasible):
                recommend(s)


def test_simulated_stage_never_integrated(inputs):
    """Stage 26 has published nothing: its stand-in is visible, never integrated and never up for approval."""
    from meridian.stages.s30_inputs import _stand_in
    inputs[26] = {"stage": 26, "state": SIMULATED, "source": "fixtures/upstream/stage-26", "problems": [], "why": "a stand-in (SIMULATED ONLY)", "code_revision": None, **_stand_in(26)}
    with sandbox(lambda: inputs) as s:
        d = s.dataset()
    h = d["headlines"]["H-13"]
    assert h["state"] == SIMULATED and "unverified" in h["label"] and not d["integrated"]
    assert any(g["stage"] == 26 and g["kind"] == "Simulated input" for g in d["gaps"])
    line = next(i for i in d["items"] if i["decision_id"] == "DEC-260003")
    assert not line["can_decide"] and "stand-in" in line["why_not"]


def test_with_every_real_export_all_headlines_are_integrated(s):
    d = s.dataset()
    assert d["integrated"] and d["headlines"]["H-13"]["of"] == 170 and not any(g["kind"] == "Simulated input" for g in d["gaps"])


def test_a_damaged_record_is_no_crash(inputs):
    inputs[22]["records"]["inventory"] = [{"odd": 1}]
    for stage, name in ((24, "workflow_metrics"), (25, "capacity_plan"), (29, "release_verdicts"), (21, "pilot_bridge")):
        inputs[stage]["records"][name] = [{"odd": 1}]
    with sandbox(lambda: inputs) as s:
        d = s.dataset()
        assert d["headlines"]["H-12"]["value"] is None and any("another shape" in g["text"] for g in d["gaps"])


# One dataset for 13 roles --------------------------------------------------------------------------------------------


def test_views_share_dataset_and_show_failed_controls(s):
    d = s.dataset()
    views = [role_view(d, r["id"]) for r in config()["roles"]]
    assert len(views) == 13 and {v["dataset_id"] for v in views} == {d["dataset_id"]}
    for v in views:
        assert v["gaps"] == d["gaps"] and any(g["kind"] == "Failed control" for g in v["gaps"])
        assert v["headlines"] and all(h is d["headlines"][h["id"]] for h in v["headlines"])
    assert role_view(d, "nobody") is None


def test_the_dataset_id_moves_with_every_record(s, inputs):
    one = s.dataset()["dataset_id"]
    assert s.dataset()["dataset_id"] == one
    inputs[24]["files"][0]["sha256"] = "1" * 64
    assert s.dataset()["dataset_id"] != one


# A crisis, a purchase, a retirement ----------------------------------------------------------------------------------


def test_crisis_before_integration(s):
    s.open_crisis(P["recovery"], "o", "A wrong reason for a large refund")
    with pytest.raises(NotFeasible, match="the crisis to be closed"):
        s.start_integration(P["director"], "i", "We are ready")
    with pytest.raises(NotFeasible, match="Nobody has told staff and customers and board"):
        s.close_crisis(P["recovery"], "x", "All is well")
    for n, who in enumerate(("staff", "customers", "board")):
        tell(s, who, f"m:{n}")
    assert s.close_crisis(P["recovery"], "x", "All letters were read again")["state"] == "closed"
    with pytest.raises(NotFeasible) as no:
        s.start_integration(P["director"], "i", "We are ready")
    assert "crisis" not in str(no.value) and "licences" in str(no.value)
    for q in ("rights", "price", "people"):
        assert s.confirm(P["cfo"], f"n:{q}", q, "no", "Nobody has looked at it")["state"] == "still open"
    with pytest.raises(NotFeasible, match="licences"):
        s.start_integration(P["director"], "i", "We are ready")
    for q in ("rights", "price", "people"):
        s.confirm(P["cfo"], f"q:{q}", q, "yes", "Seen and written down")
    with pytest.raises(InvalidState, match="already has an answer"):
        s.confirm(P["cfo"], "late", "price", "no", "I changed my mind")
    assert s.start_integration(P["director"], "i", "We are ready")["state"] == "started"
    assert s.integration()["started"] and s.integration()["waiting_for"] == [] and not s.integration()["paused"]
    s.open_crisis(P["recovery"], "o2", "A second wrong reason")
    assert s.integration()["paused"] and s.crisis()["number"] == 2 and s.crisis()["messages"] == []
    assert any("or go on" in g["text"] for g in s.dataset()["gaps"])
    with pytest.raises(InvalidState, match="already open"):
        s.open_crisis(P["recovery"], "o3", "A third one")
    with pytest.raises(NotFeasible, match="Nobody has told"):
        s.close_crisis(P["recovery"], "x2", "The messages of the first one do not count")


def test_a_message_says_what_is_not_known(s):
    with pytest.raises(InvalidState, match="no open crisis"):
        tell(s, "staff", "m")
    s.open_crisis(P["recovery"], "o", "A wrong reason for a large refund")
    with pytest.raises(InvalidRequest):
        s.message(P["recovery"], "m", "staff", "What we know", " ", "2027-01-07T17:00")
    for who, at in (("press", "2027-01-07T17:00"), ("staff", "soon"), ("staff", "2026-01-07T17:00"), ("staff", "2027-02-31T17:00"), ("staff", None)):
        with pytest.raises(InvalidRequest):
            s.message(P["recovery"], "m", who, "What we know", "What we do not know", at)
    with pytest.raises(RoleViolation):
        s.message(P["caio"], "m", "staff", "What we know", "What we do not know", "2027-01-07T17:00")


def test_a_repeat_of_the_first_step_answers_the_same(s, inputs):
    a = s.open_crisis(P["recovery"], "o", "A wrong reason for a large refund")
    inputs[29]["records"]["release_verdicts"] = []
    b = s.open_crisis(P["recovery"], "o", "A wrong reason for a large refund")
    assert b["replayed"] and a["facts"] == b["facts"]


@pytest.mark.parametrize("change, wrong, says", [
    ({"owner": "One and two"}, InvalidRequest, "exactly one"), ({"owner": "Head of A AND head of B"}, InvalidRequest, "exactly one"), ({"owner": "A + B"}, InvalidRequest, "exactly one"), ({"moves_to": "Nowhere."}, InvalidRequest, "a place"), ({"owner": ""}, InvalidRequest, "owner"), ({"moves_to": ""}, NotFeasible, "still uses it"),
    ({"until": "2027-02-31"}, InvalidRequest, "date"), ({"until": "2027-01-01"}, InvalidRequest, "future"), ({"asset_id": "AST-229999"}, NotFound, "no AST-229999"), ({"asset_id": "bot"}, InvalidRequest, "look like")])
def test_a_retirement_needs_an_owner_a_day_and_a_place(s, change, wrong, says):
    good = {"asset_id": "AST-220002", "owner": "Payments operations manager (simulated)", "until": "2027-06-30", "reason": "The vendor ends it", "moves_to": "An analyst picks it"}
    with pytest.raises(wrong, match=says):
        s.retire(P["caio"], "t", **{**good, **change})
    assert s.retirements() == []
    s.retire(P["caio"], "t", **good)
    with pytest.raises(InvalidState, match="already planned"):
        s.retire(P["caio"], "t2", **good)


def test_full_automation_is_refused_and_stays_refused_without_evidence(s, inputs):
    a = s.strategy()["automation"]
    assert a["answer"] == "no" and {r["stage"] for r in a["reasons"] if r["blocks"]} == {22, 24, 29}
    inputs[24] |= {"state": MISSING, "records": {}, "files": [], "why": "No readable manifest"}
    assert s.strategy()["automation"]["answer"] == "no"


def test_first_day_facts_survive_a_missing_stage(s, inputs):
    inputs[24] |= {"state": MISSING, "records": {}, "files": [], "why": "No readable manifest"}
    assert any("Stage 24 is unavailable" in f for f in s.strategy()["facts"])


# Access and records --------------------------------------------------------------------------------------------------


def test_who_may_come_in(s):
    for user in ("u-group-caio", "u-group-board", "u-group-cfo", "u-group-invest", "u-group-ops", "u-group-audit"):
        s.come_in(identify(user))
    with pytest.raises(TenantViolation):
        s.come_in(identify("u-como-2"))
    with pytest.raises(RoleViolation):
        s.come_in(identify("u-group-eng"))


def test_the_records_cannot_be_edited(s):
    recommend(s)
    challenge(s)
    for table in ("s30_packs", "s30_challenges", "board_events"):
        for sql in (f"DELETE FROM {table}", f"UPDATE {table} SET ts = 'x'"):
            with pytest.raises(Exception, match="append-only|not allowed|never"), s.db.tx() as c:
                c.execute(sql)


def test_the_apps_own_keys_are_refused(s):
    with pytest.raises(InvalidRequest, match="must not start with"):
        s.recommend(P["caio"], "app:1", "Both shocks are in it")


def test_personal_details_do_not_reach_the_records(s):
    s.challenge(P["board"], "c", "FIN-300001", "Ask jo.doe@mail.test or call 555-010-9999")
    said = s.challenges()[0]["reason"]
    assert "@" not in said and "9999" not in said


def test_real_inputs_are_read_with_checksums(demo30_run, monkeypatch, tmp_path):
    """One changed byte makes the stage unavailable. The stand-in for Stage 26 never hides a damaged file."""
    import shutil
    shutil.copytree(demo30_run[1], tmp_path / "out")
    monkeypatch.setenv("MERIDIAN_OUT", str(tmp_path / "out"))
    assert read_all()[25]["state"] == read_all()[26]["state"] == "real local export"
    f = tmp_path / "out/exports/stage-25/capacity_plan.json"
    f.write_text(f.read_text(encoding="utf-8") + " ", encoding="utf-8")
    assert read_all()[25]["state"] == MISSING
    shutil.rmtree(tmp_path / "out/exports/stage-26")
    assert read_all()[26]["state"] == SIMULATED
    (tmp_path / "out/exports/stage-26").mkdir()
    assert read_all()[26]["state"] == SIMULATED
    (tmp_path / "out/exports/stage-26/wave_plan.json").write_text("{}", encoding="utf-8")
    assert read_all()[26]["state"] == MISSING  # files without a manifest are damage, and no reason for a stand-in
    for body in ("{}", "[]", "3"):
        (tmp_path / "out/exports/stage-26/manifest.json").write_text(body, encoding="utf-8")
        assert read_all()[26]["state"] == MISSING, body
