"""Who may act. These checks run in the server on every request; the browser only mirrors them.

Identities are simulated personas, not authentication. See SECURITY.md.
"""

from __future__ import annotations

from dataclasses import dataclass


class AccessError(RuntimeError):
    """Base: the server answers 403."""


class UnknownIdentity(RuntimeError):
    """The server answers 401."""


class TenantViolation(AccessError):
    pass


class SeparationViolation(AccessError):
    pass


class RoleViolation(AccessError):
    pass


@dataclass(frozen=True)
class Identity:
    user_id: str
    name: str
    role: str
    tenant: str
    customer_id: str | None = None


def require_role(who: Identity, *roles: str) -> None:
    if who.role not in roles:
        raise RoleViolation(f"role {who.role} may not do this; it needs {' or '.join(roles)}")


def require_tenant(who: Identity, tenant: str) -> None:
    if who.tenant != tenant:
        raise TenantViolation("this record belongs to another tenant")


def require_independent(who: Identity, *previous: str | None) -> None:
    """The reviewer must not be anyone who already took part: the original decider or the challenger."""
    if who.user_id in {p for p in previous if p}:
        raise SeparationViolation("you cannot review a decision you made or a challenge you raised")
