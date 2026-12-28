# Review package

What to inspect, and what is not proven. The group is fictional and all data is synthetic. **None of these roles is part of anybody's employment history. The executives, the board and their approvals are simulated.**

**Independent review: pending.** A second AI agent read the code and the documents without the plan's author. Its 19 findings, 5 of them serious, are fixed or written down here. That is not an independent review. The owner approved the plan on 2026-12-25. The four recommendations and the choices D-140 to D-149 were drafted by an AI coding assistant and approved by Vamsi on 2026-12-27.

| Area | What to read | What backs it up | Not proven |
|---|---|---|---|
| The recommendation | [Board paper](BOARD_PAPER.md) | `test_the_board_does_not_decide_what_is_open_or_made_up` | that a real board would agree |
| Every total | [CFO reconciliation](CFO_RECONCILIATION.md) | `test_all_headlines_reconcile_to_records`, `test_every_headline_is_the_sum_of_its_exported_rows` | the inputs. Most are made up |
| Both shocks, once | [combined_shock.json](../../../reports/stage-30/combined_shock.json) | `test_combined_shock_counts_everything_once`, `test_vendor_increase_appears_once` | the size of the shocks |
| A challenged saving | [Decision log](DECISION_LOG.md) | `test_invalid_savings_reduce_total`, `test_nobody_approves_while_a_challenge_waits` | that finance would find the wrong invoice. The page shows its year, and a person has to notice it |
| Crisis before purchase | [Crisis and purchase](CRISIS_AND_PURCHASE.md) | `test_crisis_before_integration`, `test_a_message_says_what_is_not_known` | that the messages would help anybody |
| Full automation | the same document | `test_full_automation_is_refused_and_stays_refused_without_evidence` | three separate reasons. Stages 22 and 29 share one test, and it is about another system |
| 13 views | [Annual report](ANNUAL_REPORT.md), `/board/role/...` | `test_views_share_dataset_and_show_failed_controls`, `test_every_role_gets_the_same_dataset` | that each role would ask this question |
| Nothing private | [audit.json](../../../reports/stage-30/audit.json) | `test_private_files_never_exported` | names that the search does not know |
| Pages | [Walkthrough](WALKTHROUGH.md) | `test_a_challenged_saving_changes_the_total_and_the_version`, `test_a_reader_gets_to_the_records_with_the_keyboard`, `test_board_pages_pass_axe` | screen-reader use, and browsers other than Chromium |

Scenarios: 3 of 3 (synthetic · measured, [scenarios_observed.json](../../../reports/stage-30/scenarios_observed.json)). The same author wrote the rules, the cases and the expected answers.

## Differences from the approved plan

| Planned | Built |
|---|---|
| All nine earlier stages | all nine. Stage 26 was a stand-in until 2026-12-26 |
| All 30 scenarios | all 30 |
| A board deck as a file | pages and a short [board paper](BOARD_PAPER.md). No slides |
| A CEO briefing and a five-year outlook as separate files | the first page of the board paper, and a table in the CFO reconciliation |
| Changes to the public website | in the website repository, and not here |
| "Avoided cost" | only savings with an invoice, and the invoices are made up |

## Limits that stay

- Stage 21 did not work out $50,000,000 with the price rise. So the first case has no price rise, and the page says so. The case with the cut alone stands beside it.
- The app cannot tell whether the "yes" of the CFO to an open question is true. It keeps who said it, and when.
- The clock of the demo moves with each saved step. Evidence that ends in July 2027 ends only when somebody moves the clock.
- "Exactly one owner" is a check of the wording. A made-up role name passes.

## For a human reviewer

1. Add up the outlook by hand: $114,000,000 - $34,950,000 + $15,276,800 - $5,500,000 + $3,080,000 - $170,100.
2. Read who disagrees. Would you take the better year or the better five years?
3. Change one digit in `exports/stage-27/cost_ledger.json`, open the page, and put it back.
4. Read the list of gaps. Which one would you want closed before you vote?
