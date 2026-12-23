"""Alarm siren entities for IHC sounder products."""

from __future__ import annotations

from typing import Any

from homeassistant.components.siren import SirenEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import IHCMapRuntimeData
from .const import DOMAIN, SIREN_PRODUCT_IDS
from .controller import IHCOutput
from .coordinator import publish_runtime_value


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up product outputs for IHC alarm sounders."""
    runtime: IHCMapRuntimeData = entry.runtime_data
    async_add_entities(
        IHCProductSiren(
            runtime,
            element.id,
            output,
            main_entity=len(element.outputs) == 1,
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "product"
        and (element.product_identifier or "").lower() in SIREN_PRODUCT_IDS
        for output in element.outputs
        if output.resource_type in {"dataline_output", "airlink_relay"}
    )


class IHCProductSiren(CoordinatorEntity, SirenEntity):
    """An IHC indoor or outdoor alarm sounder."""

    _attr_has_entity_name = True

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        output: IHCOutput,
        *,
        main_entity: bool,
    ) -> None:
        """Initialize an alarm siren entity."""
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
        """Return whether the sounder output is active."""
        return bool(self.coordinator.data.get(self._output.id, False))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Activate the alarm sounder output."""
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_bool, self._output.id, True
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to activate IHC siren {self._output.id}"
            )
        publish_runtime_value(self.coordinator, self._output.id, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Deactivate the alarm sounder output."""
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_bool, self._output.id, False
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to deactivate IHC siren {self._output.id}"
            )
        publish_runtime_value(self.coordinator, self._output.id, False)
