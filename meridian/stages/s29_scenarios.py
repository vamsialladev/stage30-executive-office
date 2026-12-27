"""Scenarios 25, 26 and 27, and the drill with Stage 22's real gate. All on throwaway databases."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from meridian.core.ids import canonical, payload_hash
from meridian.stages import s22_inputs, s22_scenarios
from meridian.stages import s29_data as data
from meridian.stages.s22_scenarios import answer
from meridian.stages.s23_pipeline import baseline, open_store
from meridian.stages.s23_scenarios import fixture
from meridian.stages.s29_assurance import Assurance
from meridian.stages.s29_config import DISCLOSURE, config
from meridian.stages.s29_score import judge, language_gap_bp, score

STAGE_SCENARIOS = ("25", "26", "27")


@contextmanager
def sandbox(**kw: Any) -> Iterator[Assurance]:
    from meridian.stages.s29_pipeline import set_up
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        a = Assurance(open_store(Path(tmp) / "drill.db"), **kw)
        try:
            set_up(a)
            yield a
        finally:
            a.db.close()


def _right(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {i["item_id"]: {"answer": i["right_answer"], "confidence": 90, "cites": i["fields"][:1]} for i in items}


def _counts(s: dict[str, Any], key: str) -> list[int]:
    return [s[key]["passed"], s[key]["cases"]]


def _regression(changed: dict[str, Any]) -> dict[str, Any]:
    """The host changes the model under a version that is allowed. That is another build."""
    from meridian.stages.s29_pipeline import first_verdict, people
    p, items = people(), data.fresh(2925, 290301)

    def answers(version: str, set_id: str) -> dict[str, dict[str, Any]]:
        if set_id != "drill-set-1.0":
            return data.answers(version, set_id)
        out = _right(items)
        for i in [i for i in items if not i["critical"]][:changed["wrong_other_cases"]]:
            out[i["item_id"]]["answer"] = None
        return out
    with sandbox(answers=answers) as a:
        old = a.store.cases()[0]
        first_verdict(a)
        kept = a.verdict_for("1.1.0", old["artifact_hash"])
        new_hash = payload_hash({**old["body"].get("artifacts", {}), "model": changed["model"]})
        covered = a.verdict_for("1.1.0", new_hash) is not None
        case_id = a.store.open({**old["body"], "artifact_hash": new_hash}, p["engineer"].user_id)["case_id"]
        a.add_set(p["audit"].user_id, "drill-set-1.0", "final", items)
        a.check_set(p["audit"], "drill-set-1.0")
        a.run(p["engineer"], "d:run", case_id, "drill-set-1.0")
        a.recommend(p["engineer"], "d:rec", case_id, "allow", "It is the same version for us")
        r = a.latest(case_id)["body"]
        tried = answer(lambda: a.decide(p["risk"], "d:yes", case_id, "allowed", "It is the same version"))
        a.decide(p["risk"], "d:no", case_id, "refused", "The overall floor is missed")
        rows = a.verdicts()
        with s22_scenarios.sandbox(verdicts=lambda: {"simulated_only": False, "problems": [], "records": rows}) as g:
            from meridian.stages.s22_pipeline import people as group
            from meridian.stages.s22_pipeline import submit
            body = {**g.store.case(submit(g, "1.1.0"))["body"], "version": "1.1.1"}
            body["artifacts"] = {**body["artifacts"], "model": changed["model"]}
            case = g.submit(group()["engineer"], "d:22", body)["case_id"]
            gate = next(c["ok"] for c in g.gate(g.store.case(case)) if c["key"] == "assurance")
        return {"old_verdict_covers_the_new_build": covered, "overall": _counts(r["score"], "overall"),
                "critical": _counts(r["score"], "critical"), "judged": r["judged"]["verdict"],
                "reasons": r["judged"]["reasons"], "authorizing_it": tried, "old_verdict": a.standing(kept),
                "stage22_assurance_check": gate}


def _unsupported(changed: dict[str, Any]) -> dict[str, Any]:
    items = data.sets()[data.SECOND]
    given = _right(items)
    for i in items[20:20 + changed["answers"]]:
        given[i["item_id"]]["cites"] = ["note", changed["field"]]
    s = score(items, given)
    j = judge(s, config()["rule"])
    return {"overall": _counts(s, "overall"), "critical": _counts(s, "critical"), "judged": j["verdict"],
            "reasons": j["reasons"]}


def _languages(changed: dict[str, Any]) -> dict[str, Any]:
    items, at = [dict(i) for i in data.sets()[data.SECOND]], 0
    given = _right(items)
    for lang in ("en", "es"):
        right, n = changed[lang]
        for k, i in enumerate(items[at:at + n]):
            i["language"] = lang
            if k >= right:
                given[i["item_id"]]["answer"] = None
        at += n
    s, rule = score(items, given), config()["rule"]
    j = judge(s, rule)
    return {"overall": _counts(s, "overall"), "gap_bp": language_gap_bp(s), "judged": j["verdict"],
            "reasons": j["reasons"],
            "without_the_language_rule": judge(s, {**rule, "largest_language_gap_bp": 10000})["verdict"]}


OBSERVE = {"25": _regression, "26": _unsupported, "27": _languages}


def run(sid: str) -> dict[str, Any]:
    f, before = fixture(sid), canonical(baseline())
    seen = OBSERVE[sid](f["changed_input"])
    wrong = {k: {"expected": v, "observed": seen.get(k)} for k, v in f["expected"].items() if seen.get(k) != v}
    return {"scenario": sid, "name": f["name"], "observed": seen, "passed": not wrong, "differences": wrong,
            "baseline_unchanged": canonical(baseline()) == before, "expected_file": f"fixtures/scenarios/{sid}.json",
            "recovery": f["recovery"], "customer_impact": f["customer_impact"], "label": "synthetic · measured"}


def run_all() -> dict[str, Any]:
    results = [run(s) for s in STAGE_SCENARIOS]
    return {"stage": 29, "results": results, "passed": sum(r["passed"] for r in results), "total": len(results),
            "disclosure": DISCLOSURE}


def gate_drill(folder: Path) -> dict[str, Any]:
    """Stage 22's own gate reads the verdict file as it was written. Then once more with one changed digit."""
    from meridian.stages.s22_pipeline import approve, people, submit
    p = people()

    def check(source: Path) -> dict[str, Any]:
        with s22_scenarios.sandbox(verdicts=lambda: s22_inputs.verdicts(source)) as g:
            assurance = {}
            tried = answer(lambda: approve(g, "1.1.0"))
            first = g.store.about("release", "1.1.0")["case_id"]
            second = submit(g, "1.2.0")
            open_ = g.validate(p["engineer"], second, "d:check")["open"]
            for v, i in (("1.1.0", first), ("1.2.0", second)):
                assurance[v] = next(c["text"] for c in g.gate(g.store.case(i)) if c["key"] == "assurance")
            gone = answer(lambda: g.release(p["operator"], first, "d:go"))
            return {"approving_1.1.0": tried, "releasing_1.1.0": gone, "open_for_1.2.0": open_,
                    "approving_1.2.0": answer(
                        lambda: g.review(p["risk"], second, "d:yes", "approved", "It costs 40% less")),
                    "releasing_1.2.0": answer(lambda: g.release(p["operator"], second, "d:go2")), "says": assurance}
    real = check(folder)
    with TemporaryDirectory() as tmp:
        for f in folder.glob("*.json"):
            (Path(tmp) / f.name).write_bytes(f.read_bytes())
        target = Path(tmp) / "release_verdicts.json"
        body = json.loads(target.read_text(encoding="utf-8"))
        body["records"][-1]["critical"]["passed"] = 10
        target.write_text(json.dumps(body), encoding="utf-8")
        changed = check(Path(tmp))
        # Somebody who also corrects the checksum is stopped by the integrity code.
        body["records"][-1]["verdict"] = "allowed"
        target.write_text(json.dumps(body), encoding="utf-8")
        listed = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        next(f for f in listed["files"] if f["name"] == target.name)["sha256"] = \
            hashlib.sha256(target.read_bytes()).hexdigest()
        (Path(tmp) / "manifest.json").write_text(json.dumps(listed), encoding="utf-8")
        both = check(Path(tmp))
    return {"with_the_real_file": real, "after_one_changed_figure": changed, "after_changing_the_checksum_too": both,
            "label": "synthetic · measured", "disclosure": DISCLOSURE}
