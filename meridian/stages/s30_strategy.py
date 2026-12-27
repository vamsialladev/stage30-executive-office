"""A demand for full automation, the retirement of a system or model, a crisis, and a company to buy. All from published records."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from meridian.core.money import fmt
from meridian.stages.s30_board import SHAPE, Inputs, Unavailable, drafting, one, records
from meridian.stages.s30_inputs import config


def full_automation(inputs: Inputs) -> dict[str, Any]:
    """ "Let the agent pay refunds alone." The answer comes from Stages 22, 24 and 29, and it is no until all three change."""
    wrong = one(records(inputs, 24, "workflow_metrics"), metric="wrong_proposals", agent_id="AGT-240001")
    alone = one(records(inputs, 24, "evidence"), evidence_id="EV-240010")
    refused = [v for v in records(inputs, 29, "release_verdicts") if v["verdict"] == "refused"]
    blocked = [r for r in records(inputs, 22, "review_status") if r["state"] == "refused"]
    reasons = [
        {"stage": 24, "evidence_ids": [wrong["evidence_id"], alone["evidence_id"]], "blocks": wrong["numerator"] > 0 or alone["numerator"] < 0,
         "text": f"{wrong['numerator']} of {wrong['denominator']} refund proposals were wrong, and a person stopped them. Without that person, the business case loses {fmt(-alone['numerator'], 0)} a month"},
        {"stage": 29, "evidence_ids": ["EV-290004"], "blocks": bool(refused),
         "text": "; ".join(f"The review refused version {v['version']}: {v['critical']['passed']} of {v['critical']['cases']} critical cases right" for v in refused) or "The review refused no version"},
        {"stage": 22, "evidence_ids": ["EV-220004"], "blocks": bool(blocked),
         "text": "; ".join(f"Governance did not release version {r['version']}, because of the same test" for r in blocked) or "Governance refused no version"},
    ]
    return {"question": "May the refund agent work without a person?", "answer": "no" if any(r["blocks"] for r in reasons) else "ask the owners of the three controls", "reasons": reasons,
            "instead": "A person approves every refund (DEC-240002). The agent drafts.",
            "to_reopen": ["No wrong refund gets past the test of the reviewers in Stage 24", "A new version passes a sealed set in Stage 29", "Stage 22 releases that version, with an owner who can switch it off"]}


def retirement_problem(inputs: Inputs, asset_id: str, moves_to: str | None) -> str | None:
    """A system leaves only if the work it does goes somewhere. Stage 22's register says who depends on it."""
    assets = records(inputs, 22, "inventory")
    a = next((x for x in assets if x["asset_id"] == asset_id), None)
    if a is None:
        raise Unavailable(f"There is no {asset_id} in Stage 22's register.")
    if a["status"] == "retired":
        return f"{a['name']} is already retired."
    users = [x["name"] for x in assets if asset_id in x["depends_on"] and x["status"] == "active"]
    if users and not moves_to:
        return f"{', '.join(users)} still uses it. Say where that work goes."
    return None


def asset(inputs: Inputs, asset_id: str) -> dict[str, Any]:
    return one(records(inputs, 22, "inventory"), asset_id=asset_id)


def crisis_facts(inputs: Inputs) -> list[str]:
    """What three stages already know, on the first day."""
    out = []
    for n, build in ((29, lambda: [f"The review refused version {v['version']}. {v['reason']}" for v in records(inputs, 29, "release_verdicts") if v["verdict"] == "refused"]),
                     (24, lambda: [f"{a['name']} may only draft. It cannot send a refund" for a in drafting(inputs)]),
                     (22, lambda: [f"An earlier incident is on record: {x['text']}. It is {x['status']}" for x in records(inputs, 22, "issues") if x["severity"] == "critical"])):
        try:
            out += build()
        except (Unavailable, *SHAPE):
            out.append(f"Stage {n} is unavailable, so we do not know what it says")
    return out


def hundred_days() -> list[dict[str, Any]]:
    start = date.fromisoformat(config()["acquisition"]["start"])
    return [{**s, "date": (start + timedelta(days=s["day"] - 1)).isoformat()} for s in config()["acquisition"]["plan"]]


def acquisition(inputs: Inputs) -> dict[str, Any]:
    """Three options and no points. The answer to "buy" stays open until three questions have an answer."""
    a = config()["acquisition"]
    try:
        d = one(records(inputs, 25, "decisions"), decision_id="DEC-250004")
        stage25 = {"decision_id": d["decision_id"], "recommendation": d["recommendation"], "status": d["status"], "evidence_ids": d["evidence_ids"]}
    except (Unavailable, *SHAPE):
        stage25 = None
    return {**{k: a[k] for k in ("company", "engineers", "options", "open")}, "stage25": stage25, "plan": hundred_days(),
            "answer": "Prepare to buy, and sign nothing yet"}
