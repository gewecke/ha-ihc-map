# IHC Map

IHC Map is a Home Assistant custom integration for exposing the structure and runtime state of an LK IHC installation in Home Assistant. The planned model maps IHC locations to Home Assistant areas and creates entities from IHC products and function blocks.

## Project status

This repository is at the initial scaffold stage. It does not yet connect to an IHC controller, parse a project, or create Home Assistant entities. Those parts depend on settling the controller client and project model.

## Planned capabilities

- Discover IHC locations, products, function blocks, and their resources.
- Let the user map IHC locations to Home Assistant areas.
- Expose controls and sensors as native Home Assistant entities.
- Keep configuration and diagnostics separate from ordinary controls.
- Give momentary IHC inputs clear event or button behavior.

See [the architecture notes](docs/architecture.md) for the initial design and the decisions that remain open.

## Development layout

The custom integration will live in `custom_components/ihc_map/`, following Home Assistant's custom integration layout. The initial directory is reserved for that package; integration code will be added when the controller and project interfaces are defined.

## Installation

Not available yet. The repository is not currently a usable Home Assistant integration.
