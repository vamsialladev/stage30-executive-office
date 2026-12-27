"""The parts that every tab of the Results Explorer uses: figures with a Source button, tables, decisions, evidence."""

from __future__ import annotations

from typing import Any

import streamlit as st

from explorer import figures as fx

REPO = "https://github.com/vamsialladev/stage30-executive-office"
CASE_STUDY = "https://vamsialla.com/projects/executive-office.html"
COLOURS = {"PASS": "green", "FAIL": "red", "HOLD": "orange"}


def md(text: str) -> str:
    """Streamlit reads a pair of dollar signs as a formula, so every one is escaped."""
    return text.replace("$", r"\$")


def words(code: str | None) -> str:
    return (code or "").replace("_", " ")


def when(ts: str) -> str:
    return ts.replace("T", " ").rstrip("Z")


def table(rows: list[dict[str, Any]]) -> None:
    st.dataframe(rows, hide_index=True, width="stretch")


def source(f: fx.Figure, key: str) -> None:
    with st.popover("Source", key=f"src-{key}-{f.id}"):
        st.markdown(md(f"**{f.label}:** {fx.value(f)}  \n{fx.basis(f)}"))
        st.code("\n".join(f"{x} = {fx.stored(f.file, x)}" for x in f.fields), language=None, wrap_lines=True)
        st.caption("Money is stored in cents, and rates in hundredths of a percent.")
        st.markdown(f"[{f.file}]({REPO}/blob/main/{f.file})")


def rows(figures: list[fx.Figure], group: str) -> None:
    for f in (x for x in figures if x.group == group):
        name, value, result, button = st.columns([5, 2.4, 1.2, 1.4], vertical_alignment="center")
        name.markdown(md(f.label + (f"  \n:gray[{f.note}]" if f.note else "")))
        value.markdown(md(f"**{fx.value(f)}**"))
        result.markdown(f":{COLOURS[f.result]}-badge[{f.result}]" if f.result else "")
        with button:
            source(f, group)


def headline(figures: list[fx.Figure], group: str) -> None:
    main = [f for f in figures if f.group == group]
    for column, f in zip(st.columns(len(main)), main, strict=True):
        with column:
            st.metric(f.label, md(fx.value(f)), help=md(f.note) or None)
            source(f, "top")


def decision(d: dict[str, Any]) -> None:
    """One decision record in full: the options, who disagreed, and what would undo it."""
    st.markdown(md(f"**The question:** {d['question']}"))
    st.markdown(md(d["rationale"]))
    st.table(
        [
            {
                "Option": md(a["name"]),
                "Decision": "Recommended" if a["chosen"] else "Not recommended",
                "Why": md(a["reason"]),
            }
            for a in d["alternatives"]
        ]
    )
    left, right = st.columns(2)
    left.markdown(md(f"**Who disagreed**  \n{d['dissent']}"))
    right.markdown(md(f"**We go back if**  \n{d['rollback_trigger']}"))
    st.markdown(md(f"**Where it stands**  \n{d['approval_status']}"))


def evidence_tab(figures: list[fx.Figure]) -> None:
    left, right = st.columns([3, 2])
    text = left.text_input("Search the figures", key="search")
    groups = right.multiselect("Part", list(fx.GROUPS), format_func=fx.GROUPS.get, key="groups")
    shown = fx.search(figures, text, groups)
    st.caption(f"Showing {len(shown)} of {len(figures)} figures.")
    table(
        [
            {
                "Figure": f.label,
                "Value": fx.value(f),
                "Basis": fx.basis(f),
                "File": f.file,
                "Field": ", ".join(f.fields),
            }
            for f in shown
        ]
    )
    st.subheader("The evidence register")
    table(
        [
            {
                "ID": e["evidence_id"],
                "Method": e["method"],
                "Status": e["status"],
                "Limits": e["limitations"],
                "File": e["artifact"],
            }
            for e in fx.records("evidence")
        ]
    )
    m = fx.data(f"{fx.EXPORTS}/manifest.json")
    st.caption(
        f"Made by revision `{m['code_revision'][:7]}` of the private working repository, with "
        f"`{m['producer_command']}`, seed {m['seed']}."
    )


def footer() -> None:
    st.divider()
    st.caption(
        f"[Case study]({CASE_STUDY}) · [Code and reports]({REPO}) · Read-only: no model, no key, no sign-in. "
        "Built by Vamsi Alla."
    )
