"""The decision evidence of Stage 30, written from the saved results: `python -m meridian.stages.s30_docs`.

A test compares the files with the results, so a figure in them cannot go out of date unnoticed."""

from __future__ import annotations

import json
from typing import Any

from meridian import paths
from meridian.stages.s22_config import check_claims
from meridian.stages.s28_docs import head, row
from meridian.stages.s30_board import in_case
from meridian.stages.s30_decisions import usd
from meridian.stages.s30_inputs import DISCLOSURE, NOT_A_JOB

FOLDER = paths.ROOT / "docs" / "stages" / "30"
NOTE = f"> Independent case study on a fictional company. All data is synthetic. {DISCLOSURE}\n>\n> **{NOT_A_JOB}**\n"
ACTIONS = (("fund", "Fund"), ("pause", "Pause"), ("retire", "Retire"))


def shown(h: dict[str, Any]) -> str:
    if h["value"] is None:
        return "not available"
    if h["unit"] == "money":
        return usd(h["value"])
    return f"{h['value']:,} of {h['of']:,}" if h["of"] is not None else f"{h['value']:,}"


def status(ds: list[dict[str, Any]]) -> str:
    return f"**Status: {ds[0]['approval_status']}**\n"


def decision(d: dict[str, Any], title: str | None = None) -> str:
    out = f"\n## {title or d['decision_id'] + ': ' + d['question']}\n\n**{d['recommendation']}** {d['rationale']}\n\n" + head("Option", "Decision", "Why")
    for a in d["alternatives"]:
        out += row(a["name"], "Chosen" if a["chosen"] else "Not chosen", a["reason"])
    return out + (f"\n- **Disagreement (simulated):** {d['dissent']}\n- **For customers:** {d['customer_impact']}\n- **We go back if:** {d['rollback_trigger']}\n"
                  f"- **Who:** recommended by {d['recommender']}, to be decided by {d['approver']}, run by {d['operator']}, appeals to {d['appeal_owner']}\n"
                  f"- **Evidence:** {', '.join(d['evidence_ids'])}. Review on {d['review_date']}. Ends {d['expiry'][:10]}\n")


def gaps(rows: list[dict[str, Any]]) -> str:
    out = head("What", "Stage", "In words")
    for g in rows:
        out += row(g["kind"], g["stage"], g["text"])
    return out


def board_paper(ds: list[dict[str, Any]], b: dict[str, Any], c: dict[str, Any], packs: list[dict[str, Any]]) -> str:
    last, h = packs[-1], b["headlines"]
    out = (f"# Board paper: fund, pause or retire\n\n{NOTE}\n{status(ds)}\nPage version {last['version']}, dataset `{last['dataset_id']}`. Reading time: two minutes.\n\n## The recommendation\n\n{last['recommendation']}\n\n"
           f"## Who disagrees\n\n{last['dissent']}\n\n## The numbers\n\n" + head("", "Before", "The cut alone", "After both shocks", "Stop all AI spending"))
    out += row("Outlook, one year", *(usd(x["outlook_minor"]) for x in c["cases"])) + row("Value over five years at 10%", *(usd(x["five_year_minor"]) for x in c["cases"]))
    out += (f"\nThe two shocks are a cut of the money for change from $50,000,000 to $35,000,000, and a price rise of 75% at the vendor of the outside AI model. The price rise is one entry in one ledger, "
            f"{', '.join(c['price_rise_entries'])}. If two stages had each counted it, the outlook would say {usd(c['if_counted_twice_minor'])}.\n\n## Line by line\n\n" + head("", "What", "Money", "Rests on", "Up for approval"))
    for key, name in ACTIONS:
        for i in (i for i in b["items"] if i["action"] == key):
            out += row(name, i["what"], usd(i["amount_minor"]) if i["amount_minor"] is not None else "", i["decision_id"], "yes" if i["can_decide"] else f"**no.** {i['why_not']}")
    good = sum(v["state"] == "integrated" for v in h.values())
    return out + f"\n## What is missing or failed\n\n{good} of {len(h)} headlines are fully integrated. These {len(b['gaps'])} gaps stand on every page of the app, whatever role you choose.\n\n" + gaps(b["gaps"])


