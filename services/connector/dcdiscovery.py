"""Finds the cameras and recorders on the restaurant's own network, and reads a recorder's camera list.

Ported from SAI Offline's search (the same order, the same safety rules), standard library only:
  1. ONVIF WS-Discovery multicast probe; Hikvision SADP and Dahua probes in the same few seconds;
  2. only if those find nothing (or when asked for a deep search): a TCP connect check of this computer's own /24
     on the video ports 554, 8000 and 37777.
A found device is identified without a password. The only login is `read_cameras`, with the login the owner typed in
DineCaptain: one attempt, stopping at the first rejection, because recorders lock an account after repeated failures.
Passwords are never guessed, stored or logged here. Only private addresses on this computer's own networks are used,
so DineCaptain can never use the connector to reach anything else.
"""

import base64
import hashlib
import http.client
import ipaddress
import os
import re
import select
import socket
import ssl
import struct
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urlsplit
from uuid import uuid4

MULTICAST = "239.255.255.250"
ONVIF_PORT = 3702
SADP_PORT = 37020
DAHUA_PORT = 37810
LISTEN_SECONDS = 3.0
SWEEP_PORTS = (554, 8000, 37777)
SWEEP_TIMEOUT = 0.5
SWEEP_WORKERS = 64
MAX_NETWORKS = 4
MAX_DEVICES = 128
MAX_REPLY = 65536
HTTP_TIMEOUT = 6
HIKVISION_RECORDERS = ("DS-7", "DS-8", "DS-9", "IDS-7", "IDS-9")
HIKVISION_MODELS = ("DS-", "IDS-")

ONVIF_PROBE = (
    '<?xml version="1.0" encoding="UTF-8"?><e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
    'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
    'xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><e:Header><w:MessageID>uuid:{id}</w:MessageID>'
    "<w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>"
    "<w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header>"
    "<e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body></e:Envelope>"
)
SADP_PROBE = '<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{id}</Uuid><Types>inquiry</Types></Probe>'
DAHUA_BODY = b'{"method":"DHDiscover.search","params":{"mac":"","uni":1}}\n'
DAHUA_PROBE = b"\x20\x00\x00\x00DHIP" + bytes(8) + struct.pack("<II", len(DAHUA_BODY), 0) * 2 + DAHUA_BODY

_search_lock = threading.Lock()


# --- Addresses ------------------------------------------------------------------------------------------------------


def usable(address: str) -> bool:
    """A private IPv4 address on a local network. Everything else is ignored outright."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.version == 4 and ip.is_private and not (ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified)


def local_addresses() -> list[str]:
    """This computer's private IPv4 addresses (Wi-Fi and cable), at most MAX_NETWORKS."""
    found = []
    try:
        found += [info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.255.255.255", 9))  # picks the outgoing interface; sends nothing
        found.append(probe.getsockname()[0])
    except OSError:
        pass
    finally:
        probe.close()
    return list(dict.fromkeys(a for a in found if usable(a)))[:MAX_NETWORKS]


def own_network(address: str) -> ipaddress.IPv4Network:
    return ipaddress.ip_network(address + "/24", strict=False)


def on_own_network(host: str, addresses: list[str] | None = None) -> bool:
    if not usable(host):
        return False
    return any(ipaddress.ip_address(host) in own_network(a) for a in (addresses if addresses is not None else local_addresses()))


# --- Replies ----------------------------------------------------------------------------------------------------------


def _xml(data: bytes):
    """Parse a small untrusted reply. Entity declarations are refused, not expanded."""
    if len(data) > MAX_REPLY or b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper():
        return None
    try:
        return ET.fromstring(data)
    except ET.ParseError:
        return None


def _text(root, name: str) -> str:
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] == name and node.text:
            return node.text.strip()
    return ""


def _clean(value, limit: int = 100) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", "", str(value or "")).strip()[:limit]


def _port(value, default: int) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError):
        return default
    return port if 1 <= port <= 65535 else default


