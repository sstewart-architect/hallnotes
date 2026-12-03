# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Room-noise / hiss reduction: a slow multiband downward expander on 1/3-octave bands.

Why bands and not bins: per-bin spectral gating (Wiener, noisereduce) flickers between notes and
gaps and sounds "underwater" on acoustic instruments. Band gains that move slowly (30 ms attack,
300 ms release) do not flicker.
"""
import numpy as np
from scipy.signal import stft, istft
from scipy.ndimage import uniform_filter1d

PRESETS = {
    # processes only above ~900 Hz
    "light": dict(depth_db=6),
    # also reaches ventilation rumble down to ~60 Hz
    "stronger": dict(depth_db=9, cmin=50, f_lo=45, f_full=90, depth_low_db=6),
}


def dehiss_mb(x, sr, noise, depth_db=6, noise_pctl=None, n=2048, f_lo=900, f_full=2500, cmin=600,
              depth_low_db=None, att=0.03, rel=0.30, chunk_s=60):
    """Expand one channel `x` downward per band, relative to the noise spectrum.

    noise      : a room-only excerpt of the same channel, or None with noise_pctl set.
    noise_pctl : estimate the noise from the quietest moments (percentile x 1.5). Do not use on a
                 source with no room noise: the quietest moments are then music.
    depth_db   : maximum cut; depth_low_db applies below 900 Hz.
    f_lo/f_full: processing fades in from f_lo to full strength at f_full.
    """
    hop = n // 4
    f = np.fft.rfftfreq(n, 1 / sr)
    gmin = 10 ** (-depth_db / 20)
    centers = [c for c in 1000 * 2 ** (np.arange(-15, 15) / 3) if cmin < c < sr / 2 * 0.95]
    lf = np.log2(np.maximum(f, 1))
    lc = np.log2(centers)
    W = np.zeros((len(centers), len(f)))
    for i, c in enumerate(lc):  # triangular log-frequency band weights that sum to 1
        lo = lc[i - 1] if i > 0 else c - 1 / 3
        hi = lc[i + 1] if i < len(lc) - 1 else c + 1 / 3
        W[i] = np.clip(np.minimum((lf - lo) / (c - lo), (hi - lf) / (hi - c)), 0, 1)
    W[0, f < centers[0]] = 1
    W[-1, f > centers[-1]] = 1
    W /= np.maximum(W.sum(0), 1e-9)
    if noise_pctl is None:
        _, _, Zn = stft(noise, sr, nperseg=n, noverlap=n - hop)
        Nb = W @ (np.abs(Zn) ** 2).mean(1)
    else:  # minimum-statistics estimate from the whole signal
        _, _, Zx = stft(x, sr, nperseg=n, noverlap=n - hop)
        Bp = uniform_filter1d(W @ (np.abs(Zx) ** 2), int(0.5 * sr / hop), axis=1)
        Nb = np.percentile(Bp, noise_pctl, axis=1) * 1.5
    a_att = np.exp(-hop / sr / att)
    a_rel = np.exp(-hop / sr / rel)
    w = np.clip((f - f_lo) / (f_full - f_lo), 0, 1)
    out = np.zeros_like(x)
    L = len(x)
    C = int(chunk_s * sr)
    P = int(2 * sr)
    gm = np.full(len(centers), gmin)
    if depth_low_db is not None:
        gm[np.array(centers) < 900] = 10 ** (-depth_low_db / 20)
    for s in range(0, L, C):
        a = max(0, s - P)
        b = min(L, s + C + P)
        _, _, Z = stft(x[a:b], sr, nperseg=n, noverlap=n - hop)
        Pb = W @ (np.abs(Z) ** 2)
        Ps = np.empty_like(Pb)
        st = Pb[:, 0].copy()
        for k in range(Pb.shape[1]):
            p = Pb[:, k]
            al = np.where(p > st, a_att, a_rel)
            st = al * st + (1 - al) * p
            Ps[:, k] = st
        snr = np.maximum(Ps / Nb[:, None] - 1, 0)
        gb = np.maximum(np.sqrt(snr / (1 + snr)), gm[:, None])  # per-band gain
        G = 1 - (1 - W.T @ gb) * w[:, None]  # spread smoothly to bins
        _, y = istft(Z * G, sr, nperseg=n, noverlap=n - hop)
        y = y[:b - a]
        i0 = s - a
        i1 = i0 + min(C, L - s)
        out[s:s + (i1 - i0)] = y[i0:i1]
    return out
