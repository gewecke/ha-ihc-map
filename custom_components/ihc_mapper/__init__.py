"""Home Assistant setup for IHC Mapper."""

from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import timedelta
from math import isfinite
from time import monotonic
from typing import Any, Callable
from urllib.parse import urlsplit

import voluptuous as vol

from homeassistant.config import async_hass_config_yaml
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import EVENT_CALL_SERVICE, Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from ihcsdk.ihccontroller import IHCController

from .const import (
    BINARY_SENSOR_PRODUCT_IDS,
    BUTTON_PRODUCT_IDS,
    CONF_AREA_MAPPINGS,
    CONF_SLAVE_LABEL_TARGETS,
    CONF_FUNCTION_BLOCK_ROLE_OVERRIDES,
    CONF_PRODUCT_ENTITY_OVERRIDES,
    DOMAIN,
    LIGHT_PRODUCT_IDS,
    MEASUREMENT_PRODUCT_IDS,
)
from .controller import (
    ControllerAuthenticationError,
    ControllerProjectError,
    IHCWirelessStatus,
    IHCRunningProject,
    connect_and_fetch_project,
    controller_url,
    project_entry_title,
    read_controller_time_settings,
    read_wireless_statuses,
)
from .yaml_overrides import controller_yaml_config
from .yaml_repairs import resolve_and_report_yaml_overrides
from .yaml_schema import validate_yaml_config
from .yaml_native import compile_native_yaml
from .fb_settings import read_function_block_settings
from .coordinator import read_runtime_values
from .visibility import (
    controller_visibility_defaults,
    light_function_block_visibility_defaults,
    entity_visibility_default,
    unlinked_function_block_role_defaults,
    disabled_by_default_entity_unique_ids,
    function_block_output_is_binary_state,
    hidden_function_block_entity_unique_ids,
    keypress_button_unique_ids,
)
from .traffic import IHCControllerTrafficProxy, IHCResourceTraffic
from .metadata import (
    ProjectMetadataIndex,
    controller_defaults,
    merge_controller_defaults,
    has_hcs_metadata,
    referenced_role_settings,
    resolve_project_roles,
    resolve_function_block_light_outputs,
)

CONFIG_SCHEMA = vol.Schema(
    {vol.Optional(DOMAIN): validate_yaml_config}, extra=vol.ALLOW_EXTRA
)

_LOGGER = logging.getLogger(__name__)


def _hardware_revision_label(revision: str | None) -> str | None:
    """Add the matching IHC Visual generation to known hardware revisions."""
    if not revision or not revision.strip():
        return None

    revision = revision.strip()
    major_revision = revision.partition(".")[0]
    visual_generation = {
        "6": "IHC Visual 2",
        "7": "IHC Visual 3",
    }.get(major_revision)
    if visual_generation is None:
        return revision
    return f"{revision} ({visual_generation})"
PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.DATE,
    Platform.EVENT,
    Platform.LIGHT,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TIME,
    Platform.SIREN,
    Platform.VALVE,
    Platform.FAN,
]


def _log_ihc_light_service_call(event: Event, entity_ids: frozenset[str]) -> None:
    """Log when HA dispatches a service call to an IHC light."""
    if event.data.get("domain") != "light":
        return
    service = event.data.get("service")
    if service not in {"turn_on", "turn_off"}:
        return
    service_data = event.data.get("service_data", {})
    target = (
        service_data.get("entity_id") if isinstance(service_data, dict) else None
    )
    if isinstance(target, str):
        targets = (target,)
    elif isinstance(target, (list, tuple)):
        targets = target
    else:
        return
    event_time = dt_util.as_local(event.time_fired).isoformat(timespec="milliseconds")
    for entity_id in targets:
        if isinstance(entity_id, str) and entity_id in entity_ids:
            _LOGGER.debug(
                "HA light service event fired at %s: %s for %s",
                event_time,
                service,
                entity_id,
            )


