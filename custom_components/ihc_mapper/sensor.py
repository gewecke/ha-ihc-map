"""Numeric sensor entities from IHC product resources."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    EntityCategory,
    LIGHT_LUX,
    PERCENTAGE,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import IHCMapRuntimeData
from .const import DOMAIN, MEASUREMENT_PRODUCT_IDS
from .controller import (
    IHCElement,
    IHCFunctionBlockSetting,
    IHCFunctionBlockResource,
    IHCInput,
    IHCOutput,
    IHCRunningProject,
    IHCWirelessStatus,
)
from .coordinator import IHCResourceCoordinatorEntity
from .fb_settings import DURATION_TYPES, setting_is_writable
from .visibility import function_block_resource_hidden_by_default

FUNCTION_BLOCK_NUMERIC_TYPES = {
    "resource_integer",
    "resource_counter",
    "resource_floating_point",
    "resource_temperature",
    "resource_light",
    "resource_humidity_level",
}


# Number of measured values of each type in the HCS product definition. The
# remaining temperature resources on these products are calibration settings.
MEASURED_RESOURCE_COUNTS: dict[str, dict[str, int]] = {
    "_0x2122": {"resource_temperature": 3},
    "_0x2123": {"resource_temperature": 2},
    "_0x2124": {"resource_temperature": 2},
    "_0x2125": {"resource_temperature": 2},
    "_0x2135": {"resource_humidity_level": 1, "resource_temperature": 2},
    "_0x2136": {"resource_light": 1, "resource_temperature": 1},
    "_0x2138": {"resource_humidity_level": 1, "resource_temperature": 2},
    "_0x2139": {"resource_light": 1, "resource_temperature": 1},
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up numeric product sensors and wireless diagnostics."""
    runtime: IHCMapRuntimeData = entry.runtime_data
    async_add_entities(
        IHCWirelessSignalSensor(runtime, element)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "product"
        and element.wireless_serial_number is not None
    )
    async_add_entities(
        IHCWirelessBatterySensor(runtime, element)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "product"
        and element.wireless_serial_number is not None
    )
    controller_key = entry.unique_id or entry.entry_id
    async_add_entities(
        IHCResourceTrafficSensor(runtime, controller_key, metric)
        for metric in RESOURCE_TRAFFIC_METRICS
    )
    async_add_entities(
        [
            IHCControllerMetadataSensor(runtime, controller_key),
            IHCControllerDiagnosticSensor(
                runtime,
                controller_key,
                "project_name",
                "Project Name",
                runtime.project.name,
            ),
            IHCControllerDiagnosticSensor(
                runtime,
                controller_key,
                "project_id1",
                "Project ID1",
                runtime.project.id1,
            ),
            IHCControllerDiagnosticSensor(
                runtime,
                controller_key,
                "project_id2",
                "Project ID2",
                runtime.project.id2,
            ),
            IHCControllerDiagnosticSensor(
                runtime,
                controller_key,
                "time_zone",
                "Time Zone",
                runtime.controller_info.get("time_zone"),
            ),
            IHCControllerDiagnosticSensor(
                runtime,
                controller_key,
                "automatic_dst",
                "Automatic DST",
                runtime.controller_info.get("automatic_dst"),
            ),
            IHCControllerDiagnosticSensor(
                runtime,
                controller_key,
                "ip_address",
                "IP Address",
                runtime.controller_info.get("ip_address"),
            ),
        ]
    )
    async_add_entities(
        IHCProductSensor(runtime, element.id, input_resource)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "product"
        and (element.product_identifier or "").lower() in MEASUREMENT_PRODUCT_IDS
        for input_resource in _measured_resources(element)
    )
    async_add_entities(
        IHCFunctionBlockOutputSensor(runtime, element.id, resource)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "outputs"
        and resource.resource_type in FUNCTION_BLOCK_NUMERIC_TYPES
    )
    async_add_entities(
        IHCLinkMetadataSensor(element, links)
        for location in runtime.project.locations
        for element in location.elements
        if (links := _element_link_metadata(runtime.project, element))
    )
    async_add_entities(
        IHCPrivateVariableSensor(runtime, element.id, resource)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_private_variables
    )
    async_add_entities(
        IHCReadOnlySettingSensor(runtime, element.id, setting)
        for location in runtime.project.locations
        for element in location.elements
        if element.kind == "function_block"
        for setting in element.function_block_settings
        if not setting_is_writable(setting)
    )


