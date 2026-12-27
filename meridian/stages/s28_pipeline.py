"""The Stage 28 run from start to finish: four divisions on one office, compared, decided and exported."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from meridian import paths
from meridian.core import evidence, revision, runs, scenario
from meridian.core.approvals import AccessError
from meridian.core.db import Database
from meridian.stages import s23_pipeline, s28_data, s28_demand, s28_inputs, s28_invoices, s28_loyalty, s28_surge
from meridian.stages.s23_config import identify
from meridian.stages.s24_provider import Provider
from meridian.stages.s28_config import COMO, ETEC, FINS, HOSP, config
from meridian.stages.s28_invoices import Invoices
from meridian.stages.s28_loyalty import Loyalty
from meridian.stages.s28_payments import Corrections
from meridian.stages.s28_store import Store, ensure

FIRST_CASE = "CASE-000002"
LABEL = "synthetic · measured"
STAFF = {"customer": "u-cust-7", "analyst": "u-analyst-2", "reviewer": "u-reviewer-1", "involved": "u-reviewer-2",
         "risk": "u-risk-1", "operator": "u-operator-1", "hosp": "u-hosp-1", "hosp_manager": "u-hosp-2",
         "como_lead": "u-como-2", "etec_lead": "u-etec-2"}


class Office:
    """The four divisions on one store. Payments use the same simulated provider as Stage 24."""

    def __init__(self, db: Database, provider: Provider | None = None, upstream: Any = None, **kw: Any):
        self.db, self.store = db, Store(db)
        self.provider = provider or Provider(paths.provider_path(db.path))
        self.payments = Corrections(self.store, self.provider, upstream or s28_inputs.load, **kw)
        self.loyalty = Loyalty(self.store)
        self.invoices = Invoices(self.store, s28_data.load("invoices"))

    def close(self) -> None:
        self.provider.close()
        self.db.close()


def open_office(path: Path | None = None, **kw: Any) -> Office:
    return Office(s23_pipeline.open_store(path or paths.db_path()), **kw)


def has_run(db: Database) -> bool:
    ensure(db)
    return db.count("ops_cases") > 0


def people() -> dict[str, Any]:
    return {k: identify(v) for k, v in STAFF.items()}


def bring_in(office: Office) -> dict[str, Any]:
    """Open every case. A payment path that cannot be read says so. It is never shown as zero."""
    up = office.payments.upstream()
    try:
        office.payments.bring_in(FIRST_CASE)
        status = {"status": "ready", "problems": []}
    except ValueError as exc:
        status = {"status": "incomplete", "problems": up["problems"] or [str(exc)]}
    for c in s28_data.load("loyalty_cases")["records"]:
        office.loyalty.bring_in(c)
    for x in office.invoices.data["invoices"]:
        office.invoices.bring_in(x)
    return {**status, "revisions": up["revisions"], "files": up["files"]}


def correct(office: Office, repeats: int = 4) -> dict[str, Any]:
    """The first path: appeal, ruling, separate approval, payment, and the same request again."""
    p, pay = people(), office.payments
    refused = []
    pay.appeal(p["customer"], FIRST_CASE, "demo:appeal", "bank_fee", 1500, "My bank charged $15 for the late payment")
    for who in ("involved", "hosp"):
        try:
            pay.review(p[who], FIRST_CASE, f"demo:review:{who}", "correct", "The fee was caused by our mistake", 150500)
        except AccessError as exc:
            refused.append({"who": p[who].user_id, "answer": str(exc)})
    pay.review(p["reviewer"], FIRST_CASE, "demo:review", "correct", "The bank fee followed from our mistake", 150500)
    due = pay.view(p["risk"], FIRST_CASE)["payment"]
    pay.approve_payment(p["risk"], FIRST_CASE, "demo:approve", due["payload_hash"])
    calls = office.provider.refund_calls
    first = pay.pay(p["operator"], FIRST_CASE, due["action_key"], due["amount_minor"])
    again = [pay.pay(p["operator"], FIRST_CASE, due["action_key"], due["amount_minor"]) for _ in range(repeats)]
    receipts = [r for r in office.provider.receipts(FINS) if r["action_key"] == due["action_key"]]
    v = pay.view(p["reviewer"], FIRST_CASE)
    return {"status": "complete", "case_id": FIRST_CASE, "first_minor": v["entries"][0]["paid_minor"],
            "corrected_minor": -v["balance"]["booked_minor"], "difference_minor": due["amount_minor"],
            "times_sent": 1 + repeats, "replayed": sum(a["replayed"] for a in again) + first["replayed"],
            "receipts": len(receipts), "provider_calls": office.provider.refund_calls - calls, "refused": refused,
            "balance": v["balance"], "entries": v["entries"]}


def play(office: Office, leave: int = 3) -> dict[str, Any]:
    """People work some of the queue and leave some of it, so the app has something to show."""
    p, st = people(), office.store
    waiting = [c["case_id"] for c in st.cases(HOSP) if st.state(c) == "request_replay"]
    for i in waiting[: len(waiting) - leave]:
        office.loyalty.request_replay(p["hosp"], i, f"demo:ask:{i}")
        office.loyalty.approve_replay(p["hosp_manager"], i, f"demo:yes:{i}")
    office.loyalty.request_replay(p["hosp"], waiting[-1], f"demo:ask:{waiting[-1]}")
    for c in st.cases(ETEC):
        flags = office.invoices.view(p["etec_lead"], c["case_id"])["flags"]
        if "order_not_found" in flags or "vendor_mismatch" in flags:
            office.invoices.decide(p["etec_lead"], c["case_id"], f"demo:back:{c['case_id']}", "send_back",
                                   "The supplier must send the right order number")
    return {"credits_posted": office.db.count("s28_credits"), "credits_waiting": leave,
            "invoices_waiting": sum(st.state(c) == "needs_a_person" for c in st.cases(ETEC))}


def compare() -> dict[str, dict[str, Any]]:
    answers, sales = s28_data.load("answers"), s28_data.load("demand")
    demand = s28_demand.compare(sales["products"])
    return {"loyalty": s28_loyalty.compare(s28_data.load("loyalty_cases")["records"], answers["loyalty"]),
            "demand": demand, "stock": s28_demand.allocate(sales, demand["winner"]),
            "invoices": s28_invoices.compare(s28_data.load("invoices"), answers["invoices"])}


def record_runs(db: Database, c: dict[str, dict[str, Any]], rev: str, ts: str) -> None:
    """One evaluation run for each option that sorts cases. Nothing was timed and nothing was paid for."""
    for key in ("loyalty", "invoices"):
        for i, o in enumerate(c[key]["options"], 1):
            runs.record(db, {"run_id": f"s28-{key}-{i}", "code_revision": rev,
                             "dataset_version": config()["data_version"], "model": o["name"],
                             "split": "held_out" if key == "loyalty" else "all",
                             "configuration": {"rule": config()["choice_rule"]["floor_right_bp"]},
                             "attempts": o["cases"], "errors": o["wrong"], "cost": None, "latency_p50": None,
                             "latency_p95": None, "environment": "local, ordinary code, no model called"},
                        stage=28, subject=f"{key}:{o['name']}", ts=ts)


def states(office: Office) -> dict[str, dict[str, int]]:
    return {t: dict(sorted(Counter(office.store.state(c) for c in office.store.cases(t)).items()))
            for t in config()["divisions"]}


def fresh(db_path: Path | None = None) -> int:
    """For a live demo: every case has arrived and nobody has worked one. Needs Stage 24's demo in the same database."""
    office = open_office(db_path)
    try:
        if has_run(office.db):
            raise RuntimeError("Stage 28 has already run on this database. Run `python -m meridian reset` first.")
        if not office.provider.receipts(FINS):
            raise RuntimeError("No refund has been paid yet. Run `python -m meridian demo --stage 24` first.")
        ready = bring_in(office)
        if ready["status"] != "ready":
            raise RuntimeError("; ".join(ready["problems"]))
        return office.db.count("ops_cases")
    finally:
        office.close()


