"""Writable numeric inputs from IHC function blocks."""

from __future__ import annotations

from homeassistant.components.number import (
    NumberEntity,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import LIGHT_LUX, PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import IHCMapRuntimeData
from .const import DOMAIN
from .controller import IHCFunctionBlockResource
from .visibility import function_block_resource_hidden_by_default

INTEGER_TYPES = {"resource_integer", "resource_counter", "resource_light_level"}
FLOAT_TYPES = {
    "resource_floating_point",
    "resource_temperature",
    "resource_light",
    "resource_humidity_level",
}
NUMERIC_TYPES = INTEGER_TYPES | FLOAT_TYPES


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up numeric function-block inputs as Home Assistant numbers."""
    runtime: IHCMapRuntimeData = entry.runtime_data
    async_add_entities(
        IHCFunctionBlockInputNumber(runtime, element.id, resource)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "inputs" and resource.resource_type in NUMERIC_TYPES
    )


class IHCFunctionBlockInputNumber(CoordinatorEntity, NumberEntity):
    """Writable scalar input with a stable resource based entity ID."""

    _attr_has_entity_name = True
    _attr_mode = NumberMode.BOX

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        resource: IHCFunctionBlockResource,
    ) -> None:
        """Initialize a generic numeric input, adding only datatype semantics."""
        super().__init__(runtime.input_coordinator)
        self._runtime = runtime
        self._resource = resource
        self._attr_unique_id = f"ihc_input_{resource.id}"
        self._attr_name = resource.name
        self._attr_entity_registry_visible_default = (
            not function_block_resource_hidden_by_default(resource)
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_functionblock_{element_id}")}
        )
        resource_type = resource.resource_type
        if resource_type == "resource_light_level":
            self._attr_native_min_value = 0
            self._attr_native_max_value = 100
        else:
            self._attr_native_min_value = (
                -2_147_483_648 if resource_type in INTEGER_TYPES else -1_000_000
            )
            self._attr_native_max_value = (
                2_147_483_647 if resource_type in INTEGER_TYPES else 1_000_000
            )
        self._attr_native_step = 1 if resource_type in INTEGER_TYPES else 0.1
        if resource_type == "resource_temperature":
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
        elif resource_type == "resource_humidity_level":
            self._attr_native_unit_of_measurement = PERCENTAGE
        elif resource_type == "resource_light":
            self._attr_native_unit_of_measurement = LIGHT_LUX
        elif resource_type == "resource_light_level":
            self._attr_native_unit_of_measurement = PERCENTAGE

    @property
    def suggested_object_id(self) -> str:
        """Keep the entity ID tied to the IHC resource ID."""
        return f"ihc_input_{self._resource.id}"

    @property
    def available(self) -> bool:
        """Report availability when a numeric value has been read."""
        value = self.coordinator.data.get(self._resource.id)
        return (
            super().available
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
        )

    @property
    def native_value(self) -> int | float | None:
        """Return the latest numeric input value."""
        value = self.coordinator.data.get(self._resource.id)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value
        return None

    async def async_set_native_value(self, value: float) -> None:
        """Write a value using the IHC datatype's integer or floating setter."""
        if self._resource.resource_type in INTEGER_TYPES:
            setter = self._runtime.controller.set_runtime_value_int
            value_to_set: int | float = int(value)
        else:
            setter = self._runtime.controller.set_runtime_value_float
            value_to_set = float(value)
        success = await self.hass.async_add_executor_job(
            setter, self._resource.id, value_to_set
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to set IHC function-block input {self._resource.id}"
            )
        await self.coordinator.async_request_refresh()
