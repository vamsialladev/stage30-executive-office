"""Pre-registered experiments. The plan is hashed when it is registered; the runner refuses any other plan.

Running one here draws from a seeded simulation at stated rates. That tests the method and the decision rule. It is
"synthetic, measured on a simulation" and never evidence that a real customer would see the same lift.
"""

from __future__ import annotations

import json
import math
import random
from typing import Any

from meridian.core.db import Database
from meridian.core.ids import canonical, payload_hash
from meridian.core.money import fmt
from meridian.stages.s23_cohorts import Z95, wilson
from meridian.stages.s23_config import config
from meridian.stages.s23_economics import cents

PLAN_FIELDS = ("experiment_id", "question", "cohort", "assignment_unit", "arms", "sample_per_arm", "primary_outcome",
               "guardrails", "stopping_rule", "decision_rule", "analysis", "seed")


class PlanError(RuntimeError):
    pass


def register(db: Database, plan: dict[str, Any], ts: str) -> str:
    missing = [k for k in PLAN_FIELDS if not plan.get(k)]
    if missing:
        raise PlanError(f"the plan is missing {', '.join(missing)}")
    digest = payload_hash(plan)
    with db.tx() as c:
        have = c.execute("SELECT plan_hash FROM experiments WHERE experiment_id = ?",
                         (plan["experiment_id"],)).fetchone()
        if have:
            if have["plan_hash"] != digest:
                raise PlanError("this experiment is already registered with a different plan; use a new ID")
            return digest
        c.execute("INSERT INTO experiments VALUES (?,?,?,?, 'registered', NULL)",
                  (plan["experiment_id"], canonical(plan), digest, ts))
    return digest


def _guardrails(pb: float, pc: float, observed: dict[str, Any]) -> list[dict[str, Any]]:
    b, c = observed["baseline"], observed["candidate"]
    ledger = "synthetic ledger, lookalikes planted"
    return [
        {"name": "Failure rate is not above baseline", "observed": [round(1 - pb, 4), round(1 - pc, 4)],
         "passed": pc >= pb, "source": "this simulation"},
        {"name": "No more wrong matches than baseline", "observed": [b["false_matches"], c["false_matches"]],
         "passed": c["false_matches"] <= b["false_matches"], "source": ledger},
        {"name": "No wrong match on a high-value case",
         "observed": [b["high_value_false_matches"], c["high_value_false_matches"]],
         "passed": c["high_value_false_matches"] == 0, "source": ledger},
        {"name": "Challenge rate up by no more than 0.5 points", "observed": None, "passed": None,
         "source": "not measured yet: it needs real customers in a pilot"}]


def run_matcher(db: Database, plan: dict[str, Any], a: dict[str, Any], observed: dict[str, Any]) -> dict[str, Any]:
    """`observed` holds the guardrail counts measured on the synthetic ledger, by arm."""
    row = db.one("SELECT * FROM experiments WHERE experiment_id = ?", (plan.get("experiment_id"),))
    if row is None:
        raise PlanError("register the plan before running it")
    if row["plan_hash"] != payload_hash(plan):
        raise PlanError("the plan changed after it was registered; the run is refused")
    n = plan["sample_per_arm"]
    rng = random.Random(plan["seed"])
    price, rework = a["price_per_success_minor"], a["rework_per_failure_minor"]
    arms = {}
    for name in plan["arms"]:
        k = sum(rng.random() < a[f"{name}_success_bp"] / 10000 for _ in range(n))
        arms[name] = {"attempts": n, "successes": k, "failed_cases": n - k, "success_rate": round(k / n, 4),
                      "interval": wilson(k, n),
                      "contribution_minor": k * price - n * a[f"{name}_cost_per_attempt_minor"] - (n - k) * rework}
    pb, pc = arms["baseline"]["successes"] / n, arms["candidate"]["successes"] / n
    half = Z95 * math.sqrt((pb * (1 - pb) + pc * (1 - pc)) / n)
    extra = a["candidate_cost_per_attempt_minor"] - a["baseline_cost_per_attempt_minor"]
    interval = [cents(n * ((pc - pb + s * half) * (price + rework) - extra)) for s in (-1, 1)]
    guard = _guardrails(pb, pc, observed)
    reasons = [] if interval[0] > 0 else ["the interval for the contribution difference is not above zero"]
    reasons += [f"guardrail failed: {g['name'].lower()}" for g in guard if g["passed"] is False]
    result = {"experiment_id": plan["experiment_id"], "plan_hash": row["plan_hash"], "arms": arms,
              "lift_pp": round(100 * (pc - pb), 2),
              "lift_interval_pp": [round(100 * (pc - pb + s * half), 2) for s in (-1, 1)],
              "contribution_difference_minor": arms["candidate"]["contribution_minor"]
              - arms["baseline"]["contribution_minor"],
              "contribution_difference_interval_minor": interval, "guardrails": guard,
              "decision": "do not ship" if reasons else "ship",
              "decision_reasons": reasons or ["every rule in the registered plan passed"],
              "clustering": design_effect(n, pb, pc), "label": "synthetic · measured",
              "basis": "Measured on a seeded simulation at the brief's rates. Not evidence of lift for real customers."}
    with db.tx() as c:
        c.execute("UPDATE experiments SET status = 'run', result = ? WHERE experiment_id = ?",
                  (canonical(result), plan["experiment_id"]))
    return result


