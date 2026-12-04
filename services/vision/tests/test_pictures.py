"""Connector cameras in picture mode: the worker reads the newest JPEG sent over HTTPS and waits for a newer one."""

import cv2
import numpy as np
import pytest

from dcvision.sources import Source, SourceError


def jpeg(value: int) -> bytes:
    ok, buf = cv2.imencode(".jpg", np.full((90, 160, 3), value, np.uint8))
    assert ok
    return buf.tobytes()


def test_picture_source_returns_each_new_picture_once(monkeypatch):
    pictures = [(jpeg(50), "t1"), (jpeg(50), "t1"), (jpeg(200), "t2")]
    calls = []

    def fetch(path):
        calls.append(path)
        return pictures.pop(0) if pictures else (jpeg(200), "t2")

    monkeypatch.setattr("dcvision.sources.time.sleep", lambda s: None)
    src = Source("picture", "/vision/frames/abc", "onsite", None, picture=fetch)
    src.open()
    a = src.read()
    b = src.read()  # the repeated "t1" is skipped; the next new one is returned
    assert a.image.shape == (90, 160, 3) and int(a.image.mean()) < 80 and int(b.image.mean()) > 150
    assert calls[0] == "/vision/frames/abc"


def test_picture_source_reports_a_silent_connector(monkeypatch):
    t = [1000.0]
    monkeypatch.setattr("dcvision.sources.time.time", lambda: t[0])

    def nap(s):
        t[0] += 5

    monkeypatch.setattr("dcvision.sources.time.sleep", nap)
    src = Source("picture", "/vision/frames/abc", "onsite", None, picture=lambda p: None)
    src.open()
    with pytest.raises(SourceError, match="site connector"):
        src.read()


def test_one_picture_a_second_is_healthy_for_connector_cameras():
    import numpy as np

    from dcvision.core import FrameHealth

    h = FrameHealth(min_fps=0.4)
    for t in range(6):
        h.update(np.full((9, 16), 100 + t, np.uint8), float(t))
    assert h.status(5.5) == ("ok", "")
    assert FrameHealth().min_fps == 2.0
