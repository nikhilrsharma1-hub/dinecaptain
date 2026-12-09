"""DineCaptain Connector: finds the restaurant's cameras and brings them to DineCaptain's cloud. Outbound HTTPS only. No AI.

Download it from DineCaptain (Cameras, Site connectors, Add connector) and open it on any always-on computer at the
restaurant that is on the cameras' network. It then:
- installs itself for this user and starts with the computer (no administrator rights, no open ports, no VPN);
- pairs with DineCaptain using the one-time code in its file name, or one typed into its status page;
- searches its own network for cameras and recorders and tells DineCaptain what it found;
- when the owner types a recorder's login in DineCaptain, reads its camera list (one attempt, so it never locks);
- for each camera added, sends its newest picture about once a second over HTTPS, or relays the video unchanged when
  DineCaptain's media server takes it.
Its status page is at http://127.0.0.1:47123 on that computer only.

For a computer without a screen (Linux server):  dinecaptain-connector --headless --pair ABCD-EFGH
Running from source needs Python 3.10+ and PyAV (pip install av).
"""

import argparse
import html
import json
import logging
import logging.handlers
import os
import platform
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from fractions import Fraction
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote, urlsplit, urlunsplit

import dcdiscovery
import dcrelay

VERSION = "0.3.5"
NAME = "DineCaptain Connector"
PORT = 47123
DEFAULT_APIS = ("https://app.dinecaptain.com", "https://staging.dinecaptain.com")
PICTURE_FPS = 1
RESCAN_SECONDS = 6 * 3600
CODE_IN_NAME = re.compile(r"DineCaptain[-_ ]Connector[-_ ]([A-HJ-NP-Z2-9]{4})-?([A-HJ-NP-Z2-9]{4})", re.I)
PAIR_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
FROZEN = bool(getattr(sys, "frozen", False))
SYSTEM = platform.system()  # Windows, Darwin, Linux
log = logging.getLogger("dcconnector")


# --- Where it lives -------------------------------------------------------------------------------------------------


def app_dir() -> str:
    if os.environ.get("DCC_HOME"):
        return os.environ["DCC_HOME"]
    if SYSTEM == "Windows":
        return os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local"), "DineCaptain", "Connector")
    if SYSTEM == "Darwin":
        return os.path.expanduser("~/Library/Application Support/DineCaptain Connector")
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "dinecaptain-connector")


def state_path() -> str:
    return os.path.join(app_dir(), "connector.json")


def load_state() -> dict:
    try:
        with open(state_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


_state_lock = threading.Lock()


def save_state(**changes) -> dict:
    """Merge changes into the state file (readable only by this user: it holds the connector's token)."""
    with _state_lock:
        st = load_state() | changes
        st = {k: v for k, v in st.items() if v is not None}
        os.makedirs(app_dir(), exist_ok=True)
        tmp = state_path() + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(st, f)
        os.replace(tmp, state_path())
        return st


def clean_code(code: str) -> str:
    return "".join(ch for ch in (code or "").upper() if ch in PAIR_ALPHABET)


def code_from_name(path: str) -> str:
    """The pairing code DineCaptain put in the download's file name, e.g. DineCaptain-Connector-ABCD-EFGH.exe."""
    m = CODE_IN_NAME.search(os.path.basename(path))
    return (m.group(1) + m.group(2)).upper() if m else ""


# --- Talking to DineCaptain -------------------------------------------------------------------------------------------


class Revoked(Exception):
    pass


class Offline(ValueError):
    """DineCaptain couldn't be reached (not a wrong code): try the same code again shortly."""


def _ssl_context() -> ssl.SSLContext:
    # A packaged Python brings no certificate authorities of its own (macOS especially): use certifi's, bundled with it.
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


SSL = _ssl_context()


def call(api: str, token: str, method: str, path: str, body: dict | None = None, timeout: float = 15) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"content-type": "application/json", "accept": "application/json", "user-agent": f"DineCaptainConnector/{VERSION}"}
    if token:
        headers["authorization"] = f"Bearer {token}"
    req = urllib.request.Request(api.rstrip("/") + "/api/v1" + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout, context=SSL) as r:  # noqa: S310 - the operator's own DineCaptain, HTTPS
        return json.loads(r.read() or b"{}")


def post_jpeg(api: str, token: str, camera_id: str, jpeg: bytes) -> None:
    req = urllib.request.Request(api.rstrip("/") + f"/api/v1/connector/frames/{camera_id}", data=jpeg, method="POST",
                                 headers={"authorization": f"Bearer {token}", "content-type": "image/jpeg",
                                          "user-agent": f"DineCaptainConnector/{VERSION}"})  # fmt: skip
    with urllib.request.urlopen(req, timeout=10, context=SSL):  # noqa: S310
        pass


def pair(code: str, apis: list[str]) -> tuple[str, dict]:
    """Exchange the one-time code for this connector's own token. Tries each DineCaptain address until one knows it."""
    code = clean_code(code)
    if len(code) != 8:
        raise ValueError("The code has 8 letters and numbers, like ABCD-EFGH.")
    last, offline = "That code didn't work.", True
    for api in apis:
        try:
            r = call(api, "", "POST", "/connector/pair", {"code": code})
            return api, r
        except urllib.error.HTTPError as e:
            offline = False
            last = ("That code is wrong or has expired. Make a new one in DineCaptain: Cameras, Site connectors, Pair."
                    if e.code == 404 else "Too many tries. Wait a few minutes." if e.code == 429 else f"DineCaptain answered {e.code}.")  # fmt: skip
        except (urllib.error.URLError, OSError) as e:
            last = "Can't reach DineCaptain. Check this computer's internet connection."
            log.warning("pairing: can't reach %s (%s)", api, getattr(e, "reason", e))
    raise Offline(last) if offline else ValueError(last)


# --- Cameras ----------------------------------------------------------------------------------------------------------


def with_credentials(url: str, user: str, password: str) -> str:
    u = urlsplit(url)
    netloc = f"{quote(user, safe='')}:{quote(password, safe='')}@{u.hostname or ''}" + (f":{u.port}" if u.port else "")
    return urlunsplit((u.scheme, netloc, u.path, u.query, ""))


FIRST_PICTURE_SECONDS = 40  # recorders with H.265+/Smart Codec can take 30 s to send a full picture (as found in SAI)
ENCRYPTED = "Video can't be decoded: its video encryption is probably on. In the EZVIZ app, switch off Video encryption for this camera."


