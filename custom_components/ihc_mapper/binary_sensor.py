"""Binary sensors from discrete IHC product inputs."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import IHCMapRuntimeData
from .const import BINARY_SENSOR_PRODUCT_IDS, DOMAIN
from .controller import (
    IHCElement,
    IHCFunctionBlockResource,
    IHCInput,
    IHCWirelessStatus,
)
from .visibility import (
    function_block_resource_hidden_by_default,
    function_block_resource_role,
)


@dataclass(frozen=True, slots=True)
class BinaryInputDescription:
    """Home Assistant meaning and polarity for one product input."""

    device_class: BinarySensorDeviceClass | None = None
    inverted: bool = False


# Entries are ordered by project resource order within each resource type.
# Inverted entries are normally closed contacts whose IHC input is on while
# healthy and off when the alarm/open condition is active.
PRODUCT_BINARY_INPUTS: dict[
    str, dict[str, tuple[BinaryInputDescription, ...]]
] = {
    "_0x21000004": {
        "dataline_input": (
            BinaryInputDescription(BinarySensorDeviceClass.MOTION),
            BinaryInputDescription(),
            BinaryInputDescription(BinarySensorDeviceClass.PROBLEM),
        )
    },
    "_0x2109": {
        "dataline_input": (
            BinaryInputDescription(BinarySensorDeviceClass.OPENING, inverted=True),
        )
    },
    "_0x210a": {
        "dataline_input": (
            BinaryInputDescription(BinarySensorDeviceClass.SMOKE, inverted=True),
        )
    },
    "_0x210b": {
        "dataline_input": (
            BinaryInputDescription(BinarySensorDeviceClass.GAS, inverted=True),
            BinaryInputDescription(BinarySensorDeviceClass.GAS),
        )
    },
    "_0x210c": {
        "dataline_input": (
            BinaryInputDescription(BinarySensorDeviceClass.MOISTURE, inverted=True),
        )
    },
    "_0x210e": {
        "dataline_input": (BinaryInputDescription(BinarySensorDeviceClass.MOTION),)
    },
    "_0x210f": {
        "dataline_input": (
            BinaryInputDescription(BinarySensorDeviceClass.PROBLEM, inverted=True),
        )
    },
    "_0x210g": {
        "dataline_input": (
            BinaryInputDescription(BinarySensorDeviceClass.MOTION),
            BinaryInputDescription(),
        )
    },
    "_0x2110": {"dataline_input": (BinaryInputDescription(),)},
    "_0x2111": {"dataline_input": (BinaryInputDescription(),) * 3},
    "_0x2112": {
        "dataline_input": (
            BinaryInputDescription(BinarySensorDeviceClass.TAMPER, inverted=True),
        )
    },
    "_0x2114": {
        "dataline_input": (
            BinaryInputDescription(),
            BinaryInputDescription(BinarySensorDeviceClass.LIGHT),
        )
    },
    "_0x2115": {
        "dataline_input": (
            BinaryInputDescription(BinarySensorDeviceClass.POWER),
            BinaryInputDescription(BinarySensorDeviceClass.POWER),
        )
    },
    "_0x4106": {"airlink_input": (BinaryInputDescription(),) * 4},
    "_0x2124": {
        "resource_input": (BinaryInputDescription(BinarySensorDeviceClass.PROBLEM),)
    },
    "_0x2125": {
        "resource_input": (BinaryInputDescription(BinarySensorDeviceClass.PROBLEM),)
    },
    "_0x2135": {
        "resource_input": (BinaryInputDescription(BinarySensorDeviceClass.PROBLEM),)
    },
    "_0x2136": {
        "resource_input": (BinaryInputDescription(BinarySensorDeviceClass.PROBLEM),)
    },
    "_0x2138": {
        "resource_input": (BinaryInputDescription(BinarySensorDeviceClass.PROBLEM),)
    },
    "_0x2139": {
        "resource_input": (BinaryInputDescription(BinarySensorDeviceClass.PROBLEM),)
    },
    "_0x2701": {"dataline_input": (BinaryInputDescription(),)},
    "_0x2705": {"dataline_input": (BinaryInputDescription(),) * 16},
    "_0x2706": {"dataline_input": (BinaryInputDescription(),)},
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
    """Set up supported discrete product input sensors."""
    runtime: IHCMapRuntimeData = entry.runtime_data
    async_add_entities(
        IHCProductBinarySensor(runtime, element.id, input_resource, description)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "product"
        and (element.product_identifier or "").lower() in BINARY_SENSOR_PRODUCT_IDS
        for input_resource, description in _binary_inputs(element)
    )
    async_add_entities(
        IHCWirelessBatteryBinarySensor(runtime, element)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "product"
        and element.wireless_serial_number is not None
    )
    async_add_entities(
        IHCFunctionBlockOutputBinarySensor(runtime, element.id, resource)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "outputs"
        and resource.resource_type in FUNCTION_BLOCK_BOOLEAN_TYPES
        and function_block_resource_role(resource, runtime.function_block_roles)
        != "pulse"
    )


def _binary_inputs(
    element: IHCElement,
) -> list[tuple[IHCInput, BinaryInputDescription]]:
    """Resolve binary sensor descriptions using the product code and type."""
    product_id = (element.product_identifier or "").lower()
    descriptions = PRODUCT_BINARY_INPUTS.get(product_id, {})
    positions: dict[str, int] = {}
    result: list[tuple[IHCInput, BinaryInputDescription]] = []
    for input_resource in element.inputs:
        position = positions.get(input_resource.resource_type, 0)
        positions[input_resource.resource_type] = position + 1
        resource_descriptions = descriptions.get(input_resource.resource_type, ())
        if position < len(resource_descriptions):
            result.append((input_resource, resource_descriptions[position]))
    return result


class IHCProductBinarySensor(CoordinatorEntity, BinarySensorEntity):
    """A Boolean IHC product input with a stable resource based ID."""

    _attr_has_entity_name = True

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        input_resource: IHCInput,
        description: BinaryInputDescription,
    ) -> None:
        """Initialize a binary sensor for one IHC input resource."""
        super().__init__(runtime.input_coordinator)
        self._input = input_resource
        self._inverted = description.inverted
        self._attr_device_class = description.device_class
        self._attr_unique_id = f"ihc_input_{input_resource.id}"
        self._attr_name = input_resource.name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_product_{element_id}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Keep the entity ID tied to the IHC resource ID."""
        return f"ihc_input_{self._input.id}"

    @property
    def available(self) -> bool:
        """Report availability only after a Boolean value has been read."""
        value = self.coordinator.data.get(self._input.id)
        return (
            super().available
            and isinstance(value, (bool, int))
            and value in (0, 1)
        )

    @property
    def is_on(self) -> bool:
        """Return the input state after applying its product-specific polarity."""
        value = self.coordinator.data.get(self._input.id, False)
        return bool(value) != self._inverted


