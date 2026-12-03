#!/usr/bin/env python3
# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Null test: render saved settings and compare them with an approved master.

    python tools/null_test.py path/to/*.hallnotes.json [--json report.json]

For each settings file, renders the master in memory (nothing is written next to the RAW, so approved
files are never overwritten), finds the approved `<stem>_master_24bit_*.wav` next to the RAW (or the file
given in the settings' "approved" key), aligns the two by cross-correlation, subtracts, and reports:

- offset: how much later the approved master starts than the render (ms, + = approved is later)
- length difference, sample rate, and the best-fit gain between them (dB)
- residual: RMS and peak of (approved - render) in dBFS, and RMS relative to the master's RMS
- the same residual after removing the best-fit gain, which separates a level offset from a DSP change
- the loudest 1-second residual window, with its RAW time, so you know where to listen

A 24-bit LSB is -138 dBFS. Residual RMS below about -100 dBFS is rounding-level; above -60 dBFS something
in the chain behaves differently.
"""
import argparse
import glob
import json
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import correlate

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hallnotes import pipeline  # noqa: E402

MAX_LAG_S = 5.0     # search this far either way when aligning
VERDICTS = [(-100, "rounding-level match"), (-80, "near match (sub-audible)"),
            (-60, "small difference: inspect"), (None, "DIFFERENT: investigate before changing DSP")]


def db(x):
    return float(20 * np.log10(max(float(x), 1e-12)))


def rms(x):
    return float(np.sqrt(np.mean(np.square(x)))) if x.size else 0.0


def quantize24(y):
    return np.round(np.clip(y, -1, 1 - 2 ** -23) * 2 ** 23) / 2 ** 23


def find_approved(cfg):
    if cfg.get("approved"):
        return Path(cfg["approved"])
    _, stem = pipeline.output_paths(cfg)            # approved masters live next to the RAW, not in exports/
    raw_dir = Path(cfg["src"]).parent
    hits = sorted(glob.glob(str(raw_dir / f"{glob.escape(stem)}_master_24bit_*.wav")))
    return Path(hits[0]) if hits else None


def align(ref, y, sr):
    """Lag (samples) such that ref[n + lag] ~ y[n]. Uses the mono sum over the first 60 s."""
    n = min(len(ref), len(y), int(60 * sr))
    a, b = ref[:n].mean(1), y[:n].mean(1)
    c = correlate(a, b, mode="full", method="fft")
    lags = np.arange(-n + 1, n)
    keep = np.abs(lags) <= int(MAX_LAG_S * sr)
    c, lags = c[keep], lags[keep]
    i = int(np.argmax(np.abs(c)))
    return int(lags[i]), float(np.sign(c[i]))


def compare(cfg_path):
    cfg = json.loads(Path(cfg_path).read_text())
    name = Path(cfg_path).name.replace(".hallnotes.json", "")
    approved = find_approved(cfg)
    if approved is None or not approved.exists():
        return dict(piece=name, error="no approved _master_24bit_ file found next to the RAW")
    t0 = time.time()
    y, sr, rep = pipeline.render(cfg)
    render_s = time.time() - t0
    m, msr = sf.read(str(approved), dtype="float64", always_2d=True)
    m = m[:, :2]
    out = dict(piece=name, approved=approved.name, render_seconds=round(render_s, 1),
               sr_render=sr, sr_approved=msr, len_render_s=round(len(y) / sr, 3),
               len_approved_s=round(len(m) / msr, 3))
    if msr != sr:
        out["error"] = f"sample rates differ ({sr} vs {msr}): render cannot be nulled against this master"
        return out
    y = quantize24(y)
    lag, pol = align(m, y, sr)
    if lag >= 0:
        a, b = m[lag:], y
    else:
        a, b = m, y[-lag:]
    n = min(len(a), len(b))
    a, b = a[:n], b[:n] * pol
    d = a - b
    g = float(np.sum(a * b) / max(np.sum(b * b), 1e-20))       # least-squares gain approved ~ g * render
    d_g = a - g * b
    win = sr
    nw = n // win
    if nw:
        w = np.sqrt(np.mean(np.square(d[:nw * win]).reshape(nw, win, 2), axis=(1, 2)))
        k = int(np.argmax(w))
        t_worst_out = k + (0 if lag >= 0 else -lag / sr)       # seconds in the render's timeline
        worst = dict(rms_dbfs=round(db(w[k]), 1), raw_time_s=round(t_worst_out + rep["offset"], 1))
    else:
        worst = None
    mr = rms(a)
    rd = rms(d)
    out.update(offset_ms=round(lag / sr * 1000, 2), polarity="inverted" if pol < 0 else "same",
               compared_s=round(n / sr, 2), master_rms_dbfs=round(db(mr), 1),
               gain_db=round(db(abs(g)), 3),
               residual_rms_dbfs=round(db(rd), 1), residual_peak_dbfs=round(db(np.abs(d).max()), 1),
               residual_vs_master_db=round(db(rd) - db(mr), 1),
               residual_after_gain_rms_dbfs=round(db(rms(d_g)), 1),
               worst_second=worst, render_lufs=rep["lufs"], render_true_peak=rep["true_peak"])
    out["verdict"] = next(v for thr, v in VERDICTS if thr is None or out["residual_rms_dbfs"] < thr)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("configs", nargs="+")
    ap.add_argument("--json", help="also write the full report here")
    args = ap.parse_args(argv)
    results = []
    for p in args.configs:                       # sequential: full renders are memory-heavy
        print(f"rendering {Path(p).name} ...", flush=True)
        r = compare(p)
        results.append(r)
        if "error" in r:
            print(f"  {r['piece']}: ERROR {r['error']}")
            continue
        print(f"  {r['piece']}: {r['verdict']}\n"
              f"    residual {r['residual_rms_dbfs']} dBFS RMS (peak {r['residual_peak_dbfs']}, "
              f"{r['residual_vs_master_db']} dB vs master), after gain fit {r['residual_after_gain_rms_dbfs']} dBFS\n"
              f"    offset {r['offset_ms']} ms, gain {r['gain_db']} dB, polarity {r['polarity']}, "
              f"length {r['len_render_s']} s vs {r['len_approved_s']} s, render {r['render_seconds']} s\n"
              f"    worst second: {r['worst_second']}", flush=True)
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1))
        print("wrote", args.json)
    return results


if __name__ == "__main__":
    main()
