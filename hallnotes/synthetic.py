# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""A synthetic 'live recording', for the tests and for the demo when no recording is given (no real recordings in
the repository).

42 s at 48 kHz, 24-bit stereo: room noise (low rumble and soft hiss, about -58 dBFS), applause at 3-7 s, a melody with
harmonics and vibrato at 9.5-35 s, a click at 15.0 s and a low thump at 21.0 s, and applause again at 37-42 s. The
same seed gives the same samples, which the tests rely on."""
import numpy as np
import soundfile as sf


def make(path, sr=48000, seed=1):
    rng = np.random.default_rng(seed)
    dur = 42.0
    n = int(dur * sr)
    t = np.arange(n) / sr
    # room: low rumble + soft hiss, about -58 dBFS
    room = rng.standard_normal((n, 2))
    from scipy.signal import butter, sosfilt
    room = sosfilt(butter(1, 400, "low", fs=sr, output="sos"), room, axis=0) * 0.004 + room * 0.0004
    x = room.copy()
    # entrance applause 3-7 s: dense random claps
    for c0 in rng.uniform(3.0, 7.0, 400):
        i = int(c0 * sr)
        L = int(0.012 * sr)
        x[i:i + L] += rng.standard_normal((L, 2)) * np.exp(-np.arange(L) / (0.003 * sr))[:, None] * 0.25
    # music 9.5-35 s: a melody with harmonics and vibrato
    notes = [196, 220, 247, 262, 294, 262, 247, 220, 196, 175, 196]
    seg = (35.0 - 9.5) / len(notes)
    for k, f0 in enumerate(notes):
        a = 9.5 + k * seg
        m = (t >= a) & (t < a + seg + 0.4)
        tt = t[m] - a
        env = np.minimum(1, tt / 0.15) * np.exp(-np.maximum(0, tt - seg) / 0.15) * (0.10 + 0.08 * np.sin(k))
        ph = 2 * np.pi * f0 * tt + 0.4 * np.sin(2 * np.pi * 5.5 * tt)
        tone = sum(np.sin(h * ph) / h ** 1.2 for h in range(1, 9)) * env
        x[m, 0] += tone
        x[m, 1] += np.roll(tone, 30) * 0.9
    # a click at 15.0 s and a thump at 21.0 s
    i = int(15.0 * sr)
    x[i:i + 60] += rng.standard_normal((60, 2)) * 0.15
    i = int(21.0 * sr)
    L = int(0.08 * sr)
    x[i:i + L] += (np.sin(2 * np.pi * 70 * np.arange(L) / sr) * np.exp(-np.arange(L) / (0.02 * sr)))[:, None] * 0.3
    # end applause 37-42 s
    for c0 in rng.uniform(37.0, 41.9, 500):
        i = int(c0 * sr)
        L = int(0.012 * sr)
        x[i:i + L] += rng.standard_normal((L, 2)) * np.exp(-np.arange(L) / (0.003 * sr))[:, None] * 0.3
    x = np.clip(x, -1, 1)
    sf.write(path, x, sr, subtype="PCM_24")
    return path


if __name__ == "__main__":
    import sys
    make(sys.argv[1] if len(sys.argv) > 1 else "synthetic-RAW.wav")
