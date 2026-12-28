# Hallnotes - mastering live acoustic recordings
# SPDX-License-Identifier: GPL-3.0-or-later
"""The detector calls a soft hiss at the very top a sniff or breath, and a noise that reaches the middle a cough; the
Sniff or breath repair takes the hiss out and leaves the note under it."""
import numpy as np
from scipy.signal import butter, sosfilt

from hallnotes import analysis
from hallnotes.dsp import repair


def _scene(sr=48000, dur=8.0, seed=3):
    """A held note with its harmonics and a quiet room, a sniff at 2 s (noise above 3 kHz, swelling in over 0.15 s)
    and a cough at 5 s (noise from 300 Hz up, sharp start)."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(dur * sr)) / sr
    x = sum(0.05 / k * np.sin(2 * np.pi * 220 * k * t) for k in range(1, 12))
    x = x + 0.0005 * rng.standard_normal(len(t))
    def burst(t0, length, lo, hi, gain, attack):
        n = int(length * sr)
        noise = sosfilt(butter(4, [lo, hi], "bandpass", fs=sr, output="sos"), rng.standard_normal(n))
        env = np.minimum(1, np.arange(n) / (attack * sr)) * np.minimum(1, (n - np.arange(n)) / (0.08 * sr))
        i = int(t0 * sr)
        x[i:i + n] += gain * noise * env
    burst(2.0, 0.45, 3000, 11000, 0.02, 0.15)    # sniff
    burst(5.0, 0.35, 250, 8000, 0.4, 0.01)       # cough: strong in the middle too
    return np.stack([x, x], 1), sr


def test_sniff_and_cough_are_told_apart():
    x, sr = _scene()
    lv, F = analysis._features(x, sr)
    hits = analysis.noise_candidates(x, sr, F, lv, 0.0, len(x) / sr, np.zeros(len(lv), bool), None)
    near = lambda t: next(h for h in hits if h["t0"] - 0.3 <= t <= h["t1"] + 0.3)
    assert near(2.1)["guess"].startswith("sniff or breath")
    assert near(5.1)["guess"].startswith("cough or rustle")


def _band_db(x, sr, lo, hi, a, b):
    z = sosfilt(butter(4, [lo, hi], "bandpass", fs=sr, output="sos"), x[:, 0])
    return 10 * np.log10(np.mean(z[int(a * sr):int(b * sr)] ** 2) + 1e-20)


def test_sniff_preset_removes_the_hiss_and_keeps_the_note():
    x, sr = _scene()
    clean, _ = _scene()
    clean[int(2.0 * sr):int(2.45 * sr)] = x[int(1.0 * sr):int(1.45 * sr)]     # the same note without the sniff
    y = repair.apply_repair(x, sr, {"preset": "sniff", "events": [[1.95, 2.5]]})
    hi = lambda z: _band_db(z, sr, 3000, 11000, 2.0, 2.45)
    assert hi(x) - hi(clean) > 10                     # the sniff stands well out at the top
    assert hi(y) - hi(clean) < 2                      # and is gone after the repair
    low = lambda z: _band_db(z, sr, 150, 1000, 2.0, 2.45)
    assert abs(low(y) - low(x)) < 0.1                 # the note below 1.2 kHz is untouched
