"""Commands: setup, demo, scenarios, test, export, audit, reset, serve. All run offline."""

from __future__ import annotations

import argparse
import json
import subprocess  # noqa: S404
import sys
from importlib import import_module

from meridian import __version__, paths
from meridian.core.db import NotSynthetic, reset
from meridian.core.money import fmt
from meridian.stages.index import STAGES, function

OWN = STAGES[-1]


def demo_26() -> int:
    from meridian.stages import s26_pipeline
    try:
        out = s26_pipeline.demo()
    except RuntimeError as exc:
        print(f"Refused: {exc}")
        return 1
    r = out["results"]
    run, bc = r["run"], r["business_case"]
    first, stopped = run["gate_history"][0], [g for g in run["gate_history"] if g["verdict"] == "stopped"]
    total = first["batches"]["batch_120"]["summary"]["old"]["records"]
    print("Stage 26, loyalty migration (fictional company, synthetic data, nothing is deployed)")
    print(f"  Recorded run of {run['recorded_at']}: {run['checks_passed']} of {run['checks_total']} checks. "
          "`contract` runs it again and needs Docker")
    print(f"  Old and new service: the same answer for {total - len(first['batches']['batch_120']['records'])} of "
          f"{total} records")
    print(f"  The gate stopped {len(stopped)} versions that were wrong on purpose")
    print(f"  {bc['summary']} (projected)")
    print(f"  Capacity plan: {r['capacity']['status']}. Loyalty case: {r['case']['status']}")
    print(f"  Exports: {sum(f['count'] for f in out['manifest']['files'])} records in {paths.exports(26)}")
    return 0


def cmd_setup(_: argparse.Namespace) -> int:
    from meridian.stages import s23_pipeline
    if sys.version_info < (3, 11):  # noqa: UP036
        print("Python 3.11 or newer is needed.")
        return 1
    s23_pipeline.open_store().close()
    print(f"Ready. The board office {__version__}, database at {paths.db_path()}")
    return 0


def demo_24() -> int:
    from meridian.stages import s24_pipeline
    try:
        out = s24_pipeline.demo()
    except RuntimeError as exc:
        print(f"Refused: {exc}")
        return 1
    r = out["results"]
    w, q, bc = r["metrics"]["t-fins"], r["metrics"]["proposal_quality"], r["business_case"]
    print("Stage 24, dispute agent (fictional company, synthetic data, no AI model called)")
    print(f"  {w['started']} disputes started: {w['states'].get('settled', 0)} refunded, "
          f"{w['states'].get('declined', 0)} declined, {w['escalation']['numerator']} handed to a person by policy")
    print(f"  {r['metrics']['replays']['sent']} repeated requests, {w['duplicate_effects']} second refunds")
    print(f"  {q['wrong']} of {q['proposals']} proposals were wrong and were stopped by a person")
    print(f"  Drafting: {fmt(bc['options']['agent_drafts']['monthly_gain_minor'], 0)} a month. Sending adds "
          f"{fmt(bc['sending_step']['monthly_gain_minor'], 0)}. (projected)")
    for name in ("acceptance", "recovery_drills"):
        print(f"  {name.replace('_', ' ').capitalize()}: {r[name]['checks_passed']} of {r[name]['checks']} checks")
    print(f"  Exports: {sum(f['count'] for f in out['manifest']['files'])} records in {paths.exports(24)}")
    return 0


def demo_28() -> int:
    from meridian.stages import s28_pipeline
    try:
        r = s28_pipeline.demo()
    except RuntimeError as exc:
        print(f"Refused: {exc}")
        return 1
    p = r["payments"]
    print("Stage 28, operations (fictional company, synthetic data, no AI model called)")
    if p["status"] == "complete":
        print(f"  Refund corrected from {fmt(p['first_minor'])} to {fmt(p['corrected_minor'])}: "
              f"{fmt(p['difference_minor'])} paid, sent {p['times_sent']} times, {p['receipts']} receipt")
    else:
        print(f"  Payment path INCOMPLETE: {'; '.join(p['problems'])}")
    print(f"  {r['summary']['text']}")
    print(f"  Scenarios: {r['scenarios']['passed']} of {r['scenarios']['total']} passed")
    print(f"  Exports: {sum(f['count'] for f in r['manifest']['files'])} records in {paths.exports(28)}")
    return 0


