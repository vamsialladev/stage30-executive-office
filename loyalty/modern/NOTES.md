# Notes: readings and findings

Fictional company, synthetic data. "Rules" is `BUSINESS_SPEC.md`, "contract" is `SERVICE_CONTRACT.md`. Written by the AI session that built this service, and brought in as it was, except for the first row below.

## 1. What is wrong or unclear in the two pages

| Where | Finding | What was done |
|---|---|---|
| **The example summary.** Contract, section 3 | The example has the counts of `contract/batch_120.csv` (120, 79, 8, 33) but 10436 points. This service posts **13205** for that file. A separate recount in Python, sharing no code, also gives 13205 | The rules were followed, not the example. **Settled:** the example was out of date, and the page now shows 13205 |
| Contract, section 5, example state | `MC-000001` earns on 2027-01-04 and expires on 2027-01-31. The 24-month rule does not allow that. `T-00004` also differs from the batch file | Taken as an example of the format only. The reader does not check whether an expiry was due |
| Contract, section 8, V3 and `EVENT_TIME_MISSING` | V3 adds an event time to each ledger entry, but the ledger refuses updates. So entries of release 1 stay without one, and expiry is refused on such a database for good | No update was hidden in the migration. The way out is tested: export the state, import it into a new database, run expiry there |
| Contract, section 9 | An unknown event **type** also refuses the file, but the only fitting code is named `UNKNOWN_EVENT_VERSION` | That code is used for an unknown type and for an unknown version. Every other fault is `BAD_FILE` |
| Contract, section 8, refusals | No code for unknown paths, wrong methods, or an unexpected failure | `NOT_FOUND`, `METHOD_NOT_ALLOWED`, `BAD_REQUEST`, `INTERNAL_ERROR`, in the same JSON form |
| Rules, section 8 | It names `fixtures/expiry_cases.csv`, which is not here | The three `contract/expiry_seed_*.csv` files were used |

## 2. Readings: files and records

| Question | Decision |
|---|---|
| Is the directory needed if no record asks for a member? | Yes. A missing folder or `NOT_FOUND.xml` refuses every new batch. A broken answer of one member refuses only a batch that asks for that member |
| Who is asked for? | Members of records that reach check 7. A repeat, or a record with a bad time, asks nothing. Each member is asked once in a batch |
| `NOT_FOUND.xml` | Any answer with the fault `MEMBER_NOT_FOUND` means "unknown member". Another fault means "unavailable" |
| Where do waiting reversals stand in `postings.csv`? | At their own line, because the file is ordered by line. In the ledger and in the outbox they come last, as they were posted |
| Does `summary.json` end with a line feed? | Yes, as all five files |
| Size of 5 MB | 5 × 1024 × 1024 bytes. Exactly that size is accepted. It also holds for `POST /v1/state`, so a larger exported state cannot be imported |

## 3. Readings: state file

| Question | Decision |
|---|---|
| Lines in another order | Refused. The order is part of the format, and sorting would be a repair |
| Last line feed missing | Accepted, as in a batch file. `END` still proves that the file is complete |
| Content that the rules cannot have produced | Refused as `BAD_STATE`. For example: a posted reversal without its target or with other points, a second reversal of one target, a redemption whose points differ from its field, an `E` line without its `R` line. The ledger could not hold it or could not undo it later. The points of an earning are only checked for not being negative, because the file has no level |
| "A member that is already here" | A member with a posting here. A member with only rejected records here can still be taken over. In the file, only members with a posting count |
| `transactions`, `members` in the answer | All `T` lines, and members with a posting |
| A month that ran here and also in the file | The run here stands, with its date. The entries of the new members are added to that month |
| A month that ran only in the file | It counts as run here too, because the state file needs its `R` line. Members who were here before are caught by the next month's run |
| Reason of a rejected record that was taken over | Not in the format, so it stays empty |

## 4. Readings: REST

| Question | Decision |
|---|---|
| Order of refusals of a batch | Key, size, file, then `KEY_CONFLICT`, then directory |
| Same content | The same bytes. The same records sent once as CSV and once as events under one key are a `KEY_CONFLICT` |
| Content type of a request | Not checked. The contract lists no refusal for it, and the content itself is checked strictly |
| Field names not in the contract | `batch_id` and the figures side by side; `rejected_records` with `line`, `txn_id`, `reason`; `records`, `posted`, `ignored`, `rejected`, `batch_points`, `taken_over_points`, `expiry_points`, `ledger_points`, `balance_points` in the reconciliation |
| `reconciled` | Records = posted + ignored + rejected. The points in the batch summaries, plus taken over, plus expiry = the sum of the ledger = the sum of the balances |
| `points` of an expiry run | Negative, as in `expiry.csv` |
| `last_activity` | A date, `YYYY-MM-DD` |
| Health | `status` is `UP`, `schema_version` is a number, `drill` is empty in normal use. Without the database: 503 |
| Empty file of events | `BAD_FILE`, as an empty batch file |
| Events: more than the page says | Refused: a ninth field in the record, a name given twice, an empty line, a carriage return, a zero character, half a character pair. Accepted: other names beside `record` |

## 5. Readings: database and events

| Question | Decision |
|---|---|
| Where is an expiry entry? | In the ledger, with its month. So release 1, which only adds up the ledger, still sees the right balances |
| Unique transaction ID | An ID may be any text, and a normal unique index in PostgreSQL refuses long texts. The rule "one owner for each ID" is an exclusion constraint on a hash index. The ledger uses normal unique keys on row numbers |
| Release 1 on a newer schema | It ignores newer migrations, names all columns, and its entries get no event time and the origin `modern` |
| "They wait for each other" | Requests wait in line inside the program, then take an advisory lock in PostgreSQL. Publishing waits in the same line |
| `replay-posted-twice` | The second entry has no transaction row number, so no unique key stops it. Its event has the same `event_id` |
| `crash-in-batch` | It also stops at a batch without postings |
| `crash-after-publish` | It does not stop if no event was waiting |
| Broker folder cannot be written | 500 `INTERNAL_ERROR`. The file is cut back to its old length and the events keep waiting |
| How fast is `DATABASE_UNAVAILABLE`? | About 3 seconds if the database is away when the request starts. If it freezes in the middle of a request, that request waits up to 30 seconds for each answer. After the database is back, a few more 503 answers are possible, because the pool pauses between its tries to connect |
| The keys `.` and `..` | Allowed by the contract, but no address can name such a batch, so it cannot be read back |
| Failure of the database while a commit is under way | The answer is 503, but the commit may have worked. Sending the same request again gives the right answer |

## 6. Dependencies

Only the ones that were asked for. JSON uses Jackson, and the connection pool is HikariCP. Both come with the Spring Boot starters.
