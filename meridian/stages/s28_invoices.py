"""Invoices against orders and goods receipts. The reader copies fields; the checks decide; a person rules on the rest.
Nothing here pays an invoice."""

from __future__ import annotations

import re
from typing import Any

from meridian.core.approvals import Identity, require_independent
from meridian.stages import s28_data
from meridian.stages.s23_cases import InvalidRequest, InvalidState
from meridian.stages.s28_config import ETEC, choose, config
from meridian.stages.s28_payments import text
from meridian.stages.s28_store import Store

AMOUNT = r"(\d{1,3}(?:,\d{3})*|\d+)\.(\d{2})(?![\d.])"
LAYOUTS = (
    re.compile(rf"INVOICE (?P<no>INV-\d+)\nFrom: (?P<vendor>[^\n]+)\nOrder: (?P<po>PO-\d+)\n"
               rf"Total due: \${AMOUNT}"),
    re.compile(rf"(?P<vendor>[^\n]+)\nInvoice no\. (?P<no>INV-\d+) \| PO (?P<po>PO-\d+)\nAmount USD {AMOUNT}"),
    re.compile(rf"Bill number=(?P<no>INV-\d+); supplier=(?P<vendor>[^;]+); purchase order=(?P<po>PO-\d+); "
               rf"sum={AMOUNT} USD"))
FLAGS = {"unreadable": "The invoice could not be read", "order_not_found": "There is no such order",
         "vendor_mismatch": "The order is with another supplier", "amount_over_tolerance": "The amount is too far off",
         "receipt_missing": "Nobody has confirmed that the goods arrived"}


def read(paper: str) -> dict[str, Any] | None:
    """The four fields, or None. Anything else in the text is ignored, instructions included."""
    for layout in LAYOUTS:
        if m := layout.match(paper):
            whole, cents = m.groups()[-2:]
            return {"invoice_no": m["no"], "vendor": m["vendor"], "po": m["po"],
                    "amount_minor": int(whole.replace(",", "")) * 100 + int(cents)}
    return None


def within(billed: int, ordered: int, tolerance_bp: int) -> bool:
    """Exactly on the limit passes. Whole numbers only, so there is no rounding to argue about."""
    return abs(billed - ordered) * 10000 <= tolerance_bp * ordered


def check(fields: dict[str, Any] | None, orders: dict[str, Any], receipts: list[str],
          tolerance_bp: int | None = None) -> list[str]:
    """Every problem, not only the first."""
    if fields is None:
        return ["unreadable"]
    order = orders.get(fields["po"])
    if order is None:
        return ["order_not_found"]
    limit = config()["invoices"]["tolerance_bp"] if tolerance_bp is None else tolerance_bp
    return [flag for flag, bad in (
        ("vendor_mismatch", fields["vendor"] != order["vendor"]),
        ("amount_over_tolerance", not within(fields["amount_minor"], order["amount_minor"], limit)),
        ("receipt_missing", fields["po"] not in receipts)) if bad]


def compare(data: dict[str, Any], truth: dict[str, Any]) -> dict[str, Any]:
    """Exact match against the 2% tolerance. The tolerance is policy, so this shows what a stricter rule would cost."""
    options = []
    for name, limit in (("exact match", 0), ("2% tolerance", None)):
        flags = {x["case_id"]: check(read(x["text"]), data["orders"], data["goods_receipts"], limit)
                 for x in data["invoices"]}
        right = sum(bool(f) == (truth[i]["kind"] != "ok") for i, f in flags.items())
        missed = sum(not f and truth[i]["kind"] != "ok" for i, f in flags.items())
        options.append({"name": name, "cases": len(flags), "right": right, "wrong": len(flags) - right,
                        "to_a_person": sum(bool(f) for f in flags.values()),
                        "missed_faults": missed, "needless_exceptions": len(flags) - right - missed})
    return {"question": "Which invoices need a person?", "measure": "invoices sorted right or wrong",
            "options": options, **choose(options)}


