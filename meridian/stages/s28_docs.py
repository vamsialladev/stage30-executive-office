"""The decision evidence of Stage 28, written from the saved results: `python -m meridian.stages.s28_docs`.

A test compares the files with the results, so a figure in them cannot go out of date unnoticed."""

from __future__ import annotations

import json
from typing import Any

from meridian import paths
from meridian.core.money import fmt
from meridian.stages.s28_config import config, event_types

FOLDER = paths.ROOT / "docs" / "stages" / "28"
NOTE = "> Independent case study on a fictional company. All data is synthetic. People and approvals are simulated.\n"
LATER = ("**Later:** real models were asked the same question on 2026-12-27, and that changed or added to the advice: "
         "[what they did](REAL_MODEL_RUN.md). This page shows the result from before that run.\n")


def row(*cells: Any) -> str:
    return "| " + " | ".join(str(c) for c in cells) + " |\n"


def head(*cells: str) -> str:
    return row(*cells) + "|" + "---|" * len(cells) + "\n"


def dictionary() -> str:
    names = {k: v["name"] for k, v in config()["divisions"].items()}
    out = f"# Event dictionary\n\n{NOTE}\nOne list for four divisions. An event that is not here, belongs to another "
    out += "division or lacks a field is refused.\n\n" + head("Event", "What happened", "Who may use it", "Must hold")
    for k, e in event_types().items():
        out += row(f"`{k}`", e["means"], ", ".join(names[d] for d in e["divisions"]),
                   ", ".join(f"`{x}`" for x in e["required"]))
    return out


def baselines(c: dict[str, Any], surge: dict[str, Any]) -> str:
    out = f"# Baselines\n\n{NOTE}\n{LATER}\n**{c['summary']['text']}**\n\n{config()['choice_rule']['note']}\n"
    for key in ("loyalty", "invoices"):
        x = c[key]
        out += f"\n## {x['question']}\n\n" + head("Option", "Cases", "Right", "Wrong", "To a person")
        for o in x["options"]:
            out += row(o["name"], o["cases"], o["right"], o["wrong"], o["to_a_person"])
        out += f"\nWinner: **{x['winner'] or 'none'}**. {x['why']}\n"
    out += ("\nThe loyalty options got the same held-out cases. For invoices the tolerance is the policy itself, so it "
            "could not lose. That table only shows what a stricter rule would cost.\n")
    d, s = c["demand"], c["stock"]
    out += f"\n## {d['question']}\n\n" + head(
        "Option", "Units wrong, weeks used to choose", "Units wrong, final 26 weeks")
    for o in d["options"]:
        out += row(o["name"], f"{o['selection_error']:,}", f"{o['final_error']:,}")
    out += f"\n{d['units_sold']:,} units were sold in the final weeks. Winner: **{d['winner']}**.\n"
    out += f"\n## {s['question']}\n\n" + head(
        "Option", "Units short", "Units left over", "Cost (projected)",
        *(f"{k}: demand not met" for k in s["units_wanted"]))
    for o in s["options"]:
        out += row(o["name"], f"{o['short_units']:,}", f"{o['left_units']:,}", fmt(o["cost_minor"], 0),
                   *(f"{v / 100:.1f}%" for v in o["short_bp_by_store"].values()))
    out += f"\nWinner on cost: **{s['winner']}**. The memo advises against it, because of who pays for it.\n"
    out += "\n## Three times the work for five days (projected)\n\n" + head(
        "Division", "Normal day", "Capacity", "Waiting after five days", "Urgent work waiting", "Days to catch up")
    for k, x in surge.items():
        if k != "label":
            out += row(x["division"], x["per_day"], x["capacity"], f"{x['peak_backlog']:,}",
                       f"{x['high_impact_waiting']:.0f}", x["days_to_clear"])
    return out


def memos(ds: list[dict[str, Any]]) -> str:
    out = f"# Four decision memos\n\n{NOTE}\n{LATER}\n**Status: {ds[0]['approval_status']}**\n"
    for d in ds:
        out += f"\n## {d['decision_id']}: {d['question']}\n\n**{d['recommendation']}** {d['rationale']}\n\n"
        out += head("Option", "Decision", "Why")
        for a in d["alternatives"]:
            out += row(a["name"], "Chosen" if a["chosen"] else "Not chosen", a["reason"])
        out += f"\n- **Disagreement (simulated):** {d['dissent']}\n- **For customers:** {d['customer_impact']}\n"
        out += f"- **We go back if:** {d['rollback_trigger']}\n"
        out += f"- **Who:** recommended by {d['recommender']}, decided by {d['approver']}, run by {d['operator']}\n"
        out += f"- **Evidence:** {', '.join(d['evidence_ids'])}. Review on {d['review_date']}\n"
    return out


def build() -> dict[str, str]:
    def load(folder: Any, name: str) -> Any:
        return json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))
    rep = paths.reports(28)
    return {"EVENT_DICTIONARY.md": dictionary(),
            "BASELINES.md": baselines(load(rep, "comparisons"), load(rep, "surge")),
            "DECISION_MEMOS.md": memos(load(paths.exports(28), "decisions")["records"])}


def main() -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    for name, text in build().items():
        (FOLDER / name).write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote docs/stages/28/{name}")


if __name__ == "__main__":
    main()
