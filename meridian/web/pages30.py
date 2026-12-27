"""Pages for the board office. Same rules as the other pages: `static=True` leaves out every form."""

from __future__ import annotations

from typing import Any

from meridian.core.approvals import Identity
from meridian.stages.s30_audit import run as audit_run
from meridian.stages.s30_board import INTEGRATED, SHAPE, dissent, in_case, recommendation
from meridian.stages.s30_inputs import DISCLOSURE, NOT_A_JOB, REAL, config, watch_list
from meridian.stages.s30_office import AUDIENCES, CAN
from meridian.web.pages import esc, table, when
from meridian.web.pages_forms import FormSite, name, td, th, usd

STATES = {"waiting": "Waiting for the board", "approved": "Approved", "declined": "Declined", "replaced": "Replaced by a newer version"}
ACTIONS = {"fund": "Fund", "pause": "Pause", "retire": "Retire"}
TITLES = {21: "Transformation and investment", 22: "AI and data governance", 23: "Ledgerline, a product", 24: "Dispute agent", 25: "Workforce planner", 26: "Loyalty migration", 27: "AI serving economics",
          28: "Operations in four divisions", 29: "Assurance of a model"}
RESULTS = {"ok": "OK", "gap": "Has gaps", "failed": "Failed"}


def days(n: int | None) -> str:
    return "" if n is None else "1 day" if n == 1 else f"{n} days"


def shown(h: dict[str, Any], value: int | None) -> str:
    if value is None:
        return "Unavailable"
    if h["unit"] == "money":
        return usd(value)
    return f"{value:,} of {h['of']:,}" if h["unit"] == "of" else f"{value:,}"


def source(w: dict[str, Any]) -> str:
    """An address becomes a link, so that a long one does not break the table on a phone."""
    if not w["source"].startswith("https://"):
        return td("Source", w["source"])
    return f'<td data-label="Source"><a href="{esc(w["source"])}">Official page of {esc(w["what"])}</a></td>'


