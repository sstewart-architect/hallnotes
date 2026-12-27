# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""End-to-end tests on a synthetic concert recording (room, entrance applause, melody, click, thump, end applause)."""
import io
import json
from pathlib import Path
import os

import numpy as np
import soundfile as sf
import pytest

from hallnotes import pipeline, measure
from hallnotes.analysis import analyze
from hallnotes.recommend import recommend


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
    recs, cfg = recommend(analysis, {"auto_timing": True})
    ids = {r["id"] for r in recs}
    assert {"music", "noise_region", "denoise", "duck", "fade_out", "loudness"} <= ids and "trim_head" not in ids
    # the head cut follows the music start: 1 s of room is kept before it
    assert pipeline.normalize(cfg)["trim"][0] == pytest.approx(analysis["music_start"] - 1.0, abs=0.02)
    assert cfg["duck"][2] == -18  # applause louder than the music
    assert cfg["widen_db"] == 0   # synthetic source is wide
    json.dumps(recs)  # serializable


def test_new_project_covers_whole_file_by_default(analysis):
    """Detected music start/end can be wrong, so by default a new project keeps the whole file: no head cut,
    duck or fade-out, loudness over everything. The detected times are offered, not applied."""
    recs, cfg = recommend(analysis)
    assert cfg["duck"] is None and cfg["fade_out"] is None and pipeline.normalize(cfg)["trim"] is None
    assert cfg["music"] == [0.0, round(analysis["duration"], 2)] and cfg["pre_roll"] == 1.0
    by = {r["id"]: r for r in recs}
    for rid in ("music", "duck", "fade_out"):
        assert by[rid]["level"] == "option" and by[rid]["setting"], rid
    assert by["music"]["value"] == [round(analysis["music_start"], 2), round(analysis["music_end"], 2)]


def test_render_hits_target(raw, analysis):
    _, cfg = recommend(analysis, {"auto_timing": True})
    cfg.update(src=raw, repairs=[{"preset": "low_thud", "events": [[20.95, 21.12]]}])
    y, sr, rep = pipeline.render(cfg)
    assert rep["lufs"] == pytest.approx(-19.0, abs=0.2)
    assert rep["true_peak"] <= -1.2
    assert rep["offset"] == pytest.approx(pipeline.normalize(cfg)["trim"][0])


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


def test_start_fresh_archives_and_keeps(tmp_path, monkeypatch):
    from hallnotes import project
    monkeypatch.setattr(project, "HISTORY_KEEP", 2)
    src = tmp_path / "piece-RAW.wav"
    src.write_bytes(b"")
    assert project.archive(src) is None                    # nothing to set aside
    project.save(src, project.new(src, {"air_db": 1.5}))
    dest = project.archive(src)
    assert dest.name.startswith("archived-") and not project.project_file(src).exists()
    assert json.loads(dest.read_text())["settings"]["air_db"] == 1.5
    project.save(src, project.new(src, {"air_db": 0}))     # the fresh project
    for i in range(5):                                     # many saves: ordinary history is pruned to 2 ...
        rev = json.loads(project.project_file(src).read_text())["revision"]
        project.save(src, {"settings": {"air_db": i}}, base=rev)
    names = [f.name for f in project.history_dir(src).glob("*.json")]
    assert dest.name in names                              # ... but the archived project is kept
    assert len([n for n in names if not n.startswith("archived-")]) == 2
    ex = project.excerpt_dir(src, 1.0, 4.0)                # start fresh deletes the variants, keeps exports
    ex.mkdir(parents=True); (ex / "O.wav").write_bytes(b""); (ex / "A.wav").write_bytes(b"")
    out = project.exports_dir(src); out.mkdir(parents=True); (out / "piece_320k.mp3").write_bytes(b"x")
    assert project.remove_variants(src) == 2
    assert not (project.work_dir(src) / "variants").exists() and (out / "piece_320k.mp3").exists()
    assert project.remove_variants(src) == 0


def test_exports_default_to_project_folder(raw):
    from pathlib import Path
    out_dir, stem = pipeline.output_paths({"src": raw})
    assert out_dir == Path(raw).parent / "hallnotes" / "synthetic" / "exports" and stem == "synthetic"


def test_server_project_flow(raw):
    """Previews are written to the recording's hallnotes folder and served from there (this also covers the
    old macOS temp-folder 404); the project saves and reopens; outputs stay out of the recordings list."""
    from pathlib import Path
    import soundfile as sf
    from fastapi.testclient import TestClient
    from hallnotes import server
    root = Path(raw).parent.resolve()
    server.STATE["root"] = root
    client = TestClient(server.app, base_url="http://127.0.0.1")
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
    # a selection dragged from just left of the waveform starts at 0, and its original isn't empty
    neg = client.post("/api/preview", json={"path": name, "config": {}, "excerpt": [-0.03, 3.0], "label": "A"})
    if neg.status_code == 200:   # 400 only if 0-3 s falls in the cut head of this synthetic piece
        assert neg.json()["excerpt"] == [0.0, 3.0]
        o = sf.info(str(root / "hallnotes" / neg.json()["original_file"]))
        assert abs(o.duration - 3.0) < 0.01
    else:
        assert neg.status_code == 400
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
    clip = dict(path=name, a=12.0, b=14.0)
    full = client.get("/api/clip", params=clip)
    part = client.get("/api/clip", params=clip, headers={"Range": "bytes=100-199"})
    assert full.headers["accept-ranges"] == "bytes" and part.status_code == 206
    assert part.content == full.content[100:200] and part.headers["content-range"] == f"bytes 100-199/{len(full.content)}"
    reps = json.dumps([{"preset": "burst", "events": [[14.95, 15.1]]}])
    before = client.get("/api/clip", params=dict(path=name, a=13.5, b=16.5))
    after = client.get("/api/repair-clip", params=dict(path=name, a=13.5, b=16.5, repairs=reps))
    assert after.status_code == 200 and len(after.content) == len(before.content) and after.content != before.content
    far = client.get("/api/repair-clip", params=dict(path=name, a=30.0, b=33.0, repairs=reps))
    assert far.content == client.get("/api/clip", params=dict(path=name, a=30.0, b=33.0)).content   # nothing to repair there
    pk = client.get("/api/peaks", params={"path": name, "a": 9.0, "b": 10.0, "n": 1000}).json()
    assert pk["t0"] == 9.0 and len(pk["min"]) == len(pk["max"]) >= 1000 and pk["dt"] <= 0.0011
    fresh = client.post("/api/project/start-fresh", json={"path": name}).json()
    assert fresh["archived"].startswith("hallnotes/synthetic/history/archived-") and "variants_removed" in fresh
    assert client.post("/api/analyze", json={"path": name}).json()["project"] is None


@pytest.mark.parametrize("relative", ["Concert/piece.wav", "Concert/Evening set/piece.wav"])
def test_files_returns_nested_recording_paths_with_forward_slashes(raw, tmp_path, monkeypatch, relative):
    """The recordings API uses URL-style paths for nested recordings on every platform."""
    import shutil
    from fastapi.testclient import TestClient
    from hallnotes import project, server

    nested = tmp_path.joinpath(*relative.split("/"))
    nested.parent.mkdir(parents=True)
    shutil.copyfile(raw, nested)
    project.save(nested, {})
    monkeypatch.setitem(server.STATE, "root", tmp_path)

    response = TestClient(server.app, base_url="http://127.0.0.1").get("/api/files")

    assert response.status_code == 200
    assert response.json()["files"] == [relative]
    assert response.json()["projects"] == [relative]


def test_open_repairs_excerpt_before_zero(raw):
    """Projects saved before selections were clamped can hold an excerpt starting just before 0 with an empty
    original: opening the project clamps it and writes the original again."""
    from pathlib import Path
    import numpy as np
    import soundfile as sf
    from fastapi.testclient import TestClient
    from hallnotes import project, server
    root = Path(raw).parent.resolve()
    server.STATE["root"] = root
    client = TestClient(server.app, base_url="http://127.0.0.1")
    name = Path(raw).name
    r = client.post("/api/preview", json={"path": name, "config": {}, "excerpt": [0.0, 3.0], "label": "A"})
    if r.status_code != 200:
        pytest.skip("0-3 s is in the cut head of this synthetic piece")
    j = r.json()
    of = root / "hallnotes" / j["original_file"]
    sf.write(of, np.zeros((0, 2)), sf.info(str(of)).samplerate, subtype="PCM_24")   # the old empty original
    proj = {"settings": {}, "selection": [-0.03, 3.0], "excerpts": [{"excerpt": [-0.03, 3.0], "items": [
        {"label": "O", "file": j["original_file"], "original": True}, {"label": "A", "file": j["file"]}]}]}
    base = (project.load(raw) or {}).get("revision")
    assert client.post("/api/project", json={"path": name, "project": proj, "base": base, "force": True}).status_code == 200
    ex = client.post("/api/analyze", json={"path": name}).json()["project"]["excerpts"][0]
    assert ex["excerpt"] == [0.0, 3.0]
    assert abs(sf.info(str(of)).duration - 3.0) < 0.01


