# IHC Mapper

IHC Mapper is a Home Assistant custom integration for connecting an LK IHC
controller and exposing devices and runtime resources from its running project.
IHC locations can be mapped to Home Assistant areas.

## Install

In HACS, add `gewecke/ha-ihc-map` as a custom repository with the category
**Integration**, install **IHC Mapper**, then restart Home Assistant.

## Set up

1. Add **IHC Mapper** from **Settings → Devices & services → Add integration**.
2. Enter the controller URL, username, and password. Include `http://` or
   `https://` in the URL; an optional port can follow the hostname.
3. Review the discovered IHC locations and map them to Home Assistant areas.
   Locations whose names match existing area names are preselected.

The integration downloads the project currently running on the controller.
It uses one authenticated controller client and pooled HTTP session per
configured controller. HTTPS accepts the controller's self-signed certificate.

## Devices and entities

The controller is represented as an **IHC Controller** device. Its device
details include the controller serial, firmware, hardware revision, and brand.
Diagnostic entities provide the project name, project IDs, IP address, uptime,
time zone, and daylight-saving setting.

Products and function blocks are registered as devices linked to the controller
and assigned to the area mapped from their IHC location. Product device models
are selected from the product code; the product's name or installation
placement does not determine its entity type.

Product outputs use the entity type assigned to their product code: lights,
outlet switches, sirens, valves, fans, or generic switches. Supported product
inputs include momentary button controls and button event entities. Discrete
sensor inputs appear as binary sensors. Supported temperature, humidity, and
illuminance readings appear as sensors.

Function-block resources are mapped by datatype and direction:

- Boolean inputs are switches or momentary button controls, based on their
  project links. Keypress inputs also provide press and release events.
- Boolean outputs are binary sensors.
- Numeric inputs are number controls.
- Numeric outputs are sensors, except light-level outputs, which are dimmable
  lights.

Wireless product devices expose battery diagnostics. Their battery percentage is
synthetic because the controller reports normal/low status rather than a
percentage. The RSSI diagnostic is disabled by default. Each device also
retains its IHC link information as diagnostic metadata.

Entity unique IDs use decimal IHC resource IDs. Renaming a product, function
block, location, or resource therefore does not change its resource-based entity
ID.

## Current limitations and planned work

Function-block configuration variables and private variables are not exposed
yet. Planned work is to add configuration entities for public settings and
diagnostic entities for private variables, disabled by default. Controller
subscriptions should include only enabled entities. Until subscription changes
are handled dynamically, reload the integration after enabling or disabling
entities.

The integration loads the running project during setup. Reload it after
changing the controller project to discover updated devices and resources.
Other follow-up work is listed in the [architecture notes](docs/architecture.md).

## Third-party software

IHC Mapper uses the `ihcsdk` Python package by Jens Nielsen for communication
with IHC controllers, including runtime value notifications. The package is
available from [PyPI](https://pypi.org/project/ihcsdk/) and its source is at
[dingusdk/PythonIhcSdk](https://github.com/dingusdk/PythonIhcSdk). It is
licensed under GPL-3.0-or-later. IHC Mapper depends on the published package; it
does not include a copy of the SDK source.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the dependency notice.
