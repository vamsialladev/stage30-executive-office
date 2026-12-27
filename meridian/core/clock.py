"""Simulated clock. Nothing in a simulation reads the wall clock, so every run gives the same timestamps."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

START = datetime(2027, 1, 4, 9, 0, 0, tzinfo=UTC)


def iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


class SimClock:
    """Moves forward one minute per tick. Pass `at` to resume from a stored time."""

    def __init__(self, at: str | None = None):
        self._now = parse(at) if at else START

    def now(self) -> str:
        return iso(self._now)

    def tick(self, minutes: int = 1) -> str:
        self._now += timedelta(minutes=minutes)
        return self.now()

    def advance_past(self, ts: str) -> None:
        self._now = max(self._now, parse(ts))
