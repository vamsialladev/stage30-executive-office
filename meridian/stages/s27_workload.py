"""One workload for every way of serving: match a bank payment with its settlement records.

Two arms are measured: a plain rule, and a small text-and-number classifier (naive Bayes, in this file). Two are
simulated: how often the outside model is right is an input, so their score proves nothing about a model.
"""

from __future__ import annotations

import math
import random
import re
from collections import Counter
from collections.abc import Callable
from typing import Any

from meridian.core.ids import make_id, payload_hash
from meridian.stages.s27_config import MADE_UP, MEASURED, config

Task = dict[str, Any]
FIRST, SECOND = (
    ("Amber", "Birchwood", "Cedar", "Dover", "Elmhurst", "Foxglove", "Granite", "Hollis"),
    ("Bearings", "Ceramics", "Dairy", "Fabrics", "Glass", "Lighting", "Paper", "Tiles"),
)
KINDS = (
    "same_reference",
    "fee",
    "two_parts",
    "no_reference",
    "two_parts_no_reference",
    "other_company",
    "nothing_there",
    "wrong_amount",
)
SUFFIX = re.compile(r"\b(ltd|llc|inc|co)\b\.?", re.IGNORECASE)


def _record(n: int, minor: int, fee: int, payee: str, ref: str) -> dict[str, Any]:
    return {
        "record_id": make_id("STL", 270000 + n),
        "amount_minor": minor,
        "fee_minor": fee,
        "payee": payee,
        "reference": ref,
    }


def _make(n: int, rng: random.Random) -> Task:
    """One made-up payment of $2,000 or more."""
    kind, name = KINDS[n % len(KINDS)], f"{rng.choice(FIRST)} {rng.choice(SECOND)}"
    minor, ref = rng.randrange(200_000, 950_000), f"INV-27{n:04d}-{rng.randrange(100, 999)}"
    fee, part, at = minor * 29 // 1000, minor * rng.randrange(30, 70) // 100, 10 * n
    one = _record(at, minor, 0, f"{name} Ltd", ref)
    two = [_record(at, part, 0, f"{name} Ltd", ref), _record(at + 1, minor - part, 0, f"{name} Ltd", ref)]
    rows = {
        "same_reference": [one],
        "fee": [_record(at, minor + fee, fee, f"{name} Ltd", ref)],
        "two_parts": two,
        "no_reference": [one],
        "two_parts_no_reference": two,
        "other_company": [_record(at, minor, 0, f"{rng.choice(('Quarry', 'Willow'))} Motors Co", ref + "X")],
        "nothing_there": [],
        "wrong_amount": [_record(at, minor - 5_000, 0, f"{name} Ltd", ref)],
    }[kind]
    blank = kind in ("no_reference", "two_parts_no_reference", "other_company")
    right = [] if kind in ("other_company", "nothing_there", "wrong_amount") else [r["record_id"] for r in rows]
    return {
        "task_id": make_id("TSK", 270001 + n),
        "kind": kind,
        "source": "made for this stage",
        "critical": True,
        "bank": {"amount_minor": minor, "payee": name.upper(), "reference": "" if blank else ref},
        "records": rows,
        "right": sorted(right),
    }


def _published(rows: list[dict[str, Any]]) -> list[Task]:
    keep, line = (
        ("record_id", "amount_minor", "fee_minor", "payee", "reference"),
        config()["benchmark"]["critical_from_minor"],
    )
    return [
        {
            "task_id": t["task_id"],
            "kind": t["kind"],
            "source": "Stage 23",
            "critical": abs(t["bank_record"]["amount_minor"]) >= line,
            "bank": {k: t["bank_record"][k] for k in ("amount_minor", "payee", "reference")},
            "records": [{k: r[k] for k in keep} for r in t["settlement_records"]],
            "right": sorted(t["expected_b_ids"]),
        }
        for t in rows
    ]


def workload(stage23: list[dict[str, Any]]) -> dict[str, Any]:
    """Stage 23's published tasks and our own. A third of them, picked by hash, is for development."""
    rng = random.Random(f"{config()['seed']}:workload")
    tasks = _published(stage23) + [_make(n, rng) for n in range(config()["benchmark"]["generated"])]
    for t in tasks:
        t["split"] = "development" if int(payload_hash(t["task_id"]), 16) % 3 == 0 else "held_out"
    return {
        "tasks": tasks,
        "hash": payload_hash(tasks),
        "counts": {
            "tasks": len(tasks),
            "from_stage_23": len(stage23),
            "held_out": sum(t["split"] == "held_out" for t in tasks),
            "critical_held_out": sum(t["split"] == "held_out" and t["critical"] for t in tasks),
        },
    }


# The arms ----------------------------------------------------------------------------------------------------------


def _net(r: dict[str, Any]) -> int:
    return r["amount_minor"] - r["fee_minor"]


def rule(t: Task) -> list[str] | None:
    """Same reference and the amounts add up. None means that the rule cannot decide."""
    ref = t["bank"]["reference"]
    same = [r for r in t["records"] if ref and r["reference"] == ref]
    if same and sum(map(_net, same)) == t["bank"]["amount_minor"]:
        return sorted(r["record_id"] for r in same)
    return None


