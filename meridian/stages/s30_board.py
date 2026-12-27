"""The board page: headlines with the records behind them, the cases side by side, what to fund, pause or retire, and every gap.

Nothing is calculated again. A headline takes the total that a stage exported, and adds up the records of the same stage. If the two
differ, there is no headline."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from meridian import paths
from meridian.core.ids import payload_hash
from meridian.core.money import fmt
from meridian.stages.s30_inputs import MISSING, REAL, SIMULATED, config, days_old, digest, label, weakest
from meridian.stages.s30_units import DoesNotBalance, by_division, divisions

SHAPE = (KeyError, TypeError, IndexError, ValueError, AttributeError)
BEFORE, AFTER, BOTH = "before the cut", "after the cut", "after the cut, prices up 75%"
INTEGRATED, OLD, WRONG = "integrated", "evidence out of date", "does not add up"
Inputs = dict[int, dict[str, Any]]


class Unavailable(LookupError):
    """A stage that this figure needs is missing, damaged or does not hold the record."""


def records(inputs: Inputs, stage: int, name: str) -> list[dict[str, Any]]:
    s = inputs[stage]
    if s["state"] == MISSING:
        raise Unavailable(s["why"])
    return s["records"][name]


def one(rows: list[dict[str, Any]], **want: Any) -> dict[str, Any]:
    hit = [r for r in rows if all(r.get(k) == v for k, v in want.items())]
    if len(hit) != 1:
        raise Unavailable(f"{len(hit)} records with {want}, and there must be one")
    return hit[0]


def proof(inputs: Inputs, own: dict[str, dict[str, Any]], evidence_id: str, now: str) -> dict[str, Any]:
    """The evidence behind one row: is it there, does it still count, and how old is it?"""
    stage = int(evidence_id[3:5])
    e = own.get(evidence_id) if stage == 30 else next((x for x in inputs[stage]["records"].get("evidence", []) if x["evidence_id"] == evidence_id), None)
    if e is None:
        return {"evidence_id": evidence_id, "evidence": "missing", "status": "unverified", "days": None, "artifact": None}
    state = e["validity"] if e.get("validity", "current") != "current" else "current" if now < e["expires_at"] else "expired"
    return {"evidence_id": evidence_id, "evidence": state, "status": e["status"], "days": days_old(e["date"], now), "artifact": e["artifact"]}


def row(record_id: str, what: str, amount: int, stage: int, file: str, evidence_id: str) -> dict[str, Any]:
    return {"record_id": record_id, "what": what, "amount": amount, "stage": stage, "file": f"exports/stage-{stage}/{file}.json", "evidence_id": evidence_id}


# Headlines ------------------------------------------------------------------------------------------------------------


def case(inputs: Inputs, name: str) -> dict[str, Any]:
    return one(records(inputs, 21, "portfolio_summary"), case=name)


def rise(inputs: Inputs) -> dict[str, Any]:
    """The one ledger entry of Stage 27 with the price rise. Two would mean that it is counted twice."""
    return one(records(inputs, 27, "cost_ledger"), what="price change in the stress test")


def _funded(inputs: Inputs) -> list[dict[str, Any]]:
    return [r for r in records(inputs, 21, "funding_decision") if r["case"] == AFTER and r["state"] == "funded"]


def _proposals(value: Callable[[dict[str, Any]], int], evidence_id: str) -> Callable[[Inputs], list[dict[str, Any]]]:
    return lambda i: [row(r["id"], r["name"], value(r), 21, "funding_decision", evidence_id) for r in _funded(i)]


def _pilot(i: Inputs) -> tuple[int, list[dict[str, Any]]]:
    p = one(records(i, 21, "pilot_bridge"), case="plan")
    return p["first_year_minor"], [row("plan: cost", "Cost of the pilot", -p["cost_minor"], 21, "pilot_bridge", "EV-210001"),
                                   row("plan: modelled cash", "Cash in a model, not verified", p["modelled_cash_minor"], 21, "pilot_bridge", "EV-210001")]


def _rise(i: Inputs) -> tuple[int, list[dict[str, Any]]]:
    e = rise(i)
    return case(i, BOTH)["net_minor"] - case(i, AFTER)["net_minor"], [row(e["entry_id"], "Outside AI model, 75% dearer", -e["amount_minor"], 27, "cost_ledger", e["evidence_id"])]


def _five(i: Inputs) -> tuple[int, list[dict[str, Any]]]:
    lost = one(records(i, 21, "evidence"), evidence_id="EV-210007")
    return case(i, BOTH)["npv_minor"], [*_proposals(lambda r: r["npv_minor"], "EV-210004")(i),
                                        row(rise(i)["entry_id"], "The price rise, over five years", lost["numerator"], 21, "evidence", "EV-210007")]


def _seats(i: Inputs) -> tuple[int, list[dict[str, Any]]]:
    p = one(records(i, 25, "capacity_plan"), active=True)
    return p["seats_at_year_end"], [row(p["plan_id"], p["name"], p["seats_at_year_end"], 25, "capacity_plan", "EV-250002")]


def _refunds(i: Inputs) -> tuple[int, list[dict[str, Any]], int]:
    m = one(records(i, 24, "workflow_metrics"), metric="duplicate_effects", agent_id="AGT-240001")
    return m["numerator"], [row("duplicate_effects", "Second refunds after a repeated request", m["numerator"], 24, "workflow_metrics", m["evidence_id"])], m["denominator"]


def _verdicts(i: Inputs) -> tuple[int, list[dict[str, Any]], int]:
    vs = records(i, 29, "release_verdicts")
    names = {"1.1.0": "EV-290002", "1.2.0": "EV-290004"}
    rows = [row(v["verdict_id"], f"Version {v['version']}: {v['verdict']}", int(v["verdict"] == "refused"), 29, "release_verdicts", names[v["version"]]) for v in vs]
    return sum(v["verdict"] != "allowed" for v in vs), rows, len(vs)


def _parity(i: Inputs) -> tuple[int, list[dict[str, Any]], int]:
    """One result for each batch. If a batch ran twice, the worse run counts, and its records count once."""
    worst: dict[str, dict[str, Any]] = {}
    for p in records(i, 26, "parity_results"):
        k = p.get("batch", p["result_id"])
        if not p["planted"] and (k not in worst or p["records_that_differ"] > worst[k]["records_that_differ"]):
            worst[k] = p
    if not (ps := list(worst.values())):
        raise Unavailable("Stage 26 has no result for the new service as it is")
    where = "exports" if i[26]["source"].startswith("exports") else "fixtures/upstream"
    rows = [{**row(p["result_id"], p["what"], p["records_that_differ"], 26, "parity_results", p["evidence_id"]), "file": f"{where}/stage-26/parity_results.json"} for p in ps]
    return sum(len({x["line"] if isinstance(x, dict) and "line" in x else str(x) for x in p["differences"]}) for p in ps), rows, sum(p["records"] for p in ps)


def _problems(i: Inputs) -> tuple[int, list[dict[str, Any]], int]:
    ds, about = records(i, 28, "division_summaries"), {d["decision_id"]: d["evidence_ids"][0] for d in records(i, 28, "decisions")}
    return sum(d["complete"] for d in ds), [row(d["decision_id"], f"{d['division']}: {d['problem']}", int(d["complete"]), 28, "division_summaries", about[d["decision_id"]]) for d in ds], len(ds)


def _ledgerline(i: Inputs) -> tuple[int, list[dict[str, Any]]]:
    over = json.loads((paths.CONFIG / "baseline.json").read_text(encoding="utf-8"))["assumptions"]["monthly_overhead_minor"]
    rows = [row(f"{p['arm']}, {p['segment']}", f"{p['name']}: contribution after support", p["contribution_after_support_minor"], 23, "product_economics", "EV-230009")
            for p in records(i, 23, "product_economics") if not p["proposed"]]
    return one(records(i, 23, "evidence"), evidence_id="EV-230009")["numerator"], [
        *rows, {**row("monthly_overhead_minor", "Fixed costs of the product", -over, 23, "", "EV-230009"), "file": "config/baseline.json"}]


def _tries(i: Inputs) -> tuple[int, list[dict[str, Any]], int]:
    es = [one(records(i, n, "evidence"), evidence_id=k) for n, k in ((22, "EV-220005"), (29, "EV-290007"))]
    return sum(e["denominator"] for e in es), [row(e["evidence_id"], f"Stage {e['stage']}: steps that must be refused, tried in the run", e["numerator"], e["stage"], "evidence", e["evidence_id"])
                                               for e in es], sum(e["denominator"] for e in es)


def _divisions(what: str, evidence_id: str) -> Callable[[Inputs], tuple[int, list[dict[str, Any]]]]:
    def build(_: Inputs) -> tuple[int, list[dict[str, Any]]]:
        u = divisions()
        return u["group"][what], [{**row(d["name"], d["name"], d[what], 30, "", evidence_id), "file": "config/stage30.json"} for d in u["rows"]]
    return build


SPEC: tuple[tuple[str, str, str, tuple[int, ...], str, Callable[[Inputs], tuple[Any, ...]]], ...] = (
    ("H-01", "Revenue from outside the group", "money", (), "What the divisions charge each other is left out.", _divisions("revenue_minor", "EV-300001")),
    ("H-02", "Result of the four divisions, before the AI work", "money", (), "Made-up base figures.", _divisions("result_minor", "EV-300001")),
    ("H-03", "Money for change, after the cut", "money", (21,), "Spent once, this year.", lambda i: (case(i, AFTER)["funded_minor"], _proposals(lambda r: r["cost_minor"], "EV-210003")(i))),
    ("H-04", "What the funded proposals bring a year", "money", (21,), "Benefit less running cost, before the price rise. A projection.",
     lambda i: (case(i, AFTER)["net_minor"], _proposals(lambda r: r["benefit_minor"] - r["run_minor"], "EV-210004")(i))),
    ("H-05", "Value of the funded proposals over five years", "money", (21, 27), "At 10% a year, with the price rise.", _five),
    ("H-06", "Price rise of the outside AI model, a year", "money", (21, 27), "One ledger entry of Stage 27, counted once.", _rise),
    ("H-07", "Hotel pilot, first year", "money", (21,), "Its money is not part of the money for change. It counts all users from the first day, which is generous (Stage 21).", _pilot),
    ("H-10", "Seats in the plan at the end of the year", "count", (25,), "From Stage 25's plan for a hiring freeze. The gaps say whether somebody has decided it.", _seats),
    ("H-11", "Refunds paid twice", "of", (24,), "Out of the requests that were sent again.", _refunds),
    ("H-12", "Versions that the review refused", "of", (29,), "The answers of both versions are made up.", _verdicts),
    ("H-13", "Loyalty records where old and new service differ", "of", (26,), "Without the mistakes that Stage 26 planted.", _parity),
    ("H-14", "Daily problems worked from start to end", "of", (28,), "One for each division.", _problems),
    ("H-15", "Ledgerline, one month after all its costs", "money", (23,), "The product does not carry its fixed costs yet.", _ledgerline),
    ("H-16", "Forbidden steps that were refused", "of", (22, 29), "Tried on purpose in the runs of Stages 22 and 29.", _tries),
)


def _finish(h: dict[str, Any], states: list[str], inputs: Inputs, own: dict[str, dict[str, Any]], now: str) -> dict[str, Any]:
    h["rows"] = [{**r, **proof(inputs, own, r["evidence_id"], now)} for r in h["rows"]]
    h["added_up"] = sum(r["amount"] for r in h["rows"])
    status = weakest([r["status"] for r in h["rows"]])
    days = [r["days"] for r in h["rows"] if r["days"] is not None]
    h |= {"status": status, "label": label(status), "oldest_days": max(days) if days else None}
    if h["added_up"] != h["value"]:
        return {**h, "state": WRONG, "why": f"The records add up to {h['added_up']:,} and the stage says {h['value']:,}", "value": None}
    if SIMULATED in states:
        return {**h, "state": SIMULATED, "why": "; ".join(inputs[n]["why"] for n in h["stages"] if inputs[n]["state"] == SIMULATED)}
    old = sorted({r["evidence_id"] for r in h["rows"] if r["evidence"] != "current"})
    return {**h, "state": OLD if old else INTEGRATED, "why": f"{', '.join(old)} no longer counts" if old else None}


def headlines(inputs: Inputs, savings: list[dict[str, Any]], own: dict[str, dict[str, Any]], now: str) -> dict[str, dict[str, Any]]:
    out = {}
    for ident, title, unit, stages, note, build in SPEC:
        h = {"id": ident, "title": title, "unit": unit, "stages": list(stages), "note": note, "of": None}
        try:
            value, rows, *of = build(inputs)
            out[ident] = _finish({**h, "value": value, "rows": rows, "of": of[0] if of else None}, [inputs[n]["state"] for n in stages], inputs, own, now)
        except (Unavailable, OSError, *SHAPE) as exc:
            why = str(exc) if isinstance(exc, (Unavailable, DoesNotBalance)) else f"a record has another shape than expected ({type(exc).__name__})"
            out[ident] = {**h, "value": None, "rows": [], "added_up": None, "status": "unverified", "label": label("unverified"), "oldest_days": None, "state": MISSING, "why": why}
    out["H-08"] = _outlook_headline(out, inputs, own, now)
    out["H-09"] = _savings_headline(savings, inputs, own, now)
    return dict(sorted(out.items()))


OUTLOOK = (("H-02", 1), ("H-03", -1), ("H-04", 1), ("H-06", 1), ("H-07", 1))


def _outlook_headline(hs: dict[str, dict[str, Any]], inputs: Inputs, own: dict[str, dict[str, Any]], now: str) -> dict[str, Any]:
    h = {"id": "H-08", "title": "Outlook for the year, after both shocks", "unit": "money", "stages": [21, 27], "of": None,
         "note": "Result of the divisions, less the money for change, plus a full year of its benefit. The first year is not the whole story: see the five-year value."}
    parts = [(hs[k], sign) for k, sign in OUTLOOK]
    try:
        both = in_case(compare(inputs), "both")["outlook_minor"]
        gone = [p["id"] for p, _ in parts if p["value"] is None]
        why = f"{', '.join(gone)} is not there" if gone else None
    except (Unavailable, *SHAPE) as exc:
        both, why = None, str(exc) if isinstance(exc, (Unavailable, DoesNotBalance)) else "a record has another shape than expected"
    if why:
        return {**h, "value": None, "rows": [], "added_up": None, "status": "unverified", "label": label("unverified"), "oldest_days": None, "state": MISSING, "why": why}
    rows = [{**row(p["id"], p["title"], sign * p["value"], 30, "headlines", "EV-300002"), "file": "exports/stage-30/headlines.json"} for p, sign in parts]
    done = _finish({**h, "value": both, "rows": rows}, [p["state"] for p, _ in parts], inputs, own, now)
    status = weakest([p["status"] for p, _ in parts])
    if done["state"] == INTEGRATED and any(p["state"] != INTEGRATED for p, _ in parts):
        done |= {"state": OLD, "why": f"{', '.join(p['id'] for p, _ in parts if p['state'] != INTEGRATED)} is not integrated"}
    return {**done, "status": status, "label": label(status)}


def _savings_headline(savings: list[dict[str, Any]], inputs: Inputs, own: dict[str, dict[str, Any]], now: str) -> dict[str, Any]:
    counted = [s for s in savings if s["counted"]]
    rows = [{**row(s["entry_id"], f"{s['process']}, {s['document']} for {s['invoice_period']}", s["amount_minor"], 30, "", s["evidence_id"]), "file": "config/stage30.json", "benefit_id": s["benefit_id"]} for s in counted]
    h = _finish({"id": "H-09", "title": "Cost avoided, with an invoice", "unit": "money", "stages": [], "of": None, "value": sum(s["amount_minor"] for s in counted), "rows": rows,
                 "note": "Made-up invoices. It is not added to the outlook, because the costs of the divisions already include it."}, [], inputs, own, now)
    out = [s for s in savings if not s["counted"]]
    if not counted:
        h |= {"status": "unverified", "label": label("unverified"), "why": "No invoice counts at the moment"}
    return {**h, "left_out": [{**{k: s[k] for k in ("entry_id", "benefit_id", "evidence_id", "amount_minor", "process")}, "reason": s["reason"]} for s in out]}


# The cases side by side -----------------------------------------------------------------------------------------------


def in_case(c: dict[str, Any], key: str) -> dict[str, Any]:
    return next(x for x in c["cases"] if x["key"] == key)


def compare(inputs: Inputs) -> dict[str, Any]:
    """Fund what fits $50M, the cut alone, the cut with the price rise, or stop all AI spending. Only additions of exported totals."""
    base, before, after, both = divisions()["group"]["result_minor"], case(inputs, BEFORE), case(inputs, AFTER), case(inputs, BOTH)
    p, up = one(records(inputs, 21, "pilot_bridge"), case="plan"), rise(inputs)
    if both["net_minor"] != after["net_minor"] - up["amount_minor"] or both["funded_minor"] != after["funded_minor"]:
        raise Unavailable("Stage 21's case with the price rise does not match Stage 27's ledger entry")
    must = [r["id"] for r in records(inputs, 21, "funding_decision") if r["case"] == AFTER and r["mandatory"]]

    def add(key: str, name: str, scenario_id: str | None, spend: int, net: int, extra: int, pilot: bool, five: int, note: str) -> dict[str, Any]:
        lines = [["Result of the divisions", base], ["Money for change", -spend], ["Yearly benefit of what is funded", net], ["Hotel pilot, cost", -p["cost_minor"] if pilot else 0],
                 ["Hotel pilot, cash in a model", p["modelled_cash_minor"] if pilot else 0], ["Price rise of the outside AI model", -extra]]
        return {"key": key, "name": name, "scenario_id": scenario_id, "lines": lines, "outlook_minor": sum(x[1] for x in lines), "five_year_minor": five, "note": note}
    cases = [
        add("before", "Fund everything that fits $50,000,000", before["scenario_id"], before["funded_minor"], before["net_minor"], 0, True, before["npv_minor"],
            f"{before['count']['funded']} proposals. Without the price rise, because Stage 21 did not work out the two together"),
        add("cut", "The cut alone", after["scenario_id"], after["funded_minor"], after["net_minor"], 0, True, after["npv_minor"], f"{after['count']['funded']} proposals, at today's prices"),
        add("both", "The recommended set, after both shocks", both["scenario_id"], after["funded_minor"], after["net_minor"], up["amount_minor"], True, both["npv_minor"], f"The same {after['count']['funded']} proposals, with the price rise"),
        add("stop", "Stop all spending on AI", None, 0, 0, 0, False, 0, f"No proposal, no pilot, and {len(must)} mandatory controls without money ({', '.join(must)}). What it costs to stop is not known"),
    ]
    a, cut, b = cases[:3]
    return {"cases": cases, "change_minor": b["outlook_minor"] - a["outlook_minor"], "five_year_change_minor": b["five_year_minor"] - a["five_year_minor"],
            "year_from_the_cut_minor": cut["outlook_minor"] - a["outlook_minor"], "year_from_the_rise_minor": b["outlook_minor"] - cut["outlook_minor"],
            "five_year_from_the_cut_minor": after["npv_minor"] - before["npv_minor"], "five_year_from_the_rise_minor": both["npv_minor"] - after["npv_minor"],
            "price_rise_entries": [up["entry_id"]], "if_counted_twice_minor": b["outlook_minor"] - up["amount_minor"], "mandatory_without_money": must, "label": label("unverified")}


# What to do -----------------------------------------------------------------------------------------------------------


def not_ready(inputs: Inputs, own: dict[str, dict[str, Any]], now: str, stage: int, decision_id: str) -> str | None:
    """Why the board cannot build on this decision: it is not there, not taken, refused, too old, or its evidence is gone."""
    hit = [d for d in inputs[stage]["records"].get("decisions", []) if d["decision_id"] == decision_id]
    if len(hit) != 1:
        return f"Stage {stage} has {len(hit)} records of {decision_id}, and there must be one"
    d = hit[0]
    if d.get("status") == "proposed" or str(d.get("approval_status", "")).startswith("Not decided"):
        return f"The {d['approver']} has not decided {decision_id} yet"
    if d.get("status") not in (None, "approved"):
        return f"{decision_id} is {d['status']}"
    if d["expiry"] <= now:
        return f"{decision_id} ended on {d['expiry'][:10]}"
    old = [f"{e} is {state}" for e in d["evidence_ids"] if (state := proof(inputs, own, e, now)["evidence"]) != "current"]
    return f"{decision_id} rests on evidence that no longer counts: {', '.join(old)}" if old or not d["evidence_ids"] else None


def items(inputs: Inputs, own: dict[str, dict[str, Any]], now: str) -> list[dict[str, Any]]:
    """Each line names the decision it rests on. A line that rests on a stand-in, or on a missing stage, is not up for approval."""
    lost = {r["id"]: r for r in records(inputs, 21, "funding_decision") if r["case"] == AFTER and r["id"] in case(inputs, AFTER)["loses"]}
    after = case(inputs, AFTER)
    out = [("fund", f"{after['count']['funded']} proposals inside $35,000,000", after["funded_minor"], "DEC-210002", (21, 27), "Transformation director (simulated)", None)]
    try:
        plan = one(records(inputs, 25, "capacity_plan"), active=True)
        out.append(("fund", f"{plan['seats_at_year_end']} seats in Enterprise Technology, from its running budget", None, "DEC-250001", (25,), "Director of AI Engineering (simulated)", None))
    except Unavailable:
        out.append(("fund", "The seats of Stage 25", None, "DEC-250001", (25,), "Director of AI Engineering (simulated)", None))
    later = [r for r in lost.values() if r["state"] == "deferred"]
    out.append(("pause", f"{len(later)} proposals that no longer fit: {', '.join(r['id'] for r in later)}", sum(r["cost_minor"] for r in later), "DEC-210002", (21,), "Transformation director (simulated)", "Money is there in year two"))
    for r in (x for x in lost.values() if x["state"] == "blocked"):
        out.append(("pause", f"{r['id']} {r['name']}, until {r['needs']} is funded", r["cost_minor"], "DEC-210002", (21,), "Commerce lead (simulated)", f"{r['needs']} is funded"))
    out.append(("pause", "The hotel assistant stays in its pilot", None, "DEC-210001", (21,), "Hospitality operations lead (simulated)", "Finance has seen documents for half of the forecast"))
    out.append(("pause", "Version 1.2.0 of the payment assistant", None, "DEC-290001", (29,), "Group engineering lead (simulated)", "It passes a new sealed test set"))
    for r in (x for x in lost.values() if x["state"] == "cancelled"):
        out.append(("retire", f"{r['id']} {r['name']}", r["cost_minor"], "DEC-210003", (21,), "Hospitality lead (simulated)", None))
    real = next((d for d in inputs[26]["records"].get("decisions", []) if d["decision_id"] == "DEC-260003"), None)
    # Stage 26 recommends to keep the old service for now, so its retirement is paused and not proposed.
    out.append(("pause" if real else "retire", f"The retirement of the old loyalty service. Stage 26 says: {real['recommendation'].rstrip('.')}" if real else "The old loyalty service, when every condition of Stage 26 is met", None, "DEC-260003", (26,),
                "Head of Platform (simulated)", "All conditions of Stage 26 are met"))
    done = []
    for action, what, amount, decision, stages, owner, until in out:
        why = next((inputs[n]["why"] for n in stages if inputs[n]["state"] != REAL), None)
        why = why or not_ready(inputs, own, now, int(decision[4:6]), decision)  # the board does not decide in place of the person who has to
        done.append({"action": action, "what": what, "amount_minor": amount, "decision_id": decision, "stages": list(stages), "owner": owner, "until": until, "can_decide": why is None, "why_not": why})
    return done


# Gaps -----------------------------------------------------------------------------------------------------------------


def drafting(inputs: Inputs) -> list[dict[str, Any]]:
    """Agents that may only draft, without the ones that Stage 22's register lists as retired."""
    gone = {a["name"] for a in inputs[22]["records"].get("inventory", []) if a["status"] == "retired"}
    return [a for a in records(inputs, 24, "agent_registry") if a["mode"] == "drafts_only" and a["name"] not in gone]


