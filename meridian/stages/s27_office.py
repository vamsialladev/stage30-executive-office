"""The cost office: prices with versions, one change in the ledger, a recommendation, a decision by another."""

from __future__ import annotations

import json
from fractions import Fraction
from typing import Any

from meridian import paths
from meridian.core import events, evidence, ledger, scenario
from meridian.core.approvals import Identity, RoleViolation, require_independent, require_tenant
from meridian.core.clock import SimClock
from meridian.core.db import Database, protect
from meridian.core.ids import canonical, make_id
from meridian.core.money import fmt
from meridian.stages.s22_store import words
from meridian.stages.s23_cases import InvalidRequest, InvalidState, NotFound
from meridian.stages.s27_config import CATEGORIES, ETEC, NAMES, config, quality_floor
from meridian.stages.s27_costs import allocate, check_change, compare, lines

LOG = "serving_events"
OWN_KEYS = ("app:",)
STAFF = ("platform_lead", "cfo", "cto", "operations", "director", "service")
CAN = {
    "what_if": ("platform_lead", "cfo"),
    "record_prices": ("platform_lead",),
    "recommend": ("platform_lead",),
    "decide": ("cfo",),
    "answer": ("cto",),
}
MOST_TIMES = 20  # a price list beyond this is a typing error
STARTS = "2027-01-05T09:00:00Z"  # a day after Stage 29 gave its verdicts
SCHEMA = """
CREATE TABLE IF NOT EXISTS s27_tariffs (
  version INTEGER PRIMARY KEY, change_bp INTEGER NOT NULL, reason TEXT NOT NULL, actor TEXT NOT NULL,
  ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s27_cases (
  case_id TEXT PRIMARY KEY, scenario_id TEXT NOT NULL, option TEXT NOT NULL, tariff INTEGER NOT NULL,
  body TEXT NOT NULL, actor TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s27_entries (
  entry_id TEXT PRIMARY KEY REFERENCES financial_entries(entry_id), option TEXT NOT NULL, tariff INTEGER NOT NULL,
  what TEXT NOT NULL);
"""
TABLES = ("s27_tariffs", "s27_cases", "s27_entries")


class NotFeasible(InvalidState):
    """409. The option misses the quality floor, or the money asked for does not match what it costs."""


def ensure(db: Database) -> None:
    if db.one("SELECT 1 FROM sqlite_master WHERE name = 's27_entries'"):
        return
    events.ensure(db, LOG)
    with db.lock:
        db.conn.executescript(SCHEMA)
        protect(db.conn, TABLES)