RESOURCE_TRAFFIC_METRICS = (
    ("reads_total", "Resource read requests (session)", "resources", True),
    ("writes_total", "Resource write requests (session)", "resources", True),
    ("updates_total", "Resource updates received (session)", "resources", True),
    ("reads_per_minute", "Resource read requests per minute", "resources/min", False),
    ("writes_per_minute", "Resource write requests per minute", "resources/min", False),
    ("updates_per_minute", "Resource updates received per minute", "resources/min", False),
    ("reads_per_hour", "Resource read requests per hour", "resources/h", False),
    ("writes_per_hour", "Resource write requests per hour", "resources/h", False),
    ("updates_per_hour", "Resource updates received per hour", "resources/h", False),
)


class IHCResourceTrafficSensor(IHCResourceCoordinatorEntity, SensorEntity):
    """Expose local per-controller resource traffic statistics."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        entry_key: str,
        metric: tuple[str, str, str, bool],
    ) -> None:
        """Initialize one controller traffic statistic."""
        super().__init__(runtime.traffic_coordinator)
        (
            self._metric_key,
            self._attr_name,
            self._attr_native_unit_of_measurement,
            total,
        ) = metric
        self._track_coordinator_resource(self._metric_key)
        self._attr_unique_id = (
            f"ihc_controller_traffic_{entry_key}_{self._metric_key}"
        )
        self._attr_state_class = (
            SensorStateClass.TOTAL_INCREASING
            if total
            else SensorStateClass.MEASUREMENT
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"controller_{entry_key}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Use a stable traffic entity object ID."""
        return f"ihc_controller_traffic_{self._metric_key}"

    @property
    def native_value(self) -> int:
        """Return the latest local traffic statistic."""
        return self.coordinator.data.get(self._metric_key, 0)


class IHCWirelessSignalSensor(IHCResourceCoordinatorEntity, SensorEntity):
    """Expose the controller-reported wireless signal index."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_icon = "mdi:signal"
    _attr_name = "RSSI"

    def __init__(self, runtime: IHCMapRuntimeData, element: IHCElement) -> None:
        """Initialize a disabled-by-default signal diagnostic."""
        super().__init__(runtime.wireless_coordinator)
        self._wireless_serial_number = element.wireless_serial_number
        if self._wireless_serial_number is not None:
            self._track_coordinator_resource(self._wireless_serial_number)
        self._attr_unique_id = f"ihc_rssi_{element.id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_product_{element.id}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Use the stable IHC product ID for the signal entity ID."""
        return self._attr_unique_id

    @property
    def _wireless_status(self) -> IHCWirelessStatus | None:
        """Return the controller reading for this product's wireless serial."""
        if self._wireless_serial_number is None:
            return None
        return (self.coordinator.data or {}).get(self._wireless_serial_number)

    @property
    def available(self) -> bool:
        """Treat absent, zero, and negative RSSI readings as not reported."""
        status = self._wireless_status
        return (
            super().available
            and status is not None
            and status.signal_strength is not None
            and status.signal_strength > 0
        )

    @property
    def native_value(self) -> int | None:
        """Return positive IHC signal readings; other values are unavailable."""
        status = self._wireless_status
        if (
            status is not None
            and status.signal_strength is not None
            and status.signal_strength > 0
        ):
            return status.signal_strength
        return None

    @property
    def extra_state_attributes(self) -> dict[str, int | str | None]:
        """Expose the raw reading and HCS's scale for diagnostics."""
        status = self._wireless_status
        raw_signal = status.signal_strength if status is not None else None
        if self._wireless_serial_number is None:
            return {}
        return {
            "wireless_serial": self._wireless_serial_number,
            "raw_signal_strength": raw_signal,
            "recommended_minimum": 10,
            "maximum": 48,
        }