def _facts(inputs: Inputs) -> list[tuple[str, int, Callable[[], list[str]]]]:
    get = lambda n, name: records(inputs, n, name)  # noqa: E731
    return [
        ("Failed control", 29, lambda: [f"Version {v['version']} of the payment assistant was refused. {v['reason']}." for v in get(29, "release_verdicts") if v["verdict"] == "refused"]),
        ("Weak evidence", 29, lambda: [f"Version {v['version']} is allowed, and {v['limits'][0]}." for v in get(29, "release_verdicts") if v["verdict"] == "allowed"]),
        ("Limit", 24, lambda: [f"{a['name']} may only draft. A person has to act." for a in drafting(inputs)]),
        ("Failed control", 24, lambda: [f"{m['numerator']} of {m['denominator']} refund proposals of the agent were wrong. A person stopped them." for m in get(24, "workflow_metrics") if m["metric"] == "wrong_proposals" and m["numerator"]]),
        ("Failed control", 22, lambda: [f"{x['issue_id']}, still {x['status']}: {x['text']}." for x in get(22, "issues") if x["severity"] == "critical" and x["status"] != "resolved"]),
        ("Past incident", 22, lambda: [f"{x['issue_id']}, resolved: {x['text']}." for x in get(22, "issues") if x["severity"] == "critical" and x["status"] == "resolved"]),
        ("Failed control", 27, lambda: [f"With {f['case']}, no way of serving fits. It is {fmt(f['short_by_minor'], 0)} a year short." for f in get(27, "feasibility_report") if not f["works"]]),
        ("Price of a rule", 21, lambda: [f"The ranking goes by points. The best list by value alone would be worth {fmt(e['numerator'] - e['denominator'], 0)} more over five years."
                                         for e in get(21, "evidence") if e["evidence_id"] == "EV-210011"]),
        ("No money", 21, lambda: [f"{n} more proposals got no money before the cut either." for n in [sum(r["state"] == "deferred" and r["id"] not in case(inputs, AFTER)["loses"] for r in get(21, "funding_decision") if r["case"] == AFTER)] if n]),
        ("Not verified", 21, lambda: ["The hotel pilot has no document for any dollar it is said to save."] if one(get(21, "pilot_bridge"), case="plan")["verified_cash_minor"] is None else []),
        ("Not decided", 25, lambda: [f"{d['decision_id']}: {d['question']} It is waiting for the {d['approver']}." for d in get(25, "decisions") if d["status"] == "proposed"]),
        ("Open work", 25, lambda: [f"{len([d for d in get(25, 'deferred_work') if d['plan_id'] == p['plan_id']])} pieces of work are deferred in the adopted plan."
                                   for p in get(25, "capacity_plan") if p["active"] and any(d["plan_id"] == p["plan_id"] for d in get(25, "deferred_work"))]),
        ("Open work", 23, lambda: [f"{o['unresolved_cases']} payments worth {fmt(o['unresolved_value_minor'])} are still unresolved." for o in get(23, "outcome_counts") if o["unresolved_cases"]]),
        ("Open risk", 26, lambda: [f"{r['risk_id']}: {r['what']}." for r in get(26, "remaining_risks") if r["state"] == "open"]),
        ("Open work", 28, lambda: [f"{d['division']}: {d['problem']} is not worked to the end." for d in get(28, "division_summaries") if not d["complete"]]),
    ]


