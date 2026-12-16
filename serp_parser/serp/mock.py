"""Offline provider: replays a recorded SERP fixture so the whole pipeline runs without API keys.

To make the position-history view meaningful in a demo, results are lightly reshuffled per date
(deterministically: the same date always gives the same SERP).
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from ..config import PROJECT_ROOT, Settings
from .base import SerpResult, organic_to_results

FIXTURE = PROJECT_ROOT / "tests" / "fixtures" / "serp_mock.json"


class MockSerpProvider:
    name = "mock"

    def __init__(self, settings: Settings, fixture: Path = FIXTURE):
        self.s = settings
        self.data: dict = json.loads(fixture.read_text(encoding="utf-8"))
        self.run_date = ""

    def search(self, keyword: str) -> tuple[list[SerpResult], dict]:
        raw = self.data.get(keyword) or self.data["_default"]
        items = list(raw["organic_results"])
        rnd = random.Random(f"{keyword}|{self.run_date}")
        for i in range(len(items) - 1):
            if rnd.random() < 0.25:
                items[i], items[i + 1] = items[i + 1], items[i]
        return organic_to_results(items, self.s.serp_depth), {"mock": True, "organic_results": items}
