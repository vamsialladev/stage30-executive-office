# Architecture

The group is fictional and the data is synthetic. **None of these roles is part of anybody's employment history. The executives, the board and their approvals are simulated.** No AI model is called and no money moves.

The board page adds up what other stages published. It opens no other stage's database and works out no other stage's figure again. `s30_inputs.py` reads and checks the files. `s30_board.py` holds the
headlines, the comparison and the gaps. `s30_office.py` checks the role, keeps every version and writes each step to a log that is never edited. The choices behind it are
[D-140 to D-149](../../DECISIONS.md#stage-30-executive-office).

## Why there is no AI model

A summary written by a model can contain a figure that nobody can trace. Here every sentence with a figure is a template filled from a record.

## Context

```mermaid
flowchart LR
  ex["Exports of<br/>Stages 21 to 29"] --> check
  subgraph app["Board office, on this computer only"]
    check["Check checksums,<br/>period, currency"] --> heads["16 headlines,<br/>each the sum of its records"]
    own["Division figures<br/>and three invoices"] --> heads
    check --> gaps["Missing, simulated,<br/>failed, open"]
    heads --> pack["Page version"]
    gaps --> pack
    pack --> views["13 role views"]
  end
  caio["Chief AI Officer"] -->|recommends| pack
  board["Board chair"] -->|challenges, approves| pack
  cfo["CFO"] -->|withdraws a saving| own
  pack --> out["exports/stage-30"]
```

## A challenged saving

```mermaid
sequenceDiagram
  participant A as Chief AI Officer
  participant S as Server
  participant B as Board chair
  participant F as CFO
  A->>S: recommend version 1, savings $1,150,000
  B->>S: challenge FIN-300002
  B->>S: approve version 1
  S-->>B: refused, the CFO has not answered
  F->>S: withdraw it, the invoice is for FY2026
  S->>S: keep the invoice, stop counting it
  A->>S: recommend version 2, savings $730,000
  B->>S: approve version 2
  S-->>B: approved, version 1 stays readable
```

## What makes a headline "integrated"

| State | When | On the page |
|---|---|---|
| Integrated | every record comes from a published file with a right checksum, all evidence counts, and the records add up to the stage's own total | the figure |
| Simulated input | it rests on a stand-in | the figure, marked SIMULATED ONLY |
| Out of date | one piece of evidence has expired or was withdrawn | the figure, with the reason |
| Unavailable | a file is missing or damaged | no figure, and never zero |
| Does not add up | the records and the stage's total differ | no figure |

"Integrated" is about the plumbing. It does not make a made-up input true. The label next to it says measured, projected or unverified, and a sum takes the weakest label of its parts.

## One dataset

Every page and every role view shows the same dataset ID. The ID is worked out from the checksums of all input files, our own figures and the savings that count. So it changes when any record changes, and then an
open version cannot be approved. It also changes when the code revision of a stage changes, because that is part of the files.

## Data in and out

- **In:** the files of Stages 21 to 29, in [`exports/`](../../../exports/). Without Stage 21 or 27 the demo stops, because there is no portfolio.
- **Stage 26** came last. This stage was built on four stand-in files for it, marked SIMULATED ONLY. Its real export took their place on 2026-12-26, and the reader did not change. The files stay in
  [`fixtures/upstream/stage-26/`](../../../fixtures/upstream/stage-26/) for a folder in which Stage 26 has published nothing. A headline or a line that rests on them is marked and is not up for approval.
- **Stage 25** plans for a hiring freeze, under its own variant of the shared scenario. The page says so.
- **Out:** six files and a manifest in `exports/stage-30/`, with a schema each.

## What would change in production

| Today | In production |
|---|---|
| Files on one computer | a data platform with access rights and an owner for each file |
| Made-up division figures | the closed books of each division |
| An invoice is a line in a file | a link to the accounting system |
| A menu to pick a person | company sign-in |
| Changed files are noticed when somebody opens a page | a message to the owner when a file changes |
