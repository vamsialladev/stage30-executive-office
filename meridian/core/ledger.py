"""Financial entries and benefits. One owner per benefit; a duplicate fingerprint is rejected.

Forecasts and observations are never added together: `total` needs the kind.
"""

from __future__ import annotations

import json
from typing import Any

from meridian.core import evidence
from meridian.core.db import Database
from meridian.core.ids import canonical, payload_hash

BENEFIT_TYPES = ("time_released", "cash_saved", "revenue", "cost_avoided")
KINDS = ("forecast", "observation")
ENTRY_FIELDS = ("entry_id", "benefit_id", "owner", "period", "amount_minor", "currency", "unit", "cost_category",
                "kind", "evidence_id", "status", "scenario_id")


class LedgerError(ValueError):
    pass


def _one_owner(owner: Any) -> None:
    if not isinstance(owner, str) or not owner.strip() or any(sep in owner for sep in (",", ";", "/", "&", " and ")):
        raise LedgerError("exactly one owner is required")


def add_entry(db: Database, e: dict[str, Any]) -> dict[str, Any]:
    if set(e) != set(ENTRY_FIELDS):
        raise LedgerError(f"entry fields must be exactly {ENTRY_FIELDS}")
    _one_owner(e["owner"])
    if type(e["amount_minor"]) is not int:
        raise LedgerError("amount_minor must be integer cents")
    if e["kind"] not in KINDS:
        raise LedgerError(f"kind must be one of {KINDS}")
    if e["benefit_id"] and not db.one("SELECT 1 FROM benefits WHERE benefit_id = ?", (e["benefit_id"],)):
        raise LedgerError(f"unknown benefit {e['benefit_id']}")
    with db.tx() as c:
        if c.execute("SELECT 1 FROM financial_entries WHERE entry_id = ?", (e["entry_id"],)).fetchone():
            raise LedgerError(f"entry {e['entry_id']} already exists")
        c.execute(f"INSERT INTO financial_entries VALUES ({','.join('?' * len(ENTRY_FIELDS))})",
                  tuple(e[k] for k in ENTRY_FIELDS))
    return e


def fingerprint(process: str, metric: str, population: str, period: str, type_: str) -> str:
    return payload_hash([p.strip().casefold() for p in (process, metric, population, period, type_)])


def add_benefit(db: Database, *, benefit_id: str, owner: str, initiative_id: str, type_: str, process: str,
                metric: str, population: str, period: str) -> dict[str, Any]:
    _one_owner(owner)
    if type_ not in BENEFIT_TYPES:
        raise LedgerError(f"type must be one of {BENEFIT_TYPES}")
    fp = fingerprint(process, metric, population, period, type_)
    body = {"benefit_id": benefit_id, "owner": owner, "initiative_id": initiative_id, "type": type_,
            "fingerprint": fp, "process": process, "metric": metric, "population": population, "period": period}
    with db.tx() as c:
        dup = c.execute("SELECT benefit_id FROM benefits WHERE fingerprint = ? OR benefit_id = ?",
                        (fp, benefit_id)).fetchone()
        if dup:
            raise LedgerError(f"duplicate benefit: already recorded as {dup['benefit_id']}")
        # The hash knows the type. The same hours recorded again as cash are still the same hours.
        same = [" ".join(p.split()).casefold() for p in (process, metric, population, period)]
        for r in c.execute("SELECT body FROM benefits").fetchall():
            b = json.loads(r["body"])
            if [" ".join(b[k].split()).casefold() for k in ("process", "metric", "population", "period")] == same:
                raise LedgerError(f"duplicate benefit: already recorded as {b['benefit_id']}")
        c.execute("INSERT INTO benefits VALUES (?,?,?,?,?,?)",
                  (benefit_id, owner, initiative_id, type_, fp, canonical(body)))
    return body


def total(db: Database, *, kind: str, scenario_id: str) -> int:
    if kind not in KINDS:
        raise LedgerError("name the kind: forecasts and observations are never summed together")
    return db.one("SELECT COALESCE(SUM(amount_minor), 0) AS n FROM financial_entries "
                  "WHERE kind = ? AND scenario_id = ?", (kind, scenario_id))["n"]


def verified_total(db: Database, *, scenario_id: str, type_: str, now: str) -> dict[str, Any]:
    """Observed benefits of one type whose evidence still counts. An entry whose evidence was withdrawn, invalidated,
    has expired or cannot be found stays in the ledger, and is listed here with the reason instead of being counted."""
    if type_ not in BENEFIT_TYPES:
        raise LedgerError(f"name one type: {BENEFIT_TYPES}. Time, cash and revenue are never summed together")
    counted, left_out = [], []
    for e in db.rows("SELECT f.* FROM financial_entries f JOIN benefits b ON b.benefit_id = f.benefit_id WHERE "
                     "f.scenario_id = ? AND f.kind = 'observation' AND b.type = ? ORDER BY f.entry_id",
                     (scenario_id, type_)):
        try:
            ev = evidence.get(db, e["evidence_id"])
        except evidence.EvidenceError:
            why = "no evidence record"
        else:
            why = None if evidence.is_current(ev, now) else (
                f"{ev['validity']}: {ev['validity_reason']}" if ev["validity"] != "current" else "expired")
            if why is None and (e["status"], ev["status"]) != ("measured", "measured"):
                why = "not measured"
        (left_out if why else counted).append({"entry_id": e["entry_id"], "benefit_id": e["benefit_id"],
                                               "amount_minor": e["amount_minor"], "reason": why})
    return {"total_minor": sum(x["amount_minor"] for x in counted), "counted": counted, "left_out": left_out}


def entries(db: Database, scenario_id: str) -> list[dict[str, Any]]:
    return [dict(r) for r in db.rows("SELECT * FROM financial_entries WHERE scenario_id = ? ORDER BY entry_id",
                                     (scenario_id,))]
