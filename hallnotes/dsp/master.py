# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Mastering stages: fades/duck, EQ, synthetic hall reverb, compression, air shelf, width, ride, limiter.

In plain words: the repaired and cleaned recording is finished here. Shape the beginning and the end, adjust its tonal
balance if asked (EQ), put a hall around it, add a little brightness and width, and make sure that the loudest instants don't
distort.

Technically: each function takes the samples x (two channels, 1 = full scale) and the sample rate sr, and returns the
processed samples, some with a number for the report. pipeline._prelimit() and render() call them in the order below;
the loudness gain goes between ride and limit:
  fades       fade in, fade out, and turning the applause down
  eq          a low cut and a list of bands (the EQ tab), flat (skipped) by default
  reverb      the synthetic hall (hall_ir)
  compress    off by default
  air_shelf   brightness
  widen       stereo width
  ride        slow control of loud passages
  limit       the ceiling for the peaks
  trim_tail   the end of the file

A level in dB is 20 log10(amplitude). "Attack" is how fast a level control reacts to a louder sound, and "release" how
fast it lets go again, both as time constants: after that time it has gone 63% of the way.

Known limits, for anyone looking for something to improve:
  - The hall is made of shaped noise, not measured in a real one, and is the same for every piece apart from its length.
  - The limiter finds peaks between samples at 4x oversampling, but applies its gain at the original rate, so a true peak
    can end up a little over the ceiling. The report measures the result.
  - The level controls work on both channels together, so a loud instrument on one side turns both down. That keeps the
    stereo image still.

