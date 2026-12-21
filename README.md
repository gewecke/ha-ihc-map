# IHC Mapper

IHC Mapper is a Home Assistant custom integration for exposing the structure and
runtime state of an LK IHC installation in Home Assistant. It maps IHC
locations to Home Assistant areas and discovers IHC products and function
blocks from the running project.

## Controller and project discovery

Controller setup and location mapping have been implemented and verified in a
live Home Assistant instance against an IHC controller:

- Configure a controller URL (HTTP or HTTPS), username, and password.
- Keep one authenticated IHC client and one pooled HTTP session per controller.
- Accept the controller's self-signed certificate for that configured endpoint.
- Download the active project and identify its IHC locations.
- Map IHC location IDs to existing Home Assistant areas.
- Discover each location's products and function blocks.
- Register discovered elements as devices linked to their IHC controller and
  assign them to their mapped Home Assistant area.

The integration downloads the running project, discovers its locations,
products, and function blocks, and lets the user map locations to Home
Assistant areas. Discovered products and function blocks are registered as
devices linked to their controller and assigned to the mapped area. Known
products use the selected English name from the HCS catalogue, with the IHC
product ID retained as the device model ID.

Product outputs are exposed using the Home Assistant entity type selected by
the IHC product code. Socket products, receiver relays, and relay pucks are
outlet switches. Lamp and dimmer products, plus combined relay products
`_0x4404` and `_0x4407`, are lights,
sounder products are sirens, solenoid valves are valves, and the fan product
is a fan. Other Boolean outputs remain generic switches.
Each entity uses its decimal IHC resource ID in its stable unique ID and is
attached to the product device and its mapped area. A product's sole output is
unnamed so Home Assistant can show it as the device's main entity.

Function-block resources are mapped by their resource datatype and direction.
Known button product inputs are exposed as both momentary Home Assistant
button controls and event entities. The button control simulates a short press
in the controller; the event entity reports press and release transitions.
Function-block Boolean inputs linked to known switch keypress resources, and
unlinked Boolean inputs for now, are also button controls with event entities.
Other Boolean inputs are switches, and Boolean outputs are binary sensors.
Numeric inputs are number controls, and numeric outputs are sensors, except
`resource_light_level` outputs, which are dimmable lights. Numeric temperature,
humidity, and illuminance datatypes supply their corresponding units.
Function-block entity IDs use the decimal resource ID.

## Current capabilities and next steps

- Discover IHC locations, products, function blocks, and their resources.
- Let the user map IHC locations to Home Assistant areas.
- Expose supported product outputs as native Home Assistant entities.
- Expose known button product inputs as Home Assistant button controls and
  event entities, with separate press and release events and stable resource
  based entity IDs.
- Expose supported discrete sensor inputs as binary sensors.
- Expose product temperature, humidity, and illuminance readings as sensors.
- Expose Boolean and numeric function-block inputs and outputs by datatype.
- Keep configuration and diagnostics separate from ordinary controls.

See [the architecture notes](docs/architecture.md) for the initial design and
the decisions that remain open.

## Development layout

The custom integration lives in `custom_components/ihc_mapper/`, following
Home Assistant's custom integration layout.

## Third-party software

IHC Mapper uses the `ihcsdk` Python package by Jens Nielsen for communication with
IHC controllers, including runtime value notifications. The package is
available from [PyPI](https://pypi.org/project/ihcsdk/) and its source is at
[dingusdk/PythonIhcSdk](https://github.com/dingusdk/PythonIhcSdk). It is
licensed under GPL-3.0-or-later. IHC Mapper depends on the published package; it
does not include a copy of the SDK source.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the dependency notice.

## Project status

Controller connection, location mapping, project element discovery, product
output entities, button events, discrete product input sensors, and numeric
climate sensor readings are implemented. Function block resource entities
remain future work. The public repository can be installed as a custom
integration through Home Assistant's Marketplace/HACS; a versioned release has
not yet been published.