def parse_onvif(data: bytes):
    root = _xml(data)
    if root is None or not _text(root, "XAddrs"):
        return None
    scopes = _text(root, "Scopes")
    fields: dict[str, str] = {}
    for scope in scopes.split():
        m = re.match(r"onvif://www\.onvif\.org/(name|hardware|type)/(.+)", scope, re.I)
        if m:
            fields.setdefault(m.group(1).lower(), m.group(2).replace("%20", " "))
    xaddr = _text(root, "XAddrs").split()[0]
    parts = urlsplit(xaddr)
    text = (scopes + " " + fields.get("name", "")).lower()
    model = _clean(fields.get("hardware") or fields.get("name"))
    vendor = "hikvision" if "hikvision" in text or model.upper().startswith(HIKVISION_MODELS) else "dahua" if "dahua" in text else "generic"
    return {
        "vendor": vendor,
        "model": model,
        "name": _clean(fields.get("name")) if fields.get("name") and fields.get("name") != fields.get("hardware") else "",
        "http_port": _port(parts.port, 80) if parts.scheme == "http" else 80,
        "onvif_path": parts.path if parts.path.startswith("/") and len(parts.path) < 100 else "/onvif/device_service",
        "recorder": bool(re.search(r"nvr|dvr|recorder", text + model.lower())) or model.upper().startswith(HIKVISION_RECORDERS),
        "found_by": "onvif",
    }


def parse_sadp(data: bytes):
    root = _xml(data)
    if root is None or root.tag.rsplit("}", 1)[-1] != "ProbeMatch":
        return None
    model = _clean(_text(root, "DeviceDescription") or _text(root, "DeviceType"))
    return {
        "vendor": "hikvision",
        "model": model,
        "http_port": _port(_text(root, "HttpPort"), 80),
        "recorder": model.upper().startswith(HIKVISION_RECORDERS),
        "activated": _text(root, "Activated").lower() != "false",
        "found_by": "hikvision",
    }


def parse_dahua(data: bytes):
    text = data[:MAX_REPLY].decode("utf-8", "ignore")
    if "deviceInfo" not in text and "DeviceType" not in text:
        return None
    model = re.search(r'"DeviceType"\s*:\s*"([^"]{1,60})"', text)
    port = re.search(r'"HttpPort"\s*:\s*(\d+)', text)
    name = _clean(model.group(1)) if model else ""
    return {
        "vendor": "dahua",
        "model": name,
        "http_port": _port(port.group(1) if port else None, 80),
        "recorder": bool(re.search(r"nvr|dvr|xvr|hcvr", name, re.I)),
        "found_by": "dahua",
    }


def _socket(address: str, port: int = 0, group: bool = False) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if hasattr(socket, "SO_REUSEPORT"):
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except OSError:
            pass
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)  # stays on this network
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.setblocking(False)
    try:
        if group:
            sock.bind(("", port))
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(MULTICAST) + socket.inet_aton(address))
        else:
            sock.bind((address, port))
    except OSError:
        sock.close()
        raise
    return sock


def _merge(devices: dict, host: str, device) -> None:
    """The sender's own address is used, never an address written inside a reply."""
    if not device or not usable(host) or (host not in devices and len(devices) >= MAX_DEVICES):
        return
    known = devices.get(host)
    if not known:
        devices[host] = {"host": host, **device}
        return
    for key, value in device.items():
        if key == "found_by":
            continue
        if key == "vendor":
            known[key] = value if known[key] == "generic" else known[key]
        elif key == "recorder":
            known[key] = known[key] or value
        elif not known.get(key):
            known[key] = value


def listen(addresses: list[str], seconds: float = LISTEN_SECONDS) -> dict:
    """Send each probe on each network and collect replies for a few seconds."""
    devices: dict = {}
    sockets = []
    for address in addresses:
        plans = (
            (0, False, parse_onvif, ONVIF_PROBE.format(id=uuid4()).encode(), (MULTICAST, ONVIF_PORT)),
            (SADP_PORT, True, parse_sadp, SADP_PROBE.format(id=str(uuid4()).upper()).encode(), (MULTICAST, SADP_PORT)),
            (0, False, parse_dahua, DAHUA_PROBE, ("255.255.255.255", DAHUA_PORT)),
        )
        for port, group, parser, probe, target in plans:
            try:
                sock = _socket(address, port, group)
            except OSError:
                continue  # for example another program holds the port; the other probes still run
            sockets.append((sock, parser))
            try:
                sock.sendto(probe, target)
            except OSError:
                pass
    try:
        end = time.monotonic() + seconds
        lookup = dict(sockets)
        while lookup and (left := end - time.monotonic()) > 0:
            ready, _, _ = select.select(list(lookup), [], [], left)
            for sock in ready:
                try:
                    data, sender = sock.recvfrom(MAX_REPLY)
                except OSError:
                    continue
                _merge(devices, sender[0], lookup[sock](data))
    finally:
        for sock, _ in sockets:
            sock.close()
    return devices


