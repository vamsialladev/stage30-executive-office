"""Payments that a stage approved and sent outside Stage 24's refund ledger, for example a correction.

Stage 24 treats a receipt it does not know as a second refund and stops its agent. That is right, so a stage that pays
at the same provider writes the exact payment down here first, in the same transaction as its own intent.
"""

from __future__ import annotations

from meridian.core.db import Database, protect

SCHEMA = """
CREATE TABLE IF NOT EXISTS approved_payments (
  tenant TEXT NOT NULL, action_key TEXT NOT NULL, payload_hash TEXT NOT NULL, case_id TEXT NOT NULL,
  amount_minor INTEGER NOT NULL CHECK (amount_minor > 0), stage INTEGER NOT NULL, approved_by TEXT NOT NULL,
  ts TEXT NOT NULL, PRIMARY KEY (tenant, action_key, payload_hash));
"""


def ensure(db: Database) -> None:
    if not db.one("SELECT 1 FROM sqlite_master WHERE name = 'approved_payments'"):
        with db.lock:
            db.conn.executescript(SCHEMA)
            protect(db.conn, ("approved_payments",))


def allow(db: Database, *, tenant: str, action_key: str, payload_hash: str, case_id: str, amount_minor: int, stage: int,
          approved_by: str, ts: str) -> None:
    with db.tx() as c:
        c.execute("INSERT OR IGNORE INTO approved_payments VALUES (?,?,?,?,?,?,?,?)",
                  (tenant, action_key, payload_hash, case_id, amount_minor, stage, approved_by, ts))


def known(db: Database, receipt: dict) -> bool:
    """Is this receipt exactly a payment that was approved elsewhere? Key, content and amount must all agree."""
    if not db.one("SELECT 1 FROM sqlite_master WHERE name = 'approved_payments'"):
        return False
    return bool(db.one("SELECT 1 FROM approved_payments WHERE tenant = ? AND action_key = ? AND payload_hash = ? "
                       "AND case_id = ? AND amount_minor = ?",
                       tuple(receipt[k] for k in ("tenant", "action_key", "payload_hash", "case_id", "amount_minor"))))
