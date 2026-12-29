"""Controller connection and running-project discovery."""

from __future__ import annotations

import logging
from ipaddress import IPv6Address
from collections.abc import Iterator
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from defusedxml import ElementTree
from ihcsdk.ihccontroller import IHCController
from requests.adapters import HTTPAdapter

from .const import (
    BINARY_SENSOR_PRODUCT_IDS,
    BUTTON_PRODUCT_IDS,
    MEASUREMENT_PRODUCT_IDS,
    PRODUCT_ENTITY_PREFERENCE_IDS,
)
from .product_catalog import product_model, product_variant
from .metadata import product_entity_type

_LOGGER = logging.getLogger(__name__)


class InvalidControllerHost(ValueError):
    """The supplied host is not a valid IHC controller endpoint."""


class ControllerAuthenticationError(Exception):
    """Authentication with the IHC controller failed."""


class ControllerProjectError(Exception):
    """The running project could not be read or parsed."""


@dataclass(frozen=True, slots=True)
class IHCOutput:
    """An output resource exposed by a product."""

    id: int
    name: str
    resource_type: str
    linked_resource_ids: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class IHCInput:
    """An input or measured value resource exposed by a product."""

    id: int
    name: str
    resource_type: str
    linked_resource_ids: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class IHCFunctionBlockResource:
    """A typed, externally visible function-block resource."""

    id: int
    name: str
    resource_type: str
    direction: str
    linked: bool = False
    linked_resource_ids: tuple[int, ...] = ()
    keypress_input: bool = False
    linked_only_to_function_block_output: bool = False
    linked_only_to_function_block_input: bool = False


@dataclass(frozen=True, slots=True)
class IHCFunctionBlockSetting:
    """A public function-block setting exposed through the controller config channel."""

    id: int
    name: str
    resource_type: str
    access: str | None = None
    enum_type_id: int | None = None
    enum_choices: tuple[tuple[int, str], ...] = ()


@dataclass(frozen=True, slots=True)
class IHCWirelessStatus:
    """Controller-reported battery and signal readings for one wireless device."""

    serial_number: int
    battery_level: int | None
    signal_strength: int | None


@dataclass(frozen=True, slots=True)
class IHCElement:
    """A product or function block declared in one IHC location."""

    id: int
    name: str
    kind: str
    model: str
    product_identifier: str | None = None
    outputs: tuple[IHCOutput, ...] = ()
    inputs: tuple[IHCInput, ...] = ()
    function_block_resources: tuple[IHCFunctionBlockResource, ...] = ()
    function_block_settings: tuple[IHCFunctionBlockSetting, ...] = ()
    function_block_private_variables: tuple[IHCFunctionBlockResource, ...] = ()
    wireless_serial_number: int | None = None
    preferred_entity_type: str | None = None
    entity_type_preference_eligible: bool = False
    product_variant: str | None = None

    @property
    def is_button_product(self) -> bool:
        """Return whether this product exposes keypresses."""
        code = (self.product_identifier or "").lower()
        if code == "_0x2125":
            return self.product_variant == "button"
        return code in BUTTON_PRODUCT_IDS

    @property
    def is_binary_sensor_product(self) -> bool:
        """Return whether this product exposes binary sensor states."""
        code = (self.product_identifier or "").lower()
        return code in BINARY_SENSOR_PRODUCT_IDS and (
            code != "_0x2125" or self.product_variant == "temperature"
        )

    @property
    def is_measurement_product(self) -> bool:
        """Return whether this product exposes measured values."""
        code = (self.product_identifier or "").lower()
        return code in MEASUREMENT_PRODUCT_IDS and (
            code != "_0x2125" or self.product_variant == "temperature"
        )


@dataclass(frozen=True, slots=True)
class IHCLocation:
    """A location declared at the root of the IHC project."""

    id: str
    name: str
    elements: tuple[IHCElement, ...] = ()