def _open(host: str, port: int, timeout: float = SWEEP_TIMEOUT) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _get(host: str, port: int, path: str, headers: dict | None = None, timeout: float = 2, tls: bool = False):
    """One plain GET to a device on this network: (status, headers, body). No redirects, no proxies."""
    if tls:
        ctx = ssl.create_default_context()
        ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE  # the recorder's own self-signed certificate, on this LAN only
        conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=ctx)
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", path, headers=headers or {})
        r = conn.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read(MAX_REPLY)
    finally:
        conn.close()


def identify(host: str, port: int = 80) -> str:
    """Which brand is this? One request without a password."""
    try:
        status, headers, body = _get(host, port, "/ISAPI/System/deviceInfo")
    except (OSError, http.client.HTTPException):
        return "generic"
    text = " ".join((headers.get("server", ""), headers.get("www-authenticate", ""), body[:2000].decode("utf-8", "ignore"))).lower()
    if re.search(r"hikvision|dnvrs-webs|dvrdvs-webs|app-webs|<usercheck|retrylogintime", text):
        return "hikvision"
    if "dahua" in text or "dh_web" in text or "dhweb" in text:
        return "dahua"
    return "generic"


def sweep(addresses: list[str]) -> dict:
    """Last resort: a TCP connect check of each address in this computer's own /24 only."""
    own = set(addresses)
    hosts = list(dict.fromkeys(str(h) for a in addresses for h in own_network(a).hosts() if str(h) not in own))

    def check(host):
        return host, [port for port in SWEEP_PORTS if _open(host, port)]

    devices = {}
    with ThreadPoolExecutor(SWEEP_WORKERS) as pool:
        for host, ports in pool.map(check, hosts):
            if not ports:
                continue
            vendor = "dahua" if 37777 in ports else identify(host)
            if vendor == "generic" and 554 in ports and 8000 in ports:
                vendor = "hikvision"
            if vendor == "generic" and 554 not in ports:
                continue  # an open 8000 alone is usually an unrelated web server
            devices[host] = {"host": host, "vendor": vendor, "model": "", "http_port": 80, "recorder": vendor != "generic",
                             "found_by": "network check"}  # fmt: skip
    return devices


def search(deep: bool = False) -> dict:
    """{'networks': [...], 'devices': [...], 'checked_every_address': bool}, recorders first."""
    addresses = local_addresses()
    networks = [str(own_network(a)) for a in addresses]
    if not addresses:
        return {"networks": [], "devices": [], "checked_every_address": False}
    with _search_lock:
        devices = listen(addresses)
        swept = deep or not devices
        if swept:
            for host, device in sweep(addresses).items():
                _merge(devices, host, device)
    for device in devices.values():
        if device["vendor"] == "generic":
            device["vendor"] = identify(device["host"], device.get("http_port", 80))
        device["rtsp_open"] = _open(device["host"], 554, 1)
    ordered = sorted(devices.values(), key=lambda d: (not d.get("recorder"), d["vendor"] == "generic", ipaddress.ip_address(d["host"])))
    return {"networks": networks, "devices": ordered, "checked_every_address": swept}


# --- Reading a device's cameras with the owner's login ------------------------------------------------------------------


class Rejected(Exception):
    """The device refused the login. Never retried automatically."""


class Locked(Exception):
    """The device says this account is locked for now."""


class Unreadable(Exception):
    """The device answered, but not with a camera list the connector can read."""


