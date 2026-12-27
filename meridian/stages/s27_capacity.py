"""Capacity on a simulated clock: a queue forecast for our own machines, and an outage of the outside model."""

from __future__ import annotations

import heapq
import math
import random
import sqlite3
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from meridian.stages.s23_cases import InvalidRequest
from meridian.stages.s27_config import MEASURED, PROJECTED, config

RUNS = 40


def percentile(xs: list[float], q: float) -> float | None:
    return sorted(xs)[max(0, math.ceil(q * len(xs)) - 1)] if xs else None


def queue(per_hour: int, seed: int = 27, **change: Any) -> dict[str, Any]:
    """Random arrivals, a few workers and one waiting line. A task that finds the line full is refused and counted."""
    c = {**config()["capacity"], **change}
    if type(per_hour) is not int or not 1 <= per_hour <= 10_000:
        raise InvalidRequest("tasks an hour must be a whole number from 1 to 10000")
    rng, end = random.Random(f"{seed}:{per_hour}"), c["hours"] * 3600
    free = [float(c["cold_start_seconds"])] * c["workers"]
    heapq.heapify(free)
    at, sent, refused, deepest, times, starts = 0.0, 0, 0, 0, [], []
    while (at := at + rng.expovariate(per_hour / 3600)) < end:
        sent += 1
        while starts and starts[0] <= at:
            heapq.heappop(starts)
        if len(starts) >= c["queue_limit"]:
            refused += 1
            continue
        begin = max(at, heapq.heappop(free))
        done = begin + rng.uniform(0.5, 1.5) * c["service_seconds"]
        heapq.heappush(free, done)
        if begin > at:
            heapq.heappush(starts, begin)
        deepest = max(deepest, len(starts))
        times.append(done - at)
    limit = c["workers"] * 3600 // c["service_seconds"]
    return {
        "tasks_an_hour": per_hour,
        "sent": sent,
        "answered": len(times),
        "refused": refused,
        "refused_bp": refused * 10_000 // sent if sent else 0,
        "deepest_queue": deepest,
        "busy_bp": per_hour * 10_000 // limit,
        "limit_an_hour": limit,
        **{f"p{int(q * 100)}_s": round(percentile(times, q) or 0) for q in (0.5, 0.95, 0.99)},
    }


def forecast(**change: Any) -> dict[str, Any]:
    c = {**config()["capacity"], **change}
    rows = []
    for n in c["loads_an_hour"]:  # one run is luck, so each load runs with many seeds
        many = [queue(n, seed, **change)["refused"] for seed in range(RUNS)]
        rows.append({**queue(n, **change), "runs": RUNS, "runs_with_refusals": sum(x > 0 for x in many)})
    ok = [r["tasks_an_hour"] for r in rows if not r["refused"] and not r["runs_with_refusals"]]
    return {
        "rows": rows,
        "inputs": {
            k: c[k]
            for k in ("workers", "service_seconds", "queue_limit", "cold_start_seconds", "hours", "planned_peak")
        },
        "highest_load_without_refusals": max(ok) if ok else None,
        "label": PROJECTED,
        "meaning": "a simulated clock with made-up service times. No machine was loaded",
    }


# Outage ------------------------------------------------------------------------------------------------------------


def people_by_hand() -> dict[str, Any]:
    """Critical tasks go to people while the model is away."""
    o = config()["outage"]
    an_hour = Fraction(o["tasks_an_hour"] * o["critical_bp"], 10_000)
    minutes = an_hour * o["minutes_by_hand"] * Fraction(11, 10)  # a second person checks one in ten
    return {
        "critical_an_hour": int(an_hour),
        "minutes_each": o["minutes_by_hand"],
        "people": math.ceil(minutes / 60),
        "role": "Platform operations lead (simulated)",
        "steps": [
            "Open the list of critical tasks",
            "Work each one from the written rule, about 6 minutes",
            "Record the answer and your name",
            "A second person checks one in ten",
            "Hand the list back when the model answers again",
        ],
    }


def minutes_away(reserved: bool) -> int:
    s = config()["outage"]["steps"]
    return s["notice"] + s["decide"] + s["switch_reserved" if reserved else "switch_unreserved"]


def _open(path: Path) -> sqlite3.Connection:
    c = sqlite3.connect(path, isolation_level=None)
    c.execute(
        "CREATE TABLE IF NOT EXISTS jobs (n INTEGER PRIMARY KEY, critical INTEGER NOT NULL, arrived INTEGER "
        "NOT NULL, done INTEGER, by_hand INTEGER)"
    )
    return c


def drill(goal: dict[str, int], reserved: bool) -> dict[str, Any]:
    """The outside model stops at minute 0. Each accepted task is written to a file before we say yes. The program is
    closed in the middle and opened again, and then the line is worked off. People start when somebody has noticed."""
    o, away = config()["outage"], minutes_away(reserved)
    every = 10_000 // o["critical_bp"]
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        path = Path(tmp) / "jobs.db"
        db, accepted, minute, left = _open(path), 0, 0, 1
        while minute < away or left:
            if minute < away:
                until = o["tasks_an_hour"] * (minute + 1) // 60
                db.execute("BEGIN IMMEDIATE")
                db.executemany(
                    "INSERT INTO jobs (n, critical, arrived) VALUES (?,?,?)",
                    [(n, int(n % every == 0), minute) for n in range(accepted, until)],
                )
                db.execute("COMMIT")
                accepted = until
            if minute >= o["steps"]["notice"] + o["minutes_by_hand"]:
                db.execute(
                    "UPDATE jobs SET done = ?, by_hand = 1 WHERE critical = 1 AND done IS NULL AND arrived <= ?",
                    (minute, minute - o["minutes_by_hand"]),
                )
            if minute >= away:
                db.execute(
                    "UPDATE jobs SET done = ?, by_hand = 0 WHERE n IN (SELECT n FROM jobs WHERE critical = 0 "
                    "AND done IS NULL ORDER BY n LIMIT ?)",
                    (minute, o["catch_up_an_hour"] // 60),
                )
            if minute == away // 2:
                db.close()
                db = _open(path)
            left = db.execute("SELECT COUNT(*) FROM jobs WHERE done IS NULL").fetchone()[0]
            minute += 1
        kept, hand = db.execute("SELECT COUNT(*), SUM(by_hand) FROM jobs WHERE done IS NOT NULL").fetchone()
        db.close()
    return {
        "reserved_capacity": reserved,
        "goal": goal,
        "minutes_away": away,
        "accepted": accepted,
        "finished": kept,
        "lost": accepted - kept,
        "by_hand": hand,
        "caught_up_after_minutes": minute - 1,
        "restarted_in_the_middle": True,
        "met": away <= goal["back_within_minutes"] and accepted - kept <= goal["accepted_tasks_lost"],
        "label": PROJECTED,
        "lost_label": MEASURED,
        "meaning": "the count of lost tasks comes from a real file. The clock and the step times are made up",
    }