@dataclass(frozen=True, slots=True)
class IHCRunningProject:
    """The active IHC project and parsed metadata context."""

    name: str
    id1: str | None
    id2: str | None
    locations: tuple[IHCLocation, ...]
    metadata_xml: ElementTree.Element | None = field(
        default=None, repr=False, compare=False
    )
    function_block_xml: dict[int, ElementTree.Element] = field(
        default_factory=dict, repr=False, compare=False
    )


def controller_url(host: str) -> str:
    """Normalize a controller host, defaulting bare hosts to HTTP."""
    address = host.strip().rstrip("/")
    if not address:
        raise InvalidControllerHost

    if "://" not in address:
        if address.count(":") > 1 and not address.startswith("["):
            try:
                IPv6Address(address)
            except ValueError:
                pass
            else:
                address = f"[{address}]"
        address = f"http://{address}"
    endpoint = address

    try:
        parsed = urlsplit(endpoint)
        # Accessing port validates malformed ports, while rejecting paths and
        # userinfo keeps credentials out of the endpoint URL.
        _ = parsed.port
    except ValueError as err:
        raise InvalidControllerHost from err

    if (
        parsed.scheme not in ("http", "https")
        or parsed.hostname is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
    ):
        raise InvalidControllerHost

    return f"{parsed.scheme}://{parsed.netloc}"


def read_controller_time_settings(controller: IHCController) -> dict[str, str]:
    """Read the controller's configured UTC offset and automatic-DST setting."""
    response = controller.client.connection.soap_action(
        "/ws/TimeManagerService", "getSettings", ""
    )
    if response is False:
        _LOGGER.warning("Unable to read IHC controller time settings")
        return {}

    fields = {
        element.tag.rsplit("}", 1)[-1].split(":")[-1]: (element.text or "").strip()
        for element in response.iter()
    }
    settings: dict[str, str] = {}
    try:
        offset_hours = float(fields["gmtOffsetInHours"])
    except (KeyError, ValueError):
        offset_hours = float("nan")
    if -24 <= offset_hours <= 24:
        offset_minutes = round(offset_hours * 60)
        sign = "-" if offset_minutes < 0 else "+"
        absolute_minutes = abs(offset_minutes)
        settings["time_zone"] = (
            f"UTC{sign}{absolute_minutes // 60:02d}:"
            f"{absolute_minutes % 60:02d}"
        )

    dst_setting = fields.get("useDST", "").lower()
    if dst_setting in {"true", "1"}:
        settings["automatic_dst"] = "Enabled"
    elif dst_setting in {"false", "0"}:
        settings["automatic_dst"] = "Disabled"
    return settings


def project_entry_title(project: IHCRunningProject, url: str) -> str:
    """Build the config entry title from project identity and host name."""
    hostname = urlsplit(url).hostname or url
    name = project.name or f"ID {project.id1 or 'Unknown'}"
    project_id = f" ({project.id2})" if project.id2 else ""
    return f"{name}{project_id} [{hostname}]"


def _format_project_id(raw_id: str | None) -> str | None:
    """Format valid IHC project IDs as eight uppercase hexadecimal digits."""
    if not raw_id:
        return None
    value = raw_id.strip().lower()
    try:
        if value.startswith("_0x"):
            parsed = int(value[3:], 16)
        elif value.startswith("0x"):
            parsed = int(value[2:], 16)
        elif any(character in "abcdef" for character in value):
            parsed = int(value, 16)
        else:
            # HCS treats an unprefixed numeric project ID as decimal before
            # formatting the UInt32 value as uppercase hexadecimal.
            parsed = int(value, 10)
    except ValueError:
        return None
    if not 0 <= parsed <= 0xFFFFFFFF:
        return None
    return f"{parsed:08X}"


