# SPDX-License-Identifier: GPL-3.0-or-later
"""What the server refuses: paths outside the recordings folder (from the page or from a shared project file), settings
far outside what any recording needs, requests from other websites, oversized requests, a network address by mistake,
and in the demo, more than its share of the disk."""
import json
import shutil
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from hallnotes import demo, limits, pipeline, project, server


@pytest.fixture()
def site(raw, tmp_path, monkeypatch):
    """A recordings folder of its own with the synthetic recording, and a client for it."""
    root = tmp_path / "root"
    root.mkdir()
    shutil.copyfile(raw, root / "piece-RAW.wav")
    monkeypatch.setitem(server.STATE, "root", root.resolve())
    return root, TestClient(server.app, base_url="http://127.0.0.1")


# ---------- paths ----------
@pytest.mark.parametrize("stem", ["../../../outside/escaped", "/tmp/hallnotes-escaped", "sub/../../x", "a\\b", "..", "C:x"])
def test_export_name_cannot_name_a_folder(site, tmp_path, stem):
    """The exported files' name ("stem") comes from the settings, which a shared project file can hold: it can't lead
    out of the recordings folder, or into another folder at all."""
    root, client = site
    r = client.post("/api/export", json={"path": "piece-RAW.wav", "config": {"formats": ["mp3"], "stem": stem}})
    assert r.status_code == 400, r.text
    assert not list(tmp_path.rglob("*escaped*")) and not Path("/tmp/hallnotes-escaped_320k.mp3").exists()


def test_project_file_cannot_point_outside_its_folder(site, tmp_path):
    """A variant's file in a project is relative to the hallnotes folder: one that leads out of it is refused when the
    page saves it, and in a project file on disk it is shown as missing and never written."""
    root, client = site
    bad = {"excerpts": [{"excerpt": [12.0, 13.0], "items": [{"original": True, "file": "../../../outside/planted.wav"},
                                                            {"file": "../piece-RAW.wav"}]}]}
    r = client.post("/api/project", json={"path": "piece-RAW.wav", "project": bad})
    assert r.status_code == 400, r.text
    project.save(root / "piece-RAW.wav", bad)          # as if someone had shared it
    r = client.post("/api/analyze", json={"path": "piece-RAW.wav"})
    assert r.status_code == 200, r.text
    items = r.json()["project"]["excerpts"][0]["items"]
    assert all(v["missing"] for v in items) and not any("url" in v for v in items)
    assert not list(tmp_path.rglob("planted.wav"))


@pytest.mark.parametrize("path", ["/etc/passwd", "../piece-RAW.wav", "sub/../../x.wav", "C:/Windows/win.ini",
                                  "\\\\server\\share\\x.wav"])
def test_paths_from_the_page_stay_inside(site, path):
    _, client = site
    assert client.get("/api/recording", params={"path": path}).status_code == 400


# ---------- settings ----------
@pytest.mark.parametrize("bad", [
    {"reverb_rt60": 1e5},
    {"target_lufs": float("nan")},
    {"reverb_hall": "cathedral"},
    {"eq": [{"type": "bell", "hz": 1000, "gain_db": 3}] * 100},
    {"repairs": [{"kind": "decough", "events": [[1, 2]], "params": {"n": 2 ** 28}}]},
    {"repairs": [{"kind": "decough", "events": [[1, 2]], "params": {"exec": 1}}]},
    {"repairs": [{"kind": "decough", "events": [[0, 1]] * 1000}]},
    {"repairs": [{"kind": "something"}]},
    {"denoise": {"n": 2 ** 30}},
    {"denoise": "maximum"},
])
def test_settings_far_outside_any_recording_are_refused(bad):
    with pytest.raises(ValueError):
        limits.check_config(bad)


def test_real_settings_pass():
    """The defaults, every repair preset with Aggressive, and each EQ and hall pass, so the limits never refuse a piece."""
    from hallnotes.dsp import master
    from hallnotes.dsp.repair import AGGRESSIVE, PRESETS
    limits.check_config(pipeline.DEFAULTS)
    repairs = [dict(kind="decough", preset=k, events=[[10.0, 10.3]], params=dict(v.get("params", {})),
                    below_hz=v.get("below_hz"), above_hz=v.get("above_hz"), low_params=v.get("low_params"))
               for k, v in PRESETS.items()]
    repairs.append(dict(kind="decough", events=[[1.0, 1.2]], params=AGGRESSIVE["params"], aggressive=True))
    for hall in master.HALLS:
        limits.check_config(dict(pipeline.DEFAULTS, repairs=repairs, reverb_hall=hall, reverb_rt60=3.0,
                                 eq=master.EQ_BANDS, low_cut_hz=40, opening={"region": [0, 5], "over_db": 3, "end": 13},
                                 ride={"thr_db": -26, "ratio": 1.8}, duck=[30, 32, -6]))


def test_the_page_is_told_why(site):
    _, client = site
    r = client.post("/api/export", json={"path": "piece-RAW.wav", "config": {"formats": ["mp3"], "reverb_rt60": 1e5}})
    assert r.status_code == 400 and "reverb_rt60" in r.json()["detail"]
    r = client.get("/api/repair-clip", params={"path": "piece-RAW.wav", "a": 1, "b": 2,
                                               "repairs": json.dumps([{"events": [[1, 2]], "params": {"hop": 1e9}}])})
    assert r.status_code == 400


