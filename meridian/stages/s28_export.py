"""Stage 28's published records: the traced payment for Stage 30, loyalty cases for 26, tasks for 27 and 29."""

from __future__ import annotations

from typing import Any

from meridian.core import decisions, evidence, exports, scenario
from meridian.core.clock import START, iso
from meridian.core.ids import make_id
from meridian.stages import s28_data
from meridian.stages.s28_config import ETEC, FINS, HOSP, config
from meridian.stages.s28_loyalty import days_since, walk

RECORDS = ("first_path_trace", "division_summaries", "loyalty_cases", "outcome_counts", "representative_tasks",
           "decisions", "evidence")
DECISION = {"t-fins": "DEC-280001", "t-hosp": "DEC-280002", "t-como": "DEC-280003", "t-etec": "DEC-280004"}


def trace(office: Any, r: dict[str, Any], common: dict[str, Any]) -> list[dict[str, Any]]:
    """One line per step from the first match to the final balance, with the IDs that join them."""
    base = {**common, "tenant": FINS, "case_id": None, "amount_minor": None, "record_id": None}
    if r["payments"]["status"] != "complete":
        return [{**base, "step": 1, "stage": 28, "what": "path_incomplete", "ts": None, "status": "not_measured",
                 "detail": "; ".join(r["payments"]["problems"])}]
    case = next(c for c in office.store.cases(FINS))
    p = office.store.latest(case["case_id"])["body"]
    rows = [(23, e["type"], e["ts"], None, e["event_id"]) for e in p["case"]["events"]]
    rows += [(24, "refund_requested", p["request"]["requested_at"], p["request"]["payload"]["amount_minor"],
              p["request"]["action_key"])]
    rows += [(24, f"refund_{a['outcome']}", a["ts"], None, a["approval_id"]) for a in p["request"]["approvals"]]
    rows += [(24, "refund_paid", p["receipt"]["executed_at"], p["receipt"]["amount_minor"], p["receipt"]["receipt_id"]),
             (24, "refund_booked", p["receipt"]["posted_at"], p["receipt"]["ledger_amount_minor"],
              p["receipt"]["ledger_entry_id"])]
    log = office.store.history(case)
    rows += [(28, e["type"], e["ts"], e["payload"].get("difference_minor") or e["payload"].get("corrected_minor")
              or e["payload"].get("claimed_minor"), e["event_id"]) for e in log if e["type"] != "correction_posted"]
    done = next(e for e in log if e["type"] == "correction_posted")
    paid_at = office.payments.entries(case)[-1]["executed_at"]
    rows += [(28, "difference_paid", paid_at, done["payload"]["paid_minor"], done["payload"]["receipt_id"])]
    rows += [(28, f"{e['kind']}_booked", e["posted_at"], e["amount_minor"], e["entry_id"])
             for e in office.payments.entries(case)[1:]]
    rows += [(28, "final_balance", done["ts"], done["payload"]["balance_minor"], done["event_id"])]
    return [{**base, "case_id": case["case_id"], "step": n, "stage": s, "what": w, "ts": ts, "amount_minor": a,
             "record_id": i, "status": "measured", "detail": None} for n, (s, w, ts, a, i) in enumerate(rows, 1)]


def tasks(common: dict[str, Any], each: int = 12) -> list[dict[str, Any]]:
    """Held-out loyalty cases and the invoices, with the right answer. Text in them was written by others."""
    answers, out = s28_data.load("answers"), []
    held = [c for c in s28_data.load("loyalty_cases")["records"] if c["split"] == "held_out"][:each]
    for c in held:
        out.append((HOSP, "missing_credit", c["case_id"], c["note"], answers["loyalty"][c["case_id"]]["action"],
                    walk(c)["action"]))
    for x in s28_data.load("invoices")["invoices"][:each]:
        k = answers["invoices"][x["case_id"]]["kind"]
        out.append((ETEC, "invoice", x["case_id"], x["text"], "matched" if k == "ok" else k, None))
    return [{**common, "task_id": make_id("TSK", 280001 + n), "tenant": t, "kind": k, "case_id": i, "text": s,
             "right_answer": right, "rule_answer": rule, "status": "measured"}
            for n, (t, k, i, s, right, rule) in enumerate(out)]


def build(office: Any, r: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    db, st = office.db, office.store
    common = {"scenario_id": scenario.BASELINE_ID, "origin": "synthetic"}
    work = {"t-fins": None, "t-hosp": "loyalty", "t-como": "stock", "t-etec": "invoices"}
    divisions = []
    for tenant, d in config()["divisions"].items():
        c, s = r["comparisons"].get(work[tenant] or ""), r["surge"][tenant]
        divisions.append({**common, "tenant": tenant, "division": d["name"], "problem": d["problem"],
                          "owner": d["owner"], "cases": len(st.cases(tenant)), "compared": c["question"] if c else None,
                          "winner_on_the_measure": c["winner"] if c else None,
                          "simplest_option_won": c["simplest_wins"] if c else None, "decision_id": DECISION[tenant],
                          "surge_peak_backlog": s["peak_backlog"], "surge_days_to_clear": s["days_to_clear"],
                          "surge_status": "projected", "status": "measured",
                          "complete": tenant != "t-fins" or r["payments"]["status"] == "complete"})
    loyal = [{**common, "tenant": HOSP, "case_id": c["case_id"], "property": c["body"]["property"],
              "days_since_stay": days_since(c["body"]), "points": c["body"]["points"],
              "cause": walk(c["body"])["cause"], "action": walk(c["body"])["action"], "state": st.state(c),
              "status": "measured"} for c in st.cases(HOSP)]
    now = iso(START)
    return {"first_path_trace": trace(office, r, common), "division_summaries": divisions, "loyalty_cases": loyal,
            "outcome_counts": [{**common, "tenant": t, "state": s, "count": n, "status": "measured"}
                               for t, x in r["states"].items() for s, n in x.items()],
            "representative_tasks": tasks(common), "decisions": decisions.all_latest(db, "DEC-28"),
            "evidence": [e for e in evidence.all_records(db, "EV-28") if evidence.is_current(e, now)]}


def write(office: Any, r: dict[str, Any], rev: str) -> dict[str, Any]:
    records = build(office, r)
    have = {e["evidence_id"] for e in records["evidence"]}
    lost = sorted({i for d in records["decisions"] for i in d["evidence_ids"]} - have)
    if lost:
        raise evidence.EvidenceError(f"a decision cites evidence that is not current: {', '.join(lost)}")
    ok = r["payments"]["status"] == "complete"
    inputs = [{"stage": s, "source": f"exports/stage-{s}", "code_revision": r["payments"]["revisions"][str(s)],
               "status": "real local export" if ok else "incomplete",
               "files": r["payments"]["files"][str(s)]} for s in (23, 24)]
    return exports.write(28, {k: records[k] for k in RECORDS}, scenario=scenario.get(office.db, scenario.BASELINE_ID),
                         inputs=inputs, data_version=config()["data_version"],
                         policy_version=config()["policy_version"], rev=rev)