def demo_22() -> int:
    from meridian.stages import s22_pipeline
    try:
        r = s22_pipeline.demo()
    except RuntimeError as exc:
        print(f"Refused: {exc}")
        return 1
    a, b = r["first"], r["second"]
    print("Stage 22, governance (fictional bank, synthetic data, no AI model called, test counts are made up)")
    print(f"  Version 1.1.0: passed its test, blocked by {', '.join(a['blocked_by'])}, then {a['state']}")
    print(f"  Version 1.2.0: passed the same test, blocked by {', '.join(b['blocked_by'])}, {b['state']}")
    print(f"  An incident here leaves Stage 24's agent {r['drill']['agent_status']} (on a copy)")
    print(f"  Scenarios: {r['scenarios']['passed']} of {r['scenarios']['total']} passed")
    print(f"  Exports: {sum(f['count'] for f in r['manifest']['files'])} records in {paths.exports(22)}")
    return 0


def demo_27() -> int:
    from meridian.stages import s27_pipeline
    try:
        r = s27_pipeline.demo()
    except RuntimeError as exc:
        print(f"Refused: {exc}")
        return 1
    print("Stage 27, serving costs (fictional company, made-up prices, no AI model called)")
    for line in s27_pipeline.summary(r):
        print(f"  {line}")
    print(f"  Scenarios: {r['scenarios']['passed']} of {r['scenarios']['total']} passed")
    print(f"  Exports: {sum(f['count'] for f in r['manifest']['files'])} records in {paths.exports(27)}")
    return 0


def demo_21() -> int:
    from meridian.stages import s21_pipeline
    try:
        r = s21_pipeline.demo()
    except RuntimeError as exc:
        print(f"Refused: {exc}")
        return 1
    print("Stage 21, investment (fictional company, made-up proposals, no AI model called)")
    for line in s21_pipeline.summary(r):
        print(f"  {line}")
    print(f"  Scenarios: {r['scenarios']['passed']} of {r['scenarios']['total']} passed")
    print(f"  Exports: {sum(f['count'] for f in r['manifest']['files'])} records in {paths.exports(21)}")
    return 0


def demo_30() -> int:
    from meridian.stages import s30_pipeline
    try:
        r = s30_pipeline.demo()
    except RuntimeError as exc:
        print(f"Refused: {exc}")
        return 1
    print("Stage 30, board (fictional group, synthetic data, simulated roles, no AI model called)")
    for line in s30_pipeline.summary(r):
        print(f"  {line}")
    print(f"  Scenarios: {r['scenarios']['passed']} of {r['scenarios']['total']} passed")
    print(f"  Exports: {sum(f['count'] for f in r['manifest']['files'])} records in {paths.exports(30)}")
    return 0


def cmd_audit(_: argparse.Namespace) -> int:
    """It writes no file. A gap is printed and does not fail; a failed check does."""
    from meridian.stages import s30_pipeline
    r = s30_pipeline.audit()
    for c in r["checks"]:
        print(f"  {c['result'].upper():7} {c['what']}")
        for d in c["details"][:10]:
            print(f"          {d}")
    n = r["count"]
    print(f"{n['ok']} ok, {n['gap']} with gaps, {n['failed']} failed. {r['note']}")
    return 1 if n["failed"] else 0


def demo_29() -> int:
    from meridian.stages import s29_pipeline
    try:
        r = s29_pipeline.demo()
    except RuntimeError as exc:
        print(f"Refused: {exc}")
        return 1
    print("Stage 29, assurance (fictional bank, synthetic data, no AI model called, answers are made up)")
    print(f"  First test set: {len(r['first']['spoiled_set']['found'])} of 100 cases overlapped, so its result is "
          "kept and does not count")
    for v in r["verdicts"]:
        print(f"  Version {v['version']}: {v['overall']['passed']} of {v['overall']['cases']} right, critical "
              f"{v['critical']['passed']} of {v['critical']['cases']}, {v['verdict']}")
    print(f"  Stage 22's gate, with this verdict file: 1.2.0 is blocked by "
          f"{', '.join(r['gate']['with_the_real_file']['open_for_1.2.0'])}")
    print(f"  Scenarios: {r['scenarios']['passed']} of {r['scenarios']['total']} passed")
    print(f"  Exports: {sum(f['count'] for f in r['manifest']['files'])} records in {paths.exports(29)}")
    return 0


def demo_23() -> None:
    from meridian.stages import s23_pipeline
    out = s23_pipeline.demo()
    r = out["results"]
    c, m = r["comparison"], r["matching"]
    print("Stage 23, Ledgerline (fictional product, synthetic data)")
    print(f"  At $0.65 an attempt: baseline {fmt(c['baseline']['contribution_minor'])}, candidate "
          f"{fmt(c['candidate']['contribution_minor'])}. {c['recommendation']}.")
    print(f"  At $0.20 an attempt: candidate {fmt(r['cheaper']['candidate']['contribution_minor'])}. "
          f"{r['cheaper']['recommendation']}.")
    for arm in ("baseline", "candidate"):
        print(f"  Ledger, {arm}: {m[arm]['resolved']} of {m[arm]['cases']} settled alone, "
              f"{m[arm]['false_matches']} wrong matches")
    print(f"  Exports: {sum(f['count'] for f in out['manifest']['files'])} records in {paths.exports()}")