Changing this file? If the sound is meant to stay the same, run the null test (see CLAUDE.md). If it is meant to change,
see "Changes to the sound" in CONTRIBUTING.md.
"""
import numpy as np
from scipy.signal import butter, sosfiltfilt, sosfilt, oaconvolve, resample_poly
from scipy.ndimage import minimum_filter1d, uniform_filter1d


def hall_ir(sr, rt60=2.1, predelay=0.022, length=3.2, seed=7):
    """The sound of a synthetic hall: what you would hear in it after a single clap. Returns (samples, 2).

    In plain words: a clap in a hall gives a few separate echoes from the nearest walls, then a smooth wash that dies
    away, the high sounds first, because air and people soak them up.

    Technically: a stereo impulse response, as the sum of
      the tail     Gaussian noise in four bands, each falling by 60 dB in its own time: rt60 x 1.15 (below 250 Hz), x 1
                   (to 2 kHz), x 0.75 (to 6 kHz) and x 0.45 (above). It rises with a 25 ms time constant, so that it
                   doesn't start with a click
      the echoes   seven early reflections from 11 to 68 ms, with random signs and slightly different times left and
                   right, at 0.6 of the tail's RMS amplitude
    after predelay seconds of nothing, which keeps the direct sound clear. The channels use different noise, so the hall
    sounds wide. The whole is scaled to unit energy. The seed is fixed: the same settings always give the same hall.
    """
    rng = np.random.default_rng(seed)
    n = int(length * sr)
    t = np.arange(n) / sr
    bands = [(20, 250, rt60 * 1.15), (250, 2000, rt60), (2000, 6000, rt60 * 0.75), (6000, 20000, rt60 * 0.45)]
    ir = np.zeros((n, 2))
    for ch in range(2):
        tail = np.zeros(n)
        for lo, hi, rt in bands:
            sos = butter(4, [lo, min(hi, sr / 2 - 100)], "band", fs=sr, output="sos")
            tail += sosfilt(sos, rng.standard_normal(n)) * np.exp(-6.9078 * t / rt)
        tail *= 1 - np.exp(-t / 0.025)
        er = np.zeros(n)
        for d, g in [(0.011, 0.5), (0.019, 0.4), (0.027, 0.35), (0.034, 0.3), (0.043, 0.25), (0.055, 0.2), (0.068, 0.16)]:
            dd = d * (1 + 0.08 * (ch * 2 - 1) * rng.random())
            er[int(dd * sr)] += g * (1 if rng.random() > .5 else -1)
        xx = 0.6 * er / np.sqrt((er ** 2).sum()) + tail / np.sqrt((tail ** 2).sum())
        pd = int(predelay * sr)
        ir[pd:, ch] = xx[:n - pd]
    return ir / np.sqrt((ir ** 2).sum(0).mean())


def fades(x, sr, fade_in=1.0, fade_out=None, duck=None):
    """Fade in, fade out, and turn down the applause.

    In plain words: three moves of one volume knob. The duck goes down and stays down, so the applause that follows the
    music is quieter, until the fade out ends it.

    Technically: one gain curve for both channels, the product of
      fade_in    seconds from 0, as sin^2
      fade_out   (start, end) in seconds, as cos^1.5, silent after the end
      duck       (t0, t1, dB): a straight line in dB from 0 at t0 to dB at t1, then held
    It runs before the reverb, so the hall rings out naturally after the fade.
    """
    t = np.arange(len(x)) / sr
    g = np.sin(np.clip(t / max(fade_in or 0, 1e-3), 0, 1) * np.pi / 2) ** 2
    if fade_out:
        p = np.clip((t - fade_out[0]) / (fade_out[1] - fade_out[0]), 0, 1)
        g *= np.cos(p * np.pi / 2) ** 1.5
    if duck:
        g *= 10 ** (np.interp(t, [duck[0], duck[1]], [0, duck[2]]) / 20)
    return x * g[:, None]


def reverb(x, sr, wet_db, music, tail=3.0, rt60=2.1):
    """Add a synthetic hall; nothing below 180 Hz feeds it.

    In plain words: places the recording in a hall. The low notes are kept out of it, so the bass stays clear. The amount is
    set by comparing the hall's sound with the music itself, so it comes out the same for a soft recording as for a loud
    one.

    Technically: convolution with hall_ir. Each side gets 85% of its own channel and 15% of the other. The input goes
    through a 180 Hz high pass, run forwards and backwards so that its phase isn't shifted.
      wet_db   the RMS level of the hall relative to the dry sound, over the `music` (start, end) window in seconds:
               -12 is 'more', -17 is 'slight'
      tail     seconds of silence added at the end for the hall to ring out in
    """
    ir = hall_ir(sr, rt60=rt60)
    x = np.vstack([x, np.zeros((int(tail * sr), 2))])
    src = sosfiltfilt(butter(2, 180, "high", fs=sr, output="sos"), x, axis=0)
    wet = np.zeros_like(x)
    for c in range(2):
        wet[:, c] = 0.85 * oaconvolve(src[:, c], ir[:, c])[:len(x)] + 0.15 * oaconvolve(src[:, 1 - c], ir[:, c])[:len(x)]
    a, b = int(music[0] * sr), int(music[1] * sr)
    g = np.sqrt((x[a:b] ** 2).mean() / max((wet[a:b] ** 2).mean(), 1e-20)) * 10 ** (wet_db / 20)
    return x + wet * g


def _env_db(x, sr, att, rel, blk_s=0.005):
    """How loud the sound is over time, smoothed: what the level controls below listen to.

    Technically: the RMS level of both channels together in blocks of blk_s seconds, in dB, then a one-pole follower on the
    dB values with time constant att when rising and rel when falling. Returns (level per block, samples per block).
    """
    blk = int(sr * blk_s)
    m = (x ** 2).mean(1)
    nb = len(m) // blk
    ed = 20 * np.log10(np.sqrt(m[:nb * blk].reshape(nb, blk).mean(1)) + 1e-9)
    ed = np.r_[ed, ed[-1:]]
    out = np.empty_like(ed)
    s = ed[0]
    aa, ar = np.exp(-blk_s / att), np.exp(-blk_s / rel)
    for i, v in enumerate(ed):
        al = aa if v > s else ar
        s = al * s + (1 - al) * v
        out[i] = s
    return out, blk


def _gain_reduction(ed, thr_db, ratio, knee):
    """How many dB to turn down at each level (0 or more).

    In plain words: below the threshold nothing happens. Above it, a ratio of 2 lets only half of the extra loudness through.
    The knee makes the change gradual, so you don't hear it start.

    Technically: with over = level - thr_db, it is 0 up to -knee/2, (1 - 1/ratio) * over from +knee/2, and the parabola
    that joins them smoothly in between.
    """
    over = ed - thr_db
    return np.where(over <= -knee / 2, 0, np.where(over >= knee / 2, over * (1 - 1 / ratio),
                    (1 - 1 / ratio) * (over + knee / 2) ** 2 / (2 * knee)))


def compress(x, sr, thr_db, ratio=2.0, att=0.05, rel=0.5):
    """Slow RMS compressor, 6 dB soft knee. Caution: it lifts room noise in quiet passages.

    In plain words: makes loud and soft more alike. The loud passages come down, and when the whole piece is then brought
    back to its target loudness, the soft ones come up, and the room with them. That is why it is off by default.

    Technically: the gain curve is interpolated between the 5 ms blocks, so it changes smoothly. Returns (samples, the
    largest reduction in dB).
    """
    ed, blk = _env_db(x, sr, att, rel)
    gr = _gain_reduction(ed, thr_db, ratio, 6.0)
    gi = np.interp(np.arange(len(x)), np.arange(len(gr)) * blk + blk / 2, 10 ** (-gr / 20))
    return x * gi[:, None], float(gr.max())


def ride(x, sr, thr_db, ratio, att=0.4, rel=2.5, knee=8.0):
    """Downward-only slow 'gain riding': nothing well below thr_db changes, so it never lifts room noise itself.
    Use it to lower overall loudness while keeping a quiet opening at its level.

    In plain words: like an engineer with a hand on the fader, easing the climaxes down over seconds, so you notice a calmer
    piece and not a moving knob.

    Technically: the same curve as compress but much slower (0.4 s attack, 2.5 s release), with a wider knee, and the
    reduction is averaged over 0.3 s. The knee starts knee/2 below thr_db. Returns (samples, the largest reduction in dB).
    """
    ed, blk = _env_db(x, sr, att, rel)
    gr = uniform_filter1d(_gain_reduction(ed, thr_db, ratio, knee), int(0.3 / 0.005))
    gi = np.interp(np.arange(len(x)), np.arange(len(gr)) * blk + blk / 2, 10 ** (-gr / 20))
    return x * gi[:, None], float(gr.max())


# ---------- EQ ----------
# The EQ tab: a low cut and a list of bands, flat by default, and then not run at all, so a piece without EQ comes out
# exactly as before. It belongs to the piece, not to a sound profile. The bands are the Audio EQ Cookbook's (Robert
# Bristow-Johnson) and the low cut a Butterworth high-pass, run forwards only (sosfilt), like the air shelf. The page
# draws the curve and plays the EQ live with the same formulas (eqSections in app.js).
EQ_TYPES = ("low_shelf", "bell", "high_shelf")
# The bands a piece starts with: low (weight, boom), low mid (warmth or mud), middle (body), high mid (presence: bow,
# breath, consonants), high (brightness). The bells are Q 1, narrower than one alone would be, so neighbours overlap less:
# a +6 dB bell adds about 0.8 dB at the next band's centre.
EQ_BANDS = [{"type": "low_shelf", "hz": 100.0, "gain_db": 0.0},
            {"type": "bell", "hz": 300.0, "gain_db": 0.0, "q": 1.0},
            {"type": "bell", "hz": 1000.0, "gain_db": 0.0, "q": 1.0},
            {"type": "bell", "hz": 3000.0, "gain_db": 0.0, "q": 1.0},
            {"type": "high_shelf", "hz": 8000.0, "gain_db": 0.0}]
# The three bands of 0.6.6's Tone (tone_low_db, tone_mid_db, tone_high_db), for reading its settings.
TONE_066_BANDS = [{"type": "low_shelf", "hz": 150.0, "gain_db": 0.0},
                  {"type": "bell", "hz": 1000.0, "gain_db": 0.0},
                  {"type": "high_shelf", "hz": 5000.0, "gain_db": 0.0}]
EQ_SLOPE = 0.7   # a shelf's slope S, as the air shelf
EQ_Q = 0.7       # a bell's Q when the band gives none: about two octaves wide (Q 1: about 1.4)
EQ_GAIN_DB = 12.0   # the most a band may lift or cut (the EQ tab offers 6)
LOW_CUTS = (40, 60, 80)


def _shelf_sos(sr, fc, gain_db, high, S=EQ_SLOPE):
    """One second-order section of a shelf (Audio EQ Cookbook): high=True lifts or cuts above fc, False below it."""
    A = 10 ** (gain_db / 40)
    w = 2 * np.pi * fc / sr
    al = np.sin(w) / 2 * np.sqrt((A + 1 / A) * (1 / S - 1) + 2)
    cw, sq = np.cos(w), 2 * np.sqrt(A) * al
    sg = 1 if high else -1   # the low shelf is the high shelf with the sign of the (A - 1) cos w terms turned over
    b0 = A * ((A + 1) + sg * (A - 1) * cw + sq)
    b1 = -2 * sg * A * ((A - 1) + sg * (A + 1) * cw)
    b2 = A * ((A + 1) + sg * (A - 1) * cw - sq)
    a0 = (A + 1) - sg * (A - 1) * cw + sq
    a1 = 2 * sg * ((A - 1) - sg * (A + 1) * cw)
    a2 = (A + 1) - sg * (A - 1) * cw - sq
    return np.array([b0, b1, b2, a0, a1, a2]) / a0


def _bell_sos(sr, fc, gain_db, Q=EQ_Q):
    """One second-order section of a bell (peaking EQ, Audio EQ Cookbook) centred on fc."""
    A = 10 ** (gain_db / 40)
    w = 2 * np.pi * fc / sr
    al = np.sin(w) / (2 * Q)
    cw = np.cos(w)
    b = np.array([1 + al * A, -2 * cw, 1 - al * A])
    a = np.array([1 + al / A, -2 * cw, 1 - al / A])
    return np.r_[b, a] / a[0]


def check_eq(low_cut_hz, bands):
    """Raise ValueError, with a message for the person, unless the low cut is off or one of LOW_CUTS and each band is
    {"type": one of EQ_TYPES, "hz": 20 to 20000, "gain_db": -12 to +12} with an optional "q" (bell) or "slope" (shelf)
    between 0.1 and 10."""
    if low_cut_hz not in (None,) + LOW_CUTS:
        raise ValueError(f"the low cut must be off or one of {', '.join(map(str, LOW_CUTS))} Hz")
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    for b in bands or []:
        if not isinstance(b, dict) or b.get("type") not in EQ_TYPES:
            raise ValueError(f"an EQ band must be one of {', '.join(EQ_TYPES)}")
        if not (num(b.get("hz")) and 20 <= b["hz"] <= 20000 and num(b.get("gain_db")) and abs(b["gain_db"]) <= EQ_GAIN_DB):
            raise ValueError(f"an EQ band needs a frequency of 20 to 20000 Hz and a gain of -{EQ_GAIN_DB:g} to +{EQ_GAIN_DB:g} dB")
        if any(k in b and not (num(b[k]) and 0.1 <= b[k] <= 10) for k in ("q", "slope")):
            raise ValueError("an EQ band's q or slope must be between 0.1 and 10")


def eq_sos(sr, low_cut_hz=None, bands=()):
    """The filters for this EQ, as second-order sections (scipy's sos layout); None when it is flat. A band at 0 dB
    is left out; a frequency at or above 0.45 sr is lowered to it, so a band can't reach the top of a low sample rate."""
    check_eq(low_cut_hz, bands)
    sections = []
    if low_cut_hz:
        sections.extend(butter(2, low_cut_hz, "high", fs=sr, output="sos"))
    for b in bands or []:
        if not b["gain_db"]:
            continue
        fc = min(float(b["hz"]), 0.45 * sr)
        if b["type"] == "bell":
            sections.append(_bell_sos(sr, fc, b["gain_db"], b.get("q", EQ_Q)))
        else:
            sections.append(_shelf_sos(sr, fc, b["gain_db"], b["type"] == "high_shelf", b.get("slope", EQ_SLOPE)))
    return np.array(sections) if sections else None


def eq(x, sr, low_cut_hz=None, bands=()):
    """The EQ: a low cut, then each band in turn. Returns x itself, untouched, when it is flat.

    In plain words: the low cut takes away rumble below the music (ventilation, traffic, stage thumps) and leaves the
    notes above it. The bands tilt the balance: the low shelf adds or takes weight, the bells bring a range forward or
    back (warmth, body, presence), the high shelf brightens or softens. The ones a piece starts with (EQ_BANDS) are
    broad on purpose: this is for the overall balance, not for fixing one note.

    Technically, in this order:
      low cut     2nd-order Butterworth high-pass at low_cut_hz (40, 60 or 80): -3 dB there, 12 dB per octave below.
                  At 40 Hz it takes 0.6 dB off a cello's low C (65 Hz) and 2.8 dB off a double bass's low E (41 Hz);
                  at 80 Hz, 5 dB off the cello's low C.
      low_shelf   half of gain_db at hz, nearly all of it an octave below (slope 0.7 unless the band gives one)
      bell        the full gain_db at hz, with the band's Q (EQ_BANDS: 1, about 1.4 octaves wide; 0.7 if it gives none)
      high_shelf  half of gain_db at hz, nearly all of it an octave above
    A band at -g dB exactly undoes the same band at +g, which the page uses to play a variant made with another EQ.
    Each runs forwards only (sosfilt), so its phase shift is that of the analogue filter it models.
    """
    sos = eq_sos(sr, low_cut_hz, bands)
    return x if sos is None else sosfilt(sos, x, axis=0)


def air_shelf(x, sr, fc=10000, gain_db=1.5, S=0.7):
    """Add some brightness ("air"): a high shelf.

    In plain words: lifts the very highest sounds, where you hear the shimmer of strings and the space around them.

    Technically: the high shelf from Robert Bristow-Johnson's Audio EQ Cookbook, with slope S. The gain is half of gain_db
    at fc and nears all of it an octave higher. With the defaults: +0.15 dB at 5 kHz, +0.75 at 10, +1.5 at 20.
    """
    A = 10 ** (gain_db / 40)
    w = 2 * np.pi * fc / sr
    al = np.sin(w) / 2 * np.sqrt((A + 1 / A) * (1 / S - 1) + 2)
    cw = np.cos(w)
    b0 = A * ((A + 1) + (A - 1) * cw + 2 * np.sqrt(A) * al)
    b1 = -2 * A * ((A - 1) + (A + 1) * cw)
    b2 = A * ((A + 1) + (A - 1) * cw - 2 * np.sqrt(A) * al)
    a0 = (A + 1) - (A - 1) * cw + 2 * np.sqrt(A) * al
    a1 = 2 * ((A - 1) - (A + 1) * cw)
    a2 = (A + 1) - (A - 1) * cw - 2 * np.sqrt(A) * al
    return sosfilt(np.array([[b0 / a0, b1 / a0, b2 / a0, 1, a1 / a0, a2 / a0]]), x, axis=0)


def widen(x, sr, side_db=3.0, above_hz=150):
    """Mid/side: boost side above `above_hz` (bass stays centred). Only for near-mono sources.

    In plain words: left and right are split into what they share and how they differ, and the difference is made a little
    stronger. The sound spreads out between the speakers. Played on a single speaker nothing changes.

    Technically: M = (L + R) / 2 and S = (L - R) / 2; S is raised by side_db above the crossover, whose filter has no phase
    shift. L + R stays exactly the same.
    """
    M = (x[:, 0] + x[:, 1]) / 2
    S = (x[:, 0] - x[:, 1]) / 2
    lo = sosfiltfilt(butter(2, above_hz, "low", fs=sr, output="sos"), S)
    S = lo + (S - lo) * 10 ** (side_db / 20)
    return np.stack([M + S, M - S], 1)


def _release(g, a):
    """Let the limiter's gain come back slowly after a peak.

    Technically: instant attack, exponential release, over a gain curve: g falls at once, and rises with the factor `a` per
    sample. Each value depends on the one before, so it is a plain loop. Vectorised in blocks would be faster;
    numba is used when available.
    """
    out = np.empty_like(g)
    s = 1.0
    for i in range(len(g)):
        gi = g[i]
        s = gi if gi < s else a * s + (1 - a) * gi
        out[i] = s
    return out


try:  # optional speed-up
    from numba import njit
    _release = njit(cache=True)(_release)
except Exception:  # pragma: no cover
    pass


def limit(x, sr, ceil_db=-1.3):
    """Look-ahead true-peak limiter (4x oversampled detection, 4 ms look-ahead, 80 ms release).
    Returns (y, max_gain_reduction_db, gain_curve).

    In plain words: a safety net for the loudest instants. It sees a peak coming and has already turned the volume down
    when it arrives, then soon lets it up again. The rest of the music isn't touched.

    Technically: "true peak" means the peak of the curve between the samples, which a player can reach even if no sample
    does; it is estimated at four times the sample rate.
      1. need: for each sample, the gain that keeps the louder channel at the ceiling (1 if it is already under it)
      2. the lowest need within 4 ms either side, averaged over 4 ms: the gain glides down before a peak instead of jumping
      3. the release: back up with an 80 ms time constant
      4. never more than need, so the ceiling holds at every sample
    """
    ceil = 10 ** (ceil_db / 20)
    u = np.abs(np.stack([resample_poly(x[:, c], 4, 1) for c in range(2)], 1)).max(1)[:len(x) * 4].reshape(-1, 4).max(1)
    need = np.minimum(1, ceil / np.maximum(u, 1e-9))
    la = int(0.004 * sr)
    g = uniform_filter1d(minimum_filter1d(need, 2 * la + 1), la)
    g = np.minimum(_release(g, np.exp(-1 / (0.08 * sr))), need)
    return x * g[:, None], float(-20 * np.log10(g.min())), g


def trim_tail(x, sr, floor_db=-75, fade=0.2):
    """Cut trailing silence (after the reverb tail) and fade the last `fade` seconds.

    In plain words: ends the file when the hall has died away, without a click.

    Technically: keeps 0.2 s after the last sample above floor_db (dBFS), then fades in a straight line. The fade is written
    into x itself.
    """
    env = np.abs(x).max(1)
    idx = np.where(env > 10 ** (floor_db / 20))[0]
    if len(idx):
        x = x[:min(len(x), idx[-1] + int(0.2 * sr))]
    n = min(int(fade * sr), len(x))
    x[-n:] *= np.linspace(1, 0, n)[:, None]
    return x