def create_controller(url: str, username: str, password: str) -> IHCController:
    """Create one SDK client with one reusable session/pool.

    The SDK's HTTPS connection pins a bundled certificate. IHC controllers use
    controller-issued certificates, so replace that adapter for this endpoint
    and explicitly disable certificate-chain and hostname verification for
    this session. Traffic remains encrypted, but the server identity is not
    verified by HTTPS.
    """
    controller = IHCController(url, username, password)
    connection = controller.client.connection
    if url.startswith("https://"):
        connection.session.mount(
            "https://",
            HTTPAdapter(
                max_retries=0,
                pool_connections=1,
                pool_maxsize=8,
                pool_block=True,
            ),
        )
        connection.cert_verify = lambda: False
    else:
        connection.session.mount(
            "http://",
            HTTPAdapter(
                max_retries=0,
                pool_connections=1,
                pool_maxsize=8,
                pool_block=True,
            ),
        )
    return controller


def fetch_project(controller: IHCController) -> IHCRunningProject:
    """Authenticate, download the active project, and read its metadata."""
    if not controller.authenticate():
        _LOGGER.warning("IHC controller rejected the configured credentials")
        raise ControllerAuthenticationError

    try:
        project_xml = controller.get_project()
    except Exception:
        _LOGGER.exception("Failed to download the running IHC project")
        raise
    if not project_xml:
        _LOGGER.error("The IHC controller returned an empty running project")
        raise ControllerProjectError

    try:
        project = ElementTree.fromstring(project_xml)
        groups = project.find("./groups")
        if groups is None:
            _LOGGER.error("The running IHC project has no locations group")
            raise ControllerProjectError
        project_info = project.find("./project_info")
        project_name = (
            project_info.attrib.get("description", "").strip()
            if project_info is not None
            else ""
        )

        enum_definitions = _enum_definitions(project)
        keypress_source_ids = _product_keypress_input_ids(project)
        resource_connections, resources_with_links = _resource_connections(project)
        function_block_input_ids, function_block_output_ids = (
            _function_block_resource_ids(project)
        )
        locations = tuple(
            _parse_location(
                group,
                keypress_source_ids,
                resource_connections,
                resources_with_links,
                function_block_input_ids,
                function_block_output_ids,
                enum_definitions,
            )
            for group in groups.findall("./group")
            if group.attrib.get("id")
        )
    except ControllerProjectError:
        raise
    except Exception as err:
        _LOGGER.exception("Failed to parse or discover the running IHC project")
        raise ControllerProjectError from err

    if not locations:
        _LOGGER.error("The running IHC project contains no locations")
        raise ControllerProjectError
    return IHCRunningProject(
        name=project_name,
        id1=_format_project_id(project.attrib.get("id1")),
        id2=_format_project_id(project.attrib.get("id2")),
        locations=locations,
        metadata_xml=project,
        function_block_xml={
            element_id: node
            for node in project.iter("functionblock")
            if (element_id := _resource_id(node.attrib.get("id", ""))) is not None
        },
    )


def _product_keypress_input_ids(project: ElementTree.Element) -> set[int]:
    """Collect Boolean input resource IDs from known physical button products."""
    input_tags = {
        "dataline_input",
        "airlink_input",
        "airlink_dimmer_increase",
        "airlink_dimmer_decrease",
        "resource_input",
    }
    input_ids: set[int] = set()
    for product in project.iter():
        if (
            not product.tag.startswith("product_")
            or (
                product.attrib.get("product_identifier", "").lower() not in BUTTON_PRODUCT_IDS
                and product_variant(
                    product.attrib.get("product_identifier"), (child.tag for child in product)
                ) != "button"
            )
        ):
            continue
        for resource in product.iter():
            if resource.tag not in input_tags:
                continue
            resource_id = _resource_id(resource.attrib.get("id", ""))
            if resource_id is not None:
                input_ids.add(resource_id)
    return input_ids


