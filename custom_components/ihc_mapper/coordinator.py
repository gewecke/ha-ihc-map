"""Runtime polling for IHC product output resources."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, time
from math import isfinite

from ihcsdk.ihccontroller import IHCController
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator


def read_runtime_values(
    controller: IHCController, resource_ids: set[int]
) -> dict[int, bool | int | float | str]:
    """Read runtime resources in one controller request when supported."""
    if not resource_ids:
        return {}

    ids = sorted(resource_ids)
    get_many = getattr(controller, "get_runtime_values", None)
    if get_many is not None:
        values = get_many(ids)
        normalized = _normalize_values(values)
        if normalized is not None and all(
            resource_id in normalized for resource_id in ids
        ):
            return {resource_id: normalized[resource_id] for resource_id in ids}

    return {
        resource_id: value
        for resource_id in ids
        if _is_runtime_value(value := controller.get_runtime_value(resource_id))
    }


def publish_runtime_value(
    coordinator: DataUpdateCoordinator[dict[int, bool | int | float | str]],
    resource_id: int,
    value: bool | int | float | str,
) -> None:
    """Publish a successful HA write without another controller read."""
    values = dict(coordinator.data or {})
    values[resource_id] = value
    coordinator.async_set_updated_data(values)


def _normalize_values(values: object) -> dict[int, bool | int | float | str] | None:
    """Normalize the SDK's batched resource-value response."""
    if not isinstance(values, Mapping):
        return None

    normalized: dict[int, bool | int | float | str] = {}
    for raw_id, value in values.items():
        try:
            resource_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if (safe_value := _safe_runtime_value(value)) is not None:
            normalized[resource_id] = safe_value
        elif isinstance(value, Mapping):
            nested_value = value.get("value")
            if (safe_value := _safe_runtime_value(nested_value)) is not None:
                normalized[resource_id] = safe_value
    return normalized


def _safe_runtime_value(value: object) -> bool | int | float | str | None:
    """Normalize scalar and calendar runtime values for Home Assistant."""
    if isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if isfinite(value) else None
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return None

def _is_runtime_value(value: object) -> bool:
    """Keep fallback single-resource reads within supported scalar datatypes."""
    return _safe_runtime_value(value) is not None
