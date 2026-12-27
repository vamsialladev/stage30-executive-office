"""The board office: pack versions, challenges to a saving, the approval, a crisis, and the start of an integration."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from meridian import paths
from meridian.core import events, evidence, ledger, revision, scenario
from meridian.core.approvals import Identity, RoleViolation, require_independent, require_tenant
from meridian.core.clock import SimClock
from meridian.core.db import Database, protect
from meridian.core.ids import canonical, make_id
from meridian.stages.s21_office import day
from meridian.stages.s21_portfolio import number
from meridian.stages.s22_store import words
from meridian.stages.s23_cases import InvalidRequest, InvalidState, NotFound
from meridian.stages.s30_board import BOTH, SHAPE, Inputs, Unavailable, dataset, dissent, one, recommendation, records
from meridian.stages.s30_inputs import GROUP, config, read_all
from meridian.stages.s30_strategy import acquisition, asset, crisis_facts, full_automation, retirement_problem

LOG = "board_events"
OWN_KEYS = ("app:",)
STAFF = ("caio", "board", "group_cfo", "investment_committee", "program_director", "benefits_reviewer", "audit_lead", "release_manager", "service")
CAN = {
    "shock": ("caio", "group_cfo", "board"),
    "recommend": ("caio",),
    "decide": ("board",),
    "challenge": ("board", "audit_lead"),
    "answer": ("group_cfo",),
    "crisis": ("release_manager",),
    "integrate": ("program_director",),
    "confirm": ("group_cfo",),
    "retire": ("caio",),
}
STARTS = "2027-01-07T09:00:00Z"  # a day after Stage 21's decisions
ENDS = "2027-07-07T00:00:00Z"
AUDIENCES = ("staff", "customers", "board")
SCHEMA = """
CREATE TABLE IF NOT EXISTS s30_packs (
  version INTEGER PRIMARY KEY, dataset_id TEXT NOT NULL, body TEXT NOT NULL, actor TEXT NOT NULL, ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS s30_challenges (
  challenge_id TEXT PRIMARY KEY, entry_id TEXT NOT NULL REFERENCES financial_entries(entry_id), reason TEXT NOT NULL,
  actor TEXT NOT NULL, ts TEXT NOT NULL);
"""
TABLES = ("s30_packs", "s30_challenges")


class NotFeasible(InvalidState):
    """409. The rule does not allow it, and the message says why."""


def ensure(db: Database) -> None:
    if db.one("SELECT 1 FROM sqlite_master WHERE name = 's30_challenges'"):
        return
    events.ensure(db, LOG)
    with db.lock:
        db.conn.executescript(SCHEMA)
        protect(db.conn, TABLES)


class Board:
    def __init__(self, db: Database, read: Callable[[], Inputs] = read_all):
        ensure(db)
        self.db, self.read = db, read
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
            raise RoleViolation(f"role {who.role} may not open the board office")

    @classmethod
    def need(cls, who: Identity, what: str) -> None:
        cls.come_in(who)
        if who.role not in CAN[what]:
            raise RoleViolation(f"role {who.role} may not do this; it needs {' or '.join(CAN[what])}")

    def _once(self, who: Identity, key: str, about: str, type_: str, state: str, payload: dict[str, Any], act: Callable[[], Any] | None = None) -> bool:
        """Do it and log it, unless the same request was here before. Returns True for a repeat."""
        if str(key).startswith(OWN_KEYS):
            raise InvalidRequest(f"action_key must not start with {OWN_KEYS[0]}")
        same = {"tenant": GROUP, "action_key": key, "case_id": about, "actor": who.user_id, "type_": type_, "payload": payload, "log": LOG}
        with self.db.tx():
            if events.replay_or_none(self.db, **same):
                return True
            if act:
                act()
            events.append(self.db, ts=self.tick(), state=state, **same)
        return False

    def history(self, about: str) -> list[dict[str, Any]]:
        return events.history(self.db, GROUP, about, LOG)

    def _used(self, key: str, about: str) -> dict[str, Any] | None:
        """An earlier event with this key about this subject. For requests where the caller does not know the new number yet."""
        return next((e for e in self.history(about) if e["action_key"] == key), None)

    # Our own records ----------------------------------------------------------------------------------------------

    def set_up(self) -> None:
        """Three savings with an invoice each, and the evidence for our own base figures."""
        scenario.store_group(self.db, paths.CONFIG / "group.json", self.now())
        if self.db.one("SELECT 1 FROM benefits WHERE benefit_id = 'BEN-300001'"):
            return
        c = config()
        with self.db.tx():
            self._evidence("EV-300001", "Base figures and internal charges of four divisions", 4, 4, "divisions", "Assumptions by the author. No company was looked at.", "config/stage30.json", "unverified")
            self._evidence("EV-300002", "Exported totals of Stages 21 and 27 added to the base figures", 1, 1, "sum", "One year, and a full year of benefit from day one.", "exports/stage-30/headlines.json", "projected")
            for s in c["savings"]:
                self._evidence(s["evidence_id"], f"Invoice {s['document']} read by finance", s["amount_minor"], 1, "US cents", "A made-up invoice. Nobody received or paid this money.", "config/stage30.json", "measured")
                ledger.add_benefit(self.db, benefit_id=s["benefit_id"], owner=s["owner"], initiative_id=f"INI-{s['benefit_id'][4:]}", type_="cost_avoided", process=s["process"],
                                   metric=s["metric"], population=s["division"], period="FY2027")
                ledger.add_entry(self.db, {"entry_id": s["entry_id"], "benefit_id": s["benefit_id"], "owner": s["owner"], "period": "FY2027", "amount_minor": s["amount_minor"], "currency": "USD",
                                           "unit": "US cents a year", "cost_category": "cost avoided", "kind": "observation", "evidence_id": s["evidence_id"], "status": "measured", "scenario_id": scenario.GROUP_ID})

    def _evidence(self, ident: str, method: str, num: int, den: int, unit: str, limits: str, artifact: str, status: str) -> None:
        evidence.store(self.db, {
            **({"note": "assumption"} if status == "unverified" else {}), "evidence_id": ident, "stage": 30, "source": "python -m meridian demo --stage 30", "method": method, "numerator": num,
            "denominator": den, "unit": unit, "limitations": limits, "date": STARTS[:10], "permission": "public-safe", "artifact": artifact, "origin": "synthetic", "status": status,
            "data_version": config()["data_version"], "policy_version": config()["policy_version"], "code_version": revision.code_revision(), "model_version": None, "expires_at": ENDS})

    def savings(self) -> list[dict[str, Any]]:
        """The shared ledger decides what counts. An entry with withdrawn evidence stays, with its reason."""
        t = ledger.verified_total(self.db, scenario_id=scenario.GROUP_ID, type_="cost_avoided", now=self.now())
        why = {x["entry_id"]: x["reason"] for x in t["counted"] + t["left_out"]}
        return [{**s, "counted": why[s["entry_id"]] is None, "reason": why[s["entry_id"]]} for s in config()["savings"] if s["entry_id"] in why]

    # The dataset and the packs ------------------------------------------------------------------------------------

    def dataset(self, inputs: Inputs | None = None) -> dict[str, Any]:
        own = {e["evidence_id"]: e for e in evidence.all_records(self.db, "EV-30")}
        return dataset(inputs or self.read(), self.savings(), own, self.now(), self.crisis()["state"] == "open", [c["entry_id"] for c in self.challenges() if not c["answer"]])

    def shock(self, who: Identity, portfolio_ceiling_minor: int, vendor_price_change_bp: int) -> dict[str, Any]:
        """Both levers move in one variant of the shared scenario. The figures come from Stage 21, which worked it out under the same ID."""
        self.need(who, "shock")
        number(portfolio_ceiling_minor, 0, 10_000_000_000, "the ceiling in cents")
        if type(vendor_price_change_bp) is not int or not 0 <= vendor_price_change_bp <= 100_000:
            raise InvalidRequest("the price change must be a whole number of basis points from 0 to 100000")
        with self.db.tx():
            s = scenario.variant(self.db, scenario.GROUP_ID, {"portfolio_ceiling_minor": portfolio_ceiling_minor, "vendor_price_change_bp": vendor_price_change_bp}, self.now())
            d = self.dataset()
            if d["compare"] is None:
                raise NotFeasible(d["why_not"] + ". Nothing can be compared.")
            hit = next((x for x in d["compare"]["cases"] if x["scenario_id"] == s["scenario_id"]), None)
            if hit is None:
                raise NotFeasible("Stage 21 has not worked out this case, and this office never calculates it again. Ask the investment office.")
        return {"scenario_id": s["scenario_id"], "case": hit, "dataset_id": d["dataset_id"], "compare": d["compare"]}

    def recommend(self, who: Identity, action_key: str, reason: str) -> dict[str, Any]:
        self.need(who, "recommend")
        payload = {"reason": words(reason, "reason")}
        with self.db.tx() as c:
            if e := self._used(action_key, "PACK"):
                self._once(who, action_key, "PACK", "recommended", e["state"], payload)
                return {"version": (n := int(e["state"].split()[1])), "state": self.pack(n)["state"], "replayed": True}
            d = self.dataset()
            if d["compare"] is None:
                raise NotFeasible(d["why_not"] + ". Nothing can be recommended on it.")
            if bad := [h["id"] for h in d["headlines"].values() if h["id"] in ("H-02", "H-03", "H-04", "H-05", "H-06", "H-07", "H-08", "H-09") and h["state"] != "integrated"]:
                raise NotFeasible(f"{', '.join(bad)} cannot be shown as integrated, so there is no recommendation on it.")
            if any(not x["answer"] for x in self.challenges()):
                raise InvalidState("A challenge is waiting for the CFO. Recommend after the answer.")
            packs = self.packs()
            if packs and packs[-1]["dataset_id"] == d["dataset_id"] and packs[-1]["state"] in ("waiting", "approved"):
                raise InvalidState(f"Version {packs[-1]['version']} already says this.")
            version = len(packs) + 1
            body = {**d, "recommendation": recommendation(d), "dissent": dissent(d), "reason": payload["reason"], "owner": "Chief AI Officer (simulated)", "review_date": "2027-04-07"}

            def act() -> None:
                c.execute("INSERT INTO s30_packs VALUES (?,?,?,?,?)", (version, d["dataset_id"], canonical(body), who.user_id, self.now()))
            self._once(who, action_key, "PACK", "recommended", f"version {version}", payload, act)
        return {"version": version, "state": "waiting", "replayed": False}

    def packs(self) -> list[dict[str, Any]]:
        done = {e["payload"]["version"]: e for e in self.history("PACK") if e["type"] == "decided"}
        rows = self.db.rows("SELECT * FROM s30_packs ORDER BY version")
        return [{**json.loads(r["body"]), "version": r["version"], "actor": r["actor"], "ts": r["ts"], "decision": done.get(r["version"]),
                 "state": done[r["version"]]["state"] if r["version"] in done else "replaced" if r["version"] < len(rows) else "waiting"} for r in rows]

    def pack(self, version: int) -> dict[str, Any]:
        hit = next((p for p in self.packs() if p["version"] == version), None)
        if hit is None:
            raise NotFound(f"There is no version {version}.")
        return {**hit, "why_not_current": self.why_not_current(hit)}

    def why_not_current(self, p: dict[str, Any], d: dict[str, Any] | None = None) -> str | None:
        """Read again at every step, so that a withdrawn invoice or a changed file stops every worker."""
        if p["dataset_id"] == (d or self.dataset())["dataset_id"]:
            return None
        return "The records behind it changed after it was written."

    def decide(self, who: Identity, action_key: str, version: int, outcome: str, reason: str) -> dict[str, Any]:
        """The version is part of the request: nobody approves a page that they did not see."""
        self.need(who, "decide")
        if outcome not in ("approved", "declined"):
            raise InvalidRequest("outcome must be approved or declined")
        payload = {"version": version, "outcome": outcome, "reason": words(reason, "reason")}

        def act() -> None:
            p, last = self.pack(version), self.db.count("s30_packs")
            require_independent(who, p["actor"])
            if version != last:
                raise InvalidState(f"You looked at version {version}, and version {last} is the latest.")
            if p["state"] != "waiting":
                raise InvalidState(f"This version is already {p['state']}.")
            if outcome == "approved" and p["why_not_current"]:
                raise InvalidState(p["why_not_current"] + " Ask for a new version.")
            if outcome == "approved" and any(not x["answer"] for x in self.challenges()):
                raise InvalidState("A challenge is waiting for the CFO. Approve after the answer.")
        again = self._once(who, action_key, "PACK", "decided", outcome, payload, act)
        return {"version": version, "state": self.pack(version)["state"], "replayed": again}

    # A challenge to a saving --------------------------------------------------------------------------------------

    def challenge(self, who: Identity, action_key: str, entry_id: str, reason: str) -> dict[str, Any]:
        self.need(who, "challenge")
        payload = {"entry_id": entry_id, "reason": words(reason, "reason")}
        if not isinstance(entry_id, str) or not re.fullmatch(r"FIN-\d{6}", entry_id):
            raise InvalidRequest("entry_id must look like FIN-300001")
        with self.db.tx() as c:
            if e := self._used(action_key, entry_id):
                self._once(who, action_key, entry_id, "challenged", e["state"], payload)
                return {"challenge_id": e["state"], "state": next("answered" if x["answer"] else "waiting" for x in self.challenges() if x["challenge_id"] == e["state"]), "replayed": True}
            mine = {s["entry_id"]: s for s in self.savings()}
            if entry_id not in mine:
                if self.db.one("SELECT 1 FROM financial_entries WHERE entry_id = ?", (entry_id,)):
                    raise NotFeasible(f"{entry_id} belongs to Stage {entry_id[4:6]}. Challenge it there.")
                raise NotFound(f"There is no entry {entry_id}.")
            if not mine[entry_id]["counted"]:
                raise InvalidState(f"{entry_id} does not count any more: {mine[entry_id]['reason']}.")
            if any(x["entry_id"] == entry_id and not x["answer"] for x in self.challenges()):
                raise InvalidState(f"{entry_id} is already challenged.")
            ident = f"CHL-{300001 + self.db.count('s30_challenges')}"
            self._once(who, action_key, entry_id, "challenged", ident, payload,
                       lambda: c.execute("INSERT INTO s30_challenges VALUES (?,?,?,?,?)", (ident, entry_id, payload["reason"], who.user_id, self.now())))
        return {"challenge_id": ident, "state": "waiting", "replayed": False}

    def challenges(self) -> list[dict[str, Any]]:
        answers = {e["payload"]["challenge_id"]: e for e in self.db_events("answered")}
        return [{**dict(r), "answer": answers.get(r["challenge_id"])} for r in self.db.rows("SELECT * FROM s30_challenges ORDER BY challenge_id")]

    def db_events(self, type_: str) -> list[dict[str, Any]]:
        return [events.as_dict(r) for r in self.db.rows(f"SELECT * FROM {LOG} WHERE tenant = ? AND type = ? ORDER BY event_id", (GROUP, type_))]

    def answer(self, who: Identity, action_key: str, challenge_id: str, outcome: str, message: str) -> dict[str, Any]:
        """Withdrawing keeps the invoice and its evidence, marks it, and changes every total that used it."""
        self.need(who, "answer")
        if outcome not in ("withdrawn", "stands"):
            raise InvalidRequest("outcome must be withdrawn or stands")
        hit = next((x for x in self.challenges() if x["challenge_id"] == challenge_id), None)
        if hit is None:
            raise NotFound(f"There is no challenge {challenge_id}.")
        payload = {"challenge_id": challenge_id, "outcome": outcome, "message": words(message, "message")}

        def act() -> None:
            x = next(c for c in self.challenges() if c["challenge_id"] == challenge_id)
            require_independent(who, x["actor"])
            if x["answer"]:
                raise InvalidState("This challenge already has an answer.")
            about = one(self.savings(), entry_id=x["entry_id"])
            if outcome == "stands" and about["invoice_period"] != "FY2027":
                raise NotFeasible(f"The invoice is for {about['invoice_period']}, so it cannot stand as a saving of FY2027.")
            if outcome == "withdrawn":
                evidence.withdraw(self.db, about["evidence_id"], payload["message"].rstrip("."))
        again = self._once(who, action_key, hit["entry_id"], "answered", outcome, payload, act)
        return {"challenge_id": challenge_id, "state": outcome, "verified_minor": sum(s["amount_minor"] for s in self.savings() if s["counted"]), "replayed": again}

    # A crisis, and then the integration ---------------------------------------------------------------------------

    def crisis(self) -> dict[str, Any]:
        """The latest one. Earlier ones stay in the log."""
        log = self.history("CRISIS")
        last = max((n for n, e in enumerate(log) if e["type"] == "opened"), default=0)
        number_, log = sum(e["type"] == "opened" for e in log), log[last:]
        opened = next((e for e in log if e["type"] == "opened"), None)
        closed = next((e for e in log if e["type"] == "closed"), None)
        return {"state": "closed" if closed else "open" if opened else "none", "opened": opened, "closed": closed, "number": number_, "deputy": config()["crisis"]["deputy"], "what": config()["crisis"]["what"],
                "messages": [{"ts": e["ts"], "by": e["actor"], **e["payload"]} for e in log if e["type"] == "message"]}

    def open_crisis(self, who: Identity, action_key: str, what: str) -> dict[str, Any]:
        self.need(who, "crisis")
        payload = {"what": words(what, "what"), "facts": crisis_facts(self.read())}
        if e := self._used(action_key, "CRISIS"):
            payload["facts"] = e["payload"].get("facts", [])

        def act() -> None:
            if self.crisis()["state"] == "open":
                raise InvalidState("The crisis is already open.")
        again = self._once(who, action_key, "CRISIS", "opened", "open", payload, act)
        return {"state": "open", "facts": payload["facts"], "replayed": again}

    def message(self, who: Identity, action_key: str, audience: str, known: str, unknown: str, next_at: str) -> dict[str, Any]:
        """A first-day message says what is known, what is not known, and when the next one comes."""
        self.need(who, "crisis")
        if audience not in AUDIENCES:
            raise InvalidRequest(f"audience must be one of {', '.join(AUDIENCES)}")
        if not isinstance(next_at, str) or not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])T([01]\d|2[0-3]):[0-5]\d(:00Z)?", next_at):
            raise InvalidRequest("next_at must be a time like 2027-01-07T17:00")
        day(next_at[:10], "next_at")
        payload = {"audience": audience, "known": words(known, "known"), "unknown": words(unknown, "unknown"), "next_at": next_at[:16] + ":00Z"}

        def act() -> None:
            if self.crisis()["state"] != "open":
                raise InvalidState("There is no open crisis.")
            if payload["next_at"] <= self.now():
                raise InvalidRequest("the next message must be in the future")
        return {"audience": audience, "state": "written", "replayed": self._once(who, action_key, "CRISIS", "message", "open", payload, act)}

    def close_crisis(self, who: Identity, action_key: str, reason: str) -> dict[str, Any]:
        self.need(who, "crisis")

        def act() -> None:
            c = self.crisis()
            if c["state"] != "open":
                raise InvalidState("There is no open crisis.")
            if missing := [a for a in AUDIENCES if a not in {m["audience"] for m in c["messages"]}]:
                raise NotFeasible(f"Nobody has told {' and '.join(missing)} yet.")
        return {"state": "closed", "replayed": self._once(who, action_key, "CRISIS", "closed", "closed", {"reason": words(reason, "reason")}, act)}

    def integration(self) -> dict[str, Any]:
        log = self.history("INTEGRATION")
        said = {e["payload"]["question"]: e["payload"] for e in log if e["type"] == "confirmed"}
        answered = {k: v["answer"] for k, v in said.items() if v["result"] == "yes"}
        started = next((e for e in log if e["type"] == "started"), None)
        return {"answered": answered, "no": {k: v["answer"] for k, v in said.items() if v["result"] == "no"}, "started": started, "paused": bool(started) and self.crisis()["state"] == "open",
                "waiting_for": (["the crisis to be closed"] if self.crisis()["state"] == "open" else []) + [o["text"] for o in config()["acquisition"]["open"] if o["id"] not in answered]}

    def confirm(self, who: Identity, action_key: str, question: str, result: str, answer: str) -> dict[str, Any]:
        """The CFO records whether the condition is met. A no is kept, and the question stays open."""
        self.need(who, "confirm")
        if question not in [o["id"] for o in config()["acquisition"]["open"]]:
            raise InvalidRequest("question must be rights, price or people")
        if result not in ("yes", "no"):
            raise InvalidRequest("result must be yes or no")
        payload = {"question": question, "result": result, "answer": words(answer, "answer")}

        def act() -> None:
            if question in self.integration()["answered"]:
                raise InvalidState("This question already has an answer.")
        return {"question": question, "state": "answered" if result == "yes" else "still open", "replayed": self._once(who, action_key, "INTEGRATION", "confirmed", "waiting", payload, act)}

    def start_integration(self, who: Identity, action_key: str, reason: str) -> dict[str, Any]:
        self.need(who, "integrate")

        def act() -> None:
            i = self.integration()
            if i["started"]:
                raise InvalidState("The integration has already started.")
            if i["waiting_for"]:
                raise NotFeasible(f"No integration work yet. It waits for: {'; '.join(i['waiting_for'])}.")
        return {"state": "started", "replayed": self._once(who, action_key, "INTEGRATION", "started", "started", {"reason": words(reason, "reason")}, act)}

    # Retirement and automation ------------------------------------------------------------------------------------

    def retire(self, who: Identity, action_key: str, asset_id: str, owner: str, until: str, reason: str, moves_to: str = "") -> dict[str, Any]:
        """Plan the retirement of a system or a model. One person owns the transition, by name of role, and there is a last day."""
        self.need(who, "retire")
        if not isinstance(asset_id, str) or not re.fullmatch(r"AST-\d{6}", asset_id):
            raise InvalidRequest("asset_id must look like AST-220002")
        until = day(until, "until")
        payload = {"asset_id": asset_id, "owner": words(owner, "owner", 80), "until": until, "reason": words(reason, "reason"), "moves_to": words(moves_to, "moves_to") if moves_to else None}
        if any(sep in payload["owner"].casefold() for sep in (",", ";", "/", "&", "+", "|", " and ", " or ")):
            raise InvalidRequest("exactly one transition owner is needed")
        if payload["moves_to"] and payload["moves_to"].casefold().strip(" .-") in ("", "nowhere", "nobody", "none", "no one", "n/a", "unknown", "not known"):
            raise InvalidRequest("moves_to must name a place for the work")

        def act() -> None:
            if until <= self.now()[:10]:
                raise InvalidRequest("the last day must be in the future")
            if any(r["asset_id"] == asset_id for r in self.retirements()):
                raise InvalidState(f"The retirement of {asset_id} is already planned.")
            try:
                problem = retirement_problem(self.read(), asset_id, payload["moves_to"])
            except Unavailable as exc:
                raise NotFound(str(exc)) from None
            if problem:
                raise NotFeasible(problem)
        return {"asset_id": asset_id, "state": "planned", "replayed": self._once(who, action_key, asset_id, "retirement", "planned", payload, act)}

    def retirements(self) -> list[dict[str, Any]]:
        return [{"ts": e["ts"], "by": e["actor"], **e["payload"]} for e in self.db_events("retirement")]

    def strategy(self) -> dict[str, Any]:
        inputs = self.read()
        try:
            auto = full_automation(inputs)
        except (Unavailable, *SHAPE) as exc:
            auto = {"question": "May the refund agent work without a person?", "answer": "no", "reasons": [{"stage": 24, "evidence_ids": [], "blocks": True, "text": f"The evidence is unavailable: {exc}"}],
                    "instead": "A person approves every refund.", "to_reopen": []}
        return {"automation": auto, "acquisition": acquisition(inputs), "crisis": self.crisis(), "integration": self.integration(), "retirements": self.retirements(), "facts": crisis_facts(inputs)}


__all__ = ["BOTH", "Board", "InvalidRequest", "InvalidState", "NotFeasible", "NotFound", "asset", "ensure", "make_id", "records"]