class IHCWirelessBatterySensor(IHCResourceCoordinatorEntity, SensorEntity):
    """Expose a synthetic percentage from IHC's normal/low battery status."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_name = "Battery Level"

    def __init__(self, runtime: IHCMapRuntimeData, element: IHCElement) -> None:
        """Initialize a synthetic battery-level diagnostic for one product."""
        super().__init__(runtime.wireless_coordinator)
        self._wireless_serial_number = element.wireless_serial_number
        if self._wireless_serial_number is not None:
            self._track_coordinator_resource(self._wireless_serial_number)
        self._attr_unique_id = f"ihc_battery_level_{element.id}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_product_{element.id}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Use the stable IHC product ID for the battery entity ID."""
        return self._attr_unique_id

    @property
    def _wireless_status(self) -> IHCWirelessStatus | None:
        """Return the controller reading for this product's wireless serial."""
        if self._wireless_serial_number is None:
            return None
        return (self.coordinator.data or {}).get(self._wireless_serial_number)

    @property
    def available(self) -> bool:
        """Only report a synthetic percentage when battery status is known."""
        status = self._wireless_status
        return (
            super().available
            and status is not None
            and status.battery_level is not None
        )

    @property
    def native_value(self) -> int | None:
        """Map IHC's normal/low status to the agreed synthetic percentages."""
        status = self._wireless_status
        if status is None or status.battery_level is None:
            return None
        return 100 if status.battery_level == 1 else 10

    @property
    def extra_state_attributes(self) -> dict[str, int | str | bool | None]:
        """Expose the raw IHC status and identify the synthetic percentage."""
        status = self._wireless_status
        if self._wireless_serial_number is None:
            return {}
        battery_code = status.battery_level if status is not None else None
        return {
            "wireless_serial": self._wireless_serial_number,
            "controller_battery_status_code": battery_code,
            "controller_battery_status": (
                None
                if battery_code is None
                else "normal"
                if battery_code == 1
                else "low"
            ),
            "battery_percentage_is_synthetic": True,
        }


class IHCControllerMetadataSensor(CoordinatorEntity, SensorEntity):
    """Expose the current effect of HCS metadata as a controller diagnostic."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_name = "HCS Metadata present"

    def __init__(self, runtime: IHCMapRuntimeData, entry_key: str) -> None:
        """Initialize the metadata status sensor."""
        super().__init__(runtime.settings_coordinator)
        self._runtime = runtime
        self._attr_unique_id = f"ihc_controller_hcs_metadata_{entry_key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"controller_{entry_key}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Use a stable controller-specific object ID."""
        return self._attr_unique_id

    @property
    def native_value(self) -> str:
        """Return whether HCS metadata is absent, detected, or applied."""
        return self._runtime.hcs_metadata_status


class IHCControllerDiagnosticSensor(SensorEntity):
    """Expose one controller detail as a diagnostic entity."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        entry_key: str,
        field_id: str,
        name: str,
        value: str | None,
    ) -> None:
        """Initialize a controller diagnostic sensor."""
        self._attr_unique_id = f"ihc_controller_{field_id}_{entry_key}"
        self._attr_name = name
        self._attr_native_value = value or None
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"controller_{entry_key}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Use a stable controller-specific object ID."""
        return self._attr_unique_id


def _element_link_metadata(
    project: IHCRunningProject, element: IHCElement
) -> list[dict[str, object]]:
    """Describe resource links owned by one device for its diagnostic entity."""
    resource_index: dict[int, dict[str, object]] = {}
    for location in project.locations:
        for linked_element in location.elements:
            resources: list[tuple[str, IHCInput | IHCOutput | IHCFunctionBlockResource]]
            if linked_element.kind == "product":
                resources = [
                    *(("input", resource) for resource in linked_element.inputs),
                    *(("output", resource) for resource in linked_element.outputs),
                ]
            else:
                resources = [
                    (resource.direction.removesuffix("s"), resource)
                    for resource in linked_element.function_block_resources
                ]
            for direction, resource in resources:
                resource_index[resource.id] = {
                    "element_id": linked_element.id,
                    "element_name": linked_element.name,
                    "element_kind": linked_element.kind,
                    "resource_name": resource.name,
                    "resource_type": resource.resource_type,
                    "direction": direction,
                }

    resources = (
        [
            *(("input", resource) for resource in element.inputs),
            *(("output", resource) for resource in element.outputs),
        ]
        if element.kind == "product"
        else [
            (resource.direction.removesuffix("s"), resource)
            for resource in element.function_block_resources
        ]
    )
    links: list[dict[str, object]] = []
    for direction, resource in resources:
        linked_resource_ids = resource.linked_resource_ids
        if not linked_resource_ids:
            continue
        linked_resources = []
        for linked_id in linked_resource_ids:
            linked_resource = resource_index.get(linked_id)
            linked_resources.append(
                {
                    "resource_id": linked_id,
                    **(linked_resource or {}),
                }
            )
        links.append(
            {
                "resource_id": resource.id,
                "resource_name": resource.name,
                "resource_type": resource.resource_type,
                "direction": direction,
                "linked_resources": linked_resources,
            }
        )
    return links


