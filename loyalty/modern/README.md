# Meridian Circle: the new loyalty service

A points ledger for a store chain, in Java 21 with Spring Boot, Flyway and PostgreSQL 17. **The company is fictional and all data is synthetic.** Rates, limits and members are made up. The member directory is a **MOCK**: a folder of recorded SOAP answers. The event broker is a **MOCK**: a folder of files.

It follows the [rules](../../docs/stages/26/BUSINESS_SPEC.md) and the [service contract](../../docs/stages/26/SERVICE_CONTRACT.md). Choices that the two pages leave open are in [NOTES.md](NOTES.md). An AI model wrote it from the two pages, without seeing the old service or its answer for any record.

## Build and run

Only Docker is needed. From the root of the repository:

```
python -m meridian contract
```

That builds this program, runs it with PostgreSQL and compares it with the old service. The JUnit tests, with a database of their own, run with `python -m pytest tests/loyalty`.

## Settings

| Variable | Meaning |
|---|---|
| `DB_URL`, `DB_USER`, `DB_PASSWORD` | PostgreSQL 17. All needed, no defaults |
| `LOYALTY_DIRECTORY` | Folder of the MOCK member directory. Needed |
| `LOYALTY_BROKER` | Folder of the MOCK event broker. Needed, must be writable |
| `LOYALTY_DRILL` | Empty in normal use. It plants a mistake or a crash for a test. An unknown value stops the program at the start |

There is **no sign-in**. It is meant for a test on one computer, not for a network.

## Files

| Path under `src/main` | Content |
|---|---|
| `java/…/rules` | The rules and the file formats. No Spring, no database |
| `java/…/directory` | The member directory: an interface, and the MOCK with SOAP messages |
| `java/…/ledger` | Batches, expiry, state and balances, with their SQL |
| `java/…/events` | Events in, the outbox, the MOCK broker |
| `java/…/web` | REST and errors |
| `java/…/Drills.java` | All planted mistakes and crashes |
| `resources/db/migration` | V1 to V4 |

[`release-1.patch`](../contract/patches/release-1.patch) turns this source into the earlier release, with V1 and V2 only. The tests use it to show that the earlier program still works on the newest schema.

## Limits

- One batch at a time.
- A database that release 1 wrote to can never run the expiry, because its entries have no event time and the ledger refuses edits. The way out is to export the state and import it into a new database.
- An exported state of more than 5 MB cannot be imported.
