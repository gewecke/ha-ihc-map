# Initial architecture notes

These notes record the first milestone and the design constraints learned from
HCS and Home Assistant's existing IHC client. The initial connection and area
mapping code is present; controller testing and entity behavior remain later
steps.

## First milestone requirements

1. The setup flow accepts a complete controller URL (with `http://` or
   `https://`), username, and password. The protocol is inferred from the URL;
   custom ports are part of the URL.
2. One authenticated controller client owns one reusable HTTP session and
   connection pool for the active config entry. Operations must not construct
   a new client per location or entity. The initial config flow uses a
   temporary client to validate credentials and discover locations, then
   closes it before Home Assistant starts the persistent entry client.
3. HTTPS encrypts traffic but disables certificate-chain and hostname
   verification for the configured controller, because IHC controllers use
   self-signed certificates. HTTP is also supported as an explicit choice; do
   not silently downgrade HTTPS after a failure.
4. Authenticate, wait for the controller to be ready, and download the active
   project. Prefer segmented project download to reduce controller load.
5. Read the direct `group` children under the project `groups` element as IHC
   locations. Retain each location's project ID and display name.
6. Present the discovered locations in setup and let the user map each one to
   an existing Home Assistant area. Persist mappings by IHC location ID, not
   by display name, so renames do not discard them.
7. Discover project `product_*` nodes and `functionblock` nodes within each
   location, retaining their type, project ID, name, and model metadata.
8. Register the controller as the hub device. Register each product and
   function block as a device linked to that controller, and assign it to the
   HA area mapped from its IHC location.
9. Create output entities for product resources. Use the IHC product code to
   choose the Home Assistant entity domain and applicable device class. Socket
   products are outlet switches, lamp and dimmer products are lights, sounders
   are sirens, solenoid valves are valves, and fan products are fans. Other
   Boolean outputs remain generic switches. Use decimal IHC resource IDs in
   stable entity unique IDs.

## HCS and existing Home Assistant findings

- HCS keeps controller communication behind a single controller client and
  connection manager. Its project download uses controller project revision
  information and segmented reads.
- The existing Home Assistant integration uses the `ihcsdk` controller
  wrapper. Its controller wrapper owns one `IHCSoapClient`, which owns one
  `requests.Session`; project download and later operations use that session.
- The SDK's HTTPS implementation pins a bundled certificate. The IHC Mapper
  integration therefore needs a controller-scoped TLS adapter that accepts
  the configured controller's self-signed certificate while retaining the
  SDK's session and pool.
- A `requests.Session` is a pool, not a guarantee of exactly one TCP socket.
  Concurrent operations such as a future long poll may use more than one
  socket while still sharing one authenticated client and pool.
- HCS's project parser identifies locations at
  `utcs_project/groups/group`, retaining each group's `id` and `name`.
- IHC products and function blocks are declared inside their project location
  groups. Products use `product_*` elements and function blocks use
  `functionblock`; both expose a project `id` and display `name`.
- Product `product_identifier` values are matched against the English HCS
  product catalogue. Duplicate HCS IDs use the user-selected generic name.
  Unknown products display as `Unknown Product (<product_identifier>)`; the
  raw product identifier remains the HA device model ID.
- The active project's display name is stored in
  `utcs_project/project_info/@description`, and its ID2 is the root `id2`
  attribute. HCS formats valid IDs as eight uppercase hexadecimal digits.
  Use the title format `Name (ID2) [hostname]`, or `ID ID1 (ID2) [hostname]`
  when the description is missing. Omit an unavailable ID.
- Home Assistant's reconfigure flow should update the controller URL and
  credentials without requiring the user to delete the entry or its mappings.

## Data path

1. Connect to an IHC controller and read the active project and runtime values.
2. Normalize project locations, products, function blocks, and resources into
   an integration-owned model.
3. Associate IHC locations with Home Assistant areas.
4. Build entities from the normalized model and route supported control
   operations back to the controller.

The Home Assistant integration should keep controller operations behind a
small client interface. Controller communication and project parsing should
stay behind that interface so they can be developed independently from entity
behavior.

## Entity organization

The current concept separates entities into these groups:

- **Controls**: stateful outputs and supported control points.
- **Sensors**: input and measured state.
- **Configuration**: user-adjustable project or function-block settings.
- **Diagnostics**: internal variables and connection/project health.

Known button products expose each Boolean input as both a Home Assistant
button control and an event entity. The control writes a short true/false pulse
to the controller input; the event entity reports press and release transitions
as `press_start` and `press_end`. Product codes select which products have
button semantics; sensor products expose discrete signals as binary sensors,
and climate product codes expose their measured temperature, humidity, and
illuminance resources as numeric sensors. Calibration resources remain outside
the measurement mapping.
Function-block resources are selected from the explicit `inputs` and `outputs`
groups. For Boolean inputs, compare each `<link_to_resource>` pair with links
from input resources on known switch products. A match produces a momentary
button control; currently an unlinked Boolean input does too. Transitions on
these function-block inputs are also exposed as `press_start` and `press_end`
events. Other Boolean inputs are generic switches, and Boolean outputs are
binary sensors. Numeric inputs become number controls; numeric outputs become
sensors, except `resource_light_level` outputs, which become dimmable lights.
Temperature, humidity, and illuminance types add their datatype-defined units.
The function-block model/type does not affect entity type or device class.
Dates, times, weekdays, and enum resources are not yet exposed because their
runtime representations and value options need explicit handling.

