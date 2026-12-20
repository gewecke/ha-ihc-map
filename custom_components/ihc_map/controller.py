"""Controller connection and running-project discovery."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from defusedxml import ElementTree
from ihcsdk.ihccontroller import IHCController
from requests.adapters import HTTPAdapter


class InvalidControllerHost(ValueError):
    """The supplied host is not a valid IHC controller endpoint."""


class ControllerAuthenticationError(Exception):
    """Authentication with the IHC controller failed."""


class ControllerProjectError(Exception):
    """The running project could not be read or parsed."""


@dataclass(frozen=True, slots=True)
class IHCLocation:
    """A location declared at the root of the IHC project."""

    id: str
    name: str


@dataclass(frozen=True, slots=True)
class IHCRunningProject:
    """The active IHC project name and its locations."""

    name: str
    id1: str | None
    id2: str | None
    locations: tuple[IHCLocation, ...]


def controller_url(host: str) -> str:
    """Validate a controller URL with an explicit HTTP or HTTPS scheme."""
    address = host.strip().rstrip("/")
    if not address:
        raise InvalidControllerHost

    if "://" not in address:
        raise InvalidControllerHost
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
        raise ControllerAuthenticationError

    project_xml = controller.get_project()
    if not project_xml:
        raise ControllerProjectError

    try:
        project = ElementTree.fromstring(project_xml)
        groups = project.find("./groups")
        if groups is None:
            raise ControllerProjectError
        project_info = project.find("./project_info")
        project_name = (
            project_info.attrib.get("description", "").strip()
            if project_info is not None
            else ""
        )

        locations = tuple(
            IHCLocation(
                id=group.attrib["id"],
                name=(
                    group.attrib.get("name", "").strip()
                    or f"Location {group.attrib['id']}"
                ),
            )
            for group in groups.findall("./group")
            if group.attrib.get("id")
        )
    except (ElementTree.ParseError, KeyError) as err:
        raise ControllerProjectError from err

    if not locations:
        raise ControllerProjectError
    return IHCRunningProject(
        name=project_name,
        id1=_format_project_id(project.attrib.get("id1")),
        id2=_format_project_id(project.attrib.get("id2")),
        locations=locations,
    )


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
