"""Missing loyalty points: walk the posting steps, stop at the first broken one, and post a credit only after a manager
says yes. A classifier that reads the notes is compared with the steps. It never acts."""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import date
from typing import Any

from meridian.core.approvals import Identity, require_independent
from meridian.core.ids import make_id
from meridian.stages import s28_data
from meridian.stages.s23_cases import InvalidState
from meridian.stages.s28_config import HOSP, choose, config
from meridian.stages.s28_data import ACTIONS, RATES
from meridian.stages.s28_store import Store

PERSON = "ask_a_person"
SURE = 0.6  # set before the first run: below this the classifier gives the case to a person


def days_since(c: dict[str, Any]) -> int:
    return (date.fromisoformat(c["claimed_on"]) - date.fromisoformat(c["stay_ended"])).days


def walk(c: dict[str, Any]) -> dict[str, Any]:
    """The steps in the order the points travel. The note is not read, so its words change nothing."""
    rule, days = config()["loyalty"]["properties"][c["property"]], days_since(c)
    steps = (("member number", c["member_on_booking"] == c["member_on_profile"], "member_number_mismatch"),
             ("rate earns points", c["rate_code"] in RATES[True], "ineligible_rate"),
             (f"asked within {rule['window_days']} days", days <= rule["window_days"], "outside_window"),
             (f"{rule['posting_days']} posting days are over", days > rule["posting_days"], "inside_posting_time"))
    seen = []
    for name, good, cause in steps:
        seen.append({"step": name, "ok": good})
        if not good:
            return {"cause": cause, "action": ACTIONS[cause], "steps": seen}
    if c["posting_job"] is None:
        return {"cause": "unknown", "action": PERSON, "steps": [*seen, {"step": "posting job log", "ok": None}]}
    failed = c["posting_job"] == "failed"
    seen.append({"step": "posting job log", "ok": not failed})
    if failed:
        return {"cause": "failed_posting_job", "action": "request_replay", "steps": seen}
    return {"cause": "unknown", "action": PERSON, "steps": seen}


def tokens(c: dict[str, Any], records: bool) -> list[str]:
    out = re.findall(r"[a-z]+", c["note"].lower())
    if records:
        rule, days = config()["loyalty"]["properties"][c["property"]], days_since(c)
        out += [f"number:{c['member_on_booking'] == c['member_on_profile']}", f"rate:{c['rate_code']}",
                f"job:{c['posting_job']}", f"late:{days > rule['window_days']}",
                f"early:{days <= rule['posting_days']}"]
    return out


class Bayes:
    """A small text classifier in plain Python: naive Bayes with add-one smoothing. It learns from development cases."""

    def __init__(self, cases: list[dict[str, Any]], truth: dict[str, Any], records: bool):
        self.records, self.n = records, Counter(truth[c["case_id"]]["action"] for c in cases)
        self.words: dict[str, Counter[str]] = {a: Counter() for a in self.n}
        for c in cases:
            self.words[truth[c["case_id"]]["action"]].update(tokens(c, records))
        self.vocabulary = {w for x in self.words.values() for w in x}

    def answer(self, c: dict[str, Any]) -> str:
        known = [w for w in tokens(c, self.records) if w in self.vocabulary]
        score = {a: math.log(k / sum(self.n.values())) + sum(
            math.log((self.words[a][w] + 1) / (sum(self.words[a].values()) + len(self.vocabulary))) for w in known)
                 for a, k in self.n.items()}
        best = max(sorted(score), key=lambda a: score[a])
        share = 1 / sum(math.exp(s - score[best]) for s in score.values())
        return best if share >= SURE else PERSON


def score(name: str, answers: dict[str, str], truth: dict[str, Any]) -> dict[str, Any]:
    wrong = [i for i, a in answers.items() if a not in (truth[i]["action"], PERSON)]
    right = sum(a == truth[i]["action"] for i, a in answers.items())
    return {"name": name, "cases": len(answers), "right": right, "wrong": len(wrong),
            "to_a_person": len(answers) - right - len(wrong), "wrong_cases": wrong,
            "wrong_replays": sum(answers[i] == "request_replay" for i in wrong)}


