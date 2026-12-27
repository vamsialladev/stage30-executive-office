"""Figures for the Results Explorer, each read from a saved file, and the checks that keep them honest.

`figures.toml` says where each figure lives and what it should read. The app shows the stored value, never the typed
one, and `problems()` lists every figure where the two differ. Standard library only, so the checks run in CI without
Streamlit. Fictional company, synthetic data.
"""

from __future__ import annotations

import hashlib
import json
import tomllib
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
FIGURES = ROOT / "explorer" / "figures.toml"
SETUP = tomllib.loads(FIGURES.read_text(encoding="utf-8"))
REPORTS, EXPORTS = "reports/stage-30", "exports/stage-30"
GROUPS: dict[str, str] = SETUP["groups"]
RESULTS = {"PASS", "FAIL", "HOLD"}
LABELS = ("synthetic", "measured (real model run on synthetic data)")


@dataclass(frozen=True)
class Figure:
    id: str
    group: str
    label: str
    file: str
    fields: list[str]
    expect: str
    show: str = "{}"
    fmt: str = "plain"
    result: str = ""
    note: str = ""
    label_if_none: str = ""  # only for a saved file that carries no label of its own


@cache
def data(name: str) -> Any:
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def report(name: str) -> Any:
    return data(f"{REPORTS}/{name}.json")


def records(name: str) -> list[dict[str, Any]]:
    return data(f"{EXPORTS}/{name}.json")["records"]


def load() -> list[Figure]:
    return [Figure(**x) for x in SETUP["figure"]]


def money(minor: float, cents: bool = False) -> str:
    """Half a dollar rounds up, as in the app and the documents. Python alone would round it to the even dollar."""
    sign = "-" if minor < 0 else ""
    return f"{sign}${abs(minor) / 100:,.2f}" if cents else f"{sign}${int((abs(minor) + 50) // 100):,}"


def render(value: Any, fmt: str) -> str:
    if value is None:
        return "not measured yet"
    if fmt == "usd":
        return money(value)
    if fmt == "cents":
        return money(value, cents=True)
    if fmt == "bp":
        return f"{value / 100:g}%"
    return f"{value:,}" if isinstance(value, int | float) else str(value)


def steps(field: str) -> list[str]:
    """`a.0.b`, or `a/0/b` where a name has a dot in it."""
    return field.split("/" if "/" in field else ".")


def stored(file: str, field: str) -> Any:
    """`a.0.b` walks through objects and lists. `len(a.b)` counts what is there."""
    if field.startswith("len("):
        return len(stored(file, field[4:-1]))
    node = data(file)
    for part in steps(field):
        node = node[int(part)] if isinstance(node, list) else node[part]
    return node


def value(f: Figure) -> str:
    return f.show.format(*(render(stored(f.file, x), f.fmt) for x in f.fields))


def basis(f: Figure) -> str:
    """For example "synthetic · measured", as the saved file labels the part that holds the figure, or itself."""
    node, found = data(f.file), ""
    if isinstance(node, dict):
        found = node.get("label", "")
        for part in steps(f.fields[0].removeprefix("len(").removesuffix(")")):
            node = node[int(part)] if isinstance(node, list) else node[part]
            if isinstance(node, dict) and isinstance(node.get("label"), str) and node["label"].startswith("synthetic"):
                found = node["label"]
    return found or f.label_if_none


def problems(figures: list[Figure] | None = None) -> list[str]:
    found, seen = [], set()
    for f in load() if figures is None else figures:
        if f.id in seen:
            found.append(f"{f.id}: duplicate id")
        seen.add(f.id)
        if f.group not in GROUPS:
            found.append(f"{f.id}: unknown group {f.group}")
        if f.result and f.result not in RESULTS:
            found.append(f"{f.id}: unknown result {f.result}")
        try:
            got = value(f)
        except (OSError, KeyError, IndexError, TypeError, ValueError) as exc:
            found.append(f"{f.id}: cannot read {f.fields} from {f.file} ({type(exc).__name__})")
            continue
        if got != f.expect:
            found.append(f"{f.id}: {f.file} says {got!r}, figures.toml expects {f.expect!r}")
        if not basis(f).startswith(LABELS):
            found.append(f"{f.id}: {f.file} does not label its data synthetic")
    return found


def changed_exports() -> list[str]:
    """Exported files whose hash is not the one in the manifest."""
    out = []
    for x in data(f"{EXPORTS}/manifest.json")["files"]:
        raw = (ROOT / EXPORTS / x["name"]).read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(raw).hexdigest() != x["sha256"]:
            out.append(x["name"])
    return out


def search(figures: list[Figure], text: str, groups: list[str]) -> list[Figure]:
    needle = text.strip().lower()
    return [
        f
        for f in figures
        if (not groups or f.group in groups) and needle in f"{f.id} {f.label} {value(f)} {f.note} {f.file}".lower()
    ]
