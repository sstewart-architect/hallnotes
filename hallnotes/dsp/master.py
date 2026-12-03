# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Mastering stages: fades/duck, synthetic hall reverb, compression, air shelf, width, ride, limiter."""
import numpy as np
from scipy.signal import butter, sosfiltfilt, sosfilt, oaconvolve, resample_poly
from scipy.ndimage import minimum_filter1d, uniform_filter1d


def hall_ir(sr, rt60=2.1, predelay=0.022, length=3.2, seed=7):
    """Stereo synthetic hall impulse response: band-dependent decay, soft onset, a few early reflections."""
    rng = np.random.default_rng(seed)
    n = int(length * sr)
    t = np.arange(n) / sr
    bands = [(20, 250, rt60 * 1.15), (250, 2000, rt60), (2000, 6000, rt60 * 0.75), (6000, 20000, rt60 * 0.45)]
    ir = np.zeros((n, 2))
    for ch in range(2):
        tail = np.zeros(n)
        for lo, hi, rt in bands:
            sos = butter(4, [lo, min(hi, sr / 2 - 100)], "band", fs=sr, output="sos")
            tail += sosfilt(sos, rng.standard_normal(n)) * np.exp(-6.9078 * t / rt)
        tail *= 1 - np.exp(-t / 0.025)
        er = np.zeros(n)
        for d, g in [(0.011, 0.5), (0.019, 0.4), (0.027, 0.35), (0.034, 0.3), (0.043, 0.25), (0.055, 0.2), (0.068, 0.16)]:
            dd = d * (1 + 0.08 * (ch * 2 - 1) * rng.random())
            er[int(dd * sr)] += g * (1 if rng.random() > .5 else -1)
        xx = 0.6 * er / np.sqrt((er ** 2).sum()) + tail / np.sqrt((tail ** 2).sum())
        pd = int(predelay * sr)
        ir[pd:, ch] = xx[:n - pd]
    return ir / np.sqrt((ir ** 2).sum(0).mean())


def fades(x, sr, fade_in=1.0, fade_out=None, duck=None):
    """fade_in: seconds from 0 (sin^2). fade_out: (start, end) s. duck: (t0, t1, dB) ramp down, e.g. applause."""
    t = np.arange(len(x)) / sr
    g = np.sin(np.clip(t / max(fade_in or 0, 1e-3), 0, 1) * np.pi / 2) ** 2
    if fade_out:
        p = np.clip((t - fade_out[0]) / (fade_out[1] - fade_out[0]), 0, 1)
        g *= np.cos(p * np.pi / 2) ** 1.5
    if duck:
        g *= 10 ** (np.interp(t, [duck[0], duck[1]], [0, duck[2]]) / 20)
    return x * g[:, None]


def reverb(x, sr, wet_db, music, tail=3.0, rt60=2.1):
    """Add a synthetic hall; nothing below 180 Hz feeds it.
    wet_db is wet RMS relative to dry RMS over the `music` (start, end) window: -12 'more', -17 'slight'."""
    ir = hall_ir(sr, rt60=rt60)
    x = np.vstack([x, np.zeros((int(tail * sr), 2))])
    src = sosfiltfilt(butter(2, 180, "high", fs=sr, output="sos"), x, axis=0)
    wet = np.zeros_like(x)
    for c in range(2):
        wet[:, c] = 0.85 * oaconvolve(src[:, c], ir[:, c])[:len(x)] + 0.15 * oaconvolve(src[:, 1 - c], ir[:, c])[:len(x)]
    a, b = int(music[0] * sr), int(music[1] * sr)
    g = np.sqrt((x[a:b] ** 2).mean() / max((wet[a:b] ** 2).mean(), 1e-20)) * 10 ** (wet_db / 20)
    return x + wet * g


def _env_db(x, sr, att, rel, blk_s=0.005):
    blk = int(sr * blk_s)
    m = (x ** 2).mean(1)
    nb = len(m) // blk
    ed = 20 * np.log10(np.sqrt(m[:nb * blk].reshape(nb, blk).mean(1)) + 1e-9)
    ed = np.r_[ed, ed[-1:]]
    out = np.empty_like(ed)
    s = ed[0]
    aa, ar = np.exp(-blk_s / att), np.exp(-blk_s / rel)
    for i, v in enumerate(ed):
        al = aa if v > s else ar
        s = al * s + (1 - al) * v
        out[i] = s
    return out, blk


def _gain_reduction(ed, thr_db, ratio, knee):
    over = ed - thr_db
    return np.where(over <= -knee / 2, 0, np.where(over >= knee / 2, over * (1 - 1 / ratio),
                    (1 - 1 / ratio) * (over + knee / 2) ** 2 / (2 * knee)))


