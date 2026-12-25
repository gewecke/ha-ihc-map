"""Runtime polling for IHC product output resources."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import date, datetime, time
from math import isfinite

from ihcsdk.ihccontroller import IHCController
from homeassistant.core import callback
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator


_LOGGER = logging.getLogger(__name__)
_MAX_INDIVIDUAL_READS = 16


def read_runtime_values(
    controller: IHCController, resource_ids: set[int]
) -> dict[int, bool | int | float | str]:
    """Read runtime resources in one controller request when supported."""
    if not resource_ids:
        return {}

    ids = sorted(resource_ids)
    get_many = getattr(controller, "get_runtime_values", None)
    if get_many is None:
        raise RuntimeError("The IHC SDK does not support bulk runtime reads")

    values = get_many(ids)
    normalized = _normalize_values(values)
    if normalized is None:
        raise RuntimeError("The IHC controller returned no bulk runtime values")

    result = {resource_id: normalized[resource_id] for resource_id in ids if resource_id in normalized}
    missing = [resource_id for resource_id in ids if resource_id not in result]
    if len(missing) > _MAX_INDIVIDUAL_READS:
        _LOGGER.warning(
            "IHC bulk read omitted %s resources; skipping individual retries to limit controller load",
            len(missing),
        )
        return result

    for resource_id in missing:
        value = controller.get_runtime_value(resource_id)
        if _is_runtime_value(value):
            result[resource_id] = value
    return result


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


class IHCResourceCoordinatorEntity(CoordinatorEntity):
    """Skip entity state writes when an unrelated coordinator key changes."""

    def _track_coordinator_resource(self, resource_id: int | str) -> None:
        """Remember the resource value currently represented by this entity."""
        self._tracked_resource_id = resource_id
        self._tracked_resource_value = (self.coordinator.data or {}).get(resource_id)

    @callback
    def _handle_coordinator_update(self) -> None:
        """Write state only when this entity's resource value changed."""
        resource_id = getattr(self, "_tracked_resource_id", None)
        if resource_id is not None:
            value = (self.coordinator.data or {}).get(resource_id)
            if value == self._tracked_resource_value:
                return
            self._tracked_resource_value = value
        super()._handle_coordinator_update()
