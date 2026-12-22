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
        """Record a batch of resource activity at the current monotonic time."""
        if count <= 0:
            return
        now = monotonic()
        with self._lock:
            self._totals[kind] += count
            self._events[kind].append((now, count))

    def snapshot(self) -> dict[str, int]:
        """Return cumulative counts and rolling one-minute/one-hour counts."""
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
