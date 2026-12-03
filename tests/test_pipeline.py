# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""End-to-end tests on a synthetic concert recording (room, entrance applause, melody, click, thump, end applause)."""
import json

import pytest

from hallnotes import pipeline, measure
from hallnotes.analysis import analyze
from hallnotes.recommend import recommend
from tests.synthetic import make


@pytest.fixture(scope="session")
def raw(tmp_path_factory):
    d = tmp_path_factory.mktemp("rec")
    pipeline._CACHE_DIR = d / "cache"   # keep test renders out of the user cache
    return make(str(d / "synthetic-RAW.wav"))


@pytest.fixture(scope="session")
def analysis(raw):
    return analyze(raw)


def test_structure(analysis):
    a = analysis
    assert 9.0 < a["music_start"] < 9.6
    assert 34.5 < a["music_end"] < 36.5
    assert a["entrance_applause"] and a["entrance_applause"][0][0] < 3.3 and a["entrance_applause"][0][1] > 6.5
    assert a["end_applause"] and 36.5 < a["end_applause"][0][0] < 37.5
    assert a["lowpass_hz"] is None
    assert a["digital_silence_s"] == 0


def test_noise_candidates(analysis):
    times = [(c["t0"], c["kind"], c["guess"]) for c in analysis["noise_candidates"]]
    assert any(abs(t - 15.0) < 0.1 for t, _, _ in times), times
    thump = [c for c in analysis["noise_candidates"] if abs(c["t0"] - 21.0) < 0.1]
    assert thump and "thump" in thump[0]["guess"]


def test_recommendations(analysis):
    recs, cfg = recommend(analysis)
    ids = {r["id"] for r in recs}
    assert {"trim_head", "noise_region", "denoise", "duck", "fade_out", "loudness"} <= ids
    assert cfg["trim"][0] == pytest.approx(analysis["music_start"] - 1.0, abs=0.02)
    assert cfg["duck"][2] == -18  # applause louder than the music
    assert cfg["widen_db"] == 0   # synthetic source is wide
    json.dumps(recs)  # serializable


def test_render_hits_target(raw, analysis):
    _, cfg = recommend(analysis)
    cfg.update(src=raw, repairs=[{"preset": "low_thud", "events": [[20.95, 21.12]]}])
    y, sr, rep = pipeline.render(cfg)
    assert rep["lufs"] == pytest.approx(-19.0, abs=0.2)
    assert rep["true_peak"] <= -1.2
    assert rep["offset"] == pytest.approx(cfg["trim"][0])


def test_thud_repair_low_band_only(raw):
    cfg = pipeline.normalize({"src": raw, "repairs": [{"preset": "low_thud", "events": [[20.95, 21.12]]}]})
    x, sr = pipeline.load(raw)
    r, _ = pipeline.stage_repair(cfg)
    o = measure.band_envelopes(x, sr, 20.55, 21.52)
    f = measure.band_envelopes(r, sr, 20.55, 21.52)
    i0, i1 = 20, 29
    assert max(f["40-150"][i0:i1]) < max(o["40-150"][i0:i1]) - 30          # thud removed
    assert abs(max(f["1000-2500"][i0:i1]) - max(o["1000-2500"][i0:i1])) < 0.5  # music above untouched


@pytest.mark.parametrize("span", [(14.0, 19.0), (38.0, 42.0)])   # mid-piece, and running into the tail
def test_excerpt_render_matches_full_render(raw, analysis, span):
    """Previews limit only the excerpt (+ padding); the samples must match the full render's same span."""
    import numpy as np
    _, cfg = recommend(analysis)
    cfg.update(src=raw)
    y, sr, rep = pipeline.render(cfg)
    a, b = span
    exc, sr2, erep = pipeline.render_excerpt(cfg, a, b)
    assert sr2 == sr and erep["offset"] == rep["offset"]
    i0 = int((a - rep["offset"]) * sr)
    ref = y[i0:i0 + len(exc)]
    assert len(ref) == len(exc)
    assert np.abs(ref - exc).max() < 10 ** (-100 / 20)


