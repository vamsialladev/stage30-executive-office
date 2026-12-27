"""Stage 22 configuration, and the one sentence and word check that keep it from sounding like legal advice."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any

from meridian import paths

GROUP = "t-group"
SUBJECT = "payment-assistant"
DISCLAIMER = ("These are illustrative internal rules of a fictional bank. They are not legal advice, legal approval or "
              "certification.")
CLAIMS = re.compile(r"\b(compliant|certified|certification|conformity|conforms|legally approved|regulator approved)\b",
                    re.IGNORECASE)


@lru_cache(maxsize=1)
def config() -> dict[str, Any]:
    return json.loads((paths.CONFIG / "stage22.json").read_text(encoding="utf-8"))


def fixture(name: str) -> dict[str, Any]:
    return json.loads((paths.ROOT / "fixtures" / "stage-22" / f"{name}.json").read_text(encoding="utf-8"))


def candidate(version: str) -> dict[str, Any]:
    return next(c for c in fixture("candidates")["candidates"] if c["version"] == version)


def check_claims(text: str) -> str:
    """Refuse words that would claim more than an internal check. The fixed sentence is the only place for them."""
    found = CLAIMS.search(text.replace(DISCLAIMER, ""))
    if found:
        raise ValueError(f"this text claims too much: {found[0]!r}")
    return text
