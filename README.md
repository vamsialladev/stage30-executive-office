# One page for the board: what to fund, pause or retire after a 30% cut and a 75% price rise

> Published copy of a private working repository: Stage 30, with the files and modules it reads from nine earlier stages. The history of the working repository is not included.

A board has less money for AI, and the outside model costs more. This repository adds up what nine earlier projects published and puts it on one page. **Fund 30 proposals, and know the price: the cut makes this year
$8.3M better and the next five years $10.4M worse.** Every total opens down to its records. When a saving is withdrawn, the page that used it stops counting. The recommendations were drafted by an AI assistant from a
plan that the owner approved on 2026-12-25, and they are pending the owner's review.

This is an independent case study. Meridian Global Group is fictional, and all data is synthetic. **None of these roles is part of anybody's employment history. The executives, the board and their approvals are simulated.**

**No AI model is called by this app, and no money moves.** The rules are ordinary code, and [this is why](docs/stages/30/ARCHITECTURE.md#why-there-is-no-ai-model).

**Demo video:** [watch it on the case study page](https://vamsialla.com/projects/executive-office.html#demo) (AI-narrated, 2:49, with captions and a transcript). To click through the steps yourself, use the [offline walkthrough](docs/stages/30/WALKTHROUGH.md).

**Live app:** not hosted. The app is a local demo, see [Run locally](#run-locally). The read-only [Results Explorer is live](https://stage30-executive-office-explorer.streamlit.app/) (free hosting: may take about 30 seconds to wake). It shows the saved results, and every headline figure has a Source button. Its code is in [`explorer/`](explorer/).
The board office app itself is a local demo. Two commands start it, with nothing to install. See [Run locally](#run-locally).

![The board page: the recommendation, who disagrees, and the three key figures.](docs/stages/30/screenshots/home.png)

## At a glance

| | |
|---|---|
| Recommendation | Fund 30 proposals for $34,950,000. Pause what no longer fits (synthetic · projected) |
| This year | outlook $91,736,700, up from $83,557,800. Of the difference, $8,349,000 comes from the cut and -$170,100 from the price rise (synthetic · unverified (assumption), because the division figures are made up) |
| The next five years | $22,316,279, down from $33,313,153 (synthetic · projected) |
| Who disagrees | the simulated CFO. Stopping all AI spending would give the best single year, $114,000,000, and no five-year value |
| One total, many records | 16 totals equal the sum of their records. One challenged invoice takes savings from $1,150,000 to $730,000 (synthetic · measured) |
| The weak point | most inputs are made up. The page lists 21 gaps, and all 13 role views show them |
| Built with | Python standard library, SQLite, plain HTML. No runtime dependencies |
| AI used | none |
| Outside cost | $0 |
| Stage | 30 of a portfolio of simulated client projects |
| Tests | 204 passed: 131 unit, 11 contract, 44 integration, 10 browser, 8 explorer page |
| CI | eight jobs, once for each pull request and once for `main`: lint, tests and audit on Python 3.11 and 3.12, browser, Results Explorer, container, rebuild of the saved results, links, secret scan |
| Status | prototype, built and tested on one computer. No independent person has reviewed it. All rights reserved: you may read and fork it on GitHub. See [`LICENSE`](LICENSE) |

Built AI-assisted: an AI coding assistant (Claude Code) wrote much of the code, tests and documents from my brief. The [decisions](docs/DECISIONS.md) say which ones I have reviewed.

## Problem

A board sees many projects and one bill.

- A cut makes the year look better, and nobody says what it costs later.
- Two teams report the same price rise, and it is counted twice.
- A saving stands on a slide long after somebody found the wrong invoice.
- Each executive gets another version, and the bad news is on none of them.

## What it does

1. **Reads what the other projects published,** with checksums. A missing file is "unavailable" and never zero.
2. **Opens every total** down to its records, their evidence and their age. A total that does not match its records is not shown.
3. **Puts a budget cut and a price rise in one scenario** and counts the price rise once.
4. **Takes a challenge seriously.** The CFO withdraws a saving, the invoice stays on record, and the open version cannot be approved any more.
5. **Shows the same gaps to 13 roles.** A role sees fewer totals and never fewer problems.
6. **Puts a crisis before a purchase,** and answers "let the agent pay alone" with the wrong refunds that a person stopped.

![Four cases side by side: fund everything, the cut alone, the cut with the price rise, and stop all AI spending.](docs/stages/30/screenshots/compare.png)

The screenshots come from the working repository, where the notice at the top also links to another project.

Start with the [board paper](docs/stages/30/BOARD_PAPER.md). Then read the [CFO reconciliation](docs/stages/30/CFO_RECONCILIATION.md), the [decision log](docs/stages/30/DECISION_LOG.md),
[the crisis and the purchase](docs/stages/30/CRISIS_AND_PURCHASE.md), the [annual report](docs/stages/30/ANNUAL_REPORT.md) and the [review package](docs/stages/30/REVIEW_PACKAGE.md).

## Architecture

One Python process and one SQLite file. The office reads published files, and opens no other project's database. Every step goes into a log that is never edited.

```mermaid
flowchart LR
  E["Files of nine stages"] --> C["Check checksums and period"]
  C --> H["16 totals, each the sum of its records"]
  O["Made-up division figures and invoices"] --> H
  C --> G["21 gaps"]
  H --> V["Page version"]
  G --> V
  V --> B{"Board decides"}
  B -->|challenges a saving| F["CFO withdraws it"]
  F --> H
```

**Files of all nine earlier stages are here, because this office reads what they published.** `demo` rebuilds the whole chain, so the modules that are really imported are included, unchanged except for one comment:

| Files | Come from | What this office takes |
|---|---|---|
| `s21_*.py` | an investment office | the 30 proposals and their value |
| `s22_*.py` | a release gate | one refused version and one past incident |
| `s23_*.py` | [Ledgerline](https://vamsialla.com/projects/reconciliation-product.html), a payment ledger | its month after all costs |
| `s24_*.py` | [the dispute agent](https://vamsialla.com/projects/dispute-agent.html) | refunds paid twice, and wrong proposals |
| `s25_*.py` | [a workforce planner](https://vamsialla.com/projects/organization-workforce.html) | the seats, and the 60 engineers of a company to buy |
| `s26_*.py` and `loyalty/` | a loyalty migration with two Java services | records where the old and the new service differ |
| `s27_*.py` | a cost office for AI | the one ledger entry for the price rise |
| `s28_*.py` | an operations desk | daily problems worked from start to end |
| `s29_*.py` | an assurance office | its verdicts |

Their exports and saved reports are here too, because the local audit reads all of them. Their pages, documents and own tests are not, apart from a few form and table helpers in `meridian/web/pages_forms.py`.
`loyalty/` is here only so that Stage 26's demo can compare its fingerprints with the saved run. `s30_*.py` is this project.

More: [diagrams and data](docs/stages/30/ARCHITECTURE.md), [API contract](docs/API_CONTRACT.md), [decisions and reasons](docs/DECISIONS.md), [security](SECURITY.md).

## Results

Every figure comes from a file in [`reports/stage-30/`](reports/stage-30/). "Projected" means calculated from made-up inputs.

| What | Result | Label |
|---|---|---|
| Outlook for the year | $83,557,800 before, $91,736,700 after both shocks, $114,000,000 without any AI spending ([`combined_shock.json`](reports/stage-30/combined_shock.json)) | synthetic · unverified (assumption) |
| Value over five years at 10% | $33,313,153 before and $22,316,279 after. Of the loss, $644,813 comes from the price rise (the same file) | synthetic · projected |
| The price rise | one entry in the ledger. Counted twice, the outlook would be $91,566,600 (the same file) | synthetic · unverified (assumption) |
| Totals that equal their records | 16 of 16, none on a stand-in ([`board.json`](reports/stage-30/board.json)) | synthetic · measured |
| Savings with an invoice | $1,150,000 before and $730,000 after one challenge ([`story.json`](reports/stage-30/story.json)) | synthetic · measured, on made-up invoices |
| Approvals that had to be refused | 3 of 3: by the author, during a challenge, and of an old version (the same file) | synthetic · measured |
| Let the refund agent work alone? | no. 8 of 27 proposals were wrong, and without a person the business case loses $49,342 a month ([`automation.json`](reports/stage-30/automation.json)) | synthetic · measured, and projected for the loss |
| The local audit | 7 of 7 checks fine, over 179 files of all ten stages. It is a self-review ([`audit.json`](reports/stage-30/audit.json)) | synthetic · measured |
| Scenarios 28, 29 and 30 | 3 of 3 as expected ([`scenarios_observed.json`](reports/stage-30/scenarios_observed.json)) | synthetic · measured |

**This adds up made-up parts.** It shows that a total can be traced to its records. It cannot be better than the figures below it, and it proves nothing about a real company.

**Later runs with real models are not on this page.** On 2026-12-27 two real AI models were asked the questions of six earlier stages. Their saved results are in [`reports/real-runs/`](reports/real-runs/), because the audit
reads that folder. The board page still shows the figures from before those runs.

**Not measured yet:** the speed of the pages, and whether a real board could use them.

## Design at scale

This section is a plan. The code runs on one computer.

**Model choice.** A summary written by a model can hold a figure that nobody can trace. Here every sentence with a figure is a template filled from a record, so no model is used, and the cost of AI per 1,000 requests is
$0.00. If a model ever helped, it would only suggest questions about a page. The default would be Claude Haiku 5.5, tested on held-out cases first, with injection and refusal cases. It would never write a figure.

**Personal data and separate tenants.** The page holds amounts, roles and record numbers, and no customer. A division cannot open it. At scale, each group would get its own encrypted store and keys, and real sign-in would
replace the demo personas.

**From 10,000 to 1 million users.** Few people read a board page. Here users are the customers of the divisions whose records are added up. None of the steps below is tested.

| Users | What changes |
|---|---|
| 10,000 | a data platform with access rights and an owner for each file, and the closed books of each division |
| 100,000 | totals worked out in the background, with a message to the owner when a file changes |
| 1 million | a store in each region, and totals that are updated from changes instead of read again |

**Monitoring and catching wrong answers.** Watch the state of each total, open challenges and the age of the evidence. The local audit compares checksums, decisions and totals. Nothing alerts anyone today.
[Operations](docs/stages/30/OPERATIONS.md) lists the signals and limits.

**When it breaks.** A missing or changed file makes its totals "unavailable", and nothing that rests on them can be recommended. If a record changes between the recommendation and the vote, the vote is refused. If a second
entry for the price rise appears, there is no outlook. Each of these has a test.

## Run locally

You need Python 3.11 or newer. The demo works offline and needs no install. From this folder:

```
python -m meridian demo         rebuild everything from the fixed seed
python -m meridian serve        open http://localhost:8023/board
```

For a live run, use `python -m meridian reset` and `python -m meridian demo --stage 30 --fresh` instead: the totals are ready, and nobody has recommended anything.

The [walkthrough](docs/stages/30/WALKTHROUGH.md) takes about ten minutes. To run the tests as well, set up the tools:

```
python -m venv .venv
.venv\Scripts\activate          (Windows)
source .venv/bin/activate       (macOS or Linux)
python -m pip install -e ".[dev]"
```

| Command | What it does |
|---|---|
| `python -m meridian test` | runs the tests |
| `python -m meridian scenarios` | runs scenarios 28 a challenged saving, 29 a model that retires, 30 a demand for full automation |
| `python -m meridian audit` | checks the exports, decisions and scenarios of all ten stages. It writes no file |
| `python -m meridian export` | writes the read-only snapshot to `dist/snapshot-30`, after a scan for private text |
| `python -m meridian reset` | deletes the synthetic database, and refuses any other file |
| `bash tools/rebuild.sh` | rebuilds every saved result and compares it byte for byte |

The browser tests also need:

```
python -m pip install -e ".[browser]"
python -m playwright install chromium
npm install --prefix . --no-save axe-core@4.14.1
```

Keep `--prefix .`: without it, npm may change packages in a parent folder.

To open the Results Explorer on your computer, in its own environment so the app stays free of dependencies:

```
python -m pip install -r explorer/requirements.txt
python -m streamlit run explorer/streamlit_app.py
```

It reads the saved files in `reports/stage-30/` and `exports/stage-30/`. It calls no model and saves nothing. A test fails if a figure on it differs from the saved report.

With Docker, `docker build -t board-office .` and `docker run --rm board-office` rebuild the results. The container does not serve the app.

## Limitations

- The figures of the four divisions, the three invoices and the company to buy are made up.
- The page adds up other stages' figures. It cannot be better than they are.
- The outlook counts a full year of benefit from the first day, which is generous. The cash of the hotel pilot is a model.
- The first of the four cases has no price rise, because the investment office did not work out the two together. The page says so.
- What it costs to stop all AI spending is not known.
- The app keeps the CFO's answer to an open question. It cannot tell whether the answer is true.
- The audit is a self-review by the author's own code. The same author wrote the rules, the cases and the expected answers.
- Personas are not sign-in. Do not put this on a network.
- It was tested in Chromium only. No screen-reader user has tested the pages.
- One person played every role, and nobody independent has reviewed the work.
- You can read this code, but it has no open-source licence ([`LICENSE`](LICENSE)). Please ask before reusing any of it.

Other work in this portfolio: [vamsialla.com/projects.html](https://vamsialla.com/projects.html).
