"""The contract run: both loyalty services, for real, in containers. `python -m meridian contract`.

It posts the same records to the old service (Java 8) and the new one (Java 21), compares every answer, plants five
faults, crashes the service twice, breaks a migration, moves a group of members and moves it back. Every check keeps
what was expected and what came back. The result is saved, and `demo` and the pages show that saved run.
"""

from __future__ import annotations

import csv
import hashlib
import http.client
import importlib.util
import io
import json
import threading
import time
import zipfile
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from meridian import paths
from meridian.stages import s26_docker as lab_tools
from meridian.stages import s26_gate as gate
from meridian.stages import s26_routing as routing
from meridian.stages.s26_docker import CONTRACT, IMAGES, LOYALTY, Lab, LabError, New, Old, docker, fingerprint

RULES = "1.0"
SAVED = CONTRACT / "saved"
BATCHES = ("batch_120", "hand_worked")
SEEDS = ("2026-02-27", "2026-02-28", "2027-01-31", "2029-03-14", "2029-03-15")
FAULTS = ("half-up", "replay-posted-twice", "early-reversal-dropped", "checks-reordered", "overdraft-allowed")
BATCH_EXPIRY = "2029-01-31"  # the first month's end that is 24 months after the 120 records
WAVE_1 = ("MC-000002", "MC-000005")
LANES = 5


def text(name: str) -> str:
    return (CONTRACT / name).read_text(encoding="utf-8")


def python_check() -> Any:
    """loyalty/contract/check_batch.py, a third opinion on the rules."""
    spec = importlib.util.spec_from_file_location("check_batch", CONTRACT / "check_batch.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Checks:
    def __init__(self) -> None:
        self.found: list[dict[str, Any]] = []
        self.lock = threading.Lock()

    def add(self, test: str, name: str, got: Any, want: Any) -> bool:
        ok = got == want
        with self.lock:
            self.found.append({"test": test, "check": name, "passed": ok, "expected": _short(want), "got": _short(got)})
        if not ok:
            print(f"  FAILED {test}: {name}\n    expected {_short(want)}\n    got      {_short(got)}", flush=True)
        return ok

    def rows(self) -> list[dict[str, Any]]:
        return sorted(self.found, key=lambda c: (c["test"], c["check"]))


def _short(x: Any) -> Any:
    if isinstance(x, (set, tuple)):
        x = sorted(x) if isinstance(x, set) else list(x)
    if isinstance(x, dict) and all(isinstance(v, str) for v in x.values()) and sum(map(len, x.values())) > 400:
        return {k: f"sha256 {sha(v)[:16]}" for k, v in x.items()}
    return f"sha256 {sha(x)[:16]}" if isinstance(x, str) and len(x) > 400 else x


def sha(x: str) -> str:
    return hashlib.sha256(x.encode("utf-8")).hexdigest()


def code_of(body: str) -> str:
    return json.loads(body)["error"]["code"]


# The old service --------------------------------------------------------------------------------------------------


def old_service(lab: Lab, c: Checks) -> dict[str, dict[str, str]]:
    """Everything the old service answers. This is the reference that the new one has to meet."""
    t = "test_legacy_reproduces_saved_outputs_on_java_8"
    book = python_check()
    said = docker("run", "--rm", IMAGES["run-8"], "java", "-version").stderr
    c.add(t, "the old service runs on Java 8", said.split('"')[1].startswith("1.8.0"), True)

    def one(name: str) -> tuple[str, dict[str, str]]:
        old = lab.old(f"old-{name}")
        return name, {**old.post(text(f"{name}.csv")), "state.csv": old.state}

    def seed(date: str) -> tuple[str, dict[str, str]]:
        old = lab.old(f"old-expiry-{date}")
        old.post(text(f"expiry_seed_{date}.csv"))
        return f"expiry_{date}", {**old.expire(date), "state.csv": old.state}

    def later(_: str) -> tuple[str, dict[str, str]]:
        old = lab.old("old-batch-expiry")
        old.post(text("batch_120.csv"))
        first = old.expire(BATCH_EXPIRY)
        c.add("test_expiry_runs_once_a_month", "old service: a second run in the month posts nothing",
              (old.expire("2029-01-15"), old.expire(BATCH_EXPIRY)), (first, first))
        return "batch_120_expiry", {**first, "state.csv": old.state}
    with ThreadPoolExecutor(LANES) as pool:
        out = dict([*pool.map(one, BATCHES), *pool.map(seed, SEEDS), *pool.map(later, ["x"])])
    for name in BATCHES:
        referee = book.Book(book.member_levels())
        rows = book.records(f"{name}.csv")
        referee.run(rows)
        c.add(t, f"{name}: old service and Python check agree to the byte", out[name],
              {**referee.files(rows), "state.csv": referee.state()})
    c.add("test_balances_and_rejections_reconcile", "old service reconciles",
          [gate.reconcile(out[n])["reconciled"] for n in BATCHES], [True, True])
    c.add("test_parity_on_120_transactions", "old service: 79 posted, 8 ignored, 33 rejected",
          [gate.reconcile(out["batch_120"])["summary"][k] for k in ("posted", "ignored", "rejected")], [79, 8, 33])
    hand_worked(c, "old", out["hand_worked"])
    expiry_cases(c, "old", out)
    return out


def hand_worked(c: Checks, which: str, files: dict[str, str]) -> None:
    t = "test_hand_worked_cases"
    want = {int(r["line"]): (r["result"], r["reason"], int(r["points"])) for r in rows_of("hand_worked_expected.csv")}
    got = {n: (r["result"], r["reason"], int(r["points"] or 0)) for n, r in gate.by_line(files).items()}
    c.add(t, f"{which} service: {len(want)} records as worked out by hand", got, want)
    c.add(t, f"{which} service: balances as worked out by hand", gate.points(files["balances.csv"]),
          {r["member_id"]: int(r["points"]) for r in rows_of("hand_worked_balances.csv")})


def rows_of(name: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text(name))))


