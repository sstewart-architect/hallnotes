# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""The demo (hallnotes serve --demo): its recordings, a project per visitor, nothing saved for everyone, the MP3 only."""
import time

import pytest

from hallnotes import demo, pipeline, server


@pytest.fixture()
def demo_site(tmp_path, monkeypatch):
    """The server as the demo, on the synthetic recording, put back as it was afterwards."""
    from fastapi.testclient import TestClient
    monkeypatch.setitem(server.STATE, "root", server.STATE["root"])
    monkeypatch.setitem(server.STATE, "prefs", server.STATE["prefs"])
    for k, v in list(demo.STATE.items()):
        monkeypatch.setitem(demo.STATE, k, v)
    hosts, canonical = list(server.ALLOWED_HOSTS), list(pipeline.CANONICAL)
    rec, = server.start_demo(tmp_path / "demo")
    for _ in range(600):
        if demo.STATE["ready"] or demo.STATE["error"]:
            break
        time.sleep(0.1)
    assert demo.STATE["ready"], demo.STATE["error"]
    yield rec, lambda: TestClient(server.app, base_url="http://try.example.org")
    server.ALLOWED_HOSTS[:] = hosts
    pipeline.CANONICAL[:] = canonical
    server.app.middleware_stack = None


def test_each_visitor_has_their_own_project(demo_site):
    """Any host name is accepted. Each browser gets a cookie and a folder of its own with the one recording, which is
    the only one listed. One visitor's project is not another's, and both share the analysis and caches."""
    rec, client = demo_site
    a, b = client(), client()
    info = a.get("/api/info").json()
    assert info["demo"]["recordings"] == [demo.NAME] and info["demo"]["formats"] == ["mp3"]
    assert demo.COOKIE in a.cookies
    assert a.get("/api/files").json()["files"] == [demo.NAME]
    ra = a.post("/api/analyze", json={"path": demo.NAME}).json()
    assert ra["project"] is None and ra["analysis"]["music_start"] > 0
    saved = a.post("/api/project", json={"path": demo.NAME, "project": {"settings": {"target_lufs": -20}}})
    assert saved.status_code == 200, saved.text
    assert b.post("/api/analyze", json={"path": demo.NAME}).json()["project"] is None      # not A's
    assert a.post("/api/analyze", json={"path": demo.NAME}).json()["project"] is not None
    va = demo.STATE["dir"] / "visitors" / a.cookies[demo.COOKIE] / demo.NAME
    vb = demo.STATE["dir"] / "visitors" / b.cookies[demo.COOKIE] / demo.NAME
    assert va != vb and pipeline.canonical(str(va)) == pipeline.canonical(str(vb)) == str(rec)


def test_nothing_is_saved_for_everyone(demo_site):
    """Defaults, sound profiles, repair presets and proposals are refused; what the interface remembers isn't kept."""
    _, client = demo_site
    c = client()
    assert c.put("/api/prefs", json={"values": {"target_lufs": -14}}).status_code == 403
    assert c.post("/api/pref-sets", json={"name": "Mine", "values": {}}).status_code == 403
    assert c.post("/api/pref-sets/delete", json={"path": "Mine"}).status_code == 403
    assert c.post("/api/repair-presets", json={"name": "x", "preset": {"base": "burst", "params": {}}}).status_code == 403
    assert c.post("/api/repair-presets/delete", json={"path": "x"}).status_code == 403
    assert c.post("/api/open-url", json={"url": "https://github.com/sstewart-architect/hallnotes/issues/new?x"}).status_code == 403
    assert c.put("/api/ui", json={"hide_steps": True}).status_code == 200
    assert not (demo.STATE["dir"] / "interface.json").exists() and not (demo.STATE["dir"] / "preferences.json").exists()


def test_the_demo_exports_the_mp3_only(demo_site):
    """A WAV is refused; the MP3 is written in the visitor's own folder, which they can download and others can't."""
    _, client = demo_site
    a, b = client(), client()
    cfg = {"music": [9.5, 35.0], "formats": ["master", "mp3"]}
    assert a.post("/api/export", json={"path": demo.NAME, "config": cfg}).status_code == 403
    r = a.post("/api/export", json={"path": demo.NAME, "config": dict(cfg, formats=["mp3"])})
    assert r.status_code == 200, r.text
    f = r.json()["files"][0]
    assert f.endswith(".mp3")
    got = a.get("/api/file", params={"path": f})
    assert got.status_code == 200 and got.headers["content-type"] == "audio/mpeg"
    assert b.get("/api/file", params={"path": f}).status_code in (400, 404)


