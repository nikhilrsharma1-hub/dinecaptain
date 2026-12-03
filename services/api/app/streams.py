"""Camera stream addresses: validated before they are stored, encrypted while they are, never shown in full.

A stream address is supplied by a restaurant, and a program of ours will later connect to it. That makes it a
classic server-side request forgery risk, so the rules are strict: only stream protocols, never loopback,
link-local or cloud metadata addresses, and private addresses only for a worker that sits inside the
restaurant's own network. The worker checks again when it connects, because DNS answers can change.
"""

import asyncio
import ipaddress
import re
import socket
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken

from .config import get_settings
from .errors import ApiError

FIXTURE_RE = re.compile(r"^fixture:[a-z0-9][a-z0-9_-]{0,40}$")
SCHEMES = ("rtsp", "rtsps")
CGNAT = ipaddress.ip_network("100.64.0.0/10")


def bad(msg: str) -> ApiError:
    return ApiError(422, "validation_error", "Some fields need attention.", {"stream_url": msg})


def ip_problem(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, network: str) -> str | None:
    """Why a worker must not connect to this address, or None if it may."""
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast or ip.is_reserved:
        return "This address can't be used for a camera."
    if network == "internet" and (ip.is_private or ip in CGNAT or not ip.is_global):
        return 'This is a private address. Choose "On the restaurant\'s network" if the camera is only reachable there.'
    return None


async def validate(kind: str, network: str, url: str) -> str:
    """Check a stream address and return the label that is safe to show (no username, password or query)."""
    s = get_settings()
    if kind == "fixture":
        if s.is_prod:
            raise bad("Recorded test clips aren't available here.")
        if not FIXTURE_RE.match(url):
            raise bad("Use a clip name like fixture:dinner-rush.")
        return url
    if len(url) > 500 or any(c.isspace() or ord(c) < 32 for c in url):
        raise bad("Enter the stream address without spaces.")
    try:
        u = urlsplit(url)
        host, port = u.hostname, u.port
    except ValueError:
        raise bad("This isn't a valid stream address.") from None
    if u.scheme not in SCHEMES:
        raise bad("Use the camera's RTSP address. It starts with rtsp:// or rtsps://.")
    if not host:
        raise bad("The address needs a host, for example rtsp://192.168.1.50:554/stream1.")
    try:
        ips = [ipaddress.ip_address(host)]
    except ValueError:
        ips = []
        if network == "internet":
            try:
                infos = await asyncio.get_running_loop().getaddrinfo(host, port or 554, type=socket.SOCK_STREAM)
            except OSError:
                raise bad("We couldn't find this address on the internet. Check the spelling.") from None
            ips = [ipaddress.ip_address(i[4][0]) for i in infos]
        # A name on the restaurant's own network can't be looked up from here; the on-site worker checks it.
    for ip in ips:
        if problem := ip_problem(ip, network):
            raise bad(problem)
    shown = f"[{host}]" if ":" in host else host
    return f"{u.scheme}://{shown}{f':{port}' if port else ''}{u.path}"


def _fernet() -> Fernet:
    return Fernet(get_settings().camera_secret_key.encode())


def seal(url: str) -> str:
    return _fernet().encrypt(url.encode()).decode()


def unseal(token: str) -> str | None:
    """None when the key has changed since this was stored: the address has to be entered again."""
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return None
