"""Numeric sensor entities from IHC product resources."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import LIGHT_LUX, PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import IHCMapRuntimeData
from .const import DOMAIN, MEASUREMENT_PRODUCT_IDS
from .controller import IHCElement, IHCFunctionBlockResource, IHCInput
from .visibility import function_block_resource_hidden_by_default

FUNCTION_BLOCK_NUMERIC_TYPES = {
    "resource_integer",
    "resource_counter",
    "resource_floating_point",
    "resource_temperature",
    "resource_light",
    "resource_humidity_level",
}


# Number of measured values of each type in the HCS product definition. The
# remaining temperature resources on these products are calibration settings.
MEASURED_RESOURCE_COUNTS: dict[str, dict[str, int]] = {
    "_0x2124": {"resource_temperature": 2},
    "_0x2125": {"resource_temperature": 2},
    "_0x2135": {"resource_humidity_level": 1, "resource_temperature": 2},
    "_0x2136": {"resource_light": 1, "resource_temperature": 1},
    "_0x2138": {"resource_humidity_level": 1, "resource_temperature": 2},
    "_0x2139": {"resource_light": 1, "resource_temperature": 1},
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up numeric sensors published by IHC temperature units."""
    runtime: IHCMapRuntimeData = entry.runtime_data
    async_add_entities(
        IHCProductSensor(runtime, element.id, input_resource)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "product"
        and (element.product_identifier or "").lower() in MEASUREMENT_PRODUCT_IDS
        for input_resource in _measured_resources(element)
    )
    async_add_entities(
        IHCFunctionBlockOutputSensor(runtime, element.id, resource)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "outputs"
        and resource.resource_type in FUNCTION_BLOCK_NUMERIC_TYPES
    )


def _measured_resources(element: IHCElement) -> list[IHCInput]:
    """Select published readings and omit product calibration settings."""
    product_id = (element.product_identifier or "").lower()
    counts = MEASURED_RESOURCE_COUNTS.get(product_id, {})
    selected: list[IHCInput] = []
    for resource_type, count in counts.items():
        matches = [
            resource
            for resource in element.inputs
            if resource.resource_type == resource_type
        ]
        selected.extend(matches[:count])
    return selected


class IHCProductSensor(CoordinatorEntity, SensorEntity):
    """Expose a numeric product measurement as a stable Home Assistant sensor."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        input_resource: IHCInput,
    ) -> None:
        """Initialize a temperature, humidity, or illuminance sensor."""
        super().__init__(runtime.input_coordinator)
        self._input = input_resource
        self._attr_unique_id = f"ihc_input_{input_resource.id}"
        self._attr_name = input_resource.name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_product_{element_id}")}
        )
        if input_resource.resource_type == "resource_temperature":
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
        elif input_resource.resource_type == "resource_humidity_level":
            self._attr_device_class = SensorDeviceClass.HUMIDITY
            self._attr_native_unit_of_measurement = PERCENTAGE
        else:
            self._attr_device_class = SensorDeviceClass.ILLUMINANCE
            self._attr_native_unit_of_measurement = LIGHT_LUX

    @property
    def suggested_object_id(self) -> str:
        """Keep the entity ID tied to the IHC resource ID."""
        return f"ihc_input_{self._input.id}"

    @property
    def available(self) -> bool:
        """Report availability after the controller returns a numeric value."""
        value = self.coordinator.data.get(self._input.id)
        return super().available and isinstance(value, (int, float)) and not isinstance(
            value, bool
        )

    @property
    def native_value(self) -> int | float | None:
        """Return the latest reading supplied by the controller."""
        value = self.coordinator.data.get(self._input.id)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value
        return None


class IHCFunctionBlockOutputSensor(CoordinatorEntity, SensorEntity):
    """Read-only numeric function-block output."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        resource: IHCFunctionBlockResource,
    ) -> None:
        """Initialize a generic sensor using only resource datatype semantics."""
        super().__init__(runtime.output_coordinator)
        self._resource = resource
        self._attr_unique_id = f"ihc_output_{resource.id}"
        self._attr_name = resource.name
        self._attr_entity_registry_visible_default = (
            not function_block_resource_hidden_by_default(resource)
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_functionblock_{element_id}")}
        )
        if resource.resource_type == "resource_temperature":
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
        elif resource.resource_type == "resource_humidity_level":
            self._attr_device_class = SensorDeviceClass.HUMIDITY
            self._attr_native_unit_of_measurement = PERCENTAGE
        elif resource.resource_type == "resource_light":
            self._attr_device_class = SensorDeviceClass.ILLUMINANCE
            self._attr_native_unit_of_measurement = LIGHT_LUX

    @property
    def suggested_object_id(self) -> str:
        """Use the stable resource ID for the Home Assistant entity ID."""
        return f"ihc_output_{self._resource.id}"

    @property
    def available(self) -> bool:
        """Return whether the latest resource state is numeric."""
        value = self.coordinator.data.get(self._resource.id)
        return super().available and isinstance(value, (int, float)) and not isinstance(
            value, bool
        )

    @property
    def native_value(self) -> int | float | None:
        """Return the latest output value."""
        value = self.coordinator.data.get(self._resource.id)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value
        return None
