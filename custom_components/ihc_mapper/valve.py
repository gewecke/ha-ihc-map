"""Solenoid valve entities for IHC products."""

from __future__ import annotations

from homeassistant.components.valve import ValveEntity, ValveEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import IHCMapRuntimeData
from .const import DOMAIN, VALVE_PRODUCT_IDS
from .controller import IHCOutput
from .coordinator import publish_runtime_value

NORMALLY_CLOSED_PRODUCT_IDS = frozenset({"_0x2205", "_0x2211"})


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up on/off entities for IHC solenoid valve products."""
    runtime: IHCMapRuntimeData = entry.runtime_data
    async_add_entities(
        IHCProductValve(
            runtime, element.id, element.product_identifier or "", output,
            main_entity=len(element.outputs) == 1,
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "product"
        and (element.product_identifier or "").lower() in VALVE_PRODUCT_IDS
        for output in element.outputs
        if output.resource_type in {"dataline_output", "airlink_relay"}
    )


class IHCProductValve(CoordinatorEntity, ValveEntity):
    """An IHC normally-open or normally-closed solenoid valve."""

    _attr_has_entity_name = True
    _attr_reports_position = False
    _attr_supported_features = ValveEntityFeature.OPEN | ValveEntityFeature.CLOSE

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        product_identifier: str,
        output: IHCOutput,
        *,
        main_entity: bool,
    ) -> None:
        """Initialize an on/off valve entity."""
        super().__init__(runtime.output_coordinator)
        self._runtime = runtime
        self._product_identifier = product_identifier.lower()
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
    def is_closed(self) -> bool:
        """Return the valve state using its product's normal position."""
        output_is_on = bool(self.coordinator.data.get(self._output.id, False))
        return (
            output_is_on
            if self._product_identifier not in NORMALLY_CLOSED_PRODUCT_IDS
            else not output_is_on
        )

    async def async_open_valve(self) -> None:
        """Open the valve."""
        value = self._product_identifier in NORMALLY_CLOSED_PRODUCT_IDS
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_bool, self._output.id, value
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to open IHC valve {self._output.id}"
            )
        publish_runtime_value(self.coordinator, self._output.id, value)

    async def async_close_valve(self) -> None:
        """Close the valve."""
        value = self._product_identifier not in NORMALLY_CLOSED_PRODUCT_IDS
        success = await self._runtime.async_controller_write(
            self._runtime.controller.set_runtime_value_bool, self._output.id, value
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to close IHC valve {self._output.id}"
            )
        publish_runtime_value(self.coordinator, self._output.id, value)
