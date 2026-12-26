"""Parse and validate project annotations that affect IHC Mapper entities."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from xml.etree import ElementTree

ENVELOPE_MARKER = "{{HCS:"
RESOURCE_ID = re.compile(r"_0x[0-9a-fA-F]+")
IGNORED_BASIS_ATTRIBUTES = {
    "name",
    "note",
    "note-2",
    "udf",
    "icon",
    "position",
    "helpfile",
    "helpid",
    "documentation_tag",
    "enduser_report",
    "locked",
    "serialnumber",
}
BOOLEAN_RESOURCE_TAGS = {"resource_input", "resource_output", "resource_flag"}
SUPPORTED_ROLES = {"state", "pulse"}
SUPPORTED_ORIGINS = {"lkTable", "lkInherited", "analysis", "user"}


def has_hcs_metadata(project: ElementTree.Element) -> bool:
    """Return whether the project contains an HCS metadata envelope marker."""
    return any(
        ENVELOPE_MARKER in (node.get("note") or "")
        for node in project.iter()
    )


def _unique_json_members(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Reject duplicate keys so note precedence is never ambiguous."""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate member in HCS note")
        result[key] = value
    return result


def _normal_id(value: object) -> str:
    """Normalize a syntactic IHC hexadecimal resource ID."""
    if not isinstance(value, str) or not re.fullmatch(r"_0x[0-9a-fA-F]+", value):
        raise ValueError("Invalid IHC resource ID")
    return f"_0x{int(value[3:], 16):x}"


def integration_metadata(note: str | None) -> dict[str, object] | None:
    """Read the v1 integration object from one XML-decoded note."""
    if not note:
        return None
    start = note.find(ENVELOPE_MARKER)
    if start < 0:
        return None
    tail = note[start + len(ENVELOPE_MARKER) :].lstrip()
    try:
        envelope, end = json.JSONDecoder(
            object_pairs_hook=_unique_json_members
        ).raw_decode(tail)
    except (json.JSONDecodeError, TypeError) as err:
        raise ValueError("Malformed HCS note envelope") from err
    remainder = tail[end:].lstrip()
    if (
        not isinstance(envelope, dict)
        or not remainder.startswith("}}")
        or ENVELOPE_MARKER in remainder[2:]
        or type(envelope.get("version")) is not int
        or envelope["version"] != 1
    ):
        raise ValueError("Unsupported or malformed HCS note envelope")
    integration = envelope.get("integration")
    if integration is None:
        return None
    if (
        not isinstance(integration, dict)
        or type(integration.get("version")) is not int
        or integration["version"] != 1
    ):
        raise ValueError("Unsupported IHC Mapper metadata version")
    return integration


def _canonical_node(
    node: ElementTree.Element, parent_tag: str | None = None
) -> list[object]:
    """Build the contract's XML-independent representation for one node."""
    attributes: dict[str, str] = {}
    for key, value in node.attrib.items():
        if key in IGNORED_BASIS_ATTRIBUTES or key.startswith("master_"):
            continue
        if (
            key == "inivalue"
            and node.tag == "resource_enum"
            and parent_tag == "settings"
        ):
            continue
        if RESOURCE_ID.fullmatch(value):
            value = _normal_id(value)
        attributes[key] = value
    children = [_canonical_node(child, node.tag) for child in node]
    if node.tag == "enum_definition":
        children.sort(key=lambda child: child[1].get("id", ""))
    return [node.tag, attributes, children]


class ProjectMetadataIndex:
    """Indexes and signatures for one immutable, downloaded project."""

    def __init__(self, project: ElementTree.Element) -> None:
        self.project = project
        self.parents = {}
        self.by_id = {}
        self.bases: dict[ElementTree.Element, str] = {}
        for node in project.iter():
            raw_id = node.get("id")
            if raw_id and RESOURCE_ID.fullmatch(raw_id):
                self.by_id[_normal_id(raw_id)] = node
            for child in node:
                self.parents[child] = node


