"""Button events from IHC product input resources."""

from __future__ import annotations

from homeassistant.components.event import (
    ButtonEventType,
    DoorbellEventType,
    EventDeviceClass,
    EventEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import IHCMapRuntimeData
from .const import BUTTON_PRODUCT_IDS, DOMAIN
from .controller import IHCFunctionBlockResource, IHCInput
from .coordinator import IHCResourceCoordinatorEntity
from .visibility import function_block_input_is_pulse, function_block_resource_role


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up one button event entity for each supported product input."""
    runtime: IHCMapRuntimeData = entry.runtime_data
    async_add_entities(
        IHCProductButtonEvent(
            runtime,
            element.id,
            element.product_identifier or "",
            input_resource,
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "product"
        and (element.product_identifier or "").lower() in BUTTON_PRODUCT_IDS
        for input_resource in element.inputs
    )
    async_add_entities(
        IHCFunctionBlockInputEvent(runtime, element.id, resource)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "inputs"
        and function_block_input_is_pulse(resource, runtime.function_block_roles)
    )
    async_add_entities(
        IHCFunctionBlockOutputEvent(runtime, element.id, resource)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "outputs"
        and resource.resource_type in {"resource_input", "resource_output", "resource_flag"}
        and function_block_resource_role(resource, runtime.function_block_roles) == "pulse"
    )


class IHCProductButtonEvent(IHCResourceCoordinatorEntity, EventEntity):
    """Expose the press and release transitions of one IHC input as events."""

    _attr_has_entity_name = True
    _attr_entity_registry_visible_default = False

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        product_identifier: str,
        input_resource: IHCInput,
    ) -> None:
        """Initialize a button event backed by a stable IHC resource ID."""
        super().__init__(runtime.input_coordinator)
        self._input = input_resource
        self._track_coordinator_resource(input_resource.id)
        self._is_doorbell = product_identifier.lower() == "_0x2113"
        self._attr_device_class = (
            EventDeviceClass.DOORBELL if self._is_doorbell else EventDeviceClass.BUTTON
        )
        self._attr_event_types = (
            [DoorbellEventType.RING]
            if self._is_doorbell
            else [ButtonEventType.PRESS_START, ButtonEventType.PRESS_END]
        )
        initial_value = runtime.input_coordinator.data.get(input_resource.id)
        self._last_value: bool | None = (
            initial_value if isinstance(initial_value, bool) else None
        )
        self._attr_unique_id = f"ihc_input_{input_resource.id}"
        self._attr_name = input_resource.name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_product_{element_id}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Keep the entity ID tied to the resource, not its display name."""
        return f"ihc_input_{self._input.id}"

    @callback
    def _handle_coordinator_update(self) -> None:
        """Translate each Boolean transition into a physical button event."""
        value = self.coordinator.data.get(self._input.id)
        if isinstance(value, bool) and value != self._last_value:
            if self._last_value is not None:
                if self._is_doorbell:
                    if value:
                        self._trigger_event(DoorbellEventType.RING)
                else:
                    event_type = (
                        ButtonEventType.PRESS_START
                        if value
                        else ButtonEventType.PRESS_END
                    )
                    self._trigger_event(event_type)
            self._last_value = value
        super()._handle_coordinator_update()


class IHCFunctionBlockInputEvent(IHCResourceCoordinatorEntity, EventEntity):
    """Expose transitions on a keypress-linked function-block input."""

    _attr_has_entity_name = True
    _attr_entity_registry_visible_default = False
    _attr_device_class = EventDeviceClass.BUTTON
    _attr_event_types = [ButtonEventType.PRESS_START, ButtonEventType.PRESS_END]

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        resource: IHCFunctionBlockResource,
    ) -> None:
        """Initialize an event observer with a separate stable ID suffix."""
        super().__init__(runtime.input_coordinator)
        self._resource = resource
        self._track_coordinator_resource(resource.id)
        initial_value = runtime.input_coordinator.data.get(resource.id)
        self._last_value: bool | None = (
            initial_value if isinstance(initial_value, bool) else None
        )
        self._attr_unique_id = f"ihc_input_{resource.id}_events"
        self._attr_name = f"{resource.name} Events"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_functionblock_{element_id}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Keep the event entity ID tied to its resource ID."""
        return f"ihc_input_{self._resource.id}_events"

    @callback
    def _handle_coordinator_update(self) -> None:
        """Translate each Boolean transition into a press or release event."""
        value = self.coordinator.data.get(self._resource.id)
        if isinstance(value, bool) and value != self._last_value:
            if self._last_value is not None:
                event_type = (
                    ButtonEventType.PRESS_START
                    if value
                    else ButtonEventType.PRESS_END
                )
                self._trigger_event(event_type)
            self._last_value = value
        super()._handle_coordinator_update()


class IHCFunctionBlockOutputEvent(IHCResourceCoordinatorEntity, EventEntity):
    """Expose transitions on a pulse-classified function-block output."""

    _attr_has_entity_name = True
    _attr_entity_registry_visible_default = False
    _attr_device_class = EventDeviceClass.BUTTON
    _attr_event_types = [ButtonEventType.PRESS_START, ButtonEventType.PRESS_END]

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        resource: IHCFunctionBlockResource,
    ) -> None:
        """Initialize a read-only event observer for one output resource."""
        super().__init__(runtime.output_coordinator)
        self._resource = resource
        self._track_coordinator_resource(resource.id)
        initial_value = runtime.output_coordinator.data.get(resource.id)
        self._last_value: bool | None = (
            initial_value if isinstance(initial_value, bool) else None
        )
        self._attr_unique_id = f"ihc_output_{resource.id}_events"
        self._attr_name = f"{resource.name} Events"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_functionblock_{element_id}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Keep the event entity ID tied to its resource ID."""
        return f"ihc_output_{self._resource.id}_events"

    @callback
    def _handle_coordinator_update(self) -> None:
        """Translate each Boolean transition into a press or release event."""
        value = self.coordinator.data.get(self._resource.id)
        if isinstance(value, bool) and value != self._last_value:
            if self._last_value is not None:
                event_type = (
                    ButtonEventType.PRESS_START
                    if value
                    else ButtonEventType.PRESS_END
                )
                self._trigger_event(event_type)
            self._last_value = value
        super()._handle_coordinator_update()
