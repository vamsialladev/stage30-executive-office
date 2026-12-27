"""What Stage 28 reads from Stages 23 and 24: their published exports, checked against their manifests.

There is no stand-in. If an export is missing or does not match, the payment path says "incomplete" and why. It never
shows a zero for something it could not read.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from meridian.core.exports import read

FILES = {23: ("disputed_exceptions", "resolution_proposals", "appeals", "outcome_counts", "representative_tasks"),
         24: ("action_requests", "receipts", "recovery_timeline")}


def load(root: Path | None = None) -> dict[str, Any]:
    a, b = (read(s, FILES[s], root / f"stage-{s}" if root else None) for s in (23, 24))
    return {"problems": a["problems"] + b["problems"], **a["records"], **b["records"],
            "revisions": {"23": a["code_revision"], "24": b["code_revision"]},
            "files": {"23": a["files"], "24": b["files"]}}


def first_path(up: dict[str, Any], case_id: str) -> dict[str, Any]:
    """Everything the earlier stages published about one case, joined by its IDs. A broken link raises."""
    if up["problems"]:
        raise ValueError("; ".join(up["problems"]))

    def one(name: str, **want: Any) -> dict[str, Any]:
        hit = [r for r in up[name] if all(r[k] == v for k, v in want.items())]
        if not hit:
            raise ValueError(f"{name} has no record of {case_id}")
        return hit[-1]
    case, appeal = one("disputed_exceptions", case_id=case_id), one("appeals", case_id=case_id)
    proposal = one("resolution_proposals", case_id=case_id)
    receipt = one("receipts", case_id=case_id)
    request = one("action_requests", action_key=receipt["action_key"], payload_hash=receipt["payload_hash"])
    if request["proposal_id"] != proposal["proposal_id"] or receipt["ledger_amount_minor"] != -receipt["amount_minor"]:
        raise ValueError(f"the records of {case_id} do not fit together")
    return {"case": {k: case[k] for k in ("case_id", "tenant", "customer_id", "value_minor", "currency", "reason")}
            | {"events": case["events"]},
            "challenge": {k: appeal[k] for k in ("appeal_id", "reason", "raised_at", "customer_id")},
            "proposal": {k: proposal[k] for k in ("proposal_id", "amount_minor", "proposed_by", "blocked_approvers")},
            "request": {k: request[k] for k in ("action_key", "agent_id", "on_behalf_of", "requested_by",
                                                "requested_at", "payload", "payload_hash")}
            | {"approvals": [{k: a[k] for k in ("approval_id", "approver", "role", "outcome", "ts")}
                             for a in request["approvals"]]},
            "receipt": {k: receipt[k] for k in ("receipt_id", "action_key", "amount_minor", "account_ref",
                                                "executed_at", "ledger_entry_id", "ledger_amount_minor", "posted_at")}}


def involved(path: dict[str, Any]) -> set[str]:
    """Everybody who has already had a part in the case. None of them may judge the appeal."""
    return ({path["request"]["on_behalf_of"], path["request"]["requested_by"], path["proposal"]["proposed_by"]}
            | set(path["proposal"]["blocked_approvers"]) | {a["approver"] for a in path["request"]["approvals"]})
