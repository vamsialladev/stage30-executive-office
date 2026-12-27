"""Forms and table cells, from the pages of an earlier stage. `static=True` leaves out every form."""

from __future__ import annotations

from typing import Any

from meridian.core.approvals import Identity
from meridian.core.money import fmt
from meridian.stages.s23_config import identities
from meridian.web.pages import Site, esc


def usd(minor: int | None) -> str:
    return fmt(minor, 0)


def name(user_id: str) -> str:
    who = identities().get(user_id)
    return who.name if who else "The system"


def th(text: Any) -> str:
    return f'<th scope="row">{esc(text)}</th>'


def td(label: str, value: Any, num: bool = False, css: str = "") -> str:
    kind = " ".join(x for x in ("num" if num else "", css) if x)
    return f'<td{f" class={chr(34)}{kind}{chr(34)}" if kind else ""} data-label="{esc(label)}">{esc(value)}</td>'


class FormSite(Site):
    def form(self, api: str, title: str, text: str, button: str, here: str, inner: str = "", plain: bool = False,
             quiet: bool = False) -> str:
        if self.static:
            return ""
        return (f'<form class="panel" data-api="{self.base}{api}"{" data-kind=plain" if plain else ""} data-done="Saved.">'
                f'<h2>{esc(title)}</h2><p>{text}</p>{inner}<button type="submit"{" class=quiet" if quiet else ""}>{esc(button)}</button>'
                f'<p role="status" aria-live="polite"></p><p><a data-reload hidden href="{self.url(here)}">Show the updated page</a></p></form>')

    @staticmethod
    def text(ident: str, field: str, label: str) -> str:
        return (f'<label for="{ident}">{esc(label)}</label><textarea id="{ident}" name="{field}" rows="2" minlength="5" '
                f'maxlength="500" required></textarea>')

    @staticmethod
    def number(ident: str, field: str, label: str, value: Any, scale: int, least: str = "0") -> str:
        return (f'<div><label for="{ident}">{esc(label)}</label><input id="{ident}" name="{field}" type="number" step="any" '
                f'min="{least}" data-scale="{scale}" value="{value}" required></div>')

    def error(self, code: int, message: str, who: Identity | None = None, path: str = "") -> str:
        title = {403: "You cannot open this", 404: "We could not find that"}.get(code, "That did not work")
        return self.page(title, f'<h1>{title}</h1><p>{esc(message)}</p><p>Switch who you are viewing as at the top.</p>', who=who)

    @staticmethod
    def pick(ident: str, field: str, label: str, options: list[tuple[str, str]], number: bool = False) -> str:
        return (f'<div><label for="{ident}">{esc(label)}</label><select id="{ident}" name="{field}"{" data-scale=1" if number else ""}>'
                + "".join(f'<option value="{esc(v)}">{esc(t)}</option>' for v, t in options) + "</select></div>")

    @staticmethod
    def line(ident: str, field: str, label: str, kind: str = "text", more: str = "") -> str:
        return f'<div><label for="{ident}">{esc(label)}</label><input id="{ident}" name="{field}" type="{kind}" {more} required></div>'

    # The pilot, its use and the benefits --------------------------------------------------------------------------
