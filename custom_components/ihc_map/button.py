"""Momentary controls for function-block keypress inputs."""

from __future__ import annotations

import asyncio

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import IHCMapRuntimeData
from .const import DOMAIN
from .controller import IHCFunctionBlockResource


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up momentary controls for inputs linked to switch keypresses."""
    runtime: IHCMapRuntimeData = entry.runtime_data
    async_add_entities(
        IHCFunctionBlockKeypressButton(runtime, element.id, resource)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "inputs" and resource.keypress_linked
    )


class IHCFunctionBlockKeypressButton(ButtonEntity):
    """Send a short Boolean pulse to a keypress-driven function input."""

    _attr_has_entity_name = True

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        resource: IHCFunctionBlockResource,
    ) -> None:
        """Initialize a button tied to the function-block input resource."""
        self._runtime = runtime
        self._resource = resource
        self._attr_unique_id = f"ihc_input_{resource.id}"
        self._attr_name = resource.name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_functionblock_{element_id}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Keep the entity ID tied to its IHC resource ID."""
        return f"ihc_input_{self._resource.id}"

    async def async_press(self) -> None:
        """Send a 100 ms true/false pulse to the controller input."""
        success = await self.hass.async_add_executor_job(
            self._runtime.controller.set_runtime_value_bool,
            self._resource.id,
            True,
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to press IHC function-block input {self._resource.id}"
            )
        try:
            await asyncio.sleep(0.1)
        finally:
            success = await self.hass.async_add_executor_job(
                self._runtime.controller.set_runtime_value_bool,
                self._resource.id,
                False,
            )
            if not success:
                raise HomeAssistantError(
                    f"Unable to release IHC function-block input {self._resource.id}"
                )
