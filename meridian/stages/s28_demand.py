"""Demand and scarce stock. A forecast may only read weeks that were over when it was made, and the code enforces it."""

from __future__ import annotations

from typing import Any

from meridian.stages.s28_config import config


class LookAhead(ValueError):
    """The forecast tried to read a week that was not over yet."""


class Past:
    """The sales known when the forecast for `week` was made, `lead` weeks earlier."""

    def __init__(self, sales: list[int], week: int, lead: int):
        self._sales, self.known = sales, week - lead

    def __getitem__(self, week: int) -> int:
        if not 0 <= week <= self.known:
            raise LookAhead(f"week {week} was not known: the last known week is {self.known}")
        return self._sales[week]

    def total(self, first: int, last: int) -> int:
        return sum(self[w] for w in range(first, last + 1))


def last_year(past: Past, week: int) -> int:
    """The baseline: the same week a year earlier."""
    return past[week - config()["demand"]["season"]]


def last_year_and_trend(past: Past, week: int) -> int:
    """Last year's week, scaled by how the latest 26 known weeks compare with the same weeks a year before."""
    season, last = config()["demand"]["season"], past.known
    now, before = past.total(last - 25, last), past.total(last - 25 - season, last - season)
    return round(past[week - season] * now / before) if before else past[week - season]


METHODS = {"same week last year": last_year, "last year with trend": last_year_and_trend}


def error(sales: list[int], method: str, weeks: range) -> int:
    """Units wrong in total, over and under added up and never netted."""
    lead = config()["demand"]["lead_weeks"]
    return sum(abs(METHODS[method](Past(sales, w, lead), w) - sales[w]) for w in weeks)


def compare(products: dict[str, list[int]]) -> dict[str, Any]:
    """Chosen on the 26 weeks before the final ones. Reported on the final 26, which had no part in the choice."""
    d = config()["demand"]
    end = d["weeks"] - d["final_weeks"]
    selection, final = range(end - d["selection_weeks"], end), range(end, d["weeks"])
    options = [{"name": m, "selection_error": sum(error(s, m, selection) for s in products.values()),
                "final_error": sum(error(s, m, final) for s in products.values()),
                "by_product": {p: error(s, m, final) for p, s in products.items()}} for m in METHODS]
    sold = sum(sum(s[w] for w in final) for s in products.values())
    chosen = min(options, key=lambda o: o["selection_error"])  # on a tie the first, simpler one stays
    best = min(options, key=lambda o: o["final_error"])
    return {"question": "How much will each product sell?", "measure": "units wrong, over and under added up",
            "options": options, "units_sold": sold, "winner": chosen["name"],
            "simplest_wins": chosen is options[0], "held_up": best is chosen,
            "why": f"{chosen['selection_error']:,} units wrong in the weeks used to choose, "
                   f"{chosen['final_error']:,} in the final weeks, of {sold:,} sold."}


# Stock ----------------------------------------------------------------------------------------------------------

def outcome(allocated: dict[str, int], demand: dict[str, int]) -> dict[str, Any]:
    """Short in one store and left over in another at the same time. One net figure would hide both."""
    short = {s: max(0, demand[s] - allocated[s]) for s in demand}
    left = {s: max(0, allocated[s] - demand[s]) for s in demand}
    return {"short": short, "left_over": left, "short_units": sum(short.values()), "left_units": sum(left.values())}


def split(units: int, weights: dict[str, int]) -> dict[str, int]:
    """Whole units in proportion. What rounding leaves goes to the largest remainders."""
    total = sum(weights.values())
    if not total:
        return dict.fromkeys(weights, 0)
    out = {s: units * w // total for s, w in weights.items()}
    for s in sorted(weights, key=lambda s: (-(units * weights[s] % total), s))[: units - sum(out.values())]:
        out[s] += 1
    return out


def fixed_share(supply: int, wanted: dict[str, int], cfg: dict[str, Any]) -> dict[str, int]:
    return split(supply, {s: x["share_bp"] for s, x in cfg["stores"].items()})


def margin_first(supply: int, wanted: dict[str, int], cfg: dict[str, Any]) -> dict[str, int]:
    """Every store first gets a minimum. The rest goes to the store that earns the most per unit, up to its forecast."""
    floor = {s: w * cfg["minimum_fill_bp"] // 10000 for s, w in wanted.items()}
    if sum(floor.values()) >= supply:
        return split(supply, wanted)
    out, left = dict(floor), supply - sum(floor.values())
    for s in sorted(wanted, key=lambda s: (-cfg["stores"][s]["margin_minor"], s)):
        more = min(left, wanted[s] - out[s])
        out[s], left = out[s] + more, left - more
    return {s: n + x for (s, n), x in zip(out.items(), split(left, wanted).values(), strict=True)} if left else out


RULES = {"fixed shares": fixed_share, "margin first": margin_first}


def expected_by_store(stores: dict[str, list[int]], total: int, week: int) -> dict[str, int]:
    """The product forecast, shared as the stores sold in the latest 26 known weeks."""
    lead = config()["demand"]["lead_weeks"]
    past = {s: Past(x, week, lead) for s, x in stores.items()}
    return split(total, {s: p.total(p.known - 25, p.known) for s, p in past.items()})


def allocate(data: dict[str, Any], method: str) -> dict[str, Any]:
    """Every product in every final week, with 90% of the forecast as supply. The cost is margin lost on units short,
    plus the cost of holding units left over."""
    cfg, d = config()["stock"], config()["demand"]
    weeks, out = range(d["weeks"] - d["final_weeks"], d["weeks"]), []
    totals = {r: {"short_units": 0, "left_units": 0, "lost_margin_minor": 0, "holding_minor": 0,
                  "short_by_store": dict.fromkeys(cfg["stores"], 0)} for r in RULES}
    sold = {s: sum(x[s][w] for x in data["stores"].values() for w in weeks) for s in cfg["stores"]}
    for product, sales in data["products"].items():
        for w in weeks:
            forecast = METHODS[method](Past(sales, w, d["lead_weeks"]), w)
            supply = forecast * cfg["supply_bp_of_forecast"] // 10000
            wanted = expected_by_store(data["stores"][product], forecast, w)
            real = {s: x[w] for s, x in data["stores"][product].items()}
            for name, rule in RULES.items():
                got = rule(supply, wanted, cfg)
                if sum(got.values()) != supply:
                    raise RuntimeError("the allocation does not add up to the supply")
                o, t = outcome(got, real), totals[name]
                t["short_units"] += o["short_units"]
                t["left_units"] += o["left_units"]
                t["lost_margin_minor"] += sum(n * cfg["stores"][s]["margin_minor"] for s, n in o["short"].items())
                t["holding_minor"] += o["left_units"] * cfg["holding_minor_per_unit"]
                for s, n in o["short"].items():
                    t["short_by_store"][s] += n
                if w == weeks[-1]:
                    out.append({"product": product, "week": w, "method": name, "supply": supply, "allocated": got,
                                "forecast": wanted, "sold": real, **o})
    options = [{"name": n, **t, "cost_minor": t["lost_margin_minor"] + t["holding_minor"],
                "short_bp_by_store": {s: round(10000 * t["short_by_store"][s] / sold[s]) for s in sold}}
               for n, t in totals.items()]
    best = min(options, key=lambda o: o["cost_minor"])
    return {"question": "Who gets the stock when there is not enough?",
            "measure": "margin lost on units short plus cost of units left over", "options": options,
            "winner": best["name"], "simplest_wins": best is options[0], "units_wanted": sold, "last_week": out,
            "why": f"{best['short_units']:,} units short and {best['left_units']:,} left over."}
