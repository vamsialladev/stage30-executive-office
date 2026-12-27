"""Stage 29's published records: verdicts for Stage 22's gate, constraints for Stage 27, scorecards for Stage 30."""

from __future__ import annotations

import csv
import io
from typing import Any

from meridian import paths
from meridian.core import decisions, evidence, exports, scenario
from meridian.stages.s29_config import DISCLOSURE, MADE_UP, SUBJECT, config

RECORDS = ("release_verdicts", "quality_constraints", "scorecards", "decisions", "evidence")


def build(a: Any) -> dict[str, list[dict[str, Any]]]:
    common = {"scenario_id": scenario.BASELINE_ID, "origin": "synthetic"}
    good = [v for v in a.verdicts() if a.standing(v) == "current"]
    rule, now = a.rule(), a.store.now()
    cards = []
    for r in a.reports():
        b, s = r["body"], r["body"]["score"]
        cards.append({**common, "run_id": r["run_id"], "subject": SUBJECT, "version": b["version"],
                      "set_id": b["set_id"], "set_hash": b["set_hash"], "rule_version": b["rule_version"],
                      "status": r["status"], "invalidated_reason": r["invalidated_reason"],
                      **{k: s[k] for k in ("overall", "critical", "other", "by_kind", "by_language", "wrong",
                                           "no_answer")},
                      "unsupported": len(s["unsupported"]), "attempt_cost_minor": s["cost"]["attempt_minor"],
                      "currency": "USD", "latency_ms": s["latency_ms"], "judged": b["judged"]["verdict"],
                      "reasons": b["judged"]["reasons"], "report_sha256": r["sha256"], "label": MADE_UP,
                      "disclosure": DISCLOSURE})
    return {
        "release_verdicts": good,
        "quality_constraints": [{**common, "subject": SUBJECT, "rule_version": rule["version"],
                                 "rule_hash": rule["rule_hash"], "floors_bp": rule["body"]["floors_bp"],
                                 "critical_from_minor": config()["critical_from_minor"], "currency": "USD",
                                 "allowed_versions": [v["version"] for v in good if v["verdict"] == "allowed"],
                                 "refused_versions": [v["version"] for v in good if v["verdict"] == "refused"],
                                 "to_reopen": config()["to_reopen"]["conditions"], "disclosure": DISCLOSURE}],
        "scorecards": cards, "decisions": decisions.all_latest(a.db, "DEC-29"),
        "evidence": [e for e in evidence.all_records(a.db, "EV-29") if evidence.is_current(e, now)]}


def write(a: Any, up: dict[int, dict[str, Any]], rev: str) -> dict[str, Any]:
    records = build(a)
    lost = sorted({i for d in records["decisions"] for i in d["evidence_ids"]}
                  - {e["evidence_id"] for e in records["evidence"]})
    if lost:
        raise evidence.EvidenceError(f"a decision cites evidence that is not current: {', '.join(lost)}")
    inputs = [{"stage": s, "source": f"exports/stage-{s}", "code_revision": u["code_revision"],
               "status": "incomplete" if u["problems"] else "real local export", "files": u["files"]}
              for s, u in up.items()]
    return exports.write(29, records, scenario=scenario.get(a.db, scenario.BASELINE_ID), inputs=inputs,
                         data_version=config()["data_version"], policy_version=config()["policy_version"], rev=rev)


def write_log(labels: dict[str, Any]) -> None:
    """The disagreements and how each was settled, for a spreadsheet."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(("item_id", "annotator_a", "annotator_b", "ruling", "reason", "origin"))
    say = {True: "enough", False: "not enough"}
    for x in labels["disagreements"]:
        w.writerow((x["item_id"], say[x["a"]], say[x["b"]], say[x["ruling"]["enough"]], x["ruling"]["reason"],
                    "synthetic reviewer fixture"))
    (paths.reports(29) / "disagreement_log.csv").write_text(out.getvalue(), encoding="utf-8", newline="\n")