@dataclass(slots=True)
class IHCMapRuntimeData:
    """Connection and project data owned by one config entry."""

    controller: IHCController
    project: IHCRunningProject
    controller_device_id: str
    controller_info: dict[str, str]
    wireless_coordinator: DataUpdateCoordinator[dict[int, IHCWirelessStatus]]
    output_coordinator: DataUpdateCoordinator[dict[int, bool | int | float | str]]
    input_coordinator: DataUpdateCoordinator[dict[int, bool | int | float | str]]
    settings_coordinator: DataUpdateCoordinator[
        dict[int, bool | int | float | str]
    ]
    traffic_coordinator: DataUpdateCoordinator[dict[str, int]]
    function_block_roles: dict[int, str]
    role_setting_ids: set[int]
    function_block_role_overrides: dict[int, str]
    product_entity_overrides: dict[int, str]
    slave_label_targets: dict[int, str]
    function_block_light_outputs: set[int]
    controller_write_executor: ThreadPoolExecutor
    yaml_visibility: dict[str, bool] = field(default_factory=dict)
    unlinked_role_defaults: dict[int, str] = field(default_factory=dict)
    controller_visibility: dict[tuple[str | None, str], bool] = field(default_factory=dict)
    slave_targets_by_label: dict[str, dict[str, str]] = field(default_factory=dict)
    slave_label_manager: Any = None
    hcs_controller_defaults_applied: bool = False
    hcs_metadata_detected: bool = False
    hcs_product_preferences_applied: bool = False
    hcs_function_block_roles: dict[int, str] = field(default_factory=dict)

    async def async_refresh_setting(self, setting_id: int) -> None:
        """Read back one setting after a Home Assistant write."""
        values = await self.settings_coordinator.hass.async_add_executor_job(
            read_function_block_settings, self.controller, {setting_id}
        )
        data = dict(self.settings_coordinator.data or {})
        data.pop(setting_id, None)
        data.update(values)
        self.settings_coordinator.async_set_updated_data(data)

    async def async_controller_write(
        self, operation: Callable[..., Any], *args: Any
    ) -> Any:
        """Run controller writes on a dedicated ordered worker."""
        queued_at = monotonic()
        operation_name = getattr(operation, "__name__", type(operation).__name__)
        resource_id = next(
            (
                value
                for value in args
                if isinstance(value, int) and not isinstance(value, bool)
            ),
            None,
        )
        if resource_id is None:
            resource_id = next(
                (
                    value
                    for argument in args
                    if isinstance(
                        value := getattr(argument, "id", None), int
                    )
                    and not isinstance(value, bool)
                ),
                None,
            )
        target = (
            f"resource {resource_id}" if resource_id is not None else "resource"
        )
        _LOGGER.debug(
            "Submitting IHC controller write %s for %s",
            operation_name,
            target,
        )

        def invoke() -> Any:
            started_at = monotonic()
            _LOGGER.debug(
                "IHC controller write %s for %s started after %.3f s in the command queue",
                operation_name,
                target,
                started_at - queued_at,
            )
            try:
                result = operation(*args)
            except Exception:
                _LOGGER.exception(
                    "IHC controller write %s for %s failed", operation_name, target
                )
                raise
            _LOGGER.debug(
                "IHC controller write %s for %s completed in %.3f s",
                operation_name,
                target,
                monotonic() - started_at,
            )
            return result

        return await asyncio.get_running_loop().run_in_executor(
            self.controller_write_executor, invoke
        )

    @property
    def hcs_metadata_status(self) -> str:
        """Summarize whether detected HCS metadata currently affects Mapper."""
        if self.hcs_controller_defaults_applied or self.hcs_product_preferences_applied or any(
            resource_id not in self.function_block_role_overrides
            for resource_id in self.hcs_function_block_roles
        ) or any(
            self.function_block_role_overrides.get(
                resource_id, self.function_block_roles.get(resource_id, "state")
            )
            != "pulse"
            for resource_id in self.function_block_light_outputs
        ):
            return "Applied"
        return "Detected" if self.hcs_metadata_detected else "Not present"

    def function_block_output_is_light(self, resource) -> bool:
        """Resolve HCS-selected binary lights and native light-level outputs."""
        return resource.resource_type == "resource_light_level" or (
            resource.id in self.function_block_light_outputs
            and self.function_block_roles.get(resource.id, "state") != "pulse"
        )

    def function_block_light_is_main(self, element, resource) -> bool:
        """Use the same main-light selection for lights and their selectors."""
        if resource.id in self.function_block_light_outputs and self.function_block_output_is_light(resource):
            return True
        if resource.resource_type != "resource_light_level":
            return False
        return (
            not any(
                candidate.id in self.function_block_light_outputs
                and self.function_block_output_is_light(candidate)
                for candidate in element.function_block_resources
            )
            and sum(
                candidate.direction == "outputs"
                and candidate.resource_type == "resource_light_level"
                for candidate in element.function_block_resources
            ) == 1
        )

    def product_output_is_light(self, element, output) -> bool:
        """Resolve one output's HA domain without changing native dimmers."""
        product_id = (element.product_identifier or "").lower()
        is_preference_eligible_output = (
            element.entity_type_preference_eligible
            and output.resource_type in {"dataline_output", "airlink_relay"}
        )
        if is_preference_eligible_output:
            local = self.product_entity_overrides.get(element.id)
            if local in {"light", "switch"}:
                return local == "light"
            if element.preferred_entity_type in {"light", "switch"}:
                return element.preferred_entity_type == "light"
        return product_id in LIGHT_PRODUCT_IDS


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register IHC Mapper developer actions."""
    hass.data[f"{DOMAIN}_yaml"] = config.get(DOMAIN, {})
    hass.data[f"{DOMAIN}_yaml_loaded_entries"] = set()

    async def async_apply_visibility_rules(call: ServiceCall) -> None:
        """Reapply current visibility and enablement defaults to existing entities."""
        hidden_unique_ids_by_entry: dict[str, set[str]] = {}
        disabled_unique_ids_by_entry: dict[str, set[str]] = {}
        visibility_by_entry: dict[str, dict[str, bool]] = {}
        defaults_by_entry: dict[str, dict[tuple[str | None, str], bool]] = {}
        for config_entry in hass.config_entries.async_entries(DOMAIN):
            runtime = getattr(config_entry, "runtime_data", None)
            if isinstance(runtime, IHCMapRuntimeData):
                visibility_by_entry[config_entry.entry_id] = runtime.yaml_visibility
                defaults_by_entry[config_entry.entry_id] = runtime.controller_visibility
                hidden_unique_ids_by_entry[config_entry.entry_id] = (
                    hidden_function_block_entity_unique_ids(runtime.project)
                    | keypress_button_unique_ids(
                        runtime.project, runtime.function_block_roles
                    )
                )
                disabled_unique_ids_by_entry[config_entry.entry_id] = (
                    disabled_by_default_entity_unique_ids(runtime.project)
                )

        entity_registry = er.async_get(hass)
        updated = 0
        disabled_state_changed: set[str] = set()

        for entity in tuple(entity_registry.entities.values()):
            if entity.platform != DOMAIN or entity.config_entry_id is None:
                continue
            hidden_unique_ids = hidden_unique_ids_by_entry.get(entity.config_entry_id)
            disabled_unique_ids = disabled_unique_ids_by_entry.get(entity.config_entry_id)
            if hidden_unique_ids is None or disabled_unique_ids is None:
                continue

            is_wireless_battery_status = (
                entity.unique_id.startswith("ihc_battery_")
                and entity.unique_id.removeprefix("ihc_battery_").isdecimal()
            )
            hidden_by = (
                er.RegistryEntryHider.INTEGRATION
                if entity.domain == Platform.EVENT
                or entity.unique_id in hidden_unique_ids
                or is_wireless_battery_status
                else None
            )
            visible_override = visibility_by_entry.get(entity.config_entry_id, {}).get(entity.unique_id)
            if visible_override is None:
                visible_override = entity_visibility_default(entity, defaults_by_entry.get(entity.config_entry_id, {}))
            if visible_override is not None:
                hidden_by = None if visible_override else er.RegistryEntryHider.INTEGRATION
            disabled_by = (
                er.RegistryEntryDisabler.INTEGRATION
                if entity.unique_id in disabled_unique_ids
                else None
            )
            if entity.hidden_by == hidden_by and entity.disabled_by == disabled_by:
                continue

            entity_registry.async_update_entity(
                entity.entity_id,
                hidden_by=hidden_by,
                disabled_by=disabled_by,
            )
            if entity.disabled_by != disabled_by:
                disabled_state_changed.add(entity.config_entry_id)
            updated += 1

        _LOGGER.info(
            "Applied IHC Mapper visibility and enablement defaults to %s entity registry entries",
            updated,
        )
        for entry_id in disabled_state_changed:
            await hass.config_entries.async_reload(entry_id)

    hass.services.async_register(
        DOMAIN,
        "apply_visibility_rules",
        async_apply_visibility_rules,
    )
    return True


async def _async_reload_yaml(hass: HomeAssistant) -> None:
    """Load and validate Mapper's YAML using Home Assistant's YAML loader."""
    try:
        config = await async_hass_config_yaml(hass)
        overrides = validate_yaml_config(config.get(DOMAIN, {}))
    except Exception:  # noqa: BLE001
        _LOGGER.exception(
            "Unable to reload IHC Mapper YAML; retaining the last valid overrides"
        )
        return
    hass.data[f"{DOMAIN}_yaml"] = overrides


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Connect to the configured controller and load its active project."""
    loaded_entries = hass.data.setdefault(f"{DOMAIN}_yaml_loaded_entries", set())
    if entry.entry_id in loaded_entries:
        await _async_reload_yaml(hass)
    setup_started = phase_started = monotonic()

    def mark_phase(phase: str) -> None:
        nonlocal phase_started
        now = monotonic()
        _LOGGER.debug(
            "IHC Mapper setup phase %s took %.3f s (total %.3f s)",
            phase, now - phase_started, now - setup_started,
        )
        phase_started = now

    try:
        url = controller_url(entry.data["host"])
        controller, project = await hass.async_add_executor_job(
            connect_and_fetch_project,
            url,
            entry.data["username"],
            entry.data["password"],
        )
    except ControllerAuthenticationError as err:
        _LOGGER.error("IHC controller authentication failed during setup")
        raise ConfigEntryNotReady("Unable to authenticate with the IHC controller") from err
    except ControllerProjectError as err:
        _LOGGER.error("Unable to parse the running IHC project during setup")
        raise ConfigEntryNotReady("Unable to read the running IHC project") from err
    except Exception as err:  # noqa: BLE001
        _LOGGER.exception("Unexpected error while connecting to the IHC controller")
        raise ConfigEntryNotReady("Unable to connect to the IHC controller") from err

    mark_phase("connect and download project")
    traffic_stats = IHCResourceTraffic()
    controller = IHCControllerTrafficProxy(controller, traffic_stats)

    title = project_entry_title(project, entry.data["host"])
    if entry.title != title:
        hass.config_entries.async_update_entry(entry, title=title)

    try:
        controller_info_result = await hass.async_add_executor_job(
            controller.client.get_system_info
        )
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Unable to read IHC controller system information")
        controller_info_result = False

    controller_info: dict[str, str] = {}
    if isinstance(controller_info_result, dict):
        controller_info = {
            str(key): str(value)
            for key, value in controller_info_result.items()
            if value is not None
        }
    else:
        _LOGGER.warning("IHC controller did not return system information")

    try:
        controller_info.update(
            await hass.async_add_executor_job(
                read_controller_time_settings, controller
            )
        )
    except Exception:  # noqa: BLE001
        _LOGGER.exception("Unable to read IHC controller time settings")

    mark_phase("controller information")
    controller_serial = controller_info.get("serial_number")
    controller_ip = urlsplit(url).hostname or url
    controller_info["ip_address"] = controller_ip
    device_registry = dr.async_get(hass)
    controller_device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"controller_{entry.unique_id or entry.entry_id}")},
        manufacturer=controller_info.get("brand") or "IHC",
        model="IHC Controller",
        name=(
            f"IHC Controller: {controller_serial or 'Unknown'} "
            f"@{controller_ip}"
        ),
        serial_number=controller_serial,
        sw_version=controller_info.get("version"),
        hw_version=_hardware_revision_label(controller_info.get("hw_revision")),
        configuration_url=url,
    )

    area_mappings = entry.options.get(CONF_AREA_MAPPINGS, {})

    for location in project.locations:
        area_id = area_mappings.get(location.id)
        for element in location.elements:
            device_kind = (
                "functionblock" if element.kind == "function_block" else "product"
            )
            element_model = (
                f"Function Block: {element.model}"
                if element.kind == "function_block"
                else element.model
            )
            element_device = device_registry.async_get_or_create(
                config_entry_id=entry.entry_id,
                identifiers={
                    (
                        DOMAIN,
                        f"ihc_{device_kind}_{element.id}",
                    )
                },
                manufacturer="IHC Mapper",
                model=element_model,
                model_id=element.product_identifier,
                name=element.name,
                serial_number=str(element.id),
                via_device_id=controller_device.id,
            )
            if element_device.area_id != area_id:
                device_registry.async_update_device(
                    element_device.id, area_id=area_id
                )

    mark_phase("device registry")
    output_ids = {
        output.id
        for location in project.locations
        for element in location.elements
        if element.kind == "product"
        for output in element.outputs
    }
    output_ids.update(
        resource.id
        for location in project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "outputs"
    )
    input_ids = {
        input_resource.id
        for location in project.locations
        for element in location.elements
        if element.kind == "product"
        and (element.product_identifier or "").lower() in (
            BUTTON_PRODUCT_IDS | BINARY_SENSOR_PRODUCT_IDS | MEASUREMENT_PRODUCT_IDS
        )
        for input_resource in element.inputs
    }
    input_ids.update(
        resource.id
        for location in project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "inputs"
    )

    private_ids = {
        resource.id
        for location in project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_private_variables
    }

    output_ids = _enabled_resource_ids(
        hass, entry, output_ids, "ihc_output_", default_enabled=True
    )
    input_ids = _enabled_resource_ids(
        hass,
        entry,
        input_ids,
        "ihc_input_",
        suffixes=("", "_events"),
        default_enabled=True,
    )
    private_ids = _enabled_resource_ids(
        hass, entry, private_ids, "ihc_private_", default_enabled=False
    )
    input_ids.update(private_ids)
    metadata_index = (
        ProjectMetadataIndex(project.metadata_xml)
        if project.metadata_xml is not None
        else None
    )
    yaml_config = controller_yaml_config(
        hass.data.get(f"{DOMAIN}_yaml", {}),
        controller_info.get("serial_number"),
        len(hass.config_entries.async_entries(DOMAIN)) == 1,
        project_id1=project.id1,
        controller_ip=controller_ip,
    )
    _, _, yaml_setting_ids, _ = compile_native_yaml(project, yaml_config, {})
    role_setting_ids: set[int] = set()
    if project.metadata_xml is not None:
        for block in project.function_block_xml.values():
            role_setting_ids.update(
                referenced_role_settings(project.metadata_xml, block, index=metadata_index)
            )

    settings_ids = {
        setting.id
        for location in project.locations
        for element in location.elements
        if element.kind == "function_block"
        for setting in element.function_block_settings
    }
    settings_ids = _enabled_resource_ids(
        hass, entry, settings_ids, "ihc_setting_", default_enabled=True
    )
    role_setting_ids.update(yaml_setting_ids)
    settings_ids.update(role_setting_ids)

    wireless_serials = {
        element.wireless_serial_number
        for location in project.locations
        for element in location.elements
        if element.wireless_serial_number is not None
    }

    mark_phase("resource and metadata setting discovery")

    async def async_update_wireless() -> dict[int, IHCWirelessStatus]:
        """Read controller-cached battery and signal readings."""
        try:
            return await hass.async_add_executor_job(read_wireless_statuses, controller)
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed("Unable to read IHC wireless diagnostics") from err

    wireless_coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        name=f"{DOMAIN} wireless diagnostics",
        config_entry=entry,
        always_update=False,
        update_method=async_update_wireless,
        update_interval=timedelta(seconds=60) if wireless_serials else None,
    )
    entry.async_on_unload(wireless_coordinator.async_shutdown)
    if wireless_serials:
        try:
            await wireless_coordinator.async_config_entry_first_refresh()
        except ConfigEntryNotReady:
            _LOGGER.warning("IHC wireless diagnostics are not available yet")

    mark_phase("initial wireless diagnostics")

    async def async_update_outputs() -> dict[int, bool | int | float]:
        try:
            return await hass.async_add_executor_job(
                read_runtime_values, controller, output_ids
            )
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed("Unable to read IHC product outputs") from err

    output_coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        name=f"{DOMAIN} outputs",
        config_entry=entry,
        always_update=False,
        update_method=async_update_outputs,
        # Controller notifications update states immediately. Keep a slow
        # refresh as a fallback in case the notification channel is interrupted.
        update_interval=timedelta(minutes=5),
    )
    entry.async_on_unload(output_coordinator.async_shutdown)

    try:
        initial_runtime_values = await hass.async_add_executor_job(
            read_runtime_values, controller, input_ids | output_ids
        )
    except Exception as err:  # noqa: BLE001
        _LOGGER.exception("Unable to read initial IHC runtime values")
        raise ConfigEntryNotReady("Unable to read IHC runtime values") from err

    input_snapshot = {
        resource_id: value
        for resource_id, value in initial_runtime_values.items()
        if resource_id in input_ids
    }

    async def async_update_inputs() -> dict[int, bool | int | float]:
        """Read an input snapshot if a future refresh is explicitly requested."""
        try:
            return await hass.async_add_executor_job(
                read_runtime_values, controller, input_ids
            )
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed("Unable to read IHC product inputs") from err

    input_coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        name=f"{DOMAIN} inputs",
        config_entry=entry,
        always_update=False,
        update_method=async_update_inputs,
    )
    entry.async_on_unload(input_coordinator.async_shutdown)
    input_coordinator.async_set_updated_data(input_snapshot)
    output_coordinator.async_set_updated_data(
        {
            resource_id: value
            for resource_id, value in initial_runtime_values.items()
            if resource_id in output_ids
        }
    )

    last_full_settings_read = 0.0

    mark_phase("initial runtime values")

    async def async_update_settings() -> dict[int, bool | int | float | str]:
        """Poll role settings frequently and other settings every two minutes."""
        nonlocal last_full_settings_read
        full_read = (
            not last_full_settings_read
            or monotonic() - last_full_settings_read >= 120
        )
        ids = settings_ids if full_read else role_setting_ids
        if not ids:
            return dict(settings_coordinator.data or {})
        try:
            values = await hass.async_add_executor_job(
                read_function_block_settings, controller, ids
            )
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed("Unable to read IHC function-block settings") from err
        if full_read:
            last_full_settings_read = monotonic()
            return values
        data = dict(settings_coordinator.data or {})
        for setting_id in ids:
            data.pop(setting_id, None)
        data.update(values)
        return data

    settings_coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        name=f"{DOMAIN} function-block settings",
        config_entry=entry,
        always_update=False,
        update_method=async_update_settings,
        update_interval=(
            timedelta(seconds=30 if role_setting_ids else 120) if settings_ids else None
        ),
    )
    entry.async_on_unload(settings_coordinator.async_shutdown)
    if settings_ids:
        await settings_coordinator.async_config_entry_first_refresh()


    mark_phase("initial function-block settings")

    async def async_process_output_change(
        resource_id: int, value: object
    ) -> None:
        """Publish an SDK notification on Home Assistant's event loop."""
        if not _is_numeric_runtime_value(value):
            return
        data = dict(output_coordinator.data or {})
        data[resource_id] = value
        output_coordinator.async_set_updated_data(data)

    def output_changed(resource_id: int, value: object) -> None:
        """Count and forward controller-thread notifications to Home Assistant."""
        if _is_numeric_runtime_value(value):
            traffic_stats.record("updates")
        hass.add_job(async_process_output_change, resource_id, value)

    for resource_id in output_ids:
        if not controller.add_notify_event(
            resource_id, output_changed, delayed=True
        ):
            _LOGGER.warning(
                "Unable to subscribe to IHC output resource %s", resource_id
            )

    async def async_update_traffic() -> dict[str, int]:
        """Return local resource traffic counters without contacting the controller."""
        return traffic_stats.snapshot()

    traffic_coordinator = DataUpdateCoordinator(
        hass,
        _LOGGER,
        name=f"{DOMAIN} resource traffic",
        config_entry=entry,
        always_update=False,
        update_method=async_update_traffic,
        update_interval=timedelta(seconds=30),
    )
    entry.async_on_unload(traffic_coordinator.async_shutdown)
    await traffic_coordinator.async_config_entry_first_refresh()

    mark_phase("traffic statistics")
    function_block_role_overrides = _valid_role_overrides(
        project,
        entry.options.get(CONF_FUNCTION_BLOCK_ROLE_OVERRIDES, {}),
    )
    mark_phase("validate function-block overrides")
    hcs_function_block_roles = resolve_project_roles(
        project.metadata_xml,
        project.function_block_xml,
        settings_coordinator.data or {},
        index=metadata_index,
    )
    mark_phase("resolve function-block roles")
    function_block_roles = dict(hcs_function_block_roles)
    function_block_roles.update(function_block_role_overrides)
    function_block_light_outputs = resolve_function_block_light_outputs(
        project.metadata_xml, project.function_block_xml, index=metadata_index
    )
    mark_phase("resolve light outputs")
    product_entity_overrides = _valid_product_entity_overrides(
        project,
        entry.options.get(CONF_PRODUCT_ENTITY_OVERRIDES, {}),
    )
    hcs_defaults = controller_defaults(project.metadata_xml)
    local_visibility = yaml_config.get("visibility", {})
    hcs_defaults_applied = (
        "unlinked_fb_inputs" in hcs_defaults and "unlinked_fb_inputs" not in yaml_config
    ) or any(
        key not in local_visibility
        for key in hcs_defaults.get("visibility", {})
    )
    yaml_config = merge_controller_defaults(hcs_defaults, yaml_config)
    yaml_roles, yaml_fb_types, yaml_products, yaml_visibility = (
        resolve_and_report_yaml_overrides(
            hass, entry, project, yaml_config, settings_coordinator.data or {}
        )
    )
    _, yaml_light_selections, _, _ = compile_native_yaml(
        project, yaml_config, settings_coordinator.data or {}
    )
    for location in project.locations:
        for element in location.elements:
            if element.id not in yaml_light_selections or element.kind != "function_block":
                continue
            function_block_light_outputs.difference_update(
                resource.id for resource in element.function_block_resources
            )
            selected = yaml_light_selections[element.id]
            if selected is not None:
                function_block_light_outputs.add(selected)
    function_block_role_overrides.update(yaml_roles)
    function_block_roles.update(yaml_roles)
    unlinked_role_defaults = unlinked_function_block_role_defaults(
        project, yaml_config.get("unlinked_fb_inputs")
    )
    for resource_id, role in unlinked_role_defaults.items():
        function_block_roles.setdefault(resource_id, role)
    controller_visibility = controller_visibility_defaults(
        project,
        yaml_config.get("visibility", {}).get("fb"),
        yaml_config.get("visibility", {}).get("product_keypress"),
        yaml_config.get("visibility", {}).get("fb_interlinks"),
    )
    for resource_id, entity_type in yaml_fb_types.items():
        if entity_type == "light":
            function_block_light_outputs.add(resource_id)
        else:
            function_block_light_outputs.discard(resource_id)
    product_entity_overrides.update(yaml_products)
    available_label_ids = {
        label.label_id for label in lr.async_get(hass).async_list_labels()
    }
    slave_label_targets = _valid_slave_label_targets(
        project,
        entry.options.get(CONF_SLAVE_LABEL_TARGETS, {}),
        function_block_roles,
        available_label_ids,
    )
    mark_phase("validate product and slave settings")
    entry.runtime_data = IHCMapRuntimeData(
        controller,
        project,
        controller_device.id,
        controller_info,
        wireless_coordinator,
        output_coordinator,
        input_coordinator,
        settings_coordinator,
        traffic_coordinator,
        function_block_roles,
        role_setting_ids,
        function_block_role_overrides,
        product_entity_overrides,
        slave_label_targets,
        function_block_light_outputs,
        ThreadPoolExecutor(max_workers=1, thread_name_prefix="ihc-command"),
        yaml_visibility=yaml_visibility,
        unlinked_role_defaults=unlinked_role_defaults,
        controller_visibility=controller_visibility,
        hcs_controller_defaults_applied=hcs_defaults_applied,
        hcs_metadata_detected=(
            project.metadata_xml is not None
            and has_hcs_metadata(project.metadata_xml)
        ),
        hcs_product_preferences_applied=any(
            element.entity_type_preference_eligible
            and element.preferred_entity_type in {"light", "switch"}
            and element.id not in product_entity_overrides
            for location in project.locations
            for element in location.elements
        ),
        hcs_function_block_roles=hcs_function_block_roles,
    )

    controller_visibility.update(
        light_function_block_visibility_defaults(
            project,
            entry.runtime_data.function_block_light_is_main,
            yaml_config.get("visibility", {}).get("light_fb_secondary"),
        )
    )

    mark_phase("create runtime data")
    role_reload_pending = False

    def async_check_metadata_roles() -> None:
        """Reload discovery only when a live HCS role changes entity type."""
        nonlocal role_reload_pending
        if role_reload_pending:
            return
        current_hcs_roles = resolve_project_roles(
            project.metadata_xml,
            project.function_block_xml,
            settings_coordinator.data or {},
            index=metadata_index,
        )
        current = dict(entry.runtime_data.unlinked_role_defaults)
        current.update(current_hcs_roles)
        current.update(entry.runtime_data.function_block_role_overrides)
        entry.runtime_data.hcs_function_block_roles = current_hcs_roles
        if current == entry.runtime_data.function_block_roles:
            return
        entry.runtime_data.function_block_roles = current
        role_reload_pending = True

        async def async_reload_for_role_change() -> None:
            nonlocal role_reload_pending
            try:
                await hass.config_entries.async_reload(entry.entry_id)
            finally:
                role_reload_pending = False

        hass.async_create_task(async_reload_for_role_change())

    entry.async_on_unload(settings_coordinator.async_add_listener(async_check_metadata_roles))
    if yaml_visibility or controller_visibility:
        registry = er.async_get(hass)

        @callback
        def apply_yaml_visibility(entity: er.RegistryEntry, *, new: bool = False) -> None:
            """Apply explicit visibility and defaults for new entities."""
            if entity.config_entry_id != entry.entry_id or entity.platform != DOMAIN:
                return
            visible = yaml_visibility.get(entity.unique_id)
            if visible is None and new:
                visible = entity_visibility_default(entity, controller_visibility)
            if visible is None or entity.hidden_by == er.RegistryEntryHider.USER:
                return
            hidden_by = None if visible else er.RegistryEntryHider.INTEGRATION
            if entity.hidden_by != hidden_by:
                registry.async_update_entity(entity.entity_id, hidden_by=hidden_by)

        @callback
        def yaml_registry_created(event: Event) -> None:
            if event.data.get("action") != "create":
                return
            entity = registry.async_get(event.data["entity_id"])
            if entity is not None:
                apply_yaml_visibility(entity, new=True)

        entry.async_on_unload(
            hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, yaml_registry_created)
        )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    if yaml_visibility:
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            apply_yaml_visibility(entity)
    mark_phase("entity platform setup")
    light_entity_ids = frozenset(
        entity.entity_id
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
        if entity.domain == "light"
    )
    if light_entity_ids:
        entry.async_on_unload(
            hass.bus.async_listen(
                EVENT_CALL_SERVICE,
                lambda event: _log_ihc_light_service_call(event, light_entity_ids),
            )
        )
    _remove_orphaned_function_block_devices(hass, entry, device_registry)
    mark_phase("registry cleanup")

    def input_changed(resource_id: int, value: object) -> None:
        """Count and forward controller-thread input changes to Home Assistant."""
        if not _is_numeric_runtime_value(value):
            return
        traffic_stats.record("updates")
        current_value = value

        async def async_process_input_change() -> None:
            data = dict(input_coordinator.data or {})
            data[resource_id] = current_value
            input_coordinator.async_set_updated_data(data)

        hass.add_job(async_process_input_change)

    for resource_id in input_ids:
        if not controller.add_notify_event(resource_id, input_changed, delayed=True):
            _LOGGER.warning(
                "Unable to subscribe to IHC button input resource %s", resource_id
            )

    def role_setting_changed(resource_id: int, value: object) -> None:
        """Refresh live role selectors and count their controller updates."""
        if not _is_numeric_runtime_value(value):
            return
        traffic_stats.record("updates")
        hass.add_job(settings_coordinator.async_request_refresh)

    for resource_id in role_setting_ids:
        if not controller.add_notify_event(
            resource_id, role_setting_changed, delayed=True
        ):
            _LOGGER.warning(
                "Unable to subscribe to HCS role setting resource %s", resource_id
            )

    # add_notify_event(delayed=True) batches registration on the SDK thread.
    # Ensure every enabled resource is subscribed now, rather than waiting for
    # an in-flight long poll to finish before the SDK drains newly queued IDs.
    runtime_notification_ids = output_ids | input_ids | role_setting_ids
    if runtime_notification_ids:
        try:
            notifications_enabled = await hass.async_add_executor_job(
                controller.client.enable_runtime_notifications,
                sorted(runtime_notification_ids),
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Unable to enable IHC runtime notifications")
        else:
            if not notifications_enabled:
                _LOGGER.warning("Unable to enable IHC runtime notifications")
    mark_phase("notification registration")
    loaded_entries.add(entry.entry_id)
    return True


def _is_numeric_runtime_value(value: object) -> bool:
    """Filter values the coordinators can safely publish as entity state."""
    return isinstance(value, (bool, int, str)) or (
        isinstance(value, float) and isfinite(value)
    )


def _enabled_resource_ids(
    hass: HomeAssistant,
    entry: ConfigEntry,
    resource_ids: set[int],
    unique_id_prefix: str,
    *,
    suffixes: tuple[str, ...] = ("",),
    default_enabled: bool,
) -> set[int]:
    """Filter resources using existing registry enablement and entity defaults."""
    registry = er.async_get(hass)
    entries_by_unique_id: dict[str, list[er.RegistryEntry]] = {}
    for entity in registry.entities.values():
        if (
            entity.platform == DOMAIN
            and entity.config_entry_id == entry.entry_id
        ):
            entries_by_unique_id.setdefault(entity.unique_id, []).append(entity)

    enabled: set[int] = set()
    for resource_id in resource_ids:
        unique_ids = {
            f"{unique_id_prefix}{resource_id}{suffix}" for suffix in suffixes
        }
        entries = [
            entity
            for unique_id in unique_ids
            for entity in entries_by_unique_id.get(unique_id, ())
        ]
        if entries:
            if any(entity.disabled_by is None for entity in entries):
                enabled.add(resource_id)
        elif default_enabled:
            enabled.add(resource_id)
    return enabled



async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove entry-specific repair issues."""
    ir.async_delete_issue(hass, DOMAIN, f"yaml_overrides_{entry.entry_id}")


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Close the config entry's controller session."""
    started = phase_started = monotonic()

    def mark_phase(phase: str) -> None:
        nonlocal phase_started
        now = monotonic()
        _LOGGER.debug(
            "IHC Mapper unload phase %s took %.3f s (total %.3f s)",
            phase, now - phase_started, now - started,
        )
        phase_started = now

    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    mark_phase("entity platform unload")
    await hass.async_add_executor_job(
        entry.runtime_data.controller_write_executor.shutdown, True
    )
    mark_phase("write executor shutdown")
    await hass.async_add_executor_job(entry.runtime_data.controller.disconnect, 5)
    mark_phase("controller disconnect")
    return True


def _remove_orphaned_function_block_devices(
    hass: HomeAssistant,
    entry: ConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Remove empty device entries created by the former FB selector ID typo."""
    entity_registry = er.async_get(hass)
    devices_with_entities = {
        entity.device_id
        for entity in entity_registry.entities.values()
        if entity.device_id is not None
    }
    removed = 0

    for device in tuple(device_registry.devices.values()):
        if (
            entry.entry_id not in device.config_entries
            or device.id in devices_with_entities
            or device.via_device_id is not None
            or device.name_by_user is not None
            or not any(
                domain == DOMAIN and identifier.startswith("ihc_function_block_")
                for domain, identifier in device.identifiers
            )
        ):
            continue
        device_registry.async_remove_device(device.id)
        removed += 1

    if removed:
        _LOGGER.info(
            "Removed %s empty IHC Mapper function-block devices left by the former slave selector identifier",
            removed,
        )


def _valid_role_overrides(
    project: IHCRunningProject, stored: object
) -> dict[int, str]:
    """Keep local overrides only for current public Boolean FB resources."""
    if not isinstance(stored, dict):
        return {}
    valid_ids = {
        resource.id
        for location in project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.resource_type in {"resource_input", "resource_output", "resource_flag"}
    }
    result: dict[int, str] = {}
    for raw_id, role in stored.items():
        try:
            resource_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if (
            resource_id in valid_ids
            and isinstance(role, str)
            and role in {"state", "pulse"}
        ):
            result[resource_id] = role
    return result



def _valid_slave_label_targets(
    project: IHCRunningProject,
    stored: object,
    function_block_roles: dict[int, str],
    label_ids: set[str],
) -> dict[int, str]:
    """Keep label assignments for current product and function-block outputs."""
    if not isinstance(stored, dict):
        return {}
    valid_sources = {
        resource.id
        for location in project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "outputs"
        and (
            resource.resource_type == "resource_light_level"
            or function_block_output_is_binary_state(resource, function_block_roles)
        )
    }
    valid_sources.update(
        output.id
        for location in project.locations
        for element in location.elements
        if element.kind == "product"
        for output in element.outputs
        if output.resource_type
        in {"dataline_output", "airlink_relay", "airlink_dimming"}
    )
    result: dict[int, str] = {}
    for raw_id, label_id in stored.items():
        try:
            resource_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if (
            resource_id in valid_sources
            and isinstance(label_id, str)
            and label_id in label_ids
        ):
            result[resource_id] = label_id
    return result


def _valid_product_entity_overrides(
    project: IHCRunningProject, stored: object
) -> dict[int, str]:
    """Keep local switch/light preferences for eligible current actuators."""
    if not isinstance(stored, dict):
        return {}
    eligible_ids = {
        element.id
        for location in project.locations
        for element in location.elements
        if element.kind == "product" and element.entity_type_preference_eligible
    }
    result: dict[int, str] = {}
    for raw_id, entity_type in stored.items():
        try:
            element_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if (
            element_id in eligible_ids
            and isinstance(entity_type, str)
            and entity_type in {"switch", "light"}
        ):
            result[element_id] = entity_type
    return result
