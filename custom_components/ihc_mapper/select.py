"""Function-block settings and light-following configuration entities."""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.components.light import ATTR_BRIGHTNESS
from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, EntityCategory
from homeassistant.core import EVENT_STATE_CHANGED, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry, entity_registry as er
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import IHCMapRuntimeData
from .const import (
    CONF_FUNCTION_BLOCK_LIGHT_TARGETS,
    DOMAIN,
    OUTLET_PRODUCT_IDS,
)
from .controller import (
    IHCFunctionBlockResource,
    IHCFunctionBlockSetting,
    IHCOutput,
)
from .fb_settings import write_function_block_setting
from .light import ihc_level_to_brightness

SELECT_TYPES = {"resource_enum", "resource_weekday"}
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up enum and weekday function-block configuration controls."""
    runtime: IHCMapRuntimeData = entry.runtime_data
    async_add_entities(
        IHCFunctionBlockSettingSelect(runtime, element.id, setting)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for setting in element.function_block_settings
        if setting.resource_type in SELECT_TYPES
        and (setting.resource_type != "resource_enum" or setting.enum_choices)
    )
    async_add_entities(
        IHCOutputSlaveLightGroupSelect(
            runtime,
            entry,
            element.kind,
            element.id,
            resource,
            is_dimmable=True,
            allow_switch_groups=True,
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "outputs"
        and resource.resource_type == "resource_light_level"
    )
    async_add_entities(
        IHCOutputSlaveLightGroupSelect(
            runtime,
            entry,
            element.kind,
            element.id,
            resource,
            is_dimmable=False,
            allow_switch_groups=True,
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "outputs"
        and resource.resource_type in {"resource_output", "resource_flag"}
        and runtime.function_block_output_is_light(resource)
    )
    async_add_entities(
        IHCOutputSlaveLightGroupSelect(
            runtime,
            entry,
            element.kind,
            element.id,
            output,
            is_dimmable=output.resource_type == "airlink_dimming",
            allow_switch_groups=True,
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "product"
        for output in element.outputs
        if output.resource_type
        in {"dataline_output", "airlink_relay", "airlink_dimming"}
        and runtime.product_output_is_light(element, output)
    )
    async_add_entities(
        IHCOutputSlaveLightGroupSelect(
            runtime,
            entry,
            element.kind,
            element.id,
            output,
            is_dimmable=False,
            allow_switch_groups=True,
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "product"
        and (element.product_identifier or "").lower() in OUTLET_PRODUCT_IDS
        for output in element.outputs
        if output.resource_type in {"dataline_output", "airlink_relay"}
        and not runtime.product_output_is_light(element, output)
    )


class IHCFunctionBlockSettingSelect(CoordinatorEntity, SelectEntity):
    """Writable enum or weekday function-block configuration setting."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        setting: IHCFunctionBlockSetting,
    ) -> None:
        """Initialize a labelled choice control for one IHC setting."""
        super().__init__(runtime.settings_coordinator)
        self._runtime = runtime
        self._setting = setting
        self._attr_unique_id = f"ihc_setting_{setting.id}"
        self._attr_name = setting.name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_functionblock_{element_id}")}
        )
        self._attr_options = (
            [name for _, name in setting.enum_choices]
            if setting.resource_type == "resource_enum"
            else [weekday.title() for weekday in WEEKDAYS]
        )

    @property
    def suggested_object_id(self) -> str:
        """Use the stable resource ID for the setting entity ID."""
        return f"ihc_setting_{self._setting.id}"

    @property
    def available(self) -> bool:
        """Report availability when the controller returned a valid choice."""
        return super().available and self.current_option is not None

    @property
    def current_option(self) -> str | None:
        """Return the labelled choice matching the controller setting value."""
        value = self.coordinator.data.get(self._setting.id)
        if value is None:
            return None
        if self._setting.resource_type == "resource_weekday":
            weekday = str(value).lower()
            return weekday.title() if weekday in WEEKDAYS else None
        try:
            choice_id = int(value)
        except (TypeError, ValueError):
            return None
        return next(
            (
                name
                for item_id, name in self._setting.enum_choices
                if item_id == choice_id
            ),
            None,
        )

    async def async_select_option(self, option: str) -> None:
        """Apply the selected enum value or weekday immediately."""
        if self._setting.resource_type == "resource_weekday":
            value: str = option.lower()
        else:
            choice = next(
                (
                    item_id
                    for item_id, name in self._setting.enum_choices
                    if name == option
                ),
                None,
            )
            if choice is None:
                raise HomeAssistantError("Unknown IHC function-block enum choice")
            value = str(choice)
        success = await self.hass.async_add_executor_job(
            write_function_block_setting,
            self._runtime.controller,
            self._setting,
            value,
        )
        if not success:
            raise HomeAssistantError(
                f"Unable to set IHC function-block setting {self._setting.id}"
            )
        await self.coordinator.async_request_refresh()



