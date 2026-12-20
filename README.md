# IHC Map

IHC Map is a Home Assistant custom integration for exposing the structure and
runtime state of an LK IHC installation in Home Assistant. The planned model
maps IHC locations to Home Assistant areas and creates entities from IHC
products and function blocks.

## First milestone

The first milestone is controller setup and room mapping:

- Configure a controller host, HTTP or HTTPS, username, and password.
- Keep one authenticated IHC client and one pooled HTTP session per controller.
- Accept the controller's self-signed certificate for that configured endpoint.
- Download the active project and identify its IHC locations.
- Map IHC location IDs to existing Home Assistant areas.

The first milestone does not create entities yet. Entity creation will build
on the project and location model once the controller connection path is in
place.

## Planned capabilities

- Discover IHC locations, products, function blocks, and their resources.
- Let the user map IHC locations to Home Assistant areas.
- Expose controls and sensors as native Home Assistant entities.
- Keep configuration and diagnostics separate from ordinary controls.
- Give momentary IHC inputs clear event or button behavior.

See [the architecture notes](docs/architecture.md) for the initial design and
the decisions that remain open.

## Development layout

The custom integration will live in `custom_components/ihc_map/`, following
Home Assistant's custom integration layout. The initial directory is reserved
for that package; integration code will be added when the controller and
project interfaces are defined.

## Project status

The initial connection and location-mapping implementation is in place. It
has not yet been run against an IHC controller or a Home Assistant instance.
Entity creation is not implemented. The repository is not yet a released or
HACS-installable integration.