class Digest:
    """HTTP Digest login that makes exactly one authenticated attempt per challenge, so a wrong password costs one try."""

    def __init__(self, host: str, port: int, username: str, password: str, tls: bool = False):
        self.host, self.port, self.username, self.password, self.tls = host, port, username, password, tls
        self.challenge: dict | None = None
        self.nc = 0
        self.tried = False

    def _header(self, method: str, path: str) -> str:
        c = self.challenge or {}
        realm, nonce, qop = c.get("realm", ""), c.get("nonce", ""), c.get("qop", "")
        algorithm = c.get("algorithm", "MD5").upper()
        h = hashlib.sha256 if algorithm.startswith("SHA-256") else hashlib.md5

        def hx(s: str) -> str:
            return h(s.encode()).hexdigest()

        ha1 = hx(f"{self.username}:{realm}:{self.password}")
        ha2 = hx(f"{method}:{path}")
        self.nc += 1
        nc, cnonce = f"{self.nc:08x}", os.urandom(8).hex()
        if "auth" in [q.strip() for q in qop.split(",")]:
            response = hx(f"{ha1}:{nonce}:{nc}:{cnonce}:auth:{ha2}")
            extra = f', qop=auth, nc={nc}, cnonce="{cnonce}"'
        else:
            response, extra = hx(f"{ha1}:{nonce}:{ha2}"), ""
        opaque = f', opaque="{c["opaque"]}"' if c.get("opaque") else ""
        return (f'Digest username="{self.username}", realm="{realm}", nonce="{nonce}", uri="{path}", algorithm={c.get("algorithm", "MD5")}, '
                f'response="{response}"{extra}{opaque}')  # fmt: skip

    @staticmethod
    def _parse(header: str) -> dict | None:
        if not header.lower().startswith("digest "):
            return None
        return {k.lower(): v.strip('"') for k, v in re.findall(r'(\w+)=("[^"]*"|[^,\s]+)', header[7:])}

    def get(self, path: str):
        """(status, body). Raises Rejected/Locked when the login is refused."""
        if self.challenge is None:
            status, headers, body = _get(self.host, self.port, path, timeout=HTTP_TIMEOUT, tls=self.tls)
            if status != 401:
                return status, body
            self.challenge = self._parse(headers.get("www-authenticate", ""))
            if self.challenge is None:
                raise Unreadable()  # Basic-only devices are not used: the password would cross the network in the clear
        status, headers, body = _get(self.host, self.port, path, {"Authorization": self._header("GET", path)}, HTTP_TIMEOUT, self.tls)
        if status == 401 and "stale=true" in headers.get("www-authenticate", "").lower():
            self.challenge = self._parse(headers["www-authenticate"])  # a fresh nonce, not a wrong password
            self.nc = 0
            status, headers, body = _get(self.host, self.port, path, {"Authorization": self._header("GET", path)}, HTTP_TIMEOUT, self.tls)
        if status in (401, 403):
            if re.search(rb"lockstatus\W+lock\b", body[:2000], re.I):
                raise Locked()
            raise Rejected()
        return status, body


def _hikvision(c: Digest) -> dict:
    status, body = c.get("/ISAPI/System/deviceInfo")
    root = _xml(body) if status == 200 else None
    if root is None:
        raise Unreadable()
    device = {"model": _clean(_text(root, "model")), "name": _clean(_text(root, "deviceName"))}
    cameras = []
    status, body = c.get("/ISAPI/ContentMgmt/InputProxy/channels")
    root = _xml(body) if status == 200 else None
    if root is not None:
        online = {}
        s2, b2 = c.get("/ISAPI/ContentMgmt/InputProxy/channels/status")
        states = _xml(b2) if s2 == 200 else None
        for node in states.iter() if states is not None else ():
            if node.tag.rsplit("}", 1)[-1] == "InputProxyChannelStatus":
                online[_text(node, "id")] = _text(node, "online").lower() == "true"
        for node in root.iter():
            if node.tag.rsplit("}", 1)[-1] == "InputProxyChannel":
                number = _text(node, "id")
                if number.isdigit():
                    cameras.append({"number": int(number), "name": _clean(_text(node, "name")), "online": online.get(number, True)})
    if not cameras:  # analogue DVR inputs, or a single IP camera
        status, body = c.get("/ISAPI/System/Video/inputs/channels")
        root = _xml(body) if status == 200 else None
        for node in root.iter() if root is not None else ():
            if node.tag.rsplit("}", 1)[-1] == "VideoInputChannel":
                number = _text(node, "id")
                if number.isdigit():
                    cameras.append({"number": int(number), "name": _clean(_text(node, "name")), "online": _text(node, "resDesc").upper() != "NO VIDEO"})
    if not cameras:
        cameras = [{"number": 1, "name": device["name"], "online": True}]
    rtsp = 554
    status, body = c.get("/ISAPI/Security/adminAccesses")
    root = _xml(body) if status == 200 else None
    for node in root.iter() if root is not None else ():
        if node.tag.rsplit("}", 1)[-1] == "AdminAccessProtocol" and _text(node, "protocol").upper() == "RTSP":
            rtsp = _port(_text(node, "portNo"), 554)
    return {**device, "cameras": cameras, "rtsp_port": rtsp}


