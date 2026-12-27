"""Where does AI help developers? Only a fair comparison may answer that. None was run, so no figure is given.

Elapsed time and review effort are two clocks. They are never added up: a change can be written quickly and be slow to
review, and one combined figure would hide it.
"""

from __future__ import annotations

from typing import Any

from meridian.stages.s26_config import config

FIELDS = ("task_id", "pair", "arm", "elapsed_minutes", "review_minutes", "accepted", "rework_lines",
          "hidden_tests_failed", "cost_minor", "tools", "human_decisions")
ACCEPTED = ("as_is", "after_edits", "rejected")
SAFE_WORDING = "No fair comparison was run, so no productivity claim is made."


class StudyError(ValueError):
    pass


def check(task: dict[str, Any]) -> dict[str, Any]:
    if set(task) != set(FIELDS):
        raise StudyError(f"a task has exactly these fields: {', '.join(FIELDS)}")
    if task["arm"] not in config()["developer_study"]["arms"] or task["accepted"] not in ACCEPTED:
        raise StudyError("unknown arm or result")
    for k in ("elapsed_minutes", "review_minutes"):
        if type(task[k]) not in (int, float) or task[k] < 0:
            raise StudyError(f"{k} must be measured on its own")
    return task


def summary(tasks: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """What may be said about AI and developer speed. With a missing arm or an incomplete pair the answer is nothing."""
    tasks = [check(t) for t in (config()["developer_study"]["tasks_done"] if tasks is None else tasks)]
    arms = config()["developer_study"]["arms"]
    pairs = {t["pair"] for t in tasks}
    whole = pairs and all(sorted(t["arm"] for t in tasks if t["pair"] == p) == sorted(arms) for p in pairs)
    if not whole:
        return {"status": "unverified", "claim": None, "safe_wording": SAFE_WORDING, "pairs": 0, "tasks": len(tasks),
                "method": "docs/stages/26/DEVELOPER_STUDY.md"}
    return {"status": "measured", "claim": None, "pairs": len(pairs), "tasks": len(tasks),
            "safe_wording": f"{len(pairs)} pairs of tasks by one developer. This says nothing about other teams.",
            "method": "docs/stages/26/DEVELOPER_STUDY.md",
            "arms": {arm: {k: sum(t[k] for t in tasks if t["arm"] == arm) for k in (
                "elapsed_minutes", "review_minutes", "rework_lines", "hidden_tests_failed", "cost_minor")}
                for arm in arms}}


def public(s: dict[str, Any]) -> dict[str, Any]:
    """The part that may be exported. A figure or a claim without a full comparison is refused."""
    if s["status"] == "unverified" and (s.get("claim") or s.get("arms")):
        raise StudyError("a productivity claim needs a full comparison")
    return {"comparison_run": s["status"] == "measured", "wording": s["safe_wording"], "pairs": s["pairs"],
            "method": s["method"]}
