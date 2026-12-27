"""Fifty proposals, one ranking and one funding rule. Nothing here is a judgement by a model: the same input always gives
the same answer, and every proposal that gets no money gets a reason."""

from __future__ import annotations

import math
import random
from fractions import Fraction
from typing import Any

from meridian.core.money import fmt
from meridian.stages.s21_config import PROJECTED, config
from meridian.stages.s21_finance import flows, irr, npv, payback_months, whole
from meridian.stages.s23_cases import InvalidRequest

K = 100_000  # cents in $1,000


def proposals(serving: dict[str, Any], with_rise: bool = False) -> dict[str, dict[str, Any]]:
    """Eight that the author chose and 42 from a fixed seed. Running costs of the serving platform come from Stage 27."""
    c = config()
    rng, out = random.Random(c["others"]["seed"]), {}
    for p in c["named"]:
        out[p["id"]] = {"needs": None, "mandatory": False, "started": False, "serving": False, "chosen_by_author": True, **p}
    n = len(out) + 1
    for d, names in enumerate(c["others"]["names"]):
        for name in names:
            cost = rng.randrange(400, 2_000, 50)
            out[f"P-{n:02d}"] = {
                "id": f"P-{n:02d}", "name": name, "division": d, "cost": cost, "run": cost * rng.randrange(5, 13) // 100,
                "benefit": cost * rng.randrange(25, 75) // 100, "fit": rng.randrange(35, 90),
                "ready": rng.randrange(35, 90), "risk": rng.randrange(15, 70), "weeks": rng.randrange(15, 45),
                "needs": None, "mandatory": False, "started": False, "serving": False, "chosen_by_author": False}
            n += 1
    for k, p in out.items():
        run = p.pop("run") * K
        if p["serving"]:
            run = serving["run_minor"][k] + (serving["rise_minor"][k] if with_rise else 0)
        cost, benefit = p.pop("cost") * K, p.pop("benefit") * K
        f = flows(cost, benefit - run)
        p |= {"division_name": c["divisions"][p["division"]]["name"], "cost_minor": cost, "run_minor": run,
              "benefit_minor": benefit, "net_minor": benefit - run, "npv_minor": npv(f, c["discount_bp"]),
              "payback_months": payback_months(f), **irr(f)}
    return out


def score(p: dict[str, Any], weights: dict[str, int] | None = None) -> Fraction:
    """0 to 100. Value is 50 when the money just comes back, and it cannot pass 0 or 100."""
    w = weights or config()["weights"]
    value = max(Fraction(0), min(Fraction(100), 50 + 50 * Fraction(p["npv_minor"], p["cost_minor"])))
    return (w["fit"] * p["fit"] + w["value"] * value + w["ready"] * p["ready"] + w["safe"] * (100 - p["risk"])) / Fraction(100)


def rank(ps: dict[str, dict[str, Any]], weights: dict[str, int] | None = None) -> list[str]:
    return sorted(ps, key=lambda k: (not ps[k]["mandatory"], -score(ps[k], weights), k))


def weeks() -> list[int]:
    return [d["engineer_weeks"] for d in config()["divisions"]]


def _take(p: dict[str, Any], money: dict[str, Any]) -> bool:
    """Give one proposal its money and its people, or note what is short."""
    if p["cost_minor"] > money["cash"] or p["weeks"] > money["weeks"][p["division"]]:
        money["why"][p["id"]] = "money" if p["cost_minor"] > money["cash"] else "people"
        return False
    money["cash"] -= p["cost_minor"]
    money["weeks"][p["division"]] -= p["weeks"]
    money["got"].append(p["id"])
    return True


def _give(ps: dict[str, dict[str, Any]], k: str, waiting: list[str], money: dict[str, Any]) -> None:
    """Fund it if it fits, and then at once what was waiting for it."""
    if _take(ps[k], money):
        for x in waiting:
            if ps[x]["needs"] == k:
                _give(ps, x, waiting, money)


def fund(ps: dict[str, dict[str, Any]], ceiling: int, order: list[str] | None = None, limits: list[int] | None = None,
         pinned: tuple[str, ...] = (), dropped: tuple[str, ...] = (), done: tuple[str, ...] = ()) -> dict[str, Any]:
    """Go down the list and fund what fits. A proposal whose prerequisite is not funded is blocked and gives its money
    back. If the list then reaches the prerequisite and funds it, the blocked one is next in line, before every lower
    place. `pinned` and `dropped` are the committee's overrides."""
    order = order or rank(ps)
    first = [k for k in order if ps[k]["mandatory"]] + [k for k in order if k in pinned and not ps[k]["mandatory"]]
    order = first + [k for k in order if k not in first]
    blocked: set[str] = set()
    while True:
        money: dict[str, Any] = {"cash": ceiling, "weeks": list(limits or weeks()), "got": [], "why": {}}
        got = money["got"]
        for k in order:
            if k not in blocked and k not in dropped and k not in done:
                _give(ps, k, [x for x in order if x in blocked], money)
        have = {*got, *done}
        new = {k for k in got if ps[k]["needs"] and ps[k]["needs"] not in have}
        if new:
            blocked |= new
            continue
        late = sorted(k for k in blocked - have if ps[k]["needs"] in have)
        return {"funded": got, "blocked": sorted(blocked - have - set(late)), "late": late, "left_minor": money["cash"], "weeks_left": money["weeks"], "why": money["why"]}


