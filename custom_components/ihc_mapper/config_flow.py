"""Config flow for IHC Mapper."""

from __future__ import annotations

import logging
import unicodedata
from typing import Any
from urllib.parse import urlsplit

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers import area_registry, selector

from .const import (
    CONF_AREA_MAPPINGS,
    CONF_FUNCTION_BLOCK_LIGHT_TARGETS,
    CONF_FUNCTION_BLOCK_ROLE_OVERRIDES,
    CONF_PRODUCT_ENTITY_OVERRIDES,
    DOMAIN,
)
from .controller import (
    ControllerAuthenticationError,
    ControllerProjectError,
    IHCLocation,
    IHCRunningProject,
    InvalidControllerHost,
    connect_and_fetch_project,
    controller_url,
    project_entry_title,
)

_LOGGER = logging.getLogger(__name__)


def _normalized_area_name(name: str) -> str:
    """Casefold names, remove accents, and discard non-letter characters."""
    decomposed_name = unicodedata.normalize("NFKD", name.casefold())
    return "".join(
        character
        for character in decomposed_name
        if not unicodedata.category(character).startswith("M")
        and character.isalpha()
    )


def _matching_area_id(location_name: str, areas: list[Any]) -> str:
    """Return the ID of the sole area matching a normalized location name."""
    normalized_location_name = _normalized_area_name(location_name)
    if not normalized_location_name:
        return ""

    matching_area_ids = [
        area.id
        for area in areas
        if _normalized_area_name(area.name) == normalized_location_name
    ]
    return matching_area_ids[0] if len(matching_area_ids) == 1 else ""


def _location_field_label(name: str, used_fields: dict[str, str]) -> str:
    """Return a readable unique label for a location mapping selector."""
    label = f"{name} - Map to:"
    occurrence = 2
    while label in used_fields:
        label = f"{name} ({occurrence}) - Map to:"
        occurrence += 1
    return label


class IHCMapConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure an IHC controller and map its locations to HA areas."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the setup flow."""
        self._data: dict[str, str] = {}
        self._project: IHCRunningProject | None = None
        self._location_fields: dict[str, str] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Connect, authenticate, and read the running project."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                url = controller_url(user_input[CONF_HOST])
                controller, project = await self.hass.async_add_executor_job(
                    connect_and_fetch_project,
                    url,
                    user_input[CONF_USERNAME],
                    user_input[CONF_PASSWORD],
                )
                await self.hass.async_add_executor_job(controller.disconnect, 5)
            except InvalidControllerHost:
                errors["base"] = "invalid_host"
            except ControllerAuthenticationError:
                errors["base"] = "invalid_auth"
            except ControllerProjectError:
                errors["base"] = "invalid_project"
            except Exception:  # noqa: BLE001
                _LOGGER.exception(
                    "Unexpected error while configuring the IHC controller"
                )
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(urlsplit(url).netloc.lower())
                self._abort_if_unique_id_configured()
                self._project = project
                self._data = {
                    CONF_HOST: url,
                    CONF_USERNAME: user_input[CONF_USERNAME],
                    CONF_PASSWORD: user_input[CONF_PASSWORD],
                }
                return await self.async_step_map_locations()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST): str,
                    vol.Required(CONF_USERNAME, default="admin"): str,
                    vol.Required(CONF_PASSWORD, default="admin"): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        )
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Change the controller URL or credentials for this entry."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                url = controller_url(user_input[CONF_HOST])
                password = (
                    user_input.get(CONF_PASSWORD)
                    or entry.data.get(CONF_PASSWORD)
                    or "admin"
                )
                controller, project = await self.hass.async_add_executor_job(
                    connect_and_fetch_project,
                    url,
                    user_input[CONF_USERNAME],
                    password,
                )
                await self.hass.async_add_executor_job(controller.disconnect, 5)
            except InvalidControllerHost:
                errors["base"] = "invalid_host"
            except ControllerAuthenticationError:
                errors["base"] = "invalid_auth"
            except ControllerProjectError:
                errors["base"] = "invalid_project"
            except Exception:  # noqa: BLE001
                _LOGGER.exception(
                    "Unexpected error while reconfiguring the IHC controller"
                )
                errors["base"] = "cannot_connect"
            else:
                unique_id = urlsplit(url).netloc.lower()
                duplicate = self.hass.config_entries.async_entry_for_domain_unique_id(
                    DOMAIN, unique_id
                )
                if duplicate is not None and duplicate.entry_id != entry.entry_id:
                    errors["base"] = "already_configured"
                else:
                    return self.async_update_reload_and_abort(
                        entry,
                        unique_id=unique_id,
                        title=project_entry_title(project, url),
                        data={
                            CONF_HOST: url,
                            CONF_USERNAME: user_input[CONF_USERNAME],
                            CONF_PASSWORD: password,
                        },
                    )

        password_field = (
            vol.Optional(CONF_PASSWORD)
            if entry.data.get(CONF_PASSWORD)
            else vol.Optional(CONF_PASSWORD, default="admin")
        )
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): str,
                vol.Required(
                    CONF_USERNAME,
                    default=entry.data.get(CONF_USERNAME) or "admin",
                ): str,
                password_field: selector.TextSelector(
                    selector.TextSelectorConfig(
                        type=selector.TextSelectorType.PASSWORD
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                schema,
                {
                    CONF_HOST: entry.data[CONF_HOST],
                    CONF_USERNAME: entry.data.get(CONF_USERNAME) or "admin",
                },
            ),
            errors=errors,
        )

    async def async_step_map_locations(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Map discovered IHC locations to existing Home Assistant areas."""
        if user_input is not None:
            mappings = {
                location_id: user_input[field]
                for field, location_id in self._location_fields.items()
                if user_input.get(field)
            }
            return self.async_create_entry(
                title=project_entry_title(self._project, self._data[CONF_HOST]),
                data=self._data,
                options={CONF_AREA_MAPPINGS: mappings},
            )

        areas = area_registry.async_get(self.hass).async_list_areas()
        choices = {"": "Not mapped"}
        choices.update({area.id: area.name for area in areas})
        fields: dict[vol.Marker, Any] = {}
        self._location_fields = {}

        locations = self._project.locations if self._project else ()
        for location in locations:
            field = _location_field_label(location.name, self._location_fields)
            self._location_fields[field] = location.id
            default_area = _matching_area_id(location.name, areas)
            fields[vol.Optional(field, default=default_area)] = vol.In(choices)

        return self.async_show_form(
            step_id="map_locations",
            data_schema=vol.Schema(fields),
            description_placeholders={
                "location_count": str(len(locations))
            },
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Return the mapping options flow."""
        return IHCMapOptionsFlow()


class IHCMapOptionsFlow(config_entries.OptionsFlow):
    """Edit location-to-area mappings after setup."""

    def __init__(self) -> None:
        """Initialize the options flow."""
        self._locations: tuple[IHCLocation, ...] = ()
        self._elements = ()
        self._location_fields: dict[str, str] = {}
        self._product_type_fields: dict[str, str] = {}

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Refresh locations and show the mapping form."""
        if user_input is not None:
            mappings = {
                location_id: user_input[field]
                for field, location_id in self._location_fields.items()
                if user_input.get(field)
            }
            overrides = dict(
                self.config_entry.options.get(CONF_PRODUCT_ENTITY_OVERRIDES, {})
            )
            for field, element_id in self._product_type_fields.items():
                selected = user_input.get(field, "")
                if selected in {"light", "switch"}:
                    overrides[element_id] = selected
                else:
                    overrides.pop(element_id, None)
            return self.async_create_entry(
                title="",
                data={
                    CONF_AREA_MAPPINGS: mappings,
                    CONF_PRODUCT_ENTITY_OVERRIDES: overrides,
                    CONF_FUNCTION_BLOCK_ROLE_OVERRIDES: self.config_entry.options.get(
                        CONF_FUNCTION_BLOCK_ROLE_OVERRIDES, {}
                    ),
                    CONF_FUNCTION_BLOCK_LIGHT_TARGETS: self.config_entry.options.get(
                        CONF_FUNCTION_BLOCK_LIGHT_TARGETS, {}
                    ),
                },
            )

        errors: dict[str, str] = {}
        try:
            url = controller_url(self.config_entry.data[CONF_HOST])
            controller, project = await self.hass.async_add_executor_job(
                connect_and_fetch_project,
                url,
                self.config_entry.data[CONF_USERNAME],
                self.config_entry.data[CONF_PASSWORD],
            )
            await self.hass.async_add_executor_job(controller.disconnect, 5)
            self._locations = project.locations
            self._elements = tuple(
                element
                for location in project.locations
                for element in location.elements
            )
        except (
            InvalidControllerHost,
            ControllerAuthenticationError,
            ControllerProjectError,
        ):
            errors["base"] = "cannot_connect"
            runtime_data = getattr(self.config_entry, "runtime_data", None)
            project = getattr(runtime_data, "project", None)
            self._locations = getattr(project, "locations", ())
            self._elements = tuple(
                element
                for location in self._locations
                for element in location.elements
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Unexpected error while loading IHC location mappings")
            errors["base"] = "cannot_connect"
            runtime_data = getattr(self.config_entry, "runtime_data", None)
            project = getattr(runtime_data, "project", None)
            self._locations = getattr(project, "locations", ())

        areas = area_registry.async_get(self.hass).async_list_areas()
        choices = {"": "Not mapped"}
        choices.update({area.id: area.name for area in areas})
        current_mappings = self.config_entry.options.get(CONF_AREA_MAPPINGS, {})
        current_overrides = self.config_entry.options.get(
            CONF_PRODUCT_ENTITY_OVERRIDES, {}
        )
        fields: dict[vol.Marker, Any] = {}
        self._location_fields = {}
        self._product_type_fields = {}

        for location in self._locations:
            field = _location_field_label(location.name, self._location_fields)
            self._location_fields[field] = location.id
            default_area = current_mappings.get(location.id, "")
            if default_area not in choices:
                default_area = ""
            fields[
                vol.Optional(field, default=default_area)
            ] = vol.In(choices)

        entity_type_choices = {
            "": "Use HCS preference or product catalogue",
            "light": "Light",
            "switch": "Switch",
        }
        used_product_labels: dict[str, str] = {}
        for element in self._elements:
            if not element.entity_type_preference_eligible:
                continue
            field = f"{element.name} [{element.id}] - Represent as:"
            if field in used_product_labels:
                field = f"{element.name} [{element.id}] - Represent as ({element.id}):"
            used_product_labels[field] = str(element.id)
            self._product_type_fields[field] = str(element.id)
            selected = current_overrides.get(str(element.id), "")
            if selected not in {"light", "switch"}:
                selected = ""
            fields[vol.Optional(field, default=selected)] = vol.In(
                entity_type_choices
            )

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(fields),
            errors=errors,
            description_placeholders={"location_count": str(len(self._locations))},
        )
