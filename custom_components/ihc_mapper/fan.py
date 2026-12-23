"""Fan entities for IHC fan products."""

from __future__ import annotations

from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import IHCMapRuntimeData
from .const import DOMAIN, FAN_PRODUCT_IDS
from .controller import IHCOutput
from .coordinator import publish_runtime_value


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up on/off entities for IHC fan products."""
    runtime: IHCMapRuntimeData = entry.runtime_data
    async_add_entities(
        IHCProductFan(
            runtime,
            element.id,
            output,
            main_entity=len(element.outputs) == 1,
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "product"
        and (element.product_identifier or "").lower() in FAN_PRODUCT_IDS
        for output in element.outputs
        if output.resource_type in {"dataline_output", "airlink_relay"}
    )


class IHCProductFan(CoordinatorEntity, FanEntity):
    """An IHC fan with on/off control."""

    _attr_has_entity_name = True
    _attr_supported_features = FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        output: IHCOutput,
        *,
        main_entity: bool,
    ) -> None:
        """Initialize an on/off fan entity."""
        super().__init__(runtime.output_coordinator)
        self._runtime = runtime
        self._output = output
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
        """Return whether the fan output is active."""
        return bool(self.coordinator.data.get(self._output.id, False))

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Turn on the fan."""
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_bool, self._output.id, True
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to turn on IHC fan {self._output.id}"
            )
        publish_runtime_value(self.coordinator, self._output.id, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off the fan."""
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_bool, self._output.id, False
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to turn off IHC fan {self._output.id}"
            )
        publish_runtime_value(self.coordinator, self._output.id, False)
