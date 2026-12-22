"""Momentary controls for IHC product and function-block inputs."""

from __future__ import annotations

import asyncio

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import IHCMapRuntimeData
from .const import BUTTON_PRODUCT_IDS, DOMAIN
from .visibility import function_block_input_is_pulse


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up momentary controls for physical and function-block keypresses."""
    runtime: IHCMapRuntimeData = entry.runtime_data
    async_add_entities(
        IHCKeypressButton(
            runtime,
            element.id,
            element.kind,
            input_resource.id,
            input_resource.name,
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "product"
        and (element.product_identifier or "").lower() in BUTTON_PRODUCT_IDS
        for input_resource in element.inputs
    )
    async_add_entities(
        IHCKeypressButton(
            runtime,
            element.id,
            element.kind,
            resource.id,
            resource.name,
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "inputs"
        and function_block_input_is_pulse(resource, runtime.function_block_roles)
    )


class IHCKeypressButton(ButtonEntity):
    """Send a short Boolean pulse to a product or function-block input."""

    _attr_has_entity_name = True
    _attr_entity_registry_visible_default = True

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        element_kind: str,
        resource_id: int,
        resource_name: str,
    ) -> None:
        """Initialize a button tied to one IHC input resource."""
        self._runtime = runtime
        self._resource_id = resource_id
        self._attr_unique_id = f"ihc_input_{resource_id}"
        self._attr_name = resource_name
        device_kind = (
            "functionblock" if element_kind == "function_block" else "product"
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_{device_kind}_{element_id}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Keep the button entity ID tied to the IHC resource ID."""
        return f"ihc_input_{self._resource_id}"

    async def async_press(self) -> None:
        """Send a 100 ms true/false pulse to the controller input."""
        success = await self.hass.async_add_executor_job(
            self._runtime.controller.set_runtime_value_bool,
            self._resource_id,
            True,
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to press IHC input resource {self._resource_id}"
            )
        try:
            await asyncio.sleep(0.1)
        finally:
            success = await self.hass.async_add_executor_job(
                self._runtime.controller.set_runtime_value_bool,
                self._resource_id,
                False,
            )
            if not success:
                raise HomeAssistantError(
                    f"Unable to release IHC input resource {self._resource_id}"
                )
