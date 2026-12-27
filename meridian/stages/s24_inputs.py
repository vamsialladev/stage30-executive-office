"""Read Stage 23's exports, or the labelled fixture if they are missing or do not match their manifest."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from meridian import paths
from meridian.core.scenario import BASELINE_ID

FILES = ("disputed_exceptions.json", "resolution_proposals.json")
EXPECTED = {"stage": 23, "schema_version": "1.0", "scenario_id": BASELINE_ID, "period": "FY2027", "currency": "USD"}


class BadInput(ValueError):
    pass


def check(folder: Path) -> dict[str, Any]:
    """The manifest must name this scenario, period, currency and version, and both files must match their checksums."""
    try:
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        wrong = [f"{k} is {manifest.get(k)!r}, not {v!r}" for k, v in EXPECTED.items() if manifest.get(k) != v]
        listed = {f["name"]: f for f in manifest["files"]}
        out: dict[str, Any] = {"manifest": manifest, "files": []}
        for name in FILES:
            raw = (folder / name).read_bytes()
            if hashlib.sha256(raw).hexdigest() != listed[name]["sha256"]:
                wrong.append(f"{name} does not match its checksum")
            out[name] = json.loads(raw)["records"]
            out["files"].append({k: listed[name][k] for k in ("name", "count", "sha256")})
            wrong += [f"{name} has {len(out[name])} records, not {listed[name]['count']}"] \
                if len(out[name]) != listed[name]["count"] else []
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise BadInput(f"{type(exc).__name__}: {exc}") from exc
    if wrong:
        raise BadInput("; ".join(wrong))
    return out


def load(folder: Path | None = None) -> dict[str, Any]:
    folder = folder or paths.exports(23)
    try:
        got = check(folder)
        fixture, why = bool(got["manifest"].get("fixture")), None
    except BadInput as exc:
        got = check(paths.UPSTREAM_FIXTURES / "stage-23")
        # Only the kind of problem is kept: a full message could carry a path from this computer.
        fixture, why = True, str(exc).split(":")[0] if "Error" in str(exc) else str(exc)
    return {"cases": got[FILES[0]], "proposals": got[FILES[1]], "fixture": fixture, "fallback_reason": why,
            "source": "fixtures/upstream/stage-23" if fixture else "exports/stage-23", "files": got["files"],
            "status": "SIMULATED ONLY" if fixture else "real local export",
            "fixture_inputs": [{"file": f"fixtures/upstream/stage-23/{n}", "replace_with_stage": 23} for n in FILES]
            if fixture else []}


def disputes(up: dict[str, Any]) -> list[dict[str, Any]]:
    """One dispute per open proposal. The amount and the people who may not approve come from Stage 23 unchanged."""
    by_id = {c["case_id"]: c for c in up["cases"]}
    out = []
    for p in up["proposals"]:
        c = by_id.get(p["case_id"])
        if c is None or not c["open"] or c["tenant"] != p["tenant"] or c["value_minor"] != p["amount_minor"]:
            raise BadInput(f"proposal {p['proposal_id']} does not fit an open case")
        challenged = p["action"] == "await_reviewer"
        out.append({"case_id": c["case_id"], "tenant": c["tenant"], "customer_id": c["customer_id"],
                    "account_ref": f"ACCT-{c['customer_id'][4:]}", "value_minor": p["amount_minor"],
                    "currency": p["currency"], "reason": "already_paid" if challenged else p["reason"],
                    "upstream_reason": p["reason"], "source": up["source"], "proposal_id": p["proposal_id"],
                    "blocked_approvers": p["blocked_approvers"],
                    "evidence": {"records": [r["record_id"] for r in c["source_records"]],
                                 "last_event": c["events"][-1]["event_id"], "disputed_by_customer": c["disputed"]},
                    "fixture": bool(p.get("fixture"))})
    return out


def hospitality() -> list[dict[str, Any]]:
    body = json.loads(paths.HOSPITALITY.read_text(encoding="utf-8"))
    return [{"case_id": r["case_id"], "tenant": r["tenant"], "customer_id": r["customer_id"],
             "account_ref": f"ACCT-{r['customer_id'][4:]}", "value_minor": r["value_minor"], "currency": r["currency"],
             "reason": r["reason"], "upstream_reason": r["reason"], "source": "fixtures/stage-24",
             "proposal_id": None, "blocked_approvers": [], "evidence": {"records": [], "summary": r["summary"]},
             "fixture": False} for r in body["records"]]