def parse_dahua_states(text: str) -> dict:
    """{channel number (1-based): online} from Dahua's getCameraState answer."""
    channels, states = {}, {}
    for index, key, value in re.findall(r"states\[(\d+)\]\.(channel|connectionState)=([^\r\n]*)", text):
        (channels if key == "channel" else states)[index] = value.strip()
    found = {}
    for index, channel in channels.items():
        if channel.lstrip("-").isdigit() and int(channel) >= 0 and index in states:
            found[int(channel) + 1] = states[index].lower() == "connected"
    return found


def _dahua(c: Digest) -> dict:
    status, body = c.get("/cgi-bin/magicBox.cgi?action=getSystemInfo")
    if status != 200:
        raise Unreadable()
    text = body.decode("utf-8", "ignore")
    model = re.search(r"deviceType=(.+)", text)
    status, body = c.get("/cgi-bin/configManager.cgi?action=getConfig&name=ChannelTitle")
    cameras = []
    for index, name in re.findall(r"ChannelTitle\[(\d+)\]\.Name=(.*)", body.decode("utf-8", "ignore") if status == 200 else ""):
        cameras.append({"number": int(index) + 1, "name": _clean(name), "online": True})
    if not cameras:
        raise Unreadable()
    status, body = c.get("/cgi-bin/LogicDeviceManager.cgi?action=getCameraState&uniqueChannels[0]=-1")
    if status == 200:
        online = parse_dahua_states(body.decode("utf-8", "ignore"))
        for camera in cameras:
            camera["online"] = online.get(camera["number"], camera["online"])
    return {"model": _clean(model.group(1)) if model else "", "name": "", "cameras": cameras, "rtsp_port": 554}


# ONVIF (any brand): the stream addresses come from the camera itself.

SOAP = ('<?xml version="1.0" encoding="UTF-8"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
        'xmlns:tds="http://www.onvif.org/ver10/device/wsdl" xmlns:trt="http://www.onvif.org/ver10/media/wsdl" '
        'xmlns:tt="http://www.onvif.org/ver10/schema"><s:Header>{auth}</s:Header><s:Body>{body}</s:Body></s:Envelope>')  # fmt: skip


def _wsse(username: str, password: str) -> str:
    nonce, created = os.urandom(16), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    digest = base64.b64encode(hashlib.sha1(nonce + created.encode() + password.encode()).digest()).decode()  # noqa: S324 - the ONVIF standard
    esc = username.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
    return ('<Security s:mustUnderstand="1" xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd">'
            f"<UsernameToken><Username>{esc}</Username>"
            '<Password Type="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest">'
            f"{digest}</Password>"
            f'<Nonce EncodingType="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary">{base64.b64encode(nonce).decode()}</Nonce>'
            f'<Created xmlns="http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd">{created}</Created>'
            "</UsernameToken></Security>")  # fmt: skip


def _soap(host: str, port: int, path: str, body: str, username: str, password: str):
    conn = http.client.HTTPConnection(host, port, timeout=HTTP_TIMEOUT)
    try:
        conn.request("POST", path, SOAP.format(auth=_wsse(username, password), body=body).encode(),
                     {"Content-Type": "application/soap+xml; charset=utf-8"})  # fmt: skip
        r = conn.getresponse()
        data = r.read(MAX_REPLY)
    finally:
        conn.close()
    root = _xml(data)
    if root is None:
        raise Unreadable()
    fault = " ".join(n.text or "" for n in root.iter() if n.tag.rsplit("}", 1)[-1] in ("Value", "Text", "Subcode"))
    if r.status in (400, 401, 403, 500) and re.search(r"NotAuthorized|not authorized|Sender|authority|password", fault, re.I):
        raise Rejected()
    if r.status != 200:
        raise Unreadable()
    return root


