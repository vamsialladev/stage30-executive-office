"""Writes the 120 fixed synthetic records and how each one was designed to end.

Rules: docs/stages/26/BUSINESS_SPEC.md 1.0.

The expected results come from the design of each record, not from running the rules. check_batch.py applies the rules
on its own and compares. Seed 20270104. Run: python -B loyalty/contract/make_batch.py
The hand_worked*.csv and expiry_seed_*.csv files are written by hand, not here.
"""

import csv
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).parent
rng = random.Random(20270104)  # noqa: S311
LEVELS = ["LEVEL_1", "LEVEL_2", "LEVEL_3"]
RATE = dict(zip(LEVELS, (10_000, 15_000, 20_000), strict=True))
MEMBERS = {f"MC-{i + 1:06d}": LEVELS[i % 3] for i in range(12)}
BY_LEVEL = {t: [m for m, x in MEMBERS.items() if x == t] for t in LEVELS}
BOUNDARY = "MC-000003"  # Level 3. Holds one tie and the redemption that sits one point above its balance.
SCALE = 1_000_000
HALF = SCALE // 2
START = datetime(2027, 1, 4, 9)

ROOT = HERE.parents[1]


def missing_credit():
    """The first credited case with a failed posting job. A labelled stand-in is used until Stage 28 is merged."""
    real, stand_in = (ROOT / p / "stage-28" / "loyalty_cases.json" for p in ("exports", "fixtures/upstream"))
    body = json.loads((real if real.exists() else stand_in).read_text(encoding="utf-8"))
    return next(r for r in body["records"] if (r["cause"], r["state"]) == ("failed_posting_job", "credited"))


used_cents: set[int] = set()


def cents_where(level, test, low=2_000):
    while True:
        c = rng.randrange(low, 30_000)
        if c not in used_cents and test(*divmod(c * RATE[level], SCALE)):
            used_cents.add(c)
            return c


def money(c):
    return f"{c // 100}.{c % 100:02d}"


rows = []  # dicts: the eight fields, plus category, expected, reason


def add(category, expected, reason="", **f):
    row = {"txn_id": "", "type": "EARN", "member_id": "", "amount": "", "currency": "", "points": "", "event_time": "",
           "reverses_txn_id": "", "category": category, "expected": expected, "reason": reason, **f}
    rows.append(row)
    return row


def earn(category, member, cents, **kw):
    return add(category, "posted", member_id=member, amount=money(cents), currency="USD", **kw)


others = [m for m in MEMBERS if m != BOUNDARY]

# Block 1, first in the file: opening earns that give every member plenty of points.
clean = [earn("clean_earn", m, cents_where(t, lambda q, r: r != HALF, low=10_000))
         for m, t in MEMBERS.items() if m != BOUNDARY]
for i in range(28 - len(clean)):
    m = others[i % len(others)]
    clean.append(earn("clean_earn", m, cents_where(MEMBERS[m], lambda q, r: r != HALF)))

ties = []
for t in LEVELS:
    for i in range(4):
        m = BOUNDARY if (t == "LEVEL_3" and i == 0) else [x for x in BY_LEVEL[t] if x != BOUNDARY][i % 3]
        ties.append(earn("tie_differs", m, cents_where(t, lambda q, r: r == HALF and q % 2 == 0)))
for i in range(6):
    t = LEVELS[i % 3]
    m = [x for x in BY_LEVEL[t] if x != BOUNDARY][i % 2]
    earn("tie_agrees", m, cents_where(t, lambda q, r: r == HALF and q % 2 == 1))
for i in range(6):
    t = LEVELS[i % 3]
    m = [x for x in BY_LEVEL[t] if x != BOUNDARY][i % 2]
    earn("near_tie", m, cents_where(t, lambda q, r: 350_000 <= r <= 650_000 and r != HALF))