def gaps(inputs: Inputs, hs: dict[str, dict[str, Any]], open_crisis: bool, waiting: list[str]) -> list[dict[str, Any]]:
    out = []
    for n, s in inputs.items():
        if s["state"] != REAL:
            out.append({"kind": "Missing" if s["state"] == MISSING else "Simulated input", "stage": n, "text": f"{s['why']}." if s["state"] == SIMULATED else f"Stage {n}: {s['why']}."})
    if open_crisis:
        out.append({"kind": "Open crisis", "stage": 30, "text": "The crisis is still open. No integration work may start or go on."})
    out += [{"kind": "Open challenge", "stage": 30, "text": f"{w} is challenged, and the CFO (simulated) has not answered."} for w in waiting]
    for h in hs.values():
        if h["state"] in (WRONG, OLD):
            out.append({"kind": "Does not add up" if h["state"] == WRONG else "Out of date", "stage": h["stages"][0] if h["stages"] else 30, "text": f"{h['title']}: {h['why']}."})
    for x in hs["H-09"]["left_out"]:
        why = x["reason"].removeprefix("withdrawn: ")
        out.append({"kind": "Withdrawn", "stage": 30, "text": f"{fmt(x['amount_minor'], 0)} of savings ({x['entry_id']}, {x['process']}). {why[0].upper()}{why[1:]}."})
    for kind, n, build in _facts(inputs):
        try:
            out += [{"kind": kind, "stage": n, "text": t} for t in build()]
        except Unavailable:
            continue  # the stage is on the list already
        except SHAPE:
            out.append({"kind": "Missing", "stage": n, "text": f"Stage {n}: a record has another shape than expected."})
    return out


