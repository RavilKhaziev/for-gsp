from __future__ import annotations

import time
from collections import Counter


class Metrics:
    """Простые счётчики в памяти для демонстрации и диагностики.

    Метрики не претендуют на роль распределённой системы наблюдаемости:
    они живут в одном процессе и обнуляются при перезапуске.
    """

    def __init__(self) -> None:
        self._counters: Counter[tuple[str, str]] = Counter()
        self._started_at = time.monotonic()
        self._started_wall_clock = time.time()

    def increment(self, name: str, outcome: str) -> None:
        self._counters[(name, outcome)] += 1

    def snapshot(self) -> dict[str, object]:
        counters: dict[str, dict[str, int]] = {}
        for (name, outcome), value in sorted(self._counters.items()):
            counters.setdefault(name, {})[outcome] = value
        return {
            "started_at_unix": round(self._started_wall_clock, 3),
            "uptime_seconds": round(time.monotonic() - self._started_at, 1),
            "counters": counters,
        }
