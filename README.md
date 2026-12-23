# IHC Mapper

IHC Mapper is a Home Assistant custom integration for connecting an LK IHC
controller and exposing devices and runtime resources from its running project.

A key concept in IHC Mapper is mapping IHC locations to Home Assistant areas,
so discovered entities appear in the right place.

IHC Mapper automatically discovers all products in the installation from the
controller's running project and maps them to Home Assistant devices and
entities according to their type. It includes a complete IHC product catalogue
to help create the right entities, such as lights, switches, plugs, fans, and
temperature sensors. Function blocks and their resources are mapped as devices
too.

Devices are populated with entities and event handlers that match their
functions. IHC represents both Boolean states and pulses as Boolean resources,
so IHC Mapper uses several strategies to determine their intended meaning.

Product codes determine how products are represented in Home Assistant.
Depending on the product, outputs can become lights, outlet switches, sirens,
valves, fans, or generic switches. Product inputs can provide press and release
events and momentary controls, while sensor inputs expose their supported
readings. Function-block resources are mapped from their datatype and
direction, with project links and HCS metadata used to interpret roles and
light outputs where needed.

[House Control Studio (HCS)](https://gewecke.studio/hcs) performs advanced
analysis of IHC projects and supplies key metadata to the controller. IHC Mapper
uses that metadata to identify resource roles and apply product preferences,
helping the integration interpret each project optimally. For example, HCS can
indicate that a wall plug should appear as a light in Home Assistant.
## Install

For **Home Assistant 2026.11 and later**, use the built-in Marketplace:

1. Go to **Settings → Marketplace → Add from link**.
2. Enter `https://github.com/gewecke/ha-ihc-map` and add the repository. Connect
   GitHub if Home Assistant prompts you.
3. Open **IHC Mapper** in the Marketplace and select **Install**. Home Assistant
   opens the setup flow when the integration is ready.

For **earlier Home Assistant versions with HACS**, open HACS → **⋮ → Custom
repositories**, add `https://github.com/gewecke/ha-ihc-map` as an **Integration**,
then download IHC Mapper. Restart Home Assistant and add it from **Settings →
Devices & services → Add integration**.

## Set up

1. If the setup flow did not open after installation, add **IHC Mapper** from
   **Settings → Devices & services → Add integration**.
2. Enter the controller hostname or IP address and credentials. The
   username and password start as `admin`; replace them if your controller
   uses different credentials. Bare hostnames and IP addresses use `http://`
   automatically. You can enter an explicit `http://` or `https://` URL when
   needed; an optional port can follow the hostname.
3. Review the discovered IHC locations and map them to Home Assistant areas.
   Locations whose names match existing area names are preselected.

The integration downloads the project currently running on the controller.
It uses one authenticated controller client and pooled HTTP session per
configured controller. HTTPS accepts the controller's self-signed certificate.

## Devices and entities

The controller is represented as an **IHC Controller** device. Its device
details include the controller serial, firmware, hardware revision, and brand.
Diagnostic entities provide the project name, project IDs, IP address, time
zone, and daylight-saving setting. Controller diagnostics also include resource
read request, write request, and received update totals for the current
connection, plus rolling counts per minute and per hour. These counters are
tracked locally and add no controller polling.

Products and function blocks are registered as devices linked to the controller
and assigned to the area mapped from their IHC location. Product device models
are selected from the product code; the product's name or installation
placement does not determine its entity type.

Product outputs use the entity type assigned to their product code: lights,
outlet switches, sirens, valves, fans, or generic switches. For supported
products with writable On/Off actuators, an HCS project preference can select
an On/Off light or switch. A local IHC Mapper preference takes precedence over
the HCS preference, which takes precedence over the product catalogue. This
does not add brightness or other capabilities. Supported product inputs
include momentary button controls, hidden by default, and hidden button event entities. Discrete sensor
inputs appear as binary sensors. Supported temperature, humidity, and
illuminance readings appear as sensors.

Function-block resources are mapped by datatype and direction. When valid HCS
State/Pulse metadata exists for a resource, it takes precedence over
link-based inference. Otherwise, IHC Mapper uses its existing project-link
rules. Setting-dependent HCS roles use the current controller setting and are
re-evaluated when that setting changes. A local IHC Mapper role override takes
precedence over HCS metadata.

- Boolean inputs are switches or momentary button controls. Pulse inputs also
  provide press and release events.
- Boolean State outputs are read/write switches. If HCS selects one as
  a light output, it is a read/write on/off light instead.
- Boolean Pulse outputs are exposed as press and release events. Mapper does
  not offer Pulse outputs as writable controls.
- Numeric outputs are sensors, except light-level outputs, which are read/write
  dimmable lights.


## House Control Studio metadata

HCS's advanced project analysis can provide key metadata in the
controller's running project. When HCS updates the controller, this metadata is
made available automatically to IHC Mapper. Mapper uses it to interpret
resources whose purpose cannot be determined from the raw datatype alone and
to apply HCS's project-specific product preferences. This helps IHC Mapper
create the most accurate entities for the project.

To have HCS analyse the project and update the controller's metadata:

1. Go **Online** in HCS to load the controller's current project.
2. **Save** it to the Library. HCS adds the analysis metadata automatically.
   Leave **Create new project** unchecked.
3. Open **Explorer → Upload** and upload the loaded project.
4. Wait for the controller to restart, then let **IHC Mapper reload the
   project**.

HCS metadata can specify:

- Whether a function-block Boolean resource represents a **State** or a
  **Pulse**. When valid metadata is present, it takes precedence over Mapper's
  link-based inference.
- A function-block resource's role based on the current value of a project
  setting. Mapper updates the role when that setting changes.
- Whether supported product outputs should be represented as lights or
  switches. A local IHC Mapper preference takes precedence over the HCS
  preference.
- Whether a function-block output should be represented as a light. Boolean
  State outputs become on/off lights, and light-level outputs remain dimmable
  lights. Pulse outputs remain events.

HCS metadata is optional. If it is missing or unusable, Mapper silently uses
its normal project parsing and inference rules. HCS supplies interpretation
metadata; IHC Mapper still connects to the controller and creates and updates
the Home Assistant entities.

The controller device includes an **HCS Metadata present** diagnostic. It
reports **Not present** when no HCS metadata marker is found, **Detected** when
metadata is present but no interpretation currently uses it, and **Applied**
when at least one HCS function-block role or light selection, or product
preference, is currently used. A local Mapper override takes precedence and does not count as an HCS
preference being applied.

## Slave light groups

A slave group lets an IHC light or plug output control one or more Home
Assistant entities. Create and manage groups in **Settings → Devices & services
→ Helpers → Create helper → Group**:

- Use a **Light Group** for IHC light outputs when brightness should be
  forwarded, or for plug outputs that should control lights.
- Use a **Switch Group** when the targets are switches, such as smart plugs,
  and only on/off control is needed. Light outputs can also use Switch Groups,
  but they do not forward brightness to them.

On the IHC Mapper device page, choose the group in that output's **Slave group**
selector. Light and plug outputs list both light groups and switch groups.
Group areas are included in labels when available. Each IHC output can follow
one group. Put multiple members in the HA group when one IHC output should
control several targets.

The IHC output is the master. When it changes, IHC Mapper updates the selected
group:

- A dimmable IHC output sends brightness to a Light Group. At level zero, the
  group turns off; at a nonzero level, it turns on at that brightness.
- All outputs send only on or off to a Switch Group. Binary product lights and
  plug outputs also send only on or off to Light Groups.

HA handles group members according to their capabilities. For example, an
on/off-only member can still turn on when a dimmable group receives a nonzero
level. Commands made directly to the group are not written back to the IHC
output.

Wireless product devices expose battery diagnostics. Their battery percentage is
synthetic because the controller reports normal/low status rather than a
percentage. The battery status entity is hidden by default, and the RSSI
diagnostic is disabled by default. Where project links exist, they are exposed
as diagnostic metadata on the corresponding device.

The `ihc_mapper.apply_visibility_rules` service reapplies current visibility
and enabled defaults to existing entities. It resets manual hidden/disabled
choices and reloads entries when enabled states change, so controller
subscriptions match the updated set.

Entity unique IDs use decimal IHC resource IDs. Renaming a product, function
block, location, or resource therefore does not change its resource-based entity
ID.

## Current limitations and planned work

Public function-block configuration variables are exposed as Home
Assistant configuration controls where their datatype is supported: switches,
numbers, selects, dates, and times. Changes are applied immediately to the
running controller. They do not update the project's `.vis` file.

Private function-block variables are exposed as diagnostic sensors and are
disabled by default. Disabled private variables are excluded from the
controller's initial reads and subscriptions. Reload the integration after
enabling or disabling these entities so the controller subscription set is
rebuilt; dynamic subscription changes are not supported yet.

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