class Undecodable(Exception):
    """The stream opened but gives no usable picture; the message says why in plain words."""


def _short(err: Exception, *secrets: str) -> str:
    text = str(err).strip() or type(err).__name__
    for s in secrets:
        if s:
            text = text.replace(s, "<camera>")
    text = re.sub(r"rtsps?://\S+", "<camera>", text)  # never a camera address (it can carry the password)
    return (text.splitlines() or [type(err).__name__])[-1][:150]


def plain(err: Exception, *secrets: str) -> str:
    """What went wrong with a camera, in words an owner can act on."""
    if isinstance(err, Undecodable):
        return str(err)
    if isinstance(err, dcdiscovery.Rejected):
        return "The recorder refused the login. Remove the camera and add it again with the right password."
    if isinstance(err, dcdiscovery.Locked):
        return "The recorder has locked this login for now; trying again in 10 minutes."
    text = _short(err, *secrets)
    if "404" in text:
        return "The recorder has no video at this address (no camera on that channel, or no such stream)."
    if "401" in text or "Unauthorized" in text:
        return "The camera refused the login. Remove it and add it again with the right password."
    if re.search(r"timed out|Connection refused|No route|unreachable|Errno (60|61|65)\b", text, re.I):
        return "Can't reach the camera on the network. Check that it is switched on."
    return text


def main_stream(url: str) -> str | None:
    """The same camera's main stream, for a camera without a sub-stream (Hikvision ...02 -> ...01, Dahua subtype=1 -> 0)."""
    u = urlsplit(url)
    m = re.match(r"(.*/Streaming/Channels/\d+)02$", u.path, re.I)
    if m:
        return urlunsplit(u._replace(path=m.group(1) + "01"))
    if re.search(r"(^|&)subtype=1(&|$)", u.query):
        return urlunsplit(u._replace(query=re.sub(r"(^|&)subtype=1(?=&|$)", r"\1subtype=0", u.query)))
    return None


def snapshot_path(url: str) -> str | None:
    """The recorder's own JPEG snapshot for this stream: Hikvision /ISAPI/Streaming/channels/<id>/picture,
    Dahua /cgi-bin/snapshot.cgi?channel=<n>. The recorder decodes the video itself, so the picture is always whole."""
    u = urlsplit(url)
    m = re.match(r"/Streaming/Channels/(\d+)$", u.path, re.I)
    if m:
        return f"/ISAPI/Streaming/channels/{m.group(1)}/picture"
    m = re.search(r"(?:^|&)channel=(\d+)", u.query)
    if u.path.rstrip("/") == "/cam/realmonitor" and m:
        return f"/cgi-bin/snapshot.cgi?channel={m.group(1)}"
    return None


class NoSnapshots(Exception):
    """This device doesn't hand out snapshots: read its video stream instead."""


