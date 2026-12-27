"""The matcher: deterministic rules first, a score second, a person for anything uncertain.

Two arms run on the same workload. `baseline` compares payee words. `candidate` also understands shortened names and
looks for split payments. Candidate v1.1 adds one check, `whole_word_guard`: a bank word that is itself a whole word of
a payee name in the settlement file is not a shortening, so it must match exactly. With the flag off it is v1.0.
Both are plain, inspectable code: no language model is called, and the candidate stands in
for a costlier model whose price per attempt is an assumption in the scenario.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher
from itertools import combinations
from typing import Any

SUFFIXES = {"llc", "inc", "co", "ltd"}
ARMS = ("baseline", "candidate")
AUTO, REVIEW, EXCEPTION = "auto_matched", "analyst_review", "exception"


@dataclass(frozen=True)
class Decision:
    a_id: str
    route: str
    reason: str
    b_ids: tuple[str, ...] = ()
    score_bp: int | None = None
    candidates: tuple[dict[str, Any], ...] = field(default=())


def words(payee: str) -> list[str]:
    return [w for w in payee.lower().split() if w not in SUFFIXES]


def _word_similarity(a: str, b: str) -> float:
    """Candidate arm only: does the shorter word look like a shortening of the longer one?"""
    if a == b:
        return 1.0
    short, long = sorted((a, b), key=len)
    if long.startswith(short):
        return 0.95 if len(short) >= 3 else 0.80
    it = iter(long)
    if short[0] == long[0] and len(short) >= 3 and all(ch in it for ch in short):
        return 0.90
    return SequenceMatcher(None, a, b).ratio() * 0.8


def payee_similarity(a: str, b: str, arm: str, whole_words: frozenset[str] = frozenset()) -> float:
    """`whole_words` (candidate v1.1): bank words that are complete name words, so they cannot be shortenings."""
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return 0.0
    if arm == "baseline":
        return len(set(wa) & set(wb)) / len(set(wa) | set(wb))
    pairs = [float(x == y) if x in whole_words else _word_similarity(x, y) for x, y in zip(wa, wb, strict=False)]
    return sum(pairs) / max(len(wa), len(wb))


def score(a: dict[str, Any], b: dict[str, Any], arm: str, max_lag: int,
          whole_words: frozenset[str] = frozenset()) -> int:
    """0 to 10000. Amount must agree exactly to be scored at all; payee carries most of the rest."""
    lag = abs((date.fromisoformat(a["booked_on"]) - date.fromisoformat(b["booked_on"])).days)
    closeness = max(0.0, 1 - lag / (max_lag + 1))
    return round(10000 * (0.25 + 0.15 * closeness + 0.60 * payee_similarity(a["payee"], b["payee"], arm, whole_words)))


def match_all(a_rows: list[dict[str, Any]], b_rows: list[dict[str, Any]], arm: str, cfg: dict[str, Any]) \
        -> list[Decision]:
    """One decision per bank row. Rules run over every row before any score, so a rule never loses a record to one."""
    if arm not in ARMS:
        raise ValueError(f"unknown arm {arm}")
    lim, max_lag = cfg[arm], cfg["max_lag_days"]
    whole = frozenset(w for b in b_rows for w in words(b["payee"])) if lim.get("whole_word_guard") else frozenset()
    if not b_rows:
        return [Decision(a["record_id"], EXCEPTION, "feed_b_missing") for a in a_rows]
    by_ref: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for b in b_rows:
        if b["reference"]:
            by_ref.setdefault((b["customer_id"], b["reference"]), []).append(b)
    taken: set[str] = set()
    seen: set[tuple[str, str, int]] = set()
    done: dict[str, Decision] = {}

    def settle(a: dict[str, Any], reason: str, bs: list[dict[str, Any]]) -> None:
        ids = tuple(sorted(b["record_id"] for b in bs))
        taken.update(ids)
        done[a["record_id"]] = Decision(a["record_id"], AUTO, reason, ids, 10000)

    for a in a_rows:
        if not a["reference"]:
            continue
        key = (a["customer_id"], a["reference"], a["amount_minor"])
        if key in seen:
            done[a["record_id"]] = Decision(a["record_id"], EXCEPTION, "duplicate_bank_line", (), 10000)
            continue
        seen.add(key)
        same_ref = [b for b in by_ref.get(key[:2], []) if b["record_id"] not in taken]
        exact = [b for b in same_ref if b["amount_minor"] == a["amount_minor"]]
        net = [b for b in same_ref if b["fee_minor"] and b["amount_minor"] - b["fee_minor"] == a["amount_minor"]]
        same_sign = [b for b in same_ref if (b["amount_minor"] > 0) == (a["amount_minor"] > 0)]
        if len(exact) == 1:
            settle(a, "rule_reversal" if a["amount_minor"] < 0 else "rule_reference_amount", exact)
        elif len(net) == 1:
            settle(a, "rule_reference_net_of_fee", net)
        elif len(same_sign) > 1 and sum(b["amount_minor"] for b in same_sign) == a["amount_minor"]:
            settle(a, "rule_reference_split", same_sign)
        elif a["amount_minor"] < 0:
            done[a["record_id"]] = Decision(a["record_id"], EXCEPTION, "reversal_without_settlement")

    # Best score first across the whole file, so an earlier weak claim never takes a record a stronger one needs.
    open_a = [a for a in a_rows if a["record_id"] not in done]
    free = [b for b in b_rows if b["record_id"] not in taken]
    scored: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for a in open_a:
        scored[a["record_id"]] = sorted(
            ((score(a, b, arm, max_lag, whole), b) for b in free
             if b["customer_id"] == a["customer_id"] and b["amount_minor"] - b["fee_minor"] == a["amount_minor"]
             and abs((date.fromisoformat(a["booked_on"]) - date.fromisoformat(b["booked_on"])).days) <= max_lag),
            key=lambda t: (-t[0], t[1]["record_id"]))
    for a in sorted(open_a, key=lambda r: (-(scored[r["record_id"]][0][0] if scored[r["record_id"]] else 0),
                                           r["record_id"])):
        rid = a["record_id"]
        ranked = [(s, b) for s, b in scored[rid] if b["record_id"] not in taken]
        shown = tuple({"record_id": b["record_id"], "score_bp": s} for s, b in ranked[:3])
        if not ranked:
            split = _find_split(a, [b for b in free if b["record_id"] not in taken], arm, max_lag, whole)
            if split:
                ids = tuple(sorted(b["record_id"] for b in split))
                done[rid] = Decision(rid, REVIEW, "possible_split_payment", ids, None)
            else:
                done[rid] = Decision(rid, EXCEPTION, "no_settlement_found")
            continue
        top, best = ranked[0]
        clear = len(ranked) == 1 or top - ranked[1][0] >= lim["margin_bp"]
        if top >= lim["auto_bp"] and clear:
            taken.add(best["record_id"])
            done[rid] = Decision(rid, AUTO, "score_above_threshold", (best["record_id"],), top, shown)
        elif top >= lim["review_bp"]:
            done[rid] = Decision(rid, REVIEW, "score_uncertain" if clear else "two_plausible_matches",
                                 (best["record_id"],), top, shown)
        else:
            done[rid] = Decision(rid, EXCEPTION, "only_poor_matches", (), top, shown)
    return [done[a["record_id"]] for a in a_rows]


def _find_split(a: dict[str, Any], free: list[dict[str, Any]], arm: str, max_lag: int,
                whole_words: frozenset[str] = frozenset()) -> list[dict[str, Any]] | None:
    """Two settlements for one payee that add up. A suggestion for an analyst, never an automatic match."""
    if arm == "baseline":
        return None
    near = [b for b in free if b["customer_id"] == a["customer_id"]
            and abs((date.fromisoformat(a["booked_on"]) - date.fromisoformat(b["booked_on"])).days) <= max_lag
            and payee_similarity(a["payee"], b["payee"], arm, whole_words) >= 0.8]
    for pair in combinations(sorted(near, key=lambda b: b["record_id"]), 2):
        if sum(b["amount_minor"] - b["fee_minor"] for b in pair) == a["amount_minor"]:
            return list(pair)
    return None


# Reasons that leave the books right without a person: a suppressed duplicate line needs no counterpart.
SETTLED_EXCEPTIONS = {"duplicate_bank_line"}


def grade(d: Decision, truth: dict[str, Any]) -> str:
    """Compare with the ground truth. `resolved` means the ledger is right with no person involved."""
    if d.route == AUTO:
        return "resolved" if sorted(d.b_ids) == truth["b_ids"] else "false_match"
    if d.route == EXCEPTION and d.reason in SETTLED_EXCEPTIONS:
        return "resolved" if truth["kind"] == "duplicate" else "false_match"
    return "needs_person"


def evaluate(decisions: list[Decision], truth: dict[str, dict[str, Any]], values: dict[str, int]) -> dict[str, Any]:
    grades = {d.a_id: grade(d, truth[d.a_id]) for d in decisions}
    rule_based = [d for d in decisions if d.reason.startswith("rule_") or d.reason in
                  ("duplicate_bank_line", "reversal_without_settlement")]
    by_kind: dict[str, dict[str, int]] = {}
    for d in decisions:
        k = by_kind.setdefault(truth[d.a_id]["kind"], {"cases": 0, "resolved": 0, "needs_person": 0, "false_match": 0})
        k["cases"] += 1
        k[grades[d.a_id]] += 1
    # No matcher can finish a case whose settlement is not in the file, or whose two candidates are identical.
    out_of_reach = sum(t["kind"] in ("no_counterpart", "decoy", "lookalike", "reversal_unpaired", "ambiguous")
                       for t in truth.values())
    return {"cases": len(decisions), "resolved": sum(g == "resolved" for g in grades.values()),
            "needs_person": sum(g == "needs_person" for g in grades.values()),
            "false_matches": sum(g == "false_match" for g in grades.values()),
            "false_match_value_minor": sum(abs(values[a]) for a, g in grades.items() if g == "false_match"),
            "needs_person_value_minor": sum(abs(values[a]) for a, g in grades.items() if g == "needs_person"),
            "decided_by_rules": len(rule_based), "auto_matched": sum(d.route == AUTO for d in decisions),
            "analyst_review": sum(d.route == REVIEW for d in decisions),
            "exceptions": sum(d.route == EXCEPTION for d in decisions),
            "ceiling_cases": len(decisions) - out_of_reach, "by_kind": dict(sorted(by_kind.items()))}