# Everything together --------------------------------------------------------------------------------------------------


def dataset(inputs: Inputs, savings: list[dict[str, Any]], own: dict[str, dict[str, Any]], now: str, open_crisis: bool = False, waiting: list[str] | None = None) -> dict[str, Any]:
    """One dataset for every view. Its ID changes with every file, every figure of our own, and every saving that counts or not."""
    hs = headlines(inputs, savings, own, now)
    ident = payload_hash({"inputs": digest(inputs), "own": config(), "counted": [s["entry_id"] for s in savings if s["counted"]], "states": [[h["id"], h["value"], h["state"]] for h in hs.values()]})
    out: dict[str, Any] = {"dataset_id": f"DS-{ident[:12]}", "headlines": hs, "gaps": gaps(inputs, hs, open_crisis, waiting or []), "integrated": all(h["state"] == INTEGRATED for h in hs.values()),
                           "stages": [{k: s[k] for k in ("stage", "state", "source", "why", "code_revision")} for s in inputs.values()], "compare": None, "items": [], "by_division": None, "why_not": None}
    if bad := [h for k, h in hs.items() if "H-02" <= k <= "H-08" and h["value"] is None]:  # a figure that is withheld stays away from every other place too
        return {**out, "why_not": f"{bad[0]['title']}: {bad[0]['why']}"}
    try:
        out |= {"compare": compare(inputs), "items": items(inputs, own, now), "by_division": by_division([r for r in records(inputs, 21, "funding_decision") if r["case"] == AFTER], savings)}
    except (Unavailable, *SHAPE) as exc:
        out |= {"compare": None, "items": [], "why_not": str(exc) if isinstance(exc, Unavailable) else "A record of Stage 21 or 27 has another shape than expected"}
    return out


