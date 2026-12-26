"""Regression tests for native YAML and live Setting resolution."""
import importlib
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
package = types.ModuleType("_native_test")
package.__path__ = [str(ROOT / "custom_components" / "ihc_mapper")]
sys.modules[package.__name__] = package
native = importlib.import_module("_native_test.yaml_native")
schema = importlib.import_module("_native_test.yaml_schema")
overrides = importlib.import_module("_native_test.yaml_overrides")
metadata = importlib.import_module("_native_test.metadata")


def resource(id, kind="resource_output", direction="outputs"):
    return types.SimpleNamespace(id=id, resource_type=kind, direction=direction)


def setting(id, choices):
    return types.SimpleNamespace(id=id, resource_type="resource_enum",
                                 enum_type_id=1, enum_choices=tuple((c, str(c)) for c in choices))


def block(id, resources, settings):
    return types.SimpleNamespace(id=id, kind="function_block",
                                 function_block_resources=resources,
                                 function_block_settings=settings)


class NativeYamlTest(unittest.TestCase):
    def setUp(self):
        self.project = types.SimpleNamespace(locations=[types.SimpleNamespace(elements=[
            block(256, [resource(257), resource(258, "resource_input", "inputs"),
                        resource(260), resource(261, "resource_light_level")],
                  [setting(259, [513, 514])]),
            block(300, [resource(301)], [setting(302, [601, 602])]),
        ])])
        self.config = {"function_blocks": [{
            "element_id": 256, "light_output": 261, "resources": [
                {"resource_id": 257, "role": {"setting_id": 259,
                 "cases": {513: "state", 514: "pulse"}, "default": "auto"}},
                {"resource_id": 258, "role": "state", "role_when": [
                    {"setting_id": 302, "value": 601}]},
                {"resource_id": 260, "role": "pulse"},
            ]}]}
        schema.validate_yaml_config(self.config)

    def test_runtime_reload_and_fallback(self):
        for values, expected in [
            ({259: 513, 302: 601}, {257: "state", 258: "state", 260: "pulse"}),
            ({259: 514, 302: 602}, {257: "pulse", 260: "pulse"}),
            ({}, {260: "pulse"}),
        ]:
            compiled, lights, refs, issues = native.compile_native_yaml(self.project, self.config, values)
            roles, _, _, _ = overrides.resolve_yaml_overrides(self.project, compiled)
            self.assertEqual(roles, expected)
            self.assertEqual(lights, {256: 261})
            self.assertEqual(refs, {259, 302})
            self.assertFalse(issues)
        self.assertIsInstance(self.config["function_blocks"][0]["resources"][0]["role"], dict)

    def test_invalid_isolated_and_reset(self):
        self.config["function_blocks"][0]["light_output"] = None
        self.config["function_blocks"][0]["resources"][0]["role"]["setting_id"] = 302
        self.config["function_blocks"][0]["resources"][1]["role_when"][0]["value"] = 999
        compiled, lights, _, issues = native.compile_native_yaml(self.project, self.config, {302: 601})
        roles, _, _, _ = overrides.resolve_yaml_overrides(self.project, compiled)
        self.assertEqual(roles, {260: "pulse"})
        self.assertEqual(lights, {256: None})
        self.assertTrue(issues)

    def test_wrong_output_and_choices(self):
        self.config["function_blocks"][0]["light_output"] = 301
        self.config["function_blocks"][0]["resources"][0]["role"]["cases"][999] = "pulse"
        compiled, lights, _, issues = native.compile_native_yaml(self.project, self.config, {259: 513})
        roles, _, _, _ = overrides.resolve_yaml_overrides(self.project, compiled)
        self.assertNotIn(257, roles)
        self.assertEqual(roles[260], "pulse")
        self.assertEqual(lights, {})
        self.assertTrue(issues)

    def test_groups_note_only(self):
        import json
        note = "{{HCS: " + json.dumps({"version": 1, "integration": {"version": 1,
            "ihcMapper": {"controllerDefaults": {"unlinkedFbInputs": "state"}}}}) + " }}"
        root = ET.Element("utcs_project", note=note)
        ET.SubElement(root, "groups", note="ordinary notes")
        self.assertEqual(metadata.controller_defaults(root), {})
        root.find("groups").set("note", note)
        self.assertEqual(metadata.controller_defaults(root), {"unlinked_fb_inputs": "state"})


if __name__ == "__main__":
    unittest.main()
