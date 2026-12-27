"""A simulated payment provider. No real money exists or moves.

It keeps its own file, as an outside system would: a crash or a restore on our side does not touch its receipts. It is
idempotent on (tenant, action key). The outage switch is part of the simulation.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from meridian.core.db import assert_synthetic
from meridian.core.ids import canonical, make_id

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS receipts (
  receipt_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, action_key TEXT NOT NULL, case_id TEXT NOT NULL,
  amount_minor INTEGER NOT NULL, currency TEXT NOT NULL, account_ref TEXT NOT NULL, payload_hash TEXT NOT NULL,
  approvals TEXT NOT NULL, policy_version TEXT NOT NULL, executed_at TEXT NOT NULL, UNIQUE (tenant, action_key));
"""


class ProviderUnavailable(RuntimeError):
    """The provider did not answer. The caller does not know whether anything happened."""


class ProviderConflict(RuntimeError):
    """The key was already used for a different refund."""


class Provider:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and self.path.stat().st_size:
            assert_synthetic(self.path)
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.executemany("INSERT OR IGNORE INTO meta VALUES (?,?)",
                              [("origin", "synthetic"), ("available", "1"), ("refund_calls", "0")])

    def _meta(self, key: str) -> str:
        return self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()["value"]

    @property
    def available(self) -> bool:
        with self.lock:
            return self._meta("available") == "1"

    def switch(self, available: bool) -> None:
        """The outage switch."""
        with self.lock:
            self.conn.execute("UPDATE meta SET value = ? WHERE key = 'available'", ("1" if available else "0",))

    @property
    def refund_calls(self) -> int:
        """How many refund requests arrived, repeats included. Tests use it to prove that no call was made."""
        with self.lock:
            return int(self._meta("refund_calls"))

    def _answer(self) -> None:
        if not self.available:
            raise ProviderUnavailable("the payment provider is not answering")

    @staticmethod
    def _receipt(row: sqlite3.Row) -> dict[str, Any]:
        return {**dict(row), "approvals": json.loads(row["approvals"])}

    def _find(self, tenant: str, action_key: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM receipts WHERE tenant = ? AND action_key = ?",
                                (tenant, action_key)).fetchone()
        return self._receipt(row) if row else None

    def refund(self, *, tenant: str, action_key: str, case_id: str, payload: dict[str, Any], payload_hash: str,
               approvals: list[str], policy_version: str, ts: str) -> dict[str, Any]:
        """The same key and payload always give the first receipt back. The approvals travel with the request, so a
        receipt alone can show who allowed it."""
        with self.lock:
            self._answer()
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                self.conn.execute("UPDATE meta SET value = CAST(value AS INTEGER) + 1 WHERE key = 'refund_calls'")
                found = self._find(tenant, action_key)
                if not found:
                    n = self.conn.execute("SELECT COUNT(*) AS n FROM receipts").fetchone()["n"]
                    found = {"receipt_id": make_id("RCT", 240001 + n), "tenant": tenant, "action_key": action_key,
                             "case_id": case_id, "amount_minor": payload["amount_minor"],
                             "currency": payload["currency"], "account_ref": payload["account_ref"],
                             "payload_hash": payload_hash, "approvals": approvals, "policy_version": policy_version,
                             "executed_at": ts}
                    self.conn.execute(f"INSERT INTO receipts VALUES ({','.join('?' * len(found))})",
                                      tuple(canonical(v) if isinstance(v, list) else v for v in found.values()))
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            self.conn.execute("COMMIT")
            if found["payload_hash"] != payload_hash:
                raise ProviderConflict(f"action key {action_key} already paid a different refund")
            return found

    def look_up(self, tenant: str, action_key: str) -> dict[str, Any] | None:
        with self.lock:
            self._answer()
            return self._find(tenant, action_key)

    def receipts(self, tenant: str) -> list[dict[str, Any]]:
        with self.lock:
            self._answer()
            return [self._receipt(r) for r in self.conn.execute(
                "SELECT * FROM receipts WHERE tenant = ? ORDER BY receipt_id", (tenant,))]

    def close(self) -> None:
        with self.lock:
            self.conn.close()