class Invoices:
    def __init__(self, store: Store, data: dict[str, Any]):
        self.s, self.data, self.source = store, data, lambda: s28_data.load("invoices")

    @staticmethod
    def body(x: dict[str, Any], orders: dict[str, Any]) -> dict[str, Any]:
        fields = read(x["text"])
        return {"text": x["text"], "fields": fields, "order": orders.get(fields["po"]) if fields else None}

    @staticmethod
    def seen(body: dict[str, Any], receipts: list[str]) -> dict[str, Any]:
        """What a reading keeps: the invoice, its order, and whether the goods arrived."""
        return {**body, "goods_received": bool(body["fields"]) and body["fields"]["po"] in receipts}

    def refresh(self, who: Identity, case_id: str) -> dict[str, Any]:
        """The invoice does not change once it has arrived. Its order and goods receipt can."""
        case, now = self.s.case(who, case_id, "invoice", "analyst", "reviewer"), self.source()
        return self.s.reread(case, who, self.seen(self.body(case["body"], now["orders"]), now["goods_receipts"]))

    def look(self, paper: Any) -> dict[str, Any]:
        """Check one pasted invoice without saving it. One that cannot be read is an error here."""
        if not isinstance(paper, str) or not 1 <= len(paper) <= 4000:
            raise InvalidRequest("text must be 1 to 4,000 characters")
        fields = read(paper)
        if fields is None:
            raise InvalidRequest("The invoice number, supplier, order or amount cannot be read. Nothing was guessed")
        flags = check(fields, self.data["orders"], self.data["goods_receipts"])
        return {"fields": fields, "flags": flags, "result": "needs_a_person" if flags else "matched"}

    def bring_in(self, x: dict[str, Any]) -> None:
        body = self.body(x, self.data["orders"])
        flags = check(body["fields"], self.data["orders"], self.data["goods_receipts"])
        self.s.open(x["case_id"], ETEC, "invoice", body)
        case, result = self.s.cases(ETEC)[-1], "needs_a_person" if flags else "matched"
        with self.s.db.tx():
            self.s.snapshot(x["case_id"], self.seen(body, self.data["goods_receipts"]), "svc-operations")
            self.s.emit(case, "svc-operations", f"checked:{x['case_id']}", "invoice_checked", result,
                        {"result": result, "flags": flags})

    def view(self, who: Identity, case_id: str) -> dict[str, Any]:
        case = self.s.case(who, case_id, "invoice", "analyst", "reviewer", "service")
        log = self.s.history(case)
        return {"case_id": case_id, "tenant": case["tenant"], "state": self.s.state(case), "events": log,
                "data": self.s.reading(case_id),
                "flags": next(e["payload"]["flags"] for e in log if e["type"] == "invoice_checked"), **case["body"]}

    def decide(self, who: Identity, case_id: str, action_key: str, outcome: str, reason: str) -> dict[str, Any]:
        case = self.s.case(who, case_id, "invoice", "reviewer")
        if outcome not in ("accept", "send_back"):
            raise InvalidRequest("outcome must be accept or send_back")
        payload = {"outcome": outcome, "reason": text(reason, "reason")}
        with self.s.db.tx():
            if again := self.s.replay(case, who, action_key, "exception_decided", payload):
                return {**self.view(who, case_id), "event": again, "replayed": True}
            if self.s.state(case) != "needs_a_person":
                raise InvalidState("this invoice is not waiting for a decision")
            self.s.unchanged(case_id)
            require_independent(who, *(e["actor"] for e in self.s.history(case) if e["type"] != "data_refreshed"))
            event = self.s.emit(case, who.user_id, action_key, "exception_decided",
                                "accepted" if outcome == "accept" else "sent_back", payload)
        return {**self.view(who, case_id), "event": event, "replayed": False}