def number(value: Any, low: int, high: int, what: str) -> int:
    if type(value) is not int or not low <= value <= high:
        raise InvalidRequest(f"{what} must be a whole number from {low} to {high}")
    return value


def portfolio(serving: dict[str, Any], ceiling: int, with_rise: bool = False, pinned: tuple[str, ...] = (),
              dropped: tuple[str, ...] = (), limits: list[int] | None = None) -> dict[str, Any]:
    """Every proposal with its place, its state and a reason a person can read. `before` is the first ceiling."""
    ps, c = proposals(serving, with_rise), config()
    order = rank(ps)
    before = set(fund(ps, c["ceilings_minor"]["before"], order)["funded"])
    f = fund(ps, ceiling, order, limits, pinned, dropped)
    got, rows = set(f["funded"]), []
    for place, k in enumerate(order, 1):
        p = ps[k]
        if k in got:
            state = "funded"
            why = ("A mandatory control. It is funded first." if p["mandatory"] else
                   "The committee put it in front of the ranking." if k in pinned else
                   f"Place {place} on the list, and it fits.")
        elif k in f["blocked"]:
            state = "blocked"
            why = f"It needs {p['needs']} ({ps[p['needs']]['name']}), which got no money."
        elif k in f["late"]:
            state, short = "cancelled" if p["started"] else "deferred", "money" if f["why"].get(k) == "money" else "engineer-weeks"
            why = f"It needs {p['needs']}. That one got its money, and then not enough {short} was left for this one."
        elif k in dropped:
            state, why = "cancelled" if p["started"] else "deferred", "The committee took it out."
        else:
            state = "cancelled" if p["started"] else "deferred"
            short = "not enough money is left when the list reaches it" if f["why"].get(k) == "money" else (
                f"{p['division_name']} has too few engineer-weeks left")
            why = f"Place {place}, and {short}."
        if state == "cancelled":
            gone = c["written_off"].get(k)
            why += " Work had started. Nobody has said what it cost so far." if gone is None else f" Work had started, so {fmt(gone, 0)} is written off."
        rows.append({**{x: p[x] for x in ("id", "name", "division_name", "cost_minor", "run_minor", "benefit_minor",
                                          "net_minor", "npv_minor", "payback_months", "irr_bp", "fit", "ready", "risk",
                                          "weeks", "needs", "mandatory", "started", "serving", "chosen_by_author")},
                     "score_x100": whole(score(p) * 100), "rank": place, "state": state, "why": why,
                     "funded_before_the_cut": k in before})

    def add(field: str) -> int:
        return sum(ps[k][field] for k in got)
    count = {s: sum(r["state"] == s for r in rows) for s in ("funded", "blocked", "cancelled", "deferred")}
    return {"ceiling_minor": ceiling, "asked_minor": sum(p["cost_minor"] for p in ps.values()), "rows": rows, "count": count,
            "funded_minor": add("cost_minor"), "left_minor": f["left_minor"], "net_minor": add("net_minor"),
            "npv_minor": add("npv_minor"), "with_price_rise": with_rise,
            "loses": [r["id"] for r in rows if r["funded_before_the_cut"] and r["state"] != "funded"],
            "gains": [r["id"] for r in rows if not r["funded_before_the_cut"] and r["state"] == "funded"],
            "weeks_left": {d["name"]: n for d, n in zip(c["divisions"], f["weeks_left"], strict=True)}, "label": PROJECTED}


def without_controls(v: dict[str, Any]) -> list[str]:
    return [r["id"] for r in v["rows"] if r["mandatory"] and r["state"] != "funded"]