class IHCFunctionBlockOutputBinarySensor(CoordinatorEntity, BinarySensorEntity):
    """Read-only Boolean output of a function block."""

    _attr_has_entity_name = True

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        resource: IHCFunctionBlockResource,
    ) -> None:
        """Initialize an unclassified binary sensor from its datatype."""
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



class IHCWirelessBatteryBinarySensor(CoordinatorEntity, BinarySensorEntity):
    """Report low battery status for a linked wireless product."""

    _attr_has_entity_name = True
    _attr_device_class = BinarySensorDeviceClass.BATTERY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_visible_default = False
    _attr_icon = "mdi:battery"
    _attr_name = "Battery"

    def __init__(self, runtime: IHCMapRuntimeData, element: IHCElement) -> None:
        """Initialize battery diagnostics for a linked wireless product."""
        super().__init__(runtime.wireless_coordinator)
        self._wireless_serial_number = element.wireless_serial_number
        self._attr_unique_id = f"ihc_battery_{element.id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_product_{element.id}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Use the stable IHC product ID for the battery entity ID."""
        return self._attr_unique_id

    @property
    def _wireless_status(self) -> IHCWirelessStatus | None:
        """Return the controller reading for this product's wireless serial."""
        if self._wireless_serial_number is None:
            return None
        return (self.coordinator.data or {}).get(self._wireless_serial_number)

    @property
    def available(self) -> bool:
        """Only report battery state when the controller returned its code."""
        status = self._wireless_status
        return (
            super().available
            and status is not None
            and status.battery_level is not None
        )

    @property
    def is_on(self) -> bool | None:
        """Return true for a low battery code; code 1 means OK in IHC."""
        status = self._wireless_status
        if status is None or status.battery_level is None:
            return None
        return status.battery_level != 1

    @property
    def extra_state_attributes(self) -> dict[str, int | str | None]:
        """Expose the raw code and wireless serial for diagnostics."""
        status = self._wireless_status
        if self._wireless_serial_number is None:
            return {}
        battery_code = status.battery_level if status is not None else None
        battery_status = (
            "Not reported"
            if battery_code is None
            else "OK"
            if battery_code == 1
            else "Low"
        )
        return {
            "wireless_serial": self._wireless_serial_number,
            "battery_code": battery_code,
            "battery_status": battery_status,
        }
