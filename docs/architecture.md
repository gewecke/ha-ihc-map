# Architecture

IHC Mapper is a Home Assistant custom integration that represents the running
IHC project as devices and entities. Each configured controller has its own
config entry and runtime state.

## Components

| Module | Responsibility |
| --- | --- |
| `config_flow.py` | Controller setup, reconfiguration, area mapping and integration options. |
| `controller.py` | Controller connection, project download and parsing into products, function blocks, locations and resources. |
| `__init__.py` | Config-entry lifecycle, device registration, coordinators, subscriptions and runtime settings. |
| `coordinator.py` | Runtime value reads, state publication and per-resource update filtering. |
| `metadata.py` | Interpret supported HCS annotations and validate them against the running project. |
| `yaml_overrides.py`, `yaml_schema.py` | Select and validate optional local YAML overrides. |
| `visibility.py` | Default visibility, role inference and controller-wide visibility rules. |
| `fb_settings.py` | Read and write supported function-block settings. |
| `traffic.py` | Count controller resource traffic for diagnostics. |
| Entity platforms | Expose lights, switches, buttons, events, sensors and configuration controls. `select.py` also manages slave-label selectors and their target cache. |

## Connection and data flow

1. Setup validates the controller connection and downloads the running project.
2. The parser normalizes the project. Mapper resolves entity types, roles,
   visibility defaults and area mappings before setting up the entity platforms.
3. The config entry owns a reusable controller client and connection pool.
   Writes run through a dedicated ordered worker.
4. Controller notifications update the relevant coordinator data on HA's event
   loop. Resource-aware entities skip state writes when their value is unchanged.
5. Periodic reads provide fallback state refresh and diagnostics. Bulk reads
   limit controller requests; missing values are retried individually only in
   small batches.
6. Unload removes listeners, shuts down coordinators and closes the controller
   connection. Reload rebuilds the project and subscription set.

HTTPS connections accept the configured controller's self-signed certificate.
An HTTPS failure does not silently switch the connection to HTTP.

## Devices and identity

- The controller is the parent device. Products and function blocks are linked
  to it and assigned to the HA area mapped from their IHC location.
- Device identifiers use decimal element IDs:
  `ihc_product_<id>` and `ihc_functionblock_<id>`.
- Runtime entity unique IDs use decimal resource IDs, such as
  `ihc_input_<id>` and `ihc_output_<id>`. Renaming a project element does
  not change its resource identity.
- Product device names use Placement, falling back to Name. Function blocks
  use their instance name. The device Serial number field exposes the
  decimal element ID for manual configuration.
- A main function-block light inherits the device name. Its slave selector
  uses the same main-light selection; other selectors retain their output names.

## Entity mapping and configuration

Product codes determine product mappings. Function-block resources are mapped
by datatype and direction, with State/Pulse roles resolved from supported
metadata, explicit overrides and project links. State outputs are writable
where supported. Pulse resources use events and momentary controls as
appropriate. A light level provides brightness; a binary light provides on/off.

Supported HCS settings can be supplied through the project. Optional YAML
overrides take precedence. Integration reload reads and validates YAML using
HA's loader, retaining the last valid settings if loading fails. See the
[configuration guide](Configuration.md) for user-facing options.

Default visibility is separate from enablement. Controller-wide visibility
settings and individual overrides can refine the built-in rules. The
`ihc_mapper.apply_visibility_rules` action reapplies visibility and enablement
defaults to existing registry entries and can reset manual choices. Reload
after enabling or disabling entities to rebuild subscriptions.

## Slave targets

An output can select an HA label. Mapper resolves eligible labelled targets
and caches the result outside the controller write path. Registry changes and
target availability changes refresh the cache. Deleting a selected label
clears the assignment. Brightness, on/off and supported numeric targets are
handled according to their capabilities.

## Open work

- Review notification shutdown and recovery under network failure and rapid
  reload. Verify old subscriptions and late callbacks are cleared. Consider
  SDK changes only after measuring the effects.
- Review polling frequency and coverage for further load reductions while
  retaining reliable state recovery. Measure coordinator fanout on large
  installations.
- Verify subscription rebuilds after entity enablement changes. Consider
  dynamic subscription changes if reloads become a practical limitation.
- Decide how to expose power and energy for `s0_device` (`_0x2313`).
- Review whether the `_0x2207` D/A converter needs an additional number
  representation.
- Keep default visibility rules open to further refinement as new use cases
  appear.

Intermittent UI command delays have been observed before the service call
reaches Mapper. The observed handler, write queue and controller request
were prompt. Revisit this if new timing evidence points to Mapper.
