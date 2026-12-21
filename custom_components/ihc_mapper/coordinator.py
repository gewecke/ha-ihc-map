"""Runtime polling for IHC product output resources."""

from __future__ import annotations

from collections.abc import Mapping
from math import isfinite

from ihcsdk.ihccontroller import IHCController


def read_runtime_values(
    controller: IHCController, resource_ids: set[int]
) -> dict[int, bool | int | float]:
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


def _normalize_values(values: object) -> dict[int, bool | int | float] | None:
    """Normalize the SDK's batched resource-value response."""
    if not isinstance(values, Mapping):
        return None

    normalized: dict[int, bool | int | float] = {}
    for raw_id, value in values.items():
        try:
            resource_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if _is_runtime_value(value):
            normalized[resource_id] = value
        elif isinstance(value, Mapping):
            nested_value = value.get("value")
            if _is_runtime_value(nested_value):
                normalized[resource_id] = nested_value
    return normalized


def _is_runtime_value(value: object) -> bool:
    """Accept runtime scalar values that Home Assistant can store."""
    return isinstance(value, (bool, int)) or (
        isinstance(value, float) and isfinite(value)
    )
