"""Rule-based default visibility for IHC Mapper entities."""

from __future__ import annotations

from collections.abc import Callable

from .const import BUTTON_PRODUCT_IDS
from .controller import IHCFunctionBlockResource, IHCRunningProject


def function_block_resource_hidden_by_default(
    resource: IHCFunctionBlockResource,
) -> bool:
    """Hide a function-block resource linked only to the opposite FB direction."""
    return (
        resource.direction == "inputs"
        and resource.linked_only_to_function_block_output
    ) or (
        resource.direction == "outputs"
        and resource.linked_only_to_function_block_input
    )


def hidden_function_block_entity_unique_ids(
    project: IHCRunningProject,
) -> set[str]:
    """Return unique IDs of function-block resources hidden by current rules."""
    hidden: set[str] = set()
    for location in project.locations:
        for element in location.elements:
            if element.kind != "function_block":
                continue
            for resource in element.function_block_resources:
                if not function_block_resource_hidden_by_default(resource):
                    continue
                prefix = (
                    "ihc_input_" if resource.direction == "inputs" else "ihc_output_"
                )
                hidden.add(f"{prefix}{resource.id}")
    return hidden


def keypress_button_unique_ids(
    project: IHCRunningProject, metadata_roles: dict[int, str]
) -> set[str]:
    """Return unique IDs of product and function-block keypress buttons."""
    unique_ids: set[str] = set()
    for location in project.locations:
        for element in location.elements:
            if (
                element.kind == "product"
                and (element.product_identifier or "").lower() in BUTTON_PRODUCT_IDS
            ):
                unique_ids.update(
                    f"ihc_input_{resource.id}" for resource in element.inputs
                )
            elif element.kind == "function_block":
                unique_ids.update(
                    f"ihc_input_{resource.id}"
                    for resource in element.function_block_resources
                    if resource.direction == "inputs"
                    and function_block_input_is_pulse(resource, metadata_roles)
                )
    return unique_ids


def disabled_by_default_entity_unique_ids(
    project: IHCRunningProject,
) -> set[str]:
    """Return unique IDs for entities disabled by default."""
    disabled: set[str] = set()
    for location in project.locations:
        for element in location.elements:
            if element.kind == "product" and element.wireless_serial_number is not None:
                disabled.add(f"ihc_rssi_{element.id}")
            elif element.kind == "function_block":
                disabled.update(
                    f"ihc_private_{resource.id}"
                    for resource in element.function_block_private_variables
                )
    return disabled



def function_block_resource_role(
    resource: IHCFunctionBlockResource, metadata_roles: dict[int, str]
) -> str:
    """Return a valid HCS role, or retain Mapper's established inference."""
    if resource.id in metadata_roles:
        return metadata_roles[resource.id]
    return "pulse" if resource.keypress_input else "state"


def function_block_input_is_pulse(
    resource: IHCFunctionBlockResource, metadata_roles: dict[int, str]
) -> bool:
    """Let valid HCS metadata override the input link-based pulse inference."""
    return (
        function_block_resource_role(resource, metadata_roles) == "pulse"
        if resource.id in metadata_roles
        else resource.keypress_input
    )


def function_block_output_is_binary_state(
    resource: IHCFunctionBlockResource, metadata_roles: dict[int, str]
) -> bool:
    """Identify writable binary state outputs that can drive slave labels."""
    return (
        resource.direction == "outputs"
        and resource.resource_type in {
            "resource_input", "resource_output", "resource_flag", "resource_holiday"
        }
        and function_block_resource_role(resource, metadata_roles) != "pulse"
    )


def unlinked_function_block_role_defaults(
    project: IHCRunningProject, role: str | None
) -> dict[int, str]:
    """Return a fallback role for unlinked Boolean function-block inputs."""
    if role not in ("state", "pulse"):
        return {}
    return {
        resource.id: role
        for location in project.locations
        for element in location.elements
        if element.kind == "function_block"
        for resource in element.function_block_resources
        if resource.direction == "inputs"
        and resource.resource_type == "resource_input"
        and not resource.linked
    }


def controller_visibility_defaults(
    project: IHCRunningProject,
    function_blocks_visible: bool | None,
    product_keypress_visible: bool | None,
    function_block_interlinks_visible: bool | None = None,
) -> dict[tuple[str | None, str], bool]:
    """Build optional controller defaults for runtime I/O and product buttons."""
    defaults: dict[tuple[str | None, str], bool] = {}
    for location in project.locations:
        for element in location.elements:
            if element.kind == "function_block":
                for resource in element.function_block_resources:
                    visible = function_blocks_visible
                    if (
                        function_block_interlinks_visible is not None
                        and function_block_resource_hidden_by_default(resource)
                    ):
                        visible = function_block_interlinks_visible
                    if visible is None:
                        continue
                    prefix = "ihc_input_" if resource.direction == "inputs" else "ihc_output_"
                    for suffix in ("", "_events"):
                        defaults[(None, f"{prefix}{resource.id}{suffix}")] = visible
            elif (
                element.kind == "product"
                and product_keypress_visible is not None
                and (element.product_identifier or "").lower() in BUTTON_PRODUCT_IDS
            ):
                for resource in element.inputs:
                    defaults[("button", f"ihc_input_{resource.id}")] = product_keypress_visible
    return defaults


def entity_visibility_default(entity, defaults: dict[tuple[str | None, str], bool]) -> bool | None:
    """Look up a controller default for an entity registry entry."""
    return defaults.get(
        (entity.domain, entity.unique_id), defaults.get((None, entity.unique_id))
    )


def light_function_block_visibility_defaults(
    project: IHCRunningProject,
    is_main_light: Callable,
    secondary_visible: bool | None,
) -> dict[tuple[str | None, str], bool]:
    """Show main lights and apply the configured default to their other outputs."""
    defaults: dict[tuple[str | None, str], bool] = {}
    if secondary_visible is None:
        return defaults
    for location in project.locations:
        for element in location.elements:
            if element.kind != "function_block":
                continue
            outputs = [
                resource for resource in element.function_block_resources
                if resource.direction == "outputs"
            ]
            main_ids = {
                resource.id for resource in outputs if is_main_light(element, resource)
            }
            if not main_ids:
                continue
            for resource in outputs:
                visible = True if resource.id in main_ids else secondary_visible
                for suffix in ("", "_events"):
                    defaults[(None, f"ihc_output_{resource.id}{suffix}")] = visible
    return defaults
