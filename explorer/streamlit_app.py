"""Board Results Explorer: the saved results of Stage 30, read-only.

It reads committed files in `reports/stage-30/` and `exports/stage-30/`, the same ones the read-only snapshot is built
from. It calls no AI model, needs no key, runs no test and saves nothing. Run it:

    python -m pip install -r explorer/requirements.txt
    python -m streamlit run explorer/streamlit_app.py

Fictional company. The divisions, the invoices and the company to buy are made up. The board is simulated.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from explorer import figures as fx  # noqa: E402
from explorer.parts import decision, evidence_tab, footer, headline, md, rows, table, when  # noqa: E402

BOARD = fx.report("board")
TOTALS = BOARD["headlines"]


def shown(value: Any, unit: str) -> str:
    return "not available" if value is None else fx.money(value) if unit == "money" else f"{value:,}"


def total(h: dict[str, Any]) -> str:
    return shown(h["value"], h["unit"]) + (f" of {h['of']:,}" if h["of"] is not None else "")


def answer_tab(figures: list[fx.Figure]) -> None:
    say = (
        "The cut makes this year better and the next five years worse. The simulated CFO disagrees with looking at "
        "one year only."
    )
    st.warning(md(f"**Fund 30 proposals, and know the price.** {say}"))
    headline(figures, "answer")
    st.subheader("What the page asks for")
    table(
        [
            {
                "Do": i["action"],
                "What": i["what"],
                "Amount": fx.money(i["amount_minor"]) if i["amount_minor"] is not None else "",
                "Up for approval": "yes" if i["can_decide"] else "no",
                "Why not": i["why_not"] or "",
                "Until": i["until"] or "",
                "Owner": i["owner"],
            }
            for i in BOARD["items"]
        ]
    )
    st.subheader("The four recommendations")
    decisions = fx.records("decisions")
    replaced = {d["supersedes"] for d in decisions}
    for d in decisions:
        if f"{d['decision_id']}@v{d['version']}" in replaced:
            continue  # an older version stays in the export, and only its replacement is shown
        with st.expander(md(f"{d['question']} {d['recommendation']}")):
            decision(d)
    st.caption(
        "Drafted by an AI assistant and approved by Vamsi on 2026-12-27. The board and the people who disagree are "
        "simulated. Dates follow a simulated calendar, in 2027."
    )


def shocks_tab(figures: list[fx.Figure]) -> None:
    cases = fx.report("combined_shock")["cases"]
    names = [x[0] for x in cases[0]["lines"]]
    parts = [{"Part": n} | {c["name"]: fx.money(c["lines"][i][1]) for c in cases} for i, n in enumerate(names)]
    parts.append({"Part": "Outlook for the year"} | {c["name"]: fx.money(c["outlook_minor"]) for c in cases})
    parts.append({"Part": "Value over five years"} | {c["name"]: fx.money(c["five_year_minor"]) for c in cases})
    st.table([{md(k): md(v) for k, v in p.items()} for p in parts])
    for c in cases:
        st.caption(md(f"{c['name']}: {c['note']}."))
    rows(figures, "shocks")


def records_tab(figures: list[fx.Figure]) -> None:
    rows(figures, "records")
    pick = st.selectbox("Open a total", list(TOTALS), format_func=lambda k: TOTALS[k]["title"], key="total")
    h = TOTALS[pick]
    st.markdown(md(f"**{h['title']}: {total(h)}**  \n{h['label']}. {h['note']}"))
    table(
        [
            {
                "Stage": r["stage"],
                "Record": r["record_id"],
                "What": r["what"],
                "Amount": shown(r["amount"], h["unit"]),
                "Known how": r["status"],
                "Evidence": r["evidence_id"],
                "File": r["file"],
            }
            for r in h["rows"]
        ]
    )
    st.caption(f"{len(h['rows'])} records. State: {h['state']}. That says the records add up, not that they are true.")


def challenge_tab(figures: list[fx.Figure]) -> None:
    story = fx.report("story")
    rows(figures, "challenge")
    st.subheader("Three approvals that had to be refused")
    st.table(
        [
            {"Who tried": "The Chief AI Officer, on the own page", "The app said": story["own_approval"]},
            {"Who tried": "The board, during the challenge", "The app said": story["approval_during_the_challenge"]},
            {"Who tried": "The board, on the old version", "The app said": story["approval_of_the_old_version"]},
        ]
    )
    st.caption("A scripted run, with simulated people. Version 2 was approved, and version 1 stays readable.")


def crisis_tab(figures: list[fx.Figure]) -> None:
    x = fx.report("crisis_and_purchase")
    buy = x["acquisition"]
    rows(figures, "crisis")
    st.subheader("The crisis comes first")
    st.markdown(md(f"**{x['crisis']['what']}.** {x['start_during_the_crisis']}"))
    table(
        [
            {
                "To": m["audience"],
                "What we know": m["known"],
                "What we do not know": m["unknown"],
                "Next message": when(m["next_at"]),
            }
            for m in x["crisis"]["messages"]
        ]
    )
    st.caption("The app sends nothing. These messages are part of the scripted run.")
    st.subheader(f"The purchase: {buy['answer'].lower()}")
    table(
        [
            {"Way": o["name"], "Cost": o["cost"], "People": o["people"], "Rights": o["rights"], "Risk": o["debt"]}
            for o in buy["options"]
        ]
    )
    st.markdown("\n".join(f"- Still open: {q['text']}." for q in buy["open"]))


def automation_tab(figures: list[fx.Figure]) -> None:
    x = fx.report("automation")
    rows(figures, "automation")
    st.markdown(md(f"**Instead:** {x['instead']}"))
    table([{"Stage": r["stage"], "Reason": r["text"], "Evidence": ", ".join(r["evidence_ids"])} for r in x["reasons"]])
    st.markdown("**What has to change before anybody asks again**\n" + "\n".join(f"- {t}." for t in x["to_reopen"]))
    st.caption("Stages 22 and 29 share one test, and it is about another system, the payment assistant.")


def gaps_tab(figures: list[fx.Figure]) -> None:
    rows(figures, "gaps")
    table([{"Stage": g["stage"], "Kind": g["kind"], "What is missing or wrong": g["text"]} for g in BOARD["gaps"]])


def checks_tab(figures: list[fx.Figure]) -> None:
    rows(figures, "checks")
    audit = fx.report("audit")
    table([{"Check": c["what"], "Result": c["result"]} for c in audit["checks"]])
    st.caption(audit["note"])
    for r in fx.report("scenarios_observed")["results"]:
        st.markdown(md(f"**Scenario {r['scenario']}, {r['name']}.** What to do: {r['recovery']}"))
    st.caption("Not measured yet: the speed of the pages, and whether a real board could use them.")


def main() -> None:
    st.set_page_config(page_title="Board Results Explorer", page_icon="📊", layout="wide")
    st.title("Board Results Explorer")
    st.markdown(
        "The money for AI falls by 30% and the price of the outside model rises by 75%. What should the board fund, "
        "pause or retire? These are the **saved results**. Nothing runs here, and every headline figure has a "
        "**Source** button."
    )
    st.info(
        "**Fictional company, synthetic data. This page calls no AI model.** The figures of the divisions, the "
        "invoices and the company to buy are made up. The board, the executives and their approvals are simulated, "
        "and none of these roles is part of anybody's employment history. The board office app itself runs on one "
        "computer and is not hosted."
    )
    figures = fx.load()
    tabs = st.tabs([*fx.GROUPS.values(), "Evidence"])
    shows = (
        answer_tab,
        shocks_tab,
        records_tab,
        challenge_tab,
        crisis_tab,
        automation_tab,
        gaps_tab,
        checks_tab,
        evidence_tab,
    )
    for tab, show in zip(tabs, shows, strict=True):
        with tab:
            show(figures)
    footer()


main()