def reconciliation(ds: list[dict[str, Any]], b: dict[str, Any], c: dict[str, Any], d: dict[str, Any], t: dict[str, Any]) -> str:
    g, h = d["group"], b["headlines"]
    out = f"# CFO reconciliation: from the records to the headline\n\n{NOTE}\n{status(ds)}\n## Four divisions\n\nThe divisions charge each other {usd(g['charged_minor'])}. The other division pays the same amount, so the group does not earn it.\n\n"
    out += head("Division", "Sales outside", "Charges to others", "Outside costs", "Pays to others", "Result")
    for x in d["rows"]:
        out += row(x["name"], usd(x["revenue_minor"]), usd(x["charged_minor"]), usd(x["expense_minor"]), usd(x["paid_minor"]), usd(x["result_minor"]))
    out += row("**Group**", f"**{usd(g['revenue_minor'])}**", "left out", usd(g["expense_minor"]), "left out", f"**{usd(g['result_minor'])}**")
    out += (f"\nIf somebody added the charges, the sales would look like {usd(d['wrong_if_added_minor'])}. If the other side did not book a charge, the app names the charge and shows no group result.\n\n"
            "## Four cases for one year\n\n" + head("", *(x["name"] for x in c["cases"])))
    for n, (name, _) in enumerate(c["cases"][0]["lines"]):
        out += row(name, *(usd(x["lines"][n][1]) for x in c["cases"]))
    out += row("**Outlook for the year**", *(f"**{usd(x['outlook_minor'])}**" for x in c["cases"])) + row("Value over five years at 10%", *(usd(x["five_year_minor"]) for x in c["cases"]))
    out += (f"\n**The year looks better and the five years look worse.** The outlook rises by {usd(c['change_minor'])}: {usd(c['year_from_the_cut_minor'])} more from the cut, because less is spent, and {usd(-c['year_from_the_rise_minor'])} less from the price rise. The five-year value falls by {usd(-c['five_year_change_minor'])}: "
            f"{usd(-c['five_year_from_the_cut_minor'])} from the cut and {usd(-c['five_year_from_the_rise_minor'])} from the price rise. The money for change is spent once, and the outlook counts a full year of benefit from the first day, which is generous. "
            "The cash of the pilot is a model.\n\n## Every headline\n\n" + head("", "Headline", "Value", "Records", "State", "Label"))
    for k, x in h.items():
        out += row(k, x["title"], shown(x), len(x["rows"]), x["state"], x["label"])
    x, s = h["H-09"], t["savings_before_minor"]
    out += (f"\n## The saving that was withdrawn\n\nThree invoices made {usd(s)}. The board challenged one. The CFO found that it belongs to another year and withdrew it, and the total is now {usd(t['savings_after_minor'])}. "
            "The invoice stays on record:\n\n" + head("Entry", "Benefit", "Amount", "What", "Why it does not count"))
    for y in x["left_out"]:
        out += row(y["entry_id"], y["benefit_id"], usd(y["amount_minor"]), y["process"], y["reason"])
    return out + "\nThe total was worked out three more times and came out the same each time. A test does it after a restart too.\n"


def log(ds: list[dict[str, Any]], packs: list[dict[str, Any]], t: dict[str, Any]) -> str:
    out = f"# Decision log\n\n{NOTE}\n{status(ds)}\n## Versions of the board page\n\n" + head("Version", "State", "Dataset", "Cost avoided, with an invoice", "Integrated")
    for p in packs:
        saved = next(h for h in p["headlines"] if h["id"] == "H-09")
        out += row(p["version"], p["state"], f"`{p['dataset_id']}`", shown(saved), "yes" if p["integrated"] else "no")
    out += ("\n## What was tried and refused\n\n" + head("Try", "Answer of the app") + row("The Chief AI Officer approves their own page", t["own_approval"]) + row(f"The board approves version {t['first']} while its challenge waits", t["approval_during_the_challenge"])
            + row(f"The board approves version {t['first']} after the saving was withdrawn", t["approval_of_the_old_version"]))
    seen = 0
    for d in ds:
        if d["decision_id"] == "DEC-300001":
            seen += 1
            out += decision(d, f"DEC-300001, version {seen}: {d['question']}")
        else:
            out += decision(d)
    return out


