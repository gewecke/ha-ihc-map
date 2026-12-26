"""Optional YAML overrides for IHC Mapper classification and visibility."""

from __future__ import annotations

import ipaddress
import logging
from typing import Any

_LOGGER = logging.getLogger(__name__)
CONTROLLER_OPTIONS = ("function_blocks", "products", "unlinked_fb_inputs", "visibility")
_BOOLEAN_TYPES = {"resource_input", "resource_output", "resource_flag"}


def _id(value: object) -> int | None:
    """Parse a non-negative decimal ID without accepting booleans."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        try:
            return int(value)
        except ValueError:
            pass
    return None


def _project_id_hex(value: object) -> str | None:
    """Normalize a displayed hexadecimal project ID to eight uppercase digits."""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    text = str(value).strip().lower()
    if text.startswith("_0x"):
        text = text[3:]
    elif text.startswith("0x"):
        text = text[2:]
    if not 1 <= len(text) <= 8 or any(c not in "0123456789abcdef" for c in text):
        return None
    return text.upper().zfill(8)


def _ip_address(value: object) -> str | None:
    """Normalize an IP literal, including equivalent IPv6 spellings."""
    if not isinstance(value, str):
        return None
    try:
        return str(ipaddress.ip_address(value.strip().removeprefix("[").removesuffix("]")))
    except ValueError:
        return None


def controller_yaml_config(
    config: object, serial: str | None, single_controller: bool,
    project_id1: str | None = None,
    controller_ip: str | None = None,
) -> dict[str, Any]:
    """Select overrides matching the controller serial and/or loaded project ID1."""
    if not isinstance(config, dict):
        return {}
    result: dict[str, Any] = {}
    if single_controller:
        result = {key: config[key] for key in CONTROLLER_OPTIONS if key in config}
    elif any(key in config for key in CONTROLLER_OPTIONS):
        _LOGGER.warning("Ignoring unscoped IHC Mapper YAML overrides with multiple controllers")
    controllers = config.get("controllers", [])
    if not isinstance(controllers, list):
        controllers = []
    actual_id1 = _project_id_hex(project_id1)
    for controller in controllers:
        if not isinstance(controller, dict):
            continue
        if not any(key in controller for key in ("serial", "id1", "ip")):
            continue
        if "serial" in controller:
            expected_serial = controller["serial"]
            if not isinstance(expected_serial, str) or not serial or expected_serial.strip().casefold() != serial.strip().casefold():
                continue
        if "ip" in controller:
            expected_ip = _ip_address(controller["ip"])
            if expected_ip is None or expected_ip != _ip_address(controller_ip):
                continue
        if "id1" in controller:
            expected_id1 = _project_id_hex(controller["id1"])
            if expected_id1 is None or actual_id1 is None or expected_id1 != actual_id1:
                continue
        for key in CONTROLLER_OPTIONS:
            if key in controller:
                result[key] = (
                    {**result.get(key, {}), **controller[key]}
                    if key == "visibility" else controller[key]
                )
    return result


def resolve_yaml_overrides(project: Any, config: dict[str, Any]) -> tuple[
    dict[int, str], dict[int, str], dict[int, str], dict[str, bool]
]:
    """Resolve element defaults and then resource exceptions against this project."""
    roles: dict[int, str] = {}
    lights: dict[int, str] = {}
    products: dict[int, str] = {}
    visibility: dict[str, bool] = {}
    elements = {
        element.id: element
        for location in project.locations
        for element in location.elements
    }
    resources: dict[int, tuple[int, Any]] = {}
    for element in elements.values():
        if element.kind == "function_block":
            for resource in element.function_block_resources:
                resources[resource.id] = (element.id, resource)

    def set_visibility(resource_id: int, visible: object, direction: str) -> None:
        if not isinstance(visible, bool):
            return
        prefix = "ihc_input_" if direction == "inputs" else "ihc_output_"
        visibility[f"{prefix}{resource_id}"] = visible
        visibility[f"{prefix}{resource_id}_events"] = visible

    def apply_resource(resource_id: int, item: dict[str, Any], owner: int | None) -> None:
        found = resources.get(resource_id)
        if found is None or (owner is not None and found[0] != owner):
            return
        resource = found[1]
        role = item.get("role")
        entity_type = item.get("entity_type")
        if isinstance(role, str) and role in {"state", "pulse"} and resource.resource_type in _BOOLEAN_TYPES:
            roles[resource_id] = role
        if isinstance(entity_type, str) and entity_type in {"light", "switch"} and resource.direction == "outputs" and resource.resource_type in {"resource_output", "resource_flag"}:
            lights[resource_id] = entity_type
            if roles.get(resource_id) != "pulse":
                roles[resource_id] = "state"
        set_visibility(resource_id, item.get("visible"), resource.direction)

    entries = config.get("function_blocks", [])
    if not isinstance(entries, list):
        _LOGGER.warning("IHC Mapper YAML function_blocks must be a list")
        entries = []
    specific: list[tuple[int, dict[str, Any], int | None]] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        if ("element_id" in item) == ("resource_id" in item):
            continue
        element_id = _id(item.get("element_id"))
        resource_id = _id(item.get("resource_id"))
        if element_id is None and resource_id is None:
            continue
        if element_id is not None and resource_id is not None:
            _LOGGER.warning("Use one IHC Mapper YAML ID per entry")
            continue
        if resource_id is not None:
            specific.append((resource_id, item, None))
            continue
        element = elements.get(element_id)
        if element is None or element.kind != "function_block":
            continue
        for resource in element.function_block_resources:
            defaults: dict[str, Any] = {"visible": item.get("visible")}
            if resource.direction == "outputs" and resource.resource_type in _BOOLEAN_TYPES:
                defaults["entity_type"] = item.get("entity_type")
            apply_resource(resource.id, defaults, element_id)
        nested = item.get("resources", [])
        if isinstance(nested, list):
            for child in nested:
                if isinstance(child, dict) and (child_id := _id(child.get("resource_id"))) is not None:
                    specific.append((child_id, child, element_id))
    for resource_id, item, owner in specific:
        apply_resource(resource_id, item, owner)
    for resource_id, role in roles.items():
        if role == "pulse" and resource_id in lights:
            lights.pop(resource_id)

    entries = config.get("products", [])
    if not isinstance(entries, list):
        _LOGGER.warning("IHC Mapper YAML products must be a list")
        entries = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        element_id = _id(item.get("element_id"))
        element = elements.get(element_id)
        if element is None or element.kind != "product":
            continue
        entity_type = item.get("entity_type")
        if isinstance(entity_type, str) and entity_type in {"light", "switch"} and element.entity_type_preference_eligible:
            products[element_id] = entity_type
        visible = item.get("visible")
        if isinstance(visible, bool):
            for resource in element.inputs:
                visibility[f"ihc_input_{resource.id}"] = visible
            for resource in element.outputs:
                visibility[f"ihc_output_{resource.id}"] = visible
    return roles, lights, products, visibility


def yaml_override_issues(project: Any, config: dict[str, Any]) -> list[str]:
    """Describe skipped overrides without exposing raw YAML values."""
    elements = {
        element.id: element
        for location in project.locations
        for element in location.elements
    }
    resources = {
        resource.id: (element.id, resource)
        for element in elements.values() if element.kind == "function_block"
        for resource in element.function_block_resources
    }
    issues: list[str] = []

    def check_resource(item: object, path: str, owner: int | None = None) -> None:
        if not isinstance(item, dict):
            issues.append(f"{path}: invalid entry")
            return
        resource_id = _id(item.get("resource_id"))
        if resource_id is None:
            issues.append(f"{path}: invalid or missing resource ID")
            return
        found = resources.get(resource_id)
        if found is None or (owner is not None and found[0] != owner):
            issues.append(f"{path}: resource {resource_id} not found in the expected function block")
            return
        resource = found[1]
        if "role" in item and resource.resource_type not in _BOOLEAN_TYPES:
            issues.append(f"{path}: role cannot be set for resource {resource_id}")
        if "entity_type" in item and (
            resource.direction != "outputs"
            or resource.resource_type not in {"resource_output", "resource_flag"}
        ):
            issues.append(f"{path}: entity type cannot be set for resource {resource_id}")
        elif item.get("role") == "pulse" and "entity_type" in item:
            issues.append(f"{path}: a pulse cannot be a light or switch ({resource_id})")

    for index, item in enumerate(config.get("function_blocks", [])):
        path = f"function_blocks[{index}]"
        if not isinstance(item, dict):
            issues.append(f"{path}: invalid entry")
            continue
        if ("element_id" in item) == ("resource_id" in item):
            issues.append(f"{path}: specify one element or resource ID")
            continue
        if "resource_id" in item:
            check_resource(item, path)
            continue
        element_id = _id(item.get("element_id"))
        element = elements.get(element_id)
        if element_id is None:
            issues.append(f"{path}: invalid element ID")
        elif element is None or element.kind != "function_block":
            issues.append(f"{path}: function block {element_id} not found")
        elif isinstance(item.get("resources"), list):
            for child_index, child in enumerate(item["resources"]):
                check_resource(child, f"{path}.resources[{child_index}]", element_id)
    for index, item in enumerate(config.get("products", [])):
        path = f"products[{index}]"
        element_id = _id(item.get("element_id")) if isinstance(item, dict) else None
        element = elements.get(element_id)
        if element_id is None:
            issues.append(f"{path}: invalid or missing element ID")
        elif element is None or element.kind != "product":
            issues.append(f"{path}: product {element_id} not found")
        elif "entity_type" in item and not element.entity_type_preference_eligible:
            issues.append(f"{path}: entity type cannot be set for product {element_id}")
    return issues
