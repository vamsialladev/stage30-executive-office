"""Evidence records. One ID is one result: a new result needs a new ID.

A version change invalidates dependent evidence; expired or withdrawn evidence is never current.
"""

from __future__ import annotations

import json
from typing import Any

from meridian.core import labels
from meridian.core.db import Database
from meridian.core.ids import canonical

REQUIRED = ("evidence_id", "source", "method", "numerator", "denominator", "unit", "limitations", "date", "permission",
            "artifact", "origin", "status", "data_version", "policy_version", "code_version", "model_version",
            "expires_at")
VERSIONS = ("data_version", "policy_version", "code_version", "model_version")


class EvidenceError(ValueError):
    pass


def store(db: Database, body: dict[str, Any]) -> dict[str, Any]:
    missing = [k for k in REQUIRED if k not in body]
    if missing:
        raise EvidenceError(f"{body.get('evidence_id')}: missing {', '.join(missing)}")
    labels.label(body["origin"], body["status"], body.get("note"))
    with db.tx() as c:
        have = c.execute("SELECT body, validity FROM evidence WHERE evidence_id = ?", (body["evidence_id"],)).fetchone()
        if have and have["validity"] == "withdrawn":
            raise EvidenceError(f"{body['evidence_id']} was withdrawn; record new evidence under a new ID")
        if have and have["body"] == canonical(body):
            return body
        if have:
            raise EvidenceError(f"{body['evidence_id']} already holds another result; use a new ID")
        c.execute("INSERT INTO evidence VALUES (?, ?, 'current', NULL)",
                  (body["evidence_id"], canonical(body)))
    return body


def _load(row) -> dict[str, Any]:
    return {**json.loads(row["body"]), "validity": row["validity"], "validity_reason": row["validity_reason"]}


def get(db: Database, evidence_id: str) -> dict[str, Any]:
    row = db.one("SELECT * FROM evidence WHERE evidence_id = ?", (evidence_id,))
    if row is None:
        raise EvidenceError(f"unknown evidence {evidence_id}")
    return _load(row)


def all_records(db: Database, prefix: str = "EV-") -> list[dict[str, Any]]:
    return [_load(r) for r in db.rows("SELECT * FROM evidence WHERE evidence_id LIKE ? ORDER BY evidence_id",
                                      (f"{prefix}%",))]


def withdraw(db: Database, evidence_id: str, reason: str) -> None:
    get(db, evidence_id)
    with db.tx() as c:
        c.execute("UPDATE evidence SET validity = 'withdrawn', validity_reason = ? WHERE evidence_id = ?",
                  (reason, evidence_id))


def version_changed(db: Database, field: str, new: str, prefix: str = "EV-") -> list[str]:
    """Invalidate every current record produced under a different version of `field`. Returns the affected IDs.

    Each stage has its own data and policy versions, so a stage passes its own prefix and leaves the others alone."""
    if field not in VERSIONS:
        raise EvidenceError(f"unknown version field {field}")
    hit = [e["evidence_id"] for e in all_records(db, prefix)
           if e["validity"] == "current" and e[field] is not None and e[field] != new]
    with db.tx() as c:
        c.executemany("UPDATE evidence SET validity = 'invalidated', validity_reason = ? WHERE evidence_id = ?",
                      [(f"{field} changed to {new}", i) for i in hit])
    return hit


def is_current(e: dict[str, Any], now: str) -> bool:
    """ISO timestamps in one format compare correctly as text."""
    return e.get("validity", "current") == "current" and now < e["expires_at"]


def current(db: Database, now: str) -> list[dict[str, Any]]:
    return [e for e in all_records(db) if is_current(e, now)]
