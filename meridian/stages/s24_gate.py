"""The gate: one pure function that says whether an agent may act now, and if not, every reason why.

It reads facts and changes nothing, so every rule can be tested alone.
"""

from __future__ import annotations

from dataclasses import dataclass

ALLOW = "Allow in simulation"
WORDS = {"suspended": "Suspended by owner", "retired": "Agent retired", "delegation_expired": "Delegation expired",
         "out_of_scope": "Action outside scope", "duplicate": "Duplicate receipt",
         "stale_policy": "Recheck new policy", "stale_payload": "Approval is for a different payload",
         "stale_evidence": "The records changed after the approval",
         "approval_expired": "Approval expired", "over_allowance": "Budget exceeded",
         "needs_approval": "Await human approval", "over_daily_limit": "Daily refund limit reached",
         "drafts_only": "This agent only drafts", "provider_down": "Provider unavailable"}

# Where a refused case goes. Anything about authority goes to a person: the agent never extends its own. The last two
# leave an approved refund approved: it can go out tomorrow, or a person can send it by hand.
NEXT_STATE = {"needs_approval": "awaiting_approval", "stale_policy": "awaiting_approval",
              "stale_payload": "awaiting_approval", "stale_evidence": "awaiting_approval",
              "approval_expired": "manual_exception",
              "delegation_expired": "manual_exception", "over_allowance": "manual_exception",
              "suspended": "manual_exception", "retired": "manual_exception", "out_of_scope": "manual_exception",
              "over_daily_limit": "approved", "drafts_only": "approved"}


@dataclass(frozen=True)
class Facts:
    suspended: bool = False
    retired: bool = False
    delegation_live: bool = True
    in_scope: bool = True
    already_done: bool = False
    needs_approval: bool = False
    approval: str = "none"  # none, current, stale_policy, stale_payload, stale_evidence or approval_expired
    policy_changed: bool = False  # for an action that needs no approval but was planned under an older policy
    spent_minor: int = 0
    cost_minor: int = 0
    allowance_minor: int = 0
    drafts_only: bool = False
    refund_minor: int = 0
    refunded_today_minor: int = 0  # by anybody in the division, sent or possibly sent
    daily_limit_minor: int = 0
    provider_up: bool = True


def problems(f: Facts) -> list[str]:
    stale = f.approval if f.needs_approval and f.approval not in ("none", "current") else None
    checks = (("suspended", f.suspended), ("retired", f.retired), ("delegation_expired", not f.delegation_live),
              ("out_of_scope", not f.in_scope), ("duplicate", f.already_done),
              ("stale_policy", f.policy_changed or stale == "stale_policy"),
              ("stale_payload", stale == "stale_payload"), ("stale_evidence", stale == "stale_evidence"),
              ("approval_expired", stale == "approval_expired"),
              ("over_allowance", f.spent_minor + f.cost_minor > f.allowance_minor),
              ("needs_approval", f.needs_approval and f.approval == "none"),
              ("over_daily_limit", f.refunded_today_minor + f.refund_minor > f.daily_limit_minor),
              ("drafts_only", f.drafts_only), ("provider_down", not f.provider_up))
    return [code for code, hit in checks if hit]


def verdict(f: Facts) -> str:
    found = problems(f)
    return " · ".join(WORDS[p] for p in found) if found else ALLOW
