"""Boolean output entities for IHC products."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.switch import SwitchDeviceClass, SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import IHCMapRuntimeData
from .const import (
    DOMAIN,
    FAN_PRODUCT_IDS,
    OUTLET_PRODUCT_IDS,
    SIREN_PRODUCT_IDS,
    VALVE_PRODUCT_IDS,
)
from .controller import IHCFunctionBlockResource, IHCFunctionBlockSetting, IHCOutput
from .coordinator import IHCResourceCoordinatorEntity, publish_runtime_value
from .fb_settings import BOOLEAN_TYPES, write_function_block_setting
from .visibility import (
    function_block_input_is_pulse,
    function_block_resource_role,
    function_block_resource_hidden_by_default,
)

_LOGGER = logging.getLogger(__name__)


def _log_switch_command(entity_id: str, action: str, resource_id: int) -> None:
    """Log when Home Assistant delivers a switch command to the integration."""
    _LOGGER.debug(
        "HA switch command received: %s for %s (IHC resource %s)",
        action,
        entity_id,
        resource_id,
    )


BOOLEAN_OUTPUT_TYPES = {
    "dataline_output",
    "airlink_relay",
    "light_indication",
}
FUNCTION_BLOCK_BOOLEAN_TYPES = {
    "resource_input",
    "resource_output",
    "resource_flag",
    "resource_holiday",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up product Boolean output switches."""
    runtime: IHCMapRuntimeData = entry.runtime_data
    async_add_entities(
        IHCProductOutputSwitch(
            runtime,
            element.id,
            output,
            main_entity=len(element.outputs) == 1,
            is_outlet=(element.product_identifier or "").lower()
            in OUTLET_PRODUCT_IDS,
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "product"
        and (element.product_identifier or "").lower() not in SIREN_PRODUCT_IDS
        and (element.product_identifier or "").lower() not in VALVE_PRODUCT_IDS
        and (element.product_identifier or "").lower() not in FAN_PRODUCT_IDS
        for output in element.outputs
        if output.resource_type in BOOLEAN_OUTPUT_TYPES
        and not runtime.product_output_is_light(element, output)
    )
    async_add_entities(
        IHCFunctionBlockInputSwitch(runtime, element.id, resource)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "inputs"
        and resource.resource_type in FUNCTION_BLOCK_BOOLEAN_TYPES
        and not function_block_input_is_pulse(resource, runtime.function_block_roles)
    )
    async_add_entities(
        IHCFunctionBlockOutputSwitch(runtime, element.id, resource)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "outputs"
        and resource.resource_type in FUNCTION_BLOCK_BOOLEAN_TYPES
        and function_block_resource_role(resource, runtime.function_block_roles)
        != "pulse"
        and not runtime.function_block_output_is_light(resource)
    )
    async_add_entities(
        IHCFunctionBlockSettingSwitch(runtime, element.id, setting)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for setting in element.function_block_settings
        if setting.resource_type in BOOLEAN_TYPES
    )


class IHCProductOutputSwitch(
    IHCResourceCoordinatorEntity, SwitchEntity
):
    """A Boolean IHC product output."""

    _attr_has_entity_name = True

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        output: IHCOutput,
        *,
        main_entity: bool,
        is_outlet: bool,
    ) -> None:
        """Initialize an output switch."""
        super().__init__(runtime.output_coordinator)
        self._runtime = runtime
        self._output = output
        self._track_coordinator_resource(output.id)
        self._attr_unique_id = f"ihc_output_{output.id}"
        if is_outlet:
            self._attr_device_class = SwitchDeviceClass.OUTLET
        if not main_entity:
            self._attr_name = output.name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_product_{element_id}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Use the stable resource ID for the Home Assistant entity ID."""
        return f"ihc_output_{self._output.id}"

    @property
    def available(self) -> bool:
        """Return whether the output was read successfully."""
        return super().available and self._output.id in self.coordinator.data

    @property
    def is_on(self) -> bool:
        """Return the output's current Boolean value."""
        return bool(self.coordinator.data.get(self._output.id, False))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the IHC output on."""
        _log_switch_command(self.entity_id, "turn_on", self._output.id)
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_bool, self._output.id, True
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to turn on IHC output {self._output.id}"
            )
        publish_runtime_value(self.coordinator, self._output.id, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the IHC output off."""
        _log_switch_command(self.entity_id, "turn_off", self._output.id)
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_bool, self._output.id, False
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to turn off IHC output {self._output.id}"
            )
        publish_runtime_value(self.coordinator, self._output.id, False)



