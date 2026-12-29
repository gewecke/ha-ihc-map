"""Regression checks for the product catalogue and code-based classifications."""

import importlib.util
from pathlib import Path
import unittest

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components" / "ihc_mapper"


def load_module(name):
    """Load a dependency-free integration module without importing Home Assistant."""
    spec = importlib.util.spec_from_file_location(name, COMPONENT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ProductCatalogueTest(unittest.TestCase):
    def test_new_products_have_names_and_classifications(self):
        catalog = load_module("product_catalog")
        const = load_module("const")
        buttons = "2119 211a 211b 211c 211d 211e 2126 2127 4401 4402".split()
        lights = "4301 4302 4305 4401 4402".split()
        sensors = "2120 2122 2123 2133".split()
        other = "2210 2211 2212 2213".split()
        for code in buttons + lights + sensors + other:
            with self.subTest(code=code):
                self.assertIsNotNone(catalog.product_model(f"_0x{code}"))
        for codes, classification in (
            (buttons, const.BUTTON_PRODUCT_IDS),
            (lights, const.LIGHT_PRODUCT_IDS),
            (sensors, const.BINARY_SENSOR_PRODUCT_IDS),
            (["2122", "2123"], const.MEASUREMENT_PRODUCT_IDS),
            (["2211", "2212"], const.VALVE_PRODUCT_IDS),
        ):
            for code in codes:
                with self.subTest(code=code):
                    self.assertIn(f"_0x{code}", classification)

    def test_ambiguous_code_keeps_existing_temperature_mapping(self):
        catalog = load_module("product_catalog")
        const = load_module("const")
        self.assertIn("Temperature", catalog.product_model("_0x2125"))
        self.assertIn("_0x2125", const.MEASUREMENT_PRODUCT_IDS)
        self.assertNotIn("_0x2125", const.BUTTON_PRODUCT_IDS)


    def test_2125_resource_variants(self):
        catalog = load_module("product_catalog")
        cases = (
            (["resource_temperature", "resource_input"], "temperature"),
            (["dataline_input"] * 3, "button"),
            (["dataline_input"] * 2, "unknown"),
            (["dataline_input"] * 3 + ["resource_input"], "unknown"),
            (["dataline_input"] * 3 + ["resource_temperature"], "temperature"),
        )
        for tags, expected in cases:
            with self.subTest(tags=tags):
                self.assertEqual(catalog.product_variant("_0x2125", tags), expected)
        self.assertIsNone(catalog.product_variant("_0x2126", ["dataline_input"] * 3))


if __name__ == "__main__":
    unittest.main()