def demo(db_path: Path | None = None) -> dict[str, Any]:
    from meridian.stages import s28_decisions, s28_export, s28_scenarios
    office = open_office(db_path)
    try:
        if has_run(office.db):
            raise RuntimeError("Stage 28 has already run on this database. Rebuild with `python -m meridian demo`.")
        evidence.version_changed(office.db, "data_version", config()["data_version"], "EV-28")
        ready = bring_in(office)
        paid = {**ready, **correct(office)} if ready["status"] == "ready" else ready
        worked, c, rev = play(office), compare(), revision.code_revision()
        lead = people()["como_lead"]
        for n, product in enumerate(sorted({x["product"] for x in c["stock"]["last_week"]}), 1):
            row = next(x for x in c["stock"]["last_week"] if x["product"] == product and x["method"] == "fixed shares")
            case_id = f"CASE-{281000 + n:06d}"
            office.store.open(case_id, COMO, "stock", {"product": product, "week": row["week"]})
            office.store.emit(office.store.cases(COMO)[-1], lead.user_id, f"stock:{case_id}", "stock_allocated",
                              "allocated", {"method": row["method"], "units": row["allocated"]})
        r = {"payments": paid, "work": worked, "comparisons": c, "summary": s28_decisions.summary(c),
             "surge": s28_surge.all_divisions(), "scenarios": s28_scenarios.run_all(), "states": states(office),
             "refusals": office.db.count("ops_refusals")}
        scenario_id = scenario.get(office.db, scenario.BASELINE_ID)["scenario_id"]
        s28_decisions.store_evidence(office.db, r, rev)
        s28_decisions.record(office.db, r, scenario_id)
        record_runs(office.db, c, rev, office.store.now())
        for name, body in {"first_path": paid, "comparisons": {
                **{k: {**x, "label": "synthetic · projected" if k == "stock" else LABEL} for k, x in c.items()},
                "summary": r["summary"]},
                           "surge": {**r["surge"], "label": "synthetic · projected"},
                           "scenarios_observed": r["scenarios"],
                           "states": {"states": r["states"], "work": worked, "label": LABEL}}.items():
            s23_pipeline.write_json(paths.reports(28) / f"{name}.json", body)
        r["manifest"] = s28_export.write(office, r, rev)
        return r
    finally:
        office.close()
