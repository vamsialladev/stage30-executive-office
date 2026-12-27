"""The four divisions. What one division charges another is income for one and a cost for the other, so the group leaves it out."""

from __future__ import annotations

from typing import Any

from meridian.stages.s30_inputs import config

K = 100_000  # a thousand dollars, in cents


class DoesNotBalance(ValueError):
    """One division billed something that the other did not book. The group total would be wrong."""


def divisions(c: dict[str, Any] | None = None) -> dict[str, Any]:
    c = c or config()
    names = {d["name"] for d in c["divisions"]}
    for x in c["charges"]:
        if x["billed_k"] != x["paid_k"]:
            raise DoesNotBalance(f"{x['id']}: {x['from']} billed ${x['billed_k']:,}k and {x['to']} booked ${x['paid_k']:,}k")
        if x["from"] == x["to"] or not {x["from"], x["to"]} <= names:
            raise DoesNotBalance(f"{x['id']}: a charge goes from one division of the group to another one")
    rows = []
    for d in c["divisions"]:
        charged = sum(x["billed_k"] for x in c["charges"] if x["from"] == d["name"])
        paid = sum(x["paid_k"] for x in c["charges"] if x["to"] == d["name"])
        rows.append({"name": d["name"], "tenant": d["tenant"], "revenue_minor": d["revenue_k"] * K, "charged_minor": charged * K, "expense_minor": d["expense_k"] * K,
                     "paid_minor": paid * K, "result_minor": (d["revenue_k"] + charged - d["expense_k"] - paid) * K})
    total = {k: sum(r[k] for r in rows) for k in ("revenue_minor", "charged_minor", "expense_minor", "paid_minor", "result_minor")}
    if total["result_minor"] != total["revenue_minor"] - total["expense_minor"]:
        raise DoesNotBalance("the internal charges do not cancel out")
    return {"rows": rows, "group": total, "wrong_if_added_minor": total["revenue_minor"] + total["charged_minor"]}


def by_division(rows: list[dict[str, Any]], savings: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    """What the funded proposals should bring each division (a projection), and what an invoice has shown (a fact). Never one sum."""
    out = {d["name"]: {"projected_minor": 0, "avoided_minor": 0} for d in config()["divisions"]}
    for r in rows:
        if r["state"] == "funded":
            out[r["division_name"]]["projected_minor"] += r["benefit_minor"] - r["run_minor"]
    for s in savings:
        if s["counted"]:
            out[s["division"]]["avoided_minor"] += s["amount_minor"]
    return out
