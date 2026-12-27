"""Two mock payment feeds from a fixed seed, and the importer that validates them.

Feed A is a bank statement, feed B is a processor settlement file. The generator's ground truth goes to its own
file. Only the scorer reads it: the importer and the matcher never do.
"""

from __future__ import annotations

import csv
import io
import json
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from meridian.core.db import Database
from meridian.core.ids import canonical, make_id
from meridian.core.money import MoneyError, parse_amount

A_FIELDS = ["record_id", "customer_id", "booked_on", "amount", "currency", "reference", "payee"]
B_FIELDS = ["record_id", "customer_id", "booked_on", "gross", "fee", "currency", "reference", "payee"]

# How many bank rows of each kind the generator writes. The mix is ours (synthetic), not an industry figure.
MIX = {"exact": 240, "fee": 24, "partial_ref": 12, "partial_noref": 8, "stripped": 48, "ambiguous": 16,
       "duplicate": 12, "reversal_paired": 8, "reversal_unpaired": 4, "no_counterpart": 14, "decoy": 8,
       "lookalike": 6}

FIRST = ["Northwind", "Silverleaf", "Granite", "Riverbend", "Orchard", "Beacon", "Summit", "Willow", "Harvest",
         "Cobalt", "Maple", "Prairie", "Redwood", "Sterling", "Cascade", "Meadow", "Ironwood", "Lakeshore",
         "Evergreen", "Falcon"]
SECOND = ["Supply", "Logistics", "Printing", "Fabrics", "Kitchens", "Electric", "Software", "Packaging", "Textiles",
          "Hardware", "Consulting", "Freight", "Interiors", "Produce"]
SUFFIX = ["LLC", "Inc", "Co", "Ltd"]


def _payees() -> list[str]:
    return [f"{a} {b} {SUFFIX[(i + j) % len(SUFFIX)]}" for i, a in enumerate(FIRST) for j, b in enumerate(SECOND)]


def abbreviate(name: str, style: int) -> str:
    """How a bank line shortens a payee: 0 drops the suffix, 1 clips each word, 2 drops vowels, 3 keeps initials."""
    words = name.split()[:-1]
    if style == 0:
        return " ".join(words).upper()
    if style == 1:
        return " ".join(w[:5] for w in words).upper()
    if style == 2:
        return " ".join(w[0] + "".join(ch for ch in w[1:] if ch not in "aeiou") for w in words).upper()
    return (words[0][:4] + " " + words[1][0]).upper()


@dataclass
class Ledger:
    a: list[dict[str, str]] = field(default_factory=list)
    b: list[dict[str, str]] = field(default_factory=list)
    truth: dict[str, dict[str, Any]] = field(default_factory=dict)


# Held-out lookalike shapes, written after matcher v1.1 was frozen and never used to design it.
HOLDOUT_SHAPES = ("holdout_swapped_letters", "holdout_extra_word", "holdout_shared_abbreviation")
EXTRA_WORDS = ("Group", "Services", "Holdings", "Partners")


