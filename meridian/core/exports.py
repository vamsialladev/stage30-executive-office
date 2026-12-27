"""Writes one stage's published records and their manifest, and reads them back with every checksum tested."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from meridian import paths
from meridian.core import revision
from meridian.core.clock import START, iso

SCHEMA_VERSION = "1.0"
EXPECTED = {"schema_version": SCHEMA_VERSION, "scenario_id": "SCN-FY27-BASE", "period": "FY2027", "currency": "USD"}


def _dump(body: Any) -> str:
    return json.dumps(body, indent=1, ensure_ascii=False, sort_keys=True) + "\n"


def write(stage: int, records: dict[str, list[dict[str, Any]]], *, scenario: dict[str, Any],
          inputs: list[dict[str, Any]], data_version: str, policy_version: str, rev: str,
          fixture_inputs: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    folder, files = paths.exports(stage), []
    folder.mkdir(parents=True, exist_ok=True)
    for name, rows in records.items():
        text = _dump({"schema_version": SCHEMA_VERSION, "stage": stage, "record_type": name, "records": rows})
        (folder / f"{name}.json").write_text(text, encoding="utf-8", newline="\n")
        files.append({"name": f"{name}.json", "record_type": name, "count": len(rows),
                      "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()})
    manifest = {"stage": stage, "schema_version": SCHEMA_VERSION, "scenario_id": scenario["scenario_id"],
                "period": scenario["period"], "currency": scenario["currency"], "boundary": scenario["boundary"],
                "seed": scenario["seed"], "generated_at": iso(START), "code_revision": rev,
                "code_dirty": revision.inputs_dirty(), "data_version": data_version, "policy_version": policy_version,
                "producer_command": "python -m meridian demo", "inputs": inputs,
                "fixture_inputs": fixture_inputs or [], "files": files}
    (folder / "manifest.json").write_text(_dump(manifest), encoding="utf-8", newline="\n")
    return manifest


def read(stage: int, names: tuple[str, ...] | None = None, folder: Path | None = None,
         allow_stand_ins: bool = False) -> dict[str, Any]:
    """The named files of a stage's export, or all of them. `problems` is empty only when every check passed.

    An export that was built on stand-in data counts as a problem, unless the reader says it can live with that."""
    folder, problems, out = folder or paths.exports(stage), [], {}
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        problems += [f"{k} is {manifest.get(k)!r}, not {v!r}" for k, v in {"stage": stage, **EXPECTED}.items()
                     if manifest.get(k) != v]
        if manifest.get("fixture_inputs") and not allow_stand_ins:
            problems.append("it was built on stand-in data")
        listed = {f["name"]: f["sha256"] for f in manifest["files"]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"problems": [f"Stage {stage}: no readable manifest"], "records": {}, "code_revision": None,
                "versions": {}, "files": []}
    for name in names or sorted(n.removesuffix(".json") for n in listed):
        try:
            raw = (folder / f"{name}.json").read_bytes()
            if hashlib.sha256(raw).hexdigest() != listed.get(f"{name}.json"):
                problems.append(f"{name} does not match its checksum")
            else:
                rows = json.loads(raw)["records"]
                if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
                    raise TypeError("no list of records")
                out[name] = rows
        except TypeError:
            problems.append(f"{name} holds no records")
        except (OSError, ValueError, KeyError):
            problems.append(f"{name} is missing")
    return {"problems": [f"Stage {stage}: {p}" for p in problems], "records": out,
            "code_revision": manifest.get("code_revision"),
            "versions": {k: manifest.get(k) for k in ("data_version", "policy_version")},
            "files": [{"name": f"{n}.json", "count": len(rows), "sha256": listed[f"{n}.json"]}
                      for n, rows in out.items()]}
