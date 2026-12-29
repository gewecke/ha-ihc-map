"""Constants for IHC Mapper."""

from typing import Final

DOMAIN: Final = "ihc_mapper"
CONF_AREA_MAPPINGS: Final = "area_mappings"
CONF_PRODUCT_ENTITY_OVERRIDES: Final = "product_entity_overrides"
CONF_FUNCTION_BLOCK_ROLE_OVERRIDES: Final = "function_block_role_overrides"
CONF_SLAVE_LABEL_TARGETS: Final = "slave_label_targets"
# Product codes determine the Home Assistant entity domain for product outputs.
OUTLET_PRODUCT_IDS: Final = frozenset(
    {"_0x2201", "_0x4201", "_0x4203", "_0x4204", "_0x4205"}
)
PRODUCT_ENTITY_PREFERENCE_IDS: Final = frozenset(
    {
        "_0x2201",
        "_0x4201",
        "_0x4203",
        "_0x4204",
        "_0x4205",
        "_0x4404",
        "_0x4407",
        "_0x2702",
        "_0x2703",
        "_0x2707",
    }
)
LIGHT_PRODUCT_IDS: Final = frozenset(
    {
        "_0x4301",
        "_0x4302",
        "_0x4305",
        "_0x4401",
        "_0x4402",
        "_0x21000007",
        "_0x2202",
        "_0x2301",
        "_0x2302",
        "_0x2303",
        "_0x2304",
        "_0x4202",
        "_0x4303",
        "_0x4304",
        "_0x4306",
        "_0x4404",
        "_0x4406",
        "_0x4407",
        "_0x4409",
    }
)
SIREN_PRODUCT_IDS: Final = frozenset({"_0x2203", "_0x2204"})
VALVE_PRODUCT_IDS: Final = frozenset({"_0x2205", "_0x2206", "_0x2211", "_0x2212"})
FAN_PRODUCT_IDS: Final = frozenset({"_0x220c"})
# Product codes whose Boolean inputs represent physical button presses. Other
# product inputs (for example contact and motion sensors) need stateful sensor
# entities and are deliberately handled separately.
BUTTON_PRODUCT_IDS: Final = frozenset(
    {
        "_0x2119",
        "_0x211a",
        "_0x211b",
        "_0x211c",
        "_0x211d",
        "_0x211e",
        "_0x2126",
        "_0x2127",
        "_0x4401",
        "_0x4402",
        "_0x104",
        "_0x105",
        "_0x106",
        "_0x21000001",
        "_0x21000002",
        "_0x21000003",
        "_0x2101",
        "_0x2102",
        "_0x2103",
        "_0x2104",
        "_0x2105",
        "_0x2106",
        "_0x2107",
        "_0x2108",
        "_0x210d",
        "_0x2113",
        "_0x211f",
        "_0x2130",
        "_0x2131",
        "_0x2132",
        "_0x4303",
        "_0x4304",
        "_0x4306",
        "_0x4101",
        "_0x4102",
        "_0x4103",
        "_0x4104",
        "_0x4105",
        "_0x4404",
        "_0x4406",
        "_0x4408",
        "_0x4409",
        "_0x4501",
        "_0x4502",
    }
)

# Product codes whose discrete inputs are sensor states rather than key presses.
BINARY_SENSOR_PRODUCT_IDS: Final = frozenset(
    {
        "_0x2120",
        "_0x2122",
        "_0x2123",
        "_0x2133",
        "_0x21000004",
        "_0x2109",
        "_0x210a",
        "_0x210b",
        "_0x210c",
        "_0x210e",
        "_0x210f",
        "_0x210g",
        "_0x2110",
        "_0x2111",
        "_0x2112",
        "_0x2114",
        "_0x2115",
        "_0x4106",
        "_0x2124",
        "_0x2125",
        "_0x2135",
        "_0x2136",
        "_0x2138",
        "_0x2139",
        "_0x2701",
        "_0x2705",
        "_0x2706",
    }
)

# Product codes that publish numeric temperature, humidity, and illuminance
# resources. Calibration settings are excluded when sensor entities are built.
MEASUREMENT_PRODUCT_IDS: Final = frozenset(
    {"_0x2122", "_0x2123", "_0x2124", "_0x2125", "_0x2135", "_0x2136", "_0x2138", "_0x2139"}
)