def generate(seed: int, customers: list[dict[str, Any]], mix: dict[str, int] | None = None,
             holdout: int = 0) -> Ledger:
    """A given `mix` also draws the shortened-name styles at random, so the difficulty varies and not only the names.

    `holdout` adds that many cases of each held-out lookalike shape. At 0 the ledger is unchanged.
    """
    rng = random.Random(seed)
    fixed = mix is None
    mix = mix or MIX
    style_weights = None if fixed else [rng.uniform(0.2, 1.0) for _ in range(4)]

    def style(i: int) -> int:
        return i % 4 if style_weights is None else rng.choices(range(4), style_weights)[0]

    names = _payees()
    rng.shuffle(names)
    out = Ledger()
    a_rows: list[tuple[dict[str, str], str, list[int], str]] = []
    b_rows: list[dict[str, str]] = []
    used: set[int] = set()
    start = date(2027, 1, 4)
    weights = [30, 24, 12, 11, 10, 5, 4, 4]

    def cents() -> int:
        """Skewed like invoices: many small, a few large. Unique, so a repeated amount is always deliberate."""
        while True:
            v = int(rng.lognormvariate(10.6, 1.0))
            v = min(max(v, 1500), 1_900_000)
            if v not in used:
                used.add(v)
                return v

    def money(v: int) -> str:
        sign = "-" if v < 0 else ""
        return f"{sign}{abs(v) // 100}.{abs(v) % 100:02d}"

    def new() -> tuple[str, date, str, int, str]:
        n = len(used) + 1
        return (rng.choices(customers, weights)[0]["customer_id"], start + timedelta(days=rng.randrange(0, 24)),
                names[(n * 7) % len(names)], cents(), f"INV-{260000 + n * 13 % 9973:06d}-{n:03d}")

    def add_a(cust: str, d: date, amt: int, ref: str, payee: str, b: list[int], kind: str) -> None:
        a_rows.append(({"customer_id": cust, "booked_on": d.isoformat(), "amount": money(amt), "currency": "USD",
                        "reference": ref, "payee": payee}, kind, b, cust))

    def add_b(cust: str, d: date, gross: int, fee: int, ref: str, payee: str) -> int:
        b_rows.append({"customer_id": cust, "booked_on": d.isoformat(), "gross": money(gross), "fee": money(fee),
                       "currency": "USD", "reference": ref, "payee": payee})
        return len(b_rows) - 1

    def lag() -> timedelta:
        return timedelta(days=rng.choice([1, 2]))

    for _ in range(mix["exact"]):
        cust, d, name, amt, ref = new()
        add_a(cust, d, amt, ref, abbreviate(name, 0), [add_b(cust, d, amt, 0, ref, name)], "exact")
    for _ in range(mix["fee"]):
        cust, d, name, amt, ref = new()
        fee = (amt * 290 + 5000) // 10000 + 30
        add_a(cust, d, amt - fee, ref, abbreviate(name, 0), [add_b(cust, d, amt, fee, ref, name)], "fee")
    for kind, refd in (("partial_ref", True), ("partial_noref", False)):
        for _ in range(mix[kind]):
            cust, d, name, amt, ref = new()
            first = amt * rng.randrange(30, 70) // 100
            ids = [add_b(cust, d - lag() * k, part, 0, ref, name) for k, part in enumerate((first, amt - first))]
            add_a(cust, d, amt, ref if refd else "", abbreviate(name, 0 if refd else rng.randrange(0, 2)), ids, kind)
    for i in range(mix["stripped"]):
        cust, d, name, amt, ref = new()
        b = add_b(cust, d, amt, 0, ref, name)
        add_a(cust, d + lag(), amt, "", abbreviate(name, style(i)), [b], "stripped")
    for i in range(mix["ambiguous"]):
        # Two invoices for the same amount and payee, days apart. The bank line could be either.
        cust, d, name, amt, ref = new()
        ids = [add_b(cust, d + timedelta(days=k), amt, 0, ref + suffix, name) for k, suffix in ((0, "A"), (1, "B"))]
        add_a(cust, d + timedelta(days=1), amt, "", abbreviate(name, i % 3), [ids[rng.randrange(2)]], "ambiguous")
    for _ in range(mix["duplicate"]):
        cust, d, name, amt, ref = new()
        b = add_b(cust, d, amt, 0, ref, name)
        add_a(cust, d, amt, ref, abbreviate(name, 0), [b], "exact")
        add_a(cust, d + timedelta(days=1), amt, ref, abbreviate(name, 0), [], "duplicate")
    for kind in ("reversal_paired", "reversal_unpaired"):
        for _ in range(mix[kind]):
            cust, d, name, amt, ref = new()
            add_a(cust, d, amt, ref, abbreviate(name, 0), [add_b(cust, d, amt, 0, ref, name)], "exact")
            back = [add_b(cust, d + timedelta(days=2), -amt, 0, ref, name)] if kind == "reversal_paired" else []
            add_a(cust, d + timedelta(days=2), -amt, ref, abbreviate(name, 0), back, kind)
    for _ in range(mix["no_counterpart"]):
        cust, d, name, amt, ref = new()
        add_a(cust, d, amt, ref if rng.random() < 0.5 else "", abbreviate(name, 0), [], "no_counterpart")
    for _ in range(mix["decoy"]):
        cust, d, name, amt, ref = new()
        other = names[(names.index(name) + 137) % len(names)]
        add_b(cust, d, amt, 0, ref, other)
        add_a(cust, d + lag(), amt, "", abbreviate(name, 0), [], "decoy")
    for i in range(mix["lookalike"]):
        # Planted on purpose: a sister company with the same amount, while the true settlement has not arrived.
        # Two differ only by the legal suffix, which both arms ignore. Four have a near-identical second word.
        cust, d, name, amt, ref = new()
        first, second, suffix = name.split()
        sister = (f"{first} {second} {'Inc' if suffix != 'Inc' else 'LLC'}" if i < 2
                  else f"{first} {second.rstrip('s')}{'ware' if second.endswith('s') else 's'} {suffix}")
        add_b(cust, d, amt, 0, ref, sister)
        add_a(cust, d + timedelta(days=1), amt, "", abbreviate(name, 0), [], "lookalike")
    for i in range(holdout):
        # As with the planted lookalikes, the true settlement has not arrived and only the other company's is there.
        # Unlike them, the bank line uses any of the four shortening styles that ordinary payments use.
        for kind in HOLDOUT_SHAPES:
            cust, d, name, amt, ref = new()
            first, second, suffix = name.split()
            bank_style = rng.randrange(4)
            if kind == "holdout_swapped_letters":
                k = rng.randrange(1, len(second) - 2)
                other = f"{first} {second[:k]}{second[k + 1]}{second[k]}{second[k + 2:]} {suffix}"
            elif kind == "holdout_extra_word":
                other = f"{first} {second} {EXTRA_WORDS[i % len(EXTRA_WORDS)]} {suffix}"
            else:
                # A real company in the name list whose shortened name is the same as this payee's.
                bank_style = 3
                same = [s for s in SECOND if s != second and s[0] == second[0]]
                if not same:
                    second = rng.choice([s for s in SECOND if any(t != s and t[0] == s[0] for t in SECOND)])
                    name = f"{first} {second} {suffix}"
                    same = [s for s in SECOND if s != second and s[0] == second[0]]
                other = f"{first} {rng.choice(same)} {SUFFIX[rng.randrange(len(SUFFIX))]}"
            add_b(cust, d, amt, 0, ref, other)
            add_a(cust, d + timedelta(days=1), amt, "", abbreviate(name, bank_style), [], kind)

    order_b = list(range(len(b_rows)))
    rng.shuffle(order_b)
    b_id = {old: make_id("STL", new_i + 1) for new_i, old in enumerate(order_b)}
    out.b = [{"record_id": b_id[old], **b_rows[old]} for old in order_b]
    order_a = list(range(len(a_rows)))
    rng.shuffle(order_a)
    # A duplicate must come after its original, as it would on a statement: sort by date, keep shuffled ties.
    order_a.sort(key=lambda i: a_rows[i][0]["booked_on"])
    for new_i, old in enumerate(order_a):
        row, kind, b, _ = a_rows[old]
        rid = make_id("BNK", new_i + 1)
        out.a.append({"record_id": rid, **row})
        out.truth[rid] = {"kind": kind, "b_ids": sorted(b_id[i] for i in b)}
    return out