def _resource_connections(
    project: ElementTree.Element,
) -> tuple[dict[int, set[int]], set[int]]:
    """Resolve link records to the resources that own them.

    IHC's ``link_to_resource`` and ``link_from_resource`` nodes have their own
    IDs. Their ``link`` attributes refer to the ID of the corresponding link
    node, not directly to a resource ID. Resolve those link-node IDs through
    their parent resources before building resource adjacency.
    """
    parents = {child: parent for parent in project.iter() for child in parent}
    link_owner_by_id: dict[int, int] = {}
    link_records: list[tuple[int, int]] = []
    resources_with_links: set[int] = set()

    for link in project.iter():
        if link.tag not in {"link_to_resource", "link_from_resource"}:
            continue

        parent = parents.get(link)
        owner_id = None
        while parent is not None:
            if parent.tag.startswith(("resource_", "dataline_", "airlink_")):
                owner_id = _resource_id(parent.attrib.get("id", ""))
                if owner_id is not None:
                    break
            parent = parents.get(parent)
        link_id = _resource_id(link.attrib.get("id", ""))
        target_link_id = _resource_id(link.attrib.get("link", ""))
        if owner_id is None:
            continue
        resources_with_links.add(owner_id)
        if link_id is None:
            continue
        link_owner_by_id[link_id] = owner_id
        if target_link_id is not None:
            link_records.append((owner_id, target_link_id))

    connections: dict[int, set[int]] = {}
    for owner_id, target_link_id in link_records:
        linked_owner_id = link_owner_by_id.get(target_link_id)
        if linked_owner_id is None or owner_id == linked_owner_id:
            continue
        connections.setdefault(owner_id, set()).add(linked_owner_id)
        connections.setdefault(linked_owner_id, set()).add(owner_id)
    return connections, resources_with_links


def _function_block_resource_ids(
    project: ElementTree.Element,
) -> tuple[set[int], set[int]]:
    """Collect function-block input and output resource IDs across the project."""
    input_ids: set[int] = set()
    output_ids: set[int] = set()
    for function_block in project.iter("functionblock"):
        for direction, resource_ids in (
            ("inputs", input_ids),
            ("outputs", output_ids),
        ):
            group = function_block.find(f"./{direction}")
            if group is None:
                continue
            for resource in group.iter():
                if resource is group or not resource.tag.startswith("resource_"):
                    continue
                resource_id = _resource_id(resource.attrib.get("id", ""))
                if resource_id is not None:
                    resource_ids.add(resource_id)
    return input_ids, output_ids


def _enum_definitions(
    project: ElementTree.Element,
) -> dict[int, tuple[int | None, tuple[tuple[int, str], ...]]]:
    """Read project enum definition IDs and their labelled choices."""
    definitions: dict[int, tuple[int | None, tuple[tuple[int, str], ...]]] = {}
    group = project.find("./enum_definitions")
    if group is None:
        return definitions
    for definition in group.findall("./enum_definition"):
        definition_id = _resource_id(definition.attrib.get("id", ""))
        if definition_id is None:
            continue
        enum_type_id = _resource_id(definition.attrib.get("typeid", ""))
        choices = []
        for choice in definition.findall("./enum_value"):
            choice_id = _resource_id(choice.attrib.get("id", ""))
            if choice_id is None:
                continue
            try:
                index = int(choice.attrib.get("index", "0"))
            except ValueError:
                index = 0
            choices.append((index, choice_id, choice.attrib.get("name", "").strip()))
        choices.sort(key=lambda item: item[0])
        definitions[definition_id] = (
            enum_type_id,
            tuple((choice_id, name) for _, choice_id, name in choices),
        )
    return definitions


