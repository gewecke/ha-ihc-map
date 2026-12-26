# Configuration

IHC Mapper is configured through the Home Assistant integration setup. You can
optionally use `configuration.yaml` to override how selected IHC resources are
mapped to entities.

After editing `configuration.yaml`, use **Developer Tools → YAML → Check
configuration** to validate the file. IHC Mapper checks option names, types and
controller selectors. Invalid element/resource IDs are skipped. Checking does
not connect to the controller or verify that an ID exists in the project.

Reload the IHC Mapper integration to apply changes. If the new YAML cannot be
loaded or validated, IHC Mapper retains the last valid overrides and logs the
error. With multiple controllers, reload each IHC Mapper config entry to
apply its overrides.

## YAML configuration

Add an `ihc_mapper` section to your `configuration.yaml`. With one configured
controller, the following lists apply to that controller.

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

## Configuration variables

### `ihc_mapper`

| Variable | Type | Description |
| --- | --- | --- |
| `function_blocks` | list | Optional. Function-block overrides. |
| `products` | list | Optional. Product overrides. |
| `controllers` | list | Optional. Overrides scoped to a controller or project. |
| `unlinked_fb_inputs` | string | Optional. Treat unlinked Boolean FB inputs as `pulse` or `state`. Default is `pulse`. |
| `visibility` | mapping | Optional. Default visibility settings. |

Top-level lists apply only when exactly one controller is configured. For
multiple controllers, use `controllers`.

### Function blocks

| Variable | Type | Description |
| --- | --- | --- |
| `element_id` | integer | ID of the function-block element itself. Specify this or `resource_id`. |
| `resource_id` | integer | IHC resource ID for an individual override. |
| `entity_type` | string | Optional. `light` or `switch` for eligible binary outputs. |
| `role` | string | Optional. `state` or `pulse` for an individual Boolean resource. |
| `visible` | boolean | Optional. Override default entity visibility. |
| `resources` | list | Optional. Individual resource overrides within an element. |

An element-level `entity_type` applies to eligible binary outputs. A resource
override takes precedence over the element default. A pulse resource cannot
also be a light or switch.

### Products

| Variable | Type | Description |
| --- | --- | --- |
| `element_id` | integer | Required. ID of the product element itself. |
| `entity_type` | string | Optional. `light` or `switch` for products eligible for this preference. |
| `visible` | boolean | Optional. Override default entity visibility. |

Native dimming and specialized product types retain their mapping.

### Visibility

The `visibility` mapping accepts the following options.

| Variable | Type | Description |
| --- | --- | --- |
| `fb` | boolean | Optional. Default visibility for function-block I/O. |
| `fb_interlinks` | boolean | Optional. Visibility for I/O linked exclusively to other function blocks. |
| `light_fb_secondary` | boolean | Optional. Visibility for other outputs of a function block with a main light. |
| `product_keypress` | boolean | Optional. Default visibility for product keypress buttons. |

Set `visible` on an element or resource to override these defaults. Resource
overrides take precedence. This setting does not enable disabled entities.
Entities explicitly hidden by the user remain hidden.

### Controllers

| Variable | Type | Description |
| --- | --- | --- |
| `id1` | string | Project ID1, quoted as eight hexadecimal digits. |
| `serial` | string | Physical controller serial number. |
| `ip` | string | Configured controller IP address, without a scheme or port. |
| `function_blocks` | list | Optional. Function-block overrides for this section. |
| `products` | list | Optional. Product overrides for this section. |
| `unlinked_fb_inputs` | string | Optional. Controller-specific `pulse` or `state` fallback. |
| `visibility` | mapping | Optional. Controller-specific visibility settings. |

Specify at least one of `id1`, `serial`, or `ip`. All specified selectors must
match. A section is ignored if any selector does not match. Two controllers
running the same project can share an ID1.

### Controller defaults

These settings can be placed directly under `ihc_mapper` for a single
controller or inside a `controllers` entry. Explicit resource overrides take
precedence. HCS role metadata takes precedence over the unlinked-input
fallback.

The visibility defaults apply to newly created entities. To reapply the
configured defaults to existing entities, run
`ihc_mapper.apply_visibility_rules` from Developer Tools → Actions. This
action also resets manual visibility choices for IHC Mapper entities.

Visibility is chosen in this order

1. An individual `visible` override.
2. `visibility.light_fb_secondary` for outputs of a function block with a main light. When configured, the main light defaults to visible and other outputs use this setting.
3. `visibility.fb_interlinks` for resources linked exclusively to other function blocks.
4. `visibility.fb` for other function-block resources.
5. Mapper's existing defaults when no setting applies.

The light function-block setting applies only when Mapper identifies a main
light. Inputs and configuration controls keep their other visibility defaults.

