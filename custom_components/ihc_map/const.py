"""Constants for IHC Map."""

from typing import Final

DOMAIN: Final = "ihc_map"
CONF_AREA_MAPPINGS: Final = "area_mappings"
# IHC product IDs whose Boolean relay output controls a lamp and belongs in HA's light domain.
RELAY_LIGHT_PRODUCT_IDS: Final = frozenset({"_0x4202"})