# ---------- other websites, sizes, the network ----------
def test_other_websites_get_no_answer(site):
    """A page on another site (or another port of this machine) can't use the API, even with a plain GET that a
    browser sends without asking; Hallnotes' own page and tools without a browser can."""
    _, client = site
    assert client.get("/api/files", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.get("/api/files", headers={"Sec-Fetch-Site": "same-site"}).status_code == 403
    assert client.get("/api/files", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/files", headers={"Origin": "null"}).status_code == 403
    assert client.get("/api/files", headers={"Sec-Fetch-Site": "same-origin", "Origin": "http://127.0.0.1"}).status_code == 200
    assert client.get("/api/files").status_code == 200
    assert client.get("/", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 200   # a link to the page is fine


def test_oversized_requests_are_refused(site, monkeypatch):
    _, client = site
    monkeypatch.setattr(server, "MAX_BODY", 1000)
    big = {"path": "piece-RAW.wav", "project": {"notes": "x" * 5000}}
    assert client.post("/api/project", json=big).status_code == 413

    def chunks():   # no Content-Length: counted while it is read
        yield b'{"path": "piece-RAW.wav", "project": {"notes": "'
        for _ in range(10):
            yield b"x" * 500
        yield b'"}}'
    assert client.post("/api/project", content=chunks(), headers={"Content-Type": "application/json"}).status_code == 413


def test_a_network_address_needs_allow_network(monkeypatch):
    with pytest.raises(SystemExit, match="allow-network"):
        server.run(host="0.0.0.0", open_browser=False)


# ---------- the cache ----------
def test_the_cache_keeps_to_its_size(tmp_path, monkeypatch):
    """Past CACHE_MAX_BYTES the least recently used results on disk go first; the newest always stays."""
    monkeypatch.setattr(pipeline, "_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(pipeline, "CACHE_MAX_BYTES", 3 * 4000 * 4 + 1000)   # room for three results of 4000 floats
    pipeline._MEM.clear()
    import os
    import time
    for i in range(5):
        pipeline._cached(f"k{i}", lambda: np.zeros(4000))
        os.utime(tmp_path / "cache" / f"k{i}.npy", (time.time() + i, time.time() + i))   # ordered, whatever the clock
    left = sorted(p.stem for p in (tmp_path / "cache").glob("*.npy"))
    assert left == ["k2", "k3", "k4"]
    pipeline._MEM.clear()


# ---------- the demo ----------
@pytest.fixture()
def demo_client(tmp_path, monkeypatch):
    import time
    monkeypatch.setitem(server.STATE, "root", server.STATE["root"])
    monkeypatch.setitem(server.STATE, "prefs", server.STATE["prefs"])
    for k, v in list(demo.STATE.items()):
        monkeypatch.setitem(demo.STATE, k, v)
    monkeypatch.setattr(pipeline, "CACHE_MAX_BYTES", pipeline.CACHE_MAX_BYTES)
    hosts, canonical = list(server.ALLOWED_HOSTS), list(pipeline.CANONICAL)
    server.start_demo(tmp_path / "demo")
    for _ in range(600):
        if demo.STATE["ready"] or demo.STATE["error"]:
            break
        time.sleep(0.1)
    assert demo.STATE["ready"], demo.STATE["error"]
    yield lambda: TestClient(server.app, base_url="http://try.example.org")
    server.ALLOWED_HOSTS[:] = hosts
    pipeline.CANONICAL[:] = canonical
    server.app.middleware_stack = None


def test_demo_limits(demo_client, monkeypatch):
    """In the demo: the page gets a cookie but no folder until it uses the API; previews are short and few; the cache
    is smaller; the paths of the server's folders aren't shown."""
    c = demo_client()
    visitors = demo.STATE["dir"] / "visitors"
    before = set(visitors.iterdir())
    assert c.get("/").status_code == 200 and demo.COOKIE in c.cookies
    assert set(visitors.iterdir()) == before
    assert c.get("/api/files").json()["root"] == "the demo"
    assert set(visitors.iterdir()) != before
    assert pipeline.CACHE_MAX_BYTES == demo.DEMO_CACHE_BYTES
    monkeypatch.setattr(demo, "PREVIEW_MAX_S", 5)
    long = c.post("/api/preview", json={"path": demo.NAME, "config": {}, "excerpt": [10, 20]})
    assert long.status_code == 400 and "at most" in long.json()["detail"]
    monkeypatch.setattr(demo, "MAX_VARIANTS", 0)
    assert c.post("/api/preview", json={"path": demo.NAME, "config": {}, "excerpt": [12, 14]}).status_code == 409


def test_demo_visitors_keep_to_their_disk_share(demo_client, monkeypatch):
    """Past MAX_VISITOR_BYTES of visitors' own files the longest idle visitors go first (the shared recordings, hard
    links, don't count); the newest is kept."""
    import os
    import time
    a, b = demo_client(), demo_client()
    a.get("/api/files"); b.get("/api/files")
    da = demo.STATE["dir"] / "visitors" / a.cookies[demo.COOKIE]
    db = demo.STATE["dir"] / "visitors" / b.cookies[demo.COOKIE]
    (da / "big.bin").write_bytes(b"x" * 5000)
    (db / "big.bin").write_bytes(b"x" * 5000)
    os.utime(da, (time.time() - 100, time.time() - 100))
    monkeypatch.setattr(demo, "MAX_VISITOR_BYTES", 6000)
    demo.tidy()
    assert not da.exists() and db.exists()


def test_demo_recordings_come_over_https(tmp_path):
    with pytest.raises(ValueError, match="https"):
        demo._download("http://example.org/x.wav", tmp_path / "x.wav")
