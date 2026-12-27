"""Stage 23 configuration, loaded once."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from meridian import paths
from meridian.core.approvals import Identity, UnknownIdentity


@lru_cache(maxsize=1)
def config() -> dict[str, Any]:
    return json.loads((paths.CONFIG / "stage23.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def benchmarks() -> dict[str, dict[str, Any]]:
    data = json.loads((paths.CONFIG / "benchmarks.json").read_text(encoding="utf-8"))
    return {b["id"]: b for b in data["benchmarks"]}


def customers() -> dict[str, dict[str, Any]]:
    return {c["customer_id"]: c for c in config()["customers"]}


@lru_cache(maxsize=1)
def identities() -> dict[str, Identity]:
    data = json.loads((paths.CONFIG / "identities.json").read_text(encoding="utf-8"))
    return {i["user_id"]: Identity(**i) for i in data["identities"]}


def identify(user_id: str | None) -> Identity:
    who = identities().get(user_id or "")
    if who is None:
        raise UnknownIdentity("unknown or missing identity")
    return who
