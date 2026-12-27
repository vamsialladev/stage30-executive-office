"""A third opinion on the rules, in Python. It imports nothing from make_batch.py and nothing from either service.

It applies docs/stages/26/BUSINESS_SPEC.md 1.0 to the fixed files, checks every designed and every hand-worked answer,
and predicts which records each planted fault must change. Run: python -B loyalty/contract/check_batch.py
"""

import calendar
import csv
import json
import re
from collections import Counter
from datetime import date, datetime
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal
from pathlib import Path

HERE = Path(__file__).parent
HEADER = "txn_id,type,member_id,amount,currency,points,event_time,reverses_txn_id"
RATE = {"LEVEL_1": 10_000, "LEVEL_2": 15_000, "LEVEL_3": 20_000}
FAULTS = ("half-up", "replay-posted-twice", "early-reversal-dropped", "checks-reordered", "overdraft-allowed")
MIX = {"clean_earn": 28, "tie_differs": 12, "tie_agrees": 6, "near_tie": 6, "redeem_funded": 12,
       "redeem_insufficient": 4, "reversal_in_order": 8, "reversal_early": 6, "orphan_reversal": 3,
       "reversal_of_rejected": 1, "reversal_of_reversal": 2, "second_reversal": 3, "reversal_other_member": 2,
       "replay": 8, "id_conflict": 5, "invalid": 13, "stage28_case": 1}


def text(name):
    return (HERE / name).read_text(encoding="utf-8")


def read(name):
    return list(csv.DictReader(text(name).splitlines()))


def records(name):
    """The lines of a batch file as lists of fields."""
    head, *lines = text(name).removesuffix("\n").split("\n")
    if head != HEADER:
        raise ValueError("wrong header")
    return [x.split(",") for x in lines]


def member_levels():
    return {r["member_id"]: r["level"] for r in read("members.csv")}


