"""Routes for the board office: `/api/v1/stage30/...` and the pages under `/board`. The rules live in the stage files."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from meridian.core import exports
from meridian.core.approvals import Identity
from meridian.stages.s23_cases import InvalidRequest, NotFound
from meridian.stages.s30_audit import run as audit_run
from meridian.stages.s30_board import role_view
from meridian.stages.s30_inputs import config
from meridian.stages.s30_office import Board
from meridian.web.pages30 import BoardSite

if TYPE_CHECKING:
    from meridian.web.server import App

PREFIX = "/board"
SITE = BoardSite()
NUMBERS = ("portfolio_ceiling_minor", "vendor_price_change_bp", "version")
OPTIONAL = ("moves_to",)


def attach(app: App) -> None:
    app.board = Board(app.db)


def site(app: App) -> BoardSite:
    return SITE


def lands(who: Identity) -> bool:
    return who.role == "group_cfo"  # the others start in the office that is theirs


def fields(body: dict[str, Any], *need: str) -> dict[str, Any]:
    missing, unknown = [k for k in need if k not in body and k not in OPTIONAL], sorted(set(body) - set(need))
    if missing or unknown:
        raise InvalidRequest("; ".join([f"missing {k}" for k in missing] + [f"unknown field {k}" for k in unknown]))
    for k, v in body.items():
        if k in NUMBERS:
            if type(v) is float and v.is_integer():  # a form sends 7500.0
                body[k] = v = int(v)
            if type(v) is not int:
                raise InvalidRequest(f"{k} must be a whole number")
        elif not isinstance(v, str) or len(v) > 600:
            raise InvalidRequest(f"{k} has the wrong type or is too long")
    return body


WRITES = {
    "/recommendations": ("recommend", ("action_key", "reason")),
    "/challenges": ("challenge", ("action_key", "entry_id", "reason")),
    "/retirements": ("retire", ("action_key", "asset_id", "owner", "until", "reason", "moves_to")),
    "/crisis": ("open_crisis", ("action_key", "what")),
    "/crisis/messages": ("message", ("action_key", "audience", "known", "unknown", "next_at")),
    "/crisis/close": ("close_crisis", ("action_key", "reason")),
    "/integration/answers": ("confirm", ("action_key", "question", "result", "answer")),
    "/integration/start": ("start_integration", ("action_key", "reason")),
}


def write(s: Board, who: Identity, path: str, body: dict[str, Any]) -> dict[str, Any]:
    if path == "/scenarios/combined-shock":
        if set(body) != {"changes"} or not isinstance(body["changes"], dict):
            raise InvalidRequest("send the two numbers as changes")
        return s.shock(who, **fields(body["changes"], "portfolio_ceiling_minor", "vendor_price_change_bp"))
    if path in WRITES:
        name, need = WRITES[path]
        return getattr(s, name)(who, **fields(body, *need))
    if m := re.fullmatch(r"/challenges/(CHL-\d{6})", path):
        return s.answer(who, challenge_id=m[1], **fields(body, "action_key", "outcome", "message"))
    if m := re.fullmatch(r"/decisions/(\d{1,6})/(approve|decline)", path):
        return s.decide(who, version=int(m[1]), outcome=f"{m[2]}d", **fields(body, "action_key", "reason"))
    raise NotFound("no such address")


def view(s: Board, role: str) -> dict[str, Any]:
    v = role_view(s.dataset(), role)
    if v is None:
        raise NotFound(f"There is no role {role}.")
    return v


def api(app: App, method: str, path: str, query: dict[str, str], body: dict[str, Any], who: Identity) -> tuple[int, dict[str, Any]]:
    s = app.board
    if method == "POST":
        with app.write_lock:
            out = write(s, who, path, body)
            return 200 if out.get("replayed") else 201, {"state": "saved", **out}
    s.come_in(who)
    if path == "/board":
        d = s.dataset()
        if "scenario" in query:
            hit = [c for c in (d["compare"] or {"cases": []})["cases"] if c["scenario_id"] == query["scenario"]]
            if not hit:
                raise NotFound("Stage 21 has not worked out this scenario.")
            return 200, {"dataset_id": d["dataset_id"], "case": hit[0]}
        return 200, d
    if m := re.fullmatch(r"/drill/(H-\d\d)", path):
        d = s.dataset()
        if m[1] not in d["headlines"]:
            raise NotFound(f"There is no headline {m[1]}.")
        return 200, {"dataset_id": d["dataset_id"], **d["headlines"][m[1]]}
    if m := re.fullmatch(r"/roles/([a-z]{2,12})", path):
        return 200, view(s, m[1])
    if m := re.fullmatch(r"/packs/(\d{1,6})", path):
        return 200, s.pack(int(m[1]))
    if path == "/challenges":
        return 200, {"challenges": s.challenges()}
    if path == "/strategy":
        return 200, s.strategy()
    if path == "/audit":
        return 200, audit_run(s.dataset(), s.now(), ours=False)
    if path == "/export":
        got = exports.read(30, allow_stand_ins=True)
        if got["problems"]:
            raise NotFound("The Stage 30 export is missing. Run `python -m meridian demo` first.")
        return 200, got["records"]
    raise NotFound("no such address")


def page(app: App, path: str, query: dict[str, str], who: Identity) -> str:
    s = app.board
    s.come_in(who)
    d = s.dataset()
    if not s.savings():
        raise NotFound("There is no board page yet. Run `python -m meridian demo` first.")
    if path == "/board":
        return SITE.home(s, d, who)
    if path in ("/board/compare", "/board/divisions", "/board/gaps", "/board/crisis", "/board/stages", "/board/versions"):
        return getattr(SITE, path.rsplit("/", 1)[1])(s, d, who)
    if (m := re.fullmatch(r"/board/headline/(H-\d\d)", path)) and m[1] in d["headlines"]:
        return SITE.headline(s, d, m[1], who)
    if m := re.fullmatch(r"/board/role/([a-z]{2,12})", path):
        return SITE.role(view(s, m[1]), who)
    if m := re.fullmatch(r"/board/version/(\d{1,6})", path):
        return SITE.version(s, s.pack(int(m[1])), who)
    raise NotFound("There is no page at this address.")


def static_pages(s: Board) -> dict[str, str]:
    x, d = BoardSite(static=True), s.dataset()
    out = {"index.html": x.home(s, d)} | {f"{n}.html": getattr(x, n)(s, d) for n in ("compare", "divisions", "gaps", "crisis", "stages", "versions")}
    out |= {f"headline-{k}.html": x.headline(s, d, k) for k in d["headlines"]}
    out |= {f"role-{r['id']}.html": x.role(role_view(d, r["id"])) for r in config()["roles"]}
    return out | {f"version-{p['version']}.html": x.version(s, s.pack(p["version"])) for p in s.packs()}