def expiry_cases(c: Checks, which: str, out: dict[str, dict[str, str]]) -> None:
    t = "test_eight_expiry_cases_in_both_services"
    for case in rows_of("expiry_cases.csv"):
        seed = [r for r in rows_of(f"expiry_seed_{case['run_date']}.csv") if r["txn_id"].startswith(case["case"])]
        files = out[f"expiry_{case['run_date']}"]
        member, gone = seed[0]["member_id"], int(case["expected_expired_points"])
        c.add(t, f"{which} service, {case['case']}: {case['why']}",
              (-gate.points(files["expiry.csv"]).get(member, 0),
               gate.points(files["balances_after_expiry.csv"])[member]), (gone, int(case["balance"]) - gone))
    left = [gate.points(out[f"expiry_{d}"]["balances_after_expiry.csv"])["MC-000001"] for d in SEEDS[-2:]]
    c.add("test_24_months_is_not_730_days", f"{which} service: kept on day 730, expired at 24 months", left, [140, 0])


def old_failures(lab: Lab, c: Checks, old: dict[str, dict[str, str]]) -> None:
    good = text("batch_120.csv")

    def refused(name: str, batch: str, want: tuple[int, str], **more: str) -> bool:
        old = lab.old(f"old-refused-{name}")
        old.post(text("after_move.csv"))
        before = old.state
        code, said, files = old.batch(batch, **more)
        return (code, want[1] in said, files, old.state == before) == (want[0], True, {}, True)
    with ThreadPoolExecutor(LANES) as pool:
        bad = pool.submit(refused, "header", good.replace("txn_id", "id", 1), (2, "BAD_FILE"))
        down = pool.submit(refused, "directory", good, (3, "DIRECTORY_UNAVAILABLE"), directory="/nowhere")
        newer = pool.submit(lambda: lab.old("old-java-21").batch(good, image="run-21"))
        c.add("test_malformed_batch_refused", "old service: exit 2, no output, state untouched", bad.result(), True)
        c.add("test_directory_unavailable_posts_nothing", "old service: exit 3, no output, state untouched",
              down.result(), True)
        code, _, files = newer.result()
        c.add("test_legacy_reproduces_saved_outputs_on_java_8", "the same program, the same 120 answers on Java 21",
              (code, files), (0, only_files(old["batch_120"])))


def save(out: dict[str, dict[str, str]]) -> None:
    """Written once, by the old service. A changed answer needs a changed rule version, not a new save."""
    sums = []
    for name in sorted(out):
        (SAVED / name).mkdir(parents=True, exist_ok=True)
        for f, body in sorted(out[name].items()):
            (SAVED / name / f).write_text(body, encoding="utf-8", newline="")
            sums.append(f"{sha(body)}  {name}/{f}")
    (SAVED / "SHA256SUMS").write_text("\n".join([*sums, ""]), encoding="utf-8", newline="\n")


