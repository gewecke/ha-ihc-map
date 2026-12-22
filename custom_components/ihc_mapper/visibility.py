"""Rule-based default visibility for IHC Mapper entities."""

from __future__ import annotations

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
