"""DineCaptain site connector: brings the restaurant's cameras to the cloud. Outbound HTTPS only. No AI.

Runs on any small always-on computer at the restaurant (a mini PC, an old laptop, a Raspberry Pi) that can reach
the cameras or recorder on the local network. It asks DineCaptain which cameras to read, then for each one either:
- sends its latest picture (about one a second) to DineCaptain over ordinary HTTPS (the default: no open ports,
  no VPN, works through any restaurant router), or
- relays the compressed video unchanged to the cloud media server, when DineCaptain has that switched on.
Nothing at the restaurant is opened to the internet, and camera passwords never leave this computer except inside
the camera address it was given by DineCaptain (sealed at rest there).

First run, with the short code from DineCaptain (Cameras, Site connectors, Pair):
    python3 dcconnector.py --api https://app.dinecaptain.com --pair ABCD-EFGH
It saves its own token next to itself (dcconnector.token, readable only by you) and carries on from then on:
    python3 dcconnector.py --api https://app.dinecaptain.com

Needs Python 3.10+ and ffmpeg. Standard library only.
"""

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import quote, urlsplit, urlunsplit

VERSION = "0.2.1"
TOKEN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dcconnector.token")
PICTURE_FPS = 1
log = logging.getLogger("dcconnector")


def call(api: str, token: str, method: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"content-type": "application/json", "accept": "application/json"} | ({"authorization": f"Bearer {token}"} if token else {})
    req = urllib.request.Request(api.rstrip("/") + "/api/v1" + path, data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as r:  # noqa: S310 - the address is the operator's own DineCaptain
        return json.loads(r.read() or b"{}")


def with_credentials(url: str, user: str, password: str) -> str:
    u = urlsplit(url)
    host = u.hostname or ""
    netloc = f"{quote(user, safe='')}:{quote(password, safe='')}@{host}" + (f":{u.port}" if u.port else "")
    return urlunsplit((u.scheme, netloc, u.path, u.query, ""))


def post_jpeg(api: str, token: str, path: str, jpeg: bytes) -> None:
    req = urllib.request.Request(api.rstrip("/") + "/api/v1" + path, data=jpeg, method="POST",
                                 headers={"authorization": f"Bearer {token}", "content-type": "image/jpeg"})  # fmt: skip
    with urllib.request.urlopen(req, timeout=10):  # noqa: S310 - the operator's own DineCaptain
        pass


def split_jpegs(buffer: bytearray) -> list[bytes]:
    """Whole JPEG pictures from an MJPEG byte stream (start FFD8 ... end FFD9); the rest stays in the buffer."""
    out = []
    while True:
        start = buffer.find(b"\xff\xd8")
        if start < 0:
            buffer.clear()
            return out
        end = buffer.find(b"\xff\xd9", start + 2)
        if end < 0:
            del buffer[:start]
            return out
        out.append(bytes(buffer[start : end + 2]))
        del buffer[: end + 2]


class Pictures:
    """One camera in picture mode: ffmpeg turns the stream into ~1 JPEG a second; each is sent to DineCaptain over HTTPS."""

    def __init__(self, cam: dict, api: str, token: str):
        self.id, self.name, self.cam, self.api, self.token = cam["id"], cam["name"], cam, api, token
        self.proc: subprocess.Popen | None = None
        self.status, self.detail, self.wait, self.started, self.sent = "connecting", "", 2.0, 0.0, 0
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, name=f"pictures-{self.name}", daemon=True)
        self.thread.start()

    def update(self, cam: dict) -> None:
        changed = cam.get("fps", PICTURE_FPS) != self.cam.get("fps", PICTURE_FPS) or cam["local_url"] != self.cam["local_url"]
        self.cam = cam
        if changed and self.proc and self.proc.poll() is None:
            self.proc.terminate()  # restart with the new rate or address
            self.wait = 0.5

    def run(self) -> None:
        while not self.stop.is_set():
            cam = self.cam
            fps = min(max(int(cam.get("fps", PICTURE_FPS)), 1), 5)
            cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-rtsp_transport", "tcp", "-i", cam["local_url"],
                   "-vf", f"fps={fps},scale='min(1280,iw)':-2", "-q:v", "6", "-f", "image2pipe", "-vcodec", "mjpeg", "-"]  # fmt: skip
            self.started, err = time.time(), ""
            try:
                self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)  # noqa: S603 - fixed program
                buf = bytearray()
                while not self.stop.is_set():
                    chunk = self.proc.stdout.read(65536) if self.proc.stdout else b""
                    if not chunk:
                        break
                    buf.extend(chunk)
                    pics = split_jpegs(buf)
                    if pics:
                        try:
                            post_jpeg(self.api, self.token, f"/connector/frames/{self.id}", pics[-1])  # only the newest matters
                            self.sent += 1
                            self.status, self.detail = "relaying", ""
                        except (urllib.error.URLError, OSError) as e:
                            self.status, self.detail = "failed", f"Can't send pictures to DineCaptain ({type(e).__name__})"
                err = (self.proc.stderr.read() or b"").decode(errors="replace") if self.proc.stderr else ""
            except OSError as e:
                err = str(e)
            if self.stop.is_set():
                break
            self.status = "failed"
            self.detail = ((err.strip().splitlines() or ["The camera stopped sending pictures"])[-1][:150]).replace(cam["local_url"], "<camera>")
            log.warning("camera %s: pictures stopped (%s); retrying in %.0fs", self.name, self.detail, self.wait)
            self.wait = 2.0 if time.time() - self.started > 60 else min(self.wait * 2, 60.0)
            self.stop.wait(self.wait)

    def close(self) -> None:
        self.stop.set()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