class Camera:
    """One camera: reads its local stream with PyAV and either sends pictures or relays the video, restarting with backoff."""

    def __init__(self, cam: dict, link: "Link", delay: float = 0.0):
        self.id, self.name, self.cam, self.link = cam["id"], cam["name"], cam, link
        self.status, self.detail, self.sent = "connecting", "", 0
        self.wait, self.started, self.delay = 5.0, 0.0, delay
        self.use_main = False  # switched on when the camera has no sub-stream
        self.snapshots = snapshot_path(cam["local_url"]) is not None  # switched off when the device has none
        self.restart = threading.Event()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, name=f"camera-{self.name}", daemon=True)
        self.thread.start()

    @property
    def relay(self) -> bool:
        return bool(self.cam.get("publish_url"))

    def url(self) -> str:
        return (main_stream(self.cam["local_url"]) if self.use_main else None) or self.cam["local_url"]

    def update(self, cam: dict) -> None:
        old = self.cam
        self.cam = cam
        if (cam["local_url"], cam.get("fps"), bool(cam.get("publish_url"))) != (old["local_url"], old.get("fps"), bool(old.get("publish_url"))):
            self.use_main = False
            self.snapshots = snapshot_path(cam["local_url"]) is not None
            self.restart.set()
            self.wait = 0.5

    def run(self) -> None:
        import av  # bundled in the download

        # Cameras on one recorder start a couple of seconds apart: a burst of connections can make it drop data.
        if self.stop.wait(self.delay):
            return
        while not self.stop.is_set():
            self.restart.clear()
            cam, url, self.started = self.cam, self.url(), time.time()
            wait = None
            relay = None
            try:
                self.status, self.detail = "connecting", ""
                if self.snapshots and not cam.get("publish_url"):
                    try:
                        self._snapshots(cam)
                    except NoSnapshots:
                        log.info("camera %s: no snapshots on this device; reading its video stream", self.name)
                        self.snapshots = False
                        continue
                else:
                    # Through SAI's relay: it answers the recorder's login on every RTSP request (Hikvision NVRs break
                    # the session otherwise) and keeps the password out of the decoder.
                    relay = dcrelay.RtspRelay(url)
                    with av.open(relay.local_url, options={"rtsp_transport": "tcp"}, timeout=(15.0, 15.0)) as inp:
                        if cam.get("publish_url"):
                            self._relay(av, inp, cam)
                        else:
                            self._pictures(av, inp, cam)
                if self.stop.is_set():
                    break
                err = "The camera stopped sending video" if not self.restart.is_set() else ""
            except Exception as e:  # noqa: BLE001 - any camera or network failure: report it and try again
                err = plain(e, url, cam["local_url"])
                if "404" in _short(e, url) and not self.use_main and main_stream(cam["local_url"]):
                    log.info("camera %s: no sub-stream; using its main stream", self.name)
                    self.use_main = True
                    continue
                if isinstance(e, Undecodable):
                    wait = 120.0  # nothing will change by itself soon; don't keep the recorder busy
                if isinstance(e, (dcdiscovery.Rejected, dcdiscovery.Locked)):
                    wait = 600.0  # never keep trying a refused login: recorders lock the account
            finally:
                if relay is not None:
                    relay.stop()
            if self.stop.is_set():
                break
            if self.restart.is_set():
                continue
            self.status, self.detail = "failed", err
            self.wait = wait or (5.0 if time.time() - self.started > 60 else min(self.wait * 2, 120.0))
            log.warning("camera %s: %s; trying again in %.0fs", self.name, err, self.wait)
            self.stop.wait(self.wait)

    def _snapshots(self, cam: dict) -> None:
        """Pictures straight from the recorder's snapshot page, at the camera's rate. Raises NoSnapshots if it has none."""
        u = urlsplit(cam["local_url"])
        host, path = u.hostname or "", snapshot_path(cam["local_url"])
        if not dcdiscovery.on_own_network(host):
            raise Undecodable("This camera isn't on the connector's network.")
        device = next((d for d in self.link.found.get("devices", []) if d["host"] == host), {})
        port = int(device.get("http_port") or 80)
        login = (unquote(u.username or ""), unquote(u.password or ""))
        client = dcdiscovery.Digest(host, port, *login)
        fps = min(max(int(cam.get("fps", PICTURE_FPS)), 1), 5)
        got, fails = False, 0
        while not (self.stop.is_set() or self.restart.is_set()):
            started = time.monotonic()
            try:
                status, body = client.get(path)
            except dcdiscovery.Rejected:
                if not got:
                    raise
                client = dcdiscovery.Digest(host, port, *login)  # an expired nonce looks like a refusal: one fresh login
                status, body = client.get(path)
            except dcdiscovery.Unreadable:
                raise NoSnapshots() from None
            if status in (404, 405, 501) or (status == 200 and not body.startswith(b"\xff\xd8")):
                if not got:
                    raise NoSnapshots()
                fails += 1
            elif status != 200:
                fails += 1
            else:
                fails, got = 0, True
                jpeg = body if len(body) <= 600_000 else None
                if jpeg is None:
                    raise NoSnapshots()  # too big to send as is: the video stream path scales it down
                try:
                    post_jpeg(self.link.api, self.link.token, self.id, jpeg)
                    self.sent += 1
                    self.status, self.detail = "relaying", ""
                except urllib.error.HTTPError as e:
                    if e.code == 401:
                        raise Revoked() from e
                    self.status, self.detail = "failed", f"DineCaptain refused the picture ({e.code})"
                except (urllib.error.URLError, OSError) as e:
                    self.status, self.detail = "failed", f"Can't send pictures to DineCaptain ({type(e).__name__})"
            if fails >= 10:
                raise Undecodable(f"The recorder stopped giving pictures for this camera (it answered {status}).")
            self.stop.wait(max(0.05, 1.0 / fps - (time.monotonic() - started)))

    def _pictures(self, av, inp, cam: dict) -> None:
        """Like SAI: every packet is read (so the stream never backs up), undecodable packets before the first full
        picture are expected and skipped, and nothing is sent until a real key-frame picture has been decoded."""
        stream = inp.streams.video[0]
        stream.thread_type = "AUTO"
        fps = min(max(int(cam.get("fps", PICTURE_FPS)), 1), 5)
        gap, last = 1.0 / fps, 0.0
        opened, pictured, packets, keyframes, bad = time.monotonic(), False, 0, 0, 0
        self.detail = "Waiting for the first full picture"
        for packet in inp.demux(stream):
            if self.stop.is_set() or self.restart.is_set():
                return
            if packet.size == 0:
                continue
            packets += 1
            keyframes += bool(packet.is_keyframe)
            try:
                frames = stream.decode(packet)
                bad = 0
            except av.error.FFmpegError:
                frames, bad = [], bad + 1
                if pictured and bad > 300:
                    raise Undecodable("The camera's video stopped decoding.") from None
            if not pictured and time.monotonic() - opened > FIRST_PICTURE_SECONDS:
                raise Undecodable(ENCRYPTED if keyframes >= 2 else "No full picture arrived in 40 seconds.")
            for frame in frames:
                if not pictured and not frame.key_frame:
                    continue  # before the first key frame a decoder outputs grey placeholders
                pictured = True
                now = time.monotonic()
                if now - last < gap:
                    continue
                last = now
                w = min(1280, frame.width) // 2 * 2
                h = max(2, int(frame.height * w / max(frame.width, 1)) // 2 * 2)
                # A fresh encoder per picture (once a second, so cheap): reusing one fails on the second frame when
                # the camera already sends full-range video, as found on a Hikvision recorder.
                enc = av.CodecContext.create("mjpeg", "w")
                enc.width, enc.height, enc.pix_fmt, enc.time_base = w, h, "yuvj420p", Fraction(1, 25)
                enc.options = {"qmin": "3", "qmax": "9"}
                still = frame.reformat(width=w, height=h, format="yuvj420p")
                still.pts = None
                jpeg = b"".join(bytes(p) for p in enc.encode(still)) + b"".join(bytes(p) for p in enc.encode(None))
                try:
                    post_jpeg(self.link.api, self.link.token, self.id, jpeg)
                    self.sent += 1
                    self.status, self.detail = "relaying", ""
                except urllib.error.HTTPError as e:
                    if e.code == 401:
                        raise Revoked() from e
                    self.status, self.detail = "failed", f"DineCaptain refused the picture ({e.code})"
                except (urllib.error.URLError, OSError) as e:
                    self.status, self.detail = "failed", f"Can't send pictures to DineCaptain ({type(e).__name__})"

    def _relay(self, av, inp, cam: dict) -> None:
        target = with_credentials(cam["publish_url"], cam["publish_user"], cam["publish_token"])
        src = inp.streams.video[0]
        try:
            with av.open(target, mode="w", format="rtsp", options={"rtsp_transport": "tcp"}, timeout=(15.0, 15.0)) as out:
                dst = out.add_stream_from_template(src)
                self.status, self.detail = "relaying", ""
                for packet in inp.demux(src):
                    if self.stop.is_set() or self.restart.is_set():
                        return
                    if packet.dts is None:
                        continue
                    packet.stream = dst
                    out.mux(packet)
                    self.sent += 1
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(_short(e, target, cam["local_url"])) from None

    def close(self) -> None:
        self.stop.set()


def read_error(e: Exception) -> str:
    if isinstance(e, dcdiscovery.Rejected):
        return "The device refused that username or password. It wasn't tried again, so it won't lock."
    if isinstance(e, dcdiscovery.Locked):
        return "The device has locked this account for now. Wait for it to unlock (often 30 minutes), then try again."
    if isinstance(e, dcdiscovery.Unreadable):
        return "The device answered, but not with a camera list the connector can read."
    return f"Couldn't reach the device ({type(e).__name__})."


def without_login(url: str) -> str:
    u = urlsplit(url)
    return urlunsplit((u.scheme, (u.hostname or "") + (f":{u.port}" if u.port else ""), u.path, u.query, ""))


# --- The link to DineCaptain --------------------------------------------------------------------------------------------


class Link:
    """Pairs, checks in, searches the network, runs the owner's read requests and keeps the cameras running."""

    def __init__(self, apis: list[str], headless: bool):
        st = load_state()
        self.apis, self.headless = apis, headless
        self.api, self.token = st.get("api", ""), st.get("token", "")
        self.restaurant, self.connector = st.get("restaurant", ""), st.get("connector", "")
        self.cameras: dict[str, Camera] = {}
        self.found: dict = st.get("found") or {}
        self.found_sent = False
        self.scan_due = True
        self.scanning = False
        self.results: list[dict] = []
        self.status, self.problem = ("connecting", "") if self.token else ("unpaired", "")
        self.last_contact = 0.0
        self.publish_ready = False
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.logins: dict[str, tuple] = {}  # host -> (username, password, camera list, when): typed on this page, kept 10 minutes

    # pairing
    def pair(self, code: str) -> None:
        api, r = pair(code, [self.api] if self.api and not self.token else self.apis)
        self.api, self.token = api, r["token"]
        self.restaurant, self.connector = r.get("restaurant", ""), r.get("connector", "")
        save_state(api=api, token=self.token, restaurant=self.restaurant, connector=self.connector, pending_code=None)
        self.status, self.problem, self.found_sent, self.scan_due = "connecting", "", False, True
        log.info("paired with %s", api)
        self.wake.set()

    def unpair(self, why: str = "") -> None:
        for c in self.cameras.values():
            c.close()
        self.cameras.clear()
        self.token = ""
        save_state(token=None, restaurant=None, connector=None)
        self.status, self.problem = "unpaired", why

    # network search
    def scan(self, deep: bool = False) -> None:
        if self.scanning:
            return
        self.scanning = True
        try:
            r = dcdiscovery.search(deep=deep)
            self.found = {"networks": r["networks"], "devices": r["devices"], "checked_every_address": r["checked_every_address"], "at": time.time()}
            save_state(found=self.found)
            self.found_sent = False
            log.info("network search: %d devices on %s", len(r["devices"]), ", ".join(r["networks"]) or "no network")
        finally:
            self.scanning = False
            self.wake.set()

    def read(self, job: dict) -> None:
        """Read one found device's cameras with the login the owner typed in DineCaptain. One attempt."""
        out = {"id": job["id"], "ok": False}
        device = next((d for d in self.found.get("devices", []) if d["host"] == job.get("host")), None)
        try:
            if device is None or not dcdiscovery.on_own_network(device["host"]):
                out["error"] = "This connector hasn't found that device on its own network. Search again."
            else:
                login = job.get("login") or {}
                r = dcdiscovery.read_cameras(device, login.get("username", ""), login.get("password", ""))
                out |= {"ok": True, "result": r}
        except (dcdiscovery.Rejected, dcdiscovery.Locked, dcdiscovery.Unreadable, OSError) as e:
            out["error"] = read_error(e)
        with self.lock:
            self.results.append(out)
        self.wake.set()

    # adding cameras from this computer's own page
    def local_read(self, host: str, username: str, password: str) -> list[dict]:
        device = next((d for d in self.found.get("devices", []) if d["host"] == host), None)
        if device is None or not dcdiscovery.on_own_network(host):
            raise ValueError("That device isn't in the list any more. Search again.")
        try:
            r = dcdiscovery.read_cameras(device, username, password)
        except (dcdiscovery.Rejected, dcdiscovery.Locked, dcdiscovery.Unreadable, OSError) as e:
            raise ValueError(read_error(e)) from None
        self.logins[host] = (username, password, r, time.time())
        sent = {without_login(c.cam["local_url"]) for c in self.cameras.values()}
        return [{"number": c["number"], "name": c["name"] or f"Camera {c['number']}", "online": c["online"], "added": c["stream"] in sent}
                for c in r["cameras"]]  # fmt: skip

    def local_add(self, host: str, picks: list[dict]) -> int:
        kept = self.logins.get(host)
        if not kept or time.time() - kept[3] > 600:
            raise ValueError("Type the login again, then add the cameras.")
        if not self.token:
            raise ValueError("Pair with DineCaptain first.")
        username, password, r, _ = kept
        by = {c["number"]: c for c in r["cameras"]}
        cams = [{"number": int(p["number"]), "name": (str(p.get("name") or "").strip() or f"Camera {p['number']}")[:60],
                 "stream": by[int(p["number"])]["stream"]} for p in picks if int(p.get("number", 0)) in by]  # fmt: skip
        if not cams:
            raise ValueError("Tick at least one camera.")
        try:
            out = call(self.api, self.token, "POST", "/connector/cameras", {"host": host, "username": username, "password": password, "cameras": cams})
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read()).get("error", {}).get("message")
            except ValueError:
                msg = None
            raise ValueError(msg or f"DineCaptain answered {e.code}.") from None
        except (urllib.error.URLError, OSError):
            raise ValueError("Can't reach DineCaptain. Check this computer's internet connection.") from None
        self.logins.pop(host, None)  # the login now lives only inside DineCaptain's sealed camera addresses
        self.wake.set()  # pick the new cameras up now
        return int(out.get("added", 0))

    # the loop
    def run(self) -> None:
        last_scan = 0.0
        while True:
            pending = load_state().get("pending_code")
            if pending and not self.token:
                try:
                    self.pair(pending)
                except Offline as e:
                    self.problem = str(e)  # keep the code and try again
                    self.wake.wait(10)
                    self.wake.clear()
                    continue
                except ValueError as e:
                    self.problem = str(e)
                    save_state(pending_code=None)
            if not self.token:
                self.wake.wait(2)
                self.wake.clear()
                continue
            if self.scan_due or time.time() - last_scan > RESCAN_SECONDS:
                self.scan_due, last_scan = False, time.time()
                threading.Thread(target=self.scan, daemon=True).start()
            wait = 30
            try:
                cfg = call(self.api, self.token, "GET", "/connector/config")
                self.restaurant = cfg.get("restaurant", self.restaurant)
                self.connector = cfg.get("connector", self.connector)
                self.publish_ready = bool(cfg.get("publish_ready"))
                for job in cfg.get("jobs", []):
                    if job.get("type") == "scan":
                        last_scan = time.time()
                        threading.Thread(target=self.scan, kwargs={"deep": True}, daemon=True).start()
                    elif job.get("type") == "read":
                        threading.Thread(target=self.read, args=(job,), daemon=True).start()
                self.sync(cfg.get("cameras", []))
                with self.lock:
                    results, self.results = self.results, []
                beat = {"version": VERSION, "platform": f"{SYSTEM} {platform.machine()}"[:60], "results": results,
                        "cameras": [{"id": c.id, "status": c.status, "detail": c.detail[:150]} for c in self.cameras.values()],
                        "scanning": self.scanning}  # fmt: skip
                if not self.found_sent and self.found:
                    beat["found"] = self.found
                try:
                    call(self.api, self.token, "POST", "/connector/heartbeat", beat)
                except Exception:
                    with self.lock:
                        self.results = results + self.results  # keep them for the next check-in
                    raise
                self.found_sent = self.found_sent or "found" in beat
                self.status, self.problem, self.last_contact = "connected", "", time.time()
                wait = min(max(int(cfg.get("poll_seconds", 30)), 3), 300)
            except urllib.error.HTTPError as e:
                if e.code == 401:
                    log.warning("DineCaptain refused this connector's token (removed?)")
                    self.unpair("This connector was removed in DineCaptain. To use it again, pair it with a new code.")
                    continue
                self.status, self.problem = "trouble", f"DineCaptain answered {e.code}; trying again shortly."
            except (urllib.error.URLError, OSError, ValueError) as e:
                self.status, self.problem = "trouble", f"Can't reach DineCaptain ({type(e).__name__}); trying again shortly."
            if any(isinstance(c, Camera) and c.status == "failed" and c.detail.startswith("DineCaptain refused") for c in self.cameras.values()):
                wait = min(wait, 10)
            self.wake.wait(wait)
            self.wake.clear()

    def sync(self, wanted_list: list[dict]) -> None:
        wanted = {c["id"]: c for c in wanted_list}
        for cid in list(self.cameras):
            if cid not in wanted:
                self.cameras.pop(cid).close()
        for cid, c in wanted.items():
            if cid in self.cameras:
                self.cameras[cid].update(c)
            else:
                self.cameras[cid] = Camera(c, self, delay=2.0 * sum(1 for x in self.cameras.values() if x.thread.is_alive() and x.status == "connecting"))

    def snapshot(self) -> dict:
        hosts: dict[str, int] = {}
        for c in self.cameras.values():
            h = urlsplit(c.cam["local_url"]).hostname or ""
            hosts[h] = hosts.get(h, 0) + 1
        found = dict(self.found) if self.found else {}
        if found.get("devices"):
            found["devices"] = [d | {"sending": hosts.get(d["host"], 0)} for d in found["devices"]]
        return {
            "version": VERSION, "status": self.status, "problem": self.problem, "paired": bool(self.token),
            "restaurant": self.restaurant, "connector": self.connector, "api": self.api,
            "last_contact": self.last_contact, "scanning": self.scanning, "found": found,
            "cameras": [{"name": c.name, "status": c.status, "detail": c.detail, "sent": c.sent, "mode": "video" if c.relay else "pictures"}
                        for c in self.cameras.values()],
        }  # fmt: skip


