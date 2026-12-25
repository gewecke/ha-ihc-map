"""Local counters for IHC resource value traffic."""

from __future__ import annotations

from collections import deque
from threading import Lock
from time import monotonic
from typing import Literal

TrafficKind = Literal["reads", "writes", "updates"]


class IHCResourceTraffic:
    """Track resource value operations with local rolling counters."""

    def __init__(self) -> None:
        """Initialize per-connection counters and rolling activity windows."""
        self._lock = Lock()
        self._totals: dict[TrafficKind, int] = {
            "reads": 0,
            "writes": 0,
            "updates": 0,
        }
        self._events: dict[TrafficKind, dict[str, deque[tuple[float, int]]]] = {
            kind: {"minute": deque(), "hour": deque()} for kind in self._totals
        }
        self._window_totals = {
            kind: {"minute": 0, "hour": 0} for kind in self._totals
        }

    def _prune(self, kind: TrafficKind, now: float) -> None:
        """Remove expired activity from the rolling counters while locked."""
        for window, duration in (("minute", 60), ("hour", 3600)):
            events = self._events[kind][window]
            cutoff = now - duration
            while events and events[0][0] < cutoff:
                _, count = events.popleft()
                self._window_totals[kind][window] -= count

    def record(self, kind: TrafficKind, count: int = 1) -> None:
        """Record a batch of resource activity at the current monotonic time."""
        if count <= 0:
            return
        with self._lock:
            now = monotonic()
            self._prune(kind, now)
            self._totals[kind] += count
            for window in ("minute", "hour"):
                self._events[kind][window].append((now, count))
                self._window_totals[kind][window] += count

    def snapshot(self) -> dict[str, int]:
        """Return cumulative and rolling counts without rescanning activity."""
        with self._lock:
            now = monotonic()
            result: dict[str, int] = {}
            for kind in self._totals:
                self._prune(kind, now)
                result[f"{kind}_total"] = self._totals[kind]
                result[f"{kind}_per_minute"] = self._window_totals[kind]["minute"]
                result[f"{kind}_per_hour"] = self._window_totals[kind]["hour"]
            return result


class IHCControllerTrafficProxy:
    """Count resource value requests while forwarding all controller methods."""

    def __init__(self, controller: object, traffic: IHCResourceTraffic) -> None:
        """Wrap one controller connection with local traffic accounting."""
        self._controller = controller
        self.traffic_stats = traffic

    def __getattr__(self, name: str) -> object:
        """Forward controller methods and count resource operations."""
        method = getattr(self._controller, name)
        if name == "get_runtime_values":

            def get_many(
                resource_ids: list[int], *args: object, **kwargs: object
            ) -> object:
                self.traffic_stats.record("reads", len(resource_ids))
                return method(resource_ids, *args, **kwargs)

            return get_many
        if name == "get_runtime_value":

            def get_one(
                resource_id: int, *args: object, **kwargs: object
            ) -> object:
                self.traffic_stats.record("reads")
                return method(resource_id, *args, **kwargs)

            return get_one
        if name == "cycle_bool_value":

            def cycle_value(
                resource_id: int, *args: object, **kwargs: object
            ) -> object:
                self.traffic_stats.record("writes", 2)
                return method(resource_id, *args, **kwargs)

            return cycle_value
        if name.startswith("set_runtime_value_"):

            def set_value(
                resource_id: int, *args: object, **kwargs: object
            ) -> object:
                self.traffic_stats.record("writes")
                return method(resource_id, *args, **kwargs)

            return set_value
        return method
