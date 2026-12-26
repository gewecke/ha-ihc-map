"""Validation for IHC Mapper YAML overrides."""

from __future__ import annotations

from typing import Any

from .yaml_overrides import CONTROLLER_OPTIONS, _ip_address, _project_id_hex


def _mapping(value: object, path: str, keys: set[str]) -> dict[str, Any]:
    """Check a mapping and reject unknown keys."""
    if not isinstance(value, dict):
        raise ValueError(f"{path} must be a mapping")
    unknown = set(value) - keys
    if unknown:
        raise ValueError(f"{path} contains unknown option(s): {', '.join(sorted(map(str, unknown)))}")
    return value


def _list(value: object, path: str) -> list:
    """Check a list of configuration entries."""
    if not isinstance(value, list):
        raise ValueError(f"{path} must be a list")
    return value


def _id(value: object, path: str) -> None:
    """Check a decimal IHC ID."""
    if isinstance(value, bool) or not (
        isinstance(value, int) and value >= 0
        or isinstance(value, str) and value.isascii() and value.isdecimal()
    ):
        raise ValueError(f"{path} must be a non-negative decimal ID")


def _options(item: dict[str, Any], path: str) -> None:
    if "visible" in item and not isinstance(item["visible"], bool):
        raise ValueError(f"{path}.visible must be a boolean")
    if "entity_type" in item and item["entity_type"] not in ("light", "switch"):
        raise ValueError(f"{path}.entity_type must be light or switch")
    if "role" in item and item["role"] not in ("state", "pulse"):
        raise ValueError(f"{path}.role must be state or pulse")


def _resource(value: object, path: str) -> None:
    item = _mapping(value, path, {"resource_id", "entity_type", "role", "visible"})
    if "resource_id" not in item:
        raise ValueError(f"{path}.resource_id is required")
    _id(item["resource_id"], f"{path}.resource_id")
    _options(item, path)


def _function_block(value: object, path: str) -> None:
    item = _mapping(value, path, {"element_id", "resource_id", "entity_type", "role", "visible", "resources"})
    if ("element_id" in item) == ("resource_id" in item):
        raise ValueError(f"{path} must specify exactly one of element_id or resource_id")
    if "resource_id" in item:
        _resource(item, path)
        return
    _id(item["element_id"], f"{path}.element_id")
    if "role" in item:
        raise ValueError(f"{path}.role belongs on an individual resource")
    _options(item, path)
    for index, resource in enumerate(_list(item.get("resources", []), f"{path}.resources")):
        _resource(resource, f"{path}.resources[{index}]")


def _product(value: object, path: str) -> None:
    item = _mapping(value, path, {"element_id", "entity_type", "visible"})
    if "element_id" not in item:
        raise ValueError(f"{path}.element_id is required")
    _id(item["element_id"], f"{path}.element_id")
    _options(item, path)


def _overrides(item: dict[str, Any], path: str) -> None:
    if "unlinked_fb_inputs" in item and item["unlinked_fb_inputs"] not in ("pulse", "state"):
        raise ValueError(f"{path}.unlinked_fb_inputs must be pulse or state")
    if "visibility" in item:
        visibility = _mapping(
            item["visibility"], f"{path}.visibility",
            {"fb", "fb_interlinks", "light_fb_secondary", "product_keypress"},
        )
        for key, value in visibility.items():
            if not isinstance(value, bool):
                raise ValueError(f"{path}.visibility.{key} must be a boolean")
    for key, validator in (("function_blocks", _function_block), ("products", _product)):
        for index, entry in enumerate(_list(item.get(key, []), f"{path}.{key}")):
            validator(entry, f"{path}.{key}[{index}]")


def validate_yaml_config(value: object) -> dict[str, Any]:
    """Validate the integration's YAML without contacting the controller."""
    if value is None:
        return {}
    item = _mapping(value, "ihc_mapper", {*CONTROLLER_OPTIONS, "controllers"})
    _overrides(item, "ihc_mapper")
    for index, entry in enumerate(_list(item.get("controllers", []), "ihc_mapper.controllers")):
        path = f"ihc_mapper.controllers[{index}]"
        controller = _mapping(entry, path, {"serial", "id1", "ip", *CONTROLLER_OPTIONS})
        if not any(key in controller for key in ("serial", "id1", "ip")):
            raise ValueError(f"{path} requires serial, id1, or ip")
        if "serial" in controller and (
            not isinstance(controller["serial"], str) or not controller["serial"].strip()
        ):
            raise ValueError(f"{path}.serial must be a non-empty string")
        if "id1" in controller and _project_id_hex(controller["id1"]) is None:
            raise ValueError(f"{path}.id1 must be a hexadecimal project ID of up to eight digits")
        if "ip" in controller and _ip_address(controller["ip"]) is None:
            raise ValueError(f"{path}.ip must be an IP address without a scheme or port")
        _overrides(controller, path)
    return item
