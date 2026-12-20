"""Config flow for IHC Map."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers import area_registry, selector

from .const import CONF_AREA_MAPPINGS, CONF_SCHEME, DEFAULT_SCHEME, DOMAIN
from .controller import (
    ControllerAuthenticationError,
    ControllerProjectError,
    IHCLocation,
    InvalidControllerHost,
    connect_and_fetch_locations,
    controller_url,
)


class IHCMapConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure an IHC controller and map its locations to HA areas."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the setup flow."""
        self._data: dict[str, str] = {}
        self._locations: tuple[IHCLocation, ...] = ()
        self._location_fields: dict[str, str] = {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Connect, authenticate, and read the running project."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                url = controller_url(user_input[CONF_HOST], user_input[CONF_SCHEME])
                controller, locations = await self.hass.async_add_executor_job(
                    connect_and_fetch_locations,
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
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(urlsplit(url).netloc.lower())
                self._abort_if_unique_id_configured()
                self._locations = locations
                self._data = {
                    CONF_HOST: user_input[CONF_HOST].strip(),
                    CONF_SCHEME: user_input[CONF_SCHEME],
                    CONF_USERNAME: user_input[CONF_USERNAME],
                    CONF_PASSWORD: user_input[CONF_PASSWORD],
                }
                return await self.async_step_map_locations()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST): str,
                    vol.Required(CONF_SCHEME, default=DEFAULT_SCHEME): vol.In(
                        {"https": "HTTPS", "http": "HTTP"}
                    ),
                    vol.Required(CONF_USERNAME): str,
                    vol.Required(CONF_PASSWORD): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        )
                    ),
                }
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
                title=self._data[CONF_HOST],
                data=self._data,
                options={CONF_AREA_MAPPINGS: mappings},
            )

        areas = area_registry.async_get(self.hass).async_list_areas()
        choices = {"": "Not mapped"}
        choices.update({area.id: area.name for area in areas})
        fields: dict[vol.Marker, Any] = {}
        self._location_fields = {}

        for location in self._locations:
            field = f"{location.name} [{location.id}]"
            self._location_fields[field] = location.id
            fields[vol.Optional(field, default="")] = vol.In(choices)

        return self.async_show_form(
            step_id="map_locations",
            data_schema=vol.Schema(fields),
            description_placeholders={"location_count": str(len(self._locations))},
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Return the mapping options flow."""
        return IHCMapOptionsFlow(config_entry)


class IHCMapOptionsFlow(config_entries.OptionsFlow):
    """Edit location-to-area mappings after setup."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        """Initialize the options flow."""
        self.config_entry = config_entry
        self._locations: tuple[IHCLocation, ...] = ()
        self._location_fields: dict[str, str] = {}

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
            return self.async_create_entry(
                title="",
                data={CONF_AREA_MAPPINGS: mappings},
            )

        errors: dict[str, str] = {}
        try:
            url = controller_url(
                self.config_entry.data[CONF_HOST],
                self.config_entry.data[CONF_SCHEME],
            )
            controller, self._locations = await self.hass.async_add_executor_job(
                connect_and_fetch_locations,
                url,
                self.config_entry.data[CONF_USERNAME],
                self.config_entry.data[CONF_PASSWORD],
            )
            await self.hass.async_add_executor_job(controller.disconnect, 5)
        except (
            InvalidControllerHost,
            ControllerAuthenticationError,
            ControllerProjectError,
        ):
            errors["base"] = "cannot_connect"
            runtime_data = getattr(self.config_entry, "runtime_data", None)
            self._locations = getattr(runtime_data, "locations", ())
        except Exception:  # noqa: BLE001
            errors["base"] = "cannot_connect"
            runtime_data = getattr(self.config_entry, "runtime_data", None)
            self._locations = getattr(runtime_data, "locations", ())

        areas = area_registry.async_get(self.hass).async_list_areas()
        choices = {"": "Not mapped"}
        choices.update({area.id: area.name for area in areas})
        current_mappings = self.config_entry.options.get(CONF_AREA_MAPPINGS, {})
        fields: dict[vol.Marker, Any] = {}
        self._location_fields = {}

        for location in self._locations:
            field = f"{location.name} [{location.id}]"
            self._location_fields[field] = location.id
            default_area = current_mappings.get(location.id, "")
            if default_area not in choices:
                default_area = ""
            fields[
                vol.Optional(field, default=default_area)
            ] = vol.In(choices)

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(fields),
            errors=errors,
            description_placeholders={"location_count": str(len(self._locations))},
        )
