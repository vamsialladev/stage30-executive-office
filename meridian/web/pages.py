"""The page around every page: header, notice, persona switch, errors. `static=True` leaves out every form."""

from __future__ import annotations

from html import escape
from typing import Any

from meridian.core.approvals import Identity
from meridian.stages.s23_config import identities
from meridian.stages.s23_i18n import t


def esc(x: Any) -> str:
    return escape(str(x), quote=True)


def words(x: str) -> str:
    return esc(x.replace("_", " "))


def when(ts: str) -> str:
    return ts.replace("T", " ").removesuffix(":00Z").rstrip("Z") + " UTC"


def table(label: str, head: list[tuple[str, bool]], rows: str, caption: str = "", stack: bool = True,
          ident: str = "") -> str:
    cols = "".join(f'<th scope="col"{" class=num" if num else ""}>{escape(h)}</th>' for h, num in head)
    return (f'<div class="scroll" tabindex="0" role="region" aria-label="{esc(label)}">'
            f'<table{" id=" + ident if ident else ""}{" class=stack" if stack else ""}>'
            + (f"<caption>{caption}</caption>" if caption else "")
            + f"<thead><tr>{cols}</tr></thead><tbody>{rows}</tbody></table></div>")


class Site:
    brand = ""
    nav: tuple[tuple[str, str], ...] = ()
    home_path = ""  # where switching persona leads, if not to that person's usual page

    def __init__(self, static: bool = False):
        self.static = static

    def url(self, page: str) -> str:
        raise NotImplementedError

    def asset(self, name: str) -> str:
        return name if self.static else f"/static/{name}"

    def page(self, title: str, body: str, *, current: str = "", who: Identity | None = None, lang: str = "en",
             customer: bool = False) -> str:
        links = "".join(
            f'<li><a href="{self.url(k)}"{" aria-current=page" if k == current else ""}>{esc(v)}</a></li>'
            for k, v in self.nav)
        if customer:
            nav, notice = "", esc(t(lang, "demo_note"))
        else:
            nav = f'<nav aria-label="Main"><ul>{links}</ul></nav>'
            notice = self.notice()
        persona = "" if self.static or customer else self._persona(who, self.home_path)
        return f"""<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>{esc(title)} · {self.brand}</title>
<link rel="stylesheet" href="{self.asset('app.css')}">
<link rel="icon" href="data:,">
<script src="{self.asset('app.js')}" defer></script>
</head>
<body>
<a class="skip" href="#main">{'Ir al contenido' if lang == 'es' else 'Skip to content'}</a>
<header class="top"><div class="notice"><div class="wrap"><p>{notice}</p></div></div><div class="wrap"><div class="bar"><a class="brand" href="{self.url('home') if not customer else '#main'}">{self.brand}</a>{nav}{persona}</div></div></header>
<main id="main"><div class="wrap">
{body}
</div></main>
</body>
</html>
"""

    def notice(self) -> str:
        raise NotImplementedError

    @staticmethod
    def _persona(who: Identity | None, home: str = "") -> str:
        back = f'<input type="hidden" name="next" value="{home}">' if home else ""
        opts = "".join(f'<option value="{i.user_id}"{" selected" if who and i.user_id == who.user_id else ""}>'
                       f'{esc(i.name)} ({esc(i.role)})</option>' for i in identities().values())
        return (f'<form class="inline" method="post" action="/session"><div><label for="persona">Viewing as</label>'
                f'<select id="persona" name="user_id">{opts}</select></div>{back}<button class="quiet">Switch</button></form>')


    # Plans and cohorts ------------------------------------------------------------------------------------------


    # Business case ----------------------------------------------------------------------------------------------


    # Inbox and case ---------------------------------------------------------------------------------------------


    # Customer pages ---------------------------------------------------------------------------------------------


    def error(self, code: int, message: str, who: Identity | None = None, path: str = "") -> str:
        if who and who.role == "customer":
            lang = "es" if path.startswith("/customer/es") else "en"
            title = t(lang, "error_title")
            return self.page(title, f'<h1>{title}</h1><p><a href="/customer/{lang}">{t(lang, "back")}</a></p>', lang=lang,
                             customer=True)
        title = {403: "You cannot open this", 404: "We could not find that"}.get(code, "That did not work")
        return self.page(title, f'<h1>{title}</h1><p>{esc(message)}</p><p><a href="/">Go to the decision page</a>, or switch '
                                'who you are viewing as at the top.</p>', who=who)