def saved() -> dict[str, dict[str, str]]:
    """The saved outputs, checked against their checksums first."""
    out: dict[str, dict[str, str]] = {}
    for line in (SAVED / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        want, name = line.split("  ")
        body = (SAVED / name).read_bytes().replace(b"\r\n", b"\n").decode("utf-8")
        if sha(body) != want:
            raise LabError(f"the saved output {name} was changed")
        folder, _, f = name.partition("/")
        out.setdefault(folder, {})[f] = body
    return out


# The release gate -------------------------------------------------------------------------------------------------


def only_files(x: dict[str, str]) -> dict[str, str]:
    return {f: x[f] for f in gate.FILES}


def candidate(lab: Lab, old: dict[str, dict[str, str]], name: str, drill: str = "",
              jar: str = "modern") -> dict[str, Any]:
    """Ask the gate about one version of the new service. Each batch gets a fresh database, thrown away afterwards."""
    def shadow(batch: str) -> dict[str, Any]:
        db = lab.database(f"gate_{name}_{batch}".replace("-", "_").lower())
        with New(lab, db, drill, jar) as new:
            files, health, raw = new.post(text(f"{batch}.csv"), batch), new.health(), text(f"{batch}.csv")
            own = json.loads(new.get("/v1/reconciliation"))["reconciled"]
            v = gate.verdict(only_files(old[batch]), files, raw, rules=RULES, health=health)
            return {**v, "drill": health["drill"] or "", "own_reconciliation": own, "files": files,
                    "same_state": new.get("/v1/state") == old[batch]["state.csv"]}
    with ThreadPoolExecutor(2) as pool:
        runs = dict(zip(BATCHES, pool.map(shadow, BATCHES), strict=True))
    ready = all(r["verdict"] == gate.READY for r in runs.values())
    return {"candidate": name, "verdict": gate.READY if ready else gate.STOPPED, "batches": runs}


def history_entry(v: dict[str, Any], what: str) -> dict[str, Any]:
    """The part of a gate run that is kept: verdict, reasons, and each record with both answers."""
    return {"candidate": v["candidate"], "what": what, "verdict": v["verdict"], "batches": {
        b: {k: r[k] for k in ("verdict", "reasons", "files_that_differ", "records", "balances", "reconciled", "summary",
                              "drill")} for b, r in v["batches"].items()}}


def gate_runs(lab: Lab, c: Checks, old: dict[str, dict[str, str]], pool: ThreadPoolExecutor) -> list[dict[str, Any]]:
    """Clean, five planted faults, one planted change that an AI model wrote, and clean again."""
    plan = json.loads(text("planted_faults.json"))["faults"]
    jobs = [("version-2.0.0", "", "modern", "The new service as it is"),
            *((f"fault-{f}", f, "modern", plan[f]["what"]) for f in FAULTS),
            ("generated-change", "", "modern-generated-change", "A wrong change by an AI model, planted on purpose"),
            ("version-2.0.0-again", "", "modern", "The earlier program again, on a fresh database")]
    runs = list(pool.map(lambda j: candidate(lab, old, j[0], j[1], j[2]), jobs))
    first, *faults, generated, again = runs
    for r, when in ((first, "before the faults"), (again, "after going back")):
        t = "test_parity_on_120_transactions" if r is first else "test_rollback_restores_parity"
        c.add(t, f"ready, no difference, {when}",
              (r["verdict"], [len(b["records"]) for b in r["batches"].values()]), (gate.READY, [0, 0]))
        c.add(t, f"five files identical to the byte, {when}", [b["files"] for b in r["batches"].values()],
              [only_files(old[b]) for b in BATCHES])
        c.add(t, f"state files identical to the byte, {when}", [b["same_state"] for b in r["batches"].values()],
              [True, True])
    c.add("test_balances_and_rejections_reconcile", "new service reconciles, and says so itself",
          [(b["reconciled"]["new"], b["own_reconciliation"]) for b in first["batches"].values()], [(True, True)] * 2)
    hand_worked(c, "new", first["batches"]["hand_worked"]["files"])
    for f, r in zip(FAULTS, faults, strict=True):
        t = "test_rounding_mismatch_stops_release" if f == "half-up" else "test_gate_catches_other_faults"
        c.add(t, f"{f}: stopped", r["verdict"], gate.STOPPED)
        for b in BATCHES:
            got = r["batches"][b]
            c.add(t, f"{f}, {b}: exactly the planned records are named", [x["line"] for x in got["records"]],
                  plan[f][f"{b}.csv"])
            c.add(t, f"{f}, {b}: the service still agrees with itself", got["own_reconciliation"], True)
    s = faults[0]["batches"]["batch_120"]
    c.add("test_rounding_mismatch_stops_release", "half-up: 80 posted, 8 ignored, 32 rejected",
          [s["summary"]["new"][k] for k in ("posted", "ignored", "rejected")], [80, 8, 32])
    c.add("test_rounding_mismatch_stops_release", "half-up: member and both answers are named",
          all(x["member_id"] and x["old"] != x["new"] for x in s["records"]) and len(s["records"]), 14)
    c.add("test_scenarios_16_17_18", "16: the AI-written change is stopped", generated["verdict"], gate.STOPPED)
    c.add("test_scenarios_16_17_18", "16: both services still reconcile, so only parity shows it",
          generated["batches"]["batch_120"]["reconciled"], {"old": True, "new": True})
    return [history_entry(r, j[3]) for r, j in zip(runs, jobs, strict=True)]


# Interface, repeats and failures ----------------------------------------------------------------------------------


def interface(lab: Lab, c: Checks, old: dict[str, dict[str, str]]) -> None:
    t, good = "test_rest_contract", text("batch_120.csv")
    db = lab.database("interface")
    with New(lab, db) as new:
        first = new.call("POST", "/v1/batches", good, "b-1")
        again = new.call("POST", "/v1/batches", good, "b-1")
        files = new.files("b-1")
        c.add(t, "a new batch: 201. Same key and content: 200 and the first answer",
              (first[0], again[0], json.loads(first[1]) == json.loads(again[1])), (201, 200, True))
        c.add(t, "same key, other content: 409", _refusal(new, "POST", "/v1/batches", good + "x", "b-1"),
              (409, "KEY_CONFLICT"))
        c.add(t, "no key: 400", _refusal(new, "POST", "/v1/batches", good), (400, "MISSING_KEY"))
        c.add(t, "date that does not exist: 422", _refusal(new, "POST", "/v1/expiry-runs/2029-02-30"),
              (422, "BAD_DATE"))
        c.add(t, "damaged state file: 422", _refusal(new, "POST", "/v1/state", "circle-state,1\nEND,9\n"),
              (422, "BAD_STATE"))
        c.add(t, "too large: 413", _refusal(new, "POST", "/v1/batches", "x" * 5_300_000, "big")[0], 413)
        c.add(t, "unknown batch, member and month: 404",
              [new.call("GET", f"/v1/{p}")[0] for p in ("batches/none", "balances/MC-000099", "expiry-runs/2031-01")],
              [404] * 3)
        member = json.loads(new.get("/v1/balances/MC-000003"))
        c.add(t, "one balance as in the file", member["points"], gate.points(files["balances.csv"])["MC-000003"])
        c.add("test_malformed_batch_refused", "new service: 422 and no new ledger entry",
              (_refusal(new, "POST", "/v1/batches", good.replace("txn_id", "id", 1), "bad"),
               new.health()["ledger_entries"]),
              ((422, "BAD_FILE"), 79))
        c.add(t, "the same records under another key post nothing", json.loads(
            new.call("POST", "/v1/batches", good, "b-2")[1])["posted"], 0)

        t = "test_expiry_runs_once_a_month"
        want = {k: old["batch_120_expiry"][k] for k in ("expiry.csv", "balances_after_expiry.csv")}
        with ThreadPoolExecutor(8) as pool:
            answers = list(pool.map(lambda _: new.call("POST", f"/v1/expiry-runs/{BATCH_EXPIRY}")[0], range(8)))
        c.add(t, "eight requests at once: one run", sorted(answers), [200] * 7 + [201])
        c.add(t, "another date in the month: 200", new.call("POST", "/v1/expiry-runs/2029-01-15")[0], 200)
        c.add(t, "new service: the same entries and balances as the old one",
              {"expiry.csv": new.get("/v1/expiry-runs/2029-01"), "balances_after_expiry.csv": new.get("/v1/balances")},
              want)
        c.add(t, "state files identical to the byte after the run", new.get("/v1/state"),
              old["batch_120_expiry"]["state.csv"])
        lab.sql("postgres", f"ALTER DATABASE {db} WITH ALLOW_CONNECTIONS false")
        lab.sql("postgres", f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '{db}'")
        began = time.monotonic()
        c.add("test_rest_contract", "database gone: 503 within 15 seconds",
              (_refusal(new, "POST", "/v1/batches", good, "b-3"), time.monotonic() - began < 15),
              ((503, "DATABASE_UNAVAILABLE"), True))
        lab.sql("postgres", f"ALTER DATABASE {db} WITH ALLOW_CONNECTIONS true")
        c.add("test_rest_contract", "database back: works again, nothing lost",
              json.loads(new.call("POST", "/v1/batches", good, "b-3")[1]).get("posted"), 0)


def _refusal(new: New, method: str, path: str, body: str | None = None, key: str | None = None,
             **more: Any) -> tuple[int, str]:
    status, answer = new.call(method, path, body, key, **more)
    try:
        return status, code_of(answer)
    except (ValueError, KeyError, TypeError):
        return status, answer[:80]


def workers(lab: Lab, c: Checks, old: dict[str, dict[str, str]]) -> None:
    """Eight senders at once, with two different keys for the same records. Each record posts once."""
    with New(lab, lab.database("workers")) as new:
        batch = text("batch_120.csv")
        with ThreadPoolExecutor(8) as pool:
            sent = list(pool.map(lambda i: new.call("POST", "/v1/batches", batch, f"key-{i % 2}"), range(8)))
        posted = sorted(json.loads(b)["posted"] for s, b in sent if s == 201)
        c.add("test_two_workers_post_once", "eight senders, two keys: posted once",
              (sorted(s for s, _ in sent), posted, new.health()["ledger_entries"]),
              ([200] * 6 + [201] * 2, [0, 79], 79))
        c.add("test_two_workers_post_once", "balances as from one sender", new.get("/v1/balances"),
              old["batch_120"]["balances.csv"])


def event_file(batch: str) -> str:
    names = routing.HEADER.split(",")
    return "".join(json.dumps({"event_type": "loyalty.transaction", "schema_version": 1, "event_id": f"E-{n}",
                               "record": dict(zip(names, line.split(","), strict=True))}) + "\n"
                   for n, line in enumerate(gate.record_lines(batch), 1))


def events(lab: Lab, c: Checks, old: dict[str, dict[str, str]]) -> None:
    """Events in and out, and a crash between handing events to the MOCK broker and writing that down."""
    t, kind, db = "test_events_carry_schema_version", "application/x-ndjson", lab.database("events")
    good = event_file(text("batch_120.csv"))
    with New(lab, db, "crash-after-publish") as new:
        for name, bad in (("unknown version", good.replace('"schema_version": 1', '"schema_version": 2', 1)),
                          ("unknown type", good.replace("loyalty.transaction", "loyalty.gift", 1))):
            c.add(t, f"{name}: 422 and nothing posted",
                  (_refusal(new, "POST", "/v1/events", bad, "e-bad", kind=kind), new.health()["ledger_entries"]),
                  ((422, "UNKNOWN_EVENT_VERSION"), 0))
        c.add(t, "events give the same five files as the batch file", new.post(good, "e-1", "/v1/events", kind),
              only_files(old["batch_120"]))
        try:
            new.call("POST", "/v1/outbox/publish")
            crashed = False
        except (OSError, http.client.HTTPException):
            crashed = True
        new.ended()
        broker = new.broker()
    t = "test_replay_after_crash"
    c.add(t, "the service died after it had handed over the events", crashed, True)
    with New(lab, db, broker=broker) as new:
        c.add(t, "after the restart all 79 are sent again", json.loads(
            new.call("POST", "/v1/outbox/publish")[1])["published"], 79)
        c.add(t, "a third time there is nothing left", json.loads(
            new.call("POST", "/v1/outbox/publish")[1])["published"], 0)
        c.add(t, "still 79 postings", new.health()["ledger_entries"], 79)
        new.expire(BATCH_EXPIRY)
        new.call("POST", "/v1/outbox/publish")
        out = new.broker()
        sent = [json.loads(x) for x in (out / "loyalty.points-posted.v1.ndjson").read_text("utf-8").splitlines()]
        gone = [json.loads(x) for x in (out / "loyalty.points-expired.v1.ndjson").read_text("utf-8").splitlines()]
        c.add(t, "delivered twice, but only 79 different events", (len(sent), len({e["event_id"] for e in sent})),
              (158, 79))
        c.add(t, "the expiry adds one entry for each member who loses points, and nothing else",
              new.health()["ledger_entries"], 79 + len(gate.points(old["batch_120_expiry"]["expiry.csv"])))
        once = {e["event_id"]: e for e in sent}.values()
        c.add(t, "events and ledger agree",
              sorted((e["txn_id"], e["member_id"], e["points"]) for e in once),
              sorted((r["txn_id"], r["member_id"], int(r["points"]))
                     for r in gate.rows(old["batch_120"]["postings.csv"])))
        c.add("test_events_carry_schema_version", "every event out has a version",
              {e["schema_version"] for e in [*sent, *gone]}, {1})
        c.add("test_events_carry_schema_version", "expired points are announced",
              {e["member_id"]: e["points"] for e in gone}, gate.points(old["batch_120_expiry"]["expiry.csv"]))


def crash_in_batch(lab: Lab, c: Checks, old: dict[str, dict[str, str]]) -> None:
    t, db = "test_replay_after_crash", lab.database("crash")
    with New(lab, db, "crash-in-batch") as new:
        try:
            status = new.call("POST", "/v1/batches", text("batch_120.csv"), "b-1")[0]
        except (OSError, http.client.HTTPException):
            status = 0
        new.ended()
    c.add(t, "the service died in the middle of the batch", status, 0)
    with New(lab, db) as new:
        c.add(t, "nothing of the batch was kept",
              (new.health()["ledger_entries"], new.call("GET", "/v1/batches/b-1")[0]), (0, 404))
        c.add(t, "the same request again gives the five files", new.post(text("batch_120.csv"), "b-1"),
              only_files(old["batch_120"]))
        c.add(t, "and the same state", new.get("/v1/state"), old["batch_120"]["state.csv"])


def directory_down(lab: Lab, c: Checks) -> None:
    with New(lab, lab.database("directory"), directory="/nowhere") as new:
        c.add("test_directory_unavailable_posts_nothing", "new service: 503 and no ledger entry",
              (_refusal(new, "POST", "/v1/batches", text("batch_120.csv"), "b-1"), new.health()["ledger_entries"],
               new.call("GET", "/v1/batches/b-1")[0]), ((503, "DIRECTORY_UNAVAILABLE"), 0, 404))


def new_expiry(lab: Lab, c: Checks, old: dict[str, dict[str, str]], pool: ThreadPoolExecutor) -> None:
    def seed(date: str) -> tuple[str, dict[str, str]]:
        with New(lab, lab.database(f"expiry_{date}".replace("-", "_"))) as new:
            new.post(text(f"expiry_seed_{date}.csv"), "seed")
            return f"expiry_{date}", {**new.expire(date), "state.csv": new.get("/v1/state")}
    out = dict(pool.map(seed, SEEDS))
    expiry_cases(c, "new", out)
    for name, files in out.items():
        c.add("test_eight_expiry_cases_in_both_services", f"{name}: both services write the same files", files,
              old[name])


def expiry_and_batch(lab: Lab, c: Checks) -> None:
    """A purchase while the monthly run is going. Either order is right. Anything in between is not."""
    t, rounds = "test_expiry_and_a_batch_at_the_same_time", 12
    members = [f"MC-{i:06d}" for i in range(1, 13)]
    first = [f"S-{m},EARN,{m},100.00,USD,,2025-01-15T09:00:00Z," for m in members]
    with New(lab, lab.database("race")) as new:
        bad, orders = [], {"purchase first": 0, "expiry first": 0}
        for i in range(rounds):
            # Every round has its own member and month. The others were taken already or have a later first purchase.
            year, month = 2027 + i // 12, i % 12 + 1
            seed = "\n".join([routing.HEADER, first[i].replace("2025-01", f"{year - 2}-{month:02d}"), ""])
            new.post(seed, f"seed-{i}")
            had = json.loads(new.get(f"/v1/balances/{members[i]}"))["points"]
            day = f"{year}-{month:02d}-20T09:00:00Z"
            buy = "\n".join([routing.HEADER, f"N-{i},EARN,{members[i]},10.00,USD,,{day},", ""])
            with ThreadPoolExecutor(2) as two:
                a = two.submit(new.call, "POST", "/v1/batches", buy, f"buy-{i}")
                b = two.submit(new.call, "POST", f"/v1/expiry-runs/{year}-{month:02d}-28")
                codes = (a.result()[0], b.result()[0])
            now = json.loads(new.get(f"/v1/balances/{members[i]}"))["points"]
            gone = -gate.points(new.get(f"/v1/expiry-runs/{year}-{month:02d}")).get(members[i], 0)
            earned = had // 10
            if codes == (201, 201) and gone == 0 and now == had + earned:
                orders["purchase first"] += 1
            elif codes == (201, 201) and gone == had and now == earned:
                orders["expiry first"] += 1
            else:
                bad.append((i, codes, had, gone, now))
        c.add(t, f"{rounds} rounds, each like one after the other", (bad, sum(orders.values())), ([], rounds))
        c.add(t, "and the books still balance", json.loads(new.get("/v1/reconciliation"))["reconciled"], True)


# Schema -----------------------------------------------------------------------------------------------------------


BROKEN = """-- A planted mistake. The first statement works and the second does not.
CREATE TABLE half_done (id BIGINT PRIMARY KEY);
ALTER TABLE a_table_that_does_not_exist ADD COLUMN note TEXT;
"""


def failed_migration(lab: Lab, c: Checks, old: dict[str, dict[str, str]]) -> None:
    t, db = "test_failed_migration_rolls_back", lab.database("migration")
    with New(lab, db) as new:
        new.post(text("batch_120.csv"), "b-1")
        before = (new.health()["schema_version"], new.get("/v1/state"))
    tables = "SELECT string_agg(table_name, ',' ORDER BY table_name) FROM information_schema.tables " \
             "WHERE table_schema = 'public'"
    had = lab.sql(db, tables)
    extra = lab.folder / "extra"
    extra.mkdir()
    (extra / "V5__planted_mistake.sql").write_text(BROKEN, encoding="utf-8", newline="\n")
    with New(lab, db, migrations=extra, wait=False) as new:
        c.add(t, "the service refuses to start", new.ended() != 0, True)
    c.add(t, "no table is left half done", lab.sql(db, tables), had)
    with New(lab, db) as new:
        c.add(t, "the earlier program starts, with the same schema and data",
              (new.health()["schema_version"], new.get("/v1/state")), before)
        c.add(t, "and goes on: the same request gives the first answer",
              new.call("POST", "/v1/batches", text("batch_120.csv"), "b-1")[0], 200)


def previous_code(lab: Lab, c: Checks, old: dict[str, dict[str, str]]) -> None:
    t, db = "test_previous_code_runs_on_new_schema", lab.database("previous")
    with New(lab, db) as new:
        latest = new.health()["schema_version"]
    with New(lab, db, jar="modern-release-1") as new:
        c.add(t, "release 1 on the newest schema: the same five files", new.post(text("batch_120.csv"), "b-1"),
              only_files(old["batch_120"]))
        c.add(t, "release 1 on the newest schema: hand-worked batch posts too",
              gate.reconcile(new.post(text("hand_worked.csv"), "b-2"))["reconciled"], True)
    with New(lab, db) as new:
        c.add(t, "release 2 again: schema unchanged", new.health()["schema_version"], latest)
        c.add(t, "expiry waits while an entry has no event time",
              _refusal(new, "POST", f"/v1/expiry-runs/{BATCH_EXPIRY}"), (409, "EVENT_TIME_MISSING"))


# Moving members ---------------------------------------------------------------------------------------------------


def wave(lab: Lab, c: Checks, old: dict[str, dict[str, str]]) -> dict[str, Any]:
    """Wave 1 and its way back. One old service that does everything alone shows what the answers must be."""
    t, members, steps = "test_wave_rollback_returns_to_old_service", set(WAVE_1), []

    def step(what: str, **more: Any) -> None:
        steps.append({"step": len(steps) + 1, "what": what, **more})

    start = old["batch_120"]["state.csv"]
    alone, legacy = lab.old("wave-reference", start), lab.old("wave-old", None)
    stay, move = routing.take_out(start, members)
    legacy.state_file.write_text(stay, encoding="utf-8", newline="")
    db = lab.database("wave")
    with New(lab, db) as new:
        status, _ = new.call("POST", "/v1/state", move)
        moved = gate.points(new.get("/v1/balances"))
        c.add(t, "wave 1: the group's balances arrive unchanged", (status, moved),
              (201, {m: p for m, p in routing.balances(start).items() if m in members}))
        c.add(t, "wave 1: no balance has two writers", set(moved) & set(routing.balances(legacy.state)), set())
        c.add(t, "wave 1: a second takeover is refused", _refusal(new, "POST", "/v1/state", move),
              (409, "ALREADY_HERE"))
        step("Move the state of the group to the new service", members=sorted(members), points=sum(moved.values()))

        batch = text("hand_worked.csv")
        whole = alone.post(batch)
        parts = routing.split(batch, members, routing.used_ids(legacy.state), routing.used_ids(new.get("/v1/state")))
        answers = [(legacy.post(parts["old"][0]), parts["old"][1]), (new.post(parts["new"][0], "w-1"), parts["new"][1])]
        c.add(t, "a batch over both services: together the five files of one service", routing.join(answers), whole)
        step("Post a batch, each record at its member's writer", old_records=len(parts["old"][1]),
             new_records=len(parts["new"][1]))

    batch = text("after_move.csv")
    whole = alone.post(batch)
    with New(lab, db, "crash-in-batch") as new:
        before = new.health()["ledger_entries"]
        parts = routing.split(batch, members, routing.used_ids(legacy.state), routing.used_ids(new.get("/v1/state")))
        first = legacy.post(parts["old"][0])
        try:
            status = new.call("POST", "/v1/batches", parts["new"][0], "w-2")[0]
        except (OSError, http.client.HTTPException):
            status = 0
        new.ended()
    c.add(t, "the new service dies in the middle of the next batch", status, 0)
    step("The new service crashes in the middle of the next batch", unfinished_records=len(parts["new"][1]))
    with New(lab, db) as new:  # started once more, only to give the state back. It gets no batch.
        c.add(t, "nothing of the unfinished batch was kept", new.health()["ledger_entries"], before)
        back = new.get("/v1/state")
        c.add(t, "the state it gives back equals its own balances", routing.balances(back),
              gate.points(new.get("/v1/balances")))
        step("Stop new batches there and export its state", points=sum(routing.balances(back).values()))
    legacy.state_file.write_text(routing.put_back(legacy.state, back), encoding="utf-8", newline="")
    step("Make the old service the writer for the group again")
    second = legacy.post(parts["new"][0])
    # The first part was answered before the group came back, so its balances are those of the old group only.
    got = {"postings.csv": 0, "rejected.csv": 0, "ignored.csv": 0}
    numbers = {k: parts[k][1] for k in ("old", "new")}
    for f in got:
        head, *_ = whole[f].split("\n")
        lines = [(numbers[k][int(x.split(",")[0]) - 1], x.partition(",")[2]) for k, files in
                 (("old", first), ("new", second)) for x in files[f].split("\n")[1:-1]]
        got[f] = "\n".join([head, *(f"{n},{x}" for n, x in sorted(lines)), ""])
    c.add(t, "the unfinished part, sent to the old service, gives the answers of one service", got,
          {f: whole[f] for f in got})
    c.add(t, "balances after the way back", second["balances.csv"], whole["balances.csv"])
    c.add(t, "state after the way back, to the byte", legacy.state, alone.state)
    step("Send the unfinished part to the old service", posted=json.loads(second["summary.json"])["posted"])
    again = legacy.post(parts["new"][0])
    c.add(t, "sent once more, nothing posts twice", (json.loads(again["summary.json"])["posted"], legacy.state),
          (0, alone.state))
    step("Reconcile, and reopen", points=sum(routing.balances(legacy.state).values()))
    return {"members": sorted(members), "of": 12, "steps": steps}


# Scenarios 17 and 18 ----------------------------------------------------------------------------------------------


def acquired(lab: Lab, c: Checks) -> dict[str, Any]:
    """Scenario 17: another company's file, in euros and with its own member numbers."""
    batch = text("acquired_company.csv")
    legacy = lab.old("acquired").post(batch)
    with New(lab, lab.database("acquired")) as new:
        files = new.post(batch, "acquired")
        stored = new.health()["ledger_entries"]
    reasons = [r["reason"] for r in gate.rows(files["rejected.csv"])]
    c.add("test_scenarios_16_17_18", "17: both services give the same answers", files, legacy)
    c.add("test_scenarios_16_17_18", "17: nothing posts and nothing is converted", (stored, len(reasons)), (0, 6))
    return {"records": 6, "posted": stored, "reasons": reasons, "source_sha256": sha(batch)}


def archive(lab: Lab, c: Checks) -> dict[str, Any]:
    """Scenario 18: put everything of the old service in one file, restore it somewhere else, and run it."""
    packed, clean = lab.folder / "old-service.zip", lab.folder / "restored"
    files = {f"source/{p.relative_to(LOYALTY / 'legacy').as_posix()}": p.read_bytes()
             for p in sorted((LOYALTY / "legacy").rglob("*")) if p.is_file() and "target" not in p.parts}
    files |= {f"contract/{p.relative_to(CONTRACT).as_posix()}": p.read_bytes() for p in sorted(CONTRACT.rglob("*"))
              if p.is_file() and "__pycache__" not in p.parts}
    files |= {"legacy.jar": lab.jars["legacy"].read_bytes(), "IMAGE.txt": IMAGES["run-8"].encode()}
    sums = {name: hashlib.sha256(body).hexdigest() for name, body in files.items()}
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
        for name, body in files.items():
            z.writestr(name, body)
        z.writestr("SHA256SUMS", "".join(f"{s}  {n}\n" for n, s in sums.items()))
    with zipfile.ZipFile(packed) as z:
        z.extractall(clean)  # noqa: S202  we wrote this file a moment ago
    listed = dict(reversed(x.split("  ")) for x in (clean / "SHA256SUMS").read_text("utf-8").splitlines())
    same = all(hashlib.sha256((clean / n).read_bytes()).hexdigest() == s for n, s in listed.items())
    t = "test_scenarios_16_17_18"
    c.add(t, "18: every restored file matches its checksum", (same, len(listed)), (True, len(files)))
    old = Old(lab, "from-archive", jar=clean / "legacy.jar")
    got = {**old.post((clean / "contract" / "batch_120.csv").read_text(encoding="utf-8")), "state.csv": old.state}
    want = {p.name: p.read_bytes().replace(b"\r\n", b"\n").decode() for p in
            (clean / "contract" / "saved" / "batch_120").iterdir()}
    c.add(t, "18: the restored program gives the saved answers on Java 8", got, want)
    return {"files": len(files), "restored": same, "reproduces_saved_answers": got == want}


def inventory(lab: Lab, c: Checks) -> dict[str, Any]:
    """The list of open-source libraries is that of the program that ran."""
    from meridian.stages import s26_inventory
    inside, rows = s26_inventory.shipped(lab.jars["modern"]), s26_inventory.listed()
    c.add("test_inventory_is_complete", "every library inside the new service is on the list, with its checksum",
          {s26_inventory.file_name(r): r["sha256"] for r in rows}, {k: v["sha256"] for k, v in inside.items()})
    c.add("test_inventory_is_complete", "the old service ships no library",
          len(s26_inventory.shipped(lab.jars["legacy"])), 0)
    return {"libraries": len(inside)}


# The whole run ----------------------------------------------------------------------------------------------------


def sources() -> dict[str, str]:
    """What a saved run belongs to. If one of these changes, the run is out of date."""
    return {"legacy": fingerprint(LOYALTY / "legacy"), "modern": fingerprint(LOYALTY / "modern"),
            "contract": fingerprint(CONTRACT),
            "runner": fingerprint_files("s26_contract.py", "s26_docker.py", "s26_gate.py", "s26_routing.py")}


def fingerprint_files(*names: str) -> str:
    folder = Path(__file__).parent
    return sha("".join(sha((folder / n).read_text(encoding="utf-8")) for n in names))


@contextmanager
def laboratory() -> Iterator[Lab]:
    with Lab(lab_tools.build_all()) as lab:
        yield lab


def save_run() -> dict[str, Any]:
    """The old service alone: check its answers against the hand-worked cases and the Python check, then save them."""
    c = Checks()
    if SAVED.exists():
        raise LabError("the saved outputs already exist. Nobody edits them")
    with Lab({"legacy": lab_tools.build("legacy")}) as lab:
        old = old_service(lab, c)
    good = all(x["passed"] for x in c.found)
    if good:
        save(old)
    return {"checks_passed": sum(x["passed"] for x in c.found), "checks_total": len(c.found), "saved": good}


def run(write: bool = True) -> dict[str, Any]:
    began, c = time.monotonic(), Checks()
    with laboratory() as lab:
        built = time.monotonic()
        old = old_service(lab, c)
        c.add("test_legacy_reproduces_saved_outputs_on_java_8", "every saved file again, to the byte", old, saved())
        result: dict[str, Any] = {}

        def lane(name: str, job: Callable[[], Any]) -> None:
            try:
                result[name] = job()
            except Exception as exc:  # a lane that breaks is a failed check, and the others go on
                c.add("test_run_finishes", name, f"{type(exc).__name__}: {str(exc)[-400:]}", "finished")
            else:
                c.add("test_run_finishes", name, "finished", "finished")
        # Two pools: the gate starts two services for each candidate, so it waits for its own turns.
        with ThreadPoolExecutor(LANES) as pool, ThreadPoolExecutor(2) as inner:
            jobs = {"gate": lambda: gate_runs(lab, c, old, inner), "interface": lambda: interface(lab, c, old),
                    "wave": lambda: wave(lab, c, old), "events": lambda: events(lab, c, old),
                    "crash": lambda: crash_in_batch(lab, c, old), "migration": lambda: failed_migration(lab, c, old),
                    "previous": lambda: previous_code(lab, c, old), "workers": lambda: workers(lab, c, old),
                    "race": lambda: expiry_and_batch(lab, c), "directory": lambda: directory_down(lab, c),
                    "expiry": lambda: new_expiry(lab, c, old, inner), "old failures": lambda: old_failures(lab, c, old),
                    "acquired": lambda: acquired(lab, c), "archive": lambda: archive(lab, c),
                    "inventory": lambda: inventory(lab, c)}
            for f in [pool.submit(lane, n, j) for n, j in jobs.items()]:
                f.result()
        versions = {k: docker("run", "--rm", IMAGES[k], "java", "-version").stderr.split('"')[1]
                    for k in ("run-8", "run-21", "build-8", "build-21")}
        database = lab.sql("postgres", "SHOW server_version").split()[0]
    checks = c.rows()
    out = {"schema_version": "1.0", "stage": 26, "origin": "synthetic", "status": "measured", "rules_version": RULES,
           "what": "Both services in containers on one computer. Nothing is deployed.",
           "recorded_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "sources": sources(),
           "environment": {"java": versions, "postgresql": database, "images": IMAGES},
           "seconds": {"build": round(built - began), "run": round(time.monotonic() - built)},
           "checks_passed": sum(x["passed"] for x in checks), "checks_total": len(checks), "checks": checks,
           "summary": json.loads(old["batch_120"]["summary.json"]), "gate_history": result.get("gate", []),
           "wave_drill": result.get("wave"), "acquired_company": result.get("acquired"),
           "archive": result.get("archive"), "inventory": result.get("inventory")}
    if write and out["checks_passed"] == out["checks_total"]:
        path = paths.ROOT / "reports" / "stage-26" / "contract_run.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return out
