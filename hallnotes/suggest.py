# SPDX-License-Identifier: GPL-3.0-or-later
"""Which repair preset to suggest for each noise in the Noises list (its "Repair as ..." button).

In plain words: the noise detector already says what a noise may be (a thump, a click, a sniff, a cough). For a thump,
a click or a sniff the preset that suits it is clear, so that one is suggested. A cough and a rustle look the same to
the detector but want different repairs, so both likely presets are tried on that noise and the one that removes more
of it without taking music with it is suggested. Where nothing worked well on noises repaired by hand, nothing is
suggested and the reason is given, so you choose and listen.

How it fits together:
  measure_repair   how much of a noise a repair left, and how much music it took (also used by tools/repair_eval.py)
  suggest          one noise: a preset and the reason, or no preset and the reason
  suggest_all      every listed noise, measuring at most SUGGEST["measure_n"] of them

Known limits, for anyone looking for something to improve:
  - The measurement compares band levels; it can't hear the artifacts a fill or a clamp can leave over held notes, so
    a suggestion is a starting point to listen to, as every guess is.
  - Tuned on 35 noises repaired by hand in five recordings (tools/repair_eval.py's cases). There, by ear, Cough fill
    suited a cough over music and Click a rustle, and the measurement agreed on both; for bursts and for rustles in
    silence no preset sounded good, so they get no suggestion.
  - Pitched noises (beeps, a voiced "uh") are not told apart by the detector, so Pitched and Clamp to the room are never
    suggested.
"""
import numpy as np
from scipy.signal import stft

from .dsp.repair import apply_repair

# Bands the repair is measured in (Hz), how far a band must rise to count as part of the noise (dB), and when a
# suggestion is given:
#   cut_db     a tried preset may change the music (the bands the noise didn't raise) by at most this much (dB), up or
#              down: a fill can also make it louder
#   pad_s      the repair made from a noise reaches this far past it on each side, as Add repair does (app.js)
#   measure_n  only the likeliest noises are measured (rank up to this); the rest say so. Each takes a few tenths of
#              a second, and the list shows 15 at first.
REPAIR_BANDS = [(80, 300), (300, 1500), (1500, 5000), (5000, 12000)]
NOISE_RISE = 6.0
SUGGEST = dict(cut_db=1.0, pad_s=0.05, measure_n=60)

def _band_env(x, sr, off):
    """Band levels in about 2 ms steps: (times in seconds, levels in dB, one row per band)."""
    f, t, Z = stft(x.mean(axis=1), sr, nperseg=512, noverlap=512 - 96)
    P = np.abs(Z) ** 2
    E = np.array([10 * np.log10(P[(f >= lo) & (f < hi)].sum(0) + 1e-20) for lo, hi in REPAIR_BANDS])
    return t + off, E


def measure_repair(raw, rep, sr, off, ev, sur):
    """How well a repair worked on one noise: (left, cut, rise).

    In plain words: how far the noise still stands out from the sound around it after the repair (about 0 means gone),
    and how much quieter the repair made the rest of the sound at that moment, where the music is.

    Technically: band levels (REPAIR_BANDS) from a 512-sample STFT with a 96-sample hop, smoothed over 3 frames. raw
    and rep start at off seconds; ev is the noise (start, end) and sur the surroundings, a list of (start, end), all in
    seconds of the recording. A band the noise raised by NOISE_RISE dB or more over the surroundings' median is a noise
    band. left is the worst noise band's peak in ev after the repair, over that median (None if no band rose); cut the
    largest drop in mean power over ev of the other bands (0 if there are none); rise the noise's largest rise.
    """
    t, R = _band_env(raw, sr, off)
    _, Y = _band_env(rep, sr, off)
    k = (t >= ev[0]) & (t <= ev[1])
    s = np.zeros_like(t, bool)
    for a, b in sur:
        s |= (t >= a) & (t <= b)
    smooth = lambda v: np.convolve(v, np.ones(3) / 3, mode="same")
    base = np.median(R[:, s], axis=1)
    rise = np.array([smooth(R[i])[k].max() for i in range(len(REPAIR_BANDS))]) - base
    noise = rise >= NOISE_RISE
    left = np.array([smooth(Y[i])[k].max() for i in range(len(REPAIR_BANDS))]) - base
    p = lambda M: 10 * np.log10(np.mean(10 ** (M[:, k] / 10), axis=1))
    cut = p(R) - p(Y)
    return (float(left[noise].max()) if noise.any() else None,
            float(cut[~noise].max()) if (~noise).any() else 0.0, float(rise.max()))


