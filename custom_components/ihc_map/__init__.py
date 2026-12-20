"""Home Assistant setup for IHC Map."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from ihcsdk.ihccontroller import IHCController

from .const import CONF_SCHEME, DOMAIN
from .controller import (
    ControllerAuthenticationError,
    ControllerProjectError,
    IHCLocation,
    connect_and_fetch_locations,
    controller_url,
)

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class IHCMapRuntimeData:
    """Connection and project data owned by one config entry."""

    controller: IHCController
    locations: tuple[IHCLocation, ...]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up the integration from YAML (not supported)."""
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Connect to the configured controller and load its active project."""
    try:
        url = controller_url(entry.data["host"], entry.data[CONF_SCHEME])
        controller, locations = await hass.async_add_executor_job(
            connect_and_fetch_locations,
            url,
            entry.data["username"],
            entry.data["password"],
        )
    except (ControllerAuthenticationError, ControllerProjectError) as err:
        raise ConfigEntryNotReady("Unable to read the running IHC project") from err
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("IHC controller setup failed", exc_info=err)
        raise ConfigEntryNotReady("Unable to connect to the IHC controller") from err

    entry.runtime_data = IHCMapRuntimeData(controller, locations)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Close the config entry's controller session."""
    await hass.async_add_executor_job(entry.runtime_data.controller.disconnect, 5)
    return True