def real_time(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
        return int(value[17:19]) < 60
    except ValueError:
        return False


class Book:
    """Everything a service knows. Use one book for several files to go on from the state before."""

    def __init__(self, levels, fault=None):
        self.levels, self.fault = levels, fault
        self.first, self.posted, self.reversed = {}, {}, set()
        self.balance, self.latest, self.runs = {}, {}, {}

    def run(self, rows):
        """One (result, reason, points) for each line."""
        self.out, held = {}, []
        for n, r in enumerate(rows, 1):
            if len(r) != 8 or not r[0]:
                self.out[n] = ("rejected", "MALFORMED", 0)
                continue
            first = self.first.setdefault(r[0], r)
            if first is not r:
                if first != r:
                    self.out[n] = ("rejected", "ID_CONFLICT", 0)
                elif self.fault == "replay-posted-twice" and r[0] in self.posted:
                    self.post(n, r, self.posted[r[0]][2])
                else:
                    self.out[n] = ("ignored", "", 0)
                continue
            reason = self.check(r)
            if reason:
                self.out[n] = ("rejected", reason, 0)
            elif r[1] == "REVERSE":
                if r[7] in self.first or self.fault == "early-reversal-dropped":
                    self.reverse(n, r)
                else:
                    held.append((n, r))
            else:
                self.post(n, r, self.worth(r))
        for n, r in held:
            self.reverse(n, r)
        self.out = dict(sorted(self.out.items()))
        return self.out

    def check(self, r):
        _, kind, member, amount, currency, pts, when, _ = r
        if kind not in ("EARN", "REDEEM", "REVERSE"):
            return "UNKNOWN_TYPE"
        if not real_time(when):
            return "BAD_TIME"
        who = "MISSING_MEMBER" if not member else "UNKNOWN_MEMBER" if member not in self.levels else ""
        if who and self.fault != "checks-reordered":
            return who
        own = ""
        if kind == "EARN":
            if currency != "USD":
                own = "UNSUPPORTED_CURRENCY"
            elif not re.fullmatch(r"-?[0-9]{1,9}(\.[0-9]{1,2})?", amount):
                own = "BAD_AMOUNT"
            elif Decimal(amount) <= 0:
                own = "NOT_POSITIVE"
        elif kind == "REDEEM":
            if not re.fullmatch(r"-?[0-9]{1,9}(\.[0-9]+)?", pts):
                own = "BAD_AMOUNT"
            elif "." in pts:
                own = "FRACTIONAL_POINTS"
            elif int(pts) <= 0:
                own = "NOT_POSITIVE"
        if own or who:
            return own or who
        if kind == "REDEEM" and self.balance.get(member, 0) < int(pts) and self.fault != "overdraft-allowed":
            return "INSUFFICIENT_BALANCE"
        return ""

    def worth(self, r):
        if r[1] == "REDEEM":
            return -int(r[5])
        exact = Decimal(r[3]) * 100 * RATE[self.levels[r[2]]] / 1_000_000
        return int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP if self.fault == "half-up" else ROUND_HALF_EVEN))

    def post(self, n, r, pts):
        self.out[n] = ("posted", "", pts)
        self.posted.setdefault(r[0], (r[1], r[2], pts))
        self.balance[r[2]] = self.balance.get(r[2], 0) + pts
        if r[1] != "REVERSE":
            day = date.fromisoformat(r[6][:10])
            self.latest[r[2]] = max(day, self.latest.get(r[2], day))

    def reverse(self, n, r):
        target = r[7]
        if target not in self.first:
            why = "ORPHAN_REVERSAL"
        elif target not in self.posted:
            why = "TARGET_NOT_POSTED"
        elif self.posted[target][0] == "REVERSE":
            why = "REVERSAL_OF_REVERSAL"
        elif target in self.reversed:
            why = "ALREADY_REVERSED"
        elif self.posted[target][1] != r[2]:
            why = "MEMBER_MISMATCH"
        else:
            self.reversed.add(target)
            self.post(n, r, -self.posted[target][2])
            return
        self.out[n] = ("rejected", why, 0)

    def expire(self, run_date):
        """The entries of one monthly run, by member."""
        today = date.fromisoformat(run_date)
        gone = {m: -b for m, b in sorted(self.balance.items()) if expired(b, self.latest[m], today)}
        for m, points in gone.items():
            self.balance[m] += points
        self.runs[run_date[:7]] = (run_date, gone)
        return gone

    def files(self, rows, before=0):
        """The five output files of the batch that ran last, as section 3 of the service contract describes them."""
        got = {k: [(n, rows[n - 1], reason, pts) for n, (result, reason, pts) in self.out.items() if result == k]
               for k in ("posted", "rejected", "ignored")}
        points = sum(pts for *_, pts in got["posted"])
        text = {"postings.csv": ["line,txn_id,member_id,type,points",
                                 *(f"{n},{r[0]},{r[2]},{r[1]},{pts}" for n, r, _, pts in got["posted"])],
                "balances.csv": ["member_id,points", *(f"{m},{b}" for m, b in sorted(self.balance.items()))],
                "rejected.csv": ["line,txn_id,reason", *(f"{n},{'' if why == 'MALFORMED' else r[0]},{why}"
                                                         for n, r, why, _ in got["rejected"])],
                "ignored.csv": ["line,txn_id", *(f"{n},{r[0]}" for n, r, *_ in got["ignored"])],
                "summary.json": [json.dumps({"records": len(rows), **{k: len(got[k]) for k in (
                    "posted", "ignored", "rejected")}, "points_before": before, "points_posted": points,
                    "points_after": before + points}, separators=(",", ":"))]}
        return {name: "\n".join([*lines, ""]) for name, lines in text.items()}

    def state(self):
        """Everything known, as section 5 of the service contract describes it."""
        lines = [f"T,{','.join(r)},{'posted' if k in self.posted else 'rejected'},{self.posted.get(k, (0, 0, 0))[2]}"
                 for k, r in sorted(self.first.items(), key=lambda x: x[0].encode())]
        lines += [f"R,{month},{day}" for month, (day, _) in sorted(self.runs.items())]
        lines += [f"E,{month},{m},{p}" for month, (_, gone) in sorted(self.runs.items())
                  for m, p in sorted(gone.items())]
        return "\n".join(["circle-state,1", *lines, f"END,{len(lines) + 1}", ""])


def expired(balance, last, today):
    """24 calendar months, not 730 days. A day that does not exist becomes the last day of its month."""
    y, m = last.year + 2, last.month
    due = date(y, m, min(last.day, calendar.monthrange(y, m)[1]))
    return balance if balance > 0 and today >= due else 0


def changed_by(name, fault):
    """The lines of a file that a fault must change, with the answer before and after."""
    levels, rows = member_levels(), records(name)
    good, bad = Book(levels).run(rows), Book(levels, fault).run(rows)
    return [n for n in good if good[n] != bad[n]]


