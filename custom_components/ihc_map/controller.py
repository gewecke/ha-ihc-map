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


def controller_url(host: str, legacy_scheme: str | None = None) -> str:
    """Validate a controller URL, supporting the previous separate scheme field."""
    address = host.strip().rstrip("/")
    if not address:
        raise InvalidControllerHost

    if "://" in address:
        endpoint = address
    elif legacy_scheme in ("http", "https"):
        endpoint = f"{legacy_scheme}://{address}"
    else:
        raise InvalidControllerHost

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


def fetch_locations(controller: IHCController) -> tuple[IHCLocation, ...]:
    """Authenticate, download the active project, and read its locations."""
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
    return locations


def connect_and_fetch_locations(
    url: str, username: str, password: str
) -> tuple[IHCController, tuple[IHCLocation, ...]]:
    """Create a controller client and read its active project."""
    controller = create_controller(url, username, password)
    try:
        return controller, fetch_locations(controller)
    except Exception:
        controller.disconnect(timeout=5)
        raise
