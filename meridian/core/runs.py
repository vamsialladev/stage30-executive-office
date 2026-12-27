"""Evaluation runs. A run is never edited. If it turns out to be invalid it is kept, with the reason, for good."""

from __future__ import annotations

import json
from typing import Any

from meridian.core.db import Database
from meridian.core.ids import canonical

REQUIRED = ("run_id", "code_revision", "dataset_version", "split", "model", "configuration", "attempts", "errors",
            "cost", "latency_p50", "latency_p95", "environment")


class RunError(ValueError):
    pass


def record(db: Database, body: dict[str, Any], *, stage: int, subject: str, ts: str) -> dict[str, Any]:
    """`subject` is what was judged, for example "payment-assistant@1.2.0"."""
    missing = [k for k in REQUIRED if k not in body]
    if missing:
        raise RunError(f"{body.get('run_id')}: missing {', '.join(missing)}")
    if type(body["attempts"]) is not int or type(body["errors"]) is not int or not \
            0 <= body["errors"] <= body["attempts"]:
        raise RunError("attempts and errors must be whole numbers, and errors no more than attempts")
    if "status" in body or "invalidated_reason" in body:
        raise RunError("the status is kept beside the run, not in it")
    with db.tx() as c:
        have = c.execute("SELECT * FROM evaluation_runs WHERE run_id = ?", (body["run_id"],)).fetchone()
        if have:
            if (have["body"], have["stage"], have["subject"]) != (canonical(body), stage, subject):
                raise RunError(f"{body['run_id']} already holds another run; a new run needs a new ID")
        else:
            c.execute("INSERT INTO evaluation_runs VALUES (?,?,?,?,?)",
                      (body["run_id"], stage, subject, canonical(body), ts))
    return get(db, body["run_id"])


def _load(row: Any) -> dict[str, Any]:
    return {**json.loads(row["body"]), "stage": row["stage"], "subject": row["subject"],
            "status": "invalidated" if row["reason"] else "current", "invalidated_reason": row["reason"]}


SQL = ("SELECT r.*, x.reason FROM evaluation_runs r LEFT JOIN evaluation_run_changes x ON x.run_id = r.run_id ")


def get(db: Database, run_id: str) -> dict[str, Any]:
    row = db.one(f"{SQL}WHERE r.run_id = ?", (run_id,))
    if row is None:
        raise RunError(f"unknown run {run_id}")
    return _load(row)


def for_subject(db: Database, subject: str) -> list[dict[str, Any]]:
    """Every run of this version, the invalid ones included."""
    return [_load(r) for r in db.rows(f"{SQL}WHERE r.subject = ? ORDER BY r.run_id", (subject,))]


def invalidate(db: Database, run_id: str, reason: str, actor: str, ts: str) -> dict[str, Any]:
    """There is no way back: run it again under a new ID."""
    if not reason.strip():
        raise RunError("say why the run is invalid")
    with db.tx() as c:
        if get(db, run_id)["status"] == "current":
            c.execute("INSERT INTO evaluation_run_changes VALUES (?,?,?,?)", (run_id, reason, actor, ts))
    return get(db, run_id)
