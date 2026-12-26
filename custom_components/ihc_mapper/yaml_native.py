"""Resolve conditional YAML options against the loaded project and live Settings."""

from __future__ import annotations

from typing import Any

from .yaml_overrides import _id

_ROLES = ("state", "pulse")
_LIGHT_TYPES = {"resource_output", "resource_flag", "resource_light_level"}
_BOOLEAN_TYPES = {"resource_input", "resource_output", "resource_flag"}


def _choice(value: object) -> int | None:
    """Parse the actual enum choice ID, never a caption or ordinal."""
    if isinstance(value, str) and value.lower().startswith("_0x"):
        try:
            return int(value[3:], 16)
        except ValueError:
            return None
    return _id(value)


def compile_native_yaml(
    project: Any, config: dict[str, Any], values: dict[int, object]
) -> tuple[dict[str, Any], dict[int, int | None], set[int], list[str]]:
    """Compile a copy for this setup, retaining the original YAML definitions."""
    result = dict(config)
    result["function_blocks"] = [
        {**item, **({"resources": [dict(child) if isinstance(child, dict) else child
                                  for child in item["resources"]]}
                    if isinstance(item.get("resources"), list) else {})}
        if isinstance(item, dict) else item
        for item in config.get("function_blocks", [])
    ]
    blocks = {
        e.id: e for loc in project.locations for e in loc.elements
        if e.kind == "function_block"
    }
    settings = {
        s.id: (e.id, {choice_id for choice_id, _ in s.enum_choices})
        for e in blocks.values() for s in e.function_block_settings
        if s.resource_type == "resource_enum" and s.enum_type_id is not None
        and s.enum_choices
    }
    selections: dict[int, int | None] = {}
    references: set[int] = set()
    issues: list[str] = []

    def selector(raw: object, owner: int | None, path: str):
        sid = _id(raw)
        found = settings.get(sid)
        if found is None or (owner is not None and found[0] != owner):
            issues.append(f"{path}: public enum Setting not found in expected block")
            return None
        references.add(sid)
        return sid, found[1]

    def compile_role(item: dict, owner: int | None, path: str) -> None:
        role = item.get("role")
        has_guards = "role_when" in item
        guards = item.pop("role_when", None)
        if "role" not in item and not has_guards:
            return
        active = True
        if has_guards:
            if not isinstance(guards, list) or len(guards) > 64:
                issues.append(f"{path}: invalid role_when")
                active = False
            else:
                for guard in guards:
                    if not isinstance(guard, dict) or set(guard) != {"setting_id", "value"}:
                        issues.append(f"{path}: invalid role_when guard")
                        active = False
                        continue
                    ref = selector(guard["setting_id"], None, path)
                    value = _id(guard["value"])
                    if ref is None or value is None or value not in ref[1]:
                        issues.append(f"{path}: invalid guard choice")
                        active = False
                    elif _choice(values.get(ref[0])) != value:
                        active = False
        if isinstance(role, dict):
            if set(role) != {"setting_id", "cases", "default"} or role.get("default") != "auto":
                issues.append(f"{path}: invalid conditional role")
                active = False
            else:
                ref = selector(role.get("setting_id"), owner, path)
                cases = role.get("cases")
                normalized = {}
                if ref is None or not isinstance(cases, dict) or not cases:
                    issues.append(f"{path}: invalid conditional cases")
                    active = False
                else:
                    for raw, case_role in cases.items():
                        cid = _id(raw)
                        if cid is None or cid not in ref[1] or case_role not in _ROLES or cid in normalized:
                            issues.append(f"{path}: invalid conditional choice")
                            active = False
                        else:
                            normalized[cid] = case_role
                    role = normalized.get(_choice(values.get(ref[0])))
        elif role not in _ROLES:
            if "role" in item or has_guards:
                issues.append(f"{path}: invalid role")
            active = False
        if active and role in _ROLES:
            item["role"] = role
        else:
            item.pop("role", None)

    for index, item in enumerate(result.get("function_blocks", [])):
        if not isinstance(item, dict):
            continue
        path = f"function_blocks[{index}]"
        owner = _id(item.get("element_id"))
        block = blocks.get(owner)
        if "light_output" in item:
            raw = item.pop("light_output")
            target = _id(raw)
            valid = block is not None and (
                raw is None or target is not None and any(
                    r.id == target and r.direction == "outputs" and r.resource_type in _LIGHT_TYPES
                    for r in block.function_block_resources
                )
            )
            if valid:
                selections[owner] = target
            else:
                issues.append(f"{path}: invalid light_output for function block")
        if "resource_id" in item:
            rid = _id(item.get("resource_id"))
            resource_owner = next(
                (b.id for b in blocks.values() if any(r.id == rid for r in b.function_block_resources)),
                None,
            )
            if resource_owner is not None:
                compile_role(item, resource_owner, path)
        for child_index, child in enumerate(item.get("resources", [])):
            if not isinstance(child, dict):
                continue
            rid = _id(child.get("resource_id"))
            if block is None or not any(r.id == rid for r in block.function_block_resources):
                continue  # Ownership is reported by the normal override validator.
            compile_role(child, owner, f"{path}.resources[{child_index}]")
    return result, selections, references, issues
