"""Synthetic sign-up cohorts: who registers, who gets a first reconciled statement, who is still active each week.

Segments differ in more than the bank feed, so nothing here shows that the feed causes retention. It shows where the
loss is, which is enough to choose an experiment. There were no customer interviews.
"""

from __future__ import annotations

import math
import random
from typing import Any

from meridian.core.db import Database
from meridian.core.ids import make_id
from meridian.stages.s23_config import config

Z95 = 1.959964


def wilson(k: int, n: int) -> list[float] | None:
    """95% Wilson interval as proportions. None when there is nothing to divide by."""
    if n == 0:
        return None
    p, z2 = k / n, Z95 ** 2
    mid = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = Z95 * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return [round(max(0.0, mid - half), 4), round(min(1.0, mid + half), 4)]


def generate(seed: int, overrides: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    c = {**config()["cohorts"], **(overrides or {})}
    rng = random.Random(seed + 1)
    out: list[dict[str, Any]] = []
    for week in range(1, c["weeks"] + 1):
        for seg in config()["segments"]:
            n = round(c["registrations_first_week"][seg] + c["registrations_growth_per_week"][seg] * (week - 1))
            for _ in range(n):
                active = rng.random() < c["activation"][seg]
                leave = c["weekly_leave_activated" if active else "weekly_leave_not_activated"][seg]
                weeks = 0
                while weeks < c["follow_up_weeks"] and rng.random() >= leave:
                    weeks += 1
                out.append({"account_id": make_id("ACC", len(out) + 1), "segment": seg, "week": week,
                            "activated": int(active), "weeks_active": weeks})
    return out


def store(db: Database, rows: list[dict[str, Any]]) -> None:
    with db.tx() as c:
        c.executemany("INSERT OR REPLACE INTO cohorts VALUES (:account_id, :segment, :week, :activated, "
                      ":weeks_active)", rows)


def load(db: Database) -> list[dict[str, Any]]:
    return [dict(r) for r in db.rows("SELECT * FROM cohorts ORDER BY account_id")]


def _rate(k: int, n: int) -> dict[str, Any]:
    return {"numerator": k, "denominator": n, "rate": round(k / n, 4) if n else None, "interval": wilson(k, n)}


def report(rows: list[dict[str, Any]]) -> dict[str, Any]:
    c = config()["cohorts"]
    weeks = range(1, c["weeks"] + 1)
    per_week = [sum(r["week"] == w for r in rows) for w in weeks]
    segs: dict[str, Any] = {}
    lost_all = sum(r["weeks_active"] < 4 for r in rows)
    for seg, meta in config()["segments"].items():
        mine = [r for r in rows if r["segment"] == seg]
        lost = [r for r in mine if r["weeks_active"] < 4]
        curve = []
        for w in range(c["follow_up_weeks"] + 1):
            # Only cohorts observed long enough count. The rest are unknown, not lost.
            seen = [r for r in mine if r["week"] + w <= c["observed_through_week"]]
            curve.append({"week": w, **_rate(sum(r["weeks_active"] >= w for r in seen), len(seen)),
                          "cohorts_observed": len({r["week"] for r in seen})})
        segs[seg] = {"name": meta["name"], "feed": meta["feed"], "registrations": len(mine),
                     "activation": _rate(sum(r["activated"] for r in mine), len(mine)),
                     "week4": _rate(len(mine) - len(lost), len(mine)), "lost_by_week4": len(lost),
                     "share_of_loss": round(len(lost) / lost_all, 4) if lost_all else None,
                     "lost_not_activated": sum(not r["activated"] for r in lost), "curve": curve}
    total = len(rows)
    return {"registrations": total, "registrations_per_week": per_week,
            "registration_growth_x": round(per_week[-1] / per_week[0], 2) if per_week[0] else None,
            "week4": _rate(total - lost_all, total), "lost_by_week4": lost_all, "segments": segs,
            "largest_loss_segment": max(segs, key=lambda s: segs[s]["lost_by_week4"]),
            "basis": "Synthetic usage data. No customer interviews were held, and segment differences are not causal.",
            "label": "synthetic · measured"}