def crisis(ds: list[dict[str, Any]], x: dict[str, Any], auto: dict[str, Any]) -> str:
    c, a = x["crisis"], x["acquisition"]
    out = (f"# First a crisis, then a company to buy\n\n{NOTE}\n{status(ds)}\n## The first day\n\n{c['what']}. The payments operations manager (simulated) leads, and the {c['deputy'][0].lower()}{c['deputy'][1:]} is the deputy.\n\n"
           "What three stages already knew:\n\n" + "".join(f"- {f}.\n" for f in x["facts"]) + "\nEach message says what is known, what is not known, and when the next one comes.\n\n" + head("To", "Known", "Not known", "Next message"))
    for m in c["messages"]:
        out += row(m["audience"], m["known"], m["unknown"], m["next_at"].replace("T", " ")[:16])
    out += (f"\nNobody can close the crisis before staff, customers and the board have a message. The integration team tried to start on the same day. The app said: \"{x['start_during_the_crisis']}\" Afterwards it still said no, because three "
            f"questions are open.\n\n## A company to buy\n\n{a['company']} has {a['engineers']} engineers and three critical services. **{a['answer']}.**\n\n" + head("", *(o["name"] for o in a["options"])))
    for key, name in (("rights", "Who owns the software"), ("debt", "Old problems"), ("cost", "Cost"), ("people", "People"), ("vendor", "Suppliers")):
        out += row(name, *(o[key] for o in a["options"]))
    out += "\nOpen questions. Somebody has to answer each one before any integration work starts:\n\n" + "".join(f"{n}. {o['text']}.\n" for n, o in enumerate(a["open"], 1))
    out += "\n## The first 100 days, if the answer is yes\n\n" + head("Day", "Date", "What", "Owner")
    for p in a["plan"]:
        out += row(p["day"], p["date"], p["what"], p["owner"])
    out += f"\n## \"Let the agent pay refunds alone\"\n\nThe answer is **{auto['answer']}**, and Stage 24 gives the direct reason. Stages 22 and 29 share one test, and it is about another system, the payment assistant:\n\n" + "".join(f"- **Stage {r['stage']}:** {r['text']}.\n" for r in auto["reasons"])
    out += f"\nInstead: {auto['instead']} We look again when all of this is true:\n\n" + "".join(f"- {r}.\n" for r in auto["to_reopen"]) + "\n## Leaving a system\n\n" + head("System", "Last day", "Owner of the change", "Why")
    for r in x["retirements"]:
        out += row(f"{r['name']} ({r['asset_id']})", r["until"], r["owner"], r["reason"])
    return out


def annual(ds: list[dict[str, Any]], b: dict[str, Any], c: dict[str, Any], watch: list[dict[str, Any]], audit: dict[str, Any]) -> str:
    h, y = b["headlines"], in_case(c, "both")
    out = f"# Annual report of the AI office, short\n\n{NOTE}\n{status(ds)}\n## What nine case studies show together\n\n" + head("Question", "Answer", "From")
    for k, q in (("H-14", "Do the daily problems get solved?"), ("H-11", "Was a refund paid twice?"), ("H-16", "Did the forbidden steps fail?"), ("H-12", "Did the review refuse a version?"),
                 ("H-15", "Does the product earn its keep?"), ("H-10", "How many seats are in the plan?"), ("H-13", "Do the old and the new loyalty service agree?")):
        names = ", ".join(f"Stage {n}" for n in h[k]["stages"])
        out += row(q, f"{h[k]['title']}: {shown(h[k])}", names + (" (stand-in, SIMULATED ONLY)" if h[k]["state"] == "simulated input" else ""))
    out += (f"\n## Money\n\nThe outlook is {usd(y['outlook_minor'])} for the year, and the funded proposals are worth {usd(y['five_year_minor'])} over five years. Both are projections on made-up inputs. Cost avoided with an invoice: {shown(h['H-09'])}. "
            "No dollar of the hotel pilot is verified yet.\n\n## By division\n\n" + head("Division", "Yearly benefit in a model", "Cost avoided, with an invoice"))
    for name, d in sorted(b["by_division"].items()):
        out += row(name, usd(d["projected_minor"]), usd(d["avoided_minor"]))
    out += "\nThe two columns are never added.\n\n## Rules and research we watch\n\n" + head("Kind", "What", "Last looked at", "Look again")
    for w in watch:
        out += row(w["kind"], w["what"], w["seen_on"], w["review_by"])
    n = audit["count"]
    out += (f"\n## The local audit\n\n`python -m meridian audit` ran {len(audit['checks'])} checks: {n['ok']} are fine, {n['gap']} have gaps and {n['failed']} failed. {audit['note']}\n\n" + head("Check", "Result", "What it means"))
    for k in audit["checks"]:
        out += row(k["check"].replace("_", " "), k["result"], k["what"])
    return out


def build() -> dict[str, str]:
    def load(name: str) -> Any:
        return json.loads((paths.reports(30) / f"{name}.json").read_text(encoding="utf-8"))

    def published(name: str) -> list[dict[str, Any]]:
        return json.loads((paths.exports(30) / f"{name}.json").read_text(encoding="utf-8"))["records"]
    ds, packs, b, c, d, t = published("decisions"), published("board_pack"), load("board"), load("combined_shock"), load("divisions"), load("story")
    b["by_division"] = d["by_division"]
    out = {"BOARD_PAPER.md": board_paper(ds, b, c, packs), "CFO_RECONCILIATION.md": reconciliation(ds, b, c, d, t), "DECISION_LOG.md": log(ds, packs, t),
           "CRISIS_AND_PURCHASE.md": crisis(ds, load("crisis_and_purchase"), load("automation")), "ANNUAL_REPORT.md": annual(ds, b, c, load("watch_list")["rows"], load("audit"))}
    for text in out.values():
        check_claims(text)
    return out


def main() -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    for name, text in build().items():
        (FOLDER / name).write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote docs/stages/30/{name}")


if __name__ == "__main__":
    main()
