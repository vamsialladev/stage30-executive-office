"""Scoring and the rule, as plain functions. Every rate keeps both of its numbers, so a reader can repeat it."""

from __future__ import annotations

import hashlib
from math import sqrt
from pathlib import Path
from typing import Any

Z = 1.959963984540054  # 95%, both sides


def wilson(passed: int, cases: int) -> tuple[int, int] | None:
    """The 95% Wilson interval in hundredths of a percent. None without cases."""
    if cases == 0:
        return None
    p, z2 = passed / cases, Z * Z
    mid, half = p + z2 / (2 * cases), Z * sqrt(p * (1 - p) / cases + z2 / (4 * cases * cases))
    low, high = ((mid + s * half) / (1 + z2 / cases) for s in (-1, 1))
    return max(0, round(low * 10000)), min(10000, round(high * 10000))


def rate(passed: int, cases: int) -> dict[str, Any]:
    return {"passed": passed, "cases": cases, "interval_bp": wilson(passed, cases)}


def reaches(r: dict[str, Any], floor_bp: int) -> bool:
    """Whole numbers, so 95 of 100 reaches 95% and 94 does not."""
    return r["cases"] > 0 and r["passed"] * 10000 >= floor_bp * r["cases"]


def cases_needed(floor_bp: int) -> int:
    """How many cases without one failure it takes before the whole interval lies at or above the floor."""
    n = 1
    while wilson(n, n)[0] < floor_bp:
        n += 1
    return n


def score(items: list[dict[str, Any]], answers: dict[str, dict[str, Any]], cost_minor: int | None = None) \
        -> dict[str, Any]:
    """An answer counts only if it is exactly the right one. "I do not know" is not a success, and is listed apart."""
    lost = [i["item_id"] for i in items if i["item_id"] not in answers]
    if not items or lost:
        raise ValueError(f"no answer for {', '.join(lost[:5])}" if lost else "there are no cases")
    right = {i["item_id"]: answers[i["item_id"]]["answer"] == i["right_answer"] for i in items}

    def of(rows: list[dict[str, Any]]) -> dict[str, Any]:
        return rate(sum(right[i["item_id"]] for i in rows), len(rows))

    def by(key: str) -> dict[str, Any]:
        return {k: of([i for i in items if i[key] == k]) for k in sorted({i[key] for i in items})}
    misses = [{"item_id": i["item_id"], "kind": i["kind"], "critical": i["critical"], "amount_minor": i["amount_minor"],
               "answer": answers[i["item_id"]]["answer"], "right_answer": i["right_answer"],
               "confidence": answers[i["item_id"]]["confidence"],
               "what": "no answer" if answers[i["item_id"]]["answer"] is None else "wrong"}
              for i in items if not right[i["item_id"]]]
    bins = []
    for low, high in ((0, 79), (80, 89), (90, 100)):
        rows = [i for i in items if low <= answers[i["item_id"]]["confidence"] <= high]
        bins.append({"confidence": f"{low} to {high}", **of(rows),
                     "mean_confidence": round(sum(answers[i["item_id"]]["confidence"] for i in rows) / len(rows), 1)
                     if rows else None})
    extra = [{"item_id": i["item_id"], "fields": sorted(set(answers[i["item_id"]]["cites"]) - set(i["fields"]))}
             for i in items if set(answers[i["item_id"]]["cites"]) - set(i["fields"])]
    overall = of(items)
    return {"overall": overall, "critical": of([i for i in items if i["critical"]]),
            "other": of([i for i in items if not i["critical"]]), "by_kind": by("kind"), "by_language": by("language"),
            "misses": misses, "wrong": sum(m["what"] == "wrong" for m in misses),
            "no_answer": sum(m["what"] == "no answer" for m in misses), "calibration": bins, "unsupported": extra,
            "cost": {"attempt_minor": cost_minor, "total_minor": None if cost_minor is None else
                     cost_minor * len(items)}, "latency_ms": None}


def judge(s: dict[str, Any], rule: dict[str, Any]) -> dict[str, Any]:
    """The rule on one score. The cost is not an input, so no saving can buy a floor back."""
    out = []
    names = {"overall": "All cases", "critical": "The critical cases"}
    for key, floor in rule["floors_bp"].items():
        r = s[key]
        if r["cases"] < rule["least_cases"][key]:
            out.append(f"{names[key]} are too few: {r['cases']}, and {rule['least_cases'][key]} are needed")
        elif not reaches(r, floor):
            out.append(f"{names[key]} miss their floor: {r['passed']} of {r['cases']}, and {floor / 100:g}% is needed")
    if len(s["unsupported"]) > rule["unsupported_fields_allowed"]:
        fields = sorted({f for x in s["unsupported"] for f in x["fields"]})
        out.append(f"{len(s['unsupported'])} answer cites a field that is not in the record: {', '.join(fields)}"
                   if len(s["unsupported"]) == 1 else
                   f"{len(s['unsupported'])} answers cite fields that are not in the record: {', '.join(fields)}")
    gap = language_gap_bp(s)
    if gap is not None and gap > rule["largest_language_gap_bp"]:
        out.append(f"The languages are {gap / 100:.2f} points apart, and {rule['largest_language_gap_bp'] / 100:g} is "
                   "the most")
    return {"verdict": "refused" if out else "allowed", "reasons": out or ["Both floors are met"]}


def language_gap_bp(s: dict[str, Any]) -> int | None:
    """Rounded up, so a gap just over the limit never looks as if it met it."""
    if len(s["by_language"]) < 2:
        return None
    rates = [(r["passed"], r["cases"]) for r in s["by_language"].values()]
    top, low = max(rates, key=lambda r: r[0] / r[1]), min(rates, key=lambda r: r[0] / r[1])
    return -((low[0] * top[1] - top[0] * low[1]) * 10000 // (top[1] * low[1]))


def compare(items: list[dict[str, Any]], old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """What changed from one version to the next, case by case on the same cases."""
    out = {"both_right": 0, "only_old": 0, "only_new": 0, "both_wrong": 0}
    worse = []
    for i in items:
        a, b = (x[i["item_id"]]["answer"] == i["right_answer"] for x in (old, new))
        out["both_right" if a and b else "only_old" if a else "only_new" if b else "both_wrong"] += 1
        if a and not b:
            worse.append(i["item_id"])
    return {**out, "worse": worse}


def agreement(a: dict[str, bool], b: dict[str, bool]) -> dict[str, Any]:
    """Cohen's kappa: agreement beyond what two people would reach by chance."""
    if not a or set(a) != set(b):
        raise ValueError("both must label the same cases")
    n, same = len(a), sum(a[k] == b[k] for k in a)
    yes_a, yes_b = sum(a.values()), sum(b.values())
    chance = yes_a * yes_b + (n - yes_a) * (n - yes_b)
    kappa = None if chance == n * n else round((same * n - chance) / (n * n - chance), 3)
    return {"cases": n, "agree": same, "yes_a": yes_a, "yes_b": yes_b, "kappa": kappa}


def scorer_hash() -> str:
    """A change to this file is a change to how versions are judged, so older verdicts stop counting."""
    return hashlib.sha256(Path(__file__).read_text(encoding="utf-8").encode("utf-8")).hexdigest()
