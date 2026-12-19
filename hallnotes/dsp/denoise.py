# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Room-noise / hiss reduction: a slow multiband downward expander on 1/3-octave bands.

In plain words: imagine a row of volume knobs, each for its own small range of pitch. We first learn how loud the
empty room is in each range. While the music is well above that, a knob stays up. When only the room is left, it is
turned down, gently and never all the way, so the hall gets quieter without vanishing. The knobs move slowly, because
fast ones are heard as a watery, flickering sound.

Technically: the power in each 1/3-octave band is followed by an envelope (fast up, slow down) and compared with the
noise power in that band. The band's gain is sqrt(1 - noise / power), limited to a maximum cut, and is spread smoothly
over the STFT bins. What that gain does, before the limit:
  level over the noise    1 dB    3 dB    6 dB    10 dB    20 dB
  gain                   -6.9    -3.0    -1.3     -0.5      0.0 dB

Why bands and not bins: per-bin spectral gating (Wiener, noisereduce) flickers between notes and
gaps and sounds "underwater" on acoustic instruments. Band gains that move slowly (30 ms attack,
300 ms release) do not flicker. Measured, they add about 0.05 dB of wobble from frame to frame, against about 1.5 dB for
the per-bin method (docs/TECHNIQUES.md).

Known limits, for anyone looking for something to improve:
  - The noise is assumed to stay the same. A fan that starts halfway is not followed.
  - The room sits right at the noise estimate, so a larger maximum cut changes little. Raising the estimate does more:
    that is what over_db does for a quiet opening (see pipeline.stage_clean).
  - At 88.2 and 96 kHz the frames are half as long in time as at 44.1 and 48 kHz, with bins twice as far apart, so the
    low bands are followed less precisely (see _frame_length).
  - The channels are processed separately, so the stereo image of the room can move a little while gains change.

