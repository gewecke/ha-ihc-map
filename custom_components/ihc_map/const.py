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

