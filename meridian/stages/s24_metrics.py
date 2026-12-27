"""What happened, counted from the stored events, receipts and spend. Every rate keeps its numerator and denominator."""

from __future__ import annotations

from collections import Counter
from typing import Any

from meridian.core.approvals import Identity, require_role
from meridian.stages.s24_config import DISPUTE_AGENT, config, daily_limit
from meridian.stages.s24_desk import READERS, Desk

LABEL = "synthetic · measured"
# A person stepping in beyond the approval that every refund needs anyway.
STEPPED_IN = ("revised", "appealed", "manual_exception")


def rate(n: int, d: int, meaning: str) -> dict[str, Any]:
    return {"numerator": n, "denominator": d, "pct": round(100 * n / d, 1) if d else None, "meaning": meaning}


def workflow(desk: Desk, who: Identity) -> dict[str, Any]:
    """The live numbers for one division."""
    require_role(who, *READERS)
    tenant = who.tenant
    cases = desk.list(who)
    logs = {c["case_id"]: desk.events(c) for c in cases}
    started = [c for c, log in logs.items() if log]
    states = Counter(c["state"] for c in cases)
    proposed = [c for c in started if any(e["type"] == "refund_proposed" for e in logs[c])]

    def stepped_in(log: list[dict[str, Any]]) -> list[str]:
        out = []
        if sum(e["type"] == "refund_proposed" and e["payload"]["why"] != "appeal" for e in log) > 1:
            out.append("revised")
        if any(e["type"] == "appealed" for e in log):
            out.append("appealed")
        if any(e["state"] == "manual_exception" for e in log):
            out.append("manual_exception")
        return out

    reasons = {c: stepped_in(logs[c]) for c in started}
    intervened = [c for c in started if reasons[c]]
    settled, declined = states["settled"], states["declined"]
    spend = desk.db.one("SELECT COALESCE(SUM(amount_minor), 0) AS n FROM agent_spend WHERE tenant = ?", (tenant,))["n"]
    stop = desk.stop_conditions(tenant)
    refunds = [r["amount_minor"] for r in desk.db.rows("SELECT amount_minor FROM refund_receipts WHERE tenant = ?",
                                                       (tenant,))]
    return {
        "tenant": tenant, "cases": len(cases), "started": len(started), "states": dict(sorted(states.items())),
        "completion": rate(settled + declined, len(started), "started cases that reached a final answer: refunded or "
                                                             "declined"),
        "completion_of_proposals": rate(settled + declined, len(proposed), "proposed refunds that reached a final "
                                                                           "answer"),
        "escalation": rate(states["with_a_person"], len(started), "started cases handed to a person because policy "
                                                                  "allows no refund yet"),
        "intervention": rate(len(intervened), len(started), "started cases where a person stepped in beyond the "
                                                            "approval every refund needs"),
        "intervention_reasons": dict(sorted(Counter(r for c in started for r in reasons[c]).items())),
        "successful_tasks": settled, "agent_spend_minor": spend,
        "cost_per_successful_task_minor": round(spend / settled) if settled else None,
        "cost_note": "All of the agent's fictional step costs, handed-over cases included, divided by refunds settled. "
                     "Staff time is in the business case.",
        "refunded_minor": sum(refunds), "duplicate_effects": len(stop["duplicate_effects"]),
        "stop_conditions": {k: len(v) for k, v in stop.items()}, "label": LABEL}


def score(play: dict[str, Any]) -> dict[str, Any]:
    """The agent's proposals against the answer key. The agent cannot tell a split payment from a missing one."""
    wrong, all_ = len(play["wrong_proposals"]), len(play["proposals"])
    return {"proposals": all_, "wrong": wrong, "wrong_rate": rate(wrong, all_, "proposals where two settlements add up "
                                                                               "to the payment, so nothing is owed"),
            "why": "The agent sees one side of the ledger. Ledgerline does not tell it that two settlements add up.",
            "caught_by_a_person": wrong, "label": LABEL,
            "caught_note": "The script's reviewers use the answer key. How many a real reviewer would catch is not "
                           "measured yet."}


