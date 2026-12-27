"""The agent registry: who owns each agent, what it may do, for whom, and whether it may act now.

Status and owner are never stored as fields. They are read from the append-only control log, so a suspension survives
a restart and nobody can quietly undo it.
"""

from __future__ import annotations

import json
from typing import Any

from meridian.core import evidence
from meridian.core.approvals import AccessError, Identity, require_role, require_tenant
from meridian.core.clock import SimClock, parse
from meridian.core.db import Database
from meridian.core.ids import canonical, make_id
from meridian.stages.s23_cases import InvalidRequest, InvalidState, NotFound, redact
from meridian.stages.s24_config import config, daily_limit, policy

KNOWN_ACTIONS = ("verify_identity", "investigate", "look_up_policy", "propose_refund", "issue_refund")
MONITOR = "svc-monitor"
STAFF = ("analyst", "reviewer", "operator", "risk_officer")


class PolicyRefusal(AccessError):
    """Something the policy never allows, whoever asks."""


def reason_text(text: Any) -> str:
    if not isinstance(text, str) or not 5 <= len(text.strip()) <= 500:
        raise InvalidRequest("give a reason of 5 to 500 characters")
    return redact(text.strip())


class Registry:
    def __init__(self, db: Database, clock: SimClock):
        self.db = db
        self.clock = clock

    def sync(self) -> str:
        """Catch up with the latest thing any worker recorded, so nobody judges an expiry by an old clock."""
        row = self.db.one("SELECT MAX(ts) AS ts FROM (SELECT MAX(ts) AS ts FROM agent_events UNION ALL "
                          "SELECT MAX(ts) FROM agent_control UNION ALL SELECT MAX(granted_at) FROM delegations)")
        if row["ts"]:
            self.clock.advance_past(row["ts"])
        return self.clock.now()

    def tick(self) -> str:
        """One simulated minute after the latest thing anybody recorded, so two workers never go back in time."""
        self.sync()
        return self.clock.tick()

    def log(self, tenant: str, type_: str, actor: str, detail: dict[str, Any], agent_id: str | None = None,
            ts: str | None = None) -> dict[str, Any]:
        with self.db.tx() as c:
            row = {"control_id": make_id("CTL", 240001 + self.db.count("agent_control")), "tenant": tenant,
                   "agent_id": agent_id, "type": type_, "actor": actor, "ts": ts or self.tick(), "detail": detail}
            c.execute("INSERT INTO agent_control VALUES (?,?,?,?,?,?,?)",
                      (*[row[k] for k in ("control_id", "tenant", "agent_id", "type", "actor", "ts")],
                       canonical(detail)))
        return row

    def history(self, tenant: str, agent_id: str | None = None, types: tuple[str, ...] = ()) -> list[dict[str, Any]]:
        sql, args = "SELECT * FROM agent_control WHERE tenant = ?", [tenant]
        if agent_id:
            sql += " AND agent_id = ?"
            args.append(agent_id)
        if types:
            sql += f" AND type IN ({','.join('?' * len(types))})"
            args += types
        return [{**dict(r), "detail": json.loads(r["detail"])}
                for r in self.db.rows(sql + " ORDER BY control_id", tuple(args))]

    # Agents ----------------------------------------------------------------------------------------------------

    def register(self, who: Identity, spec: dict[str, Any]) -> dict[str, Any]:
        require_role(who, "operator", "service")
        require_tenant(who, spec["tenant"])
        unknown = sorted(set(spec["actions"]) - set(KNOWN_ACTIONS))
        if unknown:
            raise InvalidRequest(f"unknown action: {', '.join(unknown)}")
        if spec.get("human_approval") is not True:
            raise PolicyRefusal("policy P7: every refund needs a person's approval, so an agent that skips it "
                                "cannot be registered")
        with self.db.tx() as c:
            if c.execute("SELECT 1 FROM agents WHERE agent_id = ?", (spec["agent_id"],)).fetchone():
                raise InvalidState(f"{spec['agent_id']} is already registered")
            ts = self.tick()
            c.execute("INSERT INTO agents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (spec["agent_id"], spec["tenant"], spec["name"], spec["version"], spec["purpose"], spec["owner"],
                       spec["policy"], canonical(spec["actions"]), canonical(spec["tools"]),
                       spec["monthly_allowance_minor"], 1, who.user_id, ts, spec["daily_refund_limit_minor"]))
            self.log(spec["tenant"], "registered", who.user_id, {"version": spec["version"], "owner": spec["owner"]},
                     spec["agent_id"], ts)
        return self.agent(spec["agent_id"])

    def agent(self, agent_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM agents WHERE agent_id = ?", (agent_id,))
        if row is None:
            raise NotFound(agent_id)
        a = {**dict(row), "actions": json.loads(row["actions"]), "tools": json.loads(row["tools"]),
             "human_approval": bool(row["human_approval"])}
        log = self.history(a["tenant"], agent_id)
        status = [e for e in log if e["type"] in ("suspended", "reinstated", "retired")]
        owners = [e["detail"]["to"] for e in log if e["type"] == "ownership_transferred"]
        modes = [e["type"] for e in log if e["type"] in ("sending_allowed", "drafts_only")]
        now = self.clock.now()
        own = a["daily_refund_limit_minor"]
        return {**a, "daily_refund_limit_minor": daily_limit()["amount_minor"] if own is None else own,
                "mode": "may_send" if modes[-1:] == ["sending_allowed"] else "drafts_only",
                "owner": owners[-1] if owners else a["first_owner"],
                "status": {"suspended": "suspended", "retired": "retired"}.get(
                    status[-1]["type"] if status else "", "active"),
                "status_reason": status[-1]["detail"].get("reason") if status else None,
                "spent_minor": self.spent(agent_id), "delegations": self.delegations(agent_id, now),
                "protocols": config()["protocols"], "history": log}

    def agents(self, tenant: str | None = None) -> list[dict[str, Any]]:
        rows = self.db.rows("SELECT agent_id, tenant FROM agents ORDER BY agent_id")
        return [self.agent(r["agent_id"]) for r in rows if tenant in (None, r["tenant"])]

    def _own(self, who: Identity, agent_id: str) -> dict[str, Any]:
        a = self.agent(agent_id)
        require_tenant(who, a["tenant"])
        return a

    def suspend(self, who: Identity, agent_id: str, reason: str) -> dict[str, Any]:
        """Emergency stop. Anyone who works with the agent may pull it; only a risk officer may release it."""
        a = self._own(who, agent_id)
        require_role(who, *STAFF)
        if a["status"] == "retired":
            raise InvalidState("this agent is retired")
        if a["status"] != "suspended":
            self.log(a["tenant"], "suspended", who.user_id, {"reason": reason_text(reason)}, agent_id)
        return self.agent(agent_id)

    def suspend_automatically(self, agent_id: str, reason: str) -> None:
        a = self.agent(agent_id)
        if a["status"] == "active":
            self.log(a["tenant"], "suspended", MONITOR, {"reason": reason, "automatic": True}, agent_id)

    def reinstate(self, who: Identity, agent_id: str, reason: str) -> dict[str, Any]:
        a = self._own(who, agent_id)
        require_role(who, "risk_officer")
        if a["status"] != "suspended":
            raise InvalidState("only a suspended agent can be reinstated")
        self.log(a["tenant"], "reinstated", who.user_id, {"reason": reason_text(reason)}, agent_id)
        return self.agent(agent_id)

    def set_mode(self, who: Identity, agent_id: str, mode: str, reason: str) -> dict[str, Any]:
        """Every agent starts by drafting only. Anyone who works with it may put it back there; only a risk officer may
        let it send, because a person's approval is then the last thing between a proposal and the money."""
        a = self._own(who, agent_id)
        if mode not in ("may_send", "drafts_only"):
            raise InvalidRequest("mode must be may_send or drafts_only")
        require_role(who, *(("risk_officer",) if mode == "may_send" else STAFF))
        if a["status"] == "retired":
            raise InvalidState("this agent is retired")
        if mode == "may_send" and "issue_refund" not in a["actions"]:
            raise InvalidState("this agent was never given the refund action")
        if a["mode"] != mode:
            self.log(a["tenant"], "sending_allowed" if mode == "may_send" else "drafts_only", who.user_id,
                     {"reason": reason_text(reason)}, agent_id)
        return self.agent(agent_id)

    def retire(self, who: Identity, agent_id: str, reason: str) -> dict[str, Any]:
        """Final. The record and its history stay; the agent can never act again under this ID."""
        a = self._own(who, agent_id)
        require_role(who, "operator", "risk_officer")
        if a["status"] == "retired":
            raise InvalidState("this agent is already retired")
        with self.db.tx():
            self.log(a["tenant"], "retired", who.user_id, {"reason": reason_text(reason)}, agent_id)
            self.log(a["tenant"], "delegations_ended", who.user_id, {"because": "retired"}, agent_id)
        return self.agent(agent_id)

    def transfer(self, who: Identity, agent_id: str, new_owner: Identity, reason: str) -> dict[str, Any]:
        """A new owner starts with a clean sheet: every delegation ends and people must delegate again."""
        a = self._own(who, agent_id)
        require_role(who, "operator", "risk_officer")
        require_tenant(new_owner, a["tenant"])
        require_role(new_owner, "operator", "reviewer")
        if a["status"] == "retired" or new_owner.user_id == a["owner"]:
            raise InvalidState("a retired agent cannot move, and the new owner must be somebody else")
        with self.db.tx():
            self.log(a["tenant"], "ownership_transferred", who.user_id,
                     {"from": a["owner"], "to": new_owner.user_id, "reason": reason_text(reason)}, agent_id)
            self.log(a["tenant"], "delegations_ended", who.user_id, {"because": "ownership_transferred"}, agent_id)
        return self.agent(agent_id)

    # Delegation ------------------------------------------------------------------------------------------------

    def delegate(self, who: Identity, agent_id: str, hours: int) -> dict[str, Any]:
        """A person lends the agent their authority for a limited time. An agent or service can never do this."""
        a = self._own(who, agent_id)
        require_role(who, "analyst")
        if type(hours) is not int or not 1 <= hours <= config()["max_delegation_hours"]:
            raise InvalidRequest(f"hours must be a whole number from 1 to {config()['max_delegation_hours']}")
        if a["status"] != "active":
            raise InvalidState(f"this agent is {a['status']}")
        with self.db.tx() as c:
            ts = self.tick()
            end = SimClock(ts).tick(hours * 60)
            row = (make_id("DLG", 240001 + self.db.count("delegations")), agent_id, a["tenant"], who.user_id, ts, end)
            c.execute("INSERT INTO delegations VALUES (?,?,?,?,?,?)", row)
        return {"delegation_id": row[0], "agent_id": agent_id, "delegator": who.user_id, "granted_at": ts,
                "expires_at": end}

    def delegations(self, agent_id: str, now: str) -> list[dict[str, Any]]:
        ended = self.db.one("SELECT MAX(ts) AS ts FROM agent_control WHERE agent_id = ? AND type = 'delegations_ended'",
                            (agent_id,))["ts"] or ""
        latest: dict[str, dict[str, Any]] = {}
        for r in self.db.rows("SELECT * FROM delegations WHERE agent_id = ? ORDER BY delegation_id", (agent_id,)):
            latest[r["delegator"]] = {**dict(r), "live": r["granted_at"] > ended and now < r["expires_at"]}
        return list(latest.values())

    def delegation_live(self, agent_id: str, delegator: str, now: str) -> bool:
        return any(d["delegator"] == delegator and d["live"] for d in self.delegations(agent_id, now))

    # Money the agent spends on its own steps ---------------------------------------------------------------------

    def spent(self, agent_id: str, month: str | None = None) -> int:
        month = month or self.clock.now()[:7]
        return self.db.one("SELECT COALESCE(SUM(amount_minor), 0) AS n FROM agent_spend WHERE agent_id = ? "
                           "AND month = ?", (agent_id, month))["n"]

    def charge(self, agent: dict[str, Any], case_id: str | None, step: str, ts: str, amount: int | None = None) -> None:
        with self.db.tx() as c:
            c.execute("INSERT INTO agent_spend VALUES (?,?,?,?,?,?,?,?)",
                      (make_id("SPN", 240001 + self.db.count("agent_spend")), agent["agent_id"], agent["tenant"],
                       case_id, ts[:7], step, config()["step_cost_minor"][step] if amount is None else amount, ts))

    # Policy version --------------------------------------------------------------------------------------------

    def active_policy(self, tenant: str) -> str:
        log = self.history(tenant, types=("policy_activated",))
        return log[-1]["detail"]["version"] if log else config()["initial_policy"]

    def activate_policy(self, who: Identity, version: str, reason: str) -> str:
        require_role(who, "risk_officer")
        if version not in config()["policies"]:
            raise InvalidRequest("unknown policy version")
        if version != self.active_policy(who.tenant):
            policy(version)
            self.log(who.tenant, "policy_activated", who.user_id, {"version": version, "reason": reason_text(reason)})
            evidence.version_changed(self.db, "policy_version", version, "EV-24")
        return version


def hours_between(a: str, b: str) -> float:
    return round((parse(b) - parse(a)).total_seconds() / 3600, 1)
