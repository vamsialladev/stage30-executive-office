# Operations

The group is fictional and the data is synthetic. **None of these roles is part of anybody's employment history. The executives, the board and their approvals are simulated.** This runs on one computer. No service level is promised to anyone.

## Targets and measurements

The targets are proposals for a pilot.

| Objective | Target | Result |
|---|---|---|
| Headlines that equal the sum of their records | all | 16 of 16 (synthetic · measured, [board.json](../../../reports/stage-30/board.json)) |
| Headlines without a stand-in | all | 16 of 16 (the same file) |
| Ledger entries for the price rise | 1 | 1 (synthetic · measured, [combined_shock.json](../../../reports/stage-30/combined_shock.json)) |
| Approvals that had to be refused | 3 of 3 | 3 of 3 (synthetic · measured, [story.json](../../../reports/stage-30/story.json)) |
| Speed of the pages | not set | not measured yet |

## What to watch

Nothing alerts anyone today, and nothing runs on a schedule. The limits are proposals.

| Signal | Where | Act when |
|---|---|---|
| State of the headlines | **Decision** page | one is not "integrated" and was before |
| Open challenges | **Decision** page, cost avoided | one waits longer than two working days |
| Age of the evidence | each headline | older than 90 days |
| The local audit | `python -m meridian audit`. It also reads this stage's own export | any check says "failed" |
| Watch list | **Gaps** page | the date to look again arrives |

## When something fails

| What happens | What the app does | Test |
|---|---|---|
| An invoice is for another year | the page shows the year. A person has to challenge it, and then it cannot stand | `test_an_invoice_of_another_year_cannot_stand` |
| One cent differs between a record and its total | no headline, no comparison and no recommendation | `test_a_withheld_figure_stays_away_everywhere` |
| A decision is refused, too old, or lost its evidence | its line is not up for approval | `test_a_line_needs_a_decision_that_counts` |
| A stage's file is missing | its headlines say "unavailable", never zero | `test_missing_stage_shows_unavailable_not_zero` |
| A file was changed by one character | the same, and the audit fails | `test_real_inputs_are_read_with_checksums`, `test_the_audit_notices_a_changed_file` |
| The price rise is in the ledger twice | no figure and no recommendation | `test_a_second_entry_for_the_rise_is_noticed` |
| Two divisions disagree about a charge | no group result, and the page names the charge | `test_a_charge_that_one_side_did_not_book_is_named` |
| A record has another shape | that headline is unavailable, and the others stay | `test_a_damaged_record_is_no_crash` |
| A record changes between the recommendation and the vote | the vote is refused | `test_changed_evidence_invalidates_approval` |
| Four approvals at the same moment | one decision | `test_two_clicks_at_the_same_time_decide_once` |
| No portfolio at the full demo | nothing runs and nothing is written | `test_without_a_portfolio_nothing_runs` |

## The board challenges a saving

1. As Board chair, open **Cost avoided, with an invoice**, choose the entry and say what is wrong.
2. As CFO, open the same page. Withdraw it, or say why it stands. A withdrawn invoice stays on record.
3. As Chief AI Officer, recommend the page again. The old version cannot be approved any more.

A saving of another stage is challenged in that stage.

## A crisis

1. The payments operations manager opens it on **Crisis and purchase**. The page lists what three stages already know.
2. Write one message each to staff, customers and the board. Say what is not known and when the next message comes. **The app sends nothing.**
3. Close it when all three have a message. Until then no integration work can start, and work that has started is paused.

A second crisis can be opened after the first one is closed. It needs its own three messages.

## Back up, restore and roll back

- **Demo data** needs no backup. `python -m meridian demo` rebuilds it.
- **A withdrawn saving cannot come back in the app.** It needs a new entry with new evidence.
- **Restoring a copy of the database** was not tested for this stage.
- **The software:** go back to the commit before. No other stage reads Stage 30's files.
