"""The public, read-only snapshot, and the hygiene scan it must pass before anything is written to its folder."""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Any

from meridian import paths
from meridian.stages import s23_pipeline
from meridian.stages.index import function, get

STATIC = Path(__file__).parent / "static"
PATTERNS = {
    "a private file name": r"\bprivate-[a-z]+|\bHANDOFF\.md",
    "a credential": r"\bsk-[A-Za-z0-9_-]{16,}|\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{20,}"
                    r"|-----BEGIN [A-Z ]*PRIVATE KEY|\bxox[abp]-[0-9A-Za-z-]{10,}",
    "an unsupported experience claim": r"\b(?:I|we) (?:managed|led|grew|saved|increased revenue)\b"
                                       r"|\bour (?:real )?customers (?:saw|saved)\b|\bin production at\b",
    "a personal path or address": r"[A-Z]:\\\\?Users\\|/home/\w+/|[\w.+-]+@(?!example\.)[\w-]+\.(?:com|org|net|io)\b",
}
BARE = re.compile(r"\bunverified\b(?! \(assumption\))", re.IGNORECASE)
CHECKS = sorted([*PATTERNS, "an unverified figure"])


def _bare_unverified(x: Any) -> bool:
    """True if "unverified" appears without the note "assumption", which marks a made-up planning input (D-75)."""
    if isinstance(x, str):
        return bool(BARE.search(x))
    if isinstance(x, dict):
        noted = x.get("status") == "unverified" and x.get("note") == "assumption"
        return any(_bare_unverified(v) for k, v in x.items() if not (noted and k == "status"))
    return isinstance(x, list) and any(map(_bare_unverified, x))


def scan(files: dict[str, str]) -> list[str]:
    problems = []
    for name, text in files.items():
        for what, pattern in PATTERNS.items():
            hit = re.search(pattern, text, re.IGNORECASE if "claim" in what else 0)
            if hit:
                problems.append(f"{name} contains {what}: {hit.group(0)[:40]!r}")
        if _bare_unverified(json.loads(text) if name.endswith(".json") else text):
            problems.append(f"{name} contains an unverified figure without the note 'assumption'")
        if name.endswith(".html"):
            if "synthetic data" not in text and "invent" not in text and "made-up" not in text:
                problems.append(f"{name} does not say its data is synthetic")
            if "<form" in text:
                problems.append(f"{name} contains a form; the snapshot is read-only")
    return problems


def _csv(rows: list[dict[str, Any]], fields: list[str]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fields, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in rows:
        # A leading formula sign would run in a spreadsheet, so text cells never start with one.
        w.writerow({k: f"'{v}" if isinstance(v, str) and v[:1] in "=+-@" else v for k, v in r.items()})
    return buf.getvalue()


def build_30(db_path: Path | None = None) -> dict[str, str]:
    """The board page, each headline with its records, the 13 role views, the gaps, the crisis and every version."""
    from meridian.stages import s30_export, s30_pipeline
    from meridian.web import stage30
    s = s30_pipeline.open_office(db_path)
    try:
        if not s30_pipeline.has_run(s.db) or not (paths.exports(30) / "manifest.json").exists():
            raise FileNotFoundError("run `python -m meridian demo` first")
        files = stage30.static_pages(s)
    finally:
        s.db.close()
    for name in ("app.css", "app.js"):
        files[name] = (STATIC / name).read_text(encoding="utf-8")
    for name in (*(f"{x}.json" for x in s30_export.RECORDS), "manifest.json"):
        files[f"data/{name}"] = (paths.exports(30) / name).read_text(encoding="utf-8")
    return files


def write(db_path: Path | None = None, stage: int = 30) -> list[str]:
    """Scan first, then write. If anything is found, no file is written."""
    try:
        files = function(get(stage).snapshot)(db_path)
    except FileNotFoundError as exc:
        return [str(exc)]
    problems = scan(files)
    if problems:
        return problems
    out = paths.snapshot(stage)
    for old in (p for p in out.rglob("*") if p.is_file()):
        old.unlink()
    for name, text in files.items():
        p = out / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="\n")
    s23_pipeline.write_json(paths.reports(stage) / "hygiene_scan.json",
                            {"files_scanned": len(files), "patterns": CHECKS, "problems": problems,
                             "command": "python -m meridian export"})
    return []