def main():
    checks = []

    def expect(name, got, want):
        checks.append((name, got == want))
        if got != want:
            print(f"FAIL {name}: got {got}, expected {want}")

    levels, rows, design = member_levels(), records("batch_120.csv"), read("expected_120.csv")
    book = Book(levels)
    out = book.run(rows)
    expect("120 records", len(rows), 120)
    expect("every category count", dict(Counter(d["category"] for d in design)), MIX)
    expect("79 posted, 8 ignored, 33 rejected", dict(Counter(v[0] for v in out.values())),
           {"posted": 79, "ignored": 8, "rejected": 33})
    for n, d in enumerate(design, 1):
        expect(f"line {n} {d['txn_id']} {d['category']}", out[n][:2], (d["expected"], d["reason"]))
    expect("13 invalid reasons", Counter(d["reason"] for d in design if d["category"] == "invalid"),
           Counter({"UNKNOWN_MEMBER": 2, "MISSING_MEMBER": 1, "NOT_POSITIVE": 2, "BAD_AMOUNT": 2,
                    "UNSUPPORTED_CURRENCY": 2, "FRACTIONAL_POINTS": 2, "UNKNOWN_TYPE": 1, "BAD_TIME": 1}))
    expect("postings equal balances", sum(v[2] for v in out.values()), sum(book.balance.values()))
    expect("early reversals come before their targets",
           sum(int(r[7][2:]) > n for n, r in enumerate(rows, 1) if r[7] and design[n - 1]["category"]
               == "reversal_early"), 6)
    late, last = 0, ""
    for r, d in zip(rows, design, strict=True):
        if d["category"] == "clean_earn" and r[6] < last:
            late += 1
        elif d["category"] not in ("replay", "id_conflict", "invalid"):
            last = max(last, r[6])
    expect("6 clean earns with a late event time", late, 6)

    # Worked out by hand from the rules, by somebody who had seen no program.
    book = Book(levels)
    out = book.run(records("hand_worked.csv"))
    for h in read("hand_worked_expected.csv"):
        expect(f"hand-worked line {h['line']}", out[int(h["line"])], (h["result"], h["reason"], int(h["points"])))
    expect("hand-worked balances", dict(sorted(book.balance.items())),
           {r["member_id"]: int(r["points"]) for r in read("hand_worked_balances.csv")})

    for c in read("expiry_cases.csv") + read("hand_worked_expiry.csv"):
        got = expired(int(c["balance"]), date.fromisoformat(c["last_activity"]), date.fromisoformat(c["run_date"]))
        expect(f"expiry {c['case']}", got, int(c["expected_expired_points"]))
    # The eight cases as records that a service can post. Each must give the balance and the date that its case names.
    for run_date in sorted({c["run_date"] for c in read("expiry_cases.csv")}):
        seed, book = records(f"expiry_seed_{run_date}.csv"), Book(levels)
        expect(f"seed {run_date}: every record posts", {v[0] for v in book.run(seed).values()}, {"posted"})
        before = dict(book.balance)
        gone = book.expire(run_date)
        for c in (c for c in read("expiry_cases.csv") if c["run_date"] == run_date):
            m = next(r[2] for r in seed if r[0].startswith(c["case"]))
            expect(f"seed {c['case']}", (before[m], book.latest[m].isoformat(), -gone.get(m, 0)),
                   (int(c["balance"]), c["last_activity"], int(c["expected_expired_points"])))

    # 730 days are not always 24 months: 29 February 2028 lies in between.
    for run_date, left in (("2029-03-14", 140), ("2029-03-15", 0)):
        book = Book(levels)
        book.run(records(f"expiry_seed_{run_date}.csv"))
        book.expire(run_date)
        expect(f"leap day, run on {run_date}", dict(book.balance), {"MC-000001": left})
    book = Book(levels)
    expect("nothing of the acquired company's file posts",
           [(v[0], v[1]) for v in book.run(records("acquired_company.csv")).values()],
           [("rejected", x) for x in ("UNKNOWN_MEMBER", "UNKNOWN_MEMBER", "UNKNOWN_MEMBER", "UNSUPPORTED_CURRENCY",
                                      "UNKNOWN_MEMBER", "MISSING_MEMBER")])

    # What the old service wrote, against this check, to the byte. Only there once the old service has run.
    if (HERE / "saved").is_dir():
        for name in ("batch_120", "hand_worked"):
            rows, book = records(f"{name}.csv"), Book(levels)
            book.run(rows)
            for f, want in {**book.files(rows), "state.csv": book.state()}.items():
                expect(f"saved {name}/{f}", text(f"saved/{name}/{f}"), want)

    plan = json.loads(text("planted_faults.json"))
    expect("five planted faults", tuple(plan["faults"]), FAULTS)
    for fault, want in plan["faults"].items():
        for name in ("batch_120.csv", "hand_worked.csv"):
            expect(f"{fault} in {name}", changed_by(name, fault), want[name])
        expect(f"{fault} is caught by at least one file", any(want[k] for k in ("batch_120.csv", "hand_worked.csv")),
               True)

    passed = sum(ok for _, ok in checks)
    print(f"{passed} of {len(checks)} checks pass. Rules 1.0.")
    raise SystemExit(0 if passed == len(checks) else 1)


if __name__ == "__main__":
    main()
