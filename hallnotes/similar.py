# SPDX-License-Identifier: GPL-3.0-or-later
"""Find more like this: the noises in a recording that look like one you repaired (a repair card's button).

In plain words: in a concert with one person coughing, the coughs look alike: they jump out in the same pitch ranges,
by about as much, for about as long, and are about as hiss-like. This describes the repaired noise by those few
numbers, describes every possible noise the detector found the same way, and lists the closest, so that each can be
repaired with the same settings.

How it fits together:
  shape     the numbers that describe one noise
  distance  how different two shapes are (0 = the same)
  similar   the closest noises to one repair, from the detector's list

Known limits, for anyone looking for something to improve:
  - It only looks among the noises the detector found (analysis.noise_candidates, all of them, not only those listed),
    so a noise the detector missed is not found here either.
  - The shape has no pitch: two beeps of different pitch, or a cough and a rustle, can look alike.
  - The scales in SCALE were set by hand on synthetic coughs and clicks (tests/test_similar.py), not tuned on real
    recordings.
"""
import numpy as np

from . import analysis

# One unit of distance: this much difference in each part of the shape.
#   rise_db   the largest rise of each band (dB): hi 1.5-12 kHz, hi4k above 4 kHz, low 30-150 Hz, mid 300 Hz-3 kHz.
#             Rises are counted from 0 to max_rise_db: past that a band clearly jumps out, and by how much more varies
#             from one click to the next (three identical test clicks rose 22-32 dB in the low band).
#   flat      the noisiness (spectral flatness of 1.5-12 kHz, 0 = a tone, 1 = white noise). Over the few frames of a
#             click it is unsteady (0.40-0.65 on those clicks), hence the wide step.
#   octave    the length, in doublings
SCALE = dict(rise_db=6.0, max_rise_db=30.0, flat=0.2, octave=1.0)
BANDS = ("hi", "hi4k", "low", "mid")


def shape(rise, flat_hi, a, b):
    """The shape of the noise from a to b (seconds): each band's largest rise (dB), mean flatness, and length (s).

    Technically: over the 10 ms frames from a to b (at least one), the maximum of rise[band] for each of BANDS, the mean
    of flat_hi, and b - a. rise and flat_hi are the detector's (analysis.band_rises, frame_features)."""
    hop = analysis.HOP_S
    ia = max(0, int(a / hop))
    ib = max(ia + 1, min(len(flat_hi), int(b / hop)))
    return dict(rise=[float(rise[k][ia:ib].max()) for k in BANDS], flat=float(np.mean(flat_hi[ia:ib])),
                length=max(b - a, hop))


def distance(p, q):
    """How different two shapes are: 0 the same, about 1 one SCALE step in one part.

    Technically: the Euclidean distance after dividing each part by its SCALE: the four rises, each clipped to 0 to
    max_rise_db (a band that didn't rise is the same however quiet it got), the flatness, and log2 of the lengths' ratio.
    """
    clip = lambda v: min(max(v, 0.0), SCALE["max_rise_db"])
    d = [(clip(u) - clip(v)) / SCALE["rise_db"] for u, v in zip(p["rise"], q["rise"])]
    d += [(p["flat"] - q["flat"]) / SCALE["flat"], np.log2(p["length"] / q["length"]) / SCALE["octave"]]
    return float(np.sqrt(np.sum(np.square(d))))


def similar(x, sr, event, cands, n=10, max_d=2.5):
    """The noises among cands most like the one repaired over event (a, b), likeliest first.

    In plain words: finds which of the detector's noises the repair was made for, then the others shaped most like it.

    Technically: the reference is the candidate overlapping the event most (its own span, without the repair's
    margins); with none, the event itself. Every other candidate not overlapping the event is described by shape and
    kept if its distance is at most max_d; the n closest are returned, each a copy of the candidate with "distance"
    added. Also returns the reference span, so that a copy of the repair keeps the same margins around each noise.
    Returns (reference (t0, t1), list).
    """
    lv, F = analysis._features(x, sr)
    _, rise = analysis.band_rises(F)
    a, b = event
    over = lambda c: min(b, c["t1"]) - max(a, c["t0"])
    mine = [c for c in cands if over(c) > 0]
    ref = max(mine, key=over) if mine else None
    r0, r1 = (ref["t0"], ref["t1"]) if ref else (a, b)
    me = shape(rise, F["flat_hi"], r0, r1)
    out = []
    for c in cands:
        if over(c) > -0.05:            # the repaired noise itself, or touching it
            continue
        d = distance(me, shape(rise, F["flat_hi"], c["t0"], c["t1"]))
        if d <= max_d:
            out.append(dict(c, distance=round(d, 2)))
    return (r0, r1), sorted(out, key=lambda c: c["distance"])[:n]
