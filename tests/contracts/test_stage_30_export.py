"""What a reader of the board pack may rely on."""

from __future__ import annotations

import json

import pytest
from jsonschema import Draft202012Validator

from meridian import paths
from meridian.core import exports
from meridian.stages import s30_export
from meridian.stages.s22_config import check_claims
from meridian.stages.s30_inputs import NOT_A_JOB


def load(run, name, stage=30):
    return json.loads((run[1] / "exports" / f"stage-{stage}" / f"{name}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", (*s30_export.RECORDS, "manifest"))
def test_stage30_export_schema(demo30_run, name):
    file = paths.CONTRACTS / f"stage-30-{name.replace('_', '-')}.schema.json"
    schema = json.loads(file.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    errors = [f"{list(e.path)}: {e.message}" for e in Draft202012Validator(schema).iter_errors(load(demo30_run, name))]
    assert not errors, errors[:3]
    check_claims(json.dumps(load(demo30_run, name)))


def test_exports_match_manifests(demo30_run):
    got = exports.read(30, folder=demo30_run[1] / "exports" / "stage-30", allow_stand_ins=True)
    assert got["problems"] == [] and set(got["records"]) == set(s30_export.RECORDS)
    m = load(demo30_run, "manifest")
    assert [i["stage"] for i in m["inputs"]] == list(range(21, 30))
    simulated = {f["replace_with_stage"] for f in m["fixture_inputs"]}
    assert simulated == {i["stage"] for i in m["inputs"] if i["status"] == "SIMULATED ONLY"} <= {26}


def test_every_headline_is_the_sum_of_its_exported_rows(demo30_run):
    for h in load(demo30_run, "headlines")["records"]:
        assert h["value"] == h["added_up"] == sum(r["amount"] for r in h["rows"]), h["id"]


def test_both_versions_are_exported_and_the_old_one_is_unchanged(demo30_run):
    one, two = load(demo30_run, "board_pack")["records"]
    value = [next(h["value"] for h in p["headlines"] if h["id"] == "H-09") for p in (one, two)]
    assert value == [115_000_000, 73_000_000] and (one["state"], two["state"]) == ("replaced", "approved")
    assert one["dataset_id"] != two["dataset_id"] and {h["dataset_id"] for h in load(demo30_run, "headlines")["records"]} == {two["dataset_id"]}


def test_the_decisions_have_evidence_that_exists(demo30_run):
    ds = load(demo30_run, "decisions")["records"]
    have = {e["evidence_id"] for n in range(21, 31) if n != 26 for e in load(demo30_run, "evidence", n)["records"]}
    assert [d["decision_id"] for d in ds] == ["DEC-300001", "DEC-300001", "DEC-300002", "DEC-300003", "DEC-300004"]
    for d in ds:
        assert set(d["evidence_ids"]) <= have, set(d["evidence_ids"]) - have
        assert d["dissent"] and NOT_A_JOB in d["disclosure"] and "Approved by Vamsi on 2026-12-27" in d["approval_status"]
