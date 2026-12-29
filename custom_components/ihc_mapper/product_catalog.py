"""English product names from the HCS Visual product catalogue."""

from __future__ import annotations

from collections.abc import Iterable

PRODUCT_NAMES: dict[str, str] = {
    "_0x2119": "1-button push button",
    "_0x2120": "PIR presence sensor",
    "_0x2122": "Temperature sensor with room and floor temperature and setpoint",
    "_0x2123": "Temperature sensor with room temperature and setpoint",
    "_0x2126": "3-button push button with 3 LEDs",
    "_0x2127": "5-button push button",
    "_0x2133": "Humidity and temperature contact sensor",
    "_0x2210": "Heater",
    "_0x2211": "Heating valve (normally closed)",
    "_0x2212": "Heating valve (normally open)",
    "_0x2213": "Shutter / blind",
    "_0x4301": "Socket dimmer (1-button control)",
    "_0x4302": "Lamp outlet dimmer (1-button control)",
    "_0x4305": "Dimmer (1-button control)",
    "_0x4401": "Combined dimmer (2-button, 1-button control)",
    "_0x4402": "Combined dimmer (4-button, 1-button control)",
    "_0x211a": "1-button push button with 1 LED",
    "_0x211b": "2-button push button with 2 LEDs",
    "_0x211c": "5-button push button with 3 LEDs",
    "_0x211d": "6-button push button with 4 LEDs",
    "_0x211e": "8-button push button with 4 LEDs",
    "_0x104": "Mini Modul 1-button switch",
    "_0x105": "Mini Modul 2-button switch",
    "_0x106": "Mini Modul 3-button switch",
    "_0x107": "LED",
    "_0x21000001": "Beolink 4",
    "_0x21000002": "Beolink 5000",
    "_0x21000003": "Beolink 1000",
    "_0x21000004": "OPUS 66 PIR motion sensor, 24 V",
    "_0x21000007": "Dimmer 350LR/600CR/1000LR",
    "_0x2101": "LK FUGA 2-button switch",
    "_0x2102": "LK 4-button switch",
    "_0x2103": "LK FUGA 6-button switch",
    "_0x2104": "LK FUGA 2-button switch with 1 LED",
    "_0x2105": "LK FUGA 4-button switch with 2 LEDs",
    "_0x2106": "LK OPUS 4-button switch with 4 LEDs",
    "_0x2107": "LK FUGA 6-button switch with 3 LEDs",
    "_0x2108": "LK 4-button status switch with 4 LEDs",
    "_0x2109": "Magnetic contact set",
    "_0x210a": "Smoke detector",
    "_0x210b": "Gas detector",
    "_0x210c": "Water leak sensor",
    "_0x210d": "16-button IR remote control",
    "_0x210e": "PIR motion sensor",
    "_0x210f": "Alarm PIR motion sensor",
    "_0x210g": "PIR motion sensor with twilight relay",
    "_0x2110": "Twilight relay",
    "_0x2111": "Alarm keypad",
    "_0x2112": "Tamper circuit",
    "_0x2113": "Doorbell push button",
    "_0x2114": "Twilight relay with sunlight sensor",
    "_0x2115": "Backup module",
    "_0x211f": "8-button IR remote control",
    "_0x2124": "Temperature sensor",
    "_0x2125": "Temperature sensor with logging",
    "_0x2130": "LK FUGA 2-button switch with 4 LEDs",
    "_0x2131": "LK OPUS 2-button switch with 4 LEDs",
    "_0x2132": "LK FUGA 3-button switch with 3 LEDs",
    "_0x2135": "Humidity and temperature sensor",
    "_0x2136": "Lux and temperature sensor",
    "_0x2138": "Humidity and temperature sensor with logging",
    "_0x2139": "Lux and temperature sensor with logging",
    "_0x2201": "Socket outlet",
    "_0x2202": "Lamp outlet",
    "_0x2203": "Indoor sounder",
    "_0x2204": "Outdoor sounder",
    "_0x2205": "Normally closed solenoid valve",
    "_0x2206": "Normally open solenoid valve",
    "_0x2207": "1–10 V output",
    "_0x2208": "Door lock",
    "_0x2209": "Doorbell",
    "_0x220a": "Thermal actuator",
    "_0x220b": "Circulation pump",
    "_0x220c": "Fan",
    "_0x220d": "Water heater",
    "_0x220e": "Electric radiator",
    "_0x220f": "Electric underfloor heating",
    "_0x2301": "Touch UniDimmer",
    "_0x2302": "2-button UniDimmer",
    "_0x2303": "Touch dimmer",
    "_0x2304": "2-button dimmer",
    "_0x2313": "S0 Device",
    "_0x2701": "Custom input",
    "_0x2702": "Custom output with scene",
    "_0x2703": "Custom output",
    "_0x2704": "Controller Link OUT",
    "_0x2705": "Controller Link IN",
    "_0x2706": "Custom input with logging",
    "_0x2707": "Custom output with logging",
    "_0x4101": "2-button wireless battery push button",
    "_0x4102": "4-button wireless battery push button",
    "_0x4103": "6-button wireless battery push button",
    "_0x4104": "Wireless remote control",
    "_0x4105": "Key fob",
    "_0x4106": "Input puck",
    "_0x4201": "Wireless relay power socket",
    "_0x4202": "Wireless lamp outlet with relay",
    "_0x4203": "Receiver relay",
    "_0x4204": "Plug-in relay socket",
    "_0x4205": "Relay puck",
    "_0x4303": "Plug-in dimmer socket",
    "_0x4304": "Wireless lamp outlet with dimmer",
    "_0x4306": "Universal dimmer",
    "_0x4404": "Wireless combined unit with relay (4-button)",
    "_0x4406": "Wireless combined unit with dimmer (4-button)",
    "_0x4407": "Modified wireless combined unit with relay",
    "_0x4408": "Modified wireless combined unit (4-button)",
    "_0x4409": "LED Dimmer 2 Channel M36",
    "_0x4501": "2-button blind control with local lock",
    "_0x4502": "4-button blind control",
}


def product_model(product_identifier: str | None) -> str | None:
    """Return the selected English display name for a known product ID."""
    if not product_identifier:
        return None
    identifier = product_identifier.strip().lower()
    if identifier.startswith("0x"):
        identifier = f"_{identifier}"
    return PRODUCT_NAMES.get(identifier)


def product_variant(product_identifier: str | None, child_tags: Iterable[str]) -> str | None:
    """Distinguish the two regional definitions sharing product code 2125."""
    if (product_identifier or "").strip().lower() != "_0x2125":
        return None
    tags = tuple(child_tags)
    if "resource_temperature" in tags:
        return "temperature"
    if tags.count("dataline_input") == 3 and not any(
        tag.startswith("resource_") for tag in tags
    ):
        return "button"
    return "unknown"
