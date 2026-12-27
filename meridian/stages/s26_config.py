"""Stage 26 configuration, loaded once."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from meridian import paths


@lru_cache(maxsize=1)
def config() -> dict[str, Any]:
    return json.loads((paths.CONFIG / "stage26.json").read_text(encoding="utf-8"))