def role_basis(
    project: ElementTree.Element,
    block: ElementTree.Element,
    *,
    index: ProjectMetadataIndex | None = None,
) -> str:
    """Compute the normative hcs-roles-1 SHA-256 digest."""
    if index is None:
        index = ProjectMetadataIndex(project)
    if block in index.bases:
        return index.bases[block]
    parents = index.parents
    by_id = index.by_id

    def owning_element(node: ElementTree.Element | None) -> ElementTree.Element | None:
        while node is not None:
            if node.tag == "functionblock" or node.tag.startswith("product_"):
                return node
            node = parents.get(node)
        return None

    owners: dict[str, ElementTree.Element] = {}
    enums: dict[str, ElementTree.Element] = {}

    def visit(owner: ElementTree.Element) -> None:
        owner_id = _normal_id(owner.get("id"))
        if owner_id in owners:
            return
        owners[owner_id] = owner
        for node in owner.iter():
            if node.get("typedef"):
                try:
                    definition = by_id.get(_normal_id(node.get("typedef")))
                except ValueError:
                    definition = None
                if definition is not None:
                    enums[_normal_id(definition.get("id"))] = definition
            if node.tag == "link_to_resource" and node.get("link"):
                try:
                    linked_node = by_id.get(_normal_id(node.get("link")))
                except ValueError:
                    linked_node = None
                linked_owner = owning_element(
                    parents.get(linked_node) if linked_node is not None else None
                )
                if linked_owner is not None:
                    visit(linked_owner)

    visit(block)
    payload = {
        "owners": [
            [owner_id, _canonical_node(owners[owner_id])]
            for owner_id in sorted(owners)
        ],
        "enums": [
            [enum_id, _canonical_node(enums[enum_id])]
            for enum_id in sorted(enums)
        ],
    }
    encoded = json.dumps(
        payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("ascii")
    basis = "hcs-roles-1:" + hashlib.sha256(encoded).hexdigest()
    index.bases[block] = basis
    return basis


def _project_ids(project: ElementTree.Element) -> dict[str, ElementTree.Element]:
    """Index nodes carrying valid hexadecimal resource IDs."""
    result: dict[str, ElementTree.Element] = {}
    for node in project.iter():
        raw_id = node.get("id")
        if raw_id and RESOURCE_ID.fullmatch(raw_id):
            result[_normal_id(raw_id)] = node
    return result


def _enum_choices(
    setting: ElementTree.Element, by_id: Mapping[str, ElementTree.Element]
) -> tuple[str, set[str]] | None:
    """Validate an enum Setting and return its definition and choice IDs."""
    if setting.tag != "resource_enum":
        return None
    definition_id = setting.get("typedef")
    try:
        definition = by_id.get(_normal_id(definition_id))
    except ValueError:
        return None
    if definition is None or definition.tag != "enum_definition":
        return None
    choices: set[str] = set()
    for choice in definition:
        if choice.tag != "enum_value" or not choice.get("id"):
            continue
        try:
            choices.add(_normal_id(choice.get("id")))
        except ValueError:
            return None
    return definition_id, choices


def _setting_node(
    setting_id: object,
    by_id: Mapping[str, ElementTree.Element],
    parents: Mapping[ElementTree.Element, ElementTree.Element],
    *,
    owning_block: ElementTree.Element | None = None,
) -> tuple[str, set[str]] | None:
    """Validate a public enum Setting reference and its optional owner."""
    try:
        normalized = _normal_id(setting_id)
    except ValueError:
        return None
    setting = by_id.get(normalized)
    if setting is None or setting.tag != "resource_enum":
        return None
    parent = parents.get(setting)
    if parent is None or parent.tag != "settings":
        return None
    if owning_block is not None:
        if parents.get(parent) is not owning_block:
            return None
    enum = _enum_choices(setting, by_id)
    if enum is None:
        return None
    return normalized, enum[1]


def resolve_resource_roles(
    project: ElementTree.Element,
    block: ElementTree.Element,
    *,
    values: Mapping[str, str] | None = None,
    live: bool = True,
    index: ProjectMetadataIndex | None = None,
    normalized_values: Mapping[str, str] | None = None,
) -> dict[int, str]:
    """Return only role declarations valid for the supplied current enum values."""
    try:
        metadata = integration_metadata(block.get("note"))
        if metadata is None or metadata.get("roleBasis") != role_basis(project, block, index=index):
            basis_valid = False
        else:
            basis_valid = True
    except (ValueError, TypeError, json.JSONDecodeError):
        return {}

    entries = metadata.get("resourceRoles", {}) if metadata else {}
    if not isinstance(entries, dict):
        return {}
    if index is None:
        index = ProjectMetadataIndex(project)
    parents = index.parents
    by_id = index.by_id
    public = {
        _normal_id(node.get("id")): node
        for section in ("inputs", "outputs")
        if block.find(section) is not None
        for node in block.find(section)
        if node.tag in BOOLEAN_RESOURCE_TAGS and node.get("id")
    }
    own_settings = block.find("settings")
    own_setting_ids = (
        {
            _normal_id(node.get("id"))
            for node in own_settings.iter()
            if node is not own_settings
            and node.tag == "resource_enum"
            and node.get("id")
        }
        if own_settings is not None
        else set()
    )
    current: Mapping[str, str]
    if normalized_values is not None:
        current = normalized_values
    else:
        normalized: dict[str, str] = {}
        for raw_setting, raw_choice in (values or {}).items():
            try:
                normalized[_normal_id(raw_setting)] = _normal_id(raw_choice)
            except (ValueError, TypeError):
                continue
        current = normalized

    def selected_choice(setting_id: str) -> str | None:
        selected = current.get(setting_id)
        if selected is not None or live:
            return selected
        setting = by_id.get(setting_id)
        if setting is None:
            return None
        try:
            return _normal_id(setting.get("inivalue"))
        except ValueError:
            return None

    result: dict[int, str] = {}
    seen: set[str] = set()
    for raw_target, entry in entries.items():
        try:
            target = _normal_id(raw_target)
            if target in seen or target not in public or not isinstance(entry, dict):
                continue
            seen.add(target)
            origin = entry.get("origin")
            confidence = entry.get("confidence")
            if (
                not isinstance(origin, dict)
                or origin.get("kind") not in SUPPORTED_ORIGINS
                or confidence not in {"high", "medium", "low"}
                or confidence == "low"
            ):
                continue
            if origin["kind"] != "user" and not basis_valid:
                continue

            guards = entry.get("requires", [])
            if not isinstance(guards, list) or len(guards) > 64:
                continue
            guard_ok = True
            for guard in guards:
                if not isinstance(guard, dict):
                    guard_ok = False
                    break
                selector = _setting_node(guard.get("setting"), by_id, parents)
                if selector is None:
                    guard_ok = False
                    break
                try:
                    expected = _normal_id(guard.get("equals"))
                except ValueError:
                    guard_ok = False
                    break
                if expected not in selector[1]:
                    guard_ok = False
                    break
                selected = selected_choice(selector[0])
                if selected is None or selected != expected:
                    guard_ok = False
                    break
            if not guard_ok:
                continue

            definition = entry.get("definition")
            if not isinstance(definition, dict):
                continue
            kind = definition.get("kind")
            if kind == "fixed":
                role = definition.get("role")
            elif kind == "byEnum":
                if definition.get("fallback") != "unknown":
                    continue
                selector = _setting_node(
                    definition.get("setting"),
                    by_id,
                    parents,
                    owning_block=block,
                )
                cases = definition.get("cases")
                if selector is None or not isinstance(cases, dict):
                    continue
                normalized_cases: dict[str, str] = {}
                valid_cases = True
                for choice_id, case_role in cases.items():
                    try:
                        choice_key = _normal_id(choice_id)
                    except ValueError:
                        valid_cases = False
                        break
                    if choice_key in normalized_cases or choice_key not in selector[1]:
                        valid_cases = False
                        break
                    normalized_cases[choice_key] = case_role
                if not valid_cases:
                    continue
                selected = selected_choice(selector[0])
                role = normalized_cases.get(selected) if selected is not None else None
            else:
                continue
            if role in SUPPORTED_ROLES:
                result[int(target[3:], 16)] = role
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
    return result


def referenced_role_settings(
    project: ElementTree.Element,
    block: ElementTree.Element,
    *,
    index: ProjectMetadataIndex | None = None,
) -> set[int]:
    """Find valid enum selectors and guards needed to resolve role metadata."""
    try:
        metadata = integration_metadata(block.get("note"))
        if metadata is None:
            return set()
        entries = metadata.get("resourceRoles", {})
        if not isinstance(entries, dict):
            return set()
        basis_valid = metadata.get("roleBasis") == role_basis(project, block, index=index)
    except (ValueError, TypeError, json.JSONDecodeError):
        return set()

    if index is None:
        index = ProjectMetadataIndex(project)
    parents = index.parents
    by_id = index.by_id
    public_ids = {
        _normal_id(node.get("id"))
        for section in ("inputs", "outputs")
        if block.find(section) is not None
        for node in block.find(section)
        if node.tag in BOOLEAN_RESOURCE_TAGS and node.get("id")
    }
    references: set[int] = set()
    for target, entry in entries.items():
        try:
            if _normal_id(target) not in public_ids or not isinstance(entry, dict):
                continue
            origin = entry.get("origin")
            if (
                not isinstance(origin, dict)
                or origin.get("kind") not in SUPPORTED_ORIGINS
                or entry.get("confidence") not in {"high", "medium"}
                or (origin["kind"] != "user" and not basis_valid)
            ):
                continue
            definition = entry.get("definition")
            if not isinstance(definition, dict):
                continue
            selectors: list[tuple[str, set[str]]] = []
            if definition.get("kind") == "byEnum":
                selector = _setting_node(
                    definition.get("setting"),
                    by_id,
                    parents,
                    owning_block=block,
                )
                if selector is None or definition.get("fallback") != "unknown":
                    continue
                cases = definition.get("cases")
                if not isinstance(cases, dict):
                    continue
                if any(
                    role not in SUPPORTED_ROLES
                    or _normal_id(choice) not in selector[1]
                    for choice, role in cases.items()
                ):
                    continue
                selectors.append(selector)
            elif definition.get("kind") != "fixed" or definition.get("role") not in SUPPORTED_ROLES:
                continue

            guards = entry.get("requires", [])
            if not isinstance(guards, list) or len(guards) > 64:
                continue
            for guard in guards:
                if not isinstance(guard, dict):
                    selectors = []
                    break
                selector = _setting_node(guard.get("setting"), by_id, parents)
                if selector is None or _normal_id(guard.get("equals")) not in selector[1]:
                    selectors = []
                    break
                selectors.append(selector)
            for setting_id, _ in selectors:
                references.add(int(setting_id[3:], 16))
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
    return references


def product_entity_type(note: str | None, *, eligible: bool) -> str | None:
    """Return an explicit switch/light preference for an eligible actuator."""
    if not eligible:
        return None
    try:
        metadata = integration_metadata(note)
    except (ValueError, TypeError, json.JSONDecodeError):
        return None
    if metadata is None:
        return None
    preference = metadata.get("ihcMapper")
    if not isinstance(preference, dict):
        return None
    entity_type = preference.get("entityType")
    return entity_type if entity_type in {"switch", "light"} else None



def resolve_function_block_light_outputs(
    project: ElementTree.Element | None,
    block_nodes: Mapping[int, ElementTree.Element],
    *,
    index: ProjectMetadataIndex | None = None,
) -> set[int]:
    """Return output IDs explicitly selected as function-block lights by HCS."""
    if project is None:
        return set()

    if index is None:
        index = ProjectMetadataIndex(project)
    result: set[int] = set()
    for block in block_nodes.values():
        try:
            metadata = integration_metadata(block.get("note"))
            if metadata is None:
                continue
            preference = metadata.get("ihcMapper")
            if not isinstance(preference, dict) or preference.get("entityType") != "light":
                continue

            origin = preference.get("origin")
            if origin not in {"user", "automatic"}:
                continue
            target = _normal_id(preference.get("outputResource"))
            outputs = block.find("outputs")
            if outputs is None:
                continue
            direct_outputs = {
                _normal_id(node.get("id"))
                for node in outputs
                if node.tag in {"resource_output", "resource_flag", "resource_light_level"}
                and node.get("id")
            }
            if target not in direct_outputs:
                continue
            if origin == "automatic" and metadata.get("roleBasis") != role_basis(
                project, block, index=index
            ):
                continue
            result.add(int(target[3:], 16))
        except (ValueError, TypeError, json.JSONDecodeError):
            continue
    return result


def resolve_project_roles(
    project_root: ElementTree.Element | None,
    block_nodes: Mapping[int, ElementTree.Element],
    runtime_values: Mapping[int, object],
    *,
    index: ProjectMetadataIndex | None = None,
) -> dict[int, str]:
    """Resolve all block declarations from current runtime enum choice IDs."""
    if project_root is None:
        return {}
    if index is None:
        index = ProjectMetadataIndex(project_root)
    values: dict[str, str] = {}
    for setting_id, raw_choice in runtime_values.items():
        try:
            if isinstance(raw_choice, str) and raw_choice.lower().startswith("_0x"):
                choice_id = _normal_id(raw_choice)
            elif isinstance(raw_choice, int) and not isinstance(raw_choice, bool):
                choice_id = f"_0x{raw_choice:x}"
            elif isinstance(raw_choice, str):
                choice_id = f"_0x{int(raw_choice, 10):x}"
            else:
                continue
        except (ValueError, TypeError):
            continue
        values[f"_0x{setting_id:x}"] = choice_id

    resolved: dict[int, str] = {}
    for block in block_nodes.values():
        resolved.update(
            resolve_resource_roles(
                project_root, block, live=True, index=index, normalized_values=values
            )
        )
    return resolved


def controller_defaults(project: ElementTree.Element | None) -> dict[str, object]:
    """Read optional project-level HCS defaults in Mapper's YAML shape."""
    if project is None or project.tag != "utcs_project":
        return {}
    groups = project.find("./groups")
    if groups is None:
        return {}
    try:
        integration = integration_metadata(groups.get("note"))
    except ValueError:
        return {}
    if not integration:
        return {}
    mapper = integration.get("ihcMapper")
    if not isinstance(mapper, dict):
        return {}
    defaults = mapper.get("controllerDefaults")
    if not isinstance(defaults, dict):
        return {}
    result: dict[str, object] = {}
    if defaults.get("unlinkedFbInputs") in ("pulse", "state"):
        result["unlinked_fb_inputs"] = defaults["unlinkedFbInputs"]
    visibility = defaults.get("visibility")
    if isinstance(visibility, dict):
        valid = {
            key: visibility[key]
            for key in ("fb", "fb_interlinks", "light_fb_secondary", "product_keypress")
            if isinstance(visibility.get(key), bool)
        }
        if valid:
            result["visibility"] = valid
    return result


def merge_controller_defaults(
    hcs_defaults: dict[str, object], local: dict[str, object]
) -> dict[str, object]:
    """Merge project defaults with local YAML, which always takes precedence."""
    merged = dict(hcs_defaults)
    merged.update(local)
    hcs_visibility = hcs_defaults.get("visibility")
    local_visibility = local.get("visibility")
    if isinstance(hcs_visibility, dict) and isinstance(local_visibility, dict):
        merged["visibility"] = {**hcs_visibility, **local_visibility}
    return merged
