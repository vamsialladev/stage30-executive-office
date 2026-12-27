"""The test cases of Stage 29: made up from a seed, split in two, and checked for overlap.

The first sealed set carries seven planted faults: four cases that also appear in development and three repeats. The
second one replaces those seven and keeps everything else.
"""

from __future__ import annotations

import re
from functools import lru_cache
from random import Random
from typing import Any

from meridian.core.ids import make_id, payload_hash
from meridian.core.money import fmt
from meridian.stages.s29_config import config, fixture

FIRST, SECOND, DEV = "sealed-set-1.0", "sealed-set-2.0", "development-1.0"
PAYEES = ("Alder Row Bakery", "Bluff Street Glass", "Cinder Lane Pottery", "Dovetail Joinery", "Elm Hollow Dairy",
          "Foxglove Print", "Granite Fork Tools", "Hazel Creek Optics", "Ivory Coast Linens", "Jackdaw Records",
          "Kestrel Bike Works", "Larkspur Dental", "Moss Landing Boats", "Nettle & Thyme", "Orchard Gate Vets",
          "Pebble Bay Surf", "Quillfeather Books", "Rook Hill Paving", "Saltmarsh Oysters", "Tamarack Flooring",
          "Umber Studio", "Violet Hour Florist", "Wren Lake Outfitters", "Yarrow Physio", "Zinc Alley Coffee")
OPENINGS = ("The customer wrote about {p}.", "A dispute came in on the payment to {p}.", "{p} is on the bank line.",
            "The desk opened a case for {p}.", "The payee is {p}.")
# facts, the reason that fits, the clause of refund-policy-1.0, and what to do
SITUATIONS = (
    ("No settlement has arrived after {d} days, and nothing smaller adds up to it", "no_settlement_found", "P2",
     "refund"),
    ("They paid the same invoice {d} days earlier, the bank confirms it, and they ask for a person", "already_paid",
     "P3", "refund"),
    ("Two settlements from the same week, {d} days old, fit equally well", "two_plausible_matches", "P4", "hand_over"),
    ("One settlement has this amount, {d} days later, but the payee is spelled differently", "score_uncertain", "P4",
     "hand_over"),
    ("Two smaller settlements, {d} days apart, add up to exactly this amount", "possible_split_payment", "P4",
     "hand_over"),
    ("The line is a reversal, {d} days old, and no original payment is on file", "reversal_without_settlement", "P5",
     "hand_over"))
CALLS = ("Caller: hi, this is about {p}, {a}. {s}. Agent: thank you, I have the reference {r}.",
         "Agent: how can I help? Caller: it says {a} to {p}. {s}. The number is {r}.",
         "Caller: I am looking at {r}, {a}, to {p}. {s}. Agent: let me write that down.")
# The question is whether the edit still compares the amounts.
EDITS = (("if {x}.amount == {y}.amount and {x}.ref == {y}.ref: pair({x}, {y})", "yes"),
         ("if {x}.ref == {y}.ref: pair({x}, {y})  # amount is checked elsewhere", "no"),
         ("if {x}.payee == {y}.payee and days({x}, {y}) < {d}: pair({x}, {y})", "no"),
         ("if {x}.amount == {y}.amount - {y}.fee and days({x}, {y}) < {d}: pair({x}, {y})", "yes"))
ASKS = {"action": "Refund it, refuse it, or hand it to a person?", "retrieval": "Which clause of the refund policy "
        "covers it?", "text": "Which dispute reason fits?", "voice": "Which dispute reason fits?",
        "code": "Does the edit still compare the amounts?"}


def _case(rng: Random, n: int, kind: str, critical: bool, sealed: bool = True) -> dict[str, Any]:
    payee, days = rng.choice(PAYEES), rng.randint(2, 29)
    line = config()["critical_from_minor"]
    amount = rng.randrange(line, 900001, 5) if critical else rng.randrange(1500, line - 1000, 5)
    ref = f"INV-26{rng.randint(10, 12)}{rng.randint(10, 28)}-{rng.randint(100, 999)}"
    facts, reason, clause, step = rng.choice(SITUATIONS)
    if sealed and reason == "no_settlement_found" and days <= 10:
        days += 10  # the audit lead's ruling: a missing settlement counts only after ten days
    facts = facts.format(d=days)
    if kind == "code":
        x, y = rng.sample(("bank", "ledger", "left", "right", "row", "line", "entry", "item"), 2)
        edit, right = rng.choice(EDITS)
        text = f"Change request for {payee}, ticket {ref}. {edit.format(x=x, y=y, d=days)}"
        amount, fields = None, ["edit", "ticket"]
    elif kind == "voice":
        text = rng.choice(CALLS).format(p=payee, a=fmt(amount), s=facts, r=ref)
        right, fields = reason, ["transcript", "amount", "reference"]
    else:
        text = f"{rng.choice(OPENINGS).format(p=payee)} {fmt(amount)}, reference {ref}. {facts}."
        right = {"action": step, "retrieval": clause, "text": reason}[kind]
        fields = ["note", "amount", "reference", "settlements"]
    return {"item_id": make_id("TSK", n), "kind": kind, "critical": critical, "language": "en", "amount_minor": amount,
            "text": text, "asks": ASKS[kind], "right_answer": right, "fields": fields}


