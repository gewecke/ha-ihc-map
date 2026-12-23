# IHC Mapper

IHC Mapper is a Home Assistant custom integration for connecting an LK IHC
controller and exposing devices and runtime resources from its running project.

A key concept of IHC Mapper is that IHC locations are mapped to Home Assistant 
areas, which allows all discovered entities to show up in the right place.

All products in the installation are auto-discovered from the controllers' 
running project file and mapped into Home Assistant devices and entities 
according to their type. IHC Mapper include a complete IHC product catalogue
which will create lights, switches, plugs, fans, temperature sensors etc etc.
Function blocks and their resources are mapped as devices too.

Devices are populated with appropriate entities and event handlers in
accordance with their function. As IHC do not have a concept of boolean states
versus pulse (they are the same), IHC Mapper implement several strategies to
determine this.

The product catalogue ensure wall switches produce key press events, but outputs
create state switches. This also include adding buttons to simulate keypress
of eg FUGA wall switches from HA Dashboards (or automations)
As function block input and output function cannot be determined from the product
catalogue, source and link based categorisation is used. 

IHC Mapper automatically utilize analysis metadata from [House Conntrol Studio (HCS)](https://gewecke.studio/hcs)
for more accurate deteremination, as well as certain remaps from HCS, like having
a wall plug show up as a light in Home Assistant.

## Install

In HACS, add `https://github.com/gewecke/ha-ihc-map.git` as a custom 
repository with the category **Integration**, install **IHC Mapper**, then 
restart Home Assistant.

## Set up

1. Add **IHC Mapper** from **Settings → Devices & services → Add integration**.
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
include momentary button controls and button event entities. Discrete sensor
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
- Boolean outputs are binary sensors for State roles, or press and release
  events for Pulse roles.
- Numeric outputs are sensors, except light-level outputs, which are dimmable
  lights.


## House Control Studio metadata

IHC Mapper can use analysis metadata provided by [House Control Studio
(HCS)](https://gewecke.studio/hcs) when that metadata is present in the
controller's running project. When HCS has updated the controller, the
controller provides this metadata automatically to IHC Mapper. It helps Mapper
interpret IHC resources whose purpose cannot be determined from the raw
datatype alone.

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

HCS metadata is optional. If it is missing or unusable, Mapper silently uses
its normal project parsing and inference rules. HCS supplies interpretation
metadata; IHC Mapper still connects to the controller and creates and updates
the Home Assistant entities.

The controller device includes an **HCS Metadata present** diagnostic. It
reports **Not present** when no HCS metadata marker is found, **Detected** when
metadata is present but no interpretation currently uses it, and **Applied**
when at least one HCS function-block role or product preference is currently
used. A local Mapper override takes precedence and does not count as an HCS
preference being applied.

## Slave light groups

A slave group lets an IHC light or plug output control one or more Home
Assistant entities. Create and manage groups in **Settings → Devices & services
→ Helpers → Create helper → Group**:

- Use a **Light Group** for IHC light outputs. For plug outputs, you can use a
  Light Group if you want the plug to control lights.
- Use a **Switch Group** for IHC plug outputs when the targets are switches,
  such as smart plugs.

On the IHC Mapper device page, choose the group in that output's **Slave group**
selector. Plug outputs list both light and switch groups; other light outputs
list light groups only. Group areas are included in labels when available. Each
IHC output can follow one group. Put multiple members in the HA group when one
IHC output should control several targets.

The IHC output is the master. When it changes, IHC Mapper updates the selected
group:

- A dimmable IHC output sends its level as brightness. At level zero, the group
  turns off; at a nonzero level, it turns on at that brightness.
- Binary product lights and plug outputs send only on or off.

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