def _parse_location(
    group: ElementTree.Element,
    keypress_source_ids: set[int] | None = None,
    resource_connections: dict[int, set[int]] | None = None,
    resources_with_links: set[int] | None = None,
    function_block_input_ids: set[int] | None = None,
    function_block_output_ids: set[int] | None = None,
    enum_definitions: dict[
        int, tuple[int | None, tuple[tuple[int, str], ...]]
    ] | None = None,
) -> IHCLocation:
    """Read products and function blocks assigned to one project location."""
    location_id = group.attrib["id"]
    elements: list[IHCElement] = []
    keypress_source_ids = keypress_source_ids or set()
    resource_connections = resource_connections or {}
    resources_with_links = resources_with_links or set()
    function_block_input_ids = function_block_input_ids or set()
    function_block_output_ids = function_block_output_ids or set()
    enum_definitions = enum_definitions or {}

    def visit(parent: ElementTree.Element) -> None:
        for node in parent:
            # A nested group is a separate location and owns its own elements.
            if node.tag == "group":
                continue

            if node.tag != "functionblock" and not node.tag.startswith("product_"):
                visit(node)
                continue

            element_id = _resource_id(node.attrib.get("id", ""))
            if element_id is None:
                continue

            variant = None
            if node.tag == "functionblock":
                kind = "function_block"
                product_identifier = None
                model = (
                    node.attrib.get("master_name", "").strip()
                    or node.attrib.get("master_type", "").strip()
                    or "Unknown Type"
                )
            elif node.tag.startswith("product_"):
                kind = "product"
                product_identifier = (
                    node.attrib.get("product_identifier", "").strip() or None
                )
                variant = product_variant(product_identifier, (child.tag for child in node))
                if variant == "button":
                    model = "3-button switch"
                elif variant == "unknown":
                    model = f"Unknown Product ({product_identifier})"
                else:
                    model = product_model(product_identifier) or (
                        f"Unknown Product ({product_identifier or element_id})"
                    )
            name = node.attrib.get("name", "").strip()
            if kind == "product":
                name = node.attrib.get("position", "").strip() or name
            if not name:
                if kind == "function_block":
                    name = f"Unknown ({element_id})"
                else:
                    name = model
            outputs = (
                tuple(
                    IHCOutput(
                        id=resource_id,
                        name=resource.attrib.get("name", "").strip()
                        or resource.tag,
                        resource_type=resource.tag,
                        linked_resource_ids=tuple(
                            sorted(resource_connections.get(resource_id, set()))
                        ),
                    )
                    for resource in node.iter()
                    if resource is not node
                    and resource.tag
                    in {
                        "dataline_output",
                        "airlink_relay",
                        "airlink_dimming",
                        "light_indication",
                    }
                    and (resource_id := _resource_id(resource.attrib.get("id", "")))
                    is not None
                )
                if kind == "product"
                else ()
            )
            input_resource_tags = {
                "dataline_input",
                "airlink_input",
                "airlink_dimmer_increase",
                "airlink_dimmer_decrease",
                "resource_input",
                "resource_temperature",
                "resource_humidity_level",
                "resource_light",
            }

            def product_resources(
                parent: ElementTree.Element,
            ) -> Iterator[ElementTree.Element]:
                """Walk product resources, skipping settings and scenes."""
                for resource in parent:
                    if resource.tag in {"settings", "internalsettings", "scenes"}:
                        continue
                    if resource.tag in input_resource_tags:
                        yield resource
                    yield from product_resources(resource)

            inputs = (
                tuple(
                    IHCInput(
                        id=resource_id,
                        name=resource.attrib.get("name", "").strip()
                        or resource.tag,
                        resource_type=resource.tag,
                        linked_resource_ids=tuple(
                            sorted(resource_connections.get(resource_id, set()))
                        ),
                    )
                    for resource in product_resources(node)
                    if (resource_id := _resource_id(resource.attrib.get("id", "")))
                    is not None
                )
                if kind == "product"
                else ()
            )
            function_block_resources: tuple[IHCFunctionBlockResource, ...] = ()
            function_block_settings: tuple[IHCFunctionBlockSetting, ...] = ()
            function_block_private_variables: tuple[
                IHCFunctionBlockResource, ...
            ] = ()
            if kind == "function_block":
                typed_resources: list[IHCFunctionBlockResource] = []
                for direction in ("inputs", "outputs"):
                    resource_group = node.find(f"./{direction}")
                    if resource_group is None:
                        continue
                    for resource in resource_group.iter():
                        if resource is resource_group or resource.tag in {
                            "settings",
                            "internalsettings",
                            "scenes",
                        }:
                            continue
                        resource_id = _resource_id(resource.attrib.get("id", ""))
                        if resource_id is None or not resource.tag.startswith("resource_"):
                            continue
                        linked_resource_ids = resource_connections.get(
                            resource_id, set()
                        )
                        typed_resources.append(
                            IHCFunctionBlockResource(
                                id=resource_id,
                                name=resource.attrib.get("name", "").strip()
                                or resource.tag,
                                resource_type=resource.tag,
                                direction=direction,
                                linked=(
                                    resource_id in resources_with_links
                                    or bool(linked_resource_ids)
                                ),
                                linked_resource_ids=tuple(
                                    sorted(linked_resource_ids)
                                ),
                                keypress_input=(
                                    direction == "inputs"
                                    and resource.tag == "resource_input"
                                    and (
                                        resource_id not in resources_with_links
                                        or bool(
                                            linked_resource_ids & keypress_source_ids
                                        )
                                    )
                                ),
                                linked_only_to_function_block_output=(
                                    direction == "inputs"
                                    and bool(linked_resource_ids)
                                    and linked_resource_ids <= function_block_output_ids
                                ),
                                linked_only_to_function_block_input=(
                                    direction == "outputs"
                                    and bool(linked_resource_ids)
                                    and linked_resource_ids <= function_block_input_ids
                                ),
                            )
                        )
                function_block_resources = tuple(typed_resources)
                settings_group = node.find("./settings")
                settings: list[IHCFunctionBlockSetting] = []
                if settings_group is not None:
                    for resource in settings_group.iter():
                        if resource is settings_group or not resource.tag.startswith("resource_"):
                            continue
                        resource_id = _resource_id(resource.attrib.get("id", ""))
                        if resource_id is None:
                            continue
                        enum_definition_id = _resource_id(resource.attrib.get("typedef", ""))
                        enum_type_id, enum_choices = enum_definitions.get(
                            enum_definition_id, (None, ())
                        ) if enum_definition_id is not None else (None, ())
                        settings.append(
                            IHCFunctionBlockSetting(
                                id=resource_id,
                                name=resource.attrib.get("name", "").strip() or resource.tag,
                                resource_type=resource.tag,
                                access=resource.attrib.get("access"),
                                enum_type_id=enum_type_id,
                                enum_choices=enum_choices,
                            )
                        )
                function_block_settings = tuple(settings)

                private_group = node.find("./internalsettings")
                private_variables: list[IHCFunctionBlockResource] = []
                if private_group is not None:
                    for resource in private_group.iter():
                        if resource is private_group or not resource.tag.startswith("resource_"):
                            continue
                        resource_id = _resource_id(resource.attrib.get("id", ""))
                        if resource_id is None:
                            continue
                        private_variables.append(
                            IHCFunctionBlockResource(
                                id=resource_id,
                                name=resource.attrib.get("name", "").strip() or resource.tag,
                                resource_type=resource.tag,
                                direction="private",
                            )
                        )
                function_block_private_variables = tuple(private_variables)

            preference_eligible = (
                kind == "product"
                and product_identifier is not None
                and product_identifier.lower() in PRODUCT_ENTITY_PREFERENCE_IDS
                and any(
                    output.resource_type in {"dataline_output", "airlink_relay"}
                    for output in outputs
                )
            )
            elements.append(
                IHCElement(
                    id=element_id,
                    name=name,
                    kind=kind,
                    model=model,
                    product_identifier=product_identifier,
                    outputs=outputs,
                    inputs=inputs,
                    function_block_resources=function_block_resources,
                    function_block_settings=function_block_settings,
                    function_block_private_variables=function_block_private_variables,
                    wireless_serial_number=(
                        _wireless_serial_number(node.attrib.get("serialnumber"))
                        if kind == "product" and node.tag == "product_airlink"
                        else None
                    ),
                    preferred_entity_type=(
                        product_entity_type(
                            node.attrib.get("note"),
                            eligible=preference_eligible,
                        )
                        if kind == "product"
                        else None
                    ),
                    entity_type_preference_eligible=preference_eligible,
                    product_variant=variant,
                )
            )

    visit(group)
    return IHCLocation(
        id=location_id,
        name=group.attrib.get("name", "").strip() or f"Location {location_id}",
        elements=tuple(elements),
    )