class Relay:
    """One camera: an ffmpeg copying the stream from the local address to the cloud, restarted with backoff."""

    def __init__(self, cam: dict):
        self.id, self.name = cam["id"], cam["name"]
        self.cam = cam
        self.proc: subprocess.Popen | None = None
        self.status, self.detail, self.wait, self.started = "connecting", "", 2.0, 0.0
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, name=f"relay-{self.name}", daemon=True)
        self.thread.start()

    def update(self, cam: dict) -> None:
        self.cam = cam  # a fresh publish token is used on the next (re)connect

    def run(self) -> None:
        while not self.stop.is_set():
            cam = self.cam
            if not cam.get("publish_url"):
                self.status, self.detail = "failed", "The cloud isn't accepting relayed cameras yet"
                self.stop.wait(60)
                continue
            target = with_credentials(cam["publish_url"], cam["publish_user"], cam["publish_token"])
            cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-rtsp_transport", "tcp", "-i", cam["local_url"],
                   "-map", "0:v:0", "-c", "copy", "-f", "rtsp", "-rtsp_transport", "tcp", target]  # fmt: skip
            self.started = time.time()
            self.status, self.detail = "relaying", ""
            try:
                self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)  # noqa: S603 - fixed program, arguments from DineCaptain
                _, err = self.proc.communicate()
            except OSError as e:
                err = str(e)
            if self.stop.is_set():
                break
            # Never log the addresses: they can carry the camera's password.
            self.status, self.detail = "failed", (err or "The stream ended").strip().splitlines()[-1][:150] if err else "The stream ended"
            self.detail = self.detail.replace(cam["local_url"], "<camera>").replace(target, "<cloud>")
            log.warning("camera %s: relay stopped (%s); retrying in %.0fs", self.name, self.detail, self.wait)
            self.wait = 2.0 if time.time() - self.started > 60 else min(self.wait * 2, 60.0)
            self.stop.wait(self.wait)

    def close(self) -> None:
        self.stop.set()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


def main() -> int:
    ap = argparse.ArgumentParser(description="DineCaptain site connector (relays cameras to the cloud; no AI)")
    ap.add_argument("--api", default=os.environ.get("DCC_API_URL", ""), help="your DineCaptain address, e.g. https://app.dinecaptain.com")
    ap.add_argument("--pair", default="", help="the short code from DineCaptain (first run only)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not args.api:
        print("Give your DineCaptain address with --api.", file=sys.stderr)
        return 2
    token = os.environ.get("DCC_TOKEN", "")  # from the environment, so it never shows in a process list
    if args.pair:
        try:
            token = call(args.api, "", "POST", "/connector/pair", {"code": args.pair})["token"]
        except urllib.error.HTTPError as e:
            print("That code didn't work (wrong or expired). Make a new one in DineCaptain." if e.code == 404 else f"Pairing failed ({e.code}).", file=sys.stderr)
            return 1
        fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(token)
        log.info("paired; token saved to %s", TOKEN_FILE)
    if not token and os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE) as f:
            token = f.read().strip()
    if not token.startswith("dcc_"):
        print("Pair first: --pair CODE (from DineCaptain: Cameras, Site connectors, Pair).", file=sys.stderr)
        return 2
    if not shutil.which("ffmpeg"):
        print("Install ffmpeg first (for example: sudo apt install ffmpeg).", file=sys.stderr)
        return 2
    relays: dict[str, Relay | Pictures] = {}
    log.info("connector %s started", VERSION)
    while True:
        try:
            cfg = call(args.api, token, "GET", "/connector/config")
            wanted = {c["id"]: c for c in cfg["cameras"]}
            for cid in list(relays):
                if cid not in wanted:
                    relays.pop(cid).close()
            for cid, c in wanted.items():
                mode = Relay if c.get("publish_url") else Pictures  # video relay only when the cloud media server takes it
                if cid in relays and not isinstance(relays[cid], mode):
                    relays.pop(cid).close()
                if cid in relays:
                    relays[cid].update(c)
                else:
                    relays[cid] = Relay(c) if mode is Relay else Pictures(c, args.api, token)
            call(args.api, token, "POST", "/connector/heartbeat",
                 {"version": VERSION, "cameras": [{"id": r.id, "status": r.status, "detail": r.detail} for r in relays.values()]})  # fmt: skip
            time.sleep(min(int(cfg.get("poll_seconds", 60)), 300))
        except urllib.error.HTTPError as e:
            if e.code == 401:
                print("DineCaptain refused this connector's token (revoked?). Stopping.", file=sys.stderr)
                for r in relays.values():
                    r.close()
                return 1
            log.warning("DineCaptain answered %s; trying again in 30s", e.code)
            time.sleep(30)
        except (urllib.error.URLError, OSError, ValueError) as e:
            log.warning("can't reach DineCaptain (%s); trying again in 30s", type(e).__name__)
            time.sleep(30)


if __name__ == "__main__":
    raise SystemExit(main())
