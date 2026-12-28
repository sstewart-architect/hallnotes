# Hallnotes - mastering live acoustic recordings
# SPDX-License-Identifier: GPL-3.0-or-later
"""The detector calls a soft hiss at the very top a sniff or breath, and a noise that reaches the middle a cough."""
import numpy as np
from scipy.signal import butter, sosfilt

from hallnotes import analysis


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