def _wireless_serial_number(raw_id: str | None) -> int | None:
    """Parse a project wireless serial number as an unsigned 64-bit value."""
    if not raw_id:
        return None
    value = raw_id.strip().lower()
    try:
        if value.startswith("_0x"):
            serial_number = int(value[3:], 16)
        elif value.startswith("0x"):
            serial_number = int(value[2:], 16)
        else:
            serial_number = int(value, 10)
    except ValueError:
        return None
    if serial_number < 0:
        serial_number &= 0xFFFFFFFFFFFFFFFF
    return serial_number if 0 < serial_number <= 0xFFFFFFFFFFFFFFFF else None


def _resource_id(raw_id: str) -> int | None:
    """Convert an IHC resource ID to its canonical decimal integer value."""
    value = raw_id.strip().lower()
    try:
        if value.startswith("_0x"):
            parsed = int(value[3:], 16)
        elif value.startswith("0x"):
            parsed = int(value[2:], 16)
        else:
            parsed = int(value, 10)
    except ValueError:
        return None
    return parsed if 0 <= parsed <= 0xFFFFFFFF else None


def read_wireless_statuses(
    controller: IHCController,
) -> dict[int, IHCWirelessStatus]:
    """Read the controller's cached wireless device list."""
    response = controller.client.connection.soap_action(
        "/ws/AirlinkManagementService", "getDetectedDeviceList", ""
    )
    if response is False and controller.re_authenticate():
        response = controller.client.connection.soap_action(
            "/ws/AirlinkManagementService", "getDetectedDeviceList", ""
        )
    if response is False:
        raise RuntimeError("The controller returned no wireless device list")

    device_lists = [
        element
        for element in response.iter()
        if element.tag.rsplit("}", 1)[-1].split(":")[-1]
        == "getDetectedDeviceList1"
    ]
    if not device_lists:
        raise RuntimeError("The controller returned no wireless device list")

    statuses: dict[int, IHCWirelessStatus] = {}
    for device_list in device_lists:
        for item in device_list:
            if item.tag.rsplit("}", 1)[-1].split(":")[-1] != "arrayItem":
                continue
            fields = {
                child.tag.rsplit("}", 1)[-1].split(":")[-1]:
                    (child.text or "").strip()
                for child in item
            }
            serial_number = _wireless_serial_number(fields.get("serialNumber"))
            if serial_number is None:
                continue
            try:
                battery_level = int(fields["batteryLevel"])
            except (KeyError, ValueError):
                battery_level = None
            try:
                signal_strength = int(fields["signalStrength"])
            except (KeyError, ValueError):
                signal_strength = None
            statuses[serial_number] = IHCWirelessStatus(
                serial_number=serial_number,
                battery_level=battery_level,
                signal_strength=signal_strength,
            )
    return statuses


def connect_and_fetch_project(
    url: str, username: str, password: str
) -> tuple[IHCController, IHCRunningProject]:
    """Create a controller client and read its active project."""
    controller = create_controller(url, username, password)
    try:
        return controller, fetch_project(controller)
    except Exception:
        controller.disconnect(timeout=5)
        raise
