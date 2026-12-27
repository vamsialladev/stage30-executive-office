# Decisions

How this repository was built, and why. The simulated business decisions are separate records, in `exports/stage-30/decisions.json`.

An AI coding assistant (Claude Code) drafted these. The owner approved D-01 to D-06, D-19 and D-23 on 2026-12-21, and decided D-75 on 2026-12-25. No review of
D-56 to D-60 is on record. The part about this stage says what the owner has reviewed there. Numbers follow the private working repository, so there are gaps. The missing ones are about other stages.

## Core

**D-01. Standard library only, one process, one SQLite file.** The app has no runtime dependencies. A reader can run it
offline with Python alone. The cost is a hand-written router and HTML templates. Revisit if a second service or more
than one writer is needed.

**D-02. State is the last event, never a separate field.** A restart recovers every case from the log. Database triggers
refuse edits and deletions on the append-only tables. The cost is that listing cases needs a join.

**D-03. Money is whole cents, rounded once, half away from zero.** Ratios stay exact until display. This keeps the two
$5,250 results equal instead of nearly equal.

**D-04. A simulated clock.** Nothing in the demo reads the real time, so two runs give identical files. Speed is the
exception. It is measured by `bench` and kept in its own report.

**D-05. Personas, not sign-in.** The app has a fixed list of identities to show who may do what, and each stage adds its own. This is not authentication, so
the server binds to this computer only and refuses any other host name.

**D-06. The manifest names the last commit that changed an input.** An export cannot contain the hash of the commit that
stores it. `code_dirty` says whether uncommitted changes were present.

**D-19. Notes are redacted before they are stored.** Email addresses, account numbers and phone numbers are removed first, so
they never reach the log or the exports. It works by pattern and can miss unusual formats.

**D-23. The snapshot is scanned before it is written.** Any finding blocks the whole export. The scan is pattern-based, so a
person should still read public files.

## Code that several stages share

**D-56. One list of stages.** The commands, server, snapshot and CI named Stages 23 and 24 one by one. Eight more stages would have edited the same lines, often
at the same time. A new stage now adds one entry to `meridian/stages/index.py` and its own files. We did not build a plugin system that finds stages
by itself: a list is easier to read, and the order matters, because each stage reads what earlier ones exported.

**D-57. The shared levers live in a child of the baseline.** A funding cut and a vendor price rise must change several stages under one scenario ID. The baseline
holds Ledgerline's assumptions and is never edited, so `SCN-FY27-GROUP` is its child. It must keep the baseline's seed, period, currency and boundary.

**D-75. Four statuses, and a note for made-up inputs.** A status is measured, projected, target or unverified. A planning input that somebody made up is
"unverified" with the note "assumption". It is not a fifth status. The publication scan lets "unverified" into a public file only with that note, in every file type.
Any other unverified figure still stops the snapshot. The owner decided this on 2026-12-25.

**D-58. One evidence ID holds one result.** `store` used to replace a record that had changed, which could turn an invalidated result back into a current
one. Now a new result needs a new ID. The demos rebuild from an empty database, so nothing else had to change.

**D-59. The group office is a tenant of its own.** Governance, assurance and the board belong to no division. Their people read published exports. The server
refuses them any division's case, like any other tenant.

**D-60. The verified total says what it left out.** A withdrawn saving stays in the ledger and stops counting. A smaller total with no explanation would look
like a mistake, so the answer lists each entry it skipped and the reason. Time, cash and revenue are never summed together.

## Stage 30, executive office

The owner approved the plan on 2026-12-25. An AI coding assistant (Claude Code) made the choices below while building. They and the four recommendations, DEC-300001 to DEC-300004, are
**drafted by AI, pending Vamsi's review**.

**D-140. The board page reads published files and never works out another stage's figure.** *(Drafted by AI, pending Vamsi's review.)* If Stage 21 has not worked out a case, the page says so. Two calculations of one figure would sooner or later differ.

**D-141. A total that does not match its records is not shown.** *(Drafted by AI, pending Vamsi's review.)* "Unavailable" is better than a wrong figure, and it is never shown as zero.

**D-142. "Integrated" and "true" are different words.** *(Drafted by AI, pending Vamsi's review.)* The state says that the records are there and add up. The label beside it says whether they are measured, projected or made up.

**D-143. Nothing is approved on a stand-in.** *(Drafted by AI, pending Vamsi's review.)* While Stage 26 was missing, four files stood in for it, and its line was visible and not up for approval. Its real export replaced them on 2026-12-26. The line is still not up for approval, because the CTO (simulated) has not decided.

**D-144. The board does not decide for somebody else.** *(Drafted by AI, pending Vamsi's review.)* Three decisions of Stage 25 are still proposed, so the line that rests on one of them is not up for approval. The same is true for a decision that is refused, too old, or without current evidence.

**D-145. A withdrawn saving makes the whole version out of date.** *(Drafted by AI, pending Vamsi's review.)* The board then has to look again, although the recommendation is the same. That costs a step and keeps every approved page true.

**D-146. Every role sees every gap.** *(Drafted by AI, pending Vamsi's review.)* A role view has fewer headlines and the same list of problems.

**D-147. The one-year outlook never stands alone.** *(Drafted by AI, pending Vamsi's review.)* Stopping all AI spending gives the best single year. The five-year value stands beside it on the page and in the documents.

**D-148. The crisis comes before the purchase, also when the purchase is ready.** *(Drafted by AI, pending Vamsi's review.)* The same people run both. A new crisis pauses work that has started. Three questions stay open after the crisis, and a "no" keeps them open, so the integration still does not start.

**D-149. No points for the three ways to get a new team.** *(Drafted by AI, pending Vamsi's review.)* Most answers are not known yet. A score would hide that.

## About this public copy

A script builds it from the private repository: this stage's files, one commit, and no history. This stage reads what earlier ones published, and its code uses some of
theirs. So the modules that are really imported are here too, unchanged except for one comment: all nine earlier stages, 21 to 29, because this office reads what each of them published. Their pages, documents, reports and own tests are not. The saved results come
out the same to the byte. The cost: `code_revision` in the exports names a commit that a reader cannot look up.
