# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Repairs for short noises in live recordings: coughs, knocks, thuds, clicks, breaths, sneezes.

All repairs run on the RAW audio, before room reduction and reverb (reverb would smear a noise
into a 2-second tail that can no longer be removed). Each repair reads the progressively repaired
signal, so repair neighbouring noises before using their surroundings as reference windows.
"""
import numpy as np
from scipy.signal import stft, istft, butter, sosfiltfilt
from scipy.ndimage import uniform_filter, uniform_filter1d, median_filter, maximum_filter1d

# Presets learned on real concert recordings (see docs/TECHNIQUES.md).
PRESETS = {
    "cough_fill": dict(label="Cough in a quiet passage (fill with room texture)",
                       params=dict(mode="fill", texture="auto", tail=0.5, thr_db=-60, ramp=0.05, refmode="max",
                                   lowcut=20)),
    "knock": dict(label="Knock / dropped object (keeps notes entering under it)",
                  params=dict(mode="fill", refmode="max", lowcut=20, ramp=0.04)),
    "burst": dict(label="Broadband burst over a held note (breath, sniff, rustle)",
                  params=dict(mode="clamp", lowcut=900, refmode="max", ramp=0.03)),
    # Clicks last a few ms: above 300 Hz the analysis window is 5 ms (n=256), not 43 ms, which left each
    # spike of an orchestral click 12 dB above the room. Below 300 Hz a 5 ms window can't tell the notes
    # apart, so a click's thump is repaired with the usual 43 ms window. On the five approved clicks
    # (tools/repair_eval.py) this leaves 4.2 dB on average against 7.9 for n=2048 alone, and no click is
    # more than 3 dB worse than its hand-made repair.
    "click": dict(label="Short click / closely spaced bursts",
                  params=dict(mode="clamp", lowcut=20, thr_db=-60, smooth=[3, 3], refmode="max", ramp=0.03,
                              n=256, hop=32),
                  above_hz=300, low_params=dict(n=2048, hop=256, smooth=[3, 5])),
    "low_thud": dict(label="Low thud under music (repair below 350 Hz only)",
                     params=dict(lowcut=20, n=4096, smooth=[3, 5], refmode="max", ramp=0.04),
                     below_hz=350),
    "pitched": dict(label="Pitched noise over held notes (meow, voiced 'uh')",
                    params=dict(mode="clamp", lowcut=450, refmode="max", ramp=0.03)),
    "room_clamp": dict(label="Clamp everything to the room (sneeze with a voiced part)",
                       params=dict(mode="clamp", thr_db=-60, refmode="max", lowcut=20, smooth=[3, 5], n=4096,
                                   ramp=0.05)),
}


# "Aggressive", for noises a preset leaves audible: reach 0.2 s further each side (coughs and bursts have
# lead-ins and tails) and clamp the whole region to the surrounding level at every frequency, which is what
# finally removed a sneeze with a voiced part (room_clamp): finer frequency detail (n=4096), a less blurred
# decision (smooth 3x5) and slower seams. The reference is the quieter of the two sides at each frequency
# (refmode "min"): with "max", a bright sound just after a cough (a mark tree) set the reference and the cough
# stayed. A note that starts or stops under the noise can be pulled down with it. A preset's band limit
# (low_thud: below 350 Hz) is kept.
AGGRESSIVE = dict(extend_s=0.2, params=dict(mode="clamp", thr_db=-60, lowcut=20, smooth=[3, 5], n=4096, ramp=0.05,
                                            refmode="min"))


def decough(x, sr, events=(), n=2048, hop=256, thr_db=0.0, ramp=0.02, gap=0.015, refmode="min", lowcut=120,
            smooth=(9, 9), texture="pre", mode="fill", windows=None, tail=0.0):
    """Repair short noises in the STFT, one event at a time.

    events  : [(start_s, end_s), ...]. Include lead-ins and tails (coughs are longer than they look).
    refmode : 'max' keeps anything present before OR after the event (notes entering under a noise);
              'min' keeps only what is present on both sides.
    mode    : 'fill' copies real background frames ('texture' = 'pre' or 'post' side);
              'clamp' pulls bins down to the reference spectrum.
    thr_db  : dominance threshold; -60 treats the whole region as noise.
    lowcut  : nothing below this frequency is touched.
    smooth  : (freq_bins, frames) smoothing of the decision; (3, 5) for short clicks and narrow thuds.
    ramp    : crossfade seconds at the event edges; 0.03-0.05 avoids seams.
    windows : explicit ((pre_start, pre_end), (post_start, post_end)) reference windows. They must not
              touch a note entrance.
    texture 'auto' copies from the quieter side above 1 kHz: the side just after a cough often still holds
              its tail, or the next sound.
    tail    : up to this many seconds, extend the event while the level above 1 kHz is still 3 dB over the
              level before it (a cough's tail outlasts what you mark). 0 = use the event as given.
    """
    y = x.copy()
    smooth = tuple(smooth)
    for (a, b) in events:
        if tail:
            b = _tail_end(y, sr, a, b, tail)
        dur = b - a + 2 * ramp
        pre = (a - gap - dur - 0.05, a - gap)
        post = (b + gap, b + gap + (dur + 0.05 if texture in ("post", "auto") else 0.3))
        if windows is not None:
            pre, post = windows
        tex = texture
        if tex == "auto":
            tex = "post" if _hi_level(y, sr, *post) < _hi_level(y, sr, *pre) else "pre"
        s0 = max(0, int((pre[0] - 0.3) * sr))
        s1 = int((post[1] + 0.3) * sr)
        seg = y[s0:s1].copy()
        for c in range(seg.shape[1]):
            f, t, Z = stft(seg[:, c], sr, nperseg=n, noverlap=n - hop)
            t = t + s0 / sr
            M = np.abs(Z)
            kp = np.where((t >= pre[0]) & (t <= pre[1]))[0]
            kq = (t >= post[0]) & (t <= post[1])
            rpre = np.percentile(M[:, kp], 60, axis=1)
            rpost = np.percentile(M[:, kq], 60, axis=1)
            ref = uniform_filter1d(np.minimum(rpre, rpost) if refmode == "min" else np.maximum(rpre, rpost), 5)
            scale = uniform_filter1d(np.minimum(1.0, (rpost + 1e-12) / (rpre + 1e-12)) ** 0.5, 5)
            ke = np.where((t >= a - ramp) & (t <= b + ramp))[0]
            dom = uniform_filter(20 * np.log10((M[:, ke] + 1e-12) / (ref[:, None] + 1e-12)), size=smooth)
            wd = np.clip((dom - thr_db) / 6.0, 0, 1)
            tw = np.clip(np.minimum((t[ke] - (a - ramp)) / ramp, ((b + ramp) - t[ke]) / ramp), 0, 1)
            wd = wd * tw[None, :]
            wd[f < lowcut] = 0
            Z2 = Z.copy()
            if mode == "clamp":
                g = uniform_filter(np.minimum(1.0, ref[:, None] / np.maximum(M[:, ke], 1e-12)), size=(1, 5))
                Z2[:, ke] = Z[:, ke] * (1 - wd + wd * g)
            else:
                kpost = np.where(kq)[0]
                pool = kp if tex == "pre" else kpost
                if len(pool) >= len(ke):
                    src = pool[-len(ke):] if tex == "pre" else pool[:len(ke)]
                else:
                    src = np.resize(pool, len(ke))
                Z2[:, ke] = Z[:, ke] * (1 - wd) + Z[:, src] * scale[:, None] * wd
            _, z = istft(Z2, sr, nperseg=n, noverlap=n - hop)
            z = z[:len(seg)]
            tt = (np.arange(len(z)) + s0) / sr
            ww = np.clip(np.minimum((tt - (a - 2 * ramp)) / ramp, ((b + 2 * ramp) - tt) / ramp), 0, 1)
            y[s0:s0 + len(z), c] = seg[:len(z), c] * (1 - ww) + z * ww
    return y


def _hi_env(x, sr, a, b, n=512, hop=240):
    """Level above 1 kHz (dB, mono) in short frames over [a, b] seconds."""
    s0, s1 = max(0, int(a * sr)), min(len(x), int(b * sr))
    f, t, Z = stft(x[s0:s1].mean(axis=1), sr, nperseg=n, noverlap=n - hop)
    return t + s0 / sr, 10 * np.log10((np.abs(Z[f >= 1000]) ** 2).sum(axis=0) + 1e-20)


def _hi_level(x, sr, a, b):
    return float(np.median(_hi_env(x, sr, a, b)[1]))


def _tail_end(x, sr, a, b, max_s, over_db=3.0):
    """Move the end of an event past its tail: while the level above 1 kHz stays over_db above the level in
    the 0.6 s before it, at most max_s further."""
    t, e = _hi_env(x, sr, a - 0.6, b + max_s)
    ref = np.median(e[t < a - 0.02])
    e = uniform_filter1d(e, 3)
    k = np.where(t >= b)[0]
    for i in k:
        if e[i] <= ref + over_db:
            return float(max(b, t[i]))
    return float(min(b + max_s, len(x) / sr))


def harmonic_clamp(x, sr, region, note_on, pre, post, tone=None, n=4096, hop=256, peak_db=6, dil=3, fmin=60,
                   ramp=0.03, harm_hz=None, width=0.03):
    """Remove an UNPITCHED noise on a real note: protect the note's partials after `note_on`, clamp the rest.

    Caution: a voiced noise (the "choo" of a sneeze) has partials of its own that look like a note.
    Check a narrowband spectrogram: voice bands are thick and glide; instrument partials are thin and steady.
    """
    a, b = region
    s0 = int((pre[0] - 0.3) * sr)
    s1 = int((post[1] + 0.3) * sr)
    y = x.copy()
    seg = x[s0:s1]
    for c in range(x.shape[1]):
        f, t, Z = stft(seg[:, c], sr, nperseg=n, noverlap=n - hop)
        t = t + s0 / sr
        M = np.abs(Z)
        ref = np.maximum(np.percentile(M[:, (t >= pre[0]) & (t <= pre[1])], 60, 1),
                         np.percentile(M[:, (t >= post[0]) & (t <= post[1])], 60, 1))
        ref = uniform_filter1d(ref, 5)
        if harm_hz is not None:
            harm = np.zeros(len(f), bool)
            for h in harm_hz:
                harm |= np.abs(f - h) <= max(12, width * h)
        else:
            med = 20 * np.log10(np.median(M[:, (t >= tone[0]) & (t <= tone[1])], 1) + 1e-12)
            harm = maximum_filter1d((med - median_filter(med, 31)) > peak_db, 2 * dil + 1)
        ke = (t >= a - ramp) & (t <= b + ramp)
        g = np.minimum(1, ref[:, None] / np.maximum(M[:, ke], 1e-12))
        g[harm[:, None] & (t[ke] >= note_on)[None, :]] = 1
        g[f < fmin] = 1
        tw = np.clip(np.minimum((t[ke] - (a - ramp)) / ramp, ((b + ramp) - t[ke]) / ramp), 0, 1)
        g = uniform_filter1d(1 - (1 - g) * tw[None, :], 5, axis=1)
        Z2 = Z.copy()
        Z2[:, ke] *= g
        _, z = istft(Z2, sr, nperseg=n, noverlap=n - hop)
        z = z[:len(seg)]
        tt = (np.arange(len(z)) + s0) / sr
        ww = np.clip(np.minimum((tt - (a - 2 * ramp)) / ramp, ((b + 2 * ramp) - tt) / ramp), 0, 1)
        y[s0:s0 + len(z), c] = seg[:len(z), c] * (1 - ww) + z * ww
    return y


def band_limit(x, repaired, sr, below_hz=None, above_hz=None):
    """Keep a repair's change only below/above a frequency: x + filter(repaired - x).

    Used for low thuds under music: a full-band repair also pulled the music above 300 Hz down ~4 dB.
    """
    d = repaired - x
    if below_hz:
        d = sosfiltfilt(butter(4, below_hz, "low", fs=sr, output="sos"), d, axis=0)
    if above_hz:
        d = sosfiltfilt(butter(4, above_hz, "high", fs=sr, output="sos"), d, axis=0)
    return x + d


def apply_repair(x, sr, entry):
    """Apply one JSON repair entry.

    {"kind": "decough", "preset": "burst", "events": [[48.46, 48.70]], "params": {...}, "windows": [[a,b],[c,d]],
     "below_hz": 350, "aggressive": false}
    {"kind": "harmonic_clamp", "params": {"region": [..], "note_on": .., "pre": [..], "post": [..], ...}}
    """
    if not entry.get("enabled", True):
        return x
    kind = entry.get("kind", "decough")
    if kind == "harmonic_clamp":
        return harmonic_clamp(x, sr, **entry["params"])
    preset = PRESETS.get(entry.get("preset"), {})
    params = dict(preset.get("params", {}))
    params.update(entry.get("params", {}))
    if entry.get("windows"):
        params["windows"] = tuple(tuple(w) for w in entry["windows"])
    events = [tuple(e) for e in entry["events"]]
    if entry.get("aggressive"):
        short = {k: params[k] for k in ("n", "hop", "smooth") if k in params} if params.get("n", 2048) < 2048 else {}
        params.update(AGGRESSIVE["params"])
        params.update(short)   # a click preset keeps its short window: a long one lets the spikes through
        ext = AGGRESSIVE["extend_s"]
        events = [(max(0.0, a - ext), min(len(x) / sr, b + ext)) for a, b in events]
    y = decough(x, sr, events=events, **params)
    below = entry.get("below_hz", preset.get("below_hz"))
    above = entry.get("above_hz", preset.get("above_hz"))
    if below or above:
        y = band_limit(x, y, sr, below, above)
    low = entry.get("low_params", preset.get("low_params"))
    if above and low is not None:
        # below `above`, repair again with the settings for that band (a click's thump needs a longer window)
        lp = dict(params)
        lp.update(low)
        y = y + band_limit(x, decough(x, sr, events=events, **lp), sr, above, None) - x
    return y
