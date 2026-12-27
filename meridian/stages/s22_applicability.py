"""Which outside rules might apply. A row is mapped only after somebody read the current primary source."""

from __future__ import annotations

from typing import Any

from meridian.stages.s22_config import check_claims

PENDING = "pending, not checked"
UNVERIFIED = "unverified"
READ = ("confirmed", "changed")  # against the version that people usually cite
PROOF = ("version", "source_url", "checked_on", "check_type", "reviewer", "review_by", "maps_to")


def check(rows: list[dict[str, Any]], today: str) -> list[dict[str, Any]]:
    """Returns the rows as they may be shown. A half-filled or an outdated row goes back to pending."""
    out = []
    for r in rows:
        if not r.get("source") or not r.get("jurisdiction"):
            raise ValueError("a row needs a source and a jurisdiction")
        if r.get("result") == UNVERIFIED and not r.get("note"):
            raise ValueError("an unverified row must say why")
        check_claims(" ".join(str(v) for v in r.values()))
        full = (r.get("result") in READ and all(r.get(k) for k in PROOF) and r["check_type"] == "primary"
                and today < r["review_by"])
        status = r["result"] if full or r.get("result") == UNVERIFIED else PENDING
        out.append({**r, "status": status, "maps_to": r["maps_to"] if full else None})
    return out
