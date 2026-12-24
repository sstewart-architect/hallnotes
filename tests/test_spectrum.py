# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""The spectrogram lane (spectrum.py): its pictures, and that it reads only what it needs."""
import struct
import zlib

import numpy as np
import pytest

from hallnotes import spectrum


def _decode(png):
    """PNG bytes from spectrum._png back to an h × w × 3 array (no filters, one IDAT, as _png writes)."""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    w, h = struct.unpack(">II", png[16:24])
    i, data = 8, b""
    while i < len(png):
        n = struct.unpack(">I", png[i:i + 4])[0]
        if png[i + 4:i + 8] == b"IDAT":
            data += png[i + 8:i + 8 + n]
        i += 12 + n
    raw = np.frombuffer(zlib.decompress(data), np.uint8).reshape(h, 1 + 3 * w)
    return raw[:, 1:].reshape(h, w, 3)


def test_lane_is_a_picture_of_the_size_asked(raw):
    img = _decode(spectrum.lane(raw, 10, 20, 300, 80))
    assert img.shape == (80, 300, 3)


def test_click_shows_as_a_bright_column(raw):
    """The synthetic recording's click at 15.0 s: high up the lane, its column is brighter than its neighbours'."""
    img = _decode(spectrum.lane(raw, 14, 16, 400, 120)).astype(float).sum(2)
    top = img[:40]                                   # the upper third: above about 2 kHz
    col = top.mean(0)
    at = int((15.0 - 14) / 2 * 400)
    assert col[at - 3:at + 4].max() > 1.5 * np.median(col)


def test_slice_by_slice_reading_gives_the_same_picture(raw, monkeypatch):
    """A long view (here forced) reads one slice per column instead of the whole span, with the same result."""
    whole = spectrum.lane(raw, 0, 40, 200, 60)
    monkeypatch.setattr(spectrum, "READ_WHOLE", 0)
    assert spectrum.lane(raw, 0, 40, 200, 60) == whole


def test_lane_endpoint(raw, own_prefs_file):
    from fastapi.testclient import TestClient
    from pathlib import Path
    from hallnotes import server
    server.STATE["root"] = Path(raw).parent.resolve()
    client = TestClient(server.app, base_url="http://127.0.0.1")
    name = Path(raw).name
    r = client.get("/api/lane", params={"path": name, "a": 0, "b": 5, "w": 120, "h": 40})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert _decode(r.content).shape == (40, 120, 3)
    assert client.get("/api/lane", params={"path": name, "a": 5, "b": 5}).status_code == 404
