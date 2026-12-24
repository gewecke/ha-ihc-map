"""Light level output entities for IHC products."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import IHCMapRuntimeData
from .const import DOMAIN
from .controller import IHCFunctionBlockResource, IHCOutput
from .coordinator import IHCResourceCoordinatorEntity, publish_runtime_value
from .visibility import function_block_resource_hidden_by_default


_LOGGER = logging.getLogger(__name__)


def _log_light_command(entity_id: str, action: str, resource_id: int) -> None:
    """Log when Home Assistant delivers a light command to the integration."""
    _LOGGER.debug(
        "HA light command received: %s for %s (IHC resource %s)",
        action,
        entity_id,
        resource_id,
    )


def ihc_level_to_brightness(level: int | float) -> int:
    """Convert IHC's integer 0–100 level to HA brightness with half-up rounding."""
    bounded_level = max(0, min(100, round(level)))
    return (bounded_level * 255 + 50) // 100


def _brightness_to_ihc_level(brightness: int) -> int:
    """Convert HA brightness to the nearest IHC integer percentage."""
    bounded_brightness = max(0, min(255, brightness))
    return (bounded_brightness * 100 + 127) // 255


def _current_ihc_level(
    values: Mapping[int, bool | int | float], resource_id: int
) -> int | None:
    """Read the raw controller percentage without a display-scale round trip."""
    value = values.get(resource_id)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0, min(100, round(value)))
    return None


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up product outputs that represent lights."""
    runtime: IHCMapRuntimeData = entry.runtime_data
    async_add_entities(
        light_entity(
            runtime,
            element.id,
            output,
            main_entity=sum(
                runtime.product_output_is_light(element, candidate)
                and candidate.resource_type
                in {"dataline_output", "airlink_relay", "airlink_dimming"}
                for candidate in element.outputs
            )
            == 1,
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "product"
        for output in element.outputs
        if runtime.product_output_is_light(element, output)
        and output.resource_type
        in {"dataline_output", "airlink_relay", "airlink_dimming"}
    )
    async_add_entities(
        IHCFunctionBlockDimmingLight(
            runtime,
            element.id,
            resource,
            main_entity=(
                resource.id in runtime.function_block_light_outputs
                and runtime.function_block_output_is_light(resource)
            )
            or (
                not any(
                    candidate.id in runtime.function_block_light_outputs
                    and runtime.function_block_output_is_light(candidate)
                    for candidate in element.function_block_resources
                )
                and sum(
                    candidate.direction == "outputs"
                    and candidate.resource_type == "resource_light_level"
                    for candidate in element.function_block_resources
                )
                == 1
            ),
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "outputs"
        and resource.resource_type == "resource_light_level"
    )
    async_add_entities(
        IHCFunctionBlockBinaryLight(
            runtime,
            element.id,
            resource,
            main_entity=resource.id in runtime.function_block_light_outputs,
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "outputs"
        and resource.resource_type in {"resource_output", "resource_flag"}
        and runtime.function_block_output_is_light(resource)
    )


def light_entity(
    runtime: IHCMapRuntimeData,
    element_id: int,
    output: IHCOutput,
    *,
    main_entity: bool,
) -> LightEntity:
    """Create the correct light entity for a product output."""
    if output.resource_type != "airlink_dimming":
        return IHCProductBinaryLight(
            runtime, element_id, output, main_entity=main_entity
        )
    return IHCProductDimmingLight(runtime, element_id, output, main_entity=main_entity)



class IHCProductDimmingLight(IHCResourceCoordinatorEntity, LightEntity, RestoreEntity):
    """An IHC product output with a 0–100 light level."""

    _attr_has_entity_name = True
    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        output: IHCOutput,
        *,
        main_entity: bool,
    ) -> None:
        """Initialize a dimming light."""
        super().__init__(runtime.output_coordinator)
        self._runtime = runtime
        self._output = output
        self._track_coordinator_resource(output.id)
        self._last_non_zero_brightness: int | None = None
        self._attr_unique_id = f"ihc_output_{output.id}"
        if not main_entity:
            self._attr_name = output.name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_product_{element_id}")}
        )

    async def async_added_to_hass(self) -> None:
        """Restore the most recent non-zero brightness after a restart."""
        await super().async_added_to_hass()
        if (last_state := await self.async_get_last_state()) is None:
            return
        brightness = last_state.attributes.get("brightness")
        if (
            isinstance(brightness, int)
            and not isinstance(brightness, bool)
            and brightness > 0
        ):
            self._last_non_zero_brightness = min(255, brightness)

    @property
    def suggested_object_id(self) -> str:
        """Use the stable resource ID for the Home Assistant entity ID."""
        return f"ihc_output_{self._output.id}"

    @property
    def available(self) -> bool:
        """Return whether the output was read successfully."""
        return super().available and self._output.id in self.coordinator.data

    @property
    def brightness(self) -> int:
        """Return the live level, or the last non-zero level while switched off."""
        level = _current_ihc_level(self.coordinator.data, self._output.id)
        if level is None or level == 0:
            return self._last_non_zero_brightness or 0
        self._last_non_zero_brightness = ihc_level_to_brightness(level)
        return self._last_non_zero_brightness

    @property
    def is_on(self) -> bool:
        """Return whether the controller's current light level is above zero."""
        level = _current_ihc_level(self.coordinator.data, self._output.id)
        return level is not None and level > 0

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Set requested brightness or restore the last non-zero brightness."""
        _log_light_command(self.entity_id, "turn_on", self._output.id)
        requested_brightness = kwargs.get("brightness")
        if requested_brightness is not None:
            value = _brightness_to_ihc_level(requested_brightness)
        else:
            current_level = _current_ihc_level(
                self.coordinator.data, self._output.id
            )
            if current_level is not None and current_level > 0:
                value = current_level
            elif self._last_non_zero_brightness is not None:
                value = _brightness_to_ihc_level(self._last_non_zero_brightness)
            else:
                value = 100
        if value > 0:
            self._last_non_zero_brightness = ihc_level_to_brightness(value)
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_int, self._output.id, value
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to set IHC light level {self._output.id}"
            )
        publish_runtime_value(self.coordinator, self._output.id, value)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Set the output to zero while retaining its current brightness."""
        _log_light_command(self.entity_id, "turn_off", self._output.id)
        current_level = _current_ihc_level(self.coordinator.data, self._output.id)
        if current_level is not None and current_level > 0:
            self._last_non_zero_brightness = ihc_level_to_brightness(current_level)
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_int, self._output.id, 0
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to turn off IHC light level {self._output.id}"
            )
        publish_runtime_value(self.coordinator, self._output.id, 0)