class IHCPrivateVariableSensor(IHCResourceCoordinatorEntity, SensorEntity):
    """Expose one private function-block variable as disabled diagnostics."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False
    _attr_icon = "mdi:code-braces"

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        resource: IHCFunctionBlockResource,
    ) -> None:
        """Initialize a disabled-by-default diagnostic for an internal variable."""
        super().__init__(runtime.input_coordinator)
        self._resource = resource
        self._track_coordinator_resource(resource.id)
        self._attr_unique_id = f"ihc_private_{resource.id}"
        self._attr_name = resource.name
        if resource.resource_type in DURATION_TYPES:
            self._attr_device_class = SensorDeviceClass.DURATION
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_native_unit_of_measurement = "s"
            self._attr_icon = "mdi:timer-outline"
        self._attr_extra_state_attributes = {
            "ihc_resource_id": resource.id,
            "ihc_datatype": resource.resource_type,
        }
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_functionblock_{element_id}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Use the stable resource ID for the private variable entity ID."""
        return self._attr_unique_id

    @property
    def available(self) -> bool:
        """Report availability after a value has been read from the controller."""
        return super().available and self._resource.id in (self.coordinator.data or {})

    @property
    def native_value(self) -> str | int | float | None:
        """Return the controller value in a Home Assistant sensor-safe form."""
        value = (self.coordinator.data or {}).get(self._resource.id)
        if isinstance(value, bool):
            return "On" if value else "Off"
        if isinstance(value, (int, float, str)):
            if self._resource.resource_type in DURATION_TYPES and isinstance(value, int):
                return value / 1000
            return value
        if hasattr(value, "isoformat"):
            return value.isoformat()
        return None


class IHCReadOnlySettingSensor(IHCResourceCoordinatorEntity, SensorEntity):
    """Expose an unsupported or read-only function-block setting."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:eye-lock-outline"

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        setting: IHCFunctionBlockSetting,
    ) -> None:
        """Initialize a read-only setting entity."""
        super().__init__(runtime.settings_coordinator)
        self._setting = setting
        self._track_coordinator_resource(setting.id)
        self._attr_unique_id = f"ihc_setting_{setting.id}"
        self._attr_name = setting.name
        self._attr_extra_state_attributes = {
            "ihc_resource_id": setting.id,
            "ihc_datatype": setting.resource_type,
            "access": setting.access,
        }
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_functionblock_{element_id}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Use the stable resource ID for the setting entity ID."""
        return f"ihc_setting_{self._setting.id}"

    @property
    def available(self) -> bool:
        """Report availability when a setting value has been returned."""
        return super().available and self._setting.id in self.coordinator.data

    @property
    def native_value(self) -> str | int | float | None:
        """Return the current read-only value."""
        value = self.coordinator.data.get(self._setting.id)
        if isinstance(value, bool):
            return "On" if value else "Off"
        return value if isinstance(value, (str, int, float)) else None