class BoardSite(FormSite):
    brand = "Board office"
    nav = (("home", "Decision"), ("compare", "Compare"), ("divisions", "Divisions"), ("gaps", "Gaps"), ("crisis", "Crisis and purchase"), ("stages", "Stages"), ("versions", "Versions"))
    home_path = "/board"
    base = "/api/v1/stage30/"

    def url(self, page: str) -> str:
        if self.static:
            return "index.html" if page == "home" else f"{page.replace('/', '-')}.html"
        return "/board" if page == "home" else f"/board/{page}"

    def notice(self) -> str:
        return (f"Fictional group, synthetic data. {NOT_A_JOB} No AI model is called. " + ("This is a recorded example: it is read-only." if self.static else "Runs on this computer only."))

    # Pieces -------------------------------------------------------------------------------------------------------

    def heads(self, hs: list[dict[str, Any]], caption: str) -> str:
        rows = "".join(
            f'<tr><th scope="row"><a href="{self.url("headline/" + h["id"])}">{esc(h["title"])}</a></th>{td("Figure", shown(h, h["value"]), True)}{td("Label", h["label"])}'
            f"{td('State', h['state'].capitalize(), css='good' if h['state'] == INTEGRATED else 'bad')}{td('Age', days(h['oldest_days']), True)}</tr>" for h in hs)
        return table(caption, [("Headline", False), ("Figure", True), ("Label", False), ("State", False), ("Age", True)], rows, caption)

    @staticmethod
    def lines(items: list[dict[str, Any]]) -> str:
        rows = "".join(f"<tr>{th(ACTIONS[i['action']])}{td('What', i['what'])}{td('Money', usd(i['amount_minor']) if i['amount_minor'] is not None else 'Not a sum here')}{td('Until', i['until'] or 'No condition')}{td('Owner', i['owner'])}"
                       f"{td('Up for approval', 'Yes' if i['can_decide'] else 'No. ' + str(i['why_not']), css='good' if i['can_decide'] else 'bad')}{td('Rests on', i['decision_id'])}</tr>" for i in items)
        return table("Fund, pause, retire", [("Action", False), ("What", False), ("Money", False), ("Until", False), ("Owner", False), ("Up for approval?", False), ("Rests on", False)], rows, "Each line belongs to the stage that decided it")

    @staticmethod
    def gap_table(gaps: list[dict[str, Any]], caption: str) -> str:
        rows = "".join(f"<tr>{th(g['kind'])}{td('What', g['text'])}{td('Stage', g['stage'], True)}</tr>" for g in gaps)
        return table(caption, [("Kind", False), ("What", False), ("Stage", True)], rows, caption) if gaps else "<p>No gap is known.</p>"

    def views(self) -> str:
        links = "".join(f'<li><a href="{self.url("role/" + r["id"])}">{esc(r["name"])}</a>: {esc(r["asks"])}</li>' for r in config()["roles"])
        return f"<h2>The same data for 13 roles</h2><p>A role sees fewer headlines and the same gaps. Nothing is calculated for a role.</p><ul>{links}</ul>"

    # The decision -------------------------------------------------------------------------------------------------

    def home(self, s: Any, d: dict[str, Any], who: Identity | None = None) -> str:
        packs = s.packs()
        p = s.pack(packs[-1]["version"]) if packs else None
        body = '<h1>What should the board fund, pause or retire?</h1><p class="lead">One page for nine case studies. Open a figure to see the records behind it.</p>'
        if d["compare"] is None:
            return self.page("Decision", body + f'<div class="verdict"><strong>No recommendation is possible.</strong><p>{esc(d["why_not"])}.</p></div>' + self.heads(list(d["headlines"].values()), "Headlines") + self.gap_table(d["gaps"], "What is missing"), current="home", who=who)
        c = d["compare"]
        b = in_case(c, "both")
        if p:
            state = STATES[p["state"]] + (". It no longer counts: " + p["why_not_current"][0].lower() + p["why_not_current"][1:] if p["why_not_current"] else ".")
            body += f'<div class="verdict"><strong>{esc(p["recommendation"])}</strong><p>Version {p["version"]}. {esc(state)} Recommended by the {esc(p["owner"])}. Next review: {p["review_date"]}. <a href="{self.url("version/" + str(p["version"]))}">Open version {p["version"]}</a>.</p></div>'
        else:
            body += f'<div class="verdict"><strong>{esc(recommendation(d))}</strong><p>This is a draft from the records. Nobody has recommended it yet.</p></div>'
        body += (f'<h2>Who disagrees</h2><p>{esc(p["dissent"] if p else dissent(d))}</p><dl class="facts"><div><dt>Outlook for the year</dt><dd>{usd(b["outlook_minor"])}<small>{usd(c["change_minor"])} more than before both shocks</small></dd></div>'
                 f'<div><dt>Value over five years</dt><dd>{usd(b["five_year_minor"])}<small>{usd(-c["five_year_change_minor"])} less than before both shocks</small></dd></div>'
                 f'<div><dt>Gaps</dt><dd>{len(d["gaps"])}<small><a href="{self.url("gaps")}">Read them all</a></small></dd></div></dl>' + self.lines(d["items"]) + self.heads(list(d["headlines"].values()), "Headlines"))
        if not d["integrated"]:
            left = [h["title"] for h in d["headlines"].values() if h["state"] != INTEGRATED]
            body += f"<p><strong>Not everything is integrated.</strong> {esc('; '.join(left))}. Open it to see why.</p>"
        if who and who.role in CAN["recommend"] and (not p or p["state"] == "declined" or p["why_not_current"]):
            body += self.form("recommendations", "Recommend this page", "The board decides. You cannot approve your own recommendation.", "Recommend", "home", self.text("reason", "reason", "Why now?"))
        return self.page("Decision", body + self.views() + f'<p class="muted">{esc(DISCLOSURE)}</p>', current="home", who=who)

    def headline(self, s: Any, d: dict[str, Any], ident: str, who: Identity | None = None) -> str:
        h = d["headlines"][ident]
        body = (f'<p><a href="{self.url("home")}">The decision</a></p><h1>{esc(h["title"])}</h1><p class="lead">{shown(h, h["value"])}. {esc(h["note"])}</p>'
                f'<dl class="pairs"><dt>Label</dt><dd>{esc(h["label"])}</dd><dt>State</dt><dd>{esc(h["state"].capitalize())}{". " + esc(h["why"]) if h["why"] else ""}</dd><dt>Dataset</dt><dd>{d["dataset_id"]}</dd></dl>')
        if h["rows"]:
            money = {**h, "unit": "money" if h["unit"] == "money" else "count"}
            rows = "".join(f"<tr>{th(r['record_id'])}{td('What', r['what'])}{td('Amount', shown(money, r['amount']), True)}{td('Evidence', r['evidence_id'] + ', ' + r['evidence'], css='' if r['evidence'] == 'current' else 'bad')}"
                           f"{td('Age', days(r['days']), True)}{td('File', r['file'])}</tr>" for r in h["rows"])
            rows += f'<tr class="total">{th("Sum")}{td("What", str(len(h["rows"])) + " records")}{td("Amount", shown(money, h["added_up"]), True)}{td("Evidence", "")}{td("Age", "")}{td("File", "")}</tr>'
            body += table("The records behind it", [("Record", False), ("What", False), ("Amount", True), ("Evidence", False), ("Age", True), ("File", False)], rows, "The records behind it")
        if ident == "H-09":
            body += self.challenges(s, h, who)
        if ident in ("H-03", "H-05", "H-08") and d["compare"]:
            rows = "".join(f"<tr>{th(c['name'])}{td('Outlook', usd(c['outlook_minor']), True)}{td('Five years', usd(c['five_year_minor']), True)}{td('Note', c['note'])}</tr>" for c in d["compare"]["cases"])
            body += "<h2>Options that were not chosen</h2>" + table("Options", [("Option", False), ("Outlook", True), ("Five-year value", True), ("Note", False)], rows, "The recommended set is the one after both shocks")
        return self.page(h["title"], body, current="home", who=who)

    def challenges(self, s: Any, h: dict[str, Any], who: Identity | None) -> str:
        out = ""
        if h["left_out"]:
            rows = "".join(f"<tr>{th(x['entry_id'])}{td('What', x['process'])}{td('Amount', usd(x['amount_minor']), True)}{td('Why', x['reason'])}</tr>" for x in h["left_out"])
            out += "<h2>On record, and not counted</h2>" + table("Withdrawn", [("Entry", False), ("What", False), ("Amount", True), ("Why", False)], rows)
        for c in s.challenges():
            a = c["answer"]["payload"] if c["answer"] else None
            out += (f'<div class="panel"><h2>Challenge {c["challenge_id"]} to {c["entry_id"]}</h2><p>{esc(c["reason"])}</p><p class="muted">{esc(name(c["actor"]))}</p>'
                    f'<p><strong>CFO (simulated):</strong> {esc(("Withdrawn. " if a["outcome"] == "withdrawn" else "It stands. ") + a["message"]) if a else "Waiting for an answer"}</p></div>')
            if not a and who and who.role in CAN["answer"]:
                out += self.form(f"challenges/{c['challenge_id']}", "Answer the challenge", "If you withdraw it, the invoice stays on record and stops counting everywhere.", "Answer", "headline/H-09",
                                 '<div class="fields">' + self.pick("outcome", "outcome", "Answer", [("withdrawn", "Withdraw the saving"), ("stands", "The saving stands")]) + "</div>" + self.text("message", "message", "What did you find?"))
        if h["rows"] and who and who.role in CAN["challenge"]:
            out += self.form("challenges", "Challenge a saving", "The CFO has to answer. Until then nobody can approve the page.", "Challenge", "headline/H-09",
                             '<div class="fields">' + self.pick("entry", "entry_id", "Which one", [(r["record_id"], f"{r['record_id']} {r['what']}") for r in h["rows"]]) + "</div>" + self.text("reason", "reason", "What is wrong with it?"))
        return out

    # Compare, divisions, gaps -------------------------------------------------------------------------------------

    def compare(self, s: Any, d: dict[str, Any], who: Identity | None = None) -> str:
        c = d["compare"]
        if c is None:
            return self.page("Compare", f"<h1>Nothing to compare</h1><p>{esc(d['why_not'])}.</p>", current="compare", who=who)
        rows = "".join(f"<tr>{th(label)}{''.join(td(x['name'], usd(x['lines'][n][1]), True) for x in c['cases'])}</tr>" for n, (label, _) in enumerate(c["cases"][0]["lines"]))
        rows += f'<tr class="total">{th("Outlook for the year")}{"".join(td(x["name"], usd(x["outlook_minor"]), True) for x in c["cases"])}</tr><tr class="total">{th("Value over five years, at 10%")}{"".join(td(x["name"], usd(x["five_year_minor"]), True) for x in c["cases"])}</tr>'
        notes = "".join(f"<li><strong>{esc(x['name'])}:</strong> {esc(x['note'])}.</li>" for x in c["cases"])
        body = (f'<h1>One good year is not the whole story</h1><p class="lead">The cut lifts this year by {usd(c["year_from_the_cut_minor"])} and takes {usd(-c["five_year_from_the_cut_minor"])} off the five-year value. The price rise takes {usd(-c["year_from_the_rise_minor"])} this year and {usd(-c["five_year_from_the_rise_minor"])} over five.</p>'
                + '<div class="names">' + table("Four cases", [("Line", False), *((x["name"], True) for x in c["cases"])], rows, f"Synthetic · {c['label'].split(' · ')[1]}") + f"</div><ul>{notes}</ul>"
                f'<h2>Why the price rise is counted once</h2><p>It is one ledger entry of Stage 27, {", ".join(c["price_rise_entries"])}. Stage 21 used the same entry. If somebody took it off twice, the outlook would be {usd(c["if_counted_twice_minor"])}.</p>'
                "<p>The outlook assumes a full year of benefit from day one. That is generous.</p>")
        if who and who.role in CAN["shock"]:
            body += (f'<form class="panel" data-api="{self.base}scenarios/combined-shock" data-kind="scenario" data-goto="/board/compare"><h2>Both shocks in one scenario</h2><p>Stage 21 works out the cases. This page only shows what is there, and says so if a case is missing.</p><div class="fields">'
                     + self.number("ceiling", "portfolio_ceiling_minor", "Money for change, $", config()["ceilings_minor"]["after"] // 100, 100) + self.number("prices", "vendor_price_change_bp", "Price rise, %", 75, 100)
                     + '</div><button type="submit">Look it up</button><p role="status" aria-live="polite"></p></form>')
        return self.page("Compare", body, current="compare", who=who)

    def divisions(self, s: Any, d: dict[str, Any], who: Identity | None = None) -> str:
        from meridian.stages.s30_units import divisions as units
        try:
            u, extra = units(), d["by_division"]
        except SHAPE as exc:
            return self.page("Divisions", f"<h1>There is no group result</h1><p>{esc(exc)}. It has to be put right first.</p>", current="divisions", who=who)
        g = u["group"]
        cols = (("From outside", "revenue_minor"), ("Charged to others", "charged_minor"), ("Costs", "expense_minor"), ("Charged by others", "paid_minor"), ("Result", "result_minor"))
        rows = "".join(f"<tr>{th(r['name'])}{''.join(td(label, usd(r[k]), True) for label, k in cols)}</tr>" for r in u["rows"]) + f'<tr class="total">{th("Group")}{"".join(td(label, usd(g[k]), True) for label, k in cols)}</tr>'
        body = (f'<h1>Four divisions, one group</h1><p class="lead">The group earns {usd(g["revenue_minor"])} from outside. What the divisions charge each other, {usd(g["charged_minor"])}, is income for one and a cost for another, so it cancels out. '
                f'Added to the revenue it would give {usd(u["wrong_if_added_minor"])}, which is wrong.</p>' + table("Divisions", [("Division", False), *((label, True) for label, _ in cols)], rows, "Before the AI work (synthetic · unverified (assumption))"))
        if extra:
            rows = "".join(f"<tr>{th(k)}{td('Projected', usd(v['projected_minor']), True)}{td('With an invoice', usd(v['avoided_minor']), True)}</tr>" for k, v in extra.items())
            body += "<h2>What the AI work adds</h2><p>These two columns are never added together. One is a plan, the other has an invoice (made up).</p>" + table(
                "Benefit", [("Division", False), ("Projected benefit a year", True), ("Cost avoided, with an invoice", True)], rows, "Projection and proof, side by side")
        return self.page("Divisions", body + f'<p><a href="{self.url("headline/H-15")}">The product Ledgerline has its own result</a>.</p>', current="divisions", who=who)

    def gaps(self, s: Any, d: dict[str, Any], who: Identity | None = None) -> str:
        rows = "".join(f"<tr>{th(w['what'])}{td('Kind', w['kind'])}{source(w)}{td('Checked', w['seen_on'])}{td('Next review', w['review_by'])}{td('Note', w['note'])}</tr>" for w in watch_list())
        body = (f'<h1>What is missing, refused or out of date</h1><p class="lead">{len(d["gaps"])} gaps. Every role view shows the same list.</p>' + self.gap_table(d["gaps"], "All gaps")
                + "<h2>Watch list</h2><p>Public policy that Stage 22 looked at, and research that may become a product. An item without a source says so.</p>"
                + table("Watch list", [("What", False), ("Kind", False), ("Source", False), ("Checked on", False), ("Next review", False), ("Note", False)], rows))
        return self.page("Gaps", body, current="gaps", who=who)

    def role(self, v: dict[str, Any], who: Identity | None = None) -> str:
        body = (f'<p><a href="{self.url("home")}">The decision</a></p><h1>{esc(v["name"])}</h1><p class="lead">{esc(v["asks"])}</p>' + self.heads(v["headlines"], f"Dataset {v['dataset_id']}")
                + "<h2>Failed controls and other gaps</h2>" + self.gap_table(v["gaps"], "The same list for every role") + (self.lines(v["items"]) if v["items"] else ""))
        return self.page(v["name"], body, current="home", who=who)

    # Crisis and purchase ------------------------------------------------------------------------------------------

    def crisis(self, s: Any, d: dict[str, Any], who: Identity | None = None) -> str:
        x = s.strategy()
        names = {r.get("asset_id"): r.get("name", "") + " (" + r["asset_id"] + ")" for r in s.read()[22]["records"].get("inventory", [])}
        c, a, i, auto = x["crisis"], x["acquisition"], x["integration"], x["automation"]
        may = who and who.role in CAN["crisis"]
        head = {"none": "There is no crisis", "open": "The crisis is open", "closed": "The crisis is closed"}[c["state"]]
        body = f'<h1>First the crisis, then the purchase</h1><div class="verdict"><strong>{head}.</strong><p>{esc(c["opened"]["payload"]["what"] if c["opened"] else "The drill starts with a wrong reason for a large refund")}. Recovery owner: Payments operations manager (simulated). Deputy: {esc(c["deputy"])}.</p></div>'
        body += "<h2>What we know on the first day</h2><ul>" + "".join(f"<li>{esc(f)}.</li>" for f in x["facts"]) + "</ul>"
        rows = "".join(f"<tr>{th('To ' + m['audience'])}{td('Known', m['known'])}{td('Not known', m['unknown'])}{td('Next message', when(m['next_at']))}</tr>" for m in c["messages"])
        body += "<h2>Messages</h2>" + (table("Messages", [("Message", False), ("What we know", False), ("What we do not know", False), ("Next message", False)], rows, "Drafts in a drill. Nothing was sent to anybody") if rows else "<p>No message yet.</p>")
        if may and c["state"] != "open":
            body += self.form("crisis", "Open the crisis", "This is a drill. It switches nothing off.", "Open it", "crisis", self.text("what", "what", "What happened?"))
        if may and c["state"] == "open":
            body += self.form("crisis/messages", "Write a message", "Say what you know, what you do not know, and when the next message comes. Nothing is sent.", "Save the message", "crisis",
                              '<div class="fields">' + self.pick("audience", "audience", "To", [(k, k.capitalize()) for k in AUDIENCES]) + self.line("next", "next_at", "Next message at", "datetime-local") + "</div>" + self.text("known", "known", "What do we know?") + self.text("unknown", "unknown", "What do we not know?"))
            body += self.form("crisis/close", "Close the crisis", "Staff, customers and the board must have a message first.", "Close it", "crisis", self.text("why", "reason", "What was put right?"), quiet=True)
        cols = (("Rights to the software", "rights"), ("Old problems", "debt"), ("Cost", "cost"), ("People", "people"), ("Dependence", "vendor"))
        rows = "".join(f"<tr>{th(label)}{''.join(td(o['name'], o[k]) for o in a['options'])}</tr>" for label, k in cols)
        body += (f'<h2>{esc(a["company"])}, {a["engineers"]} engineers</h2><div class="verdict"><strong>{esc(a["answer"])}.</strong><p>{len(a["open"]) - len(i["answered"])} of {len(a["open"])} questions are open. There are no points in the table, because most of these answers are not known yet.</p></div>'
                 + table("Three options", [("What", False), *((o["name"], False) for o in a["options"])], rows, "The author's judgement, on made-up facts"))
        said = {o["id"]: "Yes: " + i["answered"][o["id"]] if o["id"] in i["answered"] else "Still open. No: " + i["no"][o["id"]] if o["id"] in i["no"] else "Open" for o in a["open"]}
        opened = "".join(f"<li>{esc(o['text'])}. <strong>{esc(said[o['id']])}</strong></li>" for o in a["open"])
        body += f"<h3>Before anybody signs</h3><ul>{opened}</ul>"
        rows = "".join(f"<tr>{th('Day ' + str(p['day']))}{td('Date', p['date'])}{td('What', p['what'])}{td('Owner', p['owner'])}</tr>" for p in a["plan"])
        body += "<h3>The first 100 days, if it happens</h3>" + table("100 days", [("Day", False), ("Date", False), ("What", False), ("Owner", False)], rows)
        body += f"<p>{esc('The integration has started, and it is paused while the crisis is open.' if i['paused'] else 'The integration has started.' if i['started'] else 'No integration work yet. It waits for: ' + '; '.join(i['waiting_for']) + '.' if i['waiting_for'] else 'Everything is answered. The integration may start.')}</p>"
        todo = [(o["id"], o["text"]) for o in a["open"] if o["id"] not in i["answered"]]
        if who and who.role in CAN["confirm"] and todo:
            body += self.form("integration/answers", "Answer an open question", "Write what somebody has seen, not what you hope. A no keeps the question open.", "Save the answer", "crisis", '<div class="fields">' + self.pick("question", "question", "Question", todo) + self.pick("result", "result", "Is it met?", [("no", "No"), ("yes", "Yes")]) + "</div>" + self.text("answer", "answer", "Answer"))
        if who and who.role in CAN["integrate"] and not i["started"]:
            body += self.form("integration/start", "Start the integration", "It is refused while the crisis or a question is open.", "Start", "crisis", self.text("start", "reason", "Why now?"))
        why = "".join(f"<li>{esc(r['text'])}. <span class=\"muted\">Stage {r['stage']}, {esc(', '.join(r['evidence_ids']) or 'no evidence')}</span></li>" for r in auto["reasons"])
        body += f'<h2>{esc(auto["question"])}</h2><div class="verdict"><strong>{esc(auto["answer"].capitalize())}.</strong><p>{esc(auto["instead"])}</p></div><ul>{why}</ul>'
        body += ("<p>What has to change first:</p><ul>" + "".join(f"<li>{esc(t)}.</li>" for t in auto["to_reopen"]) + "</ul>") if auto["to_reopen"] else ""
        rows = "".join(f"<tr>{th(names.get(r['asset_id'], r['asset_id']))}{td('Owner', r['owner'])}{td('Last day', r['until'])}{td('Work goes to', r['moves_to'] or 'nobody needs it')}{td('Why', r['reason'])}</tr>" for r in x["retirements"])
        body += "<h2>Systems that go away</h2>" + (table("Retirements", [("System", False), ("Transition owner", False), ("Last day", False), ("Where the work goes", False), ("Why", False)], rows) if rows else "<p>None is planned.</p>")
        if who and who.role in CAN["retire"]:
            body += self.form("retirements", "Plan a retirement", "One owner, a last day, and a place for the work if another system still needs it.", "Plan it", "crisis",
                              '<div class="fields">' + self.line("asset", "asset_id", "System, like AST-220002", more='pattern="AST-[0-9]{6}"') + self.line("owner", "owner", "Transition owner, one role") + self.line("until", "until", "Last day", "date") + "</div>"
                              + '<label for="moves">Where does the work go? (may stay empty)</label><textarea id="moves" name="moves_to" rows="2" maxlength="500"></textarea>' + self.text("retire-why", "reason", "Why?"))
        return self.page("Crisis and purchase", body, current="crisis", who=who)

    # Stages and versions ------------------------------------------------------------------------------------------

    def stages(self, s: Any, d: dict[str, Any], who: Identity | None = None) -> str:
        rows = "".join(f"<tr>{th('Stage ' + str(x['stage']))}{td('What', TITLES[x['stage']])}{td('Input', x['state'].capitalize(), css='good' if x['state'] == REAL else 'bad')}{td('From', x['source'])}{td('Note', x['why'] or 'Every checksum matches')}</tr>" for x in d["stages"])
        a = audit_run(d, s.now(), ours=False)
        checks = "".join(f"<tr>{th(c['what'])}{td('Result', RESULTS[c['result']], css='good' if c['result'] == 'ok' else 'bad')}{td('Details', '. '.join(c['details'][:4]) or 'Nothing to report')}</tr>" for c in a["checks"])
        body = ('<h1>Where the figures come from</h1><p class="lead">This page reads the files that each stage publishes. It never opens another stage\'s database, and it never calculates a figure again.</p>'
                + table("Stages", [("Stage", False), ("What", False), ("Input", False), ("From", False), ("Note", False)], rows)
                + f"<h2>Our own check</h2><p>{esc(a['note'])}</p>" + table("Checks", [("Check", False), ("Result", False), ("Details", False)], checks, "python -m meridian audit"))
        return self.page("Stages", body, current="stages", who=who)

    def versions(self, s: Any, d: dict[str, Any], who: Identity | None = None) -> str:
        rows = "".join(f'<tr><th scope="row"><a href="{self.url("version/" + str(p["version"]))}">Version {p["version"]}</a></th>{td("State", STATES[p["state"]] + (". Its records changed later" if p["state"] != "replaced" and p["dataset_id"] != d["dataset_id"] else ""))}{td("Dataset", p["dataset_id"])}{td("Savings", shown(p["headlines"]["H-09"], p["headlines"]["H-09"]["value"]), True)}{td("Why", p["reason"])}{td("When", when(p["ts"]))}</tr>' for p in s.packs())
        body = '<h1>Every version stays readable</h1><p class="lead">A changed record makes a version out of date. It is never edited: a new one takes its place.</p>' + (
            table("Versions", [("Version", False), ("State", False), ("Dataset", False), ("Savings with an invoice", True), ("Why it was written", False), ("When", False)], rows) if rows else "<p>Nobody has recommended anything yet.</p>")
        return self.page("Versions", body, current="versions", who=who)

    def version(self, s: Any, p: dict[str, Any], who: Identity | None = None) -> str:
        n, forms = p["version"], ""
        if p["state"] == "waiting" and who and who.role in CAN["decide"]:
            for word, ident, say in (("approve", "yes", "Approve"), ("decline", "no", "Decline")):
                forms += self.form(f"decisions/{n}/{word}", f"{say} version {n}", "Only the lines that are up for approval." if word == "approve" else "The Chief AI Officer gets your reason.", say, f"version/{n}",
                                   self.text(ident, "reason", "What did you check?" if word == "approve" else "Why?"), quiet=word == "decline")
        stale = f'<p class="verdict"><strong>It no longer counts.</strong> {esc(p["why_not_current"])}</p>' if p["why_not_current"] else ""
        done = p["decision"]
        body = (f'<p><a href="{self.url("versions")}">All versions</a></p><h1>Version {n}</h1><p class="lead"><span data-state-text>{STATES[p["state"]]}</span>. Dataset {p["dataset_id"]}. Next review: {p["review_date"]}.</p>{stale}<div class="verdict"><strong>{esc(p["recommendation"])}</strong></div>'
                + (f'<p><strong>{esc(name(done["actor"]))} (simulated):</strong> {esc(done["payload"]["reason"])}</p>' if done else "") + f"<h2>Who disagrees</h2><p>{esc(p['dissent'])}</p>" + forms + self.lines(p["items"])
                + self.heads(list(p["headlines"].values()), "Headlines, as they were in this version") + "<h2>Gaps, as they were</h2>" + self.gap_table(p["gaps"], "Gaps in this version"))
        return self.page(f"Version {n}", body, current="versions", who=who)