def _onvif(host: str, port: int, path: str, username: str, password: str) -> dict:
    root = _soap(host, port, path, '<tds:GetCapabilities><tds:Category>Media</tds:Category></tds:GetCapabilities>', username, password)
    media = _text(root, "XAddr")
    mpath = urlsplit(media).path if media else path
    mport = urlsplit(media).port or port if media else port
    root = _soap(host, mport, mpath, "<trt:GetProfiles/>", username, password)
    profiles = [n.get("token") for n in root.iter() if n.tag.rsplit("}", 1)[-1] == "Profiles" and n.get("token")]
    if not profiles:
        raise Unreadable()
    streams = []
    for token in profiles[:2]:  # main, then sub
        body = ('<trt:GetStreamUri><trt:StreamSetup><tt:Stream>RTP-Unicast</tt:Stream><tt:Transport><tt:Protocol>RTSP</tt:Protocol>'
                f"</tt:Transport></trt:StreamSetup><trt:ProfileToken>{token}</trt:ProfileToken></trt:GetStreamUri>")  # fmt: skip
        uri = _text(_soap(host, mport, mpath, body, username, password), "Uri")
        u = urlsplit(uri)
        if u.scheme == "rtsp" and u.hostname and on_own_network(u.hostname, [host]):
            streams.append(uri.replace("&amp;", "&"))
    if not streams:
        raise Unreadable()
    name = ""
    try:
        info = _soap(host, port, path, "<tds:GetDeviceInformation/>", username, password)
        name = " ".join(x for x in (_clean(_text(info, "Manufacturer")), _clean(_text(info, "Model"))) if x)
    except (Unreadable, OSError, http.client.HTTPException):
        pass
    # The sub stream (second profile) is plenty for the cloud and light on the restaurant's internet.
    stream = streams[1] if len(streams) > 1 else streams[0]
    return {"model": name, "name": "", "cameras": [{"number": 1, "name": name or "Camera", "online": True, "stream": stream}],
            "rtsp_port": urlsplit(stream).port or 554}  # fmt: skip


def read_cameras(device: dict, username: str, password: str) -> dict:
    """Log in once and return the device's camera list, each camera with the local address to read it.

    Raises Rejected, Locked or Unreadable; OSError means it could not be reached.
    """
    host, port, vendor = device["host"], int(device.get("http_port") or 80), device.get("vendor", "generic")
    failure: Exception = Unreadable()
    if vendor in ("hikvision", "dahua"):
        reader = _hikvision if vendor == "hikvision" else _dahua
        for p, tls in ((port, False), (443, True)):  # HTTPS only when plain HTTP is closed, never after a rejection
            try:
                result = reader(Digest(host, p, username, password, tls))
                break
            except (OSError, http.client.HTTPException, Unreadable) as e:
                failure = e
        else:
            result = None  # not readable the brand's own way (for example an EZVIZ camera): ask it over ONVIF instead
        if result is not None:
            for cam in result["cameras"]:
                cam["stream"] = stream_address(vendor, host, result["rtsp_port"], cam["number"])
            result["rtsp_open"] = _open(host, result["rtsp_port"], 2)
            return result
    result = _onvif(host, port, device.get("onvif_path") or "/onvif/device_service", username, password)
    result["rtsp_open"] = _open(host, result["rtsp_port"], 2)
    return result


def stream_address(vendor: str, host: str, rtsp_port: int, number: int, sub: bool = True) -> str:
    """The camera's local stream, without the login (DineCaptain adds it, sealed)."""
    hostport = f"{host}:{rtsp_port}"
    if vendor == "hikvision":
        return f"rtsp://{hostport}/Streaming/Channels/{number}{'02' if sub else '01'}"
    return f"rtsp://{hostport}/cam/realmonitor?channel={number}&subtype={1 if sub else 0}"


def with_login(url: str, username: str, password: str) -> str:
    u = urlsplit(url)
    netloc = f"{quote(username, safe='')}:{quote(password, safe='')}@{u.hostname}" + (f":{u.port}" if u.port else "")
    return u._replace(netloc=netloc).geturl()