class IHCFunctionBlockOutputSwitch(IHCResourceCoordinatorEntity, SwitchEntity):
    """Writable Boolean State output of a function block."""

    _attr_has_entity_name = True
    _attr_device_class = SwitchDeviceClass.SWITCH

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        resource: IHCFunctionBlockResource,
    ) -> None:
        """Initialize a Boolean State output control."""
        super().__init__(runtime.output_coordinator)
        self._runtime = runtime
        self._resource = resource
        self._track_coordinator_resource(resource.id)
        self._attr_unique_id = f"ihc_output_{resource.id}"
        self._attr_name = resource.name
        self._attr_entity_registry_visible_default = (
            not function_block_resource_hidden_by_default(resource)
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_functionblock_{element_id}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Use the stable resource ID for the Home Assistant entity ID."""
        return f"ihc_output_{self._resource.id}"

    @property
    def available(self) -> bool:
        """Return whether the controller supplied a Boolean state."""
        value = self.coordinator.data.get(self._resource.id)
        return super().available and isinstance(value, (bool, int)) and value in (0, 1)

    @property
    def is_on(self) -> bool:
        """Return the latest output value."""
        return bool(self.coordinator.data.get(self._resource.id, False))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Set the output to true."""
        _log_switch_command(self.entity_id, "turn_on", self._resource.id)
        await self._set_value(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Set the output to false."""
        _log_switch_command(self.entity_id, "turn_off", self._resource.id)
        await self._set_value(False)

    async def _set_value(self, value: bool) -> None:
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_bool,
            self._resource.id,
            value,
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to set IHC function-block output {self._resource.id}"
            )
        publish_runtime_value(self.coordinator, self._resource.id, value)


class IHCFunctionBlockInputSwitch(IHCResourceCoordinatorEntity, SwitchEntity):
    """Writable Boolean function-block input."""

    _attr_has_entity_name = True
    _attr_device_class = SwitchDeviceClass.SWITCH

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        resource: IHCFunctionBlockResource,
    ) -> None:
        """Initialize a generic function-block switch input."""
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

    @property
    def suggested_object_id(self) -> str:
        """Use the stable resource ID for the Home Assistant entity ID."""
        return f"ihc_input_{self._resource.id}"

    @property
    def available(self) -> bool:
        """Return whether the controller supplied a Boolean state."""
        value = self.coordinator.data.get(self._resource.id)
        return super().available and isinstance(value, (bool, int)) and value in (0, 1)

    @property
    def is_on(self) -> bool:
        """Return the latest input value."""
        return bool(self.coordinator.data.get(self._resource.id, False))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Set the input resource to true."""
        _log_switch_command(self.entity_id, "turn_on", self._resource.id)
        await self._set_value(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Set the input resource to false."""
        _log_switch_command(self.entity_id, "turn_off", self._resource.id)
        await self._set_value(False)

    async def _set_value(self, value: bool) -> None:
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_bool,
            self._resource.id,
            value,
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to set IHC function-block input {self._resource.id}"
            )
        publish_runtime_value(self.coordinator, self._resource.id, value)



class IHCFunctionBlockSettingSwitch(IHCResourceCoordinatorEntity, SwitchEntity):
    """Writable Boolean function-block configuration setting."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_device_class = SwitchDeviceClass.SWITCH

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        setting: IHCFunctionBlockSetting,
    ) -> None:
        """Initialize a Boolean setting in the controller configuration channel."""
        super().__init__(runtime.settings_coordinator)
        self._runtime = runtime
        self._setting = setting
        self._track_coordinator_resource(setting.id)
        self._attr_unique_id = f"ihc_setting_{setting.id}"
        self._attr_name = setting.name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_functionblock_{element_id}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Use the stable resource ID for the setting entity ID."""
        return f"ihc_setting_{self._setting.id}"

    @property
    def available(self) -> bool:
        """Report availability when the controller returned a Boolean setting."""
        return super().available and isinstance(
            self.coordinator.data.get(self._setting.id), bool
        )

    @property
    def is_on(self) -> bool:
        """Return the current configured value."""
        return bool(self.coordinator.data.get(self._setting.id, False))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Apply the configured value immediately through IHC's setting channel."""
        _log_switch_command(self.entity_id, "turn_off", self._setting.id)
        _log_switch_command(self.entity_id, "turn_on", self._setting.id)
        await self._set_value(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Apply the configured value immediately through IHC's setting channel."""
        await self._set_value(False)

    async def _set_value(self, value: bool) -> None:
        success = await self._runtime.async_controller_write(
            write_function_block_setting, self._runtime.controller, self._setting, value
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to set IHC function-block setting {self._setting.id}"
            )
        await self._runtime.async_refresh_setting(self._setting.id)