class IHCOutputSlaveLightGroupSelect(CoordinatorEntity, SelectEntity):
    """Choose one HA group to follow an IHC output."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:lightbulb-arrow-right"

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        entry: ConfigEntry,
        element_kind: str,
        element_id: int,
        resource: IHCOutput | IHCFunctionBlockResource,
        *,
        is_dimmable: bool,
        allow_switch_groups: bool = False,
    ) -> None:
        """Create a device-scoped target selector for one IHC output."""
        super().__init__(runtime.output_coordinator)
        self._runtime = runtime
        self._entry = entry
        self._resource = resource
        self._is_dimmable = is_dimmable
        self._allow_switch_groups = allow_switch_groups
        self._none_option = (
            "No slave group" if allow_switch_groups else "No slave light group"
        )
        self._attr_unique_id = f"ihc_output_light_slave_{resource.id}"
        self._attr_name = (
            f"Slave group for {resource.name}"
            if allow_switch_groups
            else f"Slave light group for {resource.name}"
        )
        device_kind = (
            "functionblock" if element_kind == "function_block" else element_kind
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_{device_kind}_{element_id}")}
        )
        self._last_source_value: int | bool | None = None
        self._target_listener_remove: Callable[[], None] | None = None

    @property
    def suggested_object_id(self) -> str:
        """Keep the selector tied to the stable IHC output resource ID."""
        return self._attr_unique_id

    def _target_labels(self) -> dict[str, str]:
        """Return HA light groups as label to entity ID."""
        registry = er.async_get(self.hass)
        areas = area_registry.async_get(self.hass)
        candidates: list[tuple[str, str]] = []
        target_domains = ("light", "switch") if self._allow_switch_groups else ("light",)
        for domain in target_domains:
            for state in self.hass.states.async_all(domain):
                # The HA group entity is the target. Leave its members and
                # their domains to Home Assistant's group implementation.
                if ATTR_ENTITY_ID not in state.attributes:
                    continue

                label = state.name or state.entity_id
                registry_entry = registry.async_get(state.entity_id)
                if registry_entry is not None and registry_entry.area_id is not None:
                    area = areas.async_get_area(registry_entry.area_id)
                    if area is not None:
                        label = f"{label} — {area.name}"
                candidates.append((label, state.entity_id))

        counts: dict[str, int] = {}
        for label, _ in candidates:
            counts[label] = counts.get(label, 0) + 1

        labels = {
            (
                f"{label} ({entity_id})"
                if counts[label] > 1 or label == self._none_option
                else label
            ): entity_id
            for label, entity_id in sorted(
                candidates, key=lambda item: item[0].casefold()
            )
        }
        selected = self._runtime.function_block_light_targets.get(self._resource.id)
        if selected is not None and selected not in labels.values():
            labels[f"Unavailable group ({selected})"] = selected
        return labels

    @property
    def options(self) -> list[str]:
        """List None plus available HA light groups."""
        return [self._none_option, *self._target_labels()]

    @property
    def current_option(self) -> str:
        """Return the chosen light group's label, or the unlinked option."""
        target = self._runtime.function_block_light_targets.get(self._resource.id)
        if target is None:
            return self._none_option
        return next(
            (
                label
                for label, entity_id in self._target_labels().items()
                if entity_id == target
            ),
            self._none_option,
        )

    def _current_source_value(self) -> int | bool | None:
        """Read this source as a binary state or an IHC light level."""
        value = self.coordinator.data.get(self._resource.id)
        if self._is_dimmable:
            return _source_level(value)
        if isinstance(value, (bool, int, float)):
            return bool(value)
        return None

    async def async_added_to_hass(self) -> None:
        """Start following the source's current value when a mapping exists."""
        await super().async_added_to_hass()
        source_value = self._current_source_value()
        self._last_source_value = source_value
        target = self._runtime.function_block_light_targets.get(self._resource.id)
        self._set_target_listener(target)
        if source_value is not None and target is not None:
            self.hass.async_create_task(
                self._async_sync_target(target, source_value)
            )
        self.async_on_remove(self._remove_target_listener)
        self.async_on_remove(
            self.hass.bus.async_listen(
                EVENT_STATE_CHANGED, self._async_group_state_changed
            )
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        """Follow changes to this IHC output without reacting to other outputs."""
        super()._handle_coordinator_update()
        source_value = self._current_source_value()
        if source_value is None or source_value == self._last_source_value:
            return
        self._last_source_value = source_value
        target = self._runtime.function_block_light_targets.get(self._resource.id)
        if target is not None:
            self.hass.async_create_task(
                self._async_sync_target(target, source_value)
            )

    def _set_target_listener(self, target: str | None) -> None:
        """Retry the initial sync when a configured target becomes available."""
        self._remove_target_listener()
        if target is not None:
            self._target_listener_remove = async_track_state_change_event(
                self.hass, [target], self._async_target_state_changed
            )

    @callback
    def _remove_target_listener(self) -> None:
        """Stop listening to the selected target's availability."""
        if self._target_listener_remove is not None:
            self._target_listener_remove()
            self._target_listener_remove = None

    @callback
    def _async_group_state_changed(self, event: Event) -> None:
        """Refresh target options when a light or switch group changes."""
        entity_id = event.data.get("entity_id", "")
        if entity_id.partition(".")[0] not in {"light", "switch"}:
            return
        old_state = event.data.get("old_state")
        new_state = event.data.get("new_state")
        old_members = (
            old_state.attributes.get(ATTR_ENTITY_ID) if old_state is not None else None
        )
        new_members = (
            new_state.attributes.get(ATTR_ENTITY_ID) if new_state is not None else None
        )
        if old_members != new_members and (
            old_members is not None or new_members is not None
        ):
            self.async_write_ha_state()

    @callback
    def _async_target_state_changed(self, event: Event) -> None:
        """Apply the current source value when a target becomes available."""
        old_state = event.data.get("old_state")
        new_state = event.data.get("new_state")
        if (
            new_state is None
            or new_state.state in {"unknown", "unavailable"}
            or (
                old_state is not None
                and old_state.state not in {"unknown", "unavailable"}
            )
        ):
            return
        target = self._runtime.function_block_light_targets.get(self._resource.id)
        source_value = self._current_source_value()
        if target == new_state.entity_id and source_value is not None:
            self.hass.async_create_task(
                self._async_sync_target(target, source_value)
            )

    async def async_select_option(self, option: str) -> None:
        """Save the selected group and immediately apply the current IHC state."""
        if option == self._none_option:
            target = None
        else:
            target = self._target_labels().get(option)
            if target is None:
                raise HomeAssistantError("Unknown HA slave group")

        mappings = dict(self._runtime.function_block_light_targets)
        if target is None:
            mappings.pop(self._resource.id, None)
        else:
            mappings[self._resource.id] = target
        self._runtime.function_block_light_targets = mappings
        self._set_target_listener(target)

        self.hass.config_entries.async_update_entry(
            self._entry,
            options={
                **self._entry.options,
                CONF_FUNCTION_BLOCK_LIGHT_TARGETS: {
                    str(resource_id): entity_id
                    for resource_id, entity_id in mappings.items()
                },
            },
        )
        self.async_write_ha_state()

        source_value = self._current_source_value()
        self._last_source_value = source_value
        if target is not None and source_value is not None:
            await self._async_sync_target(target, source_value)

    async def _async_sync_target(
        self, target: str, source_value: int | bool
    ) -> None:
        """Mirror this IHC light output to the selected light group."""
        state = self.hass.states.get(target)
        if state is None or state.state in {"unknown", "unavailable"}:
            return

        if self._is_dimmable and target.split(".", 1)[0] == "light":
            level = int(source_value)
            if level == 0:
                if state.state == "off":
                    return
                await self.hass.services.async_call(
                    "light",
                    "turn_off",
                    {ATTR_ENTITY_ID: target},
                    blocking=False,
                )
                return

            brightness = ihc_level_to_brightness(level)
            if (
                state.state == "on"
                and state.attributes.get(ATTR_BRIGHTNESS) == brightness
            ):
                return
            await self.hass.services.async_call(
                "light",
                "turn_on",
                {ATTR_ENTITY_ID: target, ATTR_BRIGHTNESS: brightness},
                blocking=False,
            )
            return

        if bool(source_value) == (state.state == "on"):
            return
        service = "turn_on" if source_value else "turn_off"
        target_domain = target.split(".", 1)[0]
        await self.hass.services.async_call(
            target_domain,
            service,
            {ATTR_ENTITY_ID: target},
            blocking=False,
        )


def _source_level(value: object) -> int | None:
    """Normalize a numeric IHC light-level output to its native 0–100 scale."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0, min(100, round(value)))
    return None
