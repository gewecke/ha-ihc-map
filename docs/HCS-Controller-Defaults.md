# HCS controller defaults

IHC Mapper can read project-wide defaults from the XML-decoded `note` attribute
of the project root. This is a proposed extension for House Control Studio
(HCS) to publish. The defaults travel with the loaded project and apply to the
controller running that project.

## Format

Use the existing HCS envelope, preserving any other note content and metadata.

```text
{{HCS: {"version":1,"integration":{"version":1,"ihcMapper":{"controllerDefaults":{"unlinkedFbInputs":"state","visibility":{"fb":true,"fb_interlinks":false,"light_fb_secondary":false,"product_keypress":false}}}}} }}
```

All fields in `controllerDefaults` are optional.

| Field | Values | Meaning |
| --- | --- | --- |
| `unlinkedFbInputs` | `state`, `pulse` | Fallback role for unlinked Boolean FB inputs. |
| `visibility.fb` | boolean | Default visibility of FB I/O. |
| `visibility.fb_interlinks` | boolean | Default for I/O linked exclusively to other FBs. |
| `visibility.light_fb_secondary` | boolean | Default for secondary outputs of FBs with a main light. |
| `visibility.product_keypress` | boolean | Default for product keypress buttons. |

Omitting a field leaves Mapper's existing default in effect. Invalid values,
unknown fields, malformed envelopes and unsupported versions are ignored.
The main light remains visible when `light_fb_secondary` is set, unless an
individual visibility override says otherwise.

## Precedence

Local YAML controller settings override HCS controller defaults field by field.
Individual Mapper overrides take precedence over HCS resource roles and
representation. HCS resource roles take precedence over the unlinked-input
fallback. For visibility, individual `visible` overrides take precedence,
followed by light secondary outputs, FB interlinks, general FB visibility and
finally Mapper's built-in defaults.

Visibility defaults apply when entities are first created. Reapply them to
existing entities with `ihc_mapper.apply_visibility_rules` if desired. This
action resets manual visibility choices.

## HCS publishing work

HCS should expose these optional settings in its project settings and preserve
the envelope when saving and uploading. Keep existing per-element role and
light declarations unchanged. Verify that the project root note survives
project parsing, Visual save and controller upload/download before relying on
this location for publication. The Mapper reader is implemented; HCS
publishing and round-trip verification remain outstanding.