def _csv(rows: list[dict[str, str]], fields: list[str]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fields, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


# Three damaged bank rows, always present, so rejecting a bad row is part of every run.
CORRUPT_A = ("BNK-900001,CUS-000003,2027-01-12,\"1,250.00\",USD,INV-900001,WILLOW FREIGHT\n"
             "BNK-900002,CUS-000004,2027-01-13,88.10,EUR,INV-900002,COBALT PRINTING\n"
             "BNK-900003,CUS-000006,13/01/2027,45.00,USD,INV-900003,MAPLE KITCHENS\n")


def write(ledger: Ledger, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in (("feed_a_bank.csv", _csv(ledger.a, A_FIELDS) + CORRUPT_A),
                       ("feed_b_processor.csv", _csv(ledger.b, B_FIELDS)),
                       ("ground_truth.json", json.dumps(ledger.truth, indent=1, sort_keys=True) + "\n")):
        path = folder / name
        # The files are the same every time, so an unchanged file is left alone. Two runs at once cannot clash.
        if not path.exists() or path.read_bytes() != text.encode("utf-8"):
            path.write_text(text, encoding="utf-8", newline="\n")


def validate_row(feed: str, row: dict[str, str | None], customers: set[str]) -> dict[str, Any]:
    """Return a clean record, or raise ValueError with a reason a person can act on. Nothing is coerced."""
    fields = A_FIELDS if feed == "A" else B_FIELDS
    if None in row or any(row.get(f) is None for f in fields):
        raise ValueError("wrong number of columns")
    prefix = "BNK-" if feed == "A" else "STL-"
    if not row["record_id"].startswith(prefix):
        raise ValueError(f"record_id must start with {prefix}")
    if row["currency"] != "USD":
        raise ValueError(f"currency {row['currency']!r} is not supported (USD only)")
    if row["customer_id"] not in customers:
        raise ValueError("unknown customer")
    try:
        amount = parse_amount(row["amount" if feed == "A" else "gross"])
        fee = 0 if feed == "A" else parse_amount(row["fee"])
        booked = date.fromisoformat(row["booked_on"]).isoformat()
    except MoneyError:
        raise
    except ValueError as exc:
        raise ValueError(f"date {row['booked_on']!r} is not YYYY-MM-DD") from exc
    if amount == 0:
        raise ValueError("amount is zero")
    return {"record_id": row["record_id"], "customer_id": row["customer_id"], "amount_minor": amount,
            "fee_minor": fee, "currency": "USD", "booked_on": booked, "reference": row["reference"].strip(),
            "payee": row["payee"].strip()}


def import_feed(db: Database, feed: str, text: str, tenant: str, customers: set[str], ts: str) -> dict[str, int]:
    """Import one feed. A bad row is stored with its reason and the batch continues. A repeat import is a no-op."""
    counts = {"accepted": 0, "rejected": 0, "already_present": 0}
    reader = csv.DictReader(io.StringIO(text))
    want = A_FIELDS if feed == "A" else B_FIELDS
    if reader.fieldnames != want:
        raise ValueError(f"feed {feed} header must be {','.join(want)}")
    with db.tx() as c:
        for row in reader:
            raw = canonical({str(k): v for k, v in row.items()})
            try:
                rec = validate_row(feed, row, customers)
                have = c.execute("SELECT raw FROM feed_records WHERE record_id = ?", (rec["record_id"],)).fetchone()
                if have and have["raw"] == raw:
                    counts["already_present"] += 1
                    continue
                if have:
                    raise ValueError("record_id was already imported with different content")
            except ValueError as exc:
                c.execute("INSERT OR IGNORE INTO rejected_rows (feed, line, raw, reason, imported_at) "
                          "VALUES (?,?,?,?,?)", (feed, reader.line_num, raw, str(exc), ts))
                counts["rejected"] += 1
                continue
            c.execute("INSERT INTO feed_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                      (rec["record_id"], tenant, feed, rec["customer_id"], raw, rec["amount_minor"], rec["fee_minor"],
                       "USD", rec["booked_on"], rec["reference"], rec["payee"], ts))
            counts["accepted"] += 1
    return counts
