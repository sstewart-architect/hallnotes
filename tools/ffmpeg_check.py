#!/usr/bin/env python3
# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check that an ffmpeg measures loudness exactly like the reference build, and can export CD WAV and MP3.

    python tools/ffmpeg_check.py [path/to/ffmpeg]        (default: $HALLNOTES_FFMPEG, else ffmpeg on PATH)
    python tools/ffmpeg_check.py --record                (print new reference numbers for REFERENCE)

The loudness gain of every master comes from measure.lufs, so an ffmpeg that measured even 0.1 LU differently
would change the masters. The reference numbers were measured with ffmpeg 9.1 (the evermeet.cx static build the
approved masters' null test passes with); a build from packaging/build_ffmpeg.sh gives the same numbers, and so
reproduces the approved masters to 1 LSB. The release workflow runs this before building the app.
"""
import os
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hallnotes import measure  # noqa: E402

# (integrated LUFS, true peak dBTP, LRA LU) per signal, measured with the reference ffmpeg
REFERENCE = {
    "tone+noise 44100": (-12.5, -9.2, 0.0),
    "dynamic 44100": (-10.8, -1.6, 6.9),
    "tone+noise 48000": (-12.5, -9.3, 0.0),
    "dynamic 48000": (-10.8, -1.7, 6.9),
    "tone+noise 96000": (-12.5, -9.2, 0.0),
    "dynamic 96000": (-10.7, -1.8, 6.9),
    "near full scale 48000": (-0.0, -0.0, 0.0),
    "near silence 48000": (-70.0, -106.6, 0.0),
}


def signals():
    rng = np.random.default_rng(1)
    out = {}
    for sr in (44100, 48000, 96000):
        t = np.arange(int(20 * sr)) / sr
        out[f"tone+noise {sr}"] = (np.stack([0.3 * np.sin(2 * np.pi * 440 * t), 0.2 * np.sin(2 * np.pi * 660 * t)], 1)
                                   + 0.01 * rng.standard_normal((len(t), 2)), sr)
        env = np.where((t % 5) < 2.5, 1.0, 0.05)[:, None]
        out[f"dynamic {sr}"] = (0.5 * rng.standard_normal((len(t), 2)) * env * 0.3, sr)
    t = np.arange(10 * 48000) / 48000
    out["near full scale 48000"] = (np.stack([np.sin(2 * np.pi * 997 * t)] * 2, 1) * 0.999, 48000)
    out["near silence 48000"] = (1e-6 * rng.standard_normal((5 * 48000, 2)), 48000)
    return out


def main(argv):
    record = "--record" in argv
    paths = [a for a in argv if not a.startswith("--")]
    if paths:
        os.environ["HALLNOTES_FFMPEG"] = paths[0]
    measure.ffmpeg.cache_clear()
    print(f"ffmpeg: {measure.ffmpeg()}")
    bad = 0
    for name, (x, sr) in signals().items():
        got = measure.lufs(x, sr)
        if record:
            print(f'    "{name}": {got},')
            continue
        ok = got == REFERENCE[name]
        bad += not ok
        print(f"  {name:24} {got}  {'ok' if ok else f'DIFFERENT, reference {REFERENCE[name]}'}")
    if record:
        return 0
    with tempfile.TemporaryDirectory() as d:     # the exports run and produce what they should
        sr = 48000
        t = np.arange(3 * sr) / sr
        master = os.path.join(d, "m.wav")
        sf.write(master, np.stack([0.3 * np.sin(2 * np.pi * 440 * t)] * 2, 1), sr, subtype="PCM_24")
        cwd = os.getcwd()
        os.chdir(d)
        try:
            files = measure.export(master, "check", title="Title", artist="Artist")
        finally:
            os.chdir(cwd)
        cd = sf.info(os.path.join(d, files[0]))
        mp3_ok = os.path.getsize(os.path.join(d, files[1])) > 10_000
        export_ok = cd.samplerate == 44100 and cd.subtype == "PCM_16" and mp3_ok
        print(f"  exports: CD WAV {cd.samplerate} Hz {cd.subtype}, MP3 {'ok' if mp3_ok else 'MISSING'}")
        bad += not export_ok
    print("ffmpeg matches the reference" if not bad else f"{bad} check(s) failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