Changing this file? If the sound is meant to stay the same, run the null test (see CLAUDE.md). If it is meant to change,
see "Changes to the sound" in CONTRIBUTING.md.
"""
import numpy as np
from scipy.signal import stft, istft
from scipy.ndimage import uniform_filter1d

# The two strengths in the app; the values are arguments of dehiss_mb.
PRESETS = {
    # processes only above ~900 Hz
    "light": dict(depth_db=6),
    # also reaches ventilation rumble down to ~60 Hz
    "stronger": dict(depth_db=9, cmin=50, f_lo=45, f_full=90, depth_low_db=6),
}


def _frame_length(sr):
    """The STFT frame length in samples for a sample rate.

    In plain words: a short slice of sound can't tell low pitches apart. The higher the sample rate, the more samples a
    slice needs to last equally long.

    Technically: 2048 up to 96 kHz, the length the presets were made with. Above that, 2048 times the power of two nearest
    to sr / 48000, so that 176.4 and 192 kHz get 8192: the same 43-46 ms, and bins 22-23 Hz apart, as at 44.1 and 48 kHz.
    """
    return 2048 if sr <= 96000 else 2048 * 2 ** int(round(np.log2(sr / 48000)))


def dehiss_mb(x, sr, noise, depth_db=6, noise_pctl=None, n=None, f_lo=900, f_full=2500, cmin=600,
              depth_low_db=None, att=0.03, rel=0.30, chunk_s=60):
    """Turn the room down in one channel `x`, band by band, where the music doesn't cover it.

    In plain words:
      1. divide the pitches into bands
      2. learn how loud the room is in each, from a moment with only the room
      3. follow how loud each band is through the piece: quick to notice a note, slow to let go, so that the end of a
         note isn't cut off
      4. turn a band down when it falls to the level of the room
    Low pitches can be left alone, because music and rumble are hard to tell apart there.

    Technically: the bands are centred on 1000 * 2^(k/3) Hz and overlap as triangles on a logarithmic frequency scale that
    add up to 1 (W). att and rel are the time constants of a one-pole follower on band power. The bands' gains are spread
    over the bins with the same triangles, and phase is kept. Returns the processed channel, as long as x.

    noise      : a room-only excerpt of the same channel, or None with noise_pctl set.
    noise_pctl : estimate the noise from the quietest moments (percentile x 1.5, which is
                 +1.8 dB, because the quietest moments lie below the average noise). Do not use on a
                 source with no room noise: the quietest moments are then music. Digital silence (samples that
                 are exactly 0, such as padding added by an editor) is left out: it isn't the room.
    depth_db   : maximum cut; depth_low_db applies below 900 Hz.
    f_lo/f_full: processing fades in from f_lo to full strength at f_full.
    cmin       : the lowest band is the first one centred above this, in Hz.
    n          : STFT frame length in samples, or None to choose it from the sample rate (_frame_length); frames are a quarter of it apart.
    chunk_s    : the piece is processed in chunks of this many seconds to save memory. Each also reads 2 s either side, so
                 that the follower has settled by the time its part of the chunk starts.
    """
    # 1. the bands
    n = n or _frame_length(sr)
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
    used = W.any(1)  # a band too narrow to hold a bin measures nothing: leave it out (only with your own n or cmin)
    W, centers = W[used], np.array(centers)[used]
    W /= np.maximum(W.sum(0), 1e-9)
    # 2. the room's power in each band
    if noise_pctl is None:
        _, _, Zn = stft(noise, sr, nperseg=n, noverlap=n - hop)
        Nb = W @ (np.abs(Zn) ** 2).mean(1)
    else:  # minimum-statistics estimate from the whole signal
        _, _, Zx = stft(x, sr, nperseg=n, noverlap=n - hop)
        Bp = uniform_filter1d(W @ (np.abs(Zx) ** 2), int(0.5 * sr / hop), axis=1)
        sound = Zx.any(0)  # the frames that aren't digital silence
        Nb = np.percentile(Bp[:, sound] if sound.any() else Bp, noise_pctl, axis=1) * 1.5
    Nb = np.maximum(Nb, 1e-30)  # no noise at all (a silent channel or room sample): never divide by 0
    # how much of the old value the follower keeps at each frame, when the level rises and when it falls
    a_att = np.exp(-hop / sr / att)
    a_rel = np.exp(-hop / sr / rel)
    # how much of the processing applies at each frequency
    w = np.clip((f - f_lo) / (f_full - f_lo), 0, 1)
    out = np.zeros_like(x)
    L = len(x)
    C = int(chunk_s * sr)
    P = int(2 * sr)
    # the lowest gain allowed in each band
    gm = np.full(len(centers), gmin)
    if depth_low_db is not None:
        gm[centers < 900] = 10 ** (-depth_low_db / 20)
    for s in range(0, L, C):
        a = max(0, s - P)
        b = min(L, s + C + P)
        _, _, Z = stft(x[a:b], sr, nperseg=n, noverlap=n - hop)
        Pb = W @ (np.abs(Z) ** 2)
        # 3. follow the level of each band
        Ps = np.empty_like(Pb)
        st = Pb[:, 0].copy()
        for k in range(Pb.shape[1]):
            p = Pb[:, k]
            al = np.where(p > st, a_att, a_rel)
            st = al * st + (1 - al) * p
            Ps[:, k] = st
        # 4. the gain: snr is the music's power over the room's, and snr / (1 + snr) the music's share of the total
        snr = np.maximum(Ps / Nb[:, None] - 1, 0)
        gb = np.maximum(np.sqrt(snr / (1 + snr)), gm[:, None])  # per-band gain
        G = 1 - (1 - W.T @ gb) * w[:, None]  # spread smoothly to bins
        _, y = istft(Z * G, sr, nperseg=n, noverlap=n - hop)
        y = y[:b - a]
        i0 = s - a
        i1 = i0 + min(C, L - s)
        out[s:s + (i1 - i0)] = y[i0:i1]
    return out
