"""Local counters for IHC resource value traffic."""

from __future__ import annotations

from collections import deque
from threading import Lock
from time import monotonic
from typing import Literal

TrafficKind = Literal["reads", "writes", "updates"]


class IHCResourceTraffic:
    """Track resource value operations without adding controller requests."""

    def __init__(self) -> None:
        """Initialize per-connection counters and rolling activity windows."""
        self._lock = Lock()
        self._totals: dict[TrafficKind, int] = {
            "reads": 0,
            "writes": 0,
            "updates": 0,
        }
        self._events: dict[TrafficKind, deque[tuple[float, int]]] = {
            "reads": deque(),
            "writes": deque(),
            "updates": deque(),
        }

    def record(self, kind: TrafficKind, count: int = 1) -> None:
        """Record a batch of resource values at the current monotonic time."""
        if count <= 0:
            return
        now = monotonic()
        with self._lock:
            self._totals[kind] += count
            self._events[kind].append((now, count))

    def snapshot(self) -> dict[str, int]:
        """Return cumulative counts and values observed in the last minute/hour."""
        now = monotonic()
        with self._lock:
            cutoff_hour = now - 3600
            result: dict[str, int] = {}
            for kind, events in self._events.items():
                while events and events[0][0] < cutoff_hour:
                    events.popleft()
                result[f"{kind}_total"] = self._totals[kind]
                result[f"{kind}_per_minute"] = sum(
                    count for timestamp, count in events if timestamp >= now - 60
                )
                result[f"{kind}_per_hour"] = sum(
                    count for _, count in events
                )
            return result