def _try(x, sr, c, presets):
    """Each preset's (left, cut) on candidate c, from a short excerpt around it, as Add repair would make it."""
    pad = SUGGEST["pad_s"]
    a, b = c["t0"] - pad, c["t1"] + pad
    reach = 2 * (b - a) + 1.0          # enough for the preset's windows beside the noise and the measured surroundings
    i0, i1 = max(0, int((a - reach) * sr)), min(len(x), int((b + reach) * sr))
    seg, off = x[i0:i1], i0 / sr
    sur = [(a - 0.45, a - 0.05), (b + 0.05, b + 0.45)]
    out = {}
    for p in presets:
        y = apply_repair(seg, sr, {"preset": p, "events": [[a - off, b - off]]})
        out[p] = measure_repair(seg, y, sr, off, (a, b), sur)[:2]
    return out


def suggest(x, sr, c, measure=True):
    """The preset to suggest for one noise candidate (from analysis.noise_candidates): {"preset", "why"}, with preset
    None when none is suggested.

    In plain words: follows the detector's guess where the right preset is clear; for a cough or rustle, tries Cough
    fill and Click and keeps the one that leaves less of the noise, as long as it leaves the music as it was.

    Technically: a guess ending in "may be a note entering", or an accent, gets none. A thump gets low_thud, a sniff
    sniff, a click click. "cough or rustle" runs cough_fill and click on the excerpt (_try) and keeps, of those whose cut
    is at most SUGGEST["cut_db"] either way, the one with the smaller left; with measure False (beyond measure_n) it gets none.
    "burst or click" gets none.
    """
    g = c.get("guess", "")
    if "note entering" in g:
        return {"preset": None, "why": "the level stays up after it, so it may be a note: listen, then choose a preset"}
    if g.startswith("likely a strong accent"):
        return {"preset": None, "why": "it coincides with a loud peak, so it is likely part of the music"}
    if g.startswith("thump"):
        return {"preset": "low_thud", "why": "mostly 30-150 Hz: Low thud repairs below 350 Hz only"}
    if g.startswith("sniff"):
        return {"preset": "sniff", "why": "a soft hiss at the very top: Sniff or breath rebuilds the highs"}
    if g.startswith("click"):
        return {"preset": "click", "why": "over within 50 ms: Click"}
    if g.startswith("cough"):
        if not measure:
            return {"preset": None, "why": "not measured (only the likeliest noises are): try Cough fill or Click"}
        res = _try(x, sr, c, ["cough_fill", "click"])
        label = {"cough_fill": "Cough fill", "click": "Click"}
        said = ", ".join(f"{label[p]} leaves {max(l, 0):.0f} dB of it and changes the music by {abs(cut):.1f} dB"
                         for p, (l, cut) in res.items() if l is not None)
        ok = [(l, p) for p, (l, cut) in res.items() if l is not None and abs(cut) <= SUGGEST["cut_db"]]
        if not ok:
            return {"preset": None, "why": f"both would change the music ({said}): choose and listen"}
        best = min(ok)[1]
        return {"preset": best, "why": f"tried on this noise: {said}"}
    return {"preset": None, "why": "no preset worked reliably on bursts like this repaired by hand: try Click or Burst, "
                                  "then Verify"}


def suggest_all(x, sr, cands):
    """Add "suggest" to each candidate, measuring only those ranked up to SUGGEST["measure_n"]."""
    for c in cands:
        c["suggest"] = suggest(x, sr, c, measure=c.get("rank", 0) <= SUGGEST["measure_n"])
