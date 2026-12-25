"""Writable numeric inputs from IHC function blocks."""

from __future__ import annotations

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntity,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    LIGHT_LUX,
    PERCENTAGE,
    UnitOfTime,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.const import EntityCategory
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import IHCMapRuntimeData
from .const import DOMAIN
from .controller import IHCFunctionBlockResource, IHCFunctionBlockSetting
from .coordinator import IHCResourceCoordinatorEntity, publish_runtime_value
from .fb_settings import (
    DURATION_TYPES,
    INTEGER_TYPES as SETTING_INTEGER_TYPES,
    NUMERIC_TYPES as SETTING_NUMERIC_TYPES,
    write_function_block_setting,
)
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
    async_add_entities(
        IHCFunctionBlockSettingNumber(runtime, element.id, setting)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for setting in element.function_block_settings
        if setting.resource_type in SETTING_NUMERIC_TYPES
    )


class IHCFunctionBlockInputNumber(IHCResourceCoordinatorEntity, NumberEntity):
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
        self._track_coordinator_resource(resource.id)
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
        success = await self._runtime.async_controller_write(
            setter, self._resource.id, value_to_set
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to set IHC function-block input {self._resource.id}"
            )
        publish_runtime_value(self.coordinator, self._resource.id, value_to_set)


class IHCFunctionBlockSettingNumber(IHCResourceCoordinatorEntity, NumberEntity):
    """Writable scalar function-block configuration setting."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        setting: IHCFunctionBlockSetting,
    ) -> None:
        """Initialize a typed number control for one IHC setting."""
        super().__init__(runtime.settings_coordinator)
        self._runtime = runtime
        self._setting = setting
        self._track_coordinator_resource(setting.id)
        self._attr_unique_id = f"ihc_setting_{setting.id}"
        self._attr_name = setting.name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_functionblock_{element_id}")}
        )
        resource_type = setting.resource_type
        if resource_type in SETTING_INTEGER_TYPES:
            self._attr_native_min_value = -2_147_483_648
            self._attr_native_max_value = 2_147_483_647
            self._attr_native_step = 1
        elif resource_type == "resource_light_level":
            self._attr_native_min_value = 0
            self._attr_native_max_value = 100
            self._attr_native_step = 1
            self._attr_native_unit_of_measurement = PERCENTAGE
        elif resource_type == "resource_humidity_level":
            self._attr_native_min_value = 0
            self._attr_native_max_value = 100
            self._attr_native_step = 0.1
            self._attr_native_unit_of_measurement = PERCENTAGE
            self._attr_device_class = NumberDeviceClass.HUMIDITY
        elif resource_type in DURATION_TYPES:
            self._attr_native_min_value = 0
            self._attr_native_max_value = 4_294_967.295
            self._attr_native_step = 0.001
            self._attr_native_unit_of_measurement = UnitOfTime.SECONDS
            self._attr_device_class = NumberDeviceClass.DURATION
        else:
            self._attr_native_min_value = -1_000_000
            self._attr_native_max_value = 1_000_000
            self._attr_native_step = 0.1
            if resource_type == "resource_temperature":
                self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
                self._attr_device_class = NumberDeviceClass.TEMPERATURE
            elif resource_type == "resource_light":
                self._attr_native_unit_of_measurement = LIGHT_LUX
            elif resource_type in {"W", "kW"}:
                self._attr_native_unit_of_measurement = resource_type
                self._attr_device_class = NumberDeviceClass.POWER
            elif resource_type in {"Wh", "kWh"}:
                self._attr_native_unit_of_measurement = resource_type
                self._attr_device_class = NumberDeviceClass.ENERGY

    @property
    def suggested_object_id(self) -> str:
        """Use the stable resource ID for the setting entity ID."""
        return f"ihc_setting_{self._setting.id}"

    @property
    def available(self) -> bool:
        """Report availability when the controller returned a numeric setting."""
        value = self.coordinator.data.get(self._setting.id)
        return (
            super().available
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
        )

    @property
    def native_value(self) -> float | None:
        """Return the live configured value."""
        value = self.coordinator.data.get(self._setting.id)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        return None

    async def async_set_native_value(self, value: float) -> None:
        """Apply the new configuration value immediately on the controller."""
        success = await self._runtime.async_controller_write(
            write_function_block_setting,
            self._runtime.controller,
            self._setting,
            value,
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to set IHC function-block setting {self._setting.id}"
            )
        await self._runtime.async_refresh_setting(self._setting.id)
