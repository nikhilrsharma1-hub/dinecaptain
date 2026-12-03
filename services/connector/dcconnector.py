"""DineCaptain site connector: relays the restaurant's cameras to the cloud. Outbound only. No AI.

Runs on any small always-on computer at the restaurant (a mini PC, an old laptop, a Raspberry Pi) that can reach
the cameras or recorder on the local network. It asks DineCaptain which cameras to relay, reads each one with
ffmpeg and pushes the compressed stream, unchanged (no decoding, no analysis), to the cloud media server.
Nothing at the restaurant is opened to the internet, and camera passwords never leave this computer except inside
the camera address it was given by DineCaptain (sealed at rest there).

    DCC_TOKEN=dcc_... python3 dcconnector.py --api https://app.dinecaptain.com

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

VERSION = "0.1.0"
log = logging.getLogger("dcconnector")


def call(api: str, token: str, method: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(api.rstrip("/") + "/api/v1" + path, data=data, method=method,
                                 headers={"authorization": f"Bearer {token}", "content-type": "application/json", "accept": "application/json"})  # fmt: skip
    with urllib.request.urlopen(req, timeout=15) as r:  # noqa: S310 - the address is the operator's own DineCaptain
        return json.loads(r.read() or b"{}")


def with_credentials(url: str, user: str, password: str) -> str:
    u = urlsplit(url)
    host = u.hostname or ""
    netloc = f"{quote(user, safe='')}:{quote(password, safe='')}@{host}" + (f":{u.port}" if u.port else "")
    return urlunsplit((u.scheme, netloc, u.path, u.query, ""))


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
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    token = os.environ.get("DCC_TOKEN", "")  # from the environment, so it never shows in a process list
    if not token.startswith("dcc_") or not args.api:
        print("Set DCC_TOKEN (from DineCaptain: Cameras, Add connector) and --api.", file=sys.stderr)
        return 2
    if not shutil.which("ffmpeg"):
        print("Install ffmpeg first (for example: sudo apt install ffmpeg).", file=sys.stderr)
        return 2
    relays: dict[str, Relay] = {}
    log.info("connector %s started", VERSION)
    while True:
        try:
            cfg = call(args.api, token, "GET", "/connector/config")
            wanted = {c["id"]: c for c in cfg["cameras"]}
            for cid in list(relays):
                if cid not in wanted:
                    relays.pop(cid).close()
            for cid, c in wanted.items():
                if cid in relays:
                    relays[cid].update(c)
                else:
                    relays[cid] = Relay(c)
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
