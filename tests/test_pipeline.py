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
