# Hallnotes - mastering live acoustic recordings
# SPDX-License-Identifier: GPL-3.0-or-later
"""Batch rendering uses the real analysis and export on generated recordings."""
import hashlib
import json

import pytest
import soundfile as sf

from hallnotes import batch, pipeline, project
from hallnotes.cli import main
from hallnotes.synthetic import make


def test_batch_two_recordings(tmp_path, capsys, own_prefs_file):
    first = tmp_path / "first-RAW.wav"
    second = tmp_path / "second-RAW.wav"
    make(str(first))
    x, sr = sf.read(first)
    # Same concert, different lead-in and level.
    sf.write(second, x[2 * sr:] * 0.5, sr, subtype="PCM_24")
    existing = tmp_path / "existing-RAW.wav"
    sf.write(existing, x[:sr], sr)
    saved = project.new(existing, {"title": "Keep me"})
    pf = project.project_file(existing)
    pf.parent.mkdir()
    pf.write_text(json.dumps(saved))
    checksum = hashlib.sha256(pf.read_bytes()).hexdigest()
    template = tmp_path / "settings.json"
    settings = dict(src="ignored.wav", out_dir=str(tmp_path / "wrong"), stem="wrong",
                    title="Wrong title", target_lufs=-21, ceiling_db=-1.3,
                    air_db=0.5, reverb_wet_db=None, widen_db=0, denoise=None,
                    eq=[{"type": "bell", "hz": 1000, "gain_db": 2}], low_cut_hz=40,
                    music=[100, 200], noise_region=[90, 95], repairs=[{"preset": "not-a-preset"}],
                    trim=[90, 200], duck=[99, 100, -6])
    template.write_text(json.dumps(settings))
    before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (first, second, template)}
    assert main(["batch", str(template), str(first), str(second), str(existing),
                 str(first), "--formats", "master", "--prefs", str(own_prefs_file)]) == 0
    data = json.loads(capsys.readouterr().out)
    rows = data["recordings"]
    assert [r["status"] for r in rows] == ["exported", "exported", "skipped (has a project)",
                                            "skipped (duplicate recording)"]
    for path, row in zip((first, second), rows):
        assert row["lufs"] == pytest.approx(-21, abs=0.3)
        assert row["true_peak"] <= -1.2
        assert row["music"] != settings["music"]
        assert row["noise_region"] != settings["noise_region"]
        assert len(row["files"]) == 1
        export = project.exports_dir(path) / row["checks"][0]["file"]
        assert export.is_file() and export.stat().st_size > 44
        assert pipeline.check_file(export, -1.3) == row["checks"][0]
    assert abs(rows[0]["music"][0] - rows[1]["music"][0]) > 1
    assert rows[0]["noise_region"] != rows[1]["noise_region"]
    assert hashlib.sha256(pf.read_bytes()).hexdigest() == checksum
    assert not project.work_dir(existing).exists()
    assert not (tmp_path / "wrong").exists()
    assert before == {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in before}
    outputs = [project.exports_dir(p) / r["checks"][0]["file"] for p, r in zip((first, second), rows)]
    before_outputs = [hashlib.sha256(p.read_bytes()).hexdigest() for p in outputs]
    assert main(["batch", str(template), str(first), str(second), "--formats", "master"]) == 0
    assert all(r["status"] == "skipped (has a project or exports)"
               for r in json.loads(capsys.readouterr().out)["recordings"])
    assert before_outputs == [hashlib.sha256(p.read_bytes()).hexdigest() for p in outputs]


def test_sound_from_project(tmp_path):
    template = tmp_path / "project.json"
    template.write_text(json.dumps(project.new(tmp_path / "other.wav", {
        "target_lufs": -23, "low_cut_hz": 60, "tone_low_db": 2,
        "opening": {"region": [4, 5], "end": 15, "over_db": 1.5},
        "music": [6, 20], "noise_region": [4, 5], "repairs": ["not shared"]})))
    sound = batch.read_sound(template)
    assert set(sound) == {"target_lufs", "low_cut_hz", "eq", "opening"}
    assert sound["eq"][0]["gain_db"] == 2
    assert sound["opening"] == {"over_db": 1.5}


def test_existing_legacy_and_output_name_collisions(tmp_path, capsys):
    template = tmp_path / "settings.json"
    template.write_text('{"target_lufs": -21}')
    legacy = tmp_path / "old-RAW.wav"
    legacy.touch()
    sidecar = project.legacy_settings_file(legacy)
    sidecar.write_text('{"src": "old-RAW.wav", "title": "Leave alone"}')
    one = tmp_path / "piece-RAW.wav"
    two = tmp_path / "piece-RAW.flac"
    one.touch()
    two.touch()
    # Both twins have distinct destinations; existing exports belong to each.
    assert project.exports_dir(one) != project.exports_dir(two)
    for p in (one, two):
        out = project.exports_dir(p)
        out.mkdir(parents=True)
        (out / "master.wav").write_bytes(b"prior export")
    assert main(["batch", str(template), str(legacy), str(one), str(two),
                 "--formats", "master"]) == 0
    rows = json.loads(capsys.readouterr().out)["recordings"]
    assert [r["status"] for r in rows] == ["skipped (has a project)",
                                            "skipped (has a project or exports)",
                                            "skipped (has a project or exports)"]
    assert json.loads(sidecar.read_text())["title"] == "Leave alone"
    for p in (one, two):
        assert (project.exports_dir(p) / "master.wav").read_bytes() == b"prior export"


def test_shared_sound_is_applied_to_individual_analysis(raw):
    sound = {"target_lufs": -22, "ceiling_db": -2, "reverb_wet_db": -17,
             "reverb_rt60": 1.6, "air_db": 1, "widen_db": 0.5, "denoise": "light",
             "opening": {"over_db": 1.5}, "low_cut_hz": 60,
             "eq": [{"type": "bell", "hz": 1000, "gain_db": 2}]}
    cfg = batch.settings_for(raw, sound, {})
    assert all(cfg[key] == value for key, value in sound.items() if key != "opening")
    assert cfg["opening"]["over_db"] == 1.5
    assert cfg["opening"]["region"] == cfg["noise_region"]
    assert cfg["opening"]["end"] == pytest.approx(cfg["music"][0] + 10, abs=0.1)
    assert cfg["repairs"] == []
