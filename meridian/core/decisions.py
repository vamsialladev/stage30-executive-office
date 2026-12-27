"""Decision records. Never edited: a change is a new version. The approver is never the recommender."""

from __future__ import annotations

import json
from typing import Any

from meridian.core.db import Database
from meridian.core.ids import canonical

REQUIRED = ("decision_id", "question", "alternatives", "evidence_ids", "recommendation", "recommender", "approver",
            "operator", "appeal_owner", "rationale", "dissent", "expiry", "review_date", "rollback_trigger")


class DecisionError(ValueError):
    pass


def record(db: Database, body: dict[str, Any]) -> dict[str, Any]:
    missing = [k for k in REQUIRED if not body.get(k)]
    if missing:
        raise DecisionError(f"decision is missing {', '.join(missing)}")
    if body["approver"].strip().casefold() == body["recommender"].strip().casefold():
        raise DecisionError("the approver must be a different role from the recommender")
    if sum(bool(a.get("chosen")) for a in body["alternatives"]) != 1:
        raise DecisionError("exactly one alternative must be marked chosen")
    if any(not a.get("reason") for a in body["alternatives"]):
        raise DecisionError("every alternative needs a reason")
    with db.tx() as c:
        last = c.execute("SELECT MAX(version) AS v FROM decisions WHERE decision_id = ?",
                         (body["decision_id"],)).fetchone()["v"]
        if last:
            prior = latest(db, body["decision_id"])
            if canonical({k: prior.get(k) for k in body}) == canonical(body):
                return prior
        out = {**body, "version": (last or 0) + 1, "supersedes": f"{body['decision_id']}@v{last}" if last else None}
        c.execute("INSERT INTO decisions VALUES (?,?,?,?)",
                  (body["decision_id"], out["version"], canonical(out), out["supersedes"]))
    return out


def latest(db: Database, decision_id: str) -> dict[str, Any]:
    row = db.one("SELECT body FROM decisions WHERE decision_id = ? ORDER BY version DESC LIMIT 1", (decision_id,))
    if row is None:
        raise DecisionError(f"unknown decision {decision_id}")
    return json.loads(row["body"])


def history(db: Database, decision_id: str) -> list[dict[str, Any]]:
    return [json.loads(r["body"]) for r in
            db.rows("SELECT body FROM decisions WHERE decision_id = ? ORDER BY version", (decision_id,))]


def all_latest(db: Database, prefix: str = "DEC-") -> list[dict[str, Any]]:
    """The latest version of each decision. A stage passes its own prefix, for example DEC-23."""
    ids = [r["decision_id"] for r in db.rows("SELECT DISTINCT decision_id FROM decisions WHERE decision_id LIKE ? "
                                             "ORDER BY decision_id", (f"{prefix}%",))]
    return [latest(db, i) for i in ids]