def compress(x, sr, thr_db, ratio=2.0, att=0.05, rel=0.5):
    """Slow RMS compressor, 6 dB soft knee. Caution: it lifts room noise in quiet passages."""
    ed, blk = _env_db(x, sr, att, rel)
    gr = _gain_reduction(ed, thr_db, ratio, 6.0)
    gi = np.interp(np.arange(len(x)), np.arange(len(gr)) * blk + blk / 2, 10 ** (-gr / 20))
    return x * gi[:, None], float(gr.max())


def ride(x, sr, thr_db, ratio, att=0.4, rel=2.5, knee=8.0):
    """Downward-only slow 'gain riding': nothing below thr_db changes, so room noise is never lifted.
    Use it to lower overall loudness while keeping a quiet opening at its level."""
    ed, blk = _env_db(x, sr, att, rel)
    gr = uniform_filter1d(_gain_reduction(ed, thr_db, ratio, knee), int(0.3 / 0.005))
    gi = np.interp(np.arange(len(x)), np.arange(len(gr)) * blk + blk / 2, 10 ** (-gr / 20))
    return x * gi[:, None], float(gr.max())


def air_shelf(x, sr, fc=10000, gain_db=1.5, S=0.7):
    """High shelf (RBJ biquad)."""
    A = 10 ** (gain_db / 40)
    w = 2 * np.pi * fc / sr
    al = np.sin(w) / 2 * np.sqrt((A + 1 / A) * (1 / S - 1) + 2)
    cw = np.cos(w)
    b0 = A * ((A + 1) + (A - 1) * cw + 2 * np.sqrt(A) * al)
    b1 = -2 * A * ((A - 1) + (A + 1) * cw)
    b2 = A * ((A + 1) + (A - 1) * cw - 2 * np.sqrt(A) * al)
    a0 = (A + 1) - (A - 1) * cw + 2 * np.sqrt(A) * al
    a1 = 2 * ((A - 1) - (A + 1) * cw)
    a2 = (A + 1) - (A - 1) * cw - 2 * np.sqrt(A) * al
    return sosfilt(np.array([[b0 / a0, b1 / a0, b2 / a0, 1, a1 / a0, a2 / a0]]), x, axis=0)


def widen(x, sr, side_db=3.0, above_hz=150):
    """Mid/side: boost side above `above_hz` (bass stays centred). Only for near-mono sources."""
    M = (x[:, 0] + x[:, 1]) / 2
    S = (x[:, 0] - x[:, 1]) / 2
    lo = sosfiltfilt(butter(2, above_hz, "low", fs=sr, output="sos"), S)
    S = lo + (S - lo) * 10 ** (side_db / 20)
    return np.stack([M + S, M - S], 1)


def _release(g, a):
    """Instant attack, exponential release, over a gain curve. Vectorised in blocks would be faster;
    numba is used when available."""
    out = np.empty_like(g)
    s = 1.0
    for i in range(len(g)):
        gi = g[i]
        s = gi if gi < s else a * s + (1 - a) * gi
        out[i] = s
    return out


try:  # optional speed-up
    from numba import njit
    _release = njit(cache=True)(_release)
except Exception:  # pragma: no cover
    pass


def limit(x, sr, ceil_db=-1.3):
    """Look-ahead true-peak limiter (4x oversampled detection, 4 ms look-ahead, 80 ms release).
    Returns (y, max_gain_reduction_db, gain_curve)."""
    ceil = 10 ** (ceil_db / 20)
    u = np.abs(np.stack([resample_poly(x[:, c], 4, 1) for c in range(2)], 1)).max(1)[:len(x) * 4].reshape(-1, 4).max(1)
    need = np.minimum(1, ceil / np.maximum(u, 1e-9))
    la = int(0.004 * sr)
    g = uniform_filter1d(minimum_filter1d(need, 2 * la + 1), la)
    g = np.minimum(_release(g, np.exp(-1 / (0.08 * sr))), need)
    return x * g[:, None], float(-20 * np.log10(g.min())), g


def trim_tail(x, sr, floor_db=-75, fade=0.2):
    """Cut trailing silence (after the reverb tail) and fade the last `fade` seconds."""
    env = np.abs(x).max(1)
    idx = np.where(env > 10 ** (floor_db / 20))[0]
    if len(idx):
        x = x[:min(len(x), idx[-1] + int(0.2 * sr))]
    n = min(int(fade * sr), len(x))
    x[-n:] *= np.linspace(1, 0, n)[:, None]
    return x
