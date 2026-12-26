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
include momentary button controls and button event entities, both hidden by default. Discrete sensor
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

## Slave labels

A slave label lets an IHC product state output, a function-block binary state
output, or a function-block light output control one or more Home Assistant
entities. Pulse outputs do not have slave selectors. Create a label in
**Settings → Areas, labels & zones → Labels**, then assign it to the desired
entities, devices, or areas.

On the IHC device page, choose the label in that output's **Slave label**
selector under **Configuration**. Regular binary function-block outputs send
on/off commands, just like binary light outputs. Each eligible output has its
own selector, and one label can be shared by multiple outputs. A label can
contain multiple endpoints.

### Example: Follow an IHC light level with a Zigbee light

1. Create a Home Assistant label, such as **Living room light**.
2. Assign that label to the Zigbee light entity in Home Assistant.
3. Open the IHC function-block device page. Under **Configuration**, select
   **Living room light** in the **Slave label** selector for the light-level
   output.

The Zigbee light now follows the IHC light level, including on/off and brightness
when supported. No Home Assistant automation is needed. To control several
lights together, assign the same label to each light.

IHC Mapper checks the label members when Home Assistant registry changes occur.
It caches endpoints that support on/off, or brightness when supported, so IHC
output changes can use the prepared targets directly. Targets assigned through
a device or area label follow Home Assistant's label target expansion.

- On/off IHC outputs send on/off to eligible endpoints.
- Dimmable IHC outputs send brightness to light endpoints that support it.
  At level zero, the target turns off. At a nonzero level, it turns on at that
  brightness.
- Dimmable IHC outputs send the IHC percentage from 0 to 100 to number and
  input number endpoints whose configured range includes that full range.
- Dimmable IHC outputs send on/off to endpoints that do not support brightness.

The IHC output is the master. Commands made directly to a slave endpoint do
not write back to IHC. If a selected label is deleted, IHC Mapper clears that
output's slave assignment.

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


## YAML entity overrides

Use `configuration.yaml` to override automatic mapping for selected products
and function blocks. IDs are decimal IHC IDs. Restart Home Assistant after
editing the configuration.

```yaml
ihc_mapper:
  function_blocks:
    - element_id: 1234567
      entity_type: light
      visible: true
      resources:
        - resource_id: 1522525
          entity_type: switch
          visible: false
    - resource_id: 1522530
      role: pulse
  products:
    - element_id: 1234568
      entity_type: light
      visible: true
```

For function blocks, `entity_type` can be `light` or `switch` for binary
outputs. `role` can be `state` or `pulse` for Boolean resources. A pulse
resource cannot also be a light or switch. An element-level entity type applies
to its eligible binary outputs; individual resources can override it.
Product entity types apply only to products eligible for the light/switch
preference. Native dimming and specialized product types retain their mapping.

`visible` is optional. Set it to `true` or `false` to override the default
visibility of the element's I/O entities or an individual resource. It does
not enable disabled entities. Entities explicitly hidden by a user remain hidden.
Without an override, the existing mapping and visibility rules apply.

With one controller, the top-level lists apply to it. To scope overrides to a
project, use its ID1 in `controllers`. Quote ID1 as eight hexadecimal digits.
A section is ignored when the loaded project's ID1 does not match. You can also
select by controller serial, or specify both fields to require both to match.
Two controllers running the same project can share an ID1. You can also use
`ip` to match the configured controller IP address. All specified selectors
must match. Quote IP addresses and omit the scheme and port.

```yaml
ihc_mapper:
  controllers:
    - id1: "10163A02"
      function_blocks:
        - resource_id: 1522525
          entity_type: light
          visible: true
```

To restrict a section to one physical controller as well, add its serial:

```yaml
ihc_mapper:
  controllers:
    - id1: "10163A02"
      serial: "CN1234567890"
      products:
        - element_id: 1234568
          entity_type: light
```

To select a controller by IP address, use:

```yaml
ihc_mapper:
  controllers:
    - ip: "192.168.4.11"
      id1: "10163A02"
      function_blocks:
        - element_id: 1234567
          entity_type: light
```

This section applies only when both the configured IP and project ID1 match.
