"""Function-block configuration channel read/write helpers."""

from __future__ import annotations

import math
from datetime import date, time
from html import escape

from ihcsdk.ihccontroller import IHCController

from .controller import IHCFunctionBlockSetting

BOOLEAN_TYPES = {"resource_flag", "resource_holiday"}
INTEGER_TYPES = {"resource_integer", "resource_counter"}
PERCENT_TYPES = {"resource_light_level"}
FLOAT_TYPES = {
    "resource_floating_point",
    "resource_temperature",
    "resource_light",
    "resource_humidity_level",
    "W",
    "kW",
    "Wh",
    "kWh",
}
DURATION_TYPES = {"resource_timer", "resource_timertime"}
NUMERIC_TYPES = INTEGER_TYPES | PERCENT_TYPES | FLOAT_TYPES | DURATION_TYPES
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


SUPPORTED_TYPES = BOOLEAN_TYPES | NUMERIC_TYPES | {
    "resource_time",
    "resource_date",
    "resource_weekday",
    "resource_enum",
}


def setting_is_writable(setting: IHCFunctionBlockSetting) -> bool:
    """Return whether HCS-compatible typed control is available for a setting."""
    access = (setting.access or "").strip().lower()
    return (
        setting.resource_type in SUPPORTED_TYPES
        and access not in {"read", "read-only", "no-access", "none"}
        and (
            setting.resource_type != "resource_enum"
            or bool(setting.enum_choices) and setting.enum_type_id is not None
        )
    )


def read_function_block_settings(
    controller: IHCController, resource_ids: set[int]
) -> dict[int, bool | int | float | str]:
    """Read live function-block settings through IHC's non-runtime channel."""
    if not resource_ids:
        return {}
    traffic_stats = getattr(controller, "traffic_stats", None)
    if traffic_stats is not None:
        traffic_stats.record("reads", len(resource_ids))
    ids = "".join(f"<a:arrayItem>{resource_id}</a:arrayItem>" for resource_id in sorted(resource_ids))
    payload = (
        '<getInitialValues1 xmlns="utcs" '
        'xmlns:a="http://www.w3.org/2001/XMLSchema">'
        f"{ids}</getInitialValues1>"
    )
    response = controller.client.connection.soap_action(
        "/ws/ResourceInteractionService", "getInitialValues", payload
    )
    if response is False:
        raise RuntimeError("The controller returned no function-block settings")

    values: dict[int, bool | int | float | str] = {}
    for item in response.iter():
        if _local_name(item.tag) != "arrayItem":
            continue
        resource_id = next(
            (
                _parse_resource_id(child.text)
                for child in item
                if _local_name(child.tag) == "resourceID"
            ),
            None,
        )
        value_node = next(
            (child for child in item if _local_name(child.tag) == "value"),
            None,
        )
        if resource_id is None or value_node is None:
            continue
        parsed = _parse_typed_value(value_node)
        if parsed is not None:
            values[resource_id] = parsed
    return values


def write_function_block_setting(
    controller: IHCController,
    setting: IHCFunctionBlockSetting,
    value: bool | int | float | str,
) -> bool:
    """Write a function-block setting without changing the project's .vis file."""
    typed_value = _typed_setting_value(setting, value)
    if typed_value is None:
        return False
    value_type, fields = typed_value
    field_xml = "".join(
        f"<v:{name}>{escape(text)}</v:{name}>" for name, text in fields.items()
    )
    payload = (
        '<setResourceValue1 xmlns="utcs" xmlns:v="utcs.values" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        f'<value xsi:type="v:{value_type}">{field_xml}</value>'
        "<typeString/>"
        f"<resourceID>{setting.id}</resourceID>"
        "<isValueRuntime>false</isValueRuntime>"
        "</setResourceValue1>"
    )
    traffic_stats = getattr(controller, "traffic_stats", None)
    if traffic_stats is not None:
        traffic_stats.record("writes")
    response = controller.client.connection.soap_action(
        "/ws/ResourceInteractionService", "setResourceValue", payload
    )
    if response is False:
        return False
    result = next(
        (
            (node.text or "").strip().lower()
            for node in response.iter()
            if _local_name(node.tag) == "setResourceValue2"
        ),
        "",
    )
    return result == "true"


