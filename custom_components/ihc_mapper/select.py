"""Function-block settings and light-following configuration entities."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from homeassistant.components.light import ATTR_BRIGHTNESS
from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID, EntityCategory
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er, label_registry
from homeassistant.helpers.area_registry import EVENT_AREA_REGISTRY_UPDATED
from homeassistant.helpers.device_registry import EVENT_DEVICE_REGISTRY_UPDATED
from homeassistant.helpers.entity_registry import EVENT_ENTITY_REGISTRY_UPDATED
from homeassistant.helpers.label_registry import EVENT_LABEL_REGISTRY_UPDATED
from homeassistant.helpers.target import (
    TargetSelection,
    async_extract_referenced_entity_ids,
)
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import IHCMapRuntimeData
from .const import (
    CONF_SLAVE_LABEL_TARGETS,
    DOMAIN,
)
from .controller import (
    IHCFunctionBlockResource,
    IHCFunctionBlockSetting,
    IHCOutput,
)
from .fb_settings import write_function_block_setting
from .coordinator import IHCResourceCoordinatorEntity
from .light import ihc_level_to_brightness
from .visibility import function_block_output_is_binary_state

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
        IHCOutputSlaveLabelSelect(
            runtime,
            entry,
            element.kind,
            element.id,
            resource,
            is_dimmable=True,
            main_light=runtime.function_block_light_is_main(element, resource),
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "outputs"
        and resource.resource_type == "resource_light_level"
    )
    async_add_entities(
        IHCOutputSlaveLabelSelect(
            runtime,
            entry,
            element.kind,
            element.id,
            resource,
            is_dimmable=False,
            main_light=runtime.function_block_light_is_main(element, resource),
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if function_block_output_is_binary_state(resource, runtime.function_block_roles)
    )
    async_add_entities(
        IHCOutputSlaveLabelSelect(
            runtime,
            entry,
            element.kind,
            element.id,
            output,
            is_dimmable=(
                output.resource_type == "airlink_dimming"
                and runtime.product_output_is_light(element, output)
            ),
        )
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "product"
        for output in element.outputs
        if output.resource_type
        in {"dataline_output", "airlink_relay", "airlink_dimming"}
    )


class IHCFunctionBlockSettingSelect(IHCResourceCoordinatorEntity, SelectEntity):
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
        self._track_coordinator_resource(setting.id)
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
        await self._runtime.async_refresh_setting(self._setting.id)


class SlaveLabelManager:
    """Share registry listeners and target discovery across one controller."""

    def __init__(self, hass: HomeAssistant, runtime: IHCMapRuntimeData, entry: ConfigEntry) -> None:
        self.hass = hass
        self.runtime = runtime
        self.entry = entry
        self.selectors: set[IHCOutputSlaveLabelSelect] = set()
        self.by_label: dict[str, set[IHCOutputSlaveLabelSelect]] = {}
        self.members: dict[str, set[str]] = {}
        self.watches: dict[str, Callable[[], None]] = {}
        self.pending: dict[str, bool] = {}
        self.task: asyncio.Task[None] | None = None
        self.unsub = [
            hass.bus.async_listen(EVENT_ENTITY_REGISTRY_UPDATED, self._registry_changed),
            hass.bus.async_listen(EVENT_DEVICE_REGISTRY_UPDATED, self._registry_changed),
            hass.bus.async_listen(EVENT_AREA_REGISTRY_UPDATED, self._registry_changed),
            hass.bus.async_listen(EVENT_LABEL_REGISTRY_UPDATED, self._label_changed),
        ]

    @callback
    def add(self, selector: IHCOutputSlaveLabelSelect) -> None:
        self.selectors.add(selector)
        label_id = selector._selected_label_id
        if label_id is not None:
            self.by_label.setdefault(label_id, set()).add(selector)
            self.queue(label_id, force=True)

    @callback
    def remove(self, selector: IHCOutputSlaveLabelSelect) -> None:
        self.selectors.discard(selector)
        for label_id in tuple(self.by_label):
            if selector in self.by_label[label_id]:
                self._detach(selector, label_id)
        if not self.selectors:
            for unsub in self.unsub:
                unsub()
            for unsub in self.watches.values():
                unsub()
            self.watches.clear()
            if self.task is not None:
                self.task.cancel()
            self.runtime.slave_label_manager = None

    @callback
    def _detach(self, selector: IHCOutputSlaveLabelSelect, label_id: str) -> None:
        group = self.by_label.get(label_id)
        if group is None:
            return
        group.discard(selector)
        if not group:
            self.by_label.pop(label_id, None)
            self.members.pop(label_id, None)
            self.runtime.slave_targets_by_label.pop(label_id, None)
            self.pending.pop(label_id, None)
            if (unsub := self.watches.pop(label_id, None)) is not None:
                unsub()

    @callback
    def assignment_changed(
        self, selector: IHCOutputSlaveLabelSelect, old: str | None, new: str | None
    ) -> None:
        if old is not None and old != new:
            self._detach(selector, old)
        if new is not None:
            self.by_label.setdefault(new, set()).add(selector)

    @callback
    def queue(self, label_id: str, *, force: bool = False) -> None:
        if label_id not in self.by_label:
            return
        self.pending[label_id] = self.pending.get(label_id, False) or force
        if self.task is None or self.task.done():
            self.task = self.hass.async_create_task(self._flush())

    async def _flush(self) -> None:
        """Coalesce registry bursts before resolving each label once."""
        await asyncio.sleep(0)
        while self.pending:
            pending, self.pending = self.pending, {}
            for label_id, force in pending.items():
                await self.refresh(label_id, force=force)

    @callback
    def _registry_changed(self, event: Event) -> None:
        """Ignore ordinary registry edits unrelated to target membership."""
        if not self.by_label:
            return
        action = event.data.get("action")
        entity_id = event.data.get("entity_id")
        if action == "remove" and entity_id:
            for label_id, members in self.members.items():
                if entity_id in members:
                    self.queue(label_id)
            return
        if action == "create" and entity_id:
            entry = er.async_get(self.hass).async_get(entity_id)
            if entry is not None:
                labels = set(entry.labels)
                device = dr.async_get(self.hass).async_get(entry.device_id) if entry.device_id else None
                if device is not None:
                    labels.update(device.labels)
                area_id = entry.area_id or (device.area_id if device else None)
                area = ar.async_get(self.hass).async_get_area(area_id) if area_id else None
                if area is not None:
                    labels.update(area.labels)
                if device is None and not labels.intersection(self.by_label):
                    return
        if action == "update":
            changes = event.data.get("changes") or {}
            relevant = {
                "labels", "disabled_by", "hidden_by", "area_id", "device_id",
                "entity_id", "entity_category", "parent_device_id",
            }
            if not relevant.intersection(changes):
                return
        # Device/area changes can affect indirectly referenced entities.
        for label_id in self.by_label:
            self.queue(label_id)

    @callback
    def _label_changed(self, event: Event) -> None:
        """Update choices and remove deleted assignments in one entry update."""
        label_id = event.data.get("label_id")
        if event.data.get("action") == "remove" and label_id in self.by_label:
            affected = tuple(self.by_label[label_id])
            mappings = dict(self.runtime.slave_label_targets)
            for selector in affected:
                mappings.pop(selector._resource.id, None)
                self._detach(selector, label_id)
            self.runtime.slave_label_targets = mappings
            self.hass.config_entries.async_update_entry(
                self.entry,
                options={
                    **self.entry.options,
                    CONF_SLAVE_LABEL_TARGETS: {
                        str(resource_id): selected for resource_id, selected in mappings.items()
                    },
                },
            )
        # Only changes to the available names affect selector options.
        if event.data.get("action") != "update" or "name" in (event.data.get("changes") or {}):
            for selector in self.selectors:
                selector.async_write_ha_state()

    def _watch(self, label_id: str, entity_ids: set[str]) -> None:
        if self.members.get(label_id) == entity_ids:
            return
        if (unsub := self.watches.pop(label_id, None)) is not None:
            unsub()
        self.members[label_id] = entity_ids
        if not entity_ids:
            return

        @callback
        def state_changed(event: Event) -> None:
            old = event.data.get("old_state")
            new = event.data.get("new_state")
            unavailable = {"unknown", "unavailable"}
            if (
                new is not None
                and new.state not in unavailable
                and (old is None or old.state in unavailable)
            ):
                self.queue(label_id, force=True)

        self.watches[label_id] = async_track_state_change_event(
            self.hass, entity_ids, state_changed
        )

    async def refresh(self, label_id: str, *, force: bool = False) -> None:
        """Resolve and qualify one label, then synchronize its assigned outputs."""
        selectors = self.by_label.get(label_id)
        if not selectors or label_registry.async_get(self.hass).async_get_label(label_id) is None:
            return
        entity_ids = _label_entity_ids(self.hass, label_id)
        self._watch(label_id, entity_ids)
        targets = _qualify_label_targets(self.hass, entity_ids)
        previous = self.runtime.slave_targets_by_label.get(label_id)
        self.runtime.slave_targets_by_label[label_id] = targets
        if not force and previous == targets:
            return
        for selector in tuple(selectors):
            if selector._selected_label_id != label_id:
                continue
            value = selector._current_source_value()
            if value is not None:
                await selector._async_sync_targets(targets, value)


def _qualify_label_targets(hass: HomeAssistant, entity_ids: set[str]) -> dict[str, str]:
    """Qualify targets once per label, outside the IHC command path."""
    targets: dict[str, str] = {}
    registry = er.async_get(hass)
    for entity_id in entity_ids:
        domain = entity_id.partition(".")[0]
        entry = registry.async_get(entity_id)
        if entry is not None and entry.disabled_by is not None:
            continue
        state = hass.states.get(entity_id)
        if domain in {"number", "input_number"}:
            if state is None or not hass.services.has_service(domain, "set_value"):
                continue
            try:
                minimum = float(state.attributes["min"])
                maximum = float(state.attributes["max"])
            except (KeyError, TypeError, ValueError):
                continue
            if minimum <= 0 and maximum >= 100:
                targets[entity_id] = "value"
            continue
        if not (
            hass.services.has_service(domain, "turn_on")
            and hass.services.has_service(domain, "turn_off")
        ):
            continue
        modes = (state.attributes.get("supported_color_modes") or ()) if state else ()
        brightness = domain == "light" and (
            ATTR_BRIGHTNESS in (state.attributes if state else {})
            or any(str(mode).lower() not in {"onoff", "unknown"} for mode in modes)
        )
        targets[entity_id] = "brightness" if brightness else "on_off"
    return targets


class IHCOutputSlaveLabelSelect(CoordinatorEntity, SelectEntity):
    """Choose a Home Assistant label to follow one IHC output."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:tag-arrow-right"

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        entry: ConfigEntry,
        element_kind: str,
        element_id: int,
        resource: IHCOutput | IHCFunctionBlockResource,
        *,
        is_dimmable: bool,
        main_light: bool = False,
    ) -> None:
        """Create a device-scoped label selector for one IHC output."""
        super().__init__(runtime.output_coordinator)
        self._runtime = runtime
        self._entry = entry
        self._resource = resource
        self._is_dimmable = is_dimmable
        self._none_option = "No slave label"
        self._attr_unique_id = f"ihc_output_light_slave_{resource.id}"
        self._attr_name = "Slave label" if main_light else f"Slave label for {resource.name}"
        device_kind = (
            "functionblock" if element_kind == "function_block" else element_kind
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_{device_kind}_{element_id}")}
        )
        self._last_source_value: int | bool | None = None
        self._manager: SlaveLabelManager | None = None

    @property
    def suggested_object_id(self) -> str:
        """Keep the selector tied to the stable IHC output resource ID."""
        return self._attr_unique_id

    @property
    def _selected_label_id(self) -> str | None:
        """Return the selected HA label ID for this output."""
        return self._runtime.slave_label_targets.get(self._resource.id)

    @property
    def _label_names(self) -> dict[str, str]:
        """Return current label names mapped to their stable IDs."""
        registry = label_registry.async_get(self.hass)
        return {
            label.name: label.label_id
            for label in registry.async_list_labels()
        }

    @property
    def options(self) -> list[str]:
        """List the no-label option and every HA label."""
        return [self._none_option, *sorted(self._label_names, key=str.casefold)]

    @property
    def current_option(self) -> str:
        """Return the selected label name, or the unlinked option."""
        selected = self._selected_label_id
        if selected is None:
            return self._none_option
        return next(
            (
                name
                for name, label_id in self._label_names.items()
                if label_id == selected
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
        """Register with the controller's shared label manager."""
        await super().async_added_to_hass()
        self._last_source_value = self._current_source_value()
        manager = self._runtime.slave_label_manager
        if manager is None:
            manager = SlaveLabelManager(self.hass, self._runtime, self._entry)
            self._runtime.slave_label_manager = manager
        self._manager = manager
        manager.add(self)
        self.async_on_remove(lambda: manager.remove(self))

    @callback
    def _handle_coordinator_update(self) -> None:
        """Follow IHC source changes by using the already qualified target cache."""
        if self._selected_label_id is None:
            return
        source_value = self._current_source_value()
        if source_value is None or source_value == self._last_source_value:
            return
        self._last_source_value = source_value
        super()._handle_coordinator_update()
        label_id = self._selected_label_id
        targets = (
            self._runtime.slave_targets_by_label.get(label_id, {})
            if label_id is not None
            else {}
        )
        self.hass.async_create_task(self._async_sync_targets(targets, source_value))

    async def async_select_option(self, option: str) -> None:
        """Save the label and apply the current IHC output state."""
        if option == self._none_option:
            label_id = None
        else:
            label_id = self._label_names.get(option)
            if label_id is None:
                raise HomeAssistantError("Unknown HA slave label")

        old_label = self._selected_label_id
        mappings = dict(self._runtime.slave_label_targets)
        if label_id is None:
            mappings.pop(self._resource.id, None)
        else:
            mappings[self._resource.id] = label_id
        self._runtime.slave_label_targets = mappings
        self.hass.config_entries.async_update_entry(
            self._entry,
            options={
                **self._entry.options,
                CONF_SLAVE_LABEL_TARGETS: {
                    str(resource_id): selected_label
                    for resource_id, selected_label in mappings.items()
                },
            },
        )
        self._last_source_value = self._current_source_value()
        if self._manager is not None:
            self._manager.assignment_changed(self, old_label, label_id)
            if label_id is not None:
                await self._manager.refresh(label_id, force=True)
        self.async_write_ha_state()

    async def _async_sync_targets(
        self, targets: dict[str, str], source_value: int | bool
    ) -> None:
        """Batch commands to every qualified target endpoint."""
        registry = er.async_get(self.hass)
        unique_id = f"ihc_output_{self._resource.id}"
        for domain in ("light", "switch", "fan", "valve", "siren", "sensor", "binary_sensor"):
            source_id = registry.async_get_entity_id(domain, DOMAIN, unique_id)
            if source_id is not None:
                source = registry.async_get(source_id)
                if (
                    source is not None
                    and source.config_entry_id == self._entry.entry_id
                    and source.disabled_by is not None
                ):
                    return

        calls: dict[tuple[str, str, int | None], list[str]] = {}
        for entity_id, capability in targets.items():
            state = self.hass.states.get(entity_id)
            if state is None or state.state in {"unknown", "unavailable"}:
                continue
            domain = entity_id.partition(".")[0]
            brightness: int | None = None
            if capability == "value":
                if not self._is_dimmable:
                    continue
                level = int(source_value)
                try:
                    if float(state.state) == level:
                        continue
                except ValueError:
                    pass
                calls.setdefault((domain, "set_value", level), []).append(entity_id)
                continue
            if (
                self._is_dimmable
                and capability == "brightness"
                and domain == "light"
            ):
                level = int(source_value)
                if level == 0:
                    if state.state == "off":
                        continue
                    service = "turn_off"
                else:
                    brightness = ihc_level_to_brightness(level)
                    if (
                        state.state == "on"
                        and state.attributes.get(ATTR_BRIGHTNESS) == brightness
                    ):
                        continue
                    service = "turn_on"
            else:
                desired_on = bool(source_value)
                if (state.state == "on") == desired_on:
                    continue
                service = "turn_on" if desired_on else "turn_off"
            calls.setdefault((domain, service, brightness), []).append(entity_id)

        for (domain, service, value), entity_ids in calls.items():
            service_data: dict[str, object] = {ATTR_ENTITY_ID: entity_ids}
            if service == "set_value":
                service_data["value"] = value
            elif value is not None:
                service_data[ATTR_BRIGHTNESS] = value
            await self.hass.services.async_call(
                domain, service, service_data, blocking=False
            )


def _label_entity_ids(hass: HomeAssistant, label_id: str) -> set[str]:
    """Resolve label members, including hidden entities."""
    selected = async_extract_referenced_entity_ids(
        hass, TargetSelection({"label_id": label_id}), expand_group=False
    )
    entity_ids = selected.referenced | selected.indirectly_referenced
    entities = er.async_get(hass).entities
    devices = dr.async_get(hass)
    areas = ar.async_get(hass).areas

    # Home Assistant's target resolver omits hidden entities during expansion.
    # Include them here while retaining its filtering of secondary entities
    # reached through a device or area. Disabled entries are filtered later.
    entity_ids.update(
        entry.entity_id for entry in entities.get_entries_for_label(label_id)
    )
    for device in dr.async_entries_for_label(devices, label_id):
        device_ids = {device.id}
        device_ids.update(
            child.id for child in dr.async_entries_for_parent_device(devices, device.id)
        )
        for device_id in device_ids:
            entity_ids.update(
                entry.entity_id
                for entry in entities.get_entries_for_device_id(device_id)
                if entry.hidden_by is not None and entry.entity_category is None
            )
    for area in areas.get_areas_for_label(label_id):
        entity_ids.update(
            entry.entity_id
            for entry in entities.get_entries_for_area_id(area.id)
            if entry.hidden_by is not None and entry.entity_category is None
        )
        for device in dr.async_entries_for_area(devices, area.id):
            entity_ids.update(
                entry.entity_id
                for entry in entities.get_entries_for_device_id(device.id)
                if entry.hidden_by is not None
                and entry.entity_category is None
                and not entry.area_id
            )
    return entity_ids


def _source_level(value: object) -> int | None:
    """Normalize a numeric IHC light-level output to its native 0–100 scale."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0, min(100, round(value)))
    return None