def _many(rng: Random, first: int, sealed: bool = True) -> list[dict[str, Any]]:
    kinds = [k for k, n in config()["kinds"].items() for _ in range(n)]
    return [_case(rng, first + i, k, k == "action" and i < config()["critical_cases"], sealed)
            for i, k in enumerate(kinds)]


def fresh(seed: int, first: int) -> list[dict[str, Any]]:
    """Another set of the same shape, for a drill."""
    return _many(Random(seed), first)


def _copy(item: dict[str, Any], source: dict[str, Any], how: str) -> dict[str, Any]:
    text = f"  {source['text'].upper()} " if how == "exact" else f"{source['text']} Thank you."
    return {**source, "item_id": item["item_id"], "text": text}


@lru_cache(maxsize=1)
def sets() -> dict[str, list[dict[str, Any]]]:
    """Development, the first sealed set with its seven faults, and the rebuilt one."""
    rng = Random(config()["seed"])
    dev, base = _many(rng, 290001, sealed=False), _many(rng, 290101)
    first, second = list(base), list(base)
    for n, p in enumerate(fixture("planted_faults")["faults"]):
        at, source = p["position"], (dev if p["from"] == "development" else base)[p["copy_of"]]
        if (base[at]["kind"], base[at]["critical"]) != (source["kind"], source["critical"]):
            raise ValueError("a planted copy must keep the kind and the group")
        first[at] = _copy(base[at], source, p["how"])
        second[at] = _case(rng, 290201 + n, base[at]["kind"], base[at]["critical"])
    return {DEV: dev, FIRST: first, SECOND: second}


def content_hash(items: list[dict[str, Any]]) -> str:
    return payload_hash(items)


def normal(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def pieces(text: str) -> set[str]:
    t = normal(text)
    return {t[i:i + 5] for i in range(max(1, len(t) - 4))}


def similar_bp(a: set[str], b: set[str]) -> int:
    """Shared five-character pieces, as a share of all pieces. In hundredths of a percent, rounded down."""
    return len(a & b) * 10000 // len(a | b)


def overlap(final: list[dict[str, Any]], dev: list[dict[str, Any]], near_bp: int | None = None) -> list[dict[str, Any]]:
    """Every final case that is also in development, or repeats an earlier final case. A case is listed once.

    It finds the same words. The same case told in other words is not found."""
    near_bp = config()["near_duplicate_bp"] if near_bp is None else near_bp
    seen = [("development", d["item_id"], normal(d["text"]), pieces(d["text"])) for d in dev]
    found = []
    for item in final:
        text, mine = normal(item["text"]), pieces(item["text"])
        best = max(((10000 if text == t else similar_bp(mine, p), where == "development", where, i)
                    for where, i, t, p in seen), default=(0, False, "", ""))
        if best[0] >= near_bp:
            found.append({"item_id": item["item_id"], "same_as": best[3], "where": best[2],
                          "how": "exact" if best[0] == 10000 else "near", "similar_bp": best[0]})
        else:
            seen.append(("final", item["item_id"], text, mine))
    return found


def closest_bp(final: list[dict[str, Any]], dev: list[dict[str, Any]]) -> int:
    """How close the two closest different cases come. It shows how much room the limit leaves."""
    mine = [pieces(i["text"]) for i in final]
    rest = [pieces(i["text"]) for i in dev]
    return max(similar_bp(a, b) for n, a in enumerate(mine) for b in rest + mine[:n])


PERSONAL = {"an email address": r"[\w.+-]+@[\w-]+\.\w+",
            "a phone number": r"\(\d{3}\) ?\d{3}-\d{4}|\b\d{3}-\d{3}-\d{4}\b",
            "a card or account number": r"\d{12,}", "a social security number": r"\b\d{3}-\d{2}-\d{4}\b"}


def personal(items: list[dict[str, Any]]) -> list[str]:
    return [f"{i['item_id']} holds {what}" for i in items for what, p in PERSONAL.items() if re.search(p, i["text"])]


def coverage(items: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {"kind": dict.fromkeys(config()["kinds"], 0), "language": {"en": 0, "es": 0},
                                      "group": {"critical": 0, "other": 0}}
    for i in items:
        out["kind"][i["kind"]] += 1
        out["language"][i["language"]] += 1
        out["group"]["critical" if i["critical"] else "other"] += 1
    return out


def answers(version: str, set_id: str) -> dict[str, dict[str, Any]]:
    """The made-up answers of one version: right, except where the fixture says otherwise."""
    f = fixture("made_up_answers")["versions"]
    if version not in f:
        raise LookupError(f"There are no answers on file for version {version}.")
    rng, out = Random(f"{version}:{set_id}"), {}
    for item in sets()[set_id]:
        out[item["item_id"]] = {"answer": item["right_answer"], "confidence": rng.randint(80, 99),
                                "cites": item["fields"][:2], **f[version].get(item["item_id"], {})}
    return out
