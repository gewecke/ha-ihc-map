"""Home Assistant setup for IHC Map."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from ihcsdk.ihccontroller import IHCController

from .const import CONF_AREA_MAPPINGS, DOMAIN
from .controller import (
    ControllerAuthenticationError,
    ControllerProjectError,
    IHCRunningProject,
    connect_and_fetch_project,
    controller_url,
    project_entry_title,
)

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class IHCMapRuntimeData:
    """Connection and project data owned by one config entry."""

    controller: IHCController
    project: IHCRunningProject
    controller_device_id: str


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up the integration from YAML (not supported)."""
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Connect to the configured controller and load its active project."""
    try:
        url = controller_url(entry.data["host"])
        controller, project = await hass.async_add_executor_job(
            connect_and_fetch_project,
            url,
            entry.data["username"],
            entry.data["password"],
        )
    except (ControllerAuthenticationError, ControllerProjectError) as err:
        raise ConfigEntryNotReady("Unable to read the running IHC project") from err
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("IHC controller setup failed", exc_info=err)
        raise ConfigEntryNotReady("Unable to connect to the IHC controller") from err

    title = project_entry_title(project, entry.data["host"])
    if entry.title != title:
        hass.config_entries.async_update_entry(entry, title=title)

    device_registry = dr.async_get(hass)
    controller_device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"controller_{entry.unique_id or entry.entry_id}")},
        manufacturer="IHC Map",
        model="IHC Controller",
        name=title,
    )
    area_mappings = entry.options.get(CONF_AREA_MAPPINGS, {})

    for location in project.locations:
        area_id = area_mappings.get(location.id)
        for element in location.elements:
            element_name = (
                f"Function Block: {element.model} — {element.name}"
                if element.kind == "function_block"
                else element.name
            )
            element_device = device_registry.async_get_or_create(
                config_entry_id=entry.entry_id,
                identifiers={
                    (
                        DOMAIN,
                        f"element_{location.id}_{element.kind}_{element.id.lower()}",
                    )
                },
                manufacturer="IHC Map",
                model=element.model,
                model_id=element.product_identifier,
                name=f"[{location.name}] {element_name}",
                via_device_id=controller_device.id,
            )
            if element_device.area_id != area_id:
                device_registry.async_update_device(
                    element_device.id, area_id=area_id
                )

    entry.runtime_data = IHCMapRuntimeData(
        controller, project, controller_device.id
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Close the config entry's controller session."""
    await hass.async_add_executor_job(entry.runtime_data.controller.disconnect, 5)
    return True
