"""Non-blocking Repairs reporting for YAML overrides."""

from __future__ import annotations

from inspect import Parameter, signature
from typing import TYPE_CHECKING, Any

from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN
from .yaml_overrides import resolve_yaml_overrides, yaml_override_issues
from .yaml_native import compile_native_yaml

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


def _supports_config_entry_id() -> bool:
    """Check the installed HA API without assuming a Core version."""
    try:
        parameter = signature(ir.async_create_issue).parameters.get("config_entry_id")
    except (TypeError, ValueError):
        return False
    return parameter is not None and parameter.kind in (
        Parameter.POSITIONAL_OR_KEYWORD, Parameter.KEYWORD_ONLY
    )


def _update_yaml_override_issue(
    hass: HomeAssistant, entry: ConfigEntry, issues: list[str]
) -> None:
    """Report skipped overrides without preventing the entry from loading."""
    issue_id = f"yaml_overrides_{entry.entry_id}"
    if not issues:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    limit = 20
    details = "\n".join(f"- {issue}" for issue in issues[:limit])
    if len(issues) > limit:
        details += f"\n- And {len(issues) - limit} more."
    kwargs: dict[str, Any] = {
        "is_fixable": False,
        "severity": ir.IssueSeverity.WARNING,
        "translation_key": "yaml_override_skipped",
        "translation_placeholders": {"details": details},
    }
    if _supports_config_entry_id():
        kwargs["config_entry_id"] = entry.entry_id
    ir.async_create_issue(hass, DOMAIN, issue_id, **kwargs)


def resolve_and_report_yaml_overrides(
    hass: HomeAssistant, entry: ConfigEntry, project: Any, config: dict[str, Any],
    values: dict[int, object] | None = None,
) -> tuple[dict[int, str], dict[int, str], dict[int, str], dict[str, bool]]:
    """Resolve valid overrides and report skipped ones during entry setup."""
    compiled, _, _, native_issues = compile_native_yaml(project, config, values or {})
    _update_yaml_override_issue(
        hass, entry, native_issues + yaml_override_issues(project, compiled)
    )
    return resolve_yaml_overrides(project, compiled)
