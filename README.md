# IHC Map

IHC Map is a Home Assistant custom integration for exposing the structure and
runtime state of an LK IHC installation in Home Assistant. The planned model
maps IHC locations to Home Assistant areas and creates entities from IHC
products and function blocks.

## First milestone: complete

Controller setup and location mapping have been implemented and verified in a
live Home Assistant instance against an IHC controller:

- Configure a controller URL (HTTP or HTTPS), username, and password.
- Keep one authenticated IHC client and one pooled HTTP session per controller.
- Accept the controller's self-signed certificate for that configured endpoint.
- Download the active project and identify its IHC locations.
- Map IHC location IDs to existing Home Assistant areas.

The integration downloads the running project, discovers its locations, and
lets the user map them to Home Assistant areas. Entity creation is the next
milestone.

## Planned capabilities

- Discover IHC locations, products, function blocks, and their resources.
- Let the user map IHC locations to Home Assistant areas.
- Expose controls and sensors as native Home Assistant entities.
- Keep configuration and diagnostics separate from ordinary controls.
- Give momentary IHC inputs clear event or button behavior.

See [the architecture notes](docs/architecture.md) for the initial design and
the decisions that remain open.

## Development layout

The custom integration lives in `custom_components/ihc_map/`, following
Home Assistant's custom integration layout.

## Project status

Controller connection and location mapping are complete. Entity creation is
not implemented yet. The public repository can be installed as a custom
integration through Home Assistant's Marketplace/HACS; a versioned release
has not yet been published.
