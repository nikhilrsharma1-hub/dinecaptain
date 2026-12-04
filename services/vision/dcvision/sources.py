"""Where pictures come from: a network camera, or a recorded clip for testing."""

import ipaddress
import os
import socket
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import cv2
import numpy as np

# Ask FFmpeg for TCP (more reliable than UDP through routers) and to give up on a dead camera after 5 s.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|timeout;5000000")


@dataclass
class Frame:
    image: object  # BGR numpy array
    t: float  # wall-clock seconds
    index: int  # position in a clip; -1 for live cameras


class SourceError(Exception):
    pass


def check_address(url: str, network: str) -> None:
    """The API checked this address when it was saved. Check again now: DNS answers change, and this is the moment we connect."""
    u = urlsplit(url)
    if u.scheme not in ("rtsp", "rtsps") or not u.hostname:
        raise SourceError("Only rtsp:// and rtsps:// camera addresses are supported.")
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or 554, type=socket.SOCK_STREAM)
    except OSError as e:
        raise SourceError(f"Can't find {u.hostname} on the network.") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast or ip.is_reserved:
            raise SourceError("This address can't be used for a camera.")
        if network == "internet" and not ip.is_global:
            raise SourceError("This camera is marked as reachable over the internet, but its address is private.")


class Source:
    """Yields frames until the stream ends or breaks. The caller reconnects."""

    PICTURE_WAIT = 20.0  # seconds without a new connector picture before the camera counts as unreachable

    def __init__(self, kind: str, url: str, network: str, fixtures: Path | None, picture=None):
        self.kind, self.url, self.network, self.fixtures = kind, url, network, fixtures
        self.picture = picture  # for kind "picture": fetches (jpeg, captured_at) from DineCaptain
        self.last_stamp = ""
        self.cap = None
        self.clip_fps = 0.0
        self.started = 0.0
        self.n = 0

    def open(self) -> None:
        if self.kind == "picture":
            if self.picture is None:
                raise SourceError("This worker can't read pictures sent by a site connector.")
            self.started, self.n = time.time(), 0
            return
        if self.kind == "fixture":
            if self.fixtures is None:
                raise SourceError("This worker wasn't started with a folder of test clips (--fixtures).")
            path = self.fixtures / f"{self.url.removeprefix('fixture:')}.avi"
            if not path.is_file():
                raise SourceError(f"No test clip called {path.name}.")
            self.cap = cv2.VideoCapture(str(path))
            self.clip_fps = self.cap.get(cv2.CAP_PROP_FPS) or 10.0
        else:
            check_address(self.url, self.network)
            self.cap = cv2.VideoCapture(self.url, cv2.CAP_FFMPEG)
            self.cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        if not self.cap.isOpened():
            raise SourceError("The camera didn't answer.")
        self.started, self.n = time.time(), 0

    def _read_picture(self) -> Frame:
        """Wait for a newer picture from the site connector (they arrive about once a second)."""
        deadline = time.time() + self.PICTURE_WAIT
        while time.time() < deadline:
            got = self.picture(self.url)
            if got and got[1] != self.last_stamp:
                image = cv2.imdecode(np.frombuffer(got[0], np.uint8), cv2.IMREAD_COLOR)
                if image is not None:
                    self.last_stamp = got[1]
                    self.n += 1
                    return Frame(image, time.time(), self.n - 1)
            time.sleep(0.2)
        raise SourceError("No new picture from the site connector. Check it is running at the restaurant.")

    def read(self) -> Frame:
        if self.kind == "picture":
            return self._read_picture()
        ok, image = self.cap.read()
        if not ok and self.kind == "fixture":  # loop the clip
            self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            self.started, self.n = time.time(), 0
            ok, image = self.cap.read()
        if not ok:
            raise SourceError("The picture stopped arriving.")
        if self.kind == "fixture":
            # Play at the clip's own speed, like a camera would.
            due = self.started + self.n / self.clip_fps
            time.sleep(max(0.0, due - time.time()))
            self.n += 1
            return Frame(image, time.time(), self.n - 1)
        return Frame(image, time.time(), -1)

    def close(self) -> None:
        if self.cap is not None:
            self.cap.release()
            self.cap = None
