"""The planner: every rule that changes something. The pages and the API only call it.

Each write runs in one database transaction, with its checks inside. So nothing can change between check and write.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from meridian.core import decisions, events, evidence, ledger, revision, scenario
from meridian.core.approvals import Identity, SeparationViolation, require_role, require_tenant
from meridian.core.clock import START, iso, parse
from meridian.core.db import Database
from meridian.core.ids import canonical, make_id, payload_hash
from meridian.stages import s25_acquisition, s25_cover, s25_org, s25_rights, s25_sensitivity
from meridian.stages.s25_budget import costs, roster
from meridian.stages.s25_capacity import work_out
from meridian.stages.s25_config import (
    PROJECTED,
    InvalidRequest,
    NotAllowedNow,
    NotFound,
    check_inputs,
    config,
    defaults,
    role_name,
    services,
)
from meridian.stages.s25_decisions import EXPIRY, IDS, REVIEW, bodies, both, usd

LOG = "workforce_events"
STAFF = ("director", "cfo", "cto", "hr", "operations", "integration")
UPSTREAM = {"allocation_minor": 21, "vendor_minor": 27}
CASES = {
    "freeze": {"freeze_from": 2},
    "freeze_taught": {"freeze_from": 2, "reskill": 2},
    "two_leave": {"two_departures": 1},
    "two_leave_in_a_freeze": {"freeze_from": 2, "two_departures": 1},
}
# Changing one of these would raise the ceiling, lower the cost of a seat or switch off a safety margin.
FIXED = ("reserve_bp", "loaded_comp_minor", "training_minor", "standby_pct")
CALM = {"freeze_from": 0, "two_departures": 0, "reskill": 0}
DATE = r"\d{4}-\d{2}-\d{2}(?!\d)"
CONTACT = re.compile(rf"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|(?<![\d-])(?!{DATE})\+?\(?\d[\d ().-]{{6,}}\d")


def clean(reason: Any) -> str:
    """A reason stays on record for good, so contact details are taken out before it is stored."""
    if not isinstance(reason, str) or not 5 <= len(reason.strip()) <= 500:
        raise InvalidRequest("give a reason of 5 to 500 characters")
    return without_contacts(reason.strip())


def without_contacts(text: str) -> str:
    return CONTACT.sub("[removed]", text)


class Planner:
    def __init__(self, db: Database, start: str | None = None):
        self.db, self.start, self.tenant = db, parse(start) if start else START, config()["tenant"]

    # Reading ----------------------------------------------------------------------------------------------------

    def now(self) -> str:
        """The simulated clock moves one minute with each recorded step."""
        return iso(self.start + timedelta(minutes=self.db.count(LOG)))

    def base_id(self) -> str:
        row = self.db.one(
            "SELECT scenario_id FROM scenarios WHERE parent_id = ? AND division = ? ORDER BY rowid LIMIT 1",
            (scenario.GROUP_ID, config()["division"]),
        )
        if row is None:
            raise NotFound("there is no plan yet: run `python -m meridian demo` first")
        return row["scenario_id"]

    def scenario(self, scenario_id: str | None = None) -> dict[str, Any]:
        try:
            s = scenario.get(self.db, scenario_id or (self.active() or {}).get("scenario_id") or self.base_id())
        except scenario.ScenarioError as exc:
            raise NotFound(str(exc)[:60]) from exc
        if s["division"] != config()["division"]:
            raise NotFound("that scenario belongs to another division")
        return s

    def active(self) -> dict[str, Any] | None:
        row = self.db.one("SELECT * FROM workforce_plans ORDER BY version DESC LIMIT 1")
        return {**dict(row), "evidence_ids": json.loads(row["evidence_ids"])} if row else None

    def cover(self) -> s25_cover.Names:
        out = dict.fromkeys((s["service_id"] for s in services()), (None, None))
        for r in self.db.rows("SELECT service_id, owner, backup FROM service_cover ORDER BY entry"):
            out[r["service_id"]] = (r["owner"], r["backup"])
        return out

    def upstream(self) -> dict[str, int]:
        return {r["name"]: r["value"] for r in self.db.rows("SELECT name, value FROM upstream_figures ORDER BY entry")}

    def ready(self, service_id: str, seat: str | None) -> bool:
        """The latest exercise was a pass, and the same owner and backup have been in place since."""
        row = self.db.one(
            "SELECT passed, cover_entry FROM succession_exercises WHERE service_id = ? AND seat = ? "
            "ORDER BY entry DESC LIMIT 1",
            (service_id, seat),
        )
        if not row or not row["passed"]:
            return False
        since = self.db.rows(
            "SELECT DISTINCT owner, backup FROM service_cover WHERE service_id = ? AND entry >= ?",
            (service_id, row["cover_entry"]),
        )
        return len(list(since)) == 1

    def _cover_entry(self, service_id: str) -> int:
        return self.db.one("SELECT MAX(entry) AS n FROM service_cover WHERE service_id = ?", (service_id,))["n"]

    def critical_services(self, scenario_id: str | None = None) -> list[dict[str, Any]]:
        rows = roster(self.scenario(scenario_id)["assumptions"])
        names, bad = self.cover(), s25_cover.problems(self.cover(), s25_cover.steady_seats(rows))
        return [
            {
                "service_id": s["service_id"],
                "name": s["name"],
                "skills": s["skills"],
                "hotel_stage": s["hotel_stage"],
                "owner": names[s["service_id"]][0],
                "backup": names[s["service_id"]][1],
                "backup_state": "ready"
                if self.ready(s["service_id"], names[s["service_id"]][1])
                else "named"
                if names[s["service_id"]][1]
                else "missing",
                "problems": bad[s["service_id"]],
            }
            for s in services()
        ]

    def input_hash(self, assumptions: dict[str, int]) -> str:
        return payload_hash(
            {"config": config(), "assumptions": assumptions, "cover": self.cover(), "upstream": self.upstream()}
        )

    def stale(self) -> list[str]:
        """Why the active plan is out of date. An empty list means it is current."""
        a, now = self.active(), self.now()
        if a is None:
            return ["no plan has been adopted"]
        out = []
        if self.input_hash(scenario.get(self.db, a["scenario_id"])["assumptions"]) != a["input_hash"]:
            out.append("an input changed after the plan was adopted")
        old = [i for i in a["evidence_ids"] if not evidence.is_current(evidence.get(self.db, i), now)]
        if old:
            out.append(f"evidence is no longer current: {', '.join(old)}")
        return out

    def result(self, scenario_id: str | None = None) -> dict[str, Any]:
        s, a = self.scenario(scenario_id), self.active()
        x = s["assumptions"]
        return {
            "scenario_id": s["scenario_id"],
            "parent_id": s["parent_id"],
            "inputs": x,
            "active": bool(a and a["scenario_id"] == s["scenario_id"]),
            "plan_id": a["plan_id"] if a and a["scenario_id"] == s["scenario_id"] else None,
            "costs": costs(x),
            "plan": work_out(x),
            "label": PROJECTED,
        }

    def decision(self, decision_id: str) -> dict[str, Any]:
        try:
            d = decisions.latest(self.db, decision_id)
        except decisions.DecisionError as exc:
            raise NotFound("there is no such decision") from exc
        if decision_id not in IDS:
            raise NotFound("there is no such decision")
        old = [i for i in d["evidence_ids"] if not evidence.is_current(evidence.get(self.db, i), self.now())]
        return {
            **d,
            "stale_evidence": old,
            "needs_review": bool(old or self.stale()),
            "rights": s25_rights.at(self.db, decision_id, self.now()),
        }

    # Writing ----------------------------------------------------------------------------------------------------

    def _once(
        self,
        who: Identity,
        key: str,
        subject: str,
        kind: str,
        request: dict[str, Any],
        work: Callable[[str], dict[str, Any]],
    ) -> dict[str, Any]:
        """The same key and content gets the first answer back. A refusal is not stored, so it can be tried again."""
        require_tenant(who, self.tenant)
        # The event log keeps the request for good, so contact details come out here as well.
        request = {
            k: without_contacts(v) if k in ("reason", "source") and isinstance(v, str) else v
            for k, v in request.items()
        }
        with self.db.tx() as c:
            same = {
                "tenant": self.tenant,
                "action_key": key,
                "case_id": subject,
                "actor": who.user_id,
                "type_": kind,
                "payload": request,
                "log": LOG,
            }
            try:
                old = events.replay_or_none(self.db, **same)
            except ValueError as exc:
                raise InvalidRequest(str(exc)) from exc
            if old:
                body = c.execute(
                    "SELECT body FROM workforce_answers WHERE event_id = ?", (old.event["event_id"],)
                ).fetchone()
                return {**json.loads(body["body"]), "replayed": True}
            ts = self.now()
            answer = work(ts)
            event = events.append(self.db, **same, ts=ts, state=answer["state"]).event
            c.execute("INSERT INTO workforce_answers VALUES (?, ?)", (event["event_id"], canonical(answer)))
        return {**answer, "replayed": False}

    def seed(self, upstream: dict[str, int], source: str) -> None:
        """The stage baseline, first owners, rights and exercises. Running it twice changes nothing."""
        parent = scenario.get(self.db, scenario.GROUP_ID)
        x, ts = check_inputs({**defaults(), **upstream}), iso(self.start)
        with self.db.tx() as c:
            if c.execute("SELECT 1 FROM decision_rights LIMIT 1").fetchone():
                return
            digest = payload_hash(
                {"parent": parent["scenario_id"], "division": config()["division"], "assumptions": x}
            )[:8]
            scenario.store(
                self.db,
                {
                    **{k: parent[k] for k in scenario.LOCKED},
                    "scenario_id": f"SCN-FY27-V{digest.upper()}",
                    "parent_id": parent["scenario_id"],
                    "division": config()["division"],
                    "assumptions": x,
                },
                ts,
            )
            c.executemany(
                "INSERT INTO upstream_figures (name, value, source, ts) VALUES (?,?,?,?)",
                [(k, x[k], source, ts) for k in UPSTREAM],
            )
            c.executemany(
                "INSERT INTO service_cover (service_id, owner, backup, named_by, ts) VALUES (?,?,?,'seed',?)",
                [(k, o, b, ts) for k, (o, b) in s25_cover.first_names().items()],
            )
            c.executemany(
                "INSERT INTO succession_exercises (service_id, seat, passed, recorded_by, ts, cover_entry) "
                "VALUES (?,?,1,'seed',?,?)",
                [(s, seat, ts, self._cover_entry(s)) for s, seat in config()["exercises_passed"]["records"]],
            )
            for d, holders in config()["rights"].items():
                s25_rights.grant(
                    self.db,
                    d,
                    dict(zip(s25_rights.RIGHTS, holders, strict=True)),
                    "2027-01-01T00:00:00Z",
                    "Set when the plan was opened",
                    "seed",
                    ts,
                )

    def what_if(self, who: Identity, changes: Any, parent_id: str | None = None) -> dict[str, Any]:
        """A variant is a question, not a change: the active plan and its evidence stay as they are."""
        require_tenant(who, self.tenant)
        require_role(who, *STAFF)
        if not isinstance(changes, dict) or not changes:
            raise InvalidRequest("send at least one changed input")
        parent = self.scenario(parent_id or self.base_id())
        # A question starts from today's funding limit and vendor cost, unless it asks about those.
        changes = {**self.upstream(), **check_inputs(changes)}
        s = scenario.variant(self.db, parent["scenario_id"], changes, self.now())
        return self.result(s["scenario_id"])

    def _invalidate(self, force: bool = False) -> list[str]:
        """Evidence made from other inputs stops being current. Only Stage 25's own records are touched."""
        a = self.active()
        if a is None:
            return []
        new = self.input_hash(scenario.get(self.db, a["scenario_id"])["assumptions"])
        if new == a["input_hash"] and not force:
            return []
        name = self._data_version(new) + (".exercise-failed" if force else "")
        return evidence.version_changed(self.db, "data_version", name, "EV-25")

    @staticmethod
    def _data_version(input_hash: str) -> str:
        return f"{config()['data_version']}+{input_hash[:12]}"

    def name_cover(self, who: Identity, key: str, service_id: str, owner: str, backup: str) -> dict[str, Any]:
        def work(ts: str) -> dict[str, Any]:
            require_role(who, "operations")
            if service_id not in self.cover():
                raise NotFound("there is no such service")
            if not all(isinstance(s, str) and re.fullmatch(r"POS-\d{2}", s) for s in (owner, backup)):
                raise InvalidRequest("give the owner and the backup as seat IDs, such as POS-04")
            with self.db.tx() as c:
                c.execute(
                    "INSERT INTO service_cover (service_id, owner, backup, named_by, ts) VALUES (?,?,?,?,?)",
                    (service_id, owner, backup, who.user_id, ts),
                )
                bad = next(s for s in self.critical_services() if s["service_id"] == service_id)["problems"]
                if bad:
                    raise NotAllowedNow(f"{service_id}: {'; '.join(bad)}")
                hit = self._invalidate()
            return {
                "state": "cover_named",
                "service_id": service_id,
                "owner": owner,
                "backup": backup,
                "backup_state": "ready" if self.ready(service_id, backup) else "named",
                "evidence_invalidated": hit,
            }

        return self._once(who, key, service_id, "cover_named", {"owner": owner, "backup": backup}, work)

    def cover_after_departures(
        self, who: Identity, key: str, names: dict[str, list[str]], scenario_id: str
    ) -> dict[str, Any]:
        """Replace several owners and backups at once, checked against the scenario in which people leave."""

        def work(ts: str) -> dict[str, Any]:
            require_role(who, "operations")
            if (
                not isinstance(names, dict)
                or not names
                or set(names) - set(self.cover())
                or not all(
                    isinstance(v, list) and len(v) == 2 and all(isinstance(s, str) for s in v) for v in names.values()
                )
            ):
                raise InvalidRequest("send an owner and a backup for each service")
            with self.db.tx() as c:
                c.executemany(
                    "INSERT INTO service_cover (service_id, owner, backup, named_by, ts) VALUES (?,?,?,?,?)",
                    [(k, *v, who.user_id, ts) for k, v in names.items()],
                )
                bad = {s["service_id"]: s["problems"] for s in self.critical_services(scenario_id) if s["problems"]}
                if bad:
                    raise NotAllowedNow("; ".join(f"{k}: {', '.join(v)}" for k, v in bad.items()))
                hit = self._invalidate()
            return {"state": "cover_named", "services": sorted(names), "evidence_invalidated": hit}

        return self._once(who, key, "SERVICES", "cover_renamed", {"names": names, "scenario_id": scenario_id}, work)

    def record_exercise(self, who: Identity, key: str, service_id: str, seat: str, passed: bool) -> dict[str, Any]:
        def work(ts: str) -> dict[str, Any]:
            require_role(who, "operations")
            if type(passed) is not bool:
                raise InvalidRequest("passed must be true or false")
            if service_id not in self.cover():
                raise NotFound("there is no such service")
            if not isinstance(seat, str):
                raise InvalidRequest("give the seat as an ID, such as POS-04")
            if seat != self.cover()[service_id][1]:
                raise NotAllowedNow("only the named backup takes the succession exercise")
            was_ready = self.ready(service_id, seat)
            with self.db.tx() as c:
                c.execute(
                    "INSERT INTO succession_exercises (service_id, seat, passed, recorded_by, ts, cover_entry) "
                    "VALUES (?,?,?,?,?,?)",
                    (service_id, seat, int(passed), who.user_id, ts, self._cover_entry(service_id)),
                )
                # Evidence counts the ready backups. Losing one matters to the approver, and gaining one does not.
                hit = self._invalidate(force=was_ready and not passed)
            state = "ready" if passed else "named"
            return {"state": state, "service_id": service_id, "seat": seat, "evidence_invalidated": hit}

        return self._once(who, key, service_id, "exercise_recorded", {"seat": seat, "passed": passed}, work)

    def new_figure(self, who: Identity, key: str, name: str, value: int, source: str) -> dict[str, Any]:
        """A new funding limit or vendor cost arrives. The active plan stays, but its evidence is no longer current."""

        def work(ts: str) -> dict[str, Any]:
            require_role(who, "cfo")
            if not isinstance(name, str) or name not in UPSTREAM:
                raise InvalidRequest("only the allocation and the vendor cost come from other stages")
            check_inputs({name: value})
            with self.db.tx() as c:
                c.execute(
                    "INSERT INTO upstream_figures (name, value, source, ts) VALUES (?,?,?,?)",
                    (name, value, clean(source), ts),
                )
                hit = self._invalidate()
            return {"state": "figure_received", "name": name, "value": value, "evidence_invalidated": hit}

        return self._once(
            who, key, "UPSTREAM", "figure_received", {"name": name, "value": value, "source": source}, work
        )

    def adopt(self, who: Identity, key: str, scenario_id: str, cover_agreed: bool = False) -> dict[str, Any]:
        """Make a scenario the plan. This is a recommendation: each decision still waits for its approver."""

        def work(ts: str) -> dict[str, Any]:
            require_role(who, "director")
            if type(cover_agreed) is not bool:
                raise InvalidRequest("cover_agreed must be true or false")
            r, x = self.result(scenario_id), self.scenario(scenario_id)["assumptions"]
            for k, v in self.upstream().items():
                if x[k] != v:
                    raise NotAllowedNow(f"{config()['inputs'][k]['name']} is {usd(v)} now, not {usd(x[k])}")
            for k in FIXED:
                if x[k] != config()["inputs"][k]["value"]:
                    raise NotAllowedNow(f"{config()['inputs'][k]['name']} can change in a what-if, not in the plan")
            if self.open_appeals():
                raise NotAllowedNow(f"an appeal is open on {', '.join(self.open_appeals())}. It must be heard first")
            plan = r["plan"]
            # A freeze can end, so the plan must also fit with every funded seat filled.
            for c, what in ((r["costs"], "it costs"), (costs({**x, **CALM}), "without a freeze it costs")):
                if not c["fits"]:
                    raise NotAllowedNow(
                        f"{what} {both(c)}. The full year is {usd(-c['full_year']['left_minor'])} over the "
                        f"{usd(c['ceiling_minor'])} ceiling"
                    )
            bad = [
                f"{s['service_id']} {s['name']}: {', '.join(s['problems'])}"
                for s in self.critical_services(scenario_id)
                if s["problems"]
            ]
            if bad:
                raise NotAllowedNow("every critical service needs an owner and a different backup. " + "; ".join(bad))
            if plan["services_short"]:
                raise NotAllowedNow("there are too few people to keep the critical services running")
            if (plan["cover_needed"] or plan["standby"]) and not cover_agreed:
                raise NotAllowedNow(
                    "a critical test could run short of people. Agree outside help first, then adopt with cover_agreed"
                )
            return self._adopt(who, ts, scenario_id, x, cover_agreed)

        return self._once(
            who, key, "PLAN", "plan_adopted", {"scenario_id": scenario_id, "cover_agreed": cover_agreed}, work
        )

    def _adopt(self, who: Identity, ts: str, scenario_id: str, x: dict[str, int], cover_agreed: bool) -> dict[str, Any]:
        with self.db.tx() as c:
            version = self.db.count("workforce_plans") + 1
            digest = self.input_hash(x)
            # Even the same inputs get new evidence, so an old record is never brought back to life.
            hit = evidence.version_changed(self.db, "data_version", f"{self._data_version(digest)}.{version}", "EV-25")
            facts = self.facts(x)
            ids = self._store_evidence(facts, f"{self._data_version(digest)}.{version}", ts, scenario_id)
            plan_id = make_id("PLN", 250000 + version)
            c.execute(
                "INSERT INTO workforce_plans VALUES (?,?,?,?,?,?,?,?)",
                (
                    version,
                    plan_id,
                    scenario_id,
                    digest,
                    canonical(list(ids.values())),
                    int(cover_agreed),
                    who.user_id,
                    ts,
                ),
            )
            for d, body in bodies(facts, ids).items():
                r = s25_rights.at(self.db, d, ts)
                decisions.record(
                    self.db,
                    {
                        **body,
                        "decision_id": d,
                        "plan_id": plan_id,
                        "status": "proposed",
                        "expiry": EXPIRY,
                        "review_date": REVIEW,
                        "adopted_by": who.user_id,
                        "proposed_by": self._proposers(d, who.user_id, r["recommender"]),
                        "decided_by": None,
                        "decided_at": None,
                        "decision_reason": None,
                        **r["names"],
                    },
                )
            self._ledger(scenario_id, x, next(iter(ids.values())))
        return {
            "state": "plan_adopted",
            "plan_id": plan_id,
            "scenario_id": scenario_id,
            "evidence_ids": list(ids.values()),
            "evidence_invalidated": hit,
        }

    def open_appeals(self) -> list[str]:
        return [d["decision_id"] for d in decisions.all_latest(self.db, "DEC-25") if d["status"] == "appealed"]

    def _proposers(self, decision_id: str, adopter: str, recommender: str) -> list[str]:
        """Everybody who shaped the proposal. They stay out of deciding it, whatever rights they get later."""
        named = {
            self.db.one("SELECT named_by FROM service_cover WHERE entry = ?", (self._cover_entry(s),))["named_by"]
            for s in self.cover()
        }
        return sorted({adopter, recommender} | (named - {"seed"} if decision_id == "DEC-250003" else set()))

    def facts(self, x: dict[str, int]) -> dict[str, Any]:
        """Every plan the four decisions talk about, worked out from the same money, dates and rates."""
        calm = {**x, **CALM}
        cases = {
            "fund": calm,
            "forty": {**calm, "positions_funded": 40},
            "needed": {**calm, "positions_funded": s25_sensitivity.table(calm)["objectives"][0]["fewest_seats"]},
            **{k: {**calm, **v} for k, v in CASES.items()},
        }
        return {
            **{k: {"costs": costs(v), "plan": work_out(v), "inputs": v} for k, v in cases.items()},
            "acquisition": s25_acquisition.plan(calm),
            "organization": s25_org.compare(),
            "sensitivity": s25_sensitivity.table(calm),
            "services": self.critical_services(),
            "upstream": self.upstream(),
        }

    def _store_evidence(self, f: dict[str, Any], data_version: str, ts: str, scenario_id: str) -> dict[str, str]:
        year = "cents in a full year, against the ceiling"
        fund, forty, freeze = f["fund"], f["forty"], f["freeze"]
        rows = f["sensitivity"]["objectives"]
        limit = fund["costs"]["ceiling_minor"]
        safe = [o for o in freeze["plan"]["objectives"] if o["protected"]]
        hub = next(r for r in f["organization"] if (r["model"], r["seats"]) == ("hub", 39))
        facts = {
            "forty": (
                "cost of 40 positions",
                forty["costs"]["full_year"]["total_minor"],
                limit,
                year,
                "budget",
                f"This year's cost would be {usd(forty['costs']['this_year']['total_minor'])}. Pay and vendor figures "
                "are made up",
            ),
            "fund": (
                "cost of the recommended positions",
                fund["costs"]["full_year"]["total_minor"],
                limit,
                year,
                "budget",
                f"This year's cost is {usd(fund['costs']['this_year']['total_minor'])}, from assumed hiring dates",
            ),
            "freeze": (
                "objectives that move in a freeze at 12",
                len(freeze["plan"]["moved"]),
                len(freeze["plan"]["objectives"]),
                "objectives",
                "quarterly_plan",
                "The objectives are made up",
            ),
            "tests": (
                "critical tests kept in their quarter in a freeze",
                sum(o["quarter"] == o["planned_quarter"] for o in safe),
                len(safe),
                "critical tests",
                "quarterly_plan",
                "The second quarter has no QA time to spare",
            ),
            "sensitivity": (
                "cases in which a freeze leaves a critical test short of people",
                sum(bool(r["plans"]["Freeze at 12"]["cover_needed"]) for r in rows),
                len(rows),
                "cases",
                "sensitivity",
                "One input changed at a time. The cases were chosen, not sampled",
            ),
            "needed": (
                "seats that the listed objectives need, out of the seats recommended",
                f["needed"]["costs"]["full_year"]["seats"],
                fund["costs"]["full_year"]["seats"],
                "seats",
                "sensitivity",
                "The objectives and the hiring order are made up. Other cases need more seats, up to "
                f"{max(r['fewest_seats'] for r in rows)}",
            ),
            "cover": (
                "critical services with an owner and a different backup",
                sum(not s["problems"] for s in f["services"]),
                len(f["services"]),
                "services",
                "critical_services",
                f"{sum(s['backup_state'] == 'ready' for s in f['services'])} of the backups had passed a succession "
                "exercise. The rest are only named",
            ),
            "acquisition": (
                "cost of our plan and the acquired team",
                f["acquisition"]["with_our_plan"]["full_year_minor"],
                limit,
                year,
                "acquisition",
                f"This year's cost would be {usd(f['acquisition']['with_our_plan']['this_year_minor'])}, before "
                "integration. The purchase price is not included",
            ),
            "organization": (
                "services with a backup in the same unit, hub-and-spoke at 39",
                hub["services_with_a_backup_in_the_unit"],
                hub["services"],
                "services",
                "organization",
                "The other two models score the same, so this does not choose between them",
            ),
        }
        code = revision.code_revision()
        first, out = 250001 + len(evidence.all_records(self.db, "EV-25")), {}
        for n, (name, (method, num, den, unit, report, limits)) in enumerate(facts.items()):
            e = evidence.store(
                self.db,
                {
                    "evidence_id": make_id("EV", first + n),
                    "stage": 25,
                    "scenario_id": scenario_id,
                    "source": "python -m meridian demo",
                    "method": method,
                    "numerator": num,
                    "denominator": den,
                    "unit": unit,
                    "limitations": limits,
                    "date": ts[:10],
                    "permission": "public-safe",
                    "artifact": f"reports/stage-25/{report}.json",
                    "origin": "synthetic",
                    "status": "projected",
                    "data_version": data_version,
                    "policy_version": config()["policy_version"],
                    "code_version": code,
                    "model_version": None,
                    "expires_at": EXPIRY,
                },
            )
            out[name] = e["evidence_id"]
        return out

    def _ledger(self, scenario_id: str, x: dict[str, int], evidence_id: str) -> None:
        """This year's forecast cost lines, once per scenario. The avoided cost sits with the 40-seat variant."""
        if any(e["cost_category"] == "compensation" for e in ledger.entries(self.db, scenario_id)):
            return
        year, n = (
            costs(x)["this_year"],
            self.db.one("SELECT COUNT(*) AS n FROM financial_entries WHERE entry_id LIKE 'FIN-25%'")["n"],
        )
        common = {
            "period": "FY2027",
            "currency": "USD",
            "unit": "cents",
            "kind": "forecast",
            "evidence_id": evidence_id,
            "status": "projected",
        }
        for i, line in enumerate(("compensation", "training", "vendor")):
            ledger.add_entry(
                self.db,
                {
                    "entry_id": make_id("FIN", 250001 + n + i),
                    "benefit_id": None,
                    "owner": "Director of AI Engineering",
                    "amount_minor": year[f"{line}_minor"],
                    "cost_category": line,
                    "scenario_id": scenario_id,
                    **common,
                },
            )
        if self.db.one("SELECT 1 FROM benefits WHERE benefit_id = 'BEN-250001'"):
            return
        forty = {**x, **CALM, "positions_funded": 40}
        other = scenario.variant(self.db, self.base_id(), forty, self.now())
        ledger.add_benefit(
            self.db,
            benefit_id="BEN-250001",
            owner="Finance partner",
            initiative_id="INI-250001",
            type_="cost_avoided",
            process="hiring",
            metric="full-year cost of the 40th seat",
            population="Enterprise Technology",
            period="FY2027",
        )
        saved = (
            costs(forty)["full_year"]["total_minor"]
            - costs({**forty, "positions_funded": 39})["full_year"]["total_minor"]
        )
        ledger.add_entry(
            self.db,
            {
                "entry_id": make_id("FIN", 250004 + n),
                "benefit_id": "BEN-250001",
                "owner": "Finance partner",
                "amount_minor": saved,
                "cost_category": "cost avoided, full year",
                "scenario_id": other["scenario_id"],
                **common,
            },
        )

    # Decisions --------------------------------------------------------------------------------------------------

    def _next(self, d: dict[str, Any], **changes: Any) -> dict[str, Any]:
        keep = {
            k: v for k, v in d.items() if k not in ("version", "supersedes", "stale_evidence", "needs_review", "rights")
        }
        return decisions.record(self.db, {**keep, **changes})

    def decide(self, who: Identity, key: str, decision_id: str, outcome: str, reason: str) -> dict[str, Any]:
        """Approve or decline. The rights that count are those in force now, not those when the plan was written."""

        def work(ts: str) -> dict[str, Any]:
            if outcome not in ("approved", "declined"):
                raise InvalidRequest("a decision is approved or declined")
            d = self.decision(decision_id)
            holder = d["rights"]["approver"]
            if who.user_id in (d["rights"]["recommender"], *d["proposed_by"]):
                raise SeparationViolation("you recommended this, so somebody else must decide it")
            if who.user_id != holder:
                raise SeparationViolation(f"only the {role_name(holder)} may decide this today")
            if d["status"] != "proposed":
                raise NotAllowedNow(f"this decision is already {d['status'].replace('_', ' ')}")
            why = self.stale()
            if d["needs_review"]:
                raise NotAllowedNow(
                    "this decision needs review before anybody decides: "
                    + "; ".join(why or [f"evidence is no longer current: {', '.join(d['stale_evidence'])}"])
                )
            new = self._next(
                d,
                status=outcome,
                decided_by=who.user_id,
                decided_at=ts,
                decision_reason=clean(reason),
                **{k: v for k, v in d["rights"]["names"].items() if k != "recommender"},
            )
            return {"state": outcome, "decision_id": decision_id, "version": new["version"]}

        return self._once(who, key, decision_id, "decided", {"outcome": outcome, "reason": reason}, work)

    def appeal(self, who: Identity, key: str, decision_id: str, reason: str) -> dict[str, Any]:
        """Anybody in the division may appeal a decision, also when its evidence is out of date."""

        def work(ts: str) -> dict[str, Any]:
            d = self.decision(decision_id)
            if d["status"] not in ("approved", "declined"):
                raise NotAllowedNow("only a decision that was approved or declined can be appealed")
            new = self._next(d, status="appealed", appealed_by=who.user_id, appeal_reason=clean(reason))
            return {
                "state": "appealed",
                "decision_id": decision_id,
                "version": new["version"],
                "heard_by": d["rights"]["names"]["appeal_owner"],
            }

        return self._once(who, key, decision_id, "appealed", {"reason": reason}, work)

    def hear_appeal(self, who: Identity, key: str, decision_id: str, outcome: str, reason: str) -> dict[str, Any]:
        def work(ts: str) -> dict[str, Any]:
            if outcome not in ("upheld", "sent_back"):
                raise InvalidRequest("an appeal is upheld (the decision stands) or sent_back")
            d = self.decision(decision_id)
            if d["status"] != "appealed":
                raise NotAllowedNow("there is no open appeal")
            if who.user_id in (d["decided_by"], d["appealed_by"], *d["proposed_by"]):
                raise SeparationViolation(
                    "you took part in this decision or raised the appeal, so somebody else must hear it"
                )
            if who.user_id != d["rights"]["appeal_owner"]:
                raise SeparationViolation(f"only the {role_name(d['rights']['appeal_owner'])} may hear this appeal")
            new = self._next(
                d, status=outcome, appeal_heard_by=who.user_id, appeal_heard_at=ts, appeal_answer=clean(reason)
            )
            return {"state": outcome, "decision_id": decision_id, "version": new["version"]}

        return self._once(who, key, decision_id, "appeal_heard", {"outcome": outcome, "reason": reason}, work)

    def hand_over(
        self, who: Identity, key: str, decision_id: str, right: str, to: str, day: str, reason: str
    ) -> dict[str, Any]:
        """Only the person who holds a right may pass it on, from a coming day."""

        def work(ts: str) -> dict[str, Any]:
            if right not in s25_rights.RIGHTS or not s25_rights.is_day(day):
                raise InvalidRequest("name the right and the first day, as YYYY-MM-DD")
            now = s25_rights.at(self.db, decision_id, ts)
            if day <= ts[:10]:
                raise NotAllowedNow("a handover starts on a coming day")
            if day > EXPIRY[:10]:
                raise NotAllowedNow(f"a handover starts by {EXPIRY[:10]}, when these decisions expire")
            then = s25_rights.at(self.db, decision_id, f"{day}T00:00:00Z")
            if who.user_id != now[right] or who.user_id != then[right]:
                raise SeparationViolation("only the person who holds this right, now and on that day, may pass it on")
            s25_rights.may_hold(to, self.tenant)
            s25_rights.grant(
                self.db,
                decision_id,
                {**{r: then[r] for r in s25_rights.RIGHTS}, right: to},
                f"{day}T00:00:00Z",
                clean(reason),
                who.user_id,
                ts,
            )
            return {
                "state": "right_handed_over",
                "decision_id": decision_id,
                "right": right,
                "to": role_name(to),
                "from": day,
            }

        return self._once(
            who, key, decision_id, "right_handed_over", {"right": right, "to": to, "day": day, "reason": reason}, work
        )

    def events(self) -> list[dict[str, Any]]:
        return [events.as_dict(r) for r in self.db.rows("SELECT * FROM workforce_events ORDER BY event_id")]
