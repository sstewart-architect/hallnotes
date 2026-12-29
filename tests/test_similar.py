# SPDX-License-Identifier: GPL-3.0-or-later
"""Find more like this (similar.py): from one cough the other coughs are found and no click, from one click the other
clicks and no cough; the endpoint gives the same and refuses a bad span."""
import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfilt

from hallnotes import analysis, similar

COUGHS, CLICKS = (2.0, 7.0, 12.5), (4.5, 10.0, 16.0)


def _scene(sr=48000, dur=20.0, seed=5):
    """A held note with its harmonics and a quiet room, three alike coughs and three alike clicks."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(dur * sr)) / sr
    x = sum(0.05 / k * np.sin(2 * np.pi * 220 * k * t) for k in range(1, 12)) + 0.0005 * rng.standard_normal(len(t))
    for c in COUGHS:
        n = int(0.35 * sr)
        noise = sosfilt(butter(4, [250, 8000], "bandpass", fs=sr, output="sos"), rng.standard_normal(n))
        env = np.minimum(1, np.arange(n) / (0.01 * sr)) * np.minimum(1, (n - np.arange(n)) / (0.08 * sr))
        x[int(c * sr):int(c * sr) + n] += 0.4 * noise * env
    for c in CLICKS:
        x[int(c * sr):int(c * sr) + 60] += rng.standard_normal(60) * 0.3
    return np.stack([x, x], 1), sr


def _cands(x, sr):
    lv, F = analysis._features(x, sr)
    return analysis.noise_candidates(x, sr, F, lv, 0.0, len(x) / sr, np.zeros(len(lv), bool), None)


def _near(found, times):
    return sorted(t for t in times if any(abs(c["t0"] - t) < 0.1 for c in found))


def test_the_other_coughs_and_clicks_are_found():
    x, sr = _scene()
    cands = _cands(x, sr)
    ref, found = similar.similar(x, sr, (COUGHS[0] - 0.05, COUGHS[0] + 0.45), cands)
    assert ref[0] <= COUGHS[0] + 0.05 and _near(found, COUGHS) == list(COUGHS[1:]) and not _near(found, CLICKS)
    assert [c["distance"] for c in found] == sorted(c["distance"] for c in found)
    _, found = similar.similar(x, sr, (CLICKS[0] - 0.05, CLICKS[0] + 0.1), cands)
    assert _near(found, CLICKS) == list(CLICKS[1:]) and not _near(found, COUGHS)


def test_distance_of_a_shape_to_itself_is_zero():
    p = dict(rise=[10.0, 20.0, 0.0, 5.0], flat=0.3, length=0.2)
    assert similar.distance(p, p) == 0.0
    assert abs(similar.distance(p, dict(p, length=0.4)) - 1.0) < 1e-9          # a doubled length is one step
    assert similar.distance(p, dict(p, rise=[10.0, 20.0, -9.0, 5.0])) == 0.0   # a band that didn't rise is the same


def test_similar_endpoint(tmp_path):
    from fastapi.testclient import TestClient
    from hallnotes import server
    x, sr = _scene()
    p = tmp_path / "coughs-RAW.wav"
    sf.write(p, x, sr, subtype="PCM_24")
    server.STATE["root"] = tmp_path.resolve()
    client = TestClient(server.app, base_url="http://127.0.0.1")
    r = client.post("/api/similar", json={"path": p.name, "event": [COUGHS[0] - 0.05, COUGHS[0] + 0.45]})
    assert r.status_code == 200
    assert _near(r.json()["found"], COUGHS) == list(COUGHS[1:])
    for bad in ([3.0, 2.0], [1.0], ["a", 2.0], [-1.0, 2.0]):
        assert client.post("/api/similar", json={"path": p.name, "event": bad}).status_code == 400
    assert client.post("/api/similar", json={"path": "../x.wav", "event": [1, 2]}).status_code in (400, 403, 404)
