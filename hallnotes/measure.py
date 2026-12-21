# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Measurements (EBU R128 via ffmpeg) and export of deliverables."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfiltfilt


@lru_cache(maxsize=1)
def ffmpeg():
    """The ffmpeg to run: $HALLNOTES_FFMPEG if set, the copy bundled inside the Mac app, else ffmpeg on PATH."""
    if os.environ.get("HALLNOTES_FFMPEG"):
        return os.environ["HALLNOTES_FFMPEG"]
    if getattr(sys, "frozen", False):
        bundled = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)) / "ffmpeg"
        if bundled.exists():
            return str(bundled)
    return "ffmpeg"


def require_ffmpeg():
    """Return the ffmpeg command if available, otherwise raise RuntimeError with install instructions."""
    exe = ffmpeg()
    if os.path.sep in exe or (os.path.altsep and os.path.altsep in exe):
        found = os.path.isfile(exe)
    else:
        found = shutil.which(exe) is not None
    if not found and os.environ.get("HALLNOTES_FFMPEG"):
        raise RuntimeError(f"HALLNOTES_FFMPEG is set to {exe}, but there is no ffmpeg there. Correct it, or unset it to "
                           "use the ffmpeg on your PATH.")
    if not found:
        raise RuntimeError(
            "ffmpeg was not found on your PATH. Hallnotes needs ffmpeg for loudness measurement and MP3 export.\n"
            "Install it with:\n"
            "  macOS:   brew install ffmpeg\n"
            "  Linux:   sudo apt install ffmpeg   (or your distro's package manager)\n"
            "  Windows: winget install Gyan.FFmpeg\n"
            "Or set HALLNOTES_FFMPEG to the ffmpeg executable path."
        )
    return exe


def lufs(x, sr):
    """Integrated loudness (LUFS), true peak (dBTP), loudness range (LU), measured by ffmpeg ebur128."""
    tmp = temp_wav(x, sr)
    try:
        return measure_file(tmp)
    finally:
        os.remove(tmp)


def measure_file(path):
    """lufs() for a file as it is: a WAV, or an MP3 as a player decodes it. Returns (LUFS, dBTP, LU).

    The ffmpeg inside the Mac app reads only WAV (packaging/build_ffmpeg.sh), so anything else is decoded by
    soundfile first, which also opens MP3 recordings in the app, and measured from a temporary WAV."""
    if Path(path).suffix.lower() != ".wav":
        x, sr = sf.read(str(path), dtype="float64", always_2d=True)
        return lufs(x, sr)
    o = subprocess.run([ffmpeg(), "-hide_banner", "-nostats", "-i", str(path), "-af",
                        "ebur128=peak=true:framelog=quiet", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    if "LUFS" not in o:
        raise RuntimeError(f"ffmpeg could not measure {Path(path).name}: {o.strip().splitlines()[-1] if o.strip() else 'no output'}")
    I = float(re.findall(r"I:\s+(-?[\d.]+|-inf) LUFS", o)[-1].replace("-inf", "-120"))
    TP = float(re.findall(r"Peak:\s+(-?[\d.]+|-inf) dBFS", o)[-1].replace("-inf", "-120"))
    LRA = float(re.findall(r"LRA:\s+([\d.]+) LU", o)[-1])
    return I, TP, LRA


def band_envelopes(x, sr, t0, t1, bands=((40, 150), (150, 400), (400, 1000), (1000, 2500), (2500, 6000), (6000, 16000)),
                   step=0.02):
    """20 ms band envelopes (dB) of a mono mix between t0 and t1: {"lo-hi": [dB, ...]}.
    Compare original vs repaired: the event should fall within its surroundings' range."""
    h = int(sr * step)
    seg = np.asarray(x)[max(0, int(t0 * sr)):int(t1 * sr)].mean(1)
    out = {}
    for lo, hi in bands:
        if hi >= sr / 2:
            continue
        b = sosfiltfilt(butter(4, [lo, hi], "band", fs=sr, output="sos"), seg)
        out[f"{lo}-{hi}"] = [round(float(20 * np.log10(np.sqrt((b[i:i + h] ** 2).mean()) + 1e-12)), 1)
                             for i in range(0, len(b) - h, h)]
    return out


def temp_wav(x, sr):
    """x written to a temporary 32-bit float WAV (one per call, so calls can run in parallel). Returns its path."""
    fd, tmp = tempfile.mkstemp(suffix=".wav", prefix="hallnotes_tmp_")
    os.close(fd)
    sf.write(tmp, np.asarray(x, dtype=np.float32), sr, subtype="FLOAT")
    return tmp


def resample(x, sr, to):
    """x at the sample rate `to`, by ffmpeg's resampler (the one the CD WAV has always been made with)."""
    if sr == to:
        return np.asarray(x, dtype=np.float64)
    src, dst = temp_wav(x, sr), temp_wav(np.zeros((1, 2)), to)
    try:
        subprocess.run([ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-af", f"aresample={to}",
                        "-c:a", "pcm_f32le", dst], check=True)
        return sf.read(dst, dtype="float64", always_2d=True)[0]
    finally:
        os.remove(src)
        os.remove(dst)


def write_cd(x, path):
    """x, already at 44.1 kHz, as a 16-bit WAV with TPDF (triangular) dither."""
    tmp = temp_wav(x, 44100)
    try:
        subprocess.run([ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", tmp, "-af",
                        "aresample=osf=s16:dither_method=triangular", "-c:a", "pcm_s16le", str(path)], check=True)
    finally:
        os.remove(tmp)


def write_mp3(wav_path, mp3_path, title="", artist="", bitrate="320k"):
    cmd = [ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-i", wav_path, "-c:a", "libmp3lame", "-b:a", bitrate,
           "-ar", "44100"]
    if title:
        cmd += ["-metadata", f"title={title}"]
    if artist:
        cmd += ["-metadata", f"artist={artist}"]
    subprocess.run(cmd + [mp3_path], check=True)


def export(master_wav, stem, title="", artist="", cd=True, mp3=True):
    """From the 24-bit master write <stem>_CD_16bit_44k.wav (TPDF dither) and a tagged <stem>_320k.mp3, as they are.
    Returns the files written from it (the CD WAV and MP3, as chosen). tools/ffmpeg_check.py uses it to see that an
    ffmpeg can make both; the app's exports also limit them again (pipeline.master_and_export)."""
    out = []
    if cd:
        out.append(f"{stem}_CD_16bit_44k.wav")
        x, sr = sf.read(master_wav, dtype="float64", always_2d=True)
        write_cd(resample(x, sr, 44100), out[-1])
    if mp3:
        out.append(f"{stem}_320k.mp3")
        write_mp3(master_wav, out[-1], title, artist)
    return out