def demo_25() -> int:
    from meridian.stages import s25_pipeline
    try:
        out = s25_pipeline.demo()
    except RuntimeError as exc:
        print(f"Refused: {exc}")
        return 1
    print("Stage 25, workforce planner (fictional company, synthetic data, no AI model called)")
    print(f"  {out['summary']}. (projected)")
    print(f"  Acceptance: {out['acceptance']} checks. Scenarios: {out['scenarios']}")
    print(f"  Exports: {out['records']} records in {paths.exports(25)}")
    return 0


def cmd_scenarios(_: argparse.Namespace) -> int:
    from meridian.stages import s23_pipeline
    passed = total = 0
    for s in (OWN,):
        out = import_module(s.scenarios).run_all()
        s23_pipeline.write_json(paths.reports(s.number) / "scenarios_observed.json", out)
        for r in out["results"]:
            print(f"  {r['scenario']} {r['name']}: "
                  f"{'passed' if r['passed'] else 'FAILED ' + json.dumps(r['differences'])}")
        passed, total = passed + out["passed"], total + out["total"]
    print(f"{passed} of {total} passed")
    return 0 if passed == total else 1


def cmd_demo(args: argparse.Namespace) -> int:
    """In order, because each stage reads what the earlier ones exported."""
    try:
        for s in STAGES:
            if args.fresh and s is OWN:
                from meridian.stages import s30_pipeline
                print(f"{s30_pipeline.fresh()} the headlines are ready and nobody has recommended anything.")
                print("Run `python -m meridian serve` to open the pages.")
            elif args.stage in (None, s.number) and (failed := function(s.demo)()):
                return failed
    except (NotSynthetic, RuntimeError) as exc:
        print(f"Refused: {exc}")
        return 1
    return 0


def cmd_test(args: argparse.Namespace) -> int:
    return subprocess.call([sys.executable, "-m", "pytest", *args.rest])  # noqa: S603


def cmd_export(_: argparse.Namespace) -> int:
    from meridian.stages import s23_export
    from meridian.web import snapshot
    bad = False
    for stage in (OWN.number,):
        folder = paths.exports(stage)
        problems = s23_export.verify(folder) if (folder / "manifest.json").exists() else ["run `demo` first"]
        if not problems:
            problems = snapshot.write(stage=stage)
        for p in problems:
            print(f"  PROBLEM {p}")
        print(f"Stage {stage} export blocked." if problems
              else f"Snapshot written to {paths.snapshot(stage)}. Hygiene scan clean.")
        bad = bad or bool(problems)
    return 1 if bad else 0


def cmd_reset(_: argparse.Namespace) -> int:
    try:
        gone = [reset(p) for p in (paths.db_path(), paths.provider_path())]
        print("Synthetic database removed." if any(gone) else "Nothing to reset.")
    except NotSynthetic as exc:
        print(f"Refused: {exc}")
        return 1
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from meridian.web import server
    return server.run(args.port)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="python -m meridian", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn, text in (
            ("scenarios", cmd_scenarios, "run this stage's scenario fixtures"),
            ("audit", cmd_audit, "check the exports, decisions and scenarios of all stages"),
            ("export", cmd_export, "write the read-only public snapshot after a hygiene scan"),
            ("reset", cmd_reset, "delete the synthetic database (refuses any other file)")):
        sub.add_parser(name, help=text).set_defaults(fn=fn)
    u = sub.add_parser("setup", help="check Python and create the local database")
    u.set_defaults(fn=cmd_setup)
    d = sub.add_parser("demo", help="rebuild everything from the seed and write reports and exports")
    d.add_argument("--stage", type=int, choices=[s.number for s in STAGES],
                   help="only this stage; a later stage needs a fresh run of the earlier ones")
    d.add_argument("--fresh", action="store_true", help="for a live demo: stop before anybody has worked a case")
    d.set_defaults(fn=cmd_demo)
    t = sub.add_parser("test", help="run pytest; extra arguments are passed on")
    t.add_argument("rest", nargs=argparse.REMAINDER)
    t.set_defaults(fn=cmd_test)
    s = sub.add_parser("serve", help="start the local app on localhost")
    s.add_argument("--port", type=int, default=8023)
    s.set_defaults(fn=cmd_serve)
    args, more = p.parse_known_args(argv)
    if args.cmd == "test":  # options such as -k belong to pytest
        args.rest = [*args.rest, *more]
    elif more:
        p.error(f"unrecognized arguments: {' '.join(more)}")
    return args.fn(args)
