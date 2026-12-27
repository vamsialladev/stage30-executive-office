"""The git revision of the inputs that decide the outputs (code, config, contracts, fixtures).

Exports are committed after they are produced, so the revision is that of the last commit that touched an input.
"""

from __future__ import annotations

import os
import subprocess  # noqa: S404

from meridian.paths import ROOT

INPUTS = ("meridian", "config", "contracts", "fixtures")


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=20)  # noqa: S603, S607
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def code_revision() -> str:
    env = os.environ.get("MERIDIAN_CODE_REVISION")
    if env:
        return env
    return _git("log", "-1", "--format=%H", "--", *INPUTS) or "unknown"


def inputs_dirty() -> bool | None:
    """True if an input has uncommitted changes, None if git is not available."""
    out = _git("status", "--porcelain", "--", *INPUTS)
    return None if out is None else bool(out)
