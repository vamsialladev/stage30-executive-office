"""Stage 29 configuration, and the sentence that every page, document and report has to carry."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from meridian import paths
from meridian.core import labels
from meridian.stages.s22_config import SUBJECT

DISCLOSURE = ("One author wrote the assistant's answers, the test cases and the review. The people are simulated, and "
              "nobody from outside has checked this. It is not independent assurance.")
MADE_UP = labels.label("synthetic", "unverified", labels.ASSUMPTION)
SCORED = ("The answers are made up and no model was run. Only the counting is real, so no figure here is the accuracy "
          "of a model.")
KINDS = {"action": "Refund, no refund or a person", "retrieval": "Which policy clause",
         "text": "Dispute reason, from a note", "voice": "Dispute reason, from a call transcript",
         "code": "Edit of a matching rule"}


@lru_cache(maxsize=1)
def config() -> dict[str, Any]:
    return json.loads((paths.CONFIG / "stage29.json").read_text(encoding="utf-8"))


def fixture(name: str) -> dict[str, Any]:
    return json.loads((paths.ROOT / "fixtures" / "stage-29" / f"{name}.json").read_text(encoding="utf-8"))


__all__ = ["DISCLOSURE", "KINDS", "MADE_UP", "SCORED", "SUBJECT", "config", "fixture"]