def recommendation(d: dict[str, Any]) -> str:
    n = {a: [x for x in d["items"] if x["action"] == a and x["can_decide"]] for a in ("fund", "pause", "retire")}
    money = fmt(d["headlines"]["H-03"]["value"], 0)
    return (f"Fund {' and '.join(x['what'] for x in n['fund'])} ({money} for change). Pause, each until its condition is met: {'; '.join(x['what'] for x in n['pause'])}. Retire {' and '.join(x['what'] for x in n['retire'])}.")


def dissent(d: dict[str, Any]) -> str:
    c = d["compare"]
    b, z = in_case(c, "both"), in_case(c, "stop")
    return (f"The CFO (simulated) says that the cut makes this year look better and the next five worse. That is true: the cut alone lifts this year's outlook by {fmt(c['year_from_the_cut_minor'], 0)} and takes "
            f"{fmt(-c['five_year_from_the_cut_minor'], 0)} off the five-year value. The price rise takes {fmt(-c['year_from_the_rise_minor'], 0)} and {fmt(-c['five_year_from_the_rise_minor'], 0)} more. For one year alone, stopping all AI spending would look best, with {fmt(z['outlook_minor'], 0)} against "
            f"{fmt(b['outlook_minor'], 0)}. It would also give up {fmt(b['five_year_minor'], 0)} over five years and leave {len(c['mandatory_without_money'])} mandatory controls without money.")


def role_view(d: dict[str, Any], role: str) -> dict[str, Any] | None:
    """A filter and nothing else: the same dataset, fewer headlines, and always every gap."""
    r = next((x for x in config()["roles"] if x["id"] == role), None)
    return r and {"role": r["id"], "name": r["name"], "asks": r["asks"], "dataset_id": d["dataset_id"], "headlines": [d["headlines"][k] for k in r["headlines"]], "gaps": d["gaps"], "items": d["items"]}