def spending(desk: Desk) -> dict[str, Any]:
    """The spending report. Each agent's rows must add up to its total, and the total is checked against the limit."""
    out = []
    for a in desk.registry.agents():
        rows = [dict(r) for r in desk.db.rows(
            "SELECT step, COUNT(*) AS times, SUM(amount_minor) AS amount_minor FROM agent_spend "
            "WHERE agent_id = ? GROUP BY step ORDER BY step", (a["agent_id"],))]
        total = sum(r["amount_minor"] for r in rows)
        use = desk.daily_use(a["tenant"], a["agent_id"], desk.clock.now()[:10])
        out.append({"agent_id": a["agent_id"], "name": a["name"], "tenant": a["tenant"], "status": a["status"],
                    "allowance_minor": a["monthly_allowance_minor"], "spent_minor": a["spent_minor"],
                    "left_minor": a["monthly_allowance_minor"] - a["spent_minor"], "by_step": rows,
                    "daily_refund_limit_minor": a["daily_refund_limit_minor"], "mode": a["mode"],
                    "refunded_today_minor": use["refunded_minor"], "daily_limit_alert": use["alert"],
                    "reconciles": total == a["spent_minor"] and all(
                        r["step"] == "simulated_spend"  # the demo control, which has no price per step
                        or r["amount_minor"] == r["times"] * config()["step_cost_minor"][r["step"]] for r in rows)})
    days = [dict(r) for r in desk.db.rows(
        "SELECT tenant, substr(executed_at, 1, 10) AS day, COUNT(*) AS refunds, SUM(amount_minor) AS amount_minor "
        "FROM refund_receipts GROUP BY tenant, day ORDER BY tenant, day")]
    return {"month": desk.clock.now()[:7], "agents": out, "refunded_by_day": days,
            "daily_limit_note": config()["daily_refund_limit"]["note"],
            "daily_limit_alert_percent": daily_limit()["alert_percent"],
            "note": config()["step_cost_note"], "label": LABEL}


def permissions(desk: Desk) -> list[dict[str, str]]:
    """Agent by action: what it may do, and under which conditions."""
    rows = []
    for a in desk.registry.agents():
        for action in config()["step_cost_minor"]:
            may = action in a["actions"] and a["status"] == "active"
            held = may and action == "issue_refund" and a["mode"] == "drafts_only"
            needs = "the person's live delegation; money left in the monthly allowance"
            if action == "issue_refund":
                needs += "; a reviewer's current approval of this exact payload, policy version and evidence; a risk " \
                         "officer too, at or above the high-value line; room in the day's refund limit"
            if held:
                needs = "a risk officer must let it send first; then " + needs
            rows.append({"agent_id": a["agent_id"], "agent": a["name"], "tenant": a["tenant"], "status": a["status"],
                         "action": action, "allowed": "drafts only" if held else "yes" if may else "no",
                         "needs": needs if may else "agent is retired" if a["status"] == "retired" else "not granted"})
    return rows


def people_permissions() -> list[dict[str, str]]:
    who = {"analyst": "start a case; delegate to an agent; change an amount; record an appeal; send an approved "
                      "refund, or send it by hand; suspend an agent or put it back to drafting",
           "reviewer": "approve or decline a refund they did not ask for; suspend an agent or put it back to drafting",
           "operator": "register, transfer and retire agents; send an approved refund, or send it by hand; run "
                       "recovery; suspend an agent or put it back to drafting",
           "risk_officer": "give the second approval on a high-value refund; activate a policy version; suspend an "
                           "agent; release a suspended agent; let an agent send, or put it back to drafting; "
                           "transfer and retire agents",
           "service": "read and export; register an agent at set-up; never approves, delegates or sends"}
    return [{"role": k, "may": v} for k, v in who.items()]


def build(desk: Desk, who: Identity, hosp: Identity, play: dict[str, Any]) -> dict[str, Any]:
    t = play["timeline"]
    return {"t-fins": workflow(desk, who), "t-hosp": workflow(desk, hosp), "proposal_quality": score(play),
            "recovery": {"simulated_minutes": t["minutes"], "steps": len(t["steps"]),
                         "note": "One simulated minute per recorded step after the provider came back. It counts work, "
                                 "not speed.", "from_receipt": len(t["recovered_from_receipt"]),
                         "sent_again": len(t["sent_again"]), "manual_exceptions": len(t["manual_exceptions"]),
                         "unresolved": len(t["unresolved"]), "duplicate_effects": t["duplicate_effects"]},
            "replays": {"sent": play["replays"], "new_refunds": 0 if not desk.stop_conditions(who.tenant)[
                "duplicate_effects"] else None, "provider_calls": desk.provider.refund_calls},
            "agent": DISPUTE_AGENT, "label": LABEL}