def test_same_name_different_extension_get_separate_projects(tmp_path):
    from hallnotes import project
    """piece-RAW.wav and piece-RAW.mp3 in one folder each get their own project; a project already saved under
    the plain name stays with the recording it names."""
    d = tmp_path / "Concert"
    d.mkdir()
    wav, mp3 = d / "piece-RAW.wav", d / "piece-RAW.mp3"
    wav.write_bytes(b""); mp3.write_bytes(b"")
    assert project.project_file(wav).name == "piece.wav.hallnotes-project.json"
    assert project.work_dir(mp3).name == "piece.mp3"
    project.save(wav, project.new(wav, {"x": 1}))
    assert project.load(mp3) is None and project.load(wav)["settings"] == {"x": 1}
    # an older project under the plain name belongs to the mp3: the wav keeps its own, the mp3 keeps the old one
    project.save(mp3, project.new(mp3, {"y": 2}))
    plain = project.folder(mp3) / "piece.hallnotes-project.json"
    os.replace(project.project_file(mp3), plain)
    assert project.project_file(mp3) == plain and project.load(mp3)["settings"] == {"y": 2}
    assert project.load(wav)["settings"] == {"x": 1}
    # alone in its folder, a recording uses the plain name; once saved with the extension, it keeps it
    mp3.unlink(); plain.unlink()
    assert project.project_file(wav).name == "piece.wav.hallnotes-project.json"
    solo = tmp_path / "Solo" / "other-RAW.wav"
    solo.parent.mkdir(); solo.write_bytes(b"")
    assert project.project_file(solo).name == "other.hallnotes-project.json"


