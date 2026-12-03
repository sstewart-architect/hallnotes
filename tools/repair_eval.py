#!/usr/bin/env python3
# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Score the repair presets against noises that were repaired by hand and approved.

    python tools/repair_eval.py private/configs/*.hallnotes.json [--truth private/noise_truth.json]
        [--alt 'click:old={"params": {"n": 2048, "hop": 256, "smooth": [3, 5]}, "above_hz": null}'] [--kind click]

Each repaired event in a settings file is a case: the approved repair (the settings file's own entry, with
its reference windows) is compared with the preset for that kind of noise at the same times, as the app
would run it, and with any --alt variants of a preset. The kind comes from the repair's "note" (click, cough,
rustle, thud...), or from "kinds" in the truth file, which can also add cases for recordings without a
settings file:

    {"recordings/.../piece-RAW.wav": {"repairs": [{"kind": "click", "events": [[125.88, 126.06]]}],
                                      "kinds": {"0.53": "rustle"}}}

Two numbers per repair, from band levels in 2 ms frames (80-300 Hz, 0.3-1.5, 1.5-5, 5-12 kHz):
  left  how far the noise still stands above its surroundings (dB, worst band the noise raised by 6 dB or more;
        about 0 means gone)
  cut   how much the repair lowered the bands the noise did not raise, where the music is (dB, worst band)
A preset is flagged (!) where it leaves 3 dB more than the approved repair, or cuts 3 dB more music.
Change a preset only if the change is no worse on any case of its kind. Run it after changing PRESETS,
AGGRESSIVE or decough.
"""
import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import stft

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hallnotes.dsp.repair import PRESETS, apply_repair  # noqa: E402

BANDS = [(80, 300), (300, 1500), (1500, 5000), (5000, 12000)]
PAD = 3.0          # seconds read either side of an event
NOISE_RISE = 6.0   # a band the noise raised by this much counts as a noise band
FLAG_DB = 3.0

# kind (word in the repair's note) -> preset the app would use for it
KIND_PRESET = [("sneeze", "room_clamp"), ("meow", "pitched"), ("cough", "cough_fill"), ("lead-in", "cough_fill"),
               ("thud", "low_thud"), ("bump", "knock"), ("knock", "knock"), ("click", "click"),
               ("tick", "click"), ("blip", "click"), ("rustle", "burst"), ("burst", "burst"), ("breath", "burst"),
               ("sniff", "burst")]


def kind_of(note):
    note = (note or "").lower()
    for word, _ in KIND_PRESET:
        if re.search(rf"\b{re.escape(word)}", note):
            return word
    return None


def preset_for(kind):
    return dict(KIND_PRESET).get(kind)


def shifted(entry, off):
    e = json.loads(json.dumps(entry))
    e["events"] = [[a - off, b - off] for a, b in e["events"]]
    if e.get("windows"):
        e["windows"] = [[a - off, b - off] for a, b in e["windows"]]
    return e


def band_env(x, sr, off):
    f, t, Z = stft(x.mean(axis=1), sr, nperseg=512, noverlap=512 - 96)
    P = np.abs(Z) ** 2
    E = np.array([10 * np.log10(P[(f >= lo) & (f < hi)].sum(0) + 1e-20) for lo, hi in BANDS])
    return t + off, E


def measure(raw, rep, sr, off, ev, sur):
    """left (dB above surroundings, noise bands) and cut (dB lowered, other bands) for one event."""
    t, R = band_env(raw, sr, off)
    _, Y = band_env(rep, sr, off)
    k = (t >= ev[0]) & (t <= ev[1])
    s = np.zeros_like(t, bool)
    for a, b in sur:
        s |= (t >= a) & (t <= b)
    smooth = lambda v: np.convolve(v, np.ones(3) / 3, mode="same")
    base = np.median(R[:, s], axis=1)
    rise = np.array([smooth(R[i])[k].max() for i in range(len(BANDS))]) - base
    noise = rise >= NOISE_RISE
    left = np.array([smooth(Y[i])[k].max() for i in range(len(BANDS))]) - base
    p = lambda M: 10 * np.log10(np.mean(10 ** (M[:, k] / 10), axis=1))
    cut = p(R) - p(Y)
    return (float(left[noise].max()) if noise.any() else None,
            float(cut[~noise].max()) if (~noise).any() else 0.0, float(rise.max()))


def cases_from(configs, truth):
    cases = []
    for p in configs:
        c = json.loads(Path(p).read_text())
        src = str(Path(c["src"]).expanduser())
        for r in c.get("repairs", []):
            for ev in r.get("events", []):
                cases.append(dict(src=src, event=ev, approved=dict(r, events=[ev]), note=r.get("note", ""),
                                  kind=kind_of(r.get("note"))))
    for src, t in (truth or {}).items():
        s = str(Path(src).expanduser() if src.startswith(("/", "~")) else Path.home() / src)
        for r in t.get("repairs", []):
            for ev in r["events"]:
                cases.append(dict(src=s, event=ev, approved=r.get("approved"), note=r.get("note", r["kind"]),
                                  kind=r["kind"]))
        for c in cases:
            if c["src"] == s and f"{c['event'][0]:g}" in t.get("kinds", {}):
                c["kind"] = t["kinds"][f"{c['event'][0]:g}"]
    return cases


def fmt(m, ref=None):
    if m is None:
        return f"{'-':>13}"
    left, cut, _ = m
    flag = ""
    if ref is not None and ref[0] is not None and left is not None and (
            left > ref[0] + FLAG_DB or cut > ref[1] + FLAG_DB):
        flag = "!"
    return f"{'' if left is None else f'{left:5.1f}':>6} {cut:5.1f}{flag:1}"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("configs", nargs="*")
    ap.add_argument("--truth", help="JSON file with extra cases and kinds (see above)")
    ap.add_argument("--alt", action="append", default=[],
                    help="PRESET:NAME=JSON, a variant of a preset to compare (params, above_hz, below_hz, aggressive)")
    ap.add_argument("--kind", help="only cases of this kind (click, cough, rustle...) or preset")
    args = ap.parse_args(argv)
    truth = json.loads(Path(args.truth).read_text()) if args.truth else None
    cases = cases_from(args.configs, truth)
    alts = []
    for a in args.alt:
        head, js = a.split("=", 1)
        pre, name = head.split(":", 1)
        alts.append((pre, name, json.loads(js)))
    if args.kind:
        cases = [c for c in cases if args.kind in (c["kind"], preset_for(c["kind"]))]

    names = ["approved", "preset"] + [f"{p}:{n}" for p, n, _ in alts]
    print(f"{'recording':26} {'time':>8}  {'kind':8} {'preset':10} {'rise':>5} " +
          " ".join(f"{n[:13]:>13}" for n in names))
    print(f"{'':62}" + " ".join(f"{'left   cut':>13}" for _ in names))
    summary = {}
    cache = {}
    for c in sorted(cases, key=lambda c: (preset_for(c["kind"]) or "", c["src"], c["event"][0])):
        ev, pre = c["event"], preset_for(c["kind"])
        if c["src"] not in cache:
            cache = {c["src"]: sf.info(c["src"])}
        info = cache[c["src"]]
        off = max(0.0, ev[0] - PAD)
        x, sr = sf.read(c["src"], start=int(off * info.samplerate),
                        stop=min(info.frames, int((ev[1] + PAD) * info.samplerate)), always_2d=True, dtype="float64")
        x = x[:, :2] if x.shape[1] > 1 else np.repeat(x, 2, axis=1)
        a = c["approved"]
        if a and a.get("windows"):
            sur = a["windows"]
        else:
            sur = [(ev[0] - 0.45, ev[0] - 0.05), (ev[1] + 0.05, ev[1] + 0.45)]
        run = lambda entry: measure(x, apply_repair(x, sr, shifted(entry, off)), sr, off, ev, sur)
        res = {"approved": run(a) if a else None}
        res["preset"] = run({"preset": pre, "events": [ev]}) if pre else None
        for p, n, js in alts:
            if p == pre:
                res[f"{p}:{n}"] = run(dict({"preset": p, "events": [ev]}, **js))
        rise = measure(x, x, sr, off, ev, sur)[2]
        print(f"{Path(c['src']).stem[:26]:26} {ev[0]:8.2f}  {(c['kind'] or '?'):8} {(pre or '-'):10} {rise:5.1f} " +
              " ".join(fmt(res.get(n), res["approved"] if n != "approved" else None) for n in names))
        for n in names[1:]:
            m = res.get(n)
            if m and m[0] is not None:
                d = summary.setdefault((pre, n), [])
                ref = res["approved"]
                d.append((m[0], m[1], ref is not None and ref[0] is not None and
                          (m[0] > ref[0] + FLAG_DB or m[1] > ref[1] + FLAG_DB)))
    print("\nby preset: cases, mean left, worst left, mean cut, flagged (worse than approved by 3 dB)")
    for (pre, n), d in sorted(summary.items(), key=lambda kv: (kv[0][0] or "", kv[0][1])):
        L = [v[0] for v in d]
        C = [v[1] for v in d]
        print(f"  {pre or '-':10} {n:14} {len(d):3}  {np.mean(L):5.1f}  {max(L):5.1f}  {np.mean(C):5.1f}  "
              f"{sum(v[2] for v in d)}")


if __name__ == "__main__":
    main()
