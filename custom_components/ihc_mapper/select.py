"""Function-block enum and weekday configuration entities."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import IHCMapRuntimeData
from .const import DOMAIN
from .controller import IHCFunctionBlockSetting
from .fb_settings import write_function_block_setting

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