def test_status_and_start_over(demo_site):
    """The status a website checks is open to any site, sets no cookie and makes no visitor. Start over deletes the
    visitor's folder."""
    _, client = demo_site
    c = client()
    before = len(list((demo.STATE["dir"] / "visitors").iterdir()))
    s = c.get("/api/demo/status")
    assert s.json()["ready"] and s.json()["recordings"] == [demo.NAME] and s.json()["source"] == "synthetic"
    assert s.headers["access-control-allow-origin"] == "*" and "set-cookie" not in s.headers
    assert len(list((demo.STATE["dir"] / "visitors").iterdir())) == before
    c.get("/api/info")
    mine = demo.STATE["dir"] / "visitors" / c.cookies[demo.COOKIE]
    assert mine.exists()
    assert c.post("/api/demo/reset", json={}).json()["reset"] and not mine.exists()


def test_old_visitors_are_tidied(demo_site):
    """A visitor's folder goes after IDLE_S without a request."""
    _, client = demo_site
    c = client()
    c.get("/api/info")
    mine = demo.STATE["dir"] / "visitors" / c.cookies[demo.COOKIE]
    assert demo.tidy(now=time.time() + demo.IDLE_S + 10) >= 1 and not mine.exists()


def test_outside_the_demo_nothing_changes(tmp_path):
    """The usual server has no demo addresses and keeps its own host check."""
    from fastapi.testclient import TestClient
    c = TestClient(server.app, base_url="http://127.0.0.1")
    assert c.get("/api/demo/status").status_code == 404 and c.get("/api/info").json()["demo"] is None
    assert TestClient(server.app, base_url="http://evil.example").get("/api/info").status_code == 400


def test_keep_minutes_from_the_environment(monkeypatch):
    """$HALLNOTES_DEMO_KEEP_MINUTES sets how long a visitor's work is kept (and what the page says); a typo is refused."""
    monkeypatch.setattr(demo, "IDLE_S", demo.IDLE_S)
    monkeypatch.delenv("HALLNOTES_DEMO_KEEP_MINUTES", raising=False)
    assert demo.keep_s() == 3600
    monkeypatch.setenv("HALLNOTES_DEMO_KEEP_MINUTES", "15")
    assert demo.keep_s() == 900 and demo.keep_s("0") == 60
    with pytest.raises(ValueError):
        demo.keep_s("fifteen")


def test_several_recordings(tmp_path, monkeypatch):
    """Several URLs: each recording keeps its file name (made safe), visitors get a link to each, listed in the order
    given, and each shares its own caches."""
    from fastapi.testclient import TestClient
    from hallnotes.synthetic import make
    monkeypatch.setitem(server.STATE, "root", server.STATE["root"])
    monkeypatch.setitem(server.STATE, "prefs", server.STATE["prefs"])
    for k, v in list(demo.STATE.items()):
        monkeypatch.setitem(demo.STATE, k, v)
    monkeypatch.setattr(demo, "_download", lambda url, dest: make(str(dest)))
    hosts, canonical = list(server.ALLOWED_HOSTS), list(pipeline.CANONICAL)
    urls = "https://example.org/z/Second%20one.wav https://example.org/a/first:one.wav https://example.org/b/Second%20one.wav"
    try:
        recs = server.start_demo(tmp_path / "demo", urls)
        names = ["Second one.wav", "first-one.wav", "Second one 2.wav"]
        assert [r.name for r in recs] == names and demo.file_names(["https://x.org/noext"]) == ["noext.wav"]
        for _ in range(900):
            if demo.STATE["ready"] or demo.STATE["error"]:
                break
            time.sleep(0.1)
        assert demo.STATE["ready"], demo.STATE["error"]
        c = TestClient(server.app, base_url="http://try.example.org")
        assert c.get("/api/files").json()["files"] == names
        assert c.get("/api/info").json()["demo"]["recordings"] == names
        assert c.get("/api/demo/status").json()["recordings"] == names
        mine = demo.STATE["dir"] / "visitors" / c.cookies[demo.COOKIE]
        assert [pipeline.canonical(str(mine / n)) for n in names] == [str(r) for r in recs]
    finally:
        server.ALLOWED_HOSTS[:] = hosts
        pipeline.CANONICAL[:] = canonical
        server.app.middleware_stack = None