class Serving:
    def __init__(self, db: Database, floor: Any = quality_floor):
        ensure(db)
        self.db, self.floor = db, floor
        self.clock = SimClock(self._last() or STARTS)

    # Time, access and the log -------------------------------------------------------------------------------------

    def _last(self) -> str | None:
        return self.db.one(f"SELECT MAX(ts) AS ts FROM (SELECT ts FROM {LOG} UNION ALL SELECT ts FROM s27_tariffs)")[
            "ts"
        ]

    def now(self) -> str:
        if last := self._last():
            self.clock.advance_past(last)
        return self.clock.now()

    def tick(self) -> str:
        self.now()
        return self.clock.tick(1)

    @staticmethod
    def come_in(who: Identity) -> None:
        require_tenant(who, ETEC)
        if who.role not in STAFF:
            raise RoleViolation(f"role {who.role} may not open the cost office")

    @classmethod
    def need(cls, who: Identity, what: str) -> None:
        cls.come_in(who)
        if who.role not in CAN[what]:
            raise RoleViolation(f"role {who.role} may not do this; it needs {' or '.join(CAN[what])}")

    def _replay(self, who: Identity, key: str, case_id: str, type_: str, payload: dict[str, Any]) -> Any:
        if str(key).startswith(OWN_KEYS):
            raise InvalidRequest(f"action_key must not start with {OWN_KEYS[0]}")
        return events.replay_or_none(
            self.db,
            tenant=ETEC,
            action_key=key,
            case_id=case_id,
            actor=who.user_id,
            type_=type_,
            payload=payload,
            log=LOG,
        )

    def _emit(self, actor: str, key: str, case_id: str, type_: str, state: str, payload: dict[str, Any]) -> None:
        events.append(
            self.db,
            tenant=ETEC,
            case_id=case_id,
            action_key=key,
            actor=actor,
            ts=self.tick(),
            state=state,
            type_=type_,
            payload=payload,
            log=LOG,
        )

    def history(self, case_id: str) -> list[dict[str, Any]]:
        return events.history(self.db, ETEC, case_id, LOG)

    # Prices and scenarios -----------------------------------------------------------------------------------------

    def set_up(self) -> None:
        """The first price list, once, and the shared group scenario."""
        scenario.store_group(self.db, paths.CONFIG / "group.json", self.now())
        with self.db.tx() as c:
            if not self.db.count("s27_tariffs"):
                c.execute(
                    "INSERT INTO s27_tariffs VALUES (1, 0, 'First price list (made up)', 'svc-setup', ?)", (self.now(),)
                )

    def tariffs(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.db.rows("SELECT * FROM s27_tariffs ORDER BY version")]

    def tariff(self) -> int:
        return self.db.one("SELECT MAX(version) AS v FROM s27_tariffs")["v"] or 0

    def changes(self, scenario_id: str, tariff: int | None = None) -> list[int]:
        """Every price change that applies: the recorded ones, and the one a stress test adds."""
        upto = self.tariff() if tariff is None else tariff
        found = [t["change_bp"] for t in self.tariffs() if t["version"] <= upto and t["change_bp"]]
        tested = self.levers(scenario_id)["vendor_price_change_bp"]
        return found + ([tested] if tested else [])

    def levers(self, scenario_id: str) -> dict[str, Any]:
        try:
            a = scenario.get(self.db, scenario_id)["assumptions"]
        except scenario.ScenarioError as exc:
            raise NotFound(str(exc)) from None
        if "serving_budget_minor" not in a:  # the shared baseline has no levers of its own
            a = scenario.get(self.db, scenario.GROUP_ID)["assumptions"]
        return {k: a[k] for k in ("vendor_price_change_bp", "serving_budget_minor")}

    def options(self, scenario_id: str = scenario.GROUP_ID) -> dict[str, Any]:
        levers, floor = self.levers(scenario_id), self.floor()
        return {
            "scenario_id": scenario_id,
            "tariff": self.tariff(),
            "floor_source": floor["source"],
            "floor_simulated_only": floor["simulated_only"],
            **compare(levers["serving_budget_minor"], floor, self.changes(scenario_id)),
        }

    def what_if(self, who: Identity, vendor_price_change_bp: int, serving_budget_minor: int) -> dict[str, Any]:
        """A stress test. It changes no price list. The change of the approved plan goes into the ledger once."""
        self.need(who, "what_if")
        check_change(vendor_price_change_bp)
        if type(serving_budget_minor) is not int or not 0 <= serving_budget_minor <= 1_000_000_000:
            raise InvalidRequest("the budget must be whole cents from 0 to 1000000000")
        with self.db.tx():
            s = scenario.variant(
                self.db,
                scenario.GROUP_ID,
                {"vendor_price_change_bp": vendor_price_change_bp, "serving_budget_minor": serving_budget_minor},
                self.now(),
            )
            if s["scenario_id"] != scenario.GROUP_ID:
                self._change(s["scenario_id"], "price change in the stress test")
        return {"scenario_id": s["scenario_id"], **self.options(s["scenario_id"])}

    def record_prices(self, who: Identity, action_key: str, change_bp: int, reason: str) -> dict[str, Any]:
        """The vendor really changed its prices. A new version, one ledger change, and older results stop counting."""
        self.need(who, "record_prices")
        check_change(change_bp)
        if not change_bp:
            raise InvalidRequest("a new price list needs a change")
        payload = {"change_bp": change_bp, "reason": words(reason, "reason")}
        with self.db.tx() as c:
            if self._replay(who, action_key, "PRICES", "prices", payload):
                state = next(e["state"] for e in self.history("PRICES") if e["action_key"] == action_key)
                return {"tariff": int(state.split()[-1]), "replayed": True}
            if not self.tariff():
                raise InvalidState("There is no first price list yet.")
            times = Fraction(1)
            for bp in [*self.changes(scenario.GROUP_ID), change_bp]:
                times *= Fraction(10_000 + bp, 10_000)
            if times > MOST_TIMES:
                raise InvalidRequest(f"all changes together may not pass {MOST_TIMES} times the first price")
            new = self.tariff() + 1
            c.execute(
                "INSERT INTO s27_tariffs VALUES (?,?,?,?,?)",
                (new, change_bp, payload["reason"], who.user_id, self.now()),
            )
            self._emit(who.user_id, action_key, "PRICES", "prices", f"version {new}", payload)
            entry = self._change(scenario.GROUP_ID, "price change")
            stale = evidence.version_changed(self.db, "data_version", self.data_version(), "EV-27")
        return {"tariff": new, "entry": entry, "evidence_no_longer_current": stale, "replayed": False}

    def data_version(self) -> str:
        return f"{config()['data_version']}+prices-{self.tariff()}"

    # Ledger -------------------------------------------------------------------------------------------------------

    def entries(self, scenario_id: str | None = None) -> list[dict[str, Any]]:
        """Forecasts only. A stress test holds its changes. The approved plan is under the group scenario."""
        rows = self.db.rows(
            "SELECT f.*, s.option, s.tariff, s.what FROM s27_entries s JOIN financial_entries f ON "
            "f.entry_id = s.entry_id ORDER BY f.entry_id"
        )
        return [dict(r) for r in rows if scenario_id in (None, r["scenario_id"])]

    def _entry(
        self, scenario_id: str, option: str, category: str, minor: int, what: str, proof: str = "EV-270001"
    ) -> dict[str, Any]:
        n = 270001 + self.db.count("s27_entries")
        e = ledger.add_entry(
            self.db,
            {
                "entry_id": make_id("FIN", n),
                "benefit_id": None,
                "owner": "Head of platform (simulated)",
                "period": "FY2027",
                "amount_minor": minor,
                "currency": "USD",
                "unit": "US cents a year",
                "cost_category": category,
                "kind": "forecast",
                "evidence_id": proof,
                "status": "projected",
                "scenario_id": scenario_id,
            },
        )
        with self.db.tx() as c:
            c.execute("INSERT INTO s27_entries VALUES (?,?,?,?)", (e["entry_id"], option, self.tariff(), what))
        return e

    def plan(self) -> str | None:
        """The option whose cost is in the ledger: the last one that the CFO approved outside a stress test."""
        rows = [r for r in self.entries(scenario.GROUP_ID) if r["what"] != "one-time move"]
        return rows[-1]["option"] if rows else None

    def _change(self, scenario_id: str, what: str) -> dict[str, Any] | None:
        """One entry for the difference between what is booked and what the plan costs now. A repeat adds nothing."""
        option = self.plan()
        if option is None:
            return None
        calls = sum(e["amount_minor"] for e in self.entries(scenario.GROUP_ID) if e["cost_category"] == "api_calls")
        if scenario_id != scenario.GROUP_ID:
            calls += sum(e["amount_minor"] for e in self.entries(scenario_id))
        gap = lines(option, self.changes(scenario_id))["api_calls"] - calls
        return self._entry(scenario_id, option, "api_calls", gap, what, "EV-270003") if gap else None

    def _book(self, option: str) -> None:
        """The CFO approved it. New plan: one entry for each line. Another plan: only the differences."""
        before, booked = self.plan(), {}
        for e in self.entries(scenario.GROUP_ID):
            if e["what"] != "one-time move":
                booked[e["cost_category"]] = booked.get(e["cost_category"], 0) + e["amount_minor"]
        now = lines(option, self.changes(scenario.GROUP_ID))
        first, proof = not booked, "EV-270002" if option == "E" else "EV-270001"
        for k in CATEGORIES:
            if gap := now[k] - booked.get(k, 0):
                self._entry(scenario.GROUP_ID, option, k, gap, "approved plan" if first else "change of plan", proof)
        if option != before and (once := config()["one_time_move_minor"].get(option)):  # we move once, not each year
            self._entry(scenario.GROUP_ID, option, "one_time", once, "one-time move", proof)

    def shares(self, option: str | None = None, scenario_id: str = scenario.GROUP_ID) -> dict[str, Any]:
        key = option or self.plan() or self.options(scenario_id)["choice"]
        if key is None:
            raise InvalidState("No option is approved and none fits, so there is nothing to share out.")
        return {
            "option": key,
            "scenario_id": scenario_id,
            **allocate(lines(key, self.changes(scenario_id)), config()["products"]),
        }

    # Recommend and decide -----------------------------------------------------------------------------------------

    def case(self, case_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM s27_cases WHERE case_id = ?", (case_id,))
        if row is None:
            raise NotFound(f"There is no case {case_id}.")
        log = self.history(case_id)
        c = {**dict(row), "body": json.loads(row["body"]), "state": log[-1]["state"], "events": log}
        c["why_not_current"] = self.why_not_current(c)
        return {**c, "why_not_bookable": self.why_not_bookable(c)}

    def tests(self) -> list[dict[str, Any]]:
        """Every stress test that somebody ran, also one that changed no entry."""
        base, out = self.levers(scenario.GROUP_ID), []
        sql = "SELECT scenario_id FROM scenarios WHERE parent_id = ? ORDER BY rowid"
        for r in self.db.rows(sql, (scenario.GROUP_ID,)):
            if (x := self.levers(r["scenario_id"])) != base:
                out.append({"scenario_id": r["scenario_id"], **x})
        return out

    def over_budget(self) -> int:
        """What the booked plan costs above the budget. A price rise can do that without a decision."""
        plan = self.plan()
        return self.option(scenario.GROUP_ID, plan)["over_minor"] if plan else 0

    def why_not_bookable(self, c: dict[str, Any]) -> str | None:
        """Three things that a recommendation may live with and an approval may not."""
        if self.floor()["simulated_only"]:
            return "Stage 29's file is missing or damaged, so the floor is a stand-in."
        if c["scenario_id"] == scenario.GROUP_ID and self.option(c["scenario_id"], c["option"])["needs_a_test"]:
            return f"Nobody has tested the quality of option {c['option']}. Stage 29 has to judge it first."
        return c["why_not_current"] and c["why_not_current"] + " Ask for a new recommendation."

    def cases(self) -> list[dict[str, Any]]:
        return [self.case(r["case_id"]) for r in self.db.rows("SELECT case_id FROM s27_cases ORDER BY case_id")]

    def why_not_current(self, c: dict[str, Any]) -> str | None:
        """Read again at every step, so that new prices or a new floor stop every worker."""
        if c["tariff"] != self.tariff():
            return f"The prices changed. This rests on price list {c['tariff']}, and today's is {self.tariff()}."
        now = self.option(c["scenario_id"], c["option"])
        if not now["good_enough"]:
            return f"It is no longer good enough: {'; '.join(now['misses'])}."
        return None

    def option(self, scenario_id: str, option: str) -> dict[str, Any]:
        found = next((r for r in self.options(scenario_id)["options"] if r["option"] == option), None)
        if found is None:
            raise InvalidRequest(f"option must be one of {', '.join(config()['options'])}")
        return found

    def recommend(
        self, who: Identity, action_key: str, scenario_id: str, option: str, ask_minor: int, reason: str
    ) -> dict[str, Any]:
        """A good enough option, with the exact money that is missing. The floor never moves to fit a budget."""
        self.need(who, "recommend")
        reason = words(reason, "reason")
        if scenario_id == scenario.BASELINE_ID:
            raise InvalidRequest(f"use {scenario.GROUP_ID} for today's prices")
        payload = {"scenario_id": scenario_id, "option": option, "ask_minor": ask_minor, "reason": reason}
        with self.db.tx() as c:
            for r in self.db.rows("SELECT case_id FROM s27_cases"):  # the caller does not know the case number yet
                if any(e["action_key"] == action_key for e in self.history(r["case_id"])):
                    self._replay(who, action_key, r["case_id"], "recommended", payload)
                    return {"case_id": r["case_id"], "state": self.case(r["case_id"])["state"], "replayed": True}
            o = self.option(scenario_id, option)
            if not o["good_enough"]:
                raise NotFeasible(f"Option {option} is not good enough. {'. '.join(o['misses'])}.")
            if type(ask_minor) is not int or ask_minor != o["over_minor"]:
                raise NotFeasible(
                    f"Option {option} costs {fmt(o['total_minor'])} and the budget is "
                    f"{fmt(self.levers(scenario_id)['serving_budget_minor'])}. Ask for exactly "
                    f"{fmt(o['over_minor'])}."
                )
            case_id = make_id("CASE", 270001 + self.db.count("s27_cases"))
            body = {
                "total_minor": o["total_minor"],
                "ask_minor": ask_minor,
                "reason": reason,
                "once_minor": config()["one_time_move_minor"].get(option, 0),
            }
            c.execute(
                "INSERT INTO s27_cases VALUES (?,?,?,?,?,?,?)",
                (case_id, scenario_id, option, self.tariff(), canonical(body), who.user_id, self.now()),
            )
            if self._replay(who, action_key, case_id, "recommended", payload) is None:
                self._emit(who.user_id, action_key, case_id, "recommended", "waiting", payload)
        return {"case_id": case_id, "state": "waiting", "replayed": False}

    def decide(self, who: Identity, action_key: str, case_id: str, outcome: str, reason: str) -> dict[str, Any]:
        self.need(who, "decide")
        if outcome not in ("approved", "declined"):
            raise InvalidRequest("outcome must be approved or declined")
        payload = {"outcome": outcome, "reason": words(reason, "reason")}
        with self.db.tx():
            if self._replay(who, action_key, case_id, "decided", payload):
                return {"case_id": case_id, "state": self.case(case_id)["state"], "replayed": True}
            c = self.case(case_id)
            require_independent(who, c["actor"])
            if c["state"] != "waiting":
                raise InvalidState(f"This case is already {c['state']}.")
            if outcome == "approved" and c["why_not_bookable"]:
                raise InvalidState(c["why_not_bookable"])
            self._emit(who.user_id, action_key, case_id, "decided", outcome, payload)
            tested = c["scenario_id"] != scenario.GROUP_ID  # a plan for "if this happens" books nothing yet
            if outcome == "approved" and not tested:
                self._book(c["option"])
        return {"case_id": case_id, "state": outcome, "booked": outcome == "approved" and not tested, "replayed": False}

    # A division disputes its share --------------------------------------------------------------------------------

    @staticmethod
    def product_of(who: Identity) -> dict[str, Any]:
        """A division sees its own share and nobody else's."""
        found = next((p for p in config()["products"] if p["tenant"] == who.tenant), None)
        if found is None or who.role not in ("reviewer", "service"):
            raise RoleViolation(f"role {who.role} has no share to look at")
        return found

    def my_share(self, who: Identity) -> dict[str, Any]:
        p, s = self.product_of(who), self.shares()
        return {
            "option": s["option"],
            "approved": self.plan() is not None,
            **next(r for r in s["rows"] if r["product"] == p["id"]),
            "disputes": self.disputes(p["id"]),
        }

    def dispute(self, who: Identity, action_key: str, text: str) -> dict[str, Any]:
        p, payload = self.product_of(who), {"text": words(text, "text")}
        with self.db.tx():
            seen = self._replay(who, action_key, p["id"], "disputed", payload)
            if seen is None:
                self._emit(who.user_id, action_key, p["id"], "disputed", "waiting", payload)
        return {"product": p["id"], "state": "waiting", "replayed": seen is not None}

    def disputes(self, product: str | None = None) -> list[dict[str, Any]]:
        out = []
        for p in config()["products"]:
            if product in (None, p["id"]):
                log = self.history(p["id"])
                answers = {e["payload"]["about"]: e["payload"]["message"] for e in log if e["type"] == "answered"}
                out += [
                    {
                        "event_id": e["event_id"],
                        "product": p["id"],
                        "by": e["actor"],
                        "ts": e["ts"],
                        "text": e["payload"]["text"],
                        "answer": answers.get(e["event_id"]),
                    }
                    for e in log
                    if e["type"] == "disputed"
                ]
        return out

    def answer(self, who: Identity, action_key: str, about: str, message: str) -> dict[str, Any]:
        self.need(who, "answer")
        hit = next((d for d in self.disputes() if d["event_id"] == about), None)
        if hit is None:
            raise NotFound(f"There is no dispute {about}.")
        payload = {"about": about, "message": words(message, "message")}
        with self.db.tx():
            if self._replay(who, action_key, hit["product"], "answered", payload):
                return {"about": about, "state": "answered", "replayed": True}
            if next(d for d in self.disputes() if d["event_id"] == about)["answer"]:
                raise InvalidState("This dispute already has an answer.")
            self._emit(who.user_id, action_key, hit["product"], "answered", "answered", payload)
        return {"about": about, "state": "answered", "replayed": False}


__all__ = ["CATEGORIES", "InvalidRequest", "InvalidState", "NAMES", "NotFeasible", "NotFound", "Serving", "ensure"]