class IHCLinkMetadataSensor(SensorEntity):
    """Expose the IHC resource links that belong to one product or function block."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:vector-link"
    _attr_name = "IHC Link Metadata"

    def __init__(self, element: IHCElement, links: list[dict[str, object]]) -> None:
        """Initialize diagnostic metadata for an element device."""
        self._attr_unique_id = f"ihc_links_{element.id}"
        self._attr_native_value = len(links)
        self._attr_extra_state_attributes = {
            "ihc_element_id": element.id,
            "ihc_element_kind": element.kind,
            "ihc_links": links,
        }
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_{element.kind.replace('_', '')}_{element.id}")}
        )

    @property
    def suggested_object_id(self) -> str:
        """Keep the metadata entity ID tied to the IHC element ID."""
        element_id = self._attr_unique_id.removeprefix("ihc_links_")
        return f"ihc_links_{element_id}"


def _measured_resources(element: IHCElement) -> list[IHCInput]:
    """Select published readings and omit product calibration settings."""
    product_id = (element.product_identifier or "").lower()
    counts = MEASURED_RESOURCE_COUNTS.get(product_id, {})
    selected: list[IHCInput] = []
    for resource_type, count in counts.items():
        matches = [
            resource
            for resource in element.inputs
            if resource.resource_type == resource_type
        ]
        selected.extend(matches[:count])
    return selected


class IHCProductSensor(IHCResourceCoordinatorEntity, SensorEntity):
    """Expose a numeric product measurement as a stable Home Assistant sensor."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        input_resource: IHCInput,
    ) -> None:
        """Initialize a temperature, humidity, or illuminance sensor."""
        super().__init__(runtime.input_coordinator)
        self._input = input_resource
        self._track_coordinator_resource(input_resource.id)
        self._attr_unique_id = f"ihc_input_{input_resource.id}"
        self._attr_name = input_resource.name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_product_{element_id}")}
        )
        if input_resource.resource_type == "resource_temperature":
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
        elif input_resource.resource_type == "resource_humidity_level":
            self._attr_device_class = SensorDeviceClass.HUMIDITY
            self._attr_native_unit_of_measurement = PERCENTAGE
        else:
            self._attr_device_class = SensorDeviceClass.ILLUMINANCE
            self._attr_native_unit_of_measurement = LIGHT_LUX

    @property
    def suggested_object_id(self) -> str:
        """Keep the entity ID tied to the IHC resource ID."""
        return f"ihc_input_{self._input.id}"

    @property
    def available(self) -> bool:
        """Report availability after the controller returns a numeric value."""
        value = self.coordinator.data.get(self._input.id)
        return super().available and isinstance(value, (int, float)) and not isinstance(
            value, bool
        )

    @property
    def native_value(self) -> int | float | None:
        """Return the latest reading supplied by the controller."""
        value = self.coordinator.data.get(self._input.id)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value
        return None


class IHCFunctionBlockOutputSensor(IHCResourceCoordinatorEntity, SensorEntity):
    """Read-only numeric function-block output."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(
        self,
        runtime: IHCMapRuntimeData,
        element_id: int,
        resource: IHCFunctionBlockResource,
    ) -> None:
        """Initialize a generic sensor using only resource datatype semantics."""
        super().__init__(runtime.output_coordinator)
        self._resource = resource
        self._track_coordinator_resource(resource.id)
        self._attr_unique_id = f"ihc_output_{resource.id}"
        self._attr_name = resource.name
        self._attr_entity_registry_visible_default = (
            not function_block_resource_hidden_by_default(resource)
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"ihc_functionblock_{element_id}")}
        )
        if resource.resource_type == "resource_temperature":
            self._attr_device_class = SensorDeviceClass.TEMPERATURE
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
        elif resource.resource_type == "resource_humidity_level":
            self._attr_device_class = SensorDeviceClass.HUMIDITY
            self._attr_native_unit_of_measurement = PERCENTAGE
        elif resource.resource_type == "resource_light":
            self._attr_device_class = SensorDeviceClass.ILLUMINANCE
            self._attr_native_unit_of_measurement = LIGHT_LUX

    @property
    def suggested_object_id(self) -> str:
        """Use the stable resource ID for the Home Assistant entity ID."""
        return f"ihc_output_{self._resource.id}"

    @property
    def available(self) -> bool:
        """Return whether the latest resource state is numeric."""
        value = self.coordinator.data.get(self._resource.id)
        return super().available and isinstance(value, (int, float)) and not isinstance(
            value, bool
        )

    @property
    def native_value(self) -> int | float | None:
        """Return the latest output value."""
        value = self.coordinator.data.get(self._resource.id)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return value
        return None
