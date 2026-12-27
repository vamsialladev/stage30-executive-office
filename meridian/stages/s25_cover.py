"""Owners and backups of the critical services. The app checks the names people give. It never suggests one."""

from __future__ import annotations

from typing import Any

from meridian.stages.s25_config import config, services

Names = dict[str, tuple[str | None, str | None]]


def first_names() -> Names:
    return {s["service_id"]: (s["owner"], s["backup"]) for s in services()}


def steady_seats(rows: list[dict[str, Any]]) -> dict[str, str]:
    """Seats filled by the same person from January to December, with their skill. Only these may hold a service."""
    return {r["position_id"]: r["skill"] for r in rows if r["starts"] == 1 and r["ends"] is None}


def problems(names: Names, steady: dict[str, str]) -> dict[str, list[str]]:
    """What is wrong with each service's cover. An empty list means an owner and a different backup are in place."""
    rules, out = config()["cover_rules"], {}
    owners = [o for o, _ in names.values()]
    backups = [b for _, b in names.values()]
    for s in services():
        owner, backup = names.get(s["service_id"], (None, None))
        bad = []
        for what, seat, held, most in (
            ("owner", owner, owners, rules["owns_at_most"]),
            ("backup", backup, backups, rules["backs_up_at_most"]),
        ):
            if not seat:
                bad.append(f"no {what}")
            elif seat not in steady:
                bad.append(f"the {what}, {seat}, is not filled all year")
            elif steady[seat] not in s["skills"]:
                bad.append(f"the {what}, {seat}, does not have the skill")
            elif held.count(seat) > most:
                bad.append(f"{seat} is already {what} of {most} service{'s' if most > 1 else ''}")
        if owner and owner == backup:
            bad.append("the owner and the backup are the same seat")
        out[s["service_id"]] = bad
    return out