def test_preview_partly_in_trimmed_head_matches_original(raw):
    """A selection that starts in the trimmed head renders only the part in the master, and the original
    covers the same span, so they line up when switching."""
    from pathlib import Path
    import soundfile as sf
    from fastapi.testclient import TestClient
    from hallnotes import server
    root = Path(raw).parent.resolve()
    server.STATE["root"] = root
    client = TestClient(server.app, base_url="http://127.0.0.1")
    r = client.post("/api/preview", json={"path": Path(raw).name, "config": {"trim": [5.0, None]},
                                          "excerpt": [3.0, 8.0], "label": "A"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["excerpt"] == [5.0, 8.0]
    o = sf.info(str(root / "hallnotes" / j["original_file"]))
    v = sf.info(str(root / "hallnotes" / j["file"]))
    assert abs(o.duration - 3.0) < 0.01 and abs(v.duration - o.duration) < 0.01


def test_export_only_chosen_formats(raw, tmp_path):
    """Exports write only the files ticked; the CD WAV and MP3 can be made without keeping the master."""
    cfg = {"src": raw, "out_dir": str(tmp_path), "target_lufs": -19.0}
    rep = pipeline.master_and_export(cfg, ["cd"])
    names = sorted(p.name for p in tmp_path.iterdir())
    assert [Path(f).name for f in rep["files"]] == names == ["synthetic_CD_16bit_44k.wav"]


def test_cd_and_mp3_stay_under_the_ceiling(raw, tmp_path):
    """Converting to 44.1 kHz, 16 bits and MP3 moves the peaks: the CD WAV and MP3 are limited again and checked, at a
    loud target too. Every file written is measured in the report; the master is written as rendered."""
    cfg = {"src": raw, "out_dir": str(tmp_path), "target_lufs": -14.0, "ceiling_db": -1.3}
    rep = pipeline.master_and_export(cfg)
    checks = {c["file"]: c for c in rep["checks"]}
    assert sorted(checks) == sorted(Path(f).name for f in rep["files"])
    for name in ("synthetic_CD_16bit_44k.wav", "synthetic_320k.mp3"):
        assert checks[name]["true_peak"] <= -1.3 and not checks[name]["over"], checks[name]
    y, sr, _ = pipeline.render(cfg)
    m, _ = sf.read(tmp_path / "synthetic_master_24bit_48k.wav", dtype="float64", always_2d=True)
    assert np.abs(m - y).max() < 2 ** -23        # the master is the render, rounded to 24 bits


def test_mono_and_more_than_two_channels_are_named(raw, tmp_path):
    """A recording with more than two channels gets a warning (only the first two are used), a mono one a note."""
    x, sr = sf.read(raw, always_2d=True)
    for n, rid, level in ((4, "channels", "warn"), (1, "mono", "info")):
        f = tmp_path / f"ch{n}.wav"
        sf.write(f, np.repeat(x[:, :1], n, axis=1), sr)
        a = analyze(str(f))
        recs, _ = recommend(a)
        got = [r for r in recs if r["id"] in ("channels", "mono")]
        assert [(r["id"], r["level"]) for r in got] == [(rid, level)], got
    recs, _ = recommend(analyze(raw))
    assert not [r for r in recs if r["id"] in ("channels", "mono")]


def test_pre_roll_sets_the_head_cut_from_the_music_start():
    """With pre_roll the master starts that long before the music; without it (older settings, the approved
    masters' configs) an explicit trim is used unchanged."""
    n = pipeline.normalize
    assert n({"music": [9.5, 30], "pre_roll": 1.0})["trim"] == [8.5, None]
    assert n({"music": [0.6, 30], "pre_roll": 1.0})["trim"] is None          # nothing before the music to cut
    assert n({"music": [9.5, 30], "pre_roll": 1.0, "trim": [2, 20]})["trim"] == [8.5, None]
    assert n({"music": [9.5, 30], "trim": [2, 20]})["trim"] == [2, 20]


def test_aggressive_repair_goes_further(raw):
    """The aggressive option removes more of a noise than its preset alone, over a wider region."""
    import numpy as np
    from hallnotes.dsp.repair import apply_repair
    x, sr = pipeline.load(raw)
    e = {"preset": "burst", "events": [[14.95, 15.1]]}
    gentle, strong = apply_repair(x, sr, e), apply_repair(x, sr, dict(e, aggressive=True))
    seg = slice(int(14.9 * sr), int(15.2 * sr))
    rms = lambda y: float(np.sqrt(np.mean(y[seg] ** 2)))
    assert rms(strong) < rms(gentle) <= rms(x)
    far = slice(0, int(14.0 * sr))
    assert np.allclose(strong[far], x[far])   # nothing changes away from the event


def test_cough_preset_follows_the_tail():
    """A cough whose tail runs past the marked end, with a bright sound just after it: the cough preset
    repairs through the tail and fills from the quieter side, so the tail doesn't stay or get copied in."""
    import numpy as np
    from hallnotes.dsp.repair import apply_repair, _tail_end
    sr = 48000
    rng = np.random.default_rng(3)
    t = np.arange(int(4 * sr)) / sr
    x = 0.002 * rng.standard_normal(len(t))                                # room
    k = (t >= 2.0) & (t < 2.5)
    x[k] += 0.2 * rng.standard_normal(k.sum()) * np.exp(-(t[k] - 2.0) / 0.08)   # cough, decaying tail
    k = t >= 2.75
    x[k] += 0.01 * np.sin(2 * np.pi * 3000 * t[k])                         # bright sound after it
    x = np.stack([x, x], 1)
    assert 2.25 < _tail_end(x, sr, 1.98, 2.15, 0.5) < 2.5                   # the tail reaches past 2.15
    y = apply_repair(x, sr, {"preset": "cough_fill", "events": [[1.98, 2.15]]})
    lvl = lambda z, a, b: 20 * np.log10(np.sqrt(np.mean(z[int(a * sr):int(b * sr), 0] ** 2)))
    room = lvl(x, 1.0, 1.9)
    assert lvl(y, 2.0, 2.4) < room + 3          # cough and tail gone, filled at room level
    assert np.allclose(y[: int(1.5 * sr)], x[: int(1.5 * sr)])


def test_frame_times_do_not_drift():
    """Feature frames sit on the 10 ms grid, centred: a click late in a long file is found at its time.
    (Each 30 s chunk used to drop 4 frames, so times drifted early: 0.19 s by 2:05.)"""
    import numpy as np
    from hallnotes.analysis import frame_features, level_db, HOP_S
    sr = 48000
    x = np.zeros((int(200.37 * sr), 2))
    for t in (0.5, 31.23, 125.93, 199.0):
        x[int(t * sr):int(t * sr) + 48] = 0.5
    F = frame_features(x, sr)
    assert len(F["hi"]) == len(level_db(x, sr))
    for t in (0.5, 31.23, 125.93, 199.0):
        k = int(round(t / HOP_S))
        assert abs(np.argmax(F["hi"][k - 30:k + 30]) + k - 30 - k) <= 1


def test_click_preset_removes_short_spikes():
    """Clicks a few ms long over a held note: the click preset brings them down to the note, and leaves the
    note alone away from them."""
    import numpy as np
    from hallnotes.dsp.repair import apply_repair
    sr = 48000
    rng = np.random.default_rng(5)
    t = np.arange(3 * sr) / sr
    x = 0.1 * np.sin(2 * np.pi * 440 * t) + 0.002 * rng.standard_normal(len(t))
    for c in (1.50, 1.53, 1.56):
        i = int(c * sr)
        x[i:i + 96] += 0.3 * rng.standard_normal(96)
    x = np.stack([x, x], 1)
    from scipy.signal import butter, sosfiltfilt
    y = apply_repair(x, sr, {"preset": "click", "events": [[1.45, 1.62]]})
    hi = lambda z: sosfiltfilt(butter(4, 3000, "high", fs=sr, output="sos"), z[:, 0])   # above the note
    db = lambda z, a, b: 10 * np.log10(np.mean(hi(z)[int(a * sr):int(b * sr)] ** 2))
    room = db(x, 1.0, 1.4)
    assert db(x, 1.49, 1.58) > room + 25
    assert db(y, 1.49, 1.58) < room + 4     # the 43 ms window (the old preset) left +6 dB here
    assert np.allclose(y[: int(1.3 * sr)], x[: int(1.3 * sr)])


def test_quiet_tonal_opening_is_music(tmp_path):
    """A soft opening that is barely above the room, then a loud tutti 20 s later: the music starts with
    the soft notes, not at the first loud passage."""
    import numpy as np
    import soundfile as sf
    from hallnotes.analysis import analyze
    sr = 48000
    rng = np.random.default_rng(1)
    t = np.arange(int(40 * sr)) / sr
    room = rng.normal(0, 10 ** (-62 / 20), (len(t), 2))
    soft = sum(np.sin(2 * np.pi * f * t) / k for k, f in enumerate((220, 440, 660), 1)) * 10 ** (-40 / 20)
    loud = sum(np.sin(2 * np.pi * f * t) / k for k, f in enumerate((196, 392, 588, 784), 1)) * 10 ** (-12 / 20)
    y = room.copy()
    y[:, 0] += np.where(t >= 2.0, soft, 0) + np.where(t >= 20.0, loud, 0)
    y[:, 1] += np.where(t >= 2.0, soft * 0.9, 0) + np.where(t >= 20.0, loud * 0.9, 0)
    p = tmp_path / "soft-RAW.wav"
    sf.write(p, y, sr, subtype="PCM_24")
    a = analyze(str(p))
    assert 1.5 < a["music_start"] < 2.6, a["music_start"]
    assert a["applause"] == []


def test_ffmpeg_lookup(monkeypatch, tmp_path):
    """ffmpeg comes from $HALLNOTES_FFMPEG, then the copy inside the Mac app, then PATH."""
    import sys
    from hallnotes import measure
    measure.ffmpeg.cache_clear()
    monkeypatch.delenv("HALLNOTES_FFMPEG", raising=False)
    assert measure.ffmpeg() == "ffmpeg"
    (tmp_path / "ffmpeg").write_text("")
    measure.ffmpeg.cache_clear()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert measure.ffmpeg() == str(tmp_path / "ffmpeg")
    measure.ffmpeg.cache_clear()
    monkeypatch.setenv("HALLNOTES_FFMPEG", "/opt/x/ffmpeg")
    assert measure.ffmpeg() == "/opt/x/ffmpeg"
    measure.ffmpeg.cache_clear()


def test_server_refuses_other_host_names():
    """DNS rebinding: a page that points its own domain at 127.0.0.1 sends its own host name and is refused."""
    from fastapi.testclient import TestClient
    from hallnotes import server
    for host in ("127.0.0.1", "localhost"):
        assert TestClient(server.app, base_url=f"http://{host}:8765").get("/api/files").status_code == 200
    bad = TestClient(server.app, base_url="http://evil.example:8765").get("/api/files")
    assert bad.status_code == 400


def test_sound_presets_shape_the_recommendations(analysis):
    """Each sound preset is valid, and its 'off' values come out as off (with a note, not a suggestion)."""
    from hallnotes.preferences import SOUND_PRESETS, check_prefs, DEFAULT_PREFS
    from hallnotes.recommend import PRESET_SETTINGS, preset_settings
    for p in SOUND_PRESETS.values():
        check_prefs(p["prefs"])
        assert set(p["prefs"]) == set(SOUND_PRESETS["concert_hall"]["prefs"])   # switching never leaves a value behind
    nat = preset_settings(analysis, DEFAULT_PREFS, SOUND_PRESETS["natural"]["prefs"])
    assert set(nat) == set(PRESET_SETTINGS)
    assert nat["reverb_wet_db"] is None and nat["air_db"] == 0 and nat["widen_db"] == 0 and nat["ride"] is None
    assert nat["denoise"] in ("light", None)
    recs, _ = recommend(dict(analysis), dict(DEFAULT_PREFS, **SOUND_PRESETS["natural"]["prefs"]))
    by = {r["id"]: r for r in recs}
    assert by["reverb"]["level"] == "info" and by["air"]["level"] == "info"
    st = preset_settings(analysis, DEFAULT_PREFS, SOUND_PRESETS["streaming"]["prefs"])
    assert st["target_lufs"] == -14.0 and st["ride"] == {"thr_db": -26.0, "ratio": 1.8}
    hall = preset_settings(analysis, DEFAULT_PREFS, SOUND_PRESETS["concert_hall"]["prefs"])
    _, default_cfg = recommend(dict(analysis), DEFAULT_PREFS)
    assert all(hall[k] == default_cfg[k] for k in PRESET_SETTINGS)   # Concert hall is the defaults


def test_server_prefs_and_sound_preset(raw, own_prefs_file):
    """Preferences save only what differs from the defaults, refuse bad values, and steer the recommendations."""
    from pathlib import Path
    from fastapi.testclient import TestClient
    from hallnotes import server
    server.STATE["root"] = Path(raw).parent.resolve()
    client = TestClient(server.app, base_url="http://127.0.0.1")
    name = Path(raw).name
    j = client.get("/api/prefs").json()
    assert j["prefs"]["target_lufs"] == -19.0 and set(j["presets"]) == {"defaults", "concert_hall", "intimate", "natural", "streaming"}
    assert client.put("/api/prefs", json={"values": {"target_lufs": -99}}).status_code == 400
    assert client.put("/api/prefs", json={"values": {"made_up": 1}}).status_code == 400
    assert client.put("/api/prefs", json={"values": {"ride": {"thr_db": -26}}}).status_code == 400
    assert not own_prefs_file.exists()                                  # nothing written on a refusal
    r = client.put("/api/prefs", json={"values": {"reverb_wet_db": -17, "target_lufs": -19.0}})
    assert r.status_code == 200 and r.json()["prefs"]["reverb_wet_db"] == -17
    assert json.loads(own_prefs_file.read_text()) == {"reverb_wet_db": -17.0}   # only the difference
    recs = client.post("/api/recommend", json={"path": name}).json()["recommendations"]
    assert next(x for x in recs if x["id"] == "reverb")["value"] == -17
    s = client.post("/api/sound-preset", json={"path": name, "preset": "natural"}).json()["settings"]
    assert s["reverb_wet_db"] is None and s["air_db"] == 0
    assert client.post("/api/sound-preset", json={"path": name, "preset": "nope"}).status_code == 400


def test_legacy_compression_pref_is_ignored_when_loading_and_saving(raw, own_prefs_file):
    """A preferences file that still has `compression` loads and saves from the Defaults dialog without an error."""
    from pathlib import Path
    from fastapi.testclient import TestClient
    from hallnotes import server
    own_prefs_file.write_text(json.dumps({"compression": True, "reverb_wet_db": -17}))
    server.STATE["root"] = Path(raw).parent.resolve()
    client = TestClient(server.app, base_url="http://127.0.0.1")
    loaded = client.get("/api/prefs").json()["prefs"]
    assert "compression" not in loaded and loaded["reverb_wet_db"] == -17
    r = client.put("/api/prefs", json={"values": dict(loaded, air_db=1.0)})
    assert r.status_code == 200 and r.json()["prefs"]["air_db"] == 1.0
    assert json.loads(own_prefs_file.read_text()) == {"reverb_wet_db": -17.0, "air_db": 1.0}


def test_profile_saved_with_a_removed_pref_still_works(raw, own_prefs_file):
    """Profiles hold every preference, so those from 0.5.0 and earlier have `compression`: they load and save again."""
    from pathlib import Path
    from fastapi.testclient import TestClient
    from hallnotes import server
    from hallnotes.preferences import DEFAULT_PREFS
    old = dict(DEFAULT_PREFS, compression=False, reverb_wet_db=-15)
    own_prefs_file.with_name("preference-sets.json").write_text(json.dumps({"Old": old}))
    server.STATE["root"] = Path(raw).parent.resolve()
    client = TestClient(server.app, base_url="http://127.0.0.1")
    values = client.get("/api/prefs").json()["presets"]["u:Old"]["prefs"]
    assert "compression" not in values and values["reverb_wet_db"] == -15
    assert client.put("/api/prefs", json={"values": values}).status_code == 200


def test_named_preference_sets(raw, own_prefs_file):
    """Save as set: needs a name, can't take a built-in's name, holds every preference, applies to a piece, deletes."""
    from pathlib import Path
    from fastapi.testclient import TestClient
    from hallnotes import server
    server.STATE["root"] = Path(raw).parent.resolve()
    client = TestClient(server.app, base_url="http://127.0.0.1")
    vals = dict(client.get("/api/prefs").json()["prefs"], reverb_wet_db=-15, air_db=2.0)
    assert client.post("/api/pref-sets", json={"name": "   ", "values": vals}).status_code == 400
    assert client.post("/api/pref-sets", json={"name": "intimate", "values": vals}).status_code == 400
    r = client.post("/api/pref-sets", json={"name": "  Small  church ", "values": vals})
    assert r.status_code == 200 and r.json()["id"] == "u:Small church"
    sets = client.get("/api/prefs").json()["presets"]
    assert sets["u:Small church"]["prefs"]["reverb_wet_db"] == -15 and not sets["u:Small church"]["builtin"]
    assert list(sets)[:5] == ["defaults", "concert_hall", "intimate", "natural", "streaming"]   # My defaults, built-ins
    assert client.post("/api/pref-sets", json={"name": "my  Defaults", "values": vals}).status_code == 400   # reserved
    assert own_prefs_file.with_name("preference-sets.json").is_file() and not own_prefs_file.exists()
    s = client.post("/api/sound-preset", json={"path": Path(raw).name, "preset": "u:Small church"}).json()["settings"]
    assert s["reverb_wet_db"] == -15 and s["air_db"] == 2.0
    assert client.post("/api/pref-sets/delete", json={"path": "Small church"}).status_code == 200
    assert "u:Small church" not in client.get("/api/prefs").json()["presets"]
    # My defaults follows Save as my defaults, and a new piece's suggestions are exactly that set's values
    r = client.put("/api/prefs", json={"values": {"air_db": 0.5, "reverb_wet_db": -17}}).json()
    assert r["presets"]["defaults"]["prefs"]["air_db"] == 0.5
    d = client.post("/api/sound-preset", json={"path": Path(raw).name, "preset": "defaults"}).json()["settings"]
    sug = client.post("/api/recommend", json={"path": Path(raw).name}).json()["suggested"]
    assert d["air_db"] == 0.5 and d["reverb_wet_db"] == -17 and all(sug.get(k) == v for k, v in d.items())


def test_recording_streams_with_range_requests(raw):
    """Double-click playback streams the recording itself: range requests (206) let the browser start anywhere."""
    from pathlib import Path
    from fastapi.testclient import TestClient
    from hallnotes import server
    server.STATE["root"] = Path(raw).parent.resolve()
    client = TestClient(server.app, base_url="http://127.0.0.1")
    name = Path(raw).name
    r = client.get(f"/api/recording?path={name}", headers={"Range": "bytes=1000-1999"})
    assert r.status_code == 206 and len(r.content) == 1000 and r.headers["content-type"] == "audio/wav"
    assert client.get("/api/recording?path=../../etc/passwd").status_code in (400, 403, 404)


def test_remove_variants_only_touches_this_recordings_variants(raw):
    """Remove variants: deletes the named variant files, drops excerpt folders left empty, ignores anything outside."""
    from pathlib import Path
    from fastapi.testclient import TestClient
    from hallnotes import project, server
    server.STATE["root"] = Path(raw).parent.resolve()
    client = TestClient(server.app, base_url="http://127.0.0.1")
    d1, d2 = project.excerpt_dir(raw, 1.0, 2.0), project.excerpt_dir(raw, 3.0, 4.0)
    for d in (d1, d2):
        d.mkdir(parents=True, exist_ok=True)
        for name in ("O.wav", "A.wav", "B.wav"):
            (d / name).write_bytes(b"RIFF")
    outside = Path(raw).parent / "keep.wav"
    outside.write_bytes(b"RIFF")
    rel = lambda p: project.rel(raw, p)
    files = [rel(d1 / "B.wav"), rel(d2 / "O.wav"), rel(d2 / "A.wav"), rel(d2 / "B.wav"), "../keep.wav", "../" + Path(raw).name]
    r = client.post("/api/variants/delete", json={"path": Path(raw).name, "files": files})
    assert r.status_code == 200 and r.json()["removed"] == 4
    assert (d1 / "A.wav").is_file() and not (d1 / "B.wav").exists() and not d2.exists()
    assert outside.is_file() and Path(raw).is_file()


def test_require_ffmpeg_gives_install_instructions(monkeypatch):
    from hallnotes import measure
    measure.ffmpeg.cache_clear()
    monkeypatch.delenv("HALLNOTES_FFMPEG", raising=False)
    monkeypatch.setattr(measure.shutil, "which", lambda _name: None)
    with pytest.raises(RuntimeError, match="brew install ffmpeg"):
        measure.require_ffmpeg()
    measure.ffmpeg.cache_clear()
    monkeypatch.setenv("HALLNOTES_FFMPEG", "/nope/ffmpeg")   # a wrong setting is named, not the PATH
    with pytest.raises(RuntimeError, match="HALLNOTES_FFMPEG is set to /nope/ffmpeg"):
        measure.require_ffmpeg()
    measure.ffmpeg.cache_clear()


def test_compare_profiles_round_trip(tmp_path):
    """compare_profiles saved in a project is preserved on reload."""
    from hallnotes import project
    src = tmp_path / "piece-RAW.wav"
    src.write_bytes(b"")
    proj = project.new(src)
    proj["compare_profiles"] = ["custom", "defaults", "warm"]
    project.save(src, proj)
    loaded = project.load(src)
    assert loaded["compare_profiles"] == ["custom", "defaults", "warm"]


def test_hidden_steps_are_remembered(own_prefs_file):
    """Kept in a file, not the browser: the Mac app's port changes at each launch. A damaged file isn't fatal."""
    from fastapi.testclient import TestClient
    from hallnotes import server
    client = TestClient(server.app, base_url="http://127.0.0.1")
    ui = lambda: client.get("/api/info").json()["ui"]
    assert ui() == {"hide_steps": False, "hide_spectrogram": False, "stereo_wave": False}
    both = {"hide_steps": True, "hide_spectrogram": True, "stereo_wave": True}
    assert client.put("/api/ui", json=both).json() == both
    assert ui() == both
    assert client.put("/api/ui", json={"hide_steps": True}).json() == {"hide_steps": True, "hide_spectrogram": False,
                                                                      "stereo_wave": False}
    assert not own_prefs_file.exists()                                  # the preferences aren't touched
    own_prefs_file.with_name("interface.json").write_text("[broken")
    assert ui() == {"hide_steps": False, "hide_spectrogram": False, "stereo_wave": False}


def test_guide_is_served_with_its_pictures():
    import re
    from fastapi.testclient import TestClient
    from hallnotes import server
    client = TestClient(server.app, base_url="http://127.0.0.1")
    page = client.get("/guide.html").text
    pictures = re.findall(r'<img [^>]*src="([^"]+)"', page)
    assert pictures and all(client.get("/" + p).status_code == 200 for p in pictures)
    ids = set(re.findall(r'id="([^"]+)"', page))
    assert set(re.findall(r'href="#([^"]+)"', page)) <= ids


def test_page_files_are_never_stale():
    """Every script the page loads is served, and the browser checks for a newer one each time."""
    import re
    from fastapi.testclient import TestClient
    from hallnotes import server
    client = TestClient(server.app, base_url="http://127.0.0.1")
    scripts = re.findall(r'<script src="([^"]+)"', client.get("/").text)
    assert scripts[-1] == "app.js"                      # it starts the page, so it comes last
    for f in ["", *scripts]:
        r = client.get("/" + f)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
        again = client.get("/" + f, headers={"If-None-Match": r.headers["etag"]})
        assert again.status_code == 304 and again.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("sr", [48000, 96000, 176400, 192000])
@pytest.mark.parametrize("preset", ["light", "stronger"])
def test_room_reduction_at_every_sample_rate(sr, preset):
    """Valid audio at high sample rates too (issue 26), with the room turned down and a loud note left alone."""
    from hallnotes.dsp.denoise import PRESETS, dehiss_mb
    t = np.arange(4 * sr) / sr
    x = np.random.default_rng(0).standard_normal(len(t)) * 1e-3
    note = t >= 2
    x[note] += 0.3 * np.sin(2 * np.pi * 440 * t[note])
    y = dehiss_mb(x, sr, x[:sr], **PRESETS[preset])
    assert np.isfinite(y).all() and len(y) == len(x)
    db = lambda s: 20 * np.log10(np.sqrt((s ** 2).mean()))
    room, loud = slice(sr // 2, int(1.5 * sr)), slice(int(2.5 * sr), int(3.5 * sr))
    assert db(y[room]) < db(x[room]) - 3
    assert abs(db(y[loud]) - db(x[loud])) < 0.1


@pytest.mark.parametrize("preset", ["light", "stronger"])
def test_room_reduction_with_digital_silence(preset):
    """Samples that are exactly 0 gave invalid audio. Silence added by an editor must not count as the room either."""
    from hallnotes.dsp.denoise import PRESETS, dehiss_mb
    sr, kw = 48000, PRESETS[preset]
    room = np.random.default_rng(0).standard_normal(6 * sr) * 1e-3
    silence = np.zeros(sr)
    plain = dehiss_mb(room, sr, None, noise_pctl=3, **kw)
    for x, part in ((np.r_[silence, room], slice(sr, None)), (np.r_[room, silence], slice(0, 6 * sr))):
        y = dehiss_mb(x, sr, None, noise_pctl=3, **kw)
        assert np.isfinite(y).all()
        mid = slice(2 * sr, 4 * sr)   # reduced as much as without the silence
        assert abs(20 * np.log10(y[part][mid].std() / plain[mid].std())) < 0.5
    assert not dehiss_mb(np.zeros(2 * sr), sr, None, noise_pctl=3, **kw).any()           # a silent channel
    assert np.allclose(dehiss_mb(room, sr, silence, **kw), room, atol=1e-9)              # a silent room sample: no change


def _noise_at(x, sr, a, b):
    """The recording with 30 dB of extra noise from a to b, and that stretch as a slice."""
    k = slice(int(a * sr), int(b * sr))
    z = x.copy()
    z[k] += np.random.default_rng(5).standard_normal(z[k].shape) * 0.05
    return z, k


@pytest.mark.parametrize("aggressive", [False, True])
def test_repairs_at_the_start_and_end(raw, aggressive):
    """Every preset works where there is sound on one side only (issue 18), as well as it does in the middle."""
    from hallnotes.dsp.repair import PRESETS, apply_repair
    x, sr = pipeline.load(raw)
    x = x[:3 * sr]                        # room sound only
    left = lambda s: 20 * np.log10(s.std())
    for preset in PRESETS:
        def after(a, b):
            z, k = _noise_at(x, sr, a, b)
            y = apply_repair(z, sr, {"preset": preset, "events": [[a, b]], "aggressive": aggressive})
            assert np.isfinite(y).all() and len(y) == len(z)
            return left(y[k])
        middle = after(1.5, 1.55)
        for a, b in ((0, 0.05), (2.95, 3.0), (0, 0.6), (2.4, 3.0), (2.98, 2.995)):
            assert after(a, b) < middle + 6, (preset, a, b)


def test_click_repair_leaves_no_blip_at_the_end(raw):
    """Splitting the repair into bands must not add anything in the last few ms."""
    from hallnotes.dsp.repair import apply_repair
    x, sr = pipeline.load(raw)
    z, _ = _noise_at(x[:3 * sr], sr, 2.95, 3.0)
    y = apply_repair(z, sr, {"preset": "click", "events": [[2.95, 3.0]]})
    assert y[-int(0.003 * sr):].std() < 3 * x[:3 * sr].std()


def test_repair_of_a_whole_recording_says_why_not(raw):
    from hallnotes.dsp.repair import apply_repair
    x, sr = pipeline.load(raw)
    with pytest.raises(ValueError, match="before or after"):
        apply_repair(x[:sr], sr, {"preset": "knock", "events": [[0, 1.0]]})


def test_verify_at_the_start_and_end(tmp_path, raw):
    """Verify measures the event itself, also with less than 0.4 s of sound before or after it."""
    import soundfile as sf
    from fastapi.testclient import TestClient
    from hallnotes import server
    x, sr = pipeline.load(raw)
    server.STATE["root"] = tmp_path.resolve()
    client = TestClient(server.app, base_url="http://127.0.0.1")
    for i, (a, b) in enumerate(((0, 0.05), (0.1, 0.2), (2.95, 3.0), (2.99, 3.0))):
        z, _ = _noise_at(x[:3 * sr], sr, a, b)
        sf.write(tmp_path / f"v{i}.wav", z, sr, subtype="PCM_24")
        cfg = {"repairs": [{"preset": "knock", "events": [[a, b]]}]}
        r = client.post("/api/verify", json={"path": f"v{i}.wav", "config": cfg, "event": [a, b]})
        assert r.status_code == 200, r.text
        row = next(q for q in r.json()["rows"] if q["band"] == "2500-6000")
        assert row["orig_max"] > row["sur_max"] + 10 and row["fixed_max"] < row["orig_max"] - 10, (a, b, row)


def test_a_repair_covering_the_whole_recording_gets_a_clear_message(tmp_path, monkeypatch):
    import soundfile as sf
    from fastapi.testclient import TestClient
    from hallnotes import server
    sr = 16000
    t = np.arange(3 * sr) / sr
    x = np.column_stack([0.2 * np.sin(2 * np.pi * 220 * t)] * 2)
    sf.write(tmp_path / "whole.wav", x, sr)
    cfg = {"repairs": [{"preset": "knock", "events": [[0.0, 3.0]]}]}
    monkeypatch.setitem(server.STATE, "root", tmp_path)
    c = TestClient(server.app, base_url="http://127.0.0.1")
    responses = [
        c.post(
            "/api/preview",
            json={"path": "whole.wav", "config": cfg, "excerpt": [0.0, 3.0]},
        ),
        c.post("/api/export", json={"path": "whole.wav", "config": cfg}),
        c.get(
            "/api/repair-clip",
            params={
                "path": "whole.wav",
                "a": 0.0,
                "b": 3.0,
                "repairs": json.dumps(cfg["repairs"]),
            },
        ),
        c.post(
            "/api/verify",
            json={"path": "whole.wav", "config": cfg, "event": [0.0, 3.0]},
        ),
    ]
    for r in responses:
        assert r.status_code == 400, r.text
        assert "some sound before or after it" in r.json()["detail"]


def test_a_render_reports_its_stages(raw, tmp_path):
    """While a render runs, it says which stage it is in (the page shows it); the command line hears nothing."""
    seen = []
    cfg = {"src": raw, "out_dir": str(tmp_path), "repairs": [{"preset": "click", "events": [[14.97, 15.03]]}],
           "denoise": "light"}                                         # not in the cache: every stage runs
    pipeline.on_progress(seen.append)
    try:
        pipeline.master_and_export(cfg, ["master", "mp3"])
        pipeline.web_version(cfg)
    finally:
        pipeline.on_progress(None)
    order = ["reading the recording and repairing", "room reduction", "fades, EQ, reverb, air and width",
             "measuring the loudness", "limiting the peaks", "writing the master", "converting to 44.1 kHz",
             "writing and checking the MP3"]
    assert [s for s in seen if s in order] == order, seen
    assert "website MP3: limiting the peaks" in seen
    n = len(seen)
    pipeline.render(cfg)                                               # nobody listening now
    assert len(seen) == n


def test_progress_while_waiting_for_a_render_slot():
    """A render that waits for one of the two render slots says so, then its stages; it is forgotten when done."""
    import threading
    from fastapi.testclient import TestClient
    from hallnotes import server
    c = TestClient(server.app, base_url="http://127.0.0.1")
    server._RENDER_SLOTS.acquire(); server._RENDER_SLOTS.acquire()     # both slots taken by other renders
    entered, finish = threading.Event(), threading.Event()

    def render():
        with server._render_slot("j1"):
            entered.set()
            pipeline._stage("room reduction")
            finish.wait(10)
    t = threading.Thread(target=render)
    t.start()
    try:
        for _ in range(100):
            if c.get("/api/progress", params={"job": "j1"}).json()["stage"]:
                break
            threading.Event().wait(0.02)
        assert c.get("/api/progress", params={"job": "j1"}).json()["stage"] == "waiting for another render to finish"
        server._RENDER_SLOTS.release()
        assert entered.wait(5)
        assert c.get("/api/progress", params={"job": "j1"}).json()["stage"] == "room reduction"
    finally:
        finish.set(); t.join(5)
        server._RENDER_SLOTS.release()
    assert c.get("/api/progress", params={"job": "j1"}).json() == {"stage": None}


def test_what_was_removed(raw):
    """The original minus the cleaned sound: exactly nothing with no repairs and no room reduction; with a repair on the
    click at 15 s, the click, and almost nothing away from it."""
    off = {"src": raw, "denoise": None}
    d, sr = pipeline.removed(off, 12.0, 18.0)
    assert len(d) == 6 * sr and not d.any()
    d, sr = pipeline.removed(dict(off, repairs=[{"preset": "click", "events": [[14.98, 15.02]]}]), 12.0, 18.0)
    level = np.abs(d).max(1)
    at = np.argmax(level) / sr + 12.0
    assert 14.95 < at < 15.05, at
    assert level[:int(2.5 * sr)].max() < level.max() * 1e-3            # 12-14.5 s: nothing taken


def test_removed_routes(raw, tmp_path, monkeypatch):
    """/api/removed raises what was removed so it can be heard, says by how much, and /api/removed-clip plays it."""
    import shutil
    from fastapi.testclient import TestClient
    from hallnotes import server
    shutil.copy(raw, tmp_path / "r.wav")
    monkeypatch.setitem(server.STATE, "root", tmp_path)
    c = TestClient(server.app, base_url="http://127.0.0.1")
    cfg = {"denoise": None, "repairs": [{"preset": "click", "events": [[14.98, 15.02]]}]}
    r = c.post("/api/removed", json={"path": "r.wav", "config": cfg, "excerpt": [12, 18]}).json()
    assert not r["silent"] and r["gain_db"] == round(min(40, max(0, -12 - r["peak_dbfs"])), 1)
    y, sr = sf.read(io.BytesIO(c.get(r["url"]).content))
    assert abs(20 * np.log10(np.abs(y).max()) - (r["peak_dbfs"] + r["gain_db"])) < 0.1
    r = c.post("/api/removed", json={"path": "r.wav", "config": {"denoise": None}, "excerpt": [12, 18]}).json()
    assert r["silent"] and r["gain_db"] == 0
    assert c.post("/api/removed", json={"path": "r.wav", "config": cfg, "excerpt": [15, 15.1]}).status_code == 400


def test_float_master_and_cleaned_wav(raw, tmp_path):
    """The 32-bit float master has the 24-bit master's samples, unrounded. The cleaned WAV lines up with the recording:
    with no repairs and no room reduction it is the recording itself; with a click repair, it differs only around the
    click. Neither changes the other files."""
    cfg = {"src": raw, "denoise": None, "out_dir": str(tmp_path), "repairs": [{"preset": "click", "events": [[14.98, 15.02]]}]}
    rep = pipeline.master_and_export(cfg, ["master", "master_float", "cleaned"])
    names = [Path(f).name for f in rep["files"]]
    assert any("_master_32f_" in n for n in names) and any("_cleaned_32f_" in n for n in names)
    pick = lambda part: next(f for f in rep["files"] if part in Path(f).name)
    m24, sr = sf.read(pick("_master_24bit_"))
    m32, _ = sf.read(pick("_master_32f_"))
    assert sf.info(pick("_master_32f_")).subtype == "FLOAT"
    assert np.abs(m24 - m32).max() <= 2 ** -23                    # the same samples, within one 24-bit step
    x, _ = pipeline.load(raw)
    cl, _ = sf.read(pick("_cleaned_"))
    assert cl.shape == x.shape                                      # the whole recording, lined up
    d = np.abs(cl - x).max(1)
    assert d[:int(14.5 * sr)].max() < 1e-6 and d.max() > 1e-3       # only the click changes
    assert not next(c for c in rep["checks"] if "_cleaned_" in c["file"])["over"]
    plain = pipeline.master_and_export(dict(cfg, repairs=[]), ["cleaned"])
    assert np.abs(sf.read(plain["files"][0])[0] - x).max() < 1e-6  # nothing to do: the recording itself (float32)


def test_render_command_rejects_an_unknown_format(raw, tmp_path, monkeypatch, capsys):
    """hallnotes render --formats names the files to write, and says which names it knows."""
    import sys
    from hallnotes import cli
    s = tmp_path / "s.json"
    s.write_text(json.dumps({"src": raw}))
    monkeypatch.setattr(sys, "argv", ["hallnotes", "render", str(s), "--formats", "master,float"])
    with pytest.raises(SystemExit) as e:
        cli.main()
    assert "Unknown format(s): float" in str(e.value) and "master_float" in str(e.value)


def test_more_candidates_continue_the_ranking(raw):
    """Listing fewer first changes nothing about the ranking: the first ones are the likeliest, in time order, and the
    rest follow, likeliest first, with their ranks continuing; together they are every candidate."""
    from hallnotes.analysis import analyze
    every = analyze(raw)
    a = analyze(raw, max_candidates=1)
    assert [c["rank"] for c in a["noise_candidates"]] == [1]
    assert [c["rank"] for c in a["more_candidates"]] == list(range(2, len(every["noise_candidates"]) + 1))
    key = lambda c: (c["t0"], c["rank"], c["score"])
    assert sorted(map(key, a["noise_candidates"] + a["more_candidates"])) == sorted(map(key, every["noise_candidates"]))
    assert every["more_candidates"] == []
    recs, _ = recommend(dict(a), {})
    assert "under Show more" in next(r for r in recs if r["id"] == "noises")["reason"]


def test_an_adjusted_range_leaves_the_rest_alone(raw):
    """A repair's range (Adjust: params.lowcut and below_hz) limits what it changes: with the range set to 2-6 kHz, the
    click is still taken out there, and the sound below 1.5 kHz and above 8 kHz is left as it was."""
    from scipy.signal import butter, sosfiltfilt
    from hallnotes.dsp.repair import apply_repair
    x, sr = pipeline.load(raw)
    seg = slice(int(14.5 * sr), int(15.5 * sr))
    full = apply_repair(x, sr, {"preset": "click", "events": [[14.98, 15.02]]})
    narrow = apply_repair(x, sr, {"preset": "click", "events": [[14.98, 15.02]],
                                  "params": {"lowcut": 2000}, "below_hz": 6000})
    band = lambda y, lo, hi: sosfiltfilt(butter(4, [lo, hi], "band", fs=sr, output="sos"), y[seg], axis=0)
    rms = lambda y: float(np.sqrt(np.mean(y ** 2)) + 1e-12)
    assert rms(band(narrow - x, 50, 1500)) < 0.03 * rms(band(full - x, 50, 1500))      # lows untouched
    assert rms(band(narrow - x, 8000, 20000)) < 0.1 * rms(band(full - x, 8000, 20000))  # top untouched
    assert rms(band(narrow - x, 2500, 5500)) > 0.5 * rms(band(full - x, 2500, 5500))    # repaired inside


def test_info_has_what_adjust_starts_from():
    """The page gets each preset's values for Adjust, with decough's defaults where a preset sets none, and Aggressive's."""
    from fastapi.testclient import TestClient
    from hallnotes import server
    from hallnotes.dsp.repair import PRESETS, AGGRESSIVE
    v = TestClient(server.app, base_url="http://127.0.0.1").get("/api/info").json()["repair_values"]
    assert set(v["presets"]) == set(PRESETS) and v["extend_s"] == AGGRESSIVE["extend_s"]
    assert v["presets"]["burst"]["lowcut"] == 900 and v["presets"]["low_thud"]["below_hz"] == 350
    assert v["presets"]["knock"]["thr_db"] == 0.0 and v["presets"]["click"]["n"] == 256


def test_repair_presets_save_render_and_delete(raw, own_prefs_file):
    """Your repair presets: a name that isn't a built-in's, a built-in to start from and only decough's own values; kept
    in repair-presets.json next to the preferences; a repair made from one renders exactly as the adjusted repair it
    came from; deleting it leaves no trace in the list."""
    from fastapi.testclient import TestClient
    from hallnotes import server
    from hallnotes.dsp.repair import apply_repair
    client = TestClient(server.app, base_url="http://127.0.0.1")
    values = {"base": "burst", "params": {"lowcut": 2000, "thr_db": -10, "ramp": 0.04, "refmode": "max", "mode": "clamp"},
              "below_hz": 6000, "about": "  A page   turn "}
    save = lambda name, p=values: client.post("/api/repair-presets", json={"name": name, "preset": p})
    for bad in ("burst", "Cough", "low thud", "Low_Thud", "  ", "x" * 41):
        assert save(bad).status_code == 400, bad
    assert save("Page turn", dict(values, base="nothing")).status_code == 400
    assert save("Page turn", dict(values, params={"events": [[1, 2]]})).status_code == 400
    assert save("Page turn", dict(values, below_hz=5)).status_code == 400
    r = save("  Page  turn ").json()
    assert r["name"] == "Page turn" and r["repair_saved"]["Page turn"]["about"] == "A page turn"
    assert own_prefs_file.with_name("repair-presets.json").is_file()
    saved = client.get("/api/info").json()["repair_saved"]["Page turn"]        # read again from the file
    assert saved["base"] == "burst" and saved["below_hz"] == 6000 and saved["params"] == values["params"]
    x, sr = pipeline.load(raw)
    ev = [[14.98, 15.02]]
    adjusted = apply_repair(x, sr, {"preset": "burst", "events": ev, "params": values["params"], "below_hz": 6000})
    from_saved = apply_repair(x, sr, {"preset": saved["base"], "events": ev, "params": saved["params"],
                                      "below_hz": saved["below_hz"], "saved": "Page turn"})
    assert np.array_equal(adjusted, from_saved) and not np.array_equal(adjusted, x)
    assert client.post("/api/repair-presets/delete", json={"path": "Page turn"}).status_code == 200
    assert client.get("/api/info").json()["repair_saved"] == {}
    assert client.post("/api/repair-presets/delete", json={"path": "Page turn"}).status_code == 400


def test_open_url_opens_only_a_new_hallnotes_issue(monkeypatch):
    """Propose to Hallnotes asks the server to open the prefilled issue; nothing else can be opened that way."""
    import webbrowser
    from fastapi.testclient import TestClient
    from hallnotes import server
    opened = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    client = TestClient(server.app, base_url="http://127.0.0.1")
    for bad in ("https://example.com/", "https://github.com/sstewart-architect/hallnotes/issues/new",
                "file:///etc/passwd", server.OPEN_URL_PREFIX + "x" * 8000):
        assert client.post("/api/open-url", json={"url": bad}).status_code == 400
    good = server.OPEN_URL_PREFIX + "template=repair-preset.yml&name=Page+turn"
    assert client.post("/api/open-url", json={"url": good}).status_code == 200 and opened == [good]


# ---------- EQ (the EQ tab) ----------
def bands(*gains, start=None):
    """The starting bands (master.EQ_BANDS, or another list) with these gains, in order; missing ones at 0 dB."""
    from hallnotes.dsp import master as M
    start = start or M.EQ_BANDS
    return [dict(b, gain_db=float(gains[i]) if i < len(gains) else 0.0) for i, b in enumerate(start)]


def test_flat_eq_changes_nothing():
    """With no low cut and every band at 0 dB (or no bands), eq() returns the samples themselves: no filter runs, so a
    project without EQ renders exactly as before."""
    from hallnotes.dsp import master as M
    x = np.random.default_rng(1).standard_normal((4800, 2))
    assert M.eq(x, 48000) is x and M.eq(x, 48000, None, bands()) is x and M.eq_sos(48000, None, []) is None
    assert pipeline.DEFAULTS["low_cut_hz"] is None and pipeline.DEFAULTS["eq"] == []


@pytest.mark.parametrize("sr", [44100, 48000, 96000])
def test_each_eq_band_changes_its_own_range(sr):
    """Each of the five starting bands reaches about its full gain in its own range and leaves distant ranges within a
    0.15 dB; a shelf is at half its gain at its frequency; a band at -g undoes the same band at +g exactly; the low
    cut is -3 dB at its frequency."""
    from scipy.signal import sosfreqz
    from hallnotes.dsp import master as M
    def gain(f, *gains, low_cut=None):
        _, h = sosfreqz(M.eq_sos(sr, low_cut, bands(*gains)), worN=np.array([float(f)]), fs=sr)
        return 20 * np.log10(abs(h[0]))
    for db in (6.0, -6.0):
        assert gain(30, db) == pytest.approx(db, abs=0.5) and gain(100, db) == pytest.approx(db / 2, abs=0.1)
        assert abs(gain(1000, db)) < 0.1
        for i, hz, far in ((1, 300, (30, 3000)), (2, 1000, (60, 16000)), (3, 3000, (150, 20000))):
            g = [0.0] * 5; g[i] = db
            assert gain(hz, *g) == pytest.approx(db, abs=0.05) and all(abs(gain(f, *g)) < 0.15 for f in far)
        top = min(16000, 0.4 * sr)
        assert gain(top, 0, 0, 0, 0, db) == pytest.approx(db, abs=1.0) and abs(gain(1000, 0, 0, 0, 0, db)) < 0.1   # most of it an octave up
        assert gain(8000, 0, 0, 0, 0, db) == pytest.approx(db / 2, abs=0.1)
    f = np.geomspace(20, 20000, 60)
    _, h = sosfreqz(np.vstack([M.eq_sos(sr, None, bands(4, -3, 2, 1, -2)), M.eq_sos(sr, None, bands(-4, 3, -2, -1, 2))]), worN=f, fs=sr)
    assert np.abs(20 * np.log10(np.abs(h))).max() < 1e-9
    assert gain(40, low_cut=40) == pytest.approx(-3.0, abs=0.05)
    assert gain(65, low_cut=40) == pytest.approx(-0.6, abs=0.1) and gain(20, low_cut=40) < -12


def test_eq_is_checked():
    """Only the low cuts offered and bands of a known type, 20 Hz to 20 kHz and -12 to +12 dB, can be rendered."""
    from hallnotes.dsp import master as M
    M.check_eq(60, bands(2) + [{"type": "bell", "hz": 3000, "gain_db": -12, "q": 2.0}])
    assert len(M.EQ_BANDS) == 5 and [b["type"] for b in M.EQ_BANDS] == ["low_shelf", "bell", "bell", "bell", "high_shelf"]
    for low_cut, b in ((50, []), (None, [{"type": "notch", "hz": 100, "gain_db": 1}]),
                       (None, [{"type": "bell", "hz": 10, "gain_db": 1}]), (None, [{"type": "bell", "hz": 100, "gain_db": 13}]),
                       (None, [{"type": "bell", "hz": 100, "gain_db": True}]), (None, [{"type": "bell", "hz": 100, "gain_db": 1, "q": 0}])):
        with pytest.raises(ValueError):
            M.check_eq(low_cut, b)


def test_low_cut_removes_a_20_hz_tone():
    """A 40 Hz low cut takes a 20 Hz rumble down by more than 10 dB and leaves a 1 kHz note as it was."""
    from hallnotes.dsp import master as M
    sr = 48000
    t = np.arange(4 * sr) / sr
    level = lambda y, f: 20 * np.log10(abs(np.fft.rfft(y[sr:, 0])[int(f * 3)]) + 1e-12)   # 3 s: bins 1/3 Hz apart
    x = np.stack([0.3 * np.sin(2 * np.pi * 20 * t) + 0.1 * np.sin(2 * np.pi * 1000 * t)] * 2, axis=1)
    y = M.eq(x, sr, low_cut_hz=40)
    assert level(x, 20) - level(y, 20) > 10 and abs(level(x, 1000) - level(y, 1000)) < 0.05


def test_eq_is_in_the_master(raw):
    """The finished sound uses the EQ (after room reduction, before the hall): +6 dB High brightens it, and a flat EQ
    gives the same samples as settings without one. Settings from 0.6.6 (tone_*_db) are read as the same bands."""
    base = {"src": raw, "denoise": None, "reverb_wet_db": None, "air_db": 0, "music": None, "fade_in": 0}
    flat, _, _ = pipeline._prelimit(pipeline.normalize(base))
    zero, _, _ = pipeline._prelimit(pipeline.normalize(dict(base, low_cut_hz=None, eq=bands())))
    bright, _, _ = pipeline._prelimit(pipeline.normalize(dict(base, eq=bands(0, 0, 0, 0, 6.0))))
    from hallnotes.dsp import master as M
    tone, _, _ = pipeline._prelimit(pipeline.normalize(dict(base, eq=bands(0, 0, 6.0, start=M.TONE_066_BANDS))))
    old, _, _ = pipeline._prelimit(pipeline.normalize(dict(base, tone_low_db=0, tone_mid_db=0.0, tone_high_db=6.0)))
    assert np.array_equal(flat, zero) and np.array_equal(tone, old)
    sr = sf.info(raw).samplerate
    def tilt(y):   # amplitude above 8 kHz against below 2 kHz: the loudness gain changes both alike
        f, m = np.fft.rfftfreq(len(y), 1 / sr), np.abs(np.fft.rfft(y[:, 0]))
        return m[f > 8000].sum() / m[(f > 50) & (f < 2000)].sum()
    assert tilt(bright) > 1.6 * tilt(flat)     # +6 dB is 2x in amplitude
    c = pipeline.normalize({"src": raw, "tone_low_db": 2.0})
    assert "tone_low_db" not in c and [(b["hz"], b["gain_db"]) for b in c["eq"]] == [(150, 2.0), (1000, 0), (5000, 0)]
    assert pipeline.normalize({"src": raw, "tone_low_db": 0})["eq"] == []


def test_low_cut_suggested_for_rumble_only(analysis):
    """A low cut is suggested (40 Hz) only when the sound below 40 Hz in the music is above the preference; an older
    analysis without the measurement gets none. The EQ is the piece's, not a profile's: profiles don't hold it and a new
    project starts flat."""
    from hallnotes.analysis import _features, _sub40_in_music
    from hallnotes.recommend import _low_cut, PRESET_SETTINGS
    from hallnotes.preferences import DEFAULT_PREFS, SOUND_PRESETS, PREF_SPEC
    rule = lambda sub, **p: _low_cut({"sub40_in_music_db": sub}, dict(DEFAULT_PREFS, **p))[0]
    r = rule(-24.6)
    assert r["value"] == 40 and r["level"] == "suggest" and "-24.6 dB" in r["reason"] and "-30 dB" in r["reason"]
    assert rule(-36.5)["value"] is None and rule(-36.5)["level"] == "info"
    assert rule(-36.5, low_cut_suggest_db=-40)["value"] == 40
    assert _low_cut({}, DEFAULT_PREFS)[0]["value"] is None
    assert not {"low_cut_hz", "eq"} & set(PRESET_SETTINGS) and "low_cut_hz" not in PREF_SPEC
    assert not any("low_cut_hz" in p["prefs"] or "tone_low_db" in p["prefs"] for p in SOUND_PRESETS.values())
    _, cfg = recommend({**analysis, "sub40_in_music_db": -20.0}, {})
    assert cfg["low_cut_hz"] == 40 and cfg["eq"] == []
    # the measurement: a 20 Hz rumble under a note raises it far above the threshold
    sr = 48000
    t = np.arange(10 * sr) / sr
    note = np.stack([0.2 * np.sin(2 * np.pi * 440 * t)] * 2, axis=1)
    rumble = note + np.stack([0.1 * np.sin(2 * np.pi * 20 * t)] * 2, axis=1)
    assert _sub40_in_music(_features(note, sr)[1], 1.0, 9.0) < -40
    assert _sub40_in_music(_features(rumble, sr)[1], 1.0, 9.0) > -15


def test_old_profiles_drop_their_eq(own_prefs_file):
    """A profile saved by 0.6.6 held tone values; they are no longer preferences, so they are left out when it is read
    (a piece keeps its own EQ)."""
    import json as _json
    from hallnotes.preferences import load_sets
    path = own_prefs_file.with_name("preference-sets.json")
    path.write_text(_json.dumps({"Warm": {"air_db": 1.0, "low_cut_hz": 40, "tone_low_db": 2.0}}))
    assert load_sets(path) == {"Warm": {"air_db": 1.0}}


def test_music_spectrum_shows_where_the_sound_is(analysis):
    """The EQ tab's shaded spectrum: thirds of an octave from 50 Hz, 0 dB at the loudest band. A 440 Hz tone with a
    quieter 2 kHz one (-12 dB) puts the top band at 400 Hz (the third containing 440) and the 2 kHz band about 19 dB
    below it: a density, so a tone in a band 5 times wider reads 7 dB lower;
    a short recording still gives a level for every band. The analysis carries it."""
    from hallnotes.analysis import music_spectrum
    sr = 48000
    t = np.arange(5 * sr) / sr
    x = (np.sin(2 * np.pi * 440 * t) + 0.25 * np.sin(2 * np.pi * 2000 * t))[:, None] * np.ones(2) * 0.3
    s = music_spectrum(x, sr, 0.0, 5.0)
    assert s["hz"][0] == 50 and s["hz"][-1] <= 12000 and len(s["hz"]) == len(s["db"])
    top = s["hz"][int(np.argmax(s["db"]))]
    assert top == 400 and max(s["db"]) == 0
    assert s["db"][s["hz"].index(2016)] == pytest.approx(-12.0 - 10 * np.log10(2016 / 400), abs=1.0)
    short = music_spectrum(x[:2000], sr, 0.0, 0.04)
    assert all(np.isfinite(short["db"])) and len(short["db"]) == len(s["db"])
    assert set(analysis["music_spectrum"]) == {"hz", "db"}


def test_noise_range(raw):
    """The pitch range of a noise, for a repair's Range: the synthetic click is high and wide, the thump low."""
    from fastapi.testclient import TestClient
    from hallnotes import server
    from hallnotes.analysis import noise_range
    x, sr = sf.read(raw, always_2d=True)
    click, thump = noise_range(x, sr, 14.95, 15.05), noise_range(x, sr, 20.9, 21.1)
    assert click["lo"] > 1000 and click["hi"] > 8000 and click["over_db"] > 10, click
    assert thump["hi"] < 200 and thump["over_db"] > 10, thump
    assert noise_range(x, sr, 8.0, 8.6) is None          # only music there: no guess (NOISE_RANGE sure_db)
    server.STATE["root"] = Path(raw).parent.resolve()
    client = TestClient(server.app, base_url="http://127.0.0.1")
    r = client.post("/api/noise-range", json={"path": Path(raw).name, "event": [14.95, 15.05]}).json()
    assert r["found"] and r["lo"] == click["lo"] and r["hi"] == click["hi"]
    assert client.post("/api/noise-range", json={"path": Path(raw).name, "event": [8.0, 8.6]}).json() == {"found": False}
    png = client.get("/api/spectrogram", params={"path": Path(raw).name, "a": 14.4, "b": 15.6, "t0": 14.95, "t1": 15.05,
                                                  "lo": r["lo"], "hi": r["hi"]})
    assert png.status_code in (200, 501) and (png.status_code == 501 or png.content[:4] == b"\x89PNG")


def test_noise_span_covers_a_soft_start(tmp_path, monkeypatch):
    """A breath that starts softly before its loud part: the candidate reaches back over the soft start, so a repair
    made from it covers the whole noise (analysis.NOISE_EDGE)."""
    from hallnotes import analysis as A
    sr, rng = 48000, np.random.default_rng(3)
    t = np.arange(int(8 * sr)) / sr
    x = 0.003 * rng.standard_normal(len(t)) + 0.05 * np.sin(2 * np.pi * 220 * t) * (t > 1)   # room and a held note
    hiss = rng.standard_normal(len(t))
    x += np.where((t >= 3.75) & (t < 4.0), 0.0042, 0.0) * hiss    # the soft start: about 5 dB over the room, not found
    x += np.where((t >= 4.0) & (t < 4.1), 0.05, 0.0) * hiss       # the loud part
    path = tmp_path / "breath.wav"
    sf.write(path, np.stack([x, x], 1), sr)

    def start(max_s):
        monkeypatch.setitem(A.NOISE_EDGE, "max_s", max_s)
        c = [c for c in A.analyze(str(path))["noise_candidates"] if 3.6 < c["t1"] and c["t0"] < 4.2]
        assert c, A.analyze(str(path))["noise_candidates"]
        return c[0]["t0"]

    assert start(0.0) > 3.9          # what is found is the loud part
    assert 3.7 <= start(0.3) < 3.85  # the span reaches back over the soft start, not further


def test_box_repair_leaves_the_sound_outside_it_alone():
    """A repair limited to a box (Repair this box: Room clamp with Range 600-800 Hz) changes almost nothing outside
    the box's pitch range: below half its bottom and above twice its top the change is far below the change inside.
    The top edge is a filter, so the change fades out over about an octave above it (see band_limit)."""
    from hallnotes.dsp import repair
    sr, rng = 48000, np.random.default_rng(1)
    t = np.arange(4 * sr) / sr
    x = 0.05 * np.sin(2 * np.pi * 220 * t) + 0.03 * np.sin(2 * np.pi * 3000 * t) + 0.002 * rng.standard_normal(len(t))
    burst = (t >= 1.8) & (t < 2.1)
    x[burst] += 0.1 * rng.standard_normal(burst.sum())
    x = np.stack([x, x], 1)
    y = repair.apply_repair(x, sr, {"preset": "room_clamp", "events": [[1.8, 2.1]], "params": {"lowcut": 600},
                                    "below_hz": 800})
    d = (y - x)[:, 0]
    f, D = np.fft.rfftfreq(len(d), 1 / sr), np.abs(np.fft.rfft(d)) ** 2
    band = lambda lo, hi: 10 * np.log10(D[(f >= lo) & (f < hi)].sum() + 1e-30)
    inside = band(600, 800)
    assert inside > -20                          # it did repair inside the box
    assert band(20, 300) - inside < -25          # below half the bottom
    assert band(1600, 24000) - inside < -40      # above twice the top
    assert np.array_equal(y[: int(1.7 * sr)], x[: int(1.7 * sr)])   # and nothing before it


def test_peaks_give_each_channel_of_a_stereo_recording():
    """The waveform's data: the mono mix as before, and each channel for the Stereo view (none for a mono file)."""
    from hallnotes import analysis
    sr = 1000
    left = np.r_[np.zeros(500), np.full(500, 0.5)]
    x = np.stack([left, -left / 2], 1).astype(np.float32)
    p = analysis.peaks(x, sr, n=10)
    assert p["dt"] == 0.1 and len(p["max"]) == 10
    assert p["max"][-1] == pytest.approx(0.125) and p["ch"][0]["max"][-1] == 0.5 and p["ch"][1]["min"][-1] == -0.25
    assert "ch" not in analysis.peaks(x[:, :1], sr, n=10)
    assert analysis.peaks(x, sr, n=10, t0=3.0)["t0"] == 3.0
