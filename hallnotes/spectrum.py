# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""The spectrogram lane under the waveform: a picture of the part of the recording in view.

What it does: for the seconds from a to b, it draws pitch from bottom to top and time from left to right, brighter
where the sound is louder, sized to the lane's pixels. The page asks for a new picture whenever the view moves or
zooms, so the lane always lines up with the waveform above it.

How the parts fit together:
- `_frames()` reads one short slice of sound for each pixel column. For a short view it reads the span once; for a
  long one (a whole concert) it reads only the slices it needs, so even a recording over 1 GB is never loaded whole.
- `lane()` turns those slices into loudness per pitch, on a musical scale, and colours them.
- `_png()` packs the colours into a PNG, so the lane needs no plotting library.

Known limits:
- One column is one slice of 4096 samples (85 ms at 48 kHz). Zoomed far out, a short noise between two columns can be
  missed; zoom in to see it.
- It shows the original recording, before repairs. The repair card's own spectrogram shows before and after.
- Below about 100 Hz the pitch resolution (about 12 Hz at 48 kHz) is coarse, so low notes look blurred.
"""
import struct
import zlib

import numpy as np
import soundfile as sf

FRAME = 4096           # samples per slice: fine enough in pitch for the low octaves
LOW_HZ = 50.0          # the lane's bottom edge, as in the repair spectrogram
FLOOR_DB, TOP_DB = -100.0, -40.0   # colours run from FLOOR_DB (black) to TOP_DB (palest); chosen by eye on real
                                   # recordings so a hall's noise floor is dark and a quiet beep still shows
READ_WHOLE = 2_000_000  # read a chunk's span in one go when it is at most this many samples (16 MB of stereo), else slice by slice
CHUNK = 256              # columns worked out at a time (see lane)

# The magma palette (dark purple through red to pale yellow), as six anchors that are blended in between.
_MAGMA = np.array([[0, 0, 4], [59, 15, 112], [140, 41, 129], [222, 73, 104], [254, 159, 109], [252, 253, 191]], float)


def _palette(n=256):
    """n colours from the magma anchors, darkest first."""
    pos = np.linspace(0, len(_MAGMA) - 1, n)
    i = np.minimum(pos.astype(int), len(_MAGMA) - 2)
    f = (pos - i)[:, None]
    return (_MAGMA[i] * (1 - f) + _MAGMA[i + 1] * f).round().astype(np.uint8)


PALETTE = _palette()


def _frames(f, starts):
    """One slice of FRAME samples (mono) starting at each of starts (sample indices) in the open file f.

    In plain words: a pixel column stands for a stretch of time; we listen to a short moment in its middle.

    Technically: when the slices span at most READ_WHOLE samples they are read at once and cut out; otherwise each is
    read on its own with a seek, so memory and time grow with the number of slices, not with the length of the view.
    Samples before the start or after the end are zeros. Returns an array len(starts) × FRAME (float32).
    """
    n = f.frames
    out = np.zeros((len(starts), FRAME), np.float32)
    if starts[-1] - starts[0] + FRAME <= READ_WHOLE:
        s0 = max(0, int(starts[0])); s1 = min(n, int(starts[-1]) + FRAME)
        if s1 <= s0:
            return out
        f.seek(s0)
        y = f.read(s1 - s0, dtype="float32", always_2d=True).mean(1)
        for x, s in enumerate(starts):
            lo, hi = max(s, s0), min(s + FRAME, s1)
            if hi > lo:
                out[x, lo - s:hi - s] = y[lo - s0:hi - s0]
    else:
        for x, s in enumerate(starts):
            lo, hi = max(int(s), 0), min(int(s) + FRAME, n)
            if hi > lo:
                f.seek(lo)
                out[x, lo - s:hi - s] = f.read(hi - lo, dtype="float32", always_2d=True).mean(1)
    return out


def lane(path, a, b, w, h, top_hz=16000.0):
    """The lane's picture for a to b seconds, w × h pixels, as PNG bytes.

    In plain words: for each moment, how loud each pitch is, from LOW_HZ at the bottom to top_hz at the top, each octave
    the same height (as on a keyboard). A held note is a horizontal line, a click a vertical one, a cough a cloud.

    Technically: column x shows the slice centred on t_x = a + (x + 0.5)(b - a)/w. Each slice is Hann-windowed and
    Fourier-transformed; the level of a bin is 20·log10(2|X| / Σwindow) dB, so a full-scale sine reads about 0 dB. Rows
    are log-spaced from LOW_HZ to min(top_hz, sr/2); a row takes the loudest bin between its edges
    (np.maximum.reduceat), so a thin line in a high octave isn't averaged away. Levels map linearly from FLOOR_DB to
    TOP_DB onto PALETTE. Columns are worked out CHUNK at a time, so memory stays near 30 MB however wide the picture
    (all at once it was about 180 MB at 1600 columns). Returns PNG bytes (8-bit RGB).
    """
    w, h = int(max(1, min(w, 4000))), int(max(8, min(h, 1000)))
    win = np.hanning(FRAME).astype(np.float32)
    level = np.empty((w, h), np.float32)
    with sf.SoundFile(str(path)) as f:
        sr = f.samplerate
        starts = ((a + (np.arange(w) + 0.5) * (b - a) / w) * sr).astype(np.int64) - FRAME // 2
        top = min(top_hz, sr / 2)
        edges = np.geomspace(LOW_HZ, top, h + 1) * FRAME / sr         # row edges, in bins, bottom to top
        idx = np.clip(np.floor(edges[:-1]).astype(int), 0, FRAME // 2)
        for c in range(0, w, CHUNK):
            frames = _frames(f, starts[c:c + CHUNK])
            mag = np.abs(np.fft.rfft(frames * win, axis=1)) * (2 / win.sum())
            rows = np.maximum.reduceat(20 * np.log10(mag + 1e-12), idx, axis=1)   # columns × h, bottom row first
            level[c:c + CHUNK] = np.clip((rows - FLOOR_DB) / (TOP_DB - FLOOR_DB), 0, 1)
    rgb = PALETTE[(level * 255).astype(int)]                          # w × h × 3
    return _png(rgb.transpose(1, 0, 2)[::-1])                         # h × w × 3, top row first


def _png(rgb):
    """An h × w × 3 uint8 array as PNG bytes (no compression tricks: one zlib stream, no filters)."""
    h, w, _ = rgb.shape
    raw = b"".join(b"\x00" + rgb[y].tobytes() for y in range(h))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
