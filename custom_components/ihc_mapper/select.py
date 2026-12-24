"""Function-block settings and light-following configuration entities."""

from __future__ import annotations

from homeassistant.components.light import ATTR_BRIGHTNESS
from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import (
    EVENT_STATE_CHANGED,
    Event,
    HomeAssistant,
    callback,
)
from homeassistant.helpers.target import (
    TargetSelection,
    async_extract_referenced_entity_ids,
)
from homeassistant.helpers.area_registry import EVENT_AREA_REGISTRY_UPDATED
from homeassistant.helpers.device_registry import EVENT_DEVICE_REGISTRY_UPDATED
from homeassistant.helpers.entity_registry import EVENT_ENTITY_REGISTRY_UPDATED
from homeassistant.helpers.label_registry import EVENT_LABEL_REGISTRY_UPDATED
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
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
        IHCOutputSlaveLabelSelect(
            runtime,
            entry,
            element.kind,
            element.id,
            resource,
            is_dimmable=True,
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
    ) -> None:
        """Create a device-scoped label selector for one IHC output."""
        super().__init__(runtime.output_coordinator)
        self._runtime = runtime
        self._entry = entry
        self._resource = resource
        self._is_dimmable = is_dimmable
        self._none_option = "No slave label"
        self._attr_unique_id = f"ihc_output_slave_label_{resource.id}"
        self._attr_name = f"Slave label for {resource.name}"
        device_kind = "functionblock" if element_kind == "function_block" else element_kind
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_{device_kind}_{element_id}")}
        )
        self._last_source_value: int | bool | None = None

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
        """Resolve the selected label and follow changes to its membership."""
        await super().async_added_to_hass()
        self._last_source_value = self._current_source_value()
        self.async_on_remove(
            self.hass.bus.async_listen(
                EVENT_ENTITY_REGISTRY_UPDATED, self._async_registry_changed
            )
        )
        self.async_on_remove(
            self.hass.bus.async_listen(
                EVENT_DEVICE_REGISTRY_UPDATED, self._async_registry_changed
            )
        )
        self.async_on_remove(
            self.hass.bus.async_listen(
                EVENT_AREA_REGISTRY_UPDATED, self._async_registry_changed
            )
        )
        self.async_on_remove(
            self.hass.bus.async_listen(
                EVENT_LABEL_REGISTRY_UPDATED, self._async_label_registry_changed
            )
        )
        self.async_on_remove(
            self.hass.bus.async_listen(
                EVENT_STATE_CHANGED, self._async_endpoint_state_changed
            )
        )
        await self._async_refresh_label_targets(sync_current=True)

    @callback
    def _async_registry_changed(self, event: Event) -> None:
        """Rebuild the selected label cache after a membership change."""
        self.hass.async_create_task(
            self._async_refresh_label_targets(sync_current=True)
        )
        self.async_write_ha_state()

    @callback
    def _async_label_registry_changed(self, event: Event) -> None:
        """Refresh label choices and clear a target when its label is deleted."""
        label_id = event.data.get("label_id")
        if (
            event.data.get("action") == "remove"
            and label_id == self._selected_label_id
        ):
            self._runtime.slave_label_targets.pop(self._resource.id, None)
            self._runtime.slave_targets_by_label.pop(label_id, None)
            mappings = dict(self._runtime.slave_label_targets)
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
        self.hass.async_create_task(
            self._async_refresh_label_targets(sync_current=True)
        )
        self.async_write_ha_state()

    @callback
    def _async_endpoint_state_changed(self, event: Event) -> None:
        """Recheck brightness support when a cached endpoint changes state."""
        label_id = self._selected_label_id
        if label_id is None:
            return
        entity_id = event.data.get("entity_id")
        cached = self._runtime.slave_targets_by_label.get(label_id, {})
        if entity_id not in cached:
            return
        old_state = event.data.get("old_state")
        new_state = event.data.get("new_state")
        old_modes = (
            old_state.attributes.get("supported_color_modes")
            if old_state is not None
            else None
        )
        new_modes = (
            new_state.attributes.get("supported_color_modes")
            if new_state is not None
            else None
        )
        old_brightness = (
            old_state is not None and ATTR_BRIGHTNESS in old_state.attributes
        )
        new_brightness = (
            new_state is not None and ATTR_BRIGHTNESS in new_state.attributes
        )
        if (old_modes, old_brightness) != (new_modes, new_brightness):
            self.hass.async_create_task(
                self._async_refresh_label_targets(sync_current=True)
            )

    async def _async_refresh_label_targets(self, *, sync_current: bool) -> None:
        """Resolve, qualify, and cache every current member of the selected label."""
        label_id = self._selected_label_id
        if label_id is None:
            return
        label = label_registry.async_get(self.hass).async_get_label(label_id)
        if label is None:
            self._runtime.slave_label_targets.pop(self._resource.id, None)
            self._runtime.slave_targets_by_label.pop(label_id, None)
            mappings = dict(self._runtime.slave_label_targets)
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
            self.async_write_ha_state()
            return

        selected = async_extract_referenced_entity_ids(
            self.hass, TargetSelection({"label_id": label_id}), expand_group=False
        )
        entity_ids = selected.referenced | selected.indirectly_referenced
        targets: dict[str, bool] = {}
        for entity_id in entity_ids:
            domain = entity_id.partition(".")[0]
            if not (
                self.hass.services.has_service(domain, "turn_on")
                and self.hass.services.has_service(domain, "turn_off")
            ):
                continue
            registry_entry = er.async_get(self.hass).entities.get(entity_id)
            if registry_entry is not None and registry_entry.disabled_by is not None:
                continue
            state = self.hass.states.get(entity_id)
            supported_modes = (
                state.attributes.get("supported_color_modes") or ()
                if state is not None
                else ()
            )
            brightness = (
                domain == "light"
                and (
                    ATTR_BRIGHTNESS in (state.attributes if state is not None else {})
                    or any(
                        str(mode).lower() not in {"onoff", "unknown"}
                        for mode in supported_modes
                    )
                )
            )
            targets[entity_id] = brightness
        self._runtime.slave_targets_by_label[label_id] = targets
        if sync_current and (source_value := self._current_source_value()) is not None:
            await self._async_sync_targets(targets, source_value)

    @callback
    def _handle_coordinator_update(self) -> None:
        """Follow IHC source changes by using the already qualified target cache."""
        super()._handle_coordinator_update()
        source_value = self._current_source_value()
        if source_value is None or source_value == self._last_source_value:
            return
        self._last_source_value = source_value
        label_id = self._selected_label_id
        targets = (
            self._runtime.slave_targets_by_label.get(label_id, {})
            if label_id is not None
            else {}
        )
        self.hass.async_create_task(self._async_sync_targets(targets, source_value))

    async def async_select_option(self, option: str) -> None:
        """Save the label and immediately apply the current IHC output state."""
        if option == self._none_option:
            label_id = None
        else:
            label_id = self._label_names.get(option)
            if label_id is None:
                raise HomeAssistantError("Unknown HA slave label")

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
        if label_id is not None:
            await self._async_refresh_label_targets(sync_current=False)
        self.async_write_ha_state()
        source_value = self._current_source_value()
        self._last_source_value = source_value
        if source_value is not None and label_id is not None:
            await self._async_sync_targets(
                self._runtime.slave_targets_by_label.get(label_id, {}),
                source_value,
            )

    async def _async_sync_targets(
        self, targets: dict[str, bool], source_value: int | bool
    ) -> None:
        """Send the current IHC value to every qualified target endpoint."""
        for entity_id, supports_brightness in targets.items():
            state = self.hass.states.get(entity_id)
            if state is None or state.state in {"unknown", "unavailable"}:
                continue
            domain = entity_id.partition(".")[0]
            if self._is_dimmable and supports_brightness and domain == "light":
                level = int(source_value)
                if level == 0:
                    if state.state != "off":
                        await self.hass.services.async_call(
                            domain,
                            "turn_off",
                            {ATTR_ENTITY_ID: entity_id},
                            blocking=False,
                        )
                else:
                    brightness = ihc_level_to_brightness(level)
                    if (
                        state.state != "on"
                        or state.attributes.get(ATTR_BRIGHTNESS) != brightness
                    ):
                        await self.hass.services.async_call(
                            domain,
                            "turn_on",
                            {ATTR_ENTITY_ID: entity_id, ATTR_BRIGHTNESS: brightness},
                            blocking=False,
                        )
                continue

            desired_on = bool(source_value)
            if (state.state == "on") == desired_on:
                continue
            await self.hass.services.async_call(
                domain,
                "turn_on" if desired_on else "turn_off",
                {ATTR_ENTITY_ID: entity_id},
                blocking=False,
            )


def _source_level(value: object) -> int | None:
    """Normalize a numeric IHC light-level output to its native 0–100 scale."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return max(0, min(100, round(value)))
    return None
