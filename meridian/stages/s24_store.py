"""Stage 24's tables, added to the shared database. The logs are append-only; state is always read from them.

The two UNIQUE constraints on `refund_ledger` are the last line of defence for "one refund, once": one row per action
key, and one row per case even if somebody invents a second key.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from meridian.core.db import Database, assert_synthetic, protect

SCHEMA = """
CREATE TABLE IF NOT EXISTS dispute_cases (
  case_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, customer_id TEXT NOT NULL, account_ref TEXT NOT NULL,
  value_minor INTEGER NOT NULL CHECK (value_minor > 0), currency TEXT NOT NULL, reason TEXT NOT NULL,
  upstream_reason TEXT NOT NULL, source TEXT NOT NULL, proposal_id TEXT, blocked_approvers TEXT NOT NULL,
  evidence TEXT NOT NULL, fixture INTEGER NOT NULL, opened_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS agent_events (
  event_id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES dispute_cases(case_id), tenant TEXT NOT NULL,
  action_key TEXT NOT NULL, actor TEXT NOT NULL, ts TEXT NOT NULL, state TEXT NOT NULL, prior_event_id TEXT,
  type TEXT NOT NULL, payload TEXT NOT NULL, payload_hash TEXT NOT NULL, UNIQUE (tenant, action_key));
CREATE INDEX IF NOT EXISTS ix_agent_events_case ON agent_events (tenant, case_id);
CREATE TABLE IF NOT EXISTS agents (
  agent_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, name TEXT NOT NULL, version TEXT NOT NULL, purpose TEXT NOT NULL,
  first_owner TEXT NOT NULL, policy TEXT NOT NULL, actions TEXT NOT NULL, tools TEXT NOT NULL,
  monthly_allowance_minor INTEGER NOT NULL CHECK (monthly_allowance_minor >= 0),
  human_approval INTEGER NOT NULL CHECK (human_approval = 1), registered_by TEXT NOT NULL, registered_at TEXT NOT NULL,
  daily_refund_limit_minor INTEGER CHECK (daily_refund_limit_minor >= 0));  -- empty: use the setting
CREATE TABLE IF NOT EXISTS delegations (
  delegation_id TEXT PRIMARY KEY, agent_id TEXT NOT NULL REFERENCES agents(agent_id), tenant TEXT NOT NULL,
  delegator TEXT NOT NULL, granted_at TEXT NOT NULL, expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS agent_control (
  control_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, agent_id TEXT, type TEXT NOT NULL, actor TEXT NOT NULL,
  ts TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS action_requests (
  tenant TEXT NOT NULL, action_key TEXT NOT NULL, version INTEGER NOT NULL,
  case_id TEXT NOT NULL REFERENCES dispute_cases(case_id), agent_id TEXT NOT NULL REFERENCES agents(agent_id),
  action TEXT NOT NULL, payload TEXT NOT NULL, payload_hash TEXT NOT NULL, policy_version TEXT NOT NULL,
  on_behalf_of TEXT NOT NULL, requested_by TEXT NOT NULL, ts TEXT NOT NULL,
  PRIMARY KEY (tenant, action_key, version));
CREATE TABLE IF NOT EXISTS approvals (
  approval_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, case_id TEXT NOT NULL REFERENCES dispute_cases(case_id),
  action_key TEXT NOT NULL, action TEXT NOT NULL, request_version INTEGER NOT NULL, payload_hash TEXT NOT NULL,
  policy_version TEXT NOT NULL, approver TEXT NOT NULL, role TEXT NOT NULL,
  outcome TEXT NOT NULL CHECK (outcome IN ('approved','declined')), reason TEXT NOT NULL, ts TEXT NOT NULL,
  expires_at TEXT NOT NULL, evidence_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS refund_receipts (
  receipt_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, action_key TEXT NOT NULL, case_id TEXT NOT NULL,
  amount_minor INTEGER NOT NULL, currency TEXT NOT NULL, account_ref TEXT NOT NULL, payload_hash TEXT NOT NULL,
  approvals TEXT NOT NULL, policy_version TEXT NOT NULL, executed_at TEXT NOT NULL, UNIQUE (tenant, action_key));
CREATE TABLE IF NOT EXISTS refund_ledger (
  entry_id TEXT PRIMARY KEY, tenant TEXT NOT NULL, action_key TEXT NOT NULL, case_id TEXT NOT NULL,
  amount_minor INTEGER NOT NULL CHECK (amount_minor < 0), currency TEXT NOT NULL, payload_hash TEXT NOT NULL,
  receipt_id TEXT NOT NULL UNIQUE REFERENCES refund_receipts(receipt_id),
  source TEXT NOT NULL CHECK (source IN ('execution','receipt_after_crash','receipt_after_restore','sent_by_hand')),
  posted_at TEXT NOT NULL, UNIQUE (tenant, action_key), UNIQUE (tenant, case_id));
CREATE TABLE IF NOT EXISTS agent_spend (
  spend_id TEXT PRIMARY KEY, agent_id TEXT NOT NULL REFERENCES agents(agent_id), tenant TEXT NOT NULL, case_id TEXT,
  month TEXT NOT NULL, step TEXT NOT NULL, amount_minor INTEGER NOT NULL CHECK (amount_minor >= 0), ts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS agent_memory (
  tenant TEXT NOT NULL, user_id TEXT NOT NULL, case_id TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
  ts TEXT NOT NULL, PRIMARY KEY (tenant, user_id, case_id, key));
CREATE TABLE IF NOT EXISTS leases (
  tenant TEXT NOT NULL, case_id TEXT NOT NULL, holder TEXT NOT NULL, expires_at TEXT NOT NULL,
  PRIMARY KEY (tenant, case_id));
"""
APPEND_ONLY = ("dispute_cases", "agent_events", "agents", "delegations", "agent_control", "action_requests",
               "approvals", "refund_receipts", "refund_ledger", "agent_spend")


def ensure(db: Database) -> None:
    """Safe to call every time: a database that Stage 23 made gets the new tables and keeps its data."""
    if db.one("SELECT 1 FROM sqlite_master WHERE name = 'leases'"):
        if not db.one("SELECT 1 FROM pragma_table_info('approvals') WHERE name = 'evidence_hash'"):
            raise RuntimeError("An earlier Stage 24 build made this database. Rebuild it: `python -m meridian demo`.")
        return
    with db.lock:
        db.conn.executescript(SCHEMA)
        protect(db.conn, APPEND_ONLY)


def backup(db: Database, target: Path) -> Path:
    """A consistent copy taken while the app runs."""
    target.unlink(missing_ok=True)
    out = sqlite3.connect(target)
    try:
        with db.lock:
            db.conn.backup(out)
    finally:
        out.close()
    return target


def restore(copy: Path, target: Path) -> None:
    """Put the last good copy in place. Both files must be our own synthetic databases."""
    assert_synthetic(copy)
    if target.exists():
        assert_synthetic(target)
    for suffix in ("", "-wal", "-shm"):
        Path(str(target) + suffix).unlink(missing_ok=True)
    target.write_bytes(copy.read_bytes())
