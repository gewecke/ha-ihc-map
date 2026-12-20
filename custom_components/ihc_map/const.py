"""Constants for IHC Map."""

from typing import Final

DOMAIN: Final = "ihc_map"
CONF_AREA_MAPPINGS: Final = "area_mappings"
# Product codes determine the Home Assistant entity domain for product outputs.
OUTLET_PRODUCT_IDS: Final = frozenset({"_0x2201", "_0x4201", "_0x4204"})
LIGHT_PRODUCT_IDS: Final = frozenset(
    {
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
        "_0x4406",
        "_0x4409",
    }
)
SIREN_PRODUCT_IDS: Final = frozenset({"_0x2203", "_0x2204"})
VALVE_PRODUCT_IDS: Final = frozenset({"_0x2205", "_0x2206"})
FAN_PRODUCT_IDS: Final = frozenset({"_0x220c"})
# Product codes whose Boolean inputs represent physical button presses. Other
# product inputs (for example contact and motion sensors) need stateful sensor
# entities and are deliberately handled separately.
BUTTON_PRODUCT_IDS: Final = frozenset(
    {
        "_0x104",
        "_0x105",
        "_0x106",
        "_0x21000007",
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
        "_0x2301",
        "_0x2302",
        "_0x2303",
        "_0x2304",
        "_0x4101",
        "_0x4102",
        "_0x4103",
        "_0x4104",
        "_0x4105",
        "_0x4106",
        "_0x4404",
        "_0x4406",
        "_0x4407",
        "_0x4408",
        "_0x4501",
        "_0x4502",
    }
)