def design_effect(n: int, pb: float, pc: float, cluster: int = 110, icc: float = 0.05) -> dict[str, Any]:
    """Cases from one customer look alike. A live pilot assigns whole accounts, so 5,000 cases say less."""
    de = 1 + (cluster - 1) * icc
    half = Z95 * math.sqrt((pb * (1 - pb) + pc * (1 - pc)) / (n / de))
    return {"cases_per_account": cluster, "assumed_icc": icc, "design_effect": round(de, 2),
            "effective_cases_per_arm": round(n / de),
            "lift_interval_pp": [round(100 * (pc - pb + s * half), 2) for s in (-1, 1)],
            "note": "110 is the average cases per customer per month in the synthetic book. The intra-account "
                    "correlation is an assumption, to be measured in the shadow test."}


def sample_size(p: float, lift: float) -> int:
    """Per arm, two-sided 5%, 80% power, two proportions."""
    q = p + lift
    return math.ceil((Z95 + 0.841621) ** 2 * (p * (1 - p) + q * (1 - q)) / lift ** 2)


def stored(db: Database) -> list[dict[str, Any]]:
    return [{**dict(r), "plan": json.loads(r["plan"]), "result": json.loads(r["result"]) if r["result"] else None}
            for r in db.rows("SELECT * FROM experiments ORDER BY experiment_id")]


def matcher_plan(seed: int, n: int) -> dict[str, Any]:
    high = fmt(config()["matching"]["high_value_minor"], 0)
    return {"experiment_id": "EXP-230001", "question": "Does the candidate matcher contribute more than the baseline?",
            "cohort": "Payment cases of customers with both feeds connected",
            "assignment_unit": "customer account in a live pilot; independent cases in this simulation",
            "arms": ["baseline", "candidate"], "sample_per_arm": n,
            "primary_outcome": f"Contribution difference per {n:,} cases",
            "guardrails": ["Failure rate not above baseline", "No more wrong matches than baseline",
                           f"No wrong match on a case of {high} or more", "Challenge rate up by at most 0.5 points"],
            "stopping_rule": "Fixed sample, one analysis at the end. Stop at once on any wrong high-value match.",
            "decision_rule": "Ship only if the 95% interval of the contribution difference is above zero and every "
                             "guardrail passes.",
            "analysis": "Difference of proportions with a 95% interval; Wilson interval per arm.", "seed": seed}


def onboarding_plan(seed: int, week4_rate: float, weekly_registrations: int) -> dict[str, Any]:
    n = sample_size(week4_rate, 0.10)
    return {"experiment_id": "EXP-230002",
            "question": "Does guided bank-feed setup in the first session raise week-four retention for self-serve?",
            "cohort": "New self-serve accounts with no bank feed", "assignment_unit": "customer account",
            "arms": ["current onboarding", "guided bank-feed setup"], "sample_per_arm": n,
            "minimum_effect": "10 percentage points, 80% power, two-sided 5%",
            "enrolment_weeks": math.ceil(2 * n / weekly_registrations),
            "primary_outcome": "Share of registered accounts still active in week four",
            "guardrails": ["Support time per new account up by at most 10 minutes",
                           "Share of sign-ups abandoned at the bank step not above 15%",
                           "Customers can skip the step and still use file upload"],
            "stopping_rule": f"Fixed sample of {n} accounts per arm, then four weeks of follow-up. No early stop for "
                             "success. Stop at once if a guardrail is breached.",
            "decision_rule": "Roll out if the 95% interval of the difference is above zero and every guardrail passes.",
            "analysis": "Difference of proportions among all registered accounts, activated or not.", "seed": seed}