class IHCFunctionBlockDimmingLight(IHCResourceCoordinatorEntity, LightEntity, RestoreEntity):
    """A function-block light-level output exposed as a dimmable light."""

    _attr_has_entity_name = True
    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        resource: IHCFunctionBlockResource,
        *,
        main_entity: bool,
    ) -> None:
        """Initialize a dimmable light from its light-level output."""
        super().__init__(runtime.output_coordinator)
        self._runtime = runtime
        self._resource = resource
        self._track_coordinator_resource(resource.id)
        self._last_non_zero_brightness: int | None = None
        self._attr_unique_id = f"ihc_output_{resource.id}"
        if not main_entity:
            self._attr_name = resource.name
        self._attr_entity_registry_visible_default = (
            not function_block_resource_hidden_by_default(resource)
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_functionblock_{element_id}")}
        )

    async def async_added_to_hass(self) -> None:
        """Restore the most recent non-zero brightness after a restart."""
        await super().async_added_to_hass()
        if (last_state := await self.async_get_last_state()) is None:
            return
        brightness = last_state.attributes.get("brightness")
        if (
            isinstance(brightness, int)
            and not isinstance(brightness, bool)
            and brightness > 0
        ):
            self._last_non_zero_brightness = min(255, brightness)

    @property
    def suggested_object_id(self) -> str:
        """Keep the entity ID tied to its IHC output resource ID."""
        return f"ihc_output_{self._resource.id}"

    @property
    def available(self) -> bool:
        """Return whether the controller supplied a numeric light level."""
        value = self.coordinator.data.get(self._resource.id)
        return (
            super().available
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
        )

    @property
    def brightness(self) -> int:
        """Return the live level, or the last non-zero level while switched off."""
        level = _current_ihc_level(self.coordinator.data, self._resource.id)
        if level is None or level == 0:
            return self._last_non_zero_brightness or 0
        self._last_non_zero_brightness = ihc_level_to_brightness(level)
        return self._last_non_zero_brightness

    @property
    def is_on(self) -> bool:
        """Return whether the controller's current light level is above zero."""
        level = _current_ihc_level(self.coordinator.data, self._resource.id)
        return level is not None and level > 0

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Set requested brightness or restore the last non-zero brightness."""
        _log_light_command(self.entity_id, "turn_on", self._resource.id)
        requested_brightness = kwargs.get("brightness")
        if requested_brightness is not None:
            value = _brightness_to_ihc_level(requested_brightness)
        else:
            current_level = _current_ihc_level(
                self.coordinator.data, self._resource.id
            )
            if current_level is not None and current_level > 0:
                value = current_level
            elif self._last_non_zero_brightness is not None:
                value = _brightness_to_ihc_level(self._last_non_zero_brightness)
            else:
                value = 100
        if value > 0:
            self._last_non_zero_brightness = ihc_level_to_brightness(value)
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_int,
            self._resource.id,
            value,
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to set IHC function-block light level {self._resource.id}"
            )
        publish_runtime_value(self.coordinator, self._resource.id, value)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Set the light level to zero while retaining its current brightness."""
        _log_light_command(self.entity_id, "turn_off", self._resource.id)
        current_level = _current_ihc_level(self.coordinator.data, self._resource.id)
        if current_level is not None and current_level > 0:
            self._last_non_zero_brightness = ihc_level_to_brightness(current_level)
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_int,
            self._resource.id,
            0,
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to turn off IHC function-block light {self._resource.id}"
            )
        publish_runtime_value(self.coordinator, self._resource.id, 0)