## Identity and area mapping

- Use stable IHC resource IDs for entity identity while the resource exists.
- Product and function-block device identifiers use their element resource ID
  (`ihc_product_<id>` and `ihc_functionblock_<id>`). Product output entity
  identifiers use the output resource ID (`ihc_output_<id>`), and product input
  entities use the input resource ID (`ihc_input_<id>`), both formatted as
  decimal integers.
- Treat IHC locations as the source for Home Assistant area assignments.
- Keep the mapping configurable and stored with the config entry, rather than
  changing the controller project.
- Reconcile renamed locations and resources without changing entity IDs when
  their underlying IHC IDs remain stable.
- Keep each product/function block's containing IHC location ID in the
  normalized project model. The location-to-area mapping applies to every
  element in that project location.
- HA's native device model cannot nest child devices. Use the controller as
  the hub, register each project element as a device linked to that controller,
  and use the mapped area to retain the project location in HA. For product
  device names, use the IHC `position` (Placement) field, falling back to the
  IHC `name` field when placement is empty. Keep the function block's instance
  name as its device name. Prefix its model/type field with
  `Function Block: <master_name>` and use `master_type` when `master_name` is
  absent.

## Open decisions after the first milestone

- Project parsing and product/function-block definition source.
- How product configuration resources and unsupported function-block datatypes
  map to HA entities.
- Entity mapping rules for remaining supported products and function blocks.
- Recovery behavior when a project changes or a resource disappears.
- How mappings handle newly discovered locations and deleted locations.

## Later-stage TODOs

- Review SDK notification shutdown and recovery. The current five-second
  disconnect timeout can expire while a long poll is still active. Consider
  an upstream SDK improvement with configurable polling, interruptible retry
  waits, shutdown checks before reauthentication, and session closure after
  the notification worker exits. Consider generation checks to reject late
  callbacks after unload. Test network failures and rapid reloads, and measure
  controller traffic before changing the polling duration. Keep the current
  SDK and shutdown behavior until a safe approach has been validated.

- Review controller polling for further optimization. One real installation has
  94 devices and 1,312 entities, and became sluggish after IHC Mapper was
  installed. The sluggishness and UI command delay cleared after per-resource
  coordinator update filtering was added in 0.2.44, so bulk update fanout is a
  likely contributor. Check whether polling frequency or coverage can be
  reduced further without missing controller changes.

- Add support for the HCS `s0_device` element type (`_0x2313`) and decide how
  its power and energy readings should be exposed as Home Assistant sensors.
- Investigate intermittent delays in Home Assistant UI commands. The delay has
  been verified before the light service call reaches IHC Mapper; its handler,
  write queue, and controller request respond promptly. The cause remains open.
- Consider a configuration option for unlinked Boolean function-block inputs,
  which currently act as momentary keypress buttons.
- Review product `_0x2207` (D/A converter with binary output) and decide whether
  its output should also be represented as a Home Assistant number entity.
- Add a setup option to configure wall plug products to appear as lights.
- Add setup options to control the default visibility rules for function-block
  inputs and outputs.
- Consider a configuration option to make product keypress buttons visible.
- Keep the rule-based default visibility topic open for additional rules.
  Current defaults: button and doorbell event entities and all product and
  function-block keypress button controls are hidden. Other entities are
  visible unless a function-block input is connected exclusively to
  function-block outputs or a function-block output is connected exclusively
  to function-block inputs, in which cases those entities are hidden.
- Slave labels are resolved when the integration starts and whenever entity,
  device, area, or label registry assignments change. Eligible on/off,
  brightness, and numeric endpoints are cached by label for fast output
  handling. Numeric endpoints must accept values from 0 to 100. Deleting
  a selected label clears that output's slave assignment. Product state outputs
  and eligible function-block light outputs can each select a label.
- The `ihc_mapper.apply_visibility_rules` developer action reapplies current
  defaults to existing IHC Mapper entities. It changes visibility only and
  intentionally overrides manual visibility choices for those entities.
- Respect entity enabled state when building controller subscriptions.
  For now, reload the integration after enabling or disabling entities so the
  subscription set is rebuilt; verify that reload clears the old SDK
  subscriptions before relying on this behavior.
- Revisit the HCS communication implementation as a reference, and consider
  porting its client or extending `ihcsdk` if dynamic add/remove subscriptions
  are needed instead of reloading. Other triggers include persistent
  notification recovery failures, HTTPS request delays, or inability to detect
  and reconcile controller project changes. Keep `ihcsdk` as the current
  implementation.

See [the IHC communication assessment](ihc-communication-assessment.md) for
the source comparison and recommended triggers for revisiting this decision.

## Current package shape

```text
custom_components/ihc_mapper/
  __init__.py          # config-entry connection lifecycle
  config_flow.py       # controller setup and area mapping
  controller.py        # pooled SDK client and project location discovery
  const.py
  manifest.json
  strings.json
  coordinator.py       # project/runtime refresh and update propagation
  models.py            # normalized project and resource types
  mapping.py           # product/function-block to entity descriptions
  area_registry.py     # IHC location to Home Assistant area mapping
  sensor.py
  binary_sensor.py
  switch.py
  button.py
  event.py
  diagnostics.py
```

The platform list should follow the entity types supported by the real product
mapping. Avoid creating a platform merely because it appears in this sketch.
