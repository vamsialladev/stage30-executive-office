"""Three ways to organize the same seats, compared by counting. There are no invented scores."""

from __future__ import annotations

from typing import Any

from meridian.stages.s25_config import PROJECTED, config, services, skills

NAMES = {"central": "Centralized", "federated": "Federated", "hub": "Hub-and-spoke"}
DIVISIONS = ("t-hosp", "t-fins", "t-etec", "t-como")


def compare() -> list[dict[str, Any]]:
    org, out = config()["organization"], []
    for seats in ("12", "39"):
        for model, name in NAMES.items():
            units, home = org["placements"][model][seats], org["service_units"][model]
            sizes = [sum(u.values()) for u in units.values()]
            covered = sum(sum(units[home[s["service_id"]]].get(k, 0) for k in s["skills"]) >= 2 for s in services())
            # One seat with a skill, and nobody else in its unit or in a hub who could stand in.
            alone = sum(
                u.get(k, 0) == 1 and not (unit != "hub" and units.get("hub", {}).get(k))
                for unit, u in units.items()
                for k in skills()
            )
            out.append(
                {
                    "model": model,
                    "name": name,
                    "seats": int(seats),
                    "units": len(units),
                    "smallest_unit": min(sizes),
                    "largest_unit": max(sizes),
                    "services_with_a_backup_in_the_unit": covered,
                    "services": len(services()),
                    "skills_that_rest_on_one_seat": alone,
                    "divisions_with_their_own_engineers": sum(d in units for d in DIVISIONS),
                    "unit_leads_who_must_agree_a_shared_change": len(set(home.values())),
                    "label": PROJECTED,
                }
            )
    return out


def skills_matrix() -> list[dict[str, Any]]:
    """Counts by team and level. Never a list of what one person can or cannot do."""
    rows = []
    for t in config()["teams"]:
        s, a = t["skill"], config()["acquisition"]["seats"]
        seats = [r for r in config()["seats"]["records"][:39] if r["skill"] == s]
        now = [r for r in seats if r["starts"] == 1]
        rows.append(
            {
                "team": t["name"],
                "lead_seat": t["lead"],
                "seats_now": len(now),
                "senior_or_staff_now": sum(r["level"] != "mid" for r in now),
                "mid_now": sum(r["level"] == "mid" for r in now),
                "seats_at_39": len(seats),
                "senior_or_staff_at_39": sum(r["level"] != "mid" for r in seats),
                "services_they_can_hold": sum(s in v["skills"] for v in services()),
                "acquired_seats": a[s],
            }
        )
    return rows


def team_health(names: dict[str, tuple[str | None, str | None]]) -> list[dict[str, Any]]:
    """Two signals per team. No survey, and nothing about one person."""
    skill = {r["position_id"]: r["skill"] for r in config()["seats"]["records"]}
    out = []
    for t in config()["teams"]:
        s = t["skill"]
        held = sum(skill.get(seat) == s for pair in names.values() for seat in pair if seat)
        now = sum(r["skill"] == s and r["starts"] == 1 for r in config()["seats"]["records"])
        out.append(
            {
                "team": t["name"],
                "service_roles_held": held,
                "seats_now": now,
                "service_roles_per_seat": round(held / now, 2),
                "services_that_rest_on_one_seat": sum(skill.get(o) == s and not b for o, b in names.values()),
            }
        )
    return out


def learning() -> list[dict[str, Any]]:
    names = config()["skills"]
    return [
        {**r, "team": names[r["skill"]], "completed_but_not_proficient": r["completed"] - r["proficient"]}
        for r in config()["learning"]["records"]
    ]