def compare(cases: list[dict[str, Any]], truth: dict[str, Any]) -> dict[str, Any]:
    """All three on the same held-out cases. The classifiers saw only the development half."""
    dev, held = ([c for c in cases if c["split"] == s] for s in ("development", "held_out"))
    notes, both = Bayes(dev, truth, False), Bayes(dev, truth, True)
    options = [score("posting steps", {c["case_id"]: walk(c)["action"] for c in held}, truth),
               score("classifier on notes", {c["case_id"]: notes.answer(c) for c in held}, truth),
               score("classifier on notes and records", {c["case_id"]: both.answer(c) for c in held}, truth)]
    return {"question": "Which action does a missing credit need?",
            "measure": "actions right, wrong or given to a person",
            "development_cases": len(dev), "options": options, **choose(options)}


class Loyalty:
    def __init__(self, store: Store):
        self.s, self.source = store, lambda: s28_data.load("loyalty_cases")["records"]

    def bring_in(self, c: dict[str, Any]) -> None:
        self.s.open(c["case_id"], HOSP, "loyalty", self.body(c))
        case = self.s.cases(HOSP)[-1]
        found = walk(c)
        with self.s.db.tx():
            self.s.snapshot(c["case_id"], case["body"], "svc-operations")
            self.s.emit(case, "svc-operations", f"checked:{c['case_id']}", "credit_checked", found["action"], found)

    @staticmethod
    def body(c: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in c.items() if k != "split"}

    def refresh(self, who: Identity, case_id: str) -> dict[str, Any]:
        case = self.s.case(who, case_id, "loyalty", "analyst", "reviewer")
        now = next((c for c in self.source() if c["case_id"] == case_id), None)
        if now is None:
            raise InvalidState("the hotel's records no longer hold this case")
        return self.s.reread(case, who, self.body(now))

    def view(self, who: Identity, case_id: str) -> dict[str, Any]:
        case = self.s.case(who, case_id, "loyalty", "analyst", "reviewer", "service")
        credit = self.s.db.one("SELECT * FROM s28_credits WHERE case_id = ?", (case_id,))
        return {"case_id": case_id, "tenant": case["tenant"], "state": self.s.state(case), "record": case["body"],
                "finding": walk(case["body"]), "days_since_stay": days_since(case["body"]),
                "credit": dict(credit) if credit else None, "events": self.s.history(case),
                "data": self.s.reading(case_id)}

    def request_replay(self, who: Identity, case_id: str, action_key: str) -> dict[str, Any]:
        case = self.s.case(who, case_id, "loyalty", "analyst")
        c = case["body"]
        payload = {"points": c["points"], "days_since_stay": days_since(c)}
        with self.s.db.tx():
            if again := self.s.replay(case, who, action_key, "replay_requested", payload):
                return {**self.view(who, case_id), "event": again, "replayed": True}
            window = config()["loyalty"]["properties"][c["property"]]["window_days"]
            if days_since(c) > window:
                raise InvalidState(f"{c['property']} posts late credits up to {window} days after the stay")
            if self.s.state(case) != "request_replay":
                raise InvalidState("the steps did not end at a failed posting job, so there is nothing to post again")
            self.s.unchanged(case_id)
            event = self.s.emit(case, who.user_id, action_key, "replay_requested", "replay_requested", payload)
        return {**self.view(who, case_id), "event": event, "replayed": False}

    def approve_replay(self, who: Identity, case_id: str, action_key: str) -> dict[str, Any]:
        """The manager's yes and the credit are one step, so there is never one without the other."""
        case = self.s.case(who, case_id, "loyalty", "reviewer")
        payload = {"points": case["body"]["points"]}
        with self.s.db.tx() as c:
            if again := self.s.replay(case, who, action_key, "replay_approved", payload):
                return {**self.view(who, case_id), "event": again, "replayed": True}
            if self.s.state(case) != "replay_requested":
                raise InvalidState("nobody has asked for a credit, or it has been posted already")
            self.s.unchanged(case_id)
            require_independent(who, *(e["actor"] for e in self.s.history(case) if e["type"] != "data_refreshed"))
            event = self.s.emit(case, who.user_id, action_key, "replay_approved", "credited", payload)
            c.execute("INSERT INTO s28_credits VALUES (?,?,?,?,?,?)",
                      (make_id("CRD", 280001 + self.s.db.count("s28_credits")), HOSP, case_id, payload["points"],
                       case["body"]["member_on_profile"], event["ts"]))
        return {**self.view(who, case_id), "event": event, "replayed": False}