An input or output also linked to a physical product does not count as an
interlink. Unlinked resources do not count as interlinks either.

Function-block visibility applies to runtime I/O entities, including their
event and button controls. Product keypress visibility applies to button
controls; product event entities remain hidden by default. Configuration and
diagnostic entities retain their own defaults.

## Examples

### Select by project ID1

```yaml
ihc_mapper:
  controllers:
    - id1: "10163A02"
      function_blocks:
        - resource_id: 1522525
          entity_type: light
          visible: true
```

### Select by serial and ID1

```yaml
ihc_mapper:
  controllers:
    - id1: "10163A02"
      serial: "CN1234567890"
      products:
        - element_id: 1234568
          entity_type: light
```

### Select by IP address

```yaml
ihc_mapper:
  controllers:
    - ip: "192.168.4.11"
      id1: "10163A02"
      function_blocks:
        - element_id: 1234567
          entity_type: light
```

## Unavailable overrides

Overrides with invalid, missing or unknown element/resource IDs are ignored.
Options that do not apply to a resource are also ignored. Other valid
overrides continue to apply.

IHC Mapper creates a Home Assistant Repairs issue when it skips an override.
The issue lists the affected entries and clears after you correct the settings
and reload the integration. The controller connection and valid overrides
continue working.

## Finding IDs

We recommend managing supported IHC Mapper settings in House Control Studio
(HCS). HCS can supply them automatically through the project, reducing the
need to maintain a separate configuration in Home Assistant. For manual
overrides, HCS can also help you find resource IDs.

### Element ID

On the product or function-block device page in Home Assistant, open **Device
info** and copy the **Serial number**. IHC Mapper displays the decimal element
ID in this field. Use it as `element_id`.

### Resource ID

Each input and output inside a function block has its own resource ID. To find
it, open the IHC project in House Control Studio (HCS) or LK Visual for Windows
and inspect the individual resource. Use its decimal ID as `resource_id`.

For example, a function block with element ID `1234567` might contain an output
with resource ID `1522522`. To override that output alone, enter

```yaml
ihc_mapper:
  function_blocks:
    - element_id: 1234567
      resources:
        - resource_id: 1522522
          entity_type: switch
```

ID1 is the project ID shown in the controller's device information. Quote ID1
and IP addresses in YAML to preserve their formatting.

### Set controller-wide defaults

```yaml
ihc_mapper:
  controllers:
    - ip: "192.168.4.11"
      unlinked_fb_inputs: state
      visibility:
        fb: true
        fb_interlinks: false
        light_fb_secondary: false
        product_keypress: false
```

### Show the main light and hide its other outputs

```yaml
ihc_mapper:
  controllers:
    - ip: "192.168.4.11"
      visibility:
        light_fb_secondary: false
```

Set the option to `true` to show the other outputs by default. Individual
`visible` overrides still take precedence.

## HCS controller defaults

House Control Studio can supply configuration defaults automatically through
project metadata. This lets you manage supported settings in HCS without
maintaining a separate IHC Mapper section in Home Assistant's
`configuration.yaml`.

Save and upload the project to the controller, then reload IHC Mapper to read
the updated metadata. Local YAML settings remain available and take precedence
over HCS defaults for each option.

## Copy configuration from House Control Studio

With **HCS Premium**, supported metadata is automatically included in the
controller upload. After uploading the project and reloading IHC Mapper, no
additional YAML configuration is required for those settings.

Alternatively, HCS Basic and Premium can copy native IHC Mapper YAML without
uploading changes to the controller.

1. Load the project used by your controller in HCS.
2. Open **Library → IHC Mapper**.
3. Review **IHC Mapper Settings**. To change these settings, first go offline and stop simulation.
4. Under **Metadata Analysis Summary**, press **Copy Configuration to Clipboard**.
5. Paste the YAML into Home Assistant's `configuration.yaml`. If an
   `ihc_mapper` section already exists, merge the generated entries into it.
   Preserve other controllers and manual configuration. Do not create a second
   `ihc_mapper` section.
6. Run **Developer Tools → YAML → Check configuration**, then reload IHC Mapper
   under **Settings → Devices & services**.

Copying does not require saving or uploading the HCS project. It includes the
settings currently displayed in HCS, even before pressing **Apply**.

### Setting-dependent mappings

Some function-block resources change between State and Pulse according to a
block Setting. The copied configuration preserves these conditions. After
changing a relevant Setting, reload IHC Mapper to read its current value and
create the appropriate entities.

### Updating the configuration

If you change mappings or preferences in HCS later, copy the configuration
again, update the corresponding YAML entries, and reload Mapper. The pasted
YAML does not update automatically through HCS or iCloud.

Local YAML overrides take precedence over HCS metadata downloaded from the
controller. Remove an override when you want to use the controller's setting
again.
