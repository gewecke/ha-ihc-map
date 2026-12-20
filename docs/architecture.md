# Initial architecture notes

These notes record the integration's current direction. They are not a final protocol or entity specification.

## Data path

1. Connect to an IHC controller and read the active project and runtime values.
2. Normalize project locations, products, function blocks, and resources into an integration-owned model.
3. Associate IHC locations with Home Assistant areas.
4. Build entities from the normalized model and route supported control operations back to the controller.

The Home Assistant integration should depend on a small controller client interface. Controller communication and project parsing should stay behind that interface so they can be developed and checked independently from entity behavior.

## Entity organization

The current concept separates entities into these groups:

- **Controls**: stateful outputs and supported control points.
- **Sensors**: input and measured state.
- **Configuration**: user-adjustable project or function-block settings.
- **Diagnostics**: internal variables and connection/project health.

Momentary inputs need an explicit model. A press/release pair may be better represented as events or a button than as a persistent switch. The exact mapping should follow the IHC product and function-block semantics.

## Identity and area mapping

- Use stable IHC resource IDs for entity identity while the resource exists.
- Treat IHC locations as the source for suggested Home Assistant area assignments.
- Keep the mapping configurable and stored with the config entry, rather than changing the controller project.
- Reconcile renamed locations and resources without changing entity IDs when their underlying IHC IDs remain stable.

## Open decisions

- Controller connection, authentication, and project-download API.
- Whether to reuse an existing Python IHC client or build a separate library.
- Project parsing and product/function-block definition source.
- How resource changes are subscribed to or polled, and at what interval.
- Entity mapping rules for each supported product and function block.
- Recovery behavior when a project changes or a resource disappears.

## Proposed package shape

```text
custom_components/ihc_map/
  __init__.py          # config-entry lifecycle and platform setup
  config_flow.py       # controller setup and duplicate prevention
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
  manifest.json
  strings.json
```

The platform list should follow the entity types supported by the real product mapping. Avoid creating a platform merely because it appears in this sketch.