def best_by_value(serving: dict[str, Any], ceiling: int, without: tuple[str, ...] = ()) -> dict[str, Any]:
    """The list with the highest five-year value for the same money, with every mandatory control. It is a reference line:
    the rule does not choose it. An exact search over the money; the engineer-weeks are checked at the end."""
    ps, limits = proposals(serving), weeks()
    fixed = [k for k in ps if ps[k]["mandatory"]]
    free = [k for k in ps if k not in fixed and k not in without]
    step = math.gcd(ceiling, *(p["cost_minor"] for p in ps.values()))
    room = (ceiling - sum(ps[k]["cost_minor"] for k in fixed)) // step
    best: list[tuple[int, tuple[str, ...]]] = [(0, ())] * (room + 1)
    for root in (k for k in free if not ps[k]["needs"]):
        sets: list[tuple[str, ...]] = [(root,)]
        for child in (k for k in free if ps[k]["needs"] == root):
            sets += [(*x, child) for x in sets]
        options = [(sum(ps[k]["cost_minor"] for k in x) // step, sum(ps[k]["npv_minor"] for k in x), x) for x in sets]
        best = [max([best[n], *((best[n - cost][0] + value, best[n - cost][1] + x) for cost, value, x in options if cost <= n)],
                    key=lambda o: (o[0], -len(o[1]))) for n in range(room + 1)]
    ids = sorted((*fixed, *best[room][1]))
    used = [sum(ps[k]["weeks"] for k in ids if ps[k]["division"] == d) for d in range(len(limits))]
    if any(a > b for a, b in zip(used, limits, strict=True)):
        raise ValueError("the best list by value needs more engineer-weeks than there are")
    rule = portfolio(serving, ceiling)

    def add(field: str) -> int:
        return sum(ps[k][field] for k in ids)
    return {"ids": ids, "funded": len(ids), "funded_minor": add("cost_minor"), "net_minor": add("net_minor"), "npv_minor": add("npv_minor"),
            "npv_change_minor": add("npv_minor") - rule["npv_minor"], "left_out_on_purpose": list(without), "label": PROJECTED}


def below_zero(v: dict[str, Any]) -> list[dict[str, Any]]:
    """Funded by points, although the money does not come back in five years. Mandatory controls are left aside."""
    return [{k: r[k] for k in ("id", "name", "rank", "npv_minor")} for r in v["rows"] if r["state"] == "funded" and r["npv_minor"] < 0 and not r["mandatory"]]


def needed_first(serving: dict[str, Any], ceiling: int, blocked: str) -> dict[str, Any]:
    """The other way to spend the same money: the blocked proposal and what it needs go first, then the list. The rule
    does not choose this. It is worked out so that nobody has to ask what the rule costs."""
    a, needs = portfolio(serving, ceiling), proposals(serving)[blocked]["needs"]
    b = portfolio(serving, ceiling, pinned=(needs, blocked))
    after = {r["id"]: r for r in b["rows"]}
    stops = [{k: r[k] for k in ("id", "name", "rank", "cost_minor")} for r in a["rows"]
             if r["state"] == "funded" and after[r["id"]]["state"] != "funded"]
    return {"first": [needs, blocked], "possible": after[blocked]["state"] == "funded", "stops": stops, "funded": b["count"]["funded"],
            "funded_minor": b["funded_minor"], "net_minor": b["net_minor"], "npv_minor": b["npv_minor"],
            "npv_change_minor": b["npv_minor"] - a["npv_minor"], "net_change_minor": b["net_minor"] - a["net_minor"]}


def fewer_people(serving: dict[str, Any], division: int, engineer_weeks: int, ceiling: int) -> dict[str, Any]:
    """What a hiring limit in one division stops, by name."""
    number(division, 0, len(config()["divisions"]) - 1, "division")
    number(engineer_weeks, 0, 5_000, "engineer_weeks")
    limits = weeks()
    limits[division] = engineer_weeks
    a, b = portfolio(serving, ceiling), portfolio(serving, ceiling, limits=limits)
    old, new = ({r["id"]: r for r in x["rows"]} for x in (a, b))

    def named(ks: list[str]) -> list[dict[str, str]]:
        return [{"id": k, "name": new[k]["name"], "why": new[k]["why"]} for k in ks]
    return {"division": config()["divisions"][division]["name"], "engineer_weeks": engineer_weeks, "ceiling_minor": ceiling,
            "stops": named([k for k in old if old[k]["state"] == "funded" and new[k]["state"] != "funded"]),
            "starts": named([k for k in old if old[k]["state"] != "funded" and new[k]["state"] == "funded"]), "label": PROJECTED}


def other_weights(serving: dict[str, Any]) -> list[dict[str, Any]]:
    """The same cut under other weights. It shows what depends on the author's taste."""
    ps, c, out = proposals(serving), config(), []
    for w in [c["weights"], *c["other_weights"]]:
        order = rank(ps, w)
        hi, lo = (fund(ps, c["ceilings_minor"][k], order) for k in ("before", "after"))
        lost = [k for k in hi["funded"] if k not in lo["funded"]]
        out.append({"weights": w, "funded": len(lo["funded"]), "place_of_P-06": order.index("P-06") + 1, "blocked": lo["blocked"],
                    "cancelled": [k for k in lost if ps[k]["started"] and k not in lo["blocked"]]})
    return out


def roadmap(serving: dict[str, Any], ceiling: int) -> dict[str, Any]:
    """Later years, if the same money comes each year and nothing else changes. Cancelled work does not come back."""
    ps = proposals(serving)
    first = portfolio(serving, ceiling)
    out = tuple(r["id"] for r in first["rows"] if r["state"] == "cancelled")
    done, years = tuple(r["id"] for r in first["rows"] if r["state"] == "funded"), []
    years.append({"year": 1, "starts": list(done), "cost_minor": first["funded_minor"]})
    for y in range(2, config()["years"] + 1):
        f = fund(ps, ceiling, dropped=out, done=done)
        years.append({"year": y, "starts": f["funded"], "cost_minor": sum(ps[k]["cost_minor"] for k in f["funded"])})
        done += tuple(f["funded"])
    return {"years": years, "never": [k for k in ps if k not in done], "cancelled": list(out), "label": PROJECTED,
            "names": {k: p["name"] for k, p in ps.items()}}