# --- The status page (this computer only) --------------------------------------------------------------------------------

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>DineCaptain Connector</title><style>
:root{color-scheme:light dark;--bg:#f6f7fb;--card:#fff;--ink:#14162b;--ink2:#5b5f78;--line:#e3e5ef;--brand:#1f2a7a;--soft:#eef0fb;--ok:#0f7a3d;--bad:#b42318}
@media (prefers-color-scheme:dark){:root{--bg:#0f1020;--card:#191b30;--ink:#f1f2fa;--ink2:#a6a9c2;--line:#2b2e4a;--brand:#8e9bff;--soft:#22254a}}
*{box-sizing:border-box}body{margin:0;font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--bg);color:var(--ink)}
main{max-width:760px;margin:0 auto;padding:32px 20px}h1{font-size:24px;margin:0 0 4px}.sub{color:var(--ink2);margin:0 0 24px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px;margin-bottom:16px}
h2{font-size:17px;margin:0 0 12px}.dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:8px;background:var(--ink2)}
.ok .dot{background:var(--ok)}.bad .dot{background:var(--bad)}ul{list-style:none;margin:0;padding:0}
li.row{padding:12px 0;border-top:1px solid var(--line)}li.row:first-child{border-top:0}.line{display:flex;justify-content:space-between;align-items:center;gap:12px}
.muted{color:var(--ink2);font-size:14px}input{font:inherit;padding:9px 11px;border:1px solid var(--line);border-radius:10px;background:var(--bg);color:var(--ink);min-width:0}
input.code{font-size:22px;letter-spacing:.2em;text-transform:uppercase;width:12ch}
button{font:inherit;font-weight:600;padding:9px 15px;border-radius:10px;border:0;background:var(--brand);color:#fff;cursor:pointer;white-space:nowrap}
button.secondary{background:transparent;color:var(--brand);border:1px solid var(--line)}button:disabled{opacity:.5;cursor:default}
.err{color:var(--bad);margin:8px 0 0}.good{color:var(--ok);margin:8px 0 0;font-weight:600}form{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.panel{margin-top:12px;padding:14px;border-radius:12px;background:var(--soft)}.panel label{display:block;font-size:14px;font-weight:600;margin-bottom:4px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}@media(max-width:560px){.grid{grid-template-columns:1fr}}
.cam{display:flex;align-items:center;gap:10px;padding:6px 0}.cam input[type=text]{flex:1}.cam input[type=checkbox]{width:20px;height:20px}</style></head><body><main>
<h1>DineCaptain Connector</h1><p class="sub">Brings this restaurant's cameras to DineCaptain. Keep this computer on and connected.</p>
<div id="app"><div class="card">Loading…</div></div></main><script>
const e=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const post=(p,b)=>fetch(p,{method:"POST",headers:{"content-type":"application/json","x-dc":"1"},body:JSON.stringify(b||{})}).then(r=>r.json());
let s=null,err="",open=null,cams=null,busy=false,openErr="",done="",typing=false,shown="";
const brand=x=>x.vendor==="hikvision"&&/^CS-/i.test(x.model)?"EZVIZ":/^CP-/i.test(x.model)?"CP Plus":x.vendor==="generic"?"":x.vendor[0].toUpperCase()+x.vendor.slice(1);
function ago(t){if(!t)return"never";const n=Math.round(Date.now()/1000-t);return n<60?"just now":n<3600?Math.round(n/60)+" min ago":Math.round(n/3600)+" h ago"}
async function refresh(){try{s=await (await fetch("/status")).json()}catch{s=null}if(!open&&!typing)render()}
function panel(x){
 if(cams===null){const ez=x.vendor==="hikvision"&&/^CS-/i.test(x.model);return `<div class="panel"><p style="margin:0 0 10px">Type the ${x.recorder?"recorder's":"camera's"} login: the one you use in its app or on its web page. It is tried once, so a wrong password can't lock it.${ez?" For an EZVIZ camera use <b>admin</b> and the verification code on the sticker under the camera.":""}</p>
 <form id="lf"><div class="grid" style="flex:1"><div><label for="u">Username</label><input id="u" value="admin" autocomplete="off" style="width:100%"></div><div><label for="p">Password</label><input id="p" type="password" autocomplete="off" style="width:100%"></div></div>
 <div style="display:flex;gap:8px;margin-top:4px"><button ${busy?"disabled":""}>${busy?"Checking…":"Find its cameras"}</button><button type="button" class="secondary" id="cancel">Cancel</button></div></form>${openErr?`<p class="err">${e(openErr)}</p>`:""}</div>`}
 const n=cams.filter(c=>c.pick&&!c.added).length;
 return `<div class="panel"><p style="margin:0 0 6px"><b>${cams.length} camera${cams.length===1?"":"s"}</b> on this ${x.recorder?"recorder":"device"}. Tick the ones to send to DineCaptain; you can rename them.</p>
 ${cams.map((c,i)=>`<div class="cam"><input type="checkbox" data-i="${i}" aria-label="Add camera ${c.number}" ${c.added?"checked disabled":c.pick?"checked":""}><span class="muted" style="width:2em">${c.number}</span><input type="text" data-n="${i}" value="${e(c.name)}" ${c.added?"disabled":""} aria-label="Name for camera ${c.number}"><span class="muted">${c.added?"Added":c.online?"Online":"No signal"}</span></div>`).join("")}
 <div style="display:flex;gap:8px;margin-top:10px"><button id="add" ${busy||!n?"disabled":""}>${busy?"Adding…":`Add ${n} camera${n===1?"":"s"} to DineCaptain`}</button><button type="button" class="secondary" id="cancel">Cancel</button></div>${openErr?`<p class="err">${e(openErr)}</p>`:""}</div>`}
function render(){const app=document.getElementById("app");if(!s){app.innerHTML='<div class="card bad"><span class="dot"></span>The connector isn\\'t running. Open DineCaptain Connector again.</div>';return}
let h="";
if(!s.paired){h+=`<div class="card"><h2>Pair with DineCaptain</h2><p class="muted">In DineCaptain open <b>Cameras → Site connectors</b>. Type the code shown there.</p>
<form id="pf"><input id="code" class="code" autocomplete="off" maxlength="9" placeholder="ABCD-EFGH" aria-label="Pairing code"><button>Pair</button></form>${s.problem||err?`<p class="err">${e(err||s.problem)}</p>`:""}</div>`}
else{const good=s.status==="connected";h+=`<div class="card ${good?"ok":"bad"}"><h2><span class="dot"></span>${good?"Connected":"Not connected right now"}</h2>
<p>${s.restaurant?`<b>${e(s.restaurant)}</b> · `:""}${e(s.connector||"")}</p><p class="muted">${good?"Last checked in "+ago(s.last_contact):e(s.problem)} · ${e(s.api.replace("https://",""))} · version ${e(s.version)}</p></div>`;
h+=`<div class="card"><h2>Cameras sent to DineCaptain</h2>${done?`<p class="good">${e(done)}</p>`:""}${s.cameras.length?"<ul>"+s.cameras.map(c=>`<li class="row line"><span>${e(c.name)}<br><span class="muted">${c.mode==="video"?"Live video":"About one picture a second"}</span></span><span class="muted">${c.status==="relaying"?"Sending":c.status==="connecting"?"Connecting…":e(c.detail||"Trouble")}</span></li>`).join("")+"</ul>":'<p class="muted">None yet. Press <b>Add cameras</b> on a recorder or camera below.</p>'}</div>`}
const f=s.found||{},d=f.devices||[];h+=`<div class="card"><h2>Found on this network</h2><p class="muted">${s.scanning?"Searching…":f.at?`${d.length} device${d.length===1?"":"s"} on ${e((f.networks||[]).join(", "))}, searched ${ago(f.at)}.`:"Not searched yet."}${d.some(x=>x.recorder)?" If the cameras record to a recorder, add them from the recorder: one login brings in all of them.":""}</p>
${d.length?"<ul>"+d.map(x=>`<li class="row"><div class="line"><span>${e(x.model||x.name||"Camera")}<br><span class="muted">${e(brand(x))} ${x.recorder?"recorder":"camera"} · ${e(x.host)}${x.sending?` · ${x.sending} sent`:""}</span></span>${s.paired&&open!==x.host?`<button class="${x.recorder?"":"secondary"}" data-open="${e(x.host)}">Add cameras</button>`:""}</div>${open===x.host?panel(x):""}</li>`).join("")+"</ul>":""}
<p style="margin-top:12px"><button class="secondary" id="scan" ${s.scanning?"disabled":""}>Search again</button></p></div>`;
if(h!==shown){shown=h;app.innerHTML=h;wire()}}
function wire(){
 const pf=document.getElementById("pf");if(pf){const c=document.getElementById("code");c.onfocus=()=>typing=true;c.onblur=()=>typing=false;pf.onsubmit=async ev=>{ev.preventDefault();typing=false;err="";const r=await post("/pair",{code:c.value});if(!r.ok)err=r.error;refresh()}}
 document.querySelectorAll("[data-open]").forEach(b=>b.onclick=()=>{open=b.dataset.open;cams=null;openErr="";done="";render();document.getElementById("p")?.focus()});
 document.querySelectorAll("#cancel").forEach(b=>b.onclick=()=>{open=null;cams=null;openErr="";render()});
 const lf=document.getElementById("lf");if(lf)lf.onsubmit=async ev=>{ev.preventDefault();const u=document.getElementById("u").value,p=document.getElementById("p").value;if(!p){openErr="Type the password.";render();return}
  busy=true;openErr="";render();const r=await post("/read",{host:open,username:u,password:p});busy=false;
  if(r.ok)cams=r.cameras.map(c=>({...c,pick:c.online&&!c.added}));else openErr=r.error;render()};
 document.querySelectorAll("[data-i]").forEach(b=>b.onchange=()=>{cams[+b.dataset.i].pick=b.checked;render()});
 document.querySelectorAll("[data-n]").forEach(b=>b.oninput=()=>{cams[+b.dataset.n].name=b.value});
 const add=document.getElementById("add");if(add)add.onclick=async()=>{busy=true;openErr="";render();
  const r=await post("/add",{host:open,cameras:cams.filter(c=>c.pick&&!c.added).map(c=>({number:c.number,name:c.name}))});busy=false;
  if(r.ok){done=`${r.added} camera${r.added===1?"":"s"} added. They appear in DineCaptain under Cameras.`;open=null;cams=null;await refresh();render()}else{openErr=r.error;render()}};
 const sc=document.getElementById("scan");if(sc)sc.onclick=async()=>{await post("/search");refresh()}}
refresh();setInterval(refresh,3000);</script></body></html>"""


def serve(link: Link, sock: socket.socket) -> ThreadingHTTPServer:
    allowed = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code: int, body: bytes, kind: str) -> None:
            self.send_response(code)
            self.send_header("content-type", kind)
            self.send_header("content-length", str(len(body)))
            self.send_header("cache-control", "no-store")
            self.send_header("x-frame-options", "DENY")
            self.send_header("content-security-policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data: dict, code: int = 200) -> None:
            self._send(code, json.dumps(data, default=str).encode(), "application/json")

        def _trusted(self) -> bool:
            # Only this computer's own browser: the Host must be ours (no DNS rebinding) and a POST must carry our header
            # (a web page elsewhere can't add it without a CORS preflight, which is never answered).
            if self.headers.get("host") not in allowed:
                return False
            origin = self.headers.get("origin")
            return origin is None or origin in {f"http://{a}" for a in allowed}

        def do_GET(self):
            if not self._trusted():
                return self._send(403, b"Forbidden", "text/plain")
            if self.path == "/":
                return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
            if self.path == "/status":
                return self._json(link.snapshot())
            self._send(404, b"Not found", "text/plain")

        def do_POST(self):
            if not self._trusted() or self.headers.get("x-dc") != "1":
                return self._send(403, b"Forbidden", "text/plain")
            try:
                body = json.loads(self.rfile.read(min(int(self.headers.get("content-length") or 0), 16384)) or b"{}")
            except ValueError:
                body = {}
            if self.path == "/pair":
                try:
                    link.pair(str(body.get("code", "")))
                    return self._json({"ok": True})
                except ValueError as e:
                    return self._json({"ok": False, "error": str(e)})
            if self.path == "/read":
                try:
                    cams = link.local_read(str(body.get("host", "")), str(body.get("username", ""))[:64], str(body.get("password", ""))[:128])
                    return self._json({"ok": True, "cameras": cams})
                except ValueError as e:
                    return self._json({"ok": False, "error": str(e)})
            if self.path == "/add":
                try:
                    return self._json({"ok": True, "added": link.local_add(str(body.get("host", "")), list(body.get("cameras") or [])[:32])})
                except (ValueError, TypeError, KeyError) as e:
                    return self._json({"ok": False, "error": str(e) or "That didn't work."})
            if self.path == "/search":
                threading.Thread(target=link.scan, kwargs={"deep": True}, daemon=True).start()
                time.sleep(0.2)
                return self._json({"ok": True})
            self._send(404, b"Not found", "text/plain")

    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler, bind_and_activate=False)
    server.socket.close()
    server.socket = sock
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def claim_port() -> socket.socket | None:
    """One connector per computer: whoever holds the status page's port is the running one."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if SYSTEM == "Windows":
        s.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR), 1)
    else:
        # A just-stopped copy leaves the port waiting for a minute; reusing it is safe here, as a running copy still
        # holds it listening and makes bind fail.
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(("127.0.0.1", PORT))
        s.listen(16)
        return s
    except OSError:
        s.close()
        return None


def wait_for_page(seconds: float = 20) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=1):
                return True
        except OSError:
            time.sleep(0.3)
    return False


# --- Installing itself (download builds only) ------------------------------------------------------------------------------


def bundle_path() -> str:
    """The thing to copy: the .app on a Mac, the program file elsewhere."""
    exe = os.path.abspath(sys.executable)
    if SYSTEM == "Darwin":
        m = re.match(r"(.+?\.app)/Contents/MacOS/", exe)
        if m:
            return m.group(1)
    return exe


def installed_path() -> str:
    if SYSTEM == "Windows":
        return os.path.join(app_dir(), "DineCaptainConnector.exe")
    if SYSTEM == "Darwin":
        return os.path.join(app_dir(), f"{NAME}.app")
    return os.path.join(app_dir(), "dinecaptain-connector")


def installed_exe() -> str:
    p = installed_path()
    return os.path.join(p, "Contents", "MacOS", "DineCaptainConnector") if SYSTEM == "Darwin" else p


def install() -> str:
    """Copy this program into the user's own folder and have it start with the computer. No administrator rights."""
    src, dst = bundle_path(), installed_path()
    os.makedirs(app_dir(), exist_ok=True)
    if os.path.abspath(src) != os.path.abspath(dst):
        if SYSTEM == "Darwin":
            if os.path.exists(dst):
                shutil.rmtree(dst)
            # The person has already chosen to open this app; the copy is the same app, kept in their own folder.
            subprocess.run(["/usr/bin/ditto", "--noqtn", src, dst], check=True)  # noqa: S603
        else:
            tmp = dst + ".new"
            shutil.copy2(src, tmp)
            try:
                os.replace(tmp, dst)
            except PermissionError:  # the old copy is running (Windows): stop it first
                stop_running()
                time.sleep(1)
                os.replace(tmp, dst)
            os.chmod(dst, 0o755)
    exe = installed_exe()
    if SYSTEM == "Windows":
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, f'"{exe}" --background')
        menu = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs")
        if os.path.isdir(menu):
            with open(os.path.join(menu, f"{NAME}.url"), "w") as f:
                f.write(f"[InternetShortcut]\nURL=http://127.0.0.1:{PORT}/\nIconFile={exe}\nIconIndex=0\n")
    elif SYSTEM == "Darwin":
        agent = os.path.expanduser("~/Library/LaunchAgents/com.dinecaptain.connector.plist")
        os.makedirs(os.path.dirname(agent), exist_ok=True)
        with open(agent, "w") as f:
            f.write(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>Label</key><string>com.dinecaptain.connector</string>
<key>ProgramArguments</key><array><string>{html.escape(exe)}</string><string>--background</string></array>
<key>RunAtLoad</key><true/><key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
<key>ProcessType</key><string>Background</string></dict></plist>
""")
        uid = str(os.getuid())
        subprocess.run(["/bin/launchctl", "bootout", f"gui/{uid}/com.dinecaptain.connector"], capture_output=True)  # noqa: S603
        subprocess.run(["/bin/launchctl", "bootstrap", f"gui/{uid}", agent], capture_output=True)  # noqa: S603
    else:
        unit_dir = os.path.expanduser("~/.config/systemd/user")
        if shutil.which("systemctl") and subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True).returncode == 0:  # noqa: S607
            os.makedirs(unit_dir, exist_ok=True)
            with open(os.path.join(unit_dir, "dinecaptain-connector.service"), "w") as f:
                f.write(f"[Unit]\nDescription={NAME}\nAfter=network-online.target\n\n[Service]\nExecStart={exe} --background\n"
                        "Restart=on-failure\nRestartSec=10\n\n[Install]\nWantedBy=default.target\n")  # fmt: skip
            subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)  # noqa: S607
            subprocess.run(["systemctl", "--user", "enable", "dinecaptain-connector.service"], capture_output=True)  # noqa: S607
            subprocess.run(["systemctl", "--user", "restart", "dinecaptain-connector.service"], capture_output=True)  # noqa: S607
        else:
            auto = os.path.expanduser("~/.config/autostart")
            os.makedirs(auto, exist_ok=True)
            with open(os.path.join(auto, "dinecaptain-connector.desktop"), "w") as f:
                f.write(f"[Desktop Entry]\nType=Application\nName={NAME}\nExec={exe} --background\nX-GNOME-Autostart-enabled=true\n")
    return exe


def start_installed(exe: str) -> None:
    if wait_for_page(0.5):
        return  # launchd or systemd already started it
    kwargs: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "close_fds": True}
    if SYSTEM == "Windows":
        kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen([exe, "--background"], **kwargs)  # noqa: S603


def stop_running() -> None:
    if SYSTEM == "Windows":
        subprocess.run(["taskkill", "/F", "/IM", "DineCaptainConnector.exe"], capture_output=True)  # noqa: S607


def uninstall() -> None:
    if SYSTEM == "Windows":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, NAME)
        except OSError:
            pass
        try:
            os.remove(os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs", f"{NAME}.url"))
        except OSError:
            pass
    elif SYSTEM == "Darwin":
        subprocess.run(["/bin/launchctl", "bootout", f"gui/{os.getuid()}/com.dinecaptain.connector"], capture_output=True)  # noqa: S603
        try:
            os.remove(os.path.expanduser("~/Library/LaunchAgents/com.dinecaptain.connector.plist"))
        except OSError:
            pass
    else:
        subprocess.run(["systemctl", "--user", "disable", "--now", "dinecaptain-connector.service"], capture_output=True)  # noqa: S607
        for p in ("~/.config/systemd/user/dinecaptain-connector.service", "~/.config/autostart/dinecaptain-connector.desktop"):
            try:
                os.remove(os.path.expanduser(p))
            except OSError:
                pass
    print(f"{NAME} will no longer start with this computer. Its folder is {app_dir()}; delete it to remove everything.")


# --- Start ---------------------------------------------------------------------------------------------------------------


def setup_logging(console: bool) -> None:
    os.makedirs(app_dir(), exist_ok=True)
    handlers: list[logging.Handler] = [logging.handlers.RotatingFileHandler(os.path.join(app_dir(), "connector.log"), maxBytes=1_000_000, backupCount=3)]
    if console and sys.stderr:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)


def main() -> int:
    ap = argparse.ArgumentParser(description=f"{NAME} {VERSION}: finds the restaurant's cameras and brings them to DineCaptain (no AI)")
    ap.add_argument("--api", default=os.environ.get("DCC_API_URL", ""), help="your DineCaptain address (normally found by itself)")
    ap.add_argument("--pair", default="", help="the one-time code from DineCaptain (only when it isn't in the file name)")
    ap.add_argument("--headless", action="store_true", help="no browser: for a computer without a screen; logs to the console")
    ap.add_argument("--background", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--no-install", action="store_true", help="run from here without installing or starting with the computer")
    ap.add_argument("--search", action="store_true", help="only list the cameras and recorders found on this network, then stop")
    ap.add_argument("--uninstall", action="store_true", help="stop starting with this computer")
    ap.add_argument("--version", action="version", version=VERSION)
    args = ap.parse_args()

    if args.search:
        print(json.dumps(dcdiscovery.search(deep=True), indent=2))
        return 0
    if args.uninstall:
        uninstall()
        return 0
    setup_logging(console=args.headless or not FROZEN)
    apis = [args.api.rstrip("/")] if args.api else list(DEFAULT_APIS)
    code = clean_code(args.pair) or code_from_name(bundle_path() if FROZEN else sys.argv[0])  # on a Mac, the .app folder's name
    if code and not load_state().get("token"):
        save_state(pending_code=code)

    # A download opened by the person: install it, start the installed copy, show its page, and leave.
    if FROZEN and not args.background and not args.no_install and not args.headless:
        try:
            if os.path.abspath(bundle_path()) != os.path.abspath(installed_path()):
                if SYSTEM == "Windows" and wait_for_page(0.5):
                    stop_running()  # an older copy is running; the new one replaces it
                    time.sleep(1)
                exe = install()
            else:
                exe = installed_exe()
            start_installed(exe)
        except Exception:  # noqa: BLE001 - fall back to running from the downloaded file
            log.exception("couldn't install; running from the downloaded file")
            return run(apis, args, open_page=True)
        if wait_for_page():
            webbrowser.open(f"http://127.0.0.1:{PORT}/")
            return 0
        return run(apis, args, open_page=True)
    return run(apis, args, open_page=not args.background and not args.headless)


def run(apis: list[str], args, open_page: bool) -> int:
    sock = claim_port()
    if sock is None:  # already running: the pending code (if any) is picked up by it
        if open_page:
            webbrowser.open(f"http://127.0.0.1:{PORT}/")
        else:
            print(f"{NAME} is already running on this computer (http://127.0.0.1:{PORT}).", file=sys.stderr)
        return 0
    link = Link(apis, headless=args.headless)
    serve(link, sock)
    log.info("%s %s started (%s); status page http://127.0.0.1:%d", NAME, VERSION, SYSTEM, PORT)
    if open_page:
        webbrowser.open(f"http://127.0.0.1:{PORT}/")
    if args.headless and not link.token and not load_state().get("pending_code"):
        print("Pair first: --pair ABCD-EFGH (the code from DineCaptain: Cameras, Site connectors, Pair).", file=sys.stderr)
        return 2
    link.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
