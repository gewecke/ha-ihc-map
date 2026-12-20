"""Constants for IHC Map."""

from typing import Final

DOMAIN: Final = "ihc_map"
CONF_AREA_MAPPINGS: Final = "area_mappings"
# IHC product IDs whose Boolean outputs belong in HA's light domain.
BINARY_LIGHT_PRODUCT_IDS: Final = frozenset({"_0x2202"})