class IHCFunctionBlockBinaryLight(IHCResourceCoordinatorEntity, LightEntity):
    """A Boolean State output selected by HCS as a light."""

    _attr_has_entity_name = True
    _attr_color_mode = ColorMode.ONOFF
    _attr_supported_color_modes = {ColorMode.ONOFF}

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        resource: IHCFunctionBlockResource,
        *,
        main_entity: bool,
    ) -> None:
        """Initialize an on/off light from a function-block output."""
        super().__init__(runtime.output_coordinator)
        self._runtime = runtime
        self._resource = resource
        self._track_coordinator_resource(resource.id)
        self._attr_unique_id = f"ihc_output_{resource.id}"
        if not main_entity:
            self._attr_name = resource.name
        self._attr_entity_registry_visible_default = (
            not function_block_resource_hidden_by_default(resource)
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_functionblock_{element_id}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Keep the Home Assistant entity ID tied to the IHC resource ID."""
        return f"ihc_output_{self._resource.id}"

    @property
    def available(self) -> bool:
        """Return whether the controller supplied a Boolean state."""
        value = self.coordinator.data.get(self._resource.id)
        return (
            super().available
            and isinstance(value, (bool, int))
            and value in (0, 1)
        )

    @property
    def is_on(self) -> bool:
        """Return the latest output value."""
        return bool(self.coordinator.data.get(self._resource.id, False))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Set the output to true."""
        _log_light_command(self.entity_id, "turn_on", self._resource.id)
        await self._set_value(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Set the output to false."""
        _log_light_command(self.entity_id, "turn_off", self._resource.id)
        await self._set_value(False)

    async def _set_value(self, value: bool) -> None:
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_bool,
            self._resource.id,
            value,
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to set IHC function-block light output {self._resource.id}"
            )
        publish_runtime_value(self.coordinator, self._resource.id, value)


class IHCProductBinaryLight(IHCResourceCoordinatorEntity, LightEntity):
    """A Boolean output on a product classified as a light."""

    _attr_has_entity_name = True
    _attr_color_mode = ColorMode.ONOFF
    _attr_supported_color_modes = {ColorMode.ONOFF}

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        output: IHCOutput,
        *,
        main_entity: bool,
    ) -> None:
        """Initialize an on/off light entity."""
        super().__init__(runtime.output_coordinator)
        self._runtime = runtime
        self._output = output
        self._track_coordinator_resource(output.id)
        self._attr_unique_id = f"ihc_output_{output.id}"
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
        """Turn on the light output."""
        _log_light_command(self.entity_id, "turn_on", self._output.id)
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_bool, self._output.id, True
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to turn on IHC light output {self._output.id}"
            )
        publish_runtime_value(self.coordinator, self._output.id, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off the light output."""
        _log_light_command(self.entity_id, "turn_off", self._output.id)
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_bool, self._output.id, False
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to turn off IHC light output {self._output.id}"
            )
        publish_runtime_value(self.coordinator, self._output.id, False)
