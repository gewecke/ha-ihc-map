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
