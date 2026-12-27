"""The release gate for the loyalty services. It compares files and knows no points rule.

Two checks, because one is not enough. Reconciliation asks whether a service agrees with itself. Parity asks whether
both services agree, record by record. A planted rounding fault passes the first and fails the second.
"""

from __future__ import annotations

import json
from typing import Any

FILES = ("postings.csv", "balances.csv", "rejected.csv", "ignored.csv", "summary.json")
RESULTS = {"postings.csv": "posted", "rejected.csv": "rejected", "ignored.csv": "ignored"}
READY, STOPPED = "ready for approval", "stopped"


class BadOutput(ValueError):
    """A service wrote something that is not an output file. That stops a release as well."""


def rows(text: str) -> list[dict[str, str]]:
    """Only a line feed ends a line and only a comma separates fields, so an odd ID cannot shift the columns."""
    if not text.endswith("\n"):
        raise BadOutput("an output file does not end with a line feed")
    head, *body = (x.split(",") for x in text[:-1].split("\n"))
    if any(len(r) != len(head) for r in body):
        raise BadOutput("an output file has a line with a wrong number of fields")
    return [dict(zip(head, r, strict=True)) for r in body]


def record_lines(batch: str) -> list[str]:
    return batch.removesuffix("\n").split("\n")[1:]


def points(text: str) -> dict[str, int]:
    return {r["member_id"]: int(r["points"]) for r in rows(text)}


def by_line(files: dict[str, str]) -> dict[int, dict[str, str]]:
    """Every record of a batch: what happened to it, and the points or the reason."""
    out: dict[int, dict[str, str]] = {}
    for name, result in RESULTS.items():
        for r in rows(files[name]):
            line = int(r["line"])
            if line in out:
                raise BadOutput(f"line {line} has two results")
            out[line] = {"txn_id": r["txn_id"], "result": result, "points": r.get("points") or "",
                         "reason": r.get("reason") or ""}
    return out


def reconcile(files: dict[str, str]) -> dict[str, Any]:
    """Does this service agree with itself? Nothing here looks at the other one."""
    s, seen = json.loads(files["summary.json"]), by_line(files)
    posted = sum(int(r["points"]) for r in rows(files["postings.csv"]))
    held = sum(points(files["balances.csv"]).values())
    checks = {"every record has one result": sorted(seen) == list(range(1, s["records"] + 1)),
              "records = posted + ignored + rejected": s["records"] == s["posted"] + s["ignored"] + s["rejected"],
              "counts match the files": all(s[result] == len(rows(files[name])) for name, result in RESULTS.items()),
              "points before + posted = points after": s["points_before"] + s["points_posted"] == s["points_after"],
              "postings add up": posted == s["points_posted"], "balances add up": held == s["points_after"]}
    return {"reconciled": all(checks.values()), "checks": checks, "summary": s}


def compare(old: dict[str, str], new: dict[str, str], batch: str) -> dict[str, Any]:
    """Exact parity. One different record stops the release, and the record, the member and both answers are named."""
    differ = [f for f in FILES if old[f] != new[f]]
    a, b = by_line(old), by_line(new)
    lines = record_lines(batch)

    def member(n: int) -> str:
        fields = lines[n - 1].split(",") if 0 < n <= len(lines) else []
        return fields[2] if len(fields) == 8 else ""
    missing = {"txn_id": "", "result": "missing", "points": "", "reason": ""}
    records = [{"line": n, "txn_id": (a.get(n) or b[n])["txn_id"], "member_id": member(n),
                "old": {k: a.get(n, missing)[k] for k in ("result", "points", "reason")},
                "new": {k: b.get(n, missing)[k] for k in ("result", "points", "reason")}}
               for n in sorted({*a, *b}) if a.get(n) != b.get(n)]
    x, y = points(old["balances.csv"]), points(new["balances.csv"])
    balances = [{"member_id": m, "old": x.get(m), "new": y.get(m)} for m in sorted({*x, *y}) if x.get(m) != y.get(m)]
    return {"files_that_differ": differ, "records": records, "balances": balances}


def verdict(old: dict[str, str], new: dict[str, str], batch: str, *, rules: str,
            health: dict[str, Any]) -> dict[str, Any]:
    """Ready only if both services reconcile, the approved rules run, and all five files are the same to the byte."""
    found = compare(old, new, batch)
    both = {"old": reconcile(old), "new": reconcile(new)}
    reasons = []
    if found["files_that_differ"]:
        reasons.append(f"{len(found['records'])} records differ in {', '.join(found['files_that_differ'])}")
    reasons += [f"the {k} service does not reconcile" for k, r in both.items() if not r["reconciled"]]
    if health["rules_version"] != rules:
        reasons.append(f"the new service runs rules {health['rules_version']}, not {rules}")
    if len(record_lines(batch)) != both["old"]["summary"]["records"]:
        reasons.append("the old service did not read every record")
    return {"verdict": STOPPED if reasons else READY, "reasons": reasons, **found,
            "reconciled": {k: r["reconciled"] for k, r in both.items()},
            "summary": {k: r["summary"] for k, r in both.items()}}
