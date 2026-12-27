"""The investment office: a funding case with versions, overrides, appeals, benefits with one owner, and reviews."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import date
from typing import Any

from meridian import paths
from meridian.core import events, evidence, ledger, revision, scenario
from meridian.core.approvals import AccessError, Identity, RoleViolation, require_independent, require_tenant
from meridian.core.clock import SimClock
from meridian.core.db import Database, protect
from meridian.core.ids import canonical, make_id, payload_hash
from meridian.core.money import fmt
from meridian.stages.s21_config import DISCLOSURE, GROUP, config, division, serving_costs
from meridian.stages.s21_finance import pilot, review
from meridian.stages.s21_portfolio import number, portfolio, without_controls
from meridian.stages.s22_store import words
from meridian.stages.s23_cases import InvalidRequest, InvalidState, NotFound

LOG = "investment_events"
OWN_KEYS = ("app:",)
STAFF = ("caio", "investment_committee", "program_director", "benefits_reviewer", "board", "service")
CAN = {
    "what_if": ("caio", "investment_committee"),
    "recommend": ("caio",),
    "decide": ("investment_committee",),
    "claim": ("caio", "program_director"),
    "observe": ("benefits_reviewer",),
    "review": ("benefits_reviewer",),
    "answer": ("board",),
}
STARTS = "2027-01-06T09:00:00Z"  # a day after Stage 27's decisions
KEPT = "2034-01-06T00:00:00Z"  # a paid invoice does not go out of date. Seven years is an assumption
QUARTERS = ("03-31", "06-30", "09-30", "12-31")
STAND_IN = "The running costs are a stand-in, because Stage 27's file is missing or damaged."
TIME, CASH = "BEN-210001", "BEN-210002"
DOCUMENTS = ("invoice", "bank statement", "payroll record")
SCHEMA = """
CREATE TABLE IF NOT EXISTS s21_cases (
  case_id TEXT PRIMARY KEY, scenario_id TEXT NOT NULL, inputs TEXT NOT NULL, actor TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s21_selections (
  case_id TEXT NOT NULL REFERENCES s21_cases(case_id), version INTEGER NOT NULL, body TEXT NOT NULL,
  PRIMARY KEY (case_id, version));
CREATE TABLE IF NOT EXISTS s21_reviews (
  review_id INTEGER PRIMARY KEY, quarter INTEGER NOT NULL, body TEXT NOT NULL, actor TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s21_documents (
  document TEXT PRIMARY KEY, kind TEXT NOT NULL, entry_id TEXT NOT NULL REFERENCES financial_entries(entry_id),
  actor TEXT NOT NULL, ts TEXT NOT NULL);
"""
TABLES = ("s21_cases", "s21_selections", "s21_reviews", "s21_documents")


class NotFeasible(InvalidState):
    """409. The rule does not allow it, and the message says why."""


def ensure(db: Database) -> None:
    if db.one("SELECT 1 FROM sqlite_master WHERE name = 's21_documents'"):
        return
    events.ensure(db, LOG)
    with db.lock:
        db.conn.executescript(SCHEMA)
        protect(db.conn, TABLES)


def day(value: Any, what: str) -> str:
    try:
        if isinstance(value, str) and re.fullmatch(r"20\d\d-\d\d-\d\d", value):
            return date.fromisoformat(value).isoformat()
    except ValueError:
        pass
    raise InvalidRequest(f"{what} must be a date like 2027-04-07")


class Office:
    def __init__(self, db: Database, serving: Callable[[], dict[str, Any]] = serving_costs):
        ensure(db)
        self.db, self.serving = db, serving
        self.clock = SimClock(self._last() or STARTS)

    # Time, access and the log -------------------------------------------------------------------------------------

    def _last(self) -> str | None:
        return self.db.one(f"SELECT MAX(ts) AS ts FROM {LOG}")["ts"]

    def now(self) -> str:
        if last := self._last():
            self.clock.advance_past(last)
        return self.clock.now()

    def tick(self) -> str:
        self.now()
        return self.clock.tick(1)

    @staticmethod
    def come_in(who: Identity) -> None:
        require_tenant(who, GROUP)
        if who.role not in STAFF:
            raise RoleViolation(f"role {who.role} may not open the investment office")

    @classmethod
    def need(cls, who: Identity, what: str) -> None:
        cls.come_in(who)
        if who.role not in CAN[what]:
            raise RoleViolation(f"role {who.role} may not do this; it needs {' or '.join(CAN[what])}")

    def _once(self, who: Identity, key: str, about: str, type_: str, state: str, payload: dict[str, Any],
              act: Callable[[], Any] | None = None) -> bool:
        """Do it and log it, unless the same request was here before. Returns True for a repeat."""
        if str(key).startswith(OWN_KEYS):
            raise InvalidRequest(f"action_key must not start with {OWN_KEYS[0]}")
        same = {"tenant": GROUP, "action_key": key, "case_id": about, "actor": who.user_id, "type_": type_,
                "payload": payload, "log": LOG}
        with self.db.tx():
            if events.replay_or_none(self.db, **same):
                return True
            if act:
                act()
            events.append(self.db, ts=self.tick(), state=state, **same)
        return False

    def history(self, about: str) -> list[dict[str, Any]]:
        return events.history(self.db, GROUP, about, LOG)

    # Set up -------------------------------------------------------------------------------------------------------

    def set_up(self) -> None:
        """The pilot's two benefits, one owner each, and its three forecasts. Time and cash stay apart."""
        scenario.store_group(self.db, paths.CONFIG / "group.json", self.now())
        if self.db.one("SELECT 1 FROM benefits WHERE benefit_id = ?", (TIME,)):
            return
        p = pilot()
        same = {"process": "hotel staff assistant", "population": "hotel staff who use it", "period": "FY2027",
                "initiative_id": "INI-210001"}
        with self.db.tx():
            ledger.add_benefit(self.db, benefit_id=TIME, owner="Hospitality operations lead (simulated)",
                               type_="time_released", metric="hours released", **same)
            ledger.add_benefit(self.db, benefit_id=CASH, owner="Hospitality finance partner (simulated)",
                               type_="cash_saved", metric="cash no longer spent", **same)
            self._entry(TIME, "Hospitality operations lead (simulated)", p["time_value_minor"], "value of time, not cash")
            self._entry(CASH, "Hospitality finance partner (simulated)", p["modelled_cash_minor"], "modelled cash")
            self._entry(None, "Transformation director (simulated)", p["cost_minor"], "pilot cost")

    def _entry(self, benefit: str | None, owner: str, minor: int, category: str, seen: str | None = None) -> str:
        n = 210001 + self.db.one("SELECT COUNT(*) AS n FROM financial_entries WHERE entry_id LIKE 'FIN-21%'")["n"]
        ledger.add_entry(self.db, {
            "entry_id": make_id("FIN", n), "benefit_id": benefit, "owner": owner, "period": "FY2027", "amount_minor": minor,
            "currency": "USD", "unit": "US cents a year", "cost_category": category,
            "kind": "observation" if seen else "forecast", "evidence_id": seen or "EV-210001",
            "status": "measured" if seen else "projected", "scenario_id": scenario.GROUP_ID})
        return make_id("FIN", n)

    # Scenarios and the portfolio ----------------------------------------------------------------------------------

    def levers(self, scenario_id: str) -> tuple[int, bool]:
        try:
            a = scenario.get(self.db, scenario_id)["assumptions"]
        except scenario.ScenarioError as exc:
            raise NotFound(str(exc)) from None
        if "portfolio_ceiling_minor" not in a:
            raise InvalidRequest(f"{scenario_id} has no ceiling for this money. Use {scenario.GROUP_ID} or one of its variants")
        return a["portfolio_ceiling_minor"], bool(a["vendor_price_change_bp"])

    def view(self, scenario_id: str = scenario.GROUP_ID, pinned: tuple[str, ...] = (), dropped: tuple[str, ...] = ()) -> dict[str, Any]:
        ceiling, rise = self.levers(scenario_id)
        s = self.serving()
        return {"scenario_id": scenario_id, "serving_source": s["source"], "serving_simulated_only": s["simulated_only"],
                "inputs": self.inputs(s), "serving_entries": s["entry_ids"] + (s["rise_entry_ids"] if rise else []),
                **portfolio(s, ceiling, rise, pinned, dropped)}

    @staticmethod
    def inputs(s: dict[str, Any]) -> str:
        """The proposals and weights are in it by their content, so that an edited file stops every waiting list."""
        return f"{config()['data_version']}+{config()['policy_version']}+{payload_hash(config())[:8]}+serving-{s['digest']}"

    def what_if(self, who: Identity, portfolio_ceiling_minor: int, vendor_price_change_bp: int = 0) -> dict[str, Any]:
        self.need(who, "what_if")
        number(portfolio_ceiling_minor, 0, 10_000_000_000, "the ceiling in cents")
        known = self.serving()["rise_bp"]
        if type(vendor_price_change_bp) is not int or vendor_price_change_bp not in (0, known):
            raise InvalidRequest(f"the price change must be 0 or {known}: only Stage 27's ledger entry can be used here")
        with self.db.tx():
            s = scenario.variant(self.db, scenario.GROUP_ID, {"portfolio_ceiling_minor": portfolio_ceiling_minor,
                                                              "vendor_price_change_bp": vendor_price_change_bp}, self.now())
        return self.view(s["scenario_id"])

    # The funding case ---------------------------------------------------------------------------------------------

    def recommend(self, who: Identity, action_key: str, scenario_id: str, reason: str) -> dict[str, Any]:
        self.need(who, "recommend")
        payload = {"scenario_id": scenario_id, "reason": words(reason, "reason")}
        with self.db.tx() as c:
            for r in self.db.rows("SELECT case_id FROM s21_cases"):  # the caller does not know the case number yet
                if any(e["action_key"] == action_key for e in self.history(r["case_id"])):
                    self._once(who, action_key, r["case_id"], "recommended", "waiting", payload)
                    return {"case_id": r["case_id"], "state": self.case(r["case_id"])["state"], "replayed": True}
            v = self.view(scenario_id)
            if v["serving_simulated_only"]:
                raise InvalidState(STAND_IN + " Nothing can be recommended on it.")
            if missing := without_controls(v):
                raise NotFeasible(f"This ceiling does not pay for {' and '.join(missing)}, and they are mandatory controls.")
            case_id = make_id("CASE", 210001 + self.db.count("s21_cases"))

            def act() -> None:
                c.execute("INSERT INTO s21_cases VALUES (?,?,?,?,?)", (case_id, scenario_id, v["inputs"], who.user_id, self.now()))
                c.execute("INSERT INTO s21_selections VALUES (?,1,?)", (case_id, canonical({**v, "overrides": []})))
            self._once(who, action_key, case_id, "recommended", "waiting", payload, act)
        return {"case_id": case_id, "state": "waiting", "replayed": False}

    def case(self, case_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM s21_cases WHERE case_id = ?", (case_id,))
        if row is None:
            raise NotFound(f"There is no case {case_id}.")
        log = self.history(case_id)
        versions = [json.loads(r["body"]) for r in
                    self.db.rows("SELECT body FROM s21_selections WHERE case_id = ? ORDER BY version", (case_id,))]
        c = {**dict(row), "version": len(versions), "selection": versions[-1], "first": versions[0], "events": log,
             "state": next(e["state"] for e in reversed(log) if e["type"] in ("recommended", "decided")),
             "appeals": self.appeals(case_id)}
        c["replaced_by"] = in_force if c["state"] == "approved" and (in_force := self.in_force()) != case_id else None
        return {**c, "why_not_current": self.why_not_current(c)}

    def cases(self) -> list[dict[str, Any]]:
        return [self.case(r["case_id"]) for r in self.db.rows("SELECT case_id FROM s21_cases ORDER BY case_id")]

    def why_not_current(self, c: dict[str, Any]) -> str | None:
        """Read again at every step, so that a changed cost stops every worker."""
        s = self.serving()
        if s["simulated_only"]:
            return STAND_IN
        if c["inputs"] != self.inputs(s):
            return "The running costs from Stage 27 or the proposals changed after this was worked out."
        return None

    def _open(self, who: Identity, case_id: str) -> dict[str, Any]:
        c = self.case(case_id)
        require_independent(who, c["actor"])
        if c["state"] != "waiting":
            raise InvalidState(f"This case is already {c['state']}.")
        return c

    def override(self, who: Identity, action_key: str, case_id: str, proposal: str, action: str, reason: str,
                 review_date: str) -> dict[str, Any]:
        """The committee puts one proposal first or takes one out. It is a new version. The ranking stays visible."""
        self.need(who, "decide")
        if action not in ("fund", "drop"):
            raise InvalidRequest("action must be fund or drop")
        review_date = day(review_date, "review_date")
        payload = {"proposal": proposal, "action": action, "reason": words(reason, "reason"), "review_date": review_date}

        def act() -> None:
            c = self._open(who, case_id)
            if c["why_not_current"]:
                raise InvalidState(c["why_not_current"] + " Ask for a new recommendation.")
            if review_date <= self.now()[:10]:
                raise InvalidRequest("the review date must be in the future")
            old = {r["id"]: r for r in c["selection"]["rows"]}
            if proposal not in old:
                raise NotFound(f"There is no proposal {proposal}.")
            if action == "drop" and old[proposal]["mandatory"]:
                raise NotFeasible(f"{proposal} is a mandatory control. The committee cannot take it out.")
            overrides = [o for o in c["selection"]["overrides"] if o["proposal"] != proposal] + [payload]
            picks = {a: tuple(o["proposal"] for o in overrides if o["action"] == a) for a in ("fund", "drop")}
            v = self.view(c["scenario_id"], picks["fund"], picks["drop"])
            now = {r["id"]: r for r in v["rows"]}
            lost = next((k for k in picks["fund"] if now[k]["state"] != "funded"), None)
            if lost:
                raise NotFeasible(f"{lost} cannot be funded this way. {now[lost]['why']}")
            with self.db.tx() as t:
                t.execute("INSERT INTO s21_selections VALUES (?,?,?)", (case_id, c["version"] + 1, canonical({**v, "overrides": overrides})))
        again = self._once(who, action_key, case_id, "overridden", "waiting", payload, act)
        return {"case_id": case_id, "version": self.case(case_id)["version"], "replayed": again}

    def decide(self, who: Identity, action_key: str, case_id: str, version: int, outcome: str, reason: str) -> dict[str, Any]:
        """The version is part of the request: nobody approves a list that they did not see."""
        self.need(who, "decide")
        if outcome not in ("approved", "declined"):
            raise InvalidRequest("outcome must be approved or declined")
        payload = {"outcome": outcome, "version": version, "reason": words(reason, "reason")}

        def act() -> None:
            c = self._open(who, case_id)
            if version != c["version"]:
                raise InvalidState(f"You looked at version {version}, and version {c['version']} is the latest.")
            if outcome == "approved" and c["why_not_current"]:
                raise InvalidState(c["why_not_current"] + " Ask for a new recommendation.")
        again = self._once(who, action_key, case_id, "decided", outcome, payload, act)
        return {"case_id": case_id, "state": self.case(case_id)["state"], "replayed": again}

    def in_force(self) -> str | None:
        """The approval that came last counts, whatever number its case has."""
        row = self.db.one(f"SELECT case_id FROM {LOG} WHERE tenant = ? AND type = 'decided' AND state = 'approved' ORDER BY event_id DESC LIMIT 1", (GROUP,))
        return row and row["case_id"]

    def approved(self) -> dict[str, Any] | None:
        found = self.in_force()
        return self.case(found) if found else None

    # A division reads its own proposals and appeals to the board --------------------------------------------------

    @staticmethod
    def division_of(who: Identity) -> dict[str, Any]:
        found = division(who.tenant)
        if found is None or who.role not in ("reviewer", "service"):
            raise RoleViolation(f"role {who.role} has no proposals to look at")
        return found

    def mine(self, who: Identity) -> dict[str, Any]:
        d, c = self.division_of(who), self.approved()
        rows = [r for r in (c["selection"]["rows"] if c else []) if r["division_name"] == d["name"]]
        return {"division": d["name"], "case_id": c["case_id"] if c else None, "rows": rows,
                "appeals": [a for a in (c["appeals"] if c else []) if a["division"] == d["name"]]}

    def appeal(self, who: Identity, action_key: str, case_id: str, proposal: str, text: str) -> dict[str, Any]:
        d = self.division_of(who)
        payload = {"proposal": proposal, "text": words(text, "text"), "division": d["name"]}

        def act() -> None:
            c = self.case(case_id)
            row = next((r for r in c["selection"]["rows"] if r["id"] == proposal), None)
            if c["state"] != "approved" or row is None or row["division_name"] != d["name"]:
                raise NotFound("There is no approved decision on such a proposal in your division.")
            if row["state"] == "funded":
                raise InvalidState(f"{proposal} is funded, so there is nothing to appeal.")
            if any(a["proposal"] == proposal and not a["answer"] for a in c["appeals"]):
                raise InvalidState(f"An appeal about {proposal} is already waiting for the board.")
        return {"proposal": proposal, "state": "waiting", "replayed": self._once(who, action_key, case_id, "appealed", "waiting", payload, act)}

    def appeals(self, case_id: str) -> list[dict[str, Any]]:
        log = self.history(case_id)
        answers = {e["payload"]["about"]: e["payload"] for e in log if e["type"] == "answered"}
        return [{"event_id": e["event_id"], "by": e["actor"], "ts": e["ts"], **e["payload"], "answer": answers.get(e["event_id"])}
                for e in log if e["type"] == "appealed"]

    def answer(self, who: Identity, action_key: str, case_id: str, about: str, outcome: str, message: str) -> dict[str, Any]:
        self.need(who, "answer")
        if outcome not in ("stands", "look again"):
            raise InvalidRequest("outcome must be stands or look again")
        payload = {"about": about, "outcome": outcome, "message": words(message, "message")}

        def act() -> None:
            hit = next((a for a in self.case(case_id)["appeals"] if a["event_id"] == about), None)
            if hit is None:
                raise NotFound(f"There is no appeal {about}.")
            if hit["answer"]:
                raise InvalidState("This appeal already has an answer.")
        return {"about": about, "state": outcome, "replayed": self._once(who, action_key, case_id, "answered", "answered", payload, act)}

    # Benefits and reviews -----------------------------------------------------------------------------------------

    def add_benefit(self, who: Identity, action_key: str, owner: str, type: str, process: str, metric: str,  # noqa: A002
                    population: str) -> dict[str, Any]:
        """One owner, one fingerprint. A second one for the same thing is refused, so nothing is counted twice."""
        self.need(who, "claim")
        payload = {"owner": words(owner, "owner", 80), "type": type, **{k: words(v, k, 120) for k, v in (
            ("process", process), ("metric", metric), ("population", population))}}

        def act() -> None:
            n = 210001 + self.db.one("SELECT COUNT(*) AS n FROM benefits WHERE benefit_id LIKE 'BEN-21%'")["n"]
            try:
                ledger.add_benefit(self.db, benefit_id=make_id("BEN", n), owner=payload["owner"], initiative_id="INI-210002",
                                   type_=type, period="FY2027", process=payload["process"], metric=payload["metric"],
                                   population=payload["population"])
            except ledger.LedgerError as exc:
                raise (InvalidState if "duplicate" in str(exc) else InvalidRequest)(f"{exc}.") from None
        return {"state": "recorded", "replayed": self._once(who, action_key, "BENEFITS", "benefit", "recorded", payload, act)}

    def benefits(self, prefix: str = "BEN-") -> list[dict[str, Any]]:
        """Every benefit in the shared ledger, with its forecasts and observations kept apart."""
        out = []
        for r in self.db.rows("SELECT * FROM benefits WHERE benefit_id LIKE ? ORDER BY benefit_id", (f"{prefix}%",)):
            body = json.loads(r["body"])
            entries = [dict(e) for e in self.db.rows("SELECT * FROM financial_entries WHERE benefit_id = ? ORDER BY entry_id", (r["benefit_id"],))]
            out.append({**body, "stage": int(r["benefit_id"][4:6]), "forecasts": [e for e in entries if e["kind"] == "forecast"],
                        "observations": [e for e in entries if e["kind"] == "observation"]})
        return out

    def observe(self, who: Identity, action_key: str, benefit_id: str, kind: str, document: str, amount_minor: int) -> dict[str, Any]:
        """Finance saw a document. Only this makes a dollar verified, and only for a benefit that is cash."""
        self.need(who, "observe")
        if kind not in DOCUMENTS:
            raise InvalidRequest(f"kind must be one of {', '.join(DOCUMENTS)}")
        if not isinstance(document, str) or not re.fullmatch(r"[A-Z]{2,5}-\d{3,8}", document):
            raise InvalidRequest("document must be a number like INV-1001")
        number(amount_minor, 1, 1_000_000_000, "amount_minor")
        payload = {"benefit_id": benefit_id, "kind": kind, "document": document, "amount_minor": amount_minor}

        def act() -> None:
            b = next((x for x in self.benefits("BEN-21") if x["benefit_id"] == benefit_id), None)
            if b is None:
                raise NotFound(f"There is no benefit {benefit_id}.")
            if b["type"] != "cash_saved":
                raise NotFeasible("Time is not cash. A document can only confirm a benefit of type cash_saved.")
            seen = {r["document"].split("-")[0] + "-" + r["document"].split("-")[1].lstrip("0") for r in self.db.rows("SELECT document FROM s21_documents")}
            if document.split("-")[0] + "-" + document.split("-")[1].lstrip("0") in seen:
                raise InvalidState(f"{document} is already counted.")
            n = 219001 + self.db.count("s21_documents")
            ev = make_id("EV", n)
            with self.db.tx() as c:
                evidence.store(self.db, {
                    "evidence_id": ev, "stage": 21, "source": f"{kind} {document}", "method": "read by the benefits reviewer",
                    "numerator": amount_minor, "denominator": 1, "unit": "US cents", "date": self.now()[:10],
                    "limitations": "A made-up document in a demo. Nobody received or paid this money.",
                    "permission": "public-safe", "artifact": document, "origin": "synthetic", "status": "measured",
                    "data_version": config()["data_version"], "policy_version": config()["policy_version"],
                    "code_version": revision.code_revision(), "model_version": None, "expires_at": KEPT})
                entry = self._entry(benefit_id, b["owner"], amount_minor, "verified cash", ev)
                c.execute("INSERT INTO s21_documents VALUES (?,?,?,?,?)", (document, kind, entry, who.user_id, self.now()))
        return {"document": document, "state": "counted", "replayed": self._once(who, action_key, "BENEFITS", "observed", "counted", payload, act)}

    def verified(self) -> int | None:
        """Cash from documents for the pilot, or None when nobody has seen one."""
        t = ledger.verified_total(self.db, scenario_id=scenario.GROUP_ID, type_="cash_saved", now=self.now())
        mine = [x for x in t["counted"] if x["benefit_id"] == CASH]
        return sum(x["amount_minor"] for x in mine) if mine else None

    def bridge(self, adoption_bp: int | None = None, cash_bp: int | None = None) -> dict[str, Any]:
        return pilot(adoption_bp, cash_bp, self.verified())

    def hold_review(self, who: Identity, action_key: str, quarter: int, note: str) -> dict[str, Any]:
        """The benefits reviewer owns no benefit. The rule gives the answer, not the person."""
        self.need(who, "review")
        number(quarter, 1, 4, "quarter")
        payload = {"quarter": quarter, "note": words(note, "note")}

        def act() -> None:
            today, year = self.now()[:10], int(STARTS[:4])
            if quarter > 1 and today <= f"{year}-{QUARTERS[quarter - 2]}":
                raise NotFeasible(f"Quarter {quarter} has not started. Today is {today}.")
            ends = f"{year}-{QUARTERS[quarter - 1]}"
            body = {**review(pilot()["modelled_cash_minor"], self.verified(), quarter), "held_on": today, "quarter_ends": ends, "early": today <= ends,
                    "note": payload["note"], "action_key": action_key, "disclosure": DISCLOSURE}
            with self.db.tx() as c:
                c.execute("INSERT INTO s21_reviews VALUES (?,?,?,?,?)", (self.db.count("s21_reviews") + 1, quarter, canonical(body), who.user_id, self.now()))
        again = self._once(who, action_key, "PILOT", "reviewed", "recorded", payload, act)
        return {**next(x for x in self.reviews() if x["action_key"] == action_key), "replayed": again}

    def reviews(self) -> list[dict[str, Any]]:
        return [{**json.loads(r["body"]), "review_id": r["review_id"], "actor": r["actor"], "ts": r["ts"]}
                for r in self.db.rows("SELECT * FROM s21_reviews ORDER BY review_id")]


def says(v: dict[str, Any]) -> str:
    """One line about a selection."""
    c = v["count"]
    return f"{c['funded']} of {sum(c.values())} proposals for {fmt(v['funded_minor'], 0)}"


__all__ = ["AccessError", "DOCUMENTS", "InvalidRequest", "InvalidState", "NotFeasible", "NotFound", "Office", "ensure", "says"]
