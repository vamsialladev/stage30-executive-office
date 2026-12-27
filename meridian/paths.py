"""Every path the application reads or writes, in one place."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(os.environ.get("MERIDIAN_ROOT", Path(__file__).resolve().parents[1]))
CONFIG = ROOT / "config"
CONTRACTS = ROOT / "contracts"
FEEDS = ROOT / "fixtures" / "stage-23"
UPSTREAM_FIXTURES = ROOT / "fixtures" / "upstream"
HOSPITALITY = ROOT / "fixtures" / "stage-24" / "hospitality_disputes.json"
OPERATIONS = ROOT / "fixtures" / "stage-28"
SCENARIO_FIXTURES = ROOT / "fixtures" / "scenarios"


def out_root() -> Path:
    """Where generated files go. Tests point this at a temporary folder."""
    return Path(os.environ.get("MERIDIAN_OUT", ROOT))


def reports(stage: int = 23) -> Path:
    return out_root() / "reports" / f"stage-{stage}"


def exports(stage: int = 23) -> Path:
    return out_root() / "exports" / f"stage-{stage}"


def snapshot(stage: int = 23) -> Path:
    return out_root() / "dist" / ("snapshot" if stage == 23 else f"snapshot-{stage}")


def db_path() -> Path:
    return Path(os.environ.get("MERIDIAN_DB", ROOT / "var" / "meridian.db"))


def provider_path(db: Path | None = None) -> Path:
    """The simulated payment provider keeps its own file, because a real one is somebody else's system."""
    db = db or db_path()
    return db.with_name(f"{db.stem}.provider.db")
