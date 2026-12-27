"""Deterministic record IDs (PREFIX-NNNNNN) and canonical hashing."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

ID_RE = re.compile(r"^[A-Z]{2,5}-\d{6}$")


def make_id(prefix: str, n: int) -> str:
    out = f"{prefix}-{n:06d}"
    if not ID_RE.match(out):
        raise ValueError(f"bad record id: {out}")
    return out


def canonical(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def payload_hash(payload: Any) -> str:
    return hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest()
