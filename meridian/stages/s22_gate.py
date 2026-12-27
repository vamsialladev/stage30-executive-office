"""The release gate as plain functions: facts in, checks out. A reviewer can repeat every answer by hand."""

from __future__ import annotations

from typing import Any

TEXT = {"tests": "Reach the pass mark on tests.", "data_rights": "Show the right to use every dataset.",
        "human_review": "Keep a person deciding.", "assurance": "Get an assurance verdict that allows this version.",
        "findings": "Resolve every serious finding and critical incident.",
        "policy": "Review the release policy, which is past its date.",
        "monitoring_plan": "Approve the monitoring plan.",
        "vendor_review": "Renew the review of the host.",
        "approval": "Get an independent approval of exactly this version."}
# If one of these fails later, the live version stops.
PAUSES = ("data_rights", "human_review", "assurance", "findings")
KINDS = {"pre_release": ("Eligible for sign-off", "Block release"), "live": ("Continue monitoring", "Pause and review"),
         "retirement": ("Close inventory entry", "Keep record open")}


def reaches(passed: int, cases: int, mark_bp: int) -> bool:
    """Whole numbers only, so 98 of 100 reaches 98% and nothing is rounded up to it."""
    return cases > 0 and passed * 10000 >= mark_bp * cases


def checks(facts: dict[str, bool], details: dict[str, str] | None = None,
           excepted: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """`facts` says whether each check holds. An exception counts only while `excepted` lists it."""
    out = []
    for key, ok in facts.items():
        by = (excepted or {}).get(key) if not ok else None
        text = (details or {}).get(key) or TEXT[key]
        out.append({"key": key, "ok": bool(ok or by), "exception": by, "text": text})
    return out


def still_open(items: list[dict[str, Any]], besides: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    return [i for i in items if not i["ok"] and i["key"] not in besides]


def verdict(kind: str, all_hold: bool) -> str:
    return KINDS[kind][0 if all_hold else 1]