def _features(t: Task, r: dict[str, Any]) -> tuple[str, ...]:
    b = t["bank"]
    amount = (
        "equal"
        if _net(r) == b["amount_minor"]
        else ("adds up" if sum(map(_net, t["records"])) == b["amount_minor"] else "other")
    )
    ref = "none" if not b["reference"] else "same" if r["reference"] == b["reference"] else "other"
    ours, theirs = (set(SUFFIX.sub("", x).lower().split()) for x in (b["payee"], r["payee"]))
    name = "same" if ours == theirs else "part" if ours & theirs else "other"
    return f"amount {amount}", f"reference {ref}", f"name {name}", f"records {min(len(t['records']), 3)}"


class Classifier:
    """Naive Bayes on four features of a pair. It learns from the development tasks only."""

    def __init__(self, tasks: list[Task]):
        if any(t["split"] != "development" for t in tasks):
            raise ValueError("the classifier may learn from development tasks only")
        self.seen, self.n = {True: Counter(), False: Counter()}, Counter()
        for t in tasks:
            for r in t["records"]:
                y = r["record_id"] in t["right"]
                self.n[y] += 1
                self.seen[y].update(_features(t, r))

    def odds(self, t: Task, r: dict[str, Any]) -> float:
        def log(y: bool) -> float:
            return math.log(self.n[y] + 1) + sum(
                math.log((self.seen[y][f] + 1) / (self.n[y] + 3)) for f in _features(t, r)
            )

        return log(True) - log(False)

    def __call__(self, t: Task) -> list[str]:
        return sorted(r["record_id"] for r in t["records"] if self.odds(t, r) > 0)


def hosted(tasks: list[Task]) -> Callable[[Task], list[str]]:
    """A simulated answer. The number of wrong ones is an input from config/stage27.json."""
    want, rng = config()["benchmark"]["hosted_right_bp"], random.Random(f"{config()['seed']}:hosted")
    held = [t for t in tasks if t["split"] == "held_out"]
    other = [t for t in held if not t["critical"]]
    wrong = len(held) * (10_000 - want["overall"]) // 10_000
    bad = {t["task_id"] for t in rng.sample(other, min(wrong, len(other)))}
    return lambda t: (["STL-000000"] if not t["right"] else []) if t["task_id"] in bad else t["right"]


def count(tasks: list[Task], answer: Callable[[Task], list[str] | None]) -> dict[str, Any]:
    out: dict[str, Any] = {"by_kind": {}}
    for part, rows in (("overall", tasks), ("critical", [t for t in tasks if t["critical"]])):
        out[part] = {"right": sum((answer(t) or []) == t["right"] for t in rows), "of": len(rows)}
    for k in sorted({t["kind"] for t in tasks}):
        rows = [t for t in tasks if t["kind"] == k]
        out["by_kind"][k] = {"right": sum((answer(t) or []) == t["right"] for t in rows), "of": len(rows)}
    out["wrong_match"] = sum(bool(a := answer(t)) and a != t["right"] for t in tasks)
    return out


def benchmark(w: dict[str, Any]) -> dict[str, Any]:
    """Every arm gets the same held-out tasks. A missing answer counts as "no match", and as wrong if there was one."""
    held = [t for t in w["tasks"] if t["split"] == "held_out"]
    local, far = Classifier([t for t in w["tasks"] if t["split"] == "development"]), hosted(w["tasks"])

    def first_rule(other: Callable[[Task], list[str]]) -> Callable[[Task], list[str]]:
        return lambda t: other(t) if rule(t) is None else rule(t) or []

    sent = sum(rule(t) is None for t in held)
    arms = {
        "rules": ("Rules only", rule, MEASURED, 0),
        "local": ("Small local classifier", local, MEASURED, 0),
        "rules_local": ("Rules, then the local classifier", first_rule(local), MEASURED, 0),
        "hosted": ("Outside model for all", far, "synthetic · projected", len(held)),
        "hybrid": ("Rules, then the outside model", first_rule(far), "synthetic · projected", sent),
    }
    rows = [
        {
            "arm": k,
            "name": name,
            "label": label,
            "workload_hash": w["hash"],
            "calls": calls,
            "measured": label == MEASURED,
            **count(held, fn),
        }
        for k, (name, fn, label, calls) in arms.items()
    ]
    return {
        "workload": {**w["counts"], "hash": w["hash"]},
        "arms": rows,
        "undecided_by_rules": sent,
        "decided_by_rules": {
            "of": len(held) - sent,
            "right": sum(rule(t) == t["right"] for t in held if rule(t) is not None),
        },
        "success": "the same records as the answer key, before a person looks",
        "inputs_label": MADE_UP,
        "simulated_note": "For the two arms with an outside model, the share of right answers is an input. No model "
        "was called.",
        "left_out": {
            "Stage 24": "its export holds the agent's answer, not the records a model would need",
            "Stage 28": "other questions with other answers. They cannot be scored as payments",
        },
    }