cents_where(MEMBERS[others[4]], lambda q, r: r != HALF)  # keeps the random sequence, so the other 119 stay the same
# The missing credit from Stage 28, as a store purchase that earns the same points. Only its points are taken.
earn("stage28_case", others[4], missing_credit()["points"] * SCALE // RATE[MEMBERS[others[4]]])
head = clean[:11]
middle = [r for r in rows if r not in head]
rng.shuffle(middle)
rows = head + middle

# Block 2: redemptions and everything that refers to an earlier record.
redeems = [add("redeem_funded", "posted", type="REDEEM", member_id=others[i % 11], points=str(rng.randrange(10, 50)))
           for i in range(12)]
for m in others[:3]:
    add("redeem_insufficient", "rejected", "INSUFFICIENT_BALANCE", type="REDEEM", member_id=m, points="900000")


def reverse(category, expected, reason, member, target):
    return add(category, expected, reason, type="REVERSE", member_id=member, reverses_txn_id=target)


boundary_tie = next(t for t in ties if t["member_id"] == BOUNDARY)
tie_to_reverse = next(t for t in ties if t["member_id"] != BOUNDARY)
in_order_targets = [tie_to_reverse, *clean[11:16], *redeems[:2]]
in_order = [reverse("reversal_in_order", "posted", "", t["member_id"], t) for t in in_order_targets]
for t in in_order_targets[1:4]:
    reverse("second_reversal", "rejected", "ALREADY_REVERSED", t["member_id"], t)
for r in in_order[1:3]:
    reverse("reversal_of_reversal", "rejected", "REVERSAL_OF_REVERSAL", r["member_id"], r)
for t in clean[16:18]:
    reverse("reversal_other_member", "rejected", "MEMBER_MISMATCH",
            next(m for m in others if m != t["member_id"]), t)
for i in range(3):
    reverse("orphan_reversal", "rejected", "ORPHAN_REVERSAL", others[i], f"T-9000{i}")

bad = "invalid"
add(bad, "rejected", "UNKNOWN_MEMBER", member_id="MC-900001", amount="20.00", currency="USD")
add(bad, "rejected", "UNKNOWN_MEMBER", member_id="MC-900002", amount="35.50", currency="USD")
add(bad, "rejected", "MISSING_MEMBER", amount="20.00", currency="USD")
negative = add(bad, "rejected", "NOT_POSITIVE", member_id=others[0], amount="-45.00", currency="USD")
add(bad, "rejected", "NOT_POSITIVE", member_id=others[1], amount="0.00", currency="USD")
add(bad, "rejected", "BAD_AMOUNT", member_id=others[2], amount="12.5O", currency="USD")
add(bad, "rejected", "BAD_AMOUNT", member_id=others[3], amount="10.005", currency="USD")
add(bad, "rejected", "UNSUPPORTED_CURRENCY", member_id=others[4], amount="80.00", currency="EUR")
add(bad, "rejected", "UNSUPPORTED_CURRENCY", member_id=others[5], amount="80.00", currency="GBP")
add(bad, "rejected", "FRACTIONAL_POINTS", type="REDEEM", member_id=others[6], points="100.5")
add(bad, "rejected", "FRACTIONAL_POINTS", type="REDEEM", member_id=others[7], points="0.25")
add(bad, "rejected", "UNKNOWN_TYPE", type="TRANSFER", member_id=others[8], points="100")
add(bad, "rejected", "BAD_TIME", member_id=others[9], amount="60.00", currency="USD", event_time="2027-02-30T10:00:00Z")
reverse("reversal_of_rejected", "rejected", "TARGET_NOT_POSTED", others[0], negative)

# Early reversals go near the front, before their targets. The targets are ordinary clean earns, shuffled.
early_targets = clean[20:26]
early = [reverse("reversal_early", "posted", "", t["member_id"], t) for t in early_targets]
rows = [r for r in rows if r not in early]
rows[11:11] = early

# Replays and conflicts copy the content of earlier records, so they come after them.
replayed = [clean[0], clean[1], ties[4], redeems[3], redeems[4], in_order[3], negative, early[0]]
conflicted = [clean[2], clean[3], redeems[5], in_order[4], early[1]]
for r in replayed:
    add("replay", "ignored", "", copy_of=r)
for r in conflicted:
    add("id_conflict", "rejected", "ID_CONFLICT", copy_of=r, changed=True)

# Last: one point more than the half-even balance of the boundary member, and exactly the half-up balance.
even_points = int(float(boundary_tie["amount"]) * 100 + 0.5) * RATE["LEVEL_3"] // SCALE
add("redeem_insufficient", "rejected", "INSUFFICIENT_BALANCE", type="REDEEM", member_id=BOUNDARY,
    points=str(even_points + 1))

# IDs and times by final position. Six clean earns carry a late event time.
late = {id(r) for r in clean[14:20]}
for i, r in enumerate(rows):
    if "copy_of" in r:
        continue
    r["txn_id"] = f"T-{i + 1:05d}"
    when = START + timedelta(minutes=7 * i) - (timedelta(days=3) if id(r) in late else timedelta())
    r["event_time"] = r["event_time"] or when.strftime("%Y-%m-%dT%H:%M:%SZ")
for r in rows:
    if isinstance(r["reverses_txn_id"], dict):
        r["reverses_txn_id"] = r["reverses_txn_id"]["txn_id"]
FIELDS = ["txn_id", "type", "member_id", "amount", "currency", "points", "event_time", "reverses_txn_id"]
for r in rows:
    if "copy_of" in r:
        r.update({f: r["copy_of"][f] for f in FIELDS})
        if r.get("changed"):
            field = {"EARN": "amount", "REDEEM": "points", "REVERSE": "event_time"}[r["type"]]
            r[field] = {"amount": "77.70", "points": "51", "event_time": "2027-01-09T00:00:00Z"}[field]


def write(name, fields, data):
    with (HERE / name).open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fields, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(data)


write("batch_120.csv", FIELDS, rows)
write("expected_120.csv", ["line", "txn_id", "category", "expected", "reason"],
      [dict(r, line=i + 1) for i, r in enumerate(rows)])
write("members.csv", ["member_id", "level"], [{"member_id": m, "level": t} for m, t in MEMBERS.items()])

# MOCK member directory: one recorded SOAP answer per member, and one fault for unknown members.
soap = HERE / "MOCK_member_directory"
soap.mkdir(exist_ok=True)
ENV = ('<?xml version="1.0" encoding="UTF-8"?>\n<!-- MOCK: recorded answer, synthetic data -->\n'
       '<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/"><soap:Body>{}</soap:Body></soap:Envelope>\n')
for m, t in MEMBERS.items():
    (soap / f"{m}.xml").write_text(ENV.format(
        f'<m:GetMemberResponse xmlns:m="urn:meridian:member-directory:v1"><m:memberId>{m}</m:memberId>'
        f"<m:level>{t}</m:level></m:GetMemberResponse>"), encoding="utf-8", newline="\n")
(soap / "NOT_FOUND.xml").write_text(ENV.format(
    "<soap:Fault><faultcode>soap:Client</faultcode><faultstring>MEMBER_NOT_FOUND</faultstring></soap:Fault>"),
    encoding="utf-8", newline="\n")

# Five planted faults, and the lines each one must change. For the 120 records this follows from their design. For the
# hand-worked file it was worked out by hand. check_batch.py predicts both again on its own.
line = {id(r): i + 1 for i, r in enumerate(rows)}


def lines_of(found):
    return sorted(line[id(r)] for r in found)


FAULTS = {
    "half-up": (lines_of([*ties, in_order[0], rows[-1]]), [1, 4, 7, 12, 13, 31, 50],
                "An exact half is rounded up. One reversal follows its earning, and one redemption goes through"),
    # The repeat of an early reversal is not in the list: that reversal still waits then, so it is not posted yet.
    "replay-posted-twice": (lines_of(r for r in rows if r["category"] == "replay"
                                     and r["copy_of"] is not negative and r["copy_of"] is not early[0]),
                            [10, 12, 13, 31], "An identical repeat of a posted record is posted again"),
    "early-reversal-dropped": (lines_of(early), [15, 18], "A reversal that comes before its target is rejected"),
    "checks-reordered": ([], [37, 38], "The member is checked last. Only a record with two mistakes shows it"),
    "overdraft-allowed": (lines_of(r for r in rows if r["category"] == "redeem_insufficient"), [12, 14, 24, 31],
                          "A redemption does not need enough points")}
(HERE / "planted_faults.json").write_text(json.dumps({
    "origin": "synthetic", "status": "unverified", "note": "assumption", "rules_version": "1.0",
    "about": "Lines whose answer must change. Written before either service existed.",
    "faults": {k: {"batch_120.csv": a, "hand_worked.csv": b, "what": w} for k, (a, b, w) in FAULTS.items()}},
    indent=1) + "\n", encoding="utf-8", newline="\n")

print(len(rows), "records written, rules 1.0")
