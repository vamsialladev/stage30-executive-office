# Meridian Circle: the old loyalty service

A small Java 8 command that keeps the points of a store chain's loyalty program. **The company is fictional and all data is synthetic.** Rates, limits and members are made up. The member directory is a **MOCK**: a folder of recorded SOAP answers.

It follows the [rules](../../docs/stages/26/BUSINESS_SPEC.md) and the [service contract](../../docs/stages/26/SERVICE_CONTRACT.md). Choices that the two pages leave open are in [NOTES.md](NOTES.md).

"Old" is a role in the story. An AI model wrote this program in December 2026 from the two pages, without seeing the new service.

## Build and run

Only Docker is needed. From the root of the repository:

```
python -m meridian contract
```

That builds this program with Java 8, runs it on Java 8 and compares it with the new service. To use it alone, build it with Maven in a Java 8 container and run:

```
java -jar legacy.jar batch  <file> <directory> <state> <out>
java -jar legacy.jar expire <date>             <state> <out>
```

| Exit code | Text on standard error |
|---|---|
| 0 | |
| 1 | `IO_ERROR`, not in the contract, see `NOTES.md` |
| 2 | `BAD_FILE` |
| 3 | `DIRECTORY_UNAVAILABLE` |
| 4 | `USAGE` |
| 5 | `BAD_STATE` |

The `Dockerfile` adds the jar to a Java 8 runtime with a user that is not root.

## Files

| Path | Content |
|---|---|
| `src/main/java` | The program. `Main` is the command, `BatchRun` the rules, `ExpiryRun` the expiry, `StateFile` the state |
| `src/test/java` | JUnit tests. They work offline with their own small inputs |
| `../contract/saved/` | Its saved answers, with checksums. Nobody edits them |

## Limits

- One run at a time for each state file. There is no lock.
- Everything is held in memory.
- It is built for Java 8. The contract run also starts it on Java 21, where it gives the same answers to the 120 records. The expiry was not tried there.
