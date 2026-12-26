"""Regression tests for old and new Home Assistant Repairs APIs."""

import importlib
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


def _load_mapper_modules():
    """Load the isolated YAML setup path without requiring a full HA install."""
    package = types.ModuleType("_ihc_mapper_regression")
    package.__path__ = [
        str(Path(__file__).resolve().parents[1] / "custom_components" / "ihc_mapper")
    ]
    ha = types.ModuleType("homeassistant")
    helpers = types.ModuleType("homeassistant.helpers")
    helpers.issue_registry = types.SimpleNamespace()
    with patch.dict(
        sys.modules,
        {
            "_ihc_mapper_regression": package,
            "homeassistant": ha,
            "homeassistant.helpers": helpers,
        },
    ):
        repairs = importlib.import_module("_ihc_mapper_regression.yaml_repairs")
        schema = importlib.import_module("_ihc_mapper_regression.yaml_schema")
    return repairs, schema


repairs, schema = _load_mapper_modules()


class RepairsCompatibilityTest(unittest.TestCase):
    def exercise_api(self, supports_entry_id):
        issues = {}
        severity = types.SimpleNamespace(WARNING="warning")

        def delete(hass, domain, issue_id):
            issues.pop((domain, issue_id), None)

        # These deliberately use explicit signatures. The old one rejects
        # config_entry_id just as older Home Assistant versions do.
        def create_old(
            hass, domain, issue_id, *, is_fixable, severity,
            translation_key, translation_placeholders
        ):
            issues[(domain, issue_id)] = {"details": translation_placeholders}

        def create_new(
            hass, domain, issue_id, *, config_entry_id=None, is_fixable,
            severity, translation_key, translation_placeholders
        ):
            issues[(domain, issue_id)] = {
                "entry_id": config_entry_id, "details": translation_placeholders
            }

        registry = types.SimpleNamespace(
            async_create_issue=create_new if supports_entry_id else create_old,
            async_delete_issue=delete,
            IssueSeverity=severity,
        )
        resource = types.SimpleNamespace(
            id=123, direction="outputs", resource_type="resource_output"
        )
        block = types.SimpleNamespace(
            id=10, kind="function_block", function_block_resources=[resource], function_block_settings=[]
        )
        project = types.SimpleNamespace(
            locations=[types.SimpleNamespace(elements=[block])]
        )
        entry = types.SimpleNamespace(entry_id="controller-a")
        config = schema.validate_yaml_config({
            "function_blocks": [
                {"resource_id": 123, "role": "state", "visible": False},
                {"resource_id": 999, "visible": True},
            ]
        })

        # The real config-entry setup calls this helper before continuing
        # with entity setup and notification registration.
        continued = []

        def setup_stage(config):
            result = repairs.resolve_and_report_yaml_overrides(
                object(), entry, project, config
            )
            continued.append(True)
            return result

        with patch.object(repairs, "ir", registry):
            roles, _, _, visibility = setup_stage(config)
            self.assertEqual(roles, {123: "state"})
            self.assertIs(visibility["ihc_output_123"], False)
            self.assertEqual(continued, [True])
            key = ("ihc_mapper", "yaml_overrides_controller-a")
            self.assertIn(key, issues)
            self.assertIn("999", issues[key]["details"]["details"])
            if supports_entry_id:
                self.assertEqual(issues[key]["entry_id"], entry.entry_id)

            # Reload with the invalid override removed. Other controllers'
            # warnings must not be deleted.
            other_key = ("ihc_mapper", "yaml_overrides_controller-b")
            issues[other_key] = {}
            corrected = schema.validate_yaml_config({
                "function_blocks": [
                    {"resource_id": 123, "role": "state", "visible": False}
                ]
            })
            roles, _, _, visibility = setup_stage(corrected)
            self.assertEqual(roles, {123: "state"})
            self.assertIs(visibility["ihc_output_123"], False)
            self.assertEqual(continued, [True, True])
            self.assertNotIn(key, issues)
            self.assertIn(other_key, issues)

    def test_older_api(self):
        self.exercise_api(False)

    def test_newer_api(self):
        self.exercise_api(True)


if __name__ == "__main__":
    unittest.main()
