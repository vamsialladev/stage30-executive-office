"""Who may recommend, approve, run and hear appeals, and from when. Any past day can be rebuilt from the records."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from meridian.core.db import Database
from meridian.stages.s25_config import InvalidRequest, NotAllowedNow, NotFound, identities, role_name

RIGHTS = ("recommender", "approver", "operator", "appeal_owner")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)


def is_day(x: Any) -> bool:
    """A real calendar day, written YYYY-MM-DD. 2027-02-31 is not one."""
    if not isinstance(x, str) or not DAY.fullmatch(x):
        return False
    try:
        date.fromisoformat(x)
    except ValueError:
        return False
    return True


def at(db: Database, decision_id: str, moment: str) -> dict[str, Any]:
    """The rights in force at a moment. A bare date means the end of that day."""
    if is_day(moment):
        moment += "T23:59:59Z"
    elif not re.fullmatch(DAY.pattern + r"T\d{2}:\d{2}:\d{2}Z", moment, re.ASCII):
        raise InvalidRequest("give the date as YYYY-MM-DD")
    row = db.one(
        "SELECT * FROM decision_rights WHERE decision_id = ? AND valid_from <= ? "
        "ORDER BY valid_from DESC, entry DESC LIMIT 1",
        (decision_id, moment),
    )
    if row is None:
        raise NotFound(f"nobody held a right on {decision_id[:20]} on that day")
    following = db.one(
        "SELECT MIN(valid_from) AS t FROM decision_rights WHERE decision_id = ? AND valid_from > ?",
        (decision_id, row["valid_from"]),
    )["t"]
    return {
        "decision_id": decision_id,
        **{r: row[r] for r in RIGHTS},
        "names": {r: role_name(row[r]) for r in RIGHTS},
        "valid_from": row["valid_from"],
        "valid_until": following,
        "reason": row["reason"],
    }


def history(db: Database, decision_id: str) -> list[dict[str, Any]]:
    return [
        at(db, decision_id, r["valid_from"])
        for r in db.rows(
            "SELECT DISTINCT valid_from FROM decision_rights WHERE decision_id = ? ORDER BY valid_from", (decision_id,)
        )
    ]


def grant(
    db: Database, decision_id: str, rights: dict[str, str], valid_from: str, reason: str, by: str, ts: str
) -> None:
    if len({rights[r] for r in ("recommender", "approver", "appeal_owner")}) != 3:
        raise NotAllowedNow("the recommender, the approver and the appeal owner must be three different roles")
    with db.tx() as c:
        last = c.execute(
            "SELECT MAX(valid_from) AS t FROM decision_rights WHERE decision_id = ?", (decision_id,)
        ).fetchone()["t"]
        if last and valid_from <= last:
            raise NotAllowedNow("rights change going forward only, after the last change on record")
        c.execute(
            "INSERT INTO decision_rights (decision_id, recommender, approver, operator, appeal_owner, valid_from, "
            "reason, recorded_by, recorded_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (decision_id, *(rights[r] for r in RIGHTS), valid_from, reason, by, ts),
        )


def may_hold(user_id: str, tenant: str) -> None:
    who = identities().get(user_id)
    if who is None or who.tenant != tenant or who.role in ("engineer", "analyst", "reviewer"):  # accounts payable
        raise InvalidRequest("a right can go only to a decision role in this division")
