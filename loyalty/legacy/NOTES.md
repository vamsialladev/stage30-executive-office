# Notes on the two pages

Fictional company, synthetic data. "Rules" is `BUSINESS_SPEC.md` 1.0, "contract" is
`SERVICE_CONTRACT.md` 1.0.

## Wrong, or in contradiction

1. **The sample summary does not fit the batch file.** Contract section 3 shows 79 posted, 8 ignored,
   33 rejected and `points_posted` 10436. With `contract/batch_120.csv` this program gives the same
   three counts, but 13205 points. A separate calculation from the file and `members.csv`, without
   the Java code, also gives 13205. So the sample is treated as an example of the format, and the
   code was not bent to it. **Settled:** the sample was from before `T-00030` got the points of the
   Stage 28 case. The contract now shows 13205.
2. **The sample state could not come from a real run.** It expires points in January 2027 that were
   earned in January 2027, and `T-00004` has another amount than in the batch file. Read as an
   example of the format.
3. **Rules section 10: sum of all postings = sum of all balances.** This is true only without earlier
   batches and expiry. The contract's version (before + posted = after) is used.
4. **Rules section 1: the level is saved with the posting.** The state file has no field for it. The
   signed points are saved, and nothing is calculated again, so no result changes.
5. **Rules section 8 names `fixtures/expiry_cases.csv`.** It is not in this folder. The three seeds
   in `contract/` were used.

## Readings that had to be chosen

### Refusals and exit codes

6. **Several things wrong at once.** The order is: arguments, batch file, state, directory.
7. **A batch file that is missing or cannot be read** is `BAD_FILE`.
8. **`<out>` is an existing file, or an argument is empty:** `USAGE`.
9. **A disk or permission problem while writing** has no code in the contract. It gives exit code 1 and
   `IO_ERROR`. Outputs already moved into place are deleted, and the state stays.
10. **"No output exists" after a refusal** is read as: this run writes none. Files of an earlier run in
    the same folder are not deleted.
11. **Folders of `<out>` and `<state>` that do not exist** are made. Not after a refusal.
12. Standard error has only the code and a line feed. Standard output stays empty.

### MOCK directory

13. **A missing folder or `NOT_FOUND.xml`** refuses every batch, also one that asks for no member. The
    contract calls the directory unavailable in that case.
14. **Only members that reach check 7 are asked for.** A broken answer for a member who appears only in
    repeats or in records with a bad type or time does no harm.
15. **The request's element name is not given.** `GetMemberRequest` with `memberId` was chosen. It has
    no effect on the outputs.
16. **An answer must be** a SOAP 1.1 message with exactly one `memberId` and one `level`, or a fault.
    The texts are compared as they are, without trimming. A fault other than `MEMBER_NOT_FOUND`
    means unavailable. `MEMBER_NOT_FOUND` in a member's own file means an unknown member.

### State file

17. **Lines in the wrong order are refused.** The contract gives the order but does not list this under
    refusals. Accepting the file and writing it back sorted would be a repair.
18. **The line feed after `END` is needed.** Without it the file may have been cut. An empty file, a
    carriage return, a zero character or bytes that are not UTF-8 are refused too.
19. **What makes a line unreadable:** a wrong number of fields, a number in another form than this
    program writes (`+5`, `05`, `-0`), a rejected line with points, a posted line with an unknown
    type, a bad time or a bad member number, a posted EARN below zero or REDEEM not below zero, a run
    date outside its month, an expiry entry that is not negative or has no `R` line. Posted lines
    need a real time because expiry depends on it.
20. **What is not checked:** whether posted points fit the amount (the level is not in the file), and
    whether the target of a posted reversal is there and fits. The contract does not ask for it.

### Batch and expiry

21. **A waiting reversal passes checks 4 to 7 at its place in the file.** Only checks 12 to 16 are made
    again at the end. So a waiting reversal of an unknown member is `UNKNOWN_MEMBER` at once.
22. **A waiting reversal does not reserve its target.** A later reversal that finds the target is
    posted first, and the waiting one is then `ALREADY_REVERSED`.
23. **A posting made on the second try** is listed at the line of its record.
24. **`-1.5` points** are `FRACTIONAL_POINTS`, and `-0` is `NOT_POSITIVE`: check 9 comes before 10.
25. **An expiry run for a month before one that already ran** is allowed. Only the same month counts
    as repeated.
26. **An expiry run without a state file** is a run with no members. It is written to the new state, so
    the month counts as done.
27. **A positive balance without any activity** cannot come from real runs, only from a state made by
    hand. It never expires.
