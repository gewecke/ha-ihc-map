# Configuration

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