def test_project_save_load_and_legacy_import(tmp_path):
    from hallnotes import project
    src = tmp_path / "Concert" / "piece-RAW.wav"
    src.parent.mkdir()
    src.write_bytes(b"")
    assert project.load(src) is None
    (tmp_path / "Concert" / "piece-RAW.hallnotes.json").write_text(json.dumps({"reverb_wet_db": -17}))
    p = project.load(src)                          # 0.1 settings come back as an unsaved project
    assert p["imported_from"] == "piece-RAW.hallnotes.json" and p["settings"]["reverb_wet_db"] == -17
    pf = project.save(src, p)
    assert pf == tmp_path / "Concert" / "hallnotes" / "piece.hallnotes-project.json"
    q = project.load(src)
    assert q["format"] == "hallnotes-project" and q["recording"] == "../piece-RAW.wav" and "imported_from" not in q
    assert project.recording_from(pf)[0] == src.resolve()
    assert project.exports_dir(src) == tmp_path / "Concert" / "hallnotes" / "piece" / "exports"
    assert project.excerpt_dir(src, 12.5, 18.25).name == "excerpt-0012.50-0018.25"


def test_project_never_silently_overwritten(tmp_path):
    from hallnotes import project
    src = tmp_path / "piece-RAW.wav"
    src.write_bytes(b"")
    project.save(src, project.new(src, {"air_db": 1.5}))
    rev1 = json.loads(project.project_file(src).read_text())["revision"]
    with pytest.raises(project.Conflict):          # a window that opened before the project existed
        project.save(src, project.new(src, {"air_db": 0}), base=None)
    project.save(src, {"settings": {"air_db": 2}}, base=rev1)           # the version it opened: fine
    rev2 = json.loads(project.project_file(src).read_text())["revision"]
    assert rev2 != rev1
    with pytest.raises(project.Conflict) as c:     # a stale window (still on rev1)
        project.save(src, {"settings": {"air_db": 9}}, base=rev1)
    assert c.value.current_revision == rev2
    project.save(src, {"settings": {"air_db": 9}}, base=rev1, force=True)  # confirmed overwrite
    hist = sorted(project.history_dir(src).glob("*.hallnotes-project.json"))
    assert len(hist) == 2                          # both replaced versions were kept
    assert sorted(json.loads(h.read_text())["settings"]["air_db"] for h in hist) == [1.5, 2]


def test_exports_default_to_project_folder(raw):
    from pathlib import Path
    out_dir, stem = pipeline.output_paths({"src": raw})
    assert out_dir == Path(raw).parent / "hallnotes" / "synthetic" / "exports" and stem == "synthetic"


def test_server_project_flow(raw):
    """Previews are written to the recording's hallnotes folder and served from there (this also covers the
    old macOS temp-folder 404); the project saves and reopens; outputs stay out of the recordings list."""
    from pathlib import Path
    from fastapi.testclient import TestClient
    from hallnotes import server
    root = Path(raw).parent.resolve()
    server.STATE["root"] = root
    client = TestClient(server.app)
    name = Path(raw).name
    r = client.post("/api/preview", json={"path": name, "config": {}, "excerpt": [14.0, 17.0], "label": "A/../../x"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["label"] == "Ax" and j["file"] == "synthetic/variants/excerpt-0014.00-0017.00/Ax.wav"
    assert (root / "hallnotes" / j["original_file"]).is_file()
    for key in ("url", "original_url"):
        m = client.get(j[key])
        assert m.status_code == 200 and m.headers["content-type"] == "audio/wav" and len(m.content) > 1000
    again = client.post("/api/preview", json={"path": name, "config": {}, "excerpt": [14.0, 17.0], "label": "Ax"}).json()
    assert again["label"] == "A" and again["file"].endswith("/A.wav")   # Ax.wav exists: never replaced
    proj = {"settings": {"reverb_wet_db": -12}, "applied": ["reverb"],
            "excerpts": [{"excerpt": [14.0, 17.0], "items": [{"label": "Ax", "file": j["file"], "url": "x"}]}]}
    s = client.post("/api/project", json={"path": name, "project": proj})
    assert s.status_code == 200 and s.json()["saved"] == "hallnotes/synthetic.hallnotes-project.json"
    stale = client.post("/api/project", json={"path": name, "project": proj})          # base None, file exists
    assert stale.status_code == 409 and stale.json()["detail"]["current_modified"]
    ok = client.post("/api/project", json={"path": name, "project": proj, "base": s.json()["revision"]})
    assert ok.status_code == 200
    a = client.post("/api/analyze", json={"path": name}).json()
    assert a["project"]["settings"]["reverb_wet_db"] == -12 and a["project"]["applied"] == ["reverb"]
    item = a["project"]["excerpts"][0]["items"][0]
    assert item["missing"] is False and item["url"].startswith("/api/file?path=")
    fl = client.get("/api/files").json()
    assert all("hallnotes" not in f for f in fl["files"]) and fl["projects"] == [name]
    assert client.get("/api/file", params={"path": name}).status_code == 404   # only hallnotes-folder files