def _typed_setting_value(
    setting: IHCFunctionBlockSetting,
    value: bool | int | float | str,
) -> tuple[str, dict[str, str]] | None:
    """Validate a UI value and create the controller's typed SOAP fields."""
    resource_type = setting.resource_type
    if resource_type in BOOLEAN_TYPES:
        if not isinstance(value, bool):
            return None
        return "WSBooleanValue", {"value": "true" if value else "false"}

    if resource_type in INTEGER_TYPES | PERCENT_TYPES:
        try:
            number = int(value)
        except (TypeError, ValueError):
            return None
        if isinstance(value, float) and not value.is_integer():
            return None
        minimum, maximum = (0, 100) if resource_type in PERCENT_TYPES else (-2147483648, 2147483647)
        if not minimum <= number <= maximum:
            return None
        return "WSIntegerValue", {
            "integer": str(number),
            "maximumValue": str(maximum),
            "minimumValue": str(minimum),
        }

    if resource_type in FLOAT_TYPES:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(number):
            return None
        if resource_type == "resource_humidity_level" and not 0 <= number <= 100:
            return None
        return "WSFloatingPointValue", {"floatingPointValue": format(number, ".12g")}

    if resource_type in DURATION_TYPES:
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            return None
        milliseconds = round(seconds * 1000)
        if not math.isfinite(seconds) or seconds < 0 or milliseconds > 0xFFFFFFFF:
            return None
        return "WSTimerValue", {"milliseconds": str(milliseconds)}

    if resource_type == "resource_time":
        try:
            parsed_time = time.fromisoformat(str(value))
        except ValueError:
            return None
        return "WSTimeValue", {
            "hours": str(parsed_time.hour),
            "minutes": str(parsed_time.minute),
            "seconds": str(parsed_time.second),
        }

    if resource_type == "resource_date":
        try:
            parsed_date = date.fromisoformat(str(value))
        except ValueError:
            return None
        return "WSDateValue", {
            "year": str(parsed_date.year),
            "month": str(parsed_date.month),
            "day": str(parsed_date.day),
        }

    if resource_type == "resource_weekday":
        weekday = str(value).lower()
        if weekday not in WEEKDAYS:
            return None
        return "WSWeekdayValue", {"weekday": weekday}

    if resource_type == "resource_enum":
        try:
            choice_id = int(value)
        except (TypeError, ValueError):
            return None
        choice = next(
            ((item_id, name) for item_id, name in setting.enum_choices if item_id == choice_id),
            None,
        )
        if choice is None or setting.enum_type_id is None:
            return None
        return "WSEnumValue", {
            "definitionTypeID": str(setting.enum_type_id),
            "enumValueID": str(choice[0]),
            "enumName": choice[1],
        }
    return None


def _parse_typed_value(
    value_node,
) -> bool | int | float | str | None:
    """Convert one IHC SOAP value to a Home Assistant-friendly state."""
    type_name = value_node.attrib.get(
        "{http://www.w3.org/2001/XMLSchema-instance}type", ""
    ).rsplit(":", 1)[-1]
    fields = {
        _local_name(child.tag): (child.text or "").strip()
        for child in value_node
    }
    try:
        if type_name == "WSBooleanValue":
            return fields.get("value", "").lower() == "true"
        if type_name == "WSIntegerValue":
            return int(fields["integer"])
        if type_name == "WSFloatingPointValue":
            return float(fields["floatingPointValue"])
        if type_name == "WSTimerValue":
            return int(fields["milliseconds"]) / 1000
        if type_name == "WSTimeValue":
            hours = fields.get("hours", fields.get("hour", "0"))
            minutes = fields.get("minutes", fields.get("minute", "0"))
            seconds = fields.get("seconds", fields.get("second", "0"))
            return f"{int(hours):02d}:{int(minutes):02d}:{int(seconds):02d}"
        if type_name in {"WSDateValue", "WSDate"}:
            return f"{int(fields['year']):04d}-{int(fields['month']):02d}-{int(fields['day']):02d}"
        if type_name == "WSWeekdayValue":
            return fields["weekday"].lower()
        if type_name == "WSEnumValue":
            return fields.get("enumValueID", "")
    except (KeyError, ValueError):
        return None
    fallback = next(iter(fields.values()), "")
    return fallback or None


def _parse_resource_id(raw_id: str | None) -> int | None:
    """Parse a decimal or IHC hexadecimal resource ID."""
    if not raw_id:
        return None
    value = raw_id.strip().lower()
    try:
        if value.startswith("_0x"):
            return int(value[3:], 16)
        if value.startswith("0x"):
            return int(value[2:], 16)
        return int(value, 10)
    except ValueError:
        return None


def _local_name(tag: str) -> str:
    """Return an XML tag's local name."""
    return tag.rsplit("}", 1)[-1].split(":")[-1]
