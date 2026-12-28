# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Repairs for short noises in live recordings: coughs, knocks, thuds, clicks, breaths, sneezes.

All repairs run on the RAW audio, before room reduction and reverb (reverb would smear a noise
into a 2-second tail that can no longer be removed). Each repair reads the progressively repaired
signal, so repair neighbouring noises before using their surroundings as reference windows.

Each step below is explained twice: "In plain words" for anyone, "Technically" for audio engineers and
mathematicians who want to check or improve it.

In plain words: think of the sound as a picture, with time from left to right, pitch from bottom to top, and
brightness for loudness (a spectrogram). A cough is a bright smudge on it. We look at the picture just before and just
after the smudge to learn what should be there, then either paint over the smudge with a piece of that background
("fill"), or darken it until it is no brighter than its surroundings ("clamp"). The edges are blended so that no seam
is heard, and everything outside the smudge is left exactly as it was recorded.

Technically: each channel is processed on its own with a short-time Fourier transform (STFT, scipy's default Hann
window). Names used throughout:
  Z[f, t]   the complex STFT; a "bin" is one frequency f in one frame t
  M         |Z|, the magnitude of each bin
  ref[f]    the reference: the usual magnitude at each frequency beside the noise
  n, hop    frame length and step, in samples. At 48 kHz n=2048 is 43 ms with bins 23 Hz apart, and hop=256 is 5 ms.
            A longer n separates neighbouring notes better but blurs short clicks in time; a shorter n the reverse.
  ramp      the length of the blends, in seconds
  a, b      where the noise starts and ends, in seconds

How it fits together, from the outside in:
  apply_repair     one repair from the settings: preset + changes, "aggressive", and the band it works in
  decough          the repair itself: compare the noise with its surroundings, then fill or clamp what stands out
  harmonic_clamp   the other kind, for a noise on a note: keeps the note's partials
The small steps they share come first.

Known limits, for anyone looking for something to improve:
  - The channels are repaired separately, so a repair can shift the stereo image for its duration.
  - Fill copies whole frames, phase included. Where they join there is no attempt to line up the phase of held notes,
    so it suits room sound better than sustained tones (use clamp there).
  - n, hop and the smoothing sizes are in samples, bins and frames, not seconds and Hz: at 96 kHz the same preset has
    half the time span and twice the bin spacing.
  - At the very start or end of a recording there is sound on one side only, so a note that starts or stops under the
    noise can't be told from it. Just short of that, the little sound left on the short side still counts as a side, even
    where it overlaps the noise's own frames.

Changing this file? If the sound is meant to stay the same, the output must be identical, sample for sample (see "Null
test" in CLAUDE.md). If it is meant to change, see "Changes to the sound" in CONTRIBUTING.md.
"""
import numpy as np
from scipy.signal import stft, istft, butter, sosfiltfilt
from scipy.ndimage import uniform_filter, uniform_filter1d, median_filter, maximum_filter1d

# Presets learned on real concert recordings (see docs/TECHNIQUES.md).
# In plain words: one recipe per kind of noise, so you choose "cough" or "click" instead of setting numbers.
# Technically: "params" are arguments of decough (explained there). below_hz / above_hz limit the repair to a band
# (band_limit); low_params are changes for a second pass below above_hz (apply_repair).
PRESETS = {
    "cough_fill": dict(label="Cough in a quiet passage (fill with room texture)",
                       params=dict(mode="fill", texture="auto", tail=0.5, thr_db=-60, ramp=0.05, refmode="max",
                                   lowcut=20)),
    "knock": dict(label="Knock / dropped object (keeps notes entering under it)",
                  params=dict(mode="fill", refmode="max", lowcut=20, ramp=0.04)),
    "burst": dict(label="Broadband burst over a held note (breath, sniff, rustle)",
                  params=dict(mode="clamp", lowcut=900, refmode="max", ramp=0.03)),
    # Sniffs and breaths: a soft hiss at the very top, often over held notes. In plain words: the highs of the sniff
    # are replaced by the highs of the sound just around it, only where they stand out, and only from 1.2 kHz up, so
    # the notes underneath keep their body. Technically: fill (copied frames, not a gain, so nothing flutters), only
    # bins above their surroundings (thr_db 0), compared with the louder side (refmode "max": a note entering or
    # ending beside the sniff is kept), no top limit (much of a sniff's energy is above 10 kHz). The settings came from
    # listening on a real sniff over strings, where clamping (a gain) warbled and "min" thinned the music. Where it
    # starts: on the 12 approved repairs of bursts, rustles and breaths (tools/repair_eval.py) it left 8.8 dB on
    # average from 1.2 kHz, none more than 3 dB worse than the hand-made repair, against 9.4 (one worse) from 1.5 kHz,
    # 11.3 (five) from 1.8 kHz and 13.0 (six) from 2.5 kHz; the broadband burst preset leaves 9.9. On sniffs mixed into
    # chamber recordings (tools/sniff_eval.py) starting at 1.2 rather than 2.5 kHz took no more sniff and cost about
    # 0.3 dB more music, and stopping at 15 kHz instead of the top left nearly twice as much sniff.
    "sniff": dict(label="Sniff or breath (rebuilds the highs from the sound around it)",
                  params=dict(mode="fill", thr_db=0, refmode="max", lowcut=1200, ramp=0.05)),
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


# ---------- steps shared by the repairs ----------
def _spectrum(x, sr, n, hop, s0):
    """The spectrogram of one channel.

    In plain words: turns sound into the picture of pitch against time that the repairs work on.

    Technically: the STFT of x, whose first sample is sample s0 of the recording. Returns (f in Hz, t in seconds, Z).
    t is the middle of each frame, counted from the start of the recording, so it can be compared with event times.
    """
    f, t, Z = stft(x, sr, nperseg=n, noverlap=n - hop)
    return f, t + s0 / sr, Z


def _usual_level(M, t, window):
    """The usual level at each frequency in a (start, end) window.

    In plain words: listens to a moment beside the noise and notes how loud each pitch normally is there.

    Technically: the 60th percentile of M over the window's frames, for each bin. Unlike an average, a percentile is
    hardly moved by a stray tick in the window. 60 rather than the median (50) leans slightly towards the louder
    moments, so the repair doesn't leave a hole.
    """
    return np.percentile(M[:, (t >= window[0]) & (t <= window[1])], 60, axis=1)


def _levels_beside(M, t, pre, post):
    """The usual level at each frequency before and after a noise: (before, after).

    In plain words: at the very start of a recording there is nothing before the noise, and at the very end nothing after
    it. Then the side that does exist stands in for both.

    Technically: _usual_level of each window. A window without a single frame takes the other's level. Raises ValueError
    if both are empty, because there is nothing to compare with.
    """
    before, after = [_usual_level(M, t, w) if ((t >= w[0]) & (t <= w[1])).any() else None for w in (pre, post)]
    if before is None and after is None:
        raise ValueError("A repair needs some sound before or after the noise to compare it with. Make the repair shorter.")
    return (after if before is None else before), (before if after is None else after)


def _fade_in_out(t, a, b, ramp):
    """A fade in and a fade out, as numbers from 0 to 1.

    In plain words: how strongly something applies at each moment: not at all outside, fully in the middle, and sliding
    between the two at both ends, so nothing switches on abruptly.

    Technically: a trapezoid, 0 outside [a, b], 1 from a + ramp to b - ramp, linear between. If [a, b] is shorter than
    two ramps it is a triangle that stays below 1.
    """
    return np.clip(np.minimum((t - a) / ramp, (b - t) / ramp), 0, 1)


def _put_back(y, seg, c, Z, sr, n, hop, s0, a, b, ramp):
    """Turn a repaired spectrum back into sound, and blend it into channel c of y around the event [a, b].

    In plain words: cuts out the repaired moment and lays it over the original with soft edges. The rest of the
    recording keeps its own samples, untouched.

    Technically: inverse STFT (overlap-add), then a linear crossfade in the time domain. The repaired sound fades in
    from a - 2 ramp to a - ramp, and out from b + ramp to b + 2 ramp. That is outside the region where the spectrum was
    changed (a - ramp to b + ramp), so the crossfade joins two versions that are nearly the same. Changes y in place;
    seg is what y held before the repair, starting at sample s0.
    """
    _, z = istft(Z, sr, nperseg=n, noverlap=n - hop)
    z = z[:len(seg)]
    t = (np.arange(len(z)) + s0) / sr
    w = _fade_in_out(t, a - 2 * ramp, b + 2 * ramp, ramp)
    y[s0:s0 + len(z), c] = seg[:len(z), c] * (1 - w) + z * w


# ---------- fill or clamp (decough) ----------
def decough(x, sr, events=(), n=2048, hop=256, thr_db=0.0, ramp=0.02, gap=0.015, refmode="min", lowcut=120,
            smooth=(9, 9), texture="pre", mode="fill", windows=None, tail=0.0):
    """Repair short noises, one event at a time.

    In plain words, for each noise:
      1. find where it really ends (tail), and the moments beside it to compare with
      2. learn how loud each pitch normally is there
      3. mark what is louder than that: this is the noise
      4. paint over it with background (fill), or turn it down to the normal level (clamp)
      5. blend the result into the recording
    The next noise is compared with the already repaired sound, so a noise isn't used as background for its neighbour.

    Technically: a per-bin mask, `amount` (0 to 1), says how much of each bin is replaced (fill) or attenuated (clamp).
    It is the product of how far the bin stands above ref, a fade over the event's edges, and a low cut.

    events  : [(start_s, end_s), ...]. Include lead-ins and tails (coughs are longer than they look).
    refmode : 'max' keeps anything present before OR after the event (notes entering under a noise);
              'min' keeps only what is present on both sides.
    mode    : 'fill' copies real background frames ('texture' = 'pre' or 'post' side);
              'clamp' pulls bins down to the reference spectrum.
    thr_db  : how far above its surroundings a bin must be before it counts as noise, in dB; it counts fully 6 dB
              higher. -60 treats the whole region as noise, whatever its level.
    lowcut  : nothing below this frequency is touched.
    smooth  : (freq_bins, frames) smoothing of the decision; (3, 5) for short clicks and narrow thuds. More smoothing
              gives fewer isolated leftovers ("musical noise") but a less exact outline.
    ramp    : crossfade seconds at the event edges; 0.03-0.05 avoids seams.
    windows : explicit ((pre_start, pre_end), (post_start, post_end)) reference windows. They must not
              touch a note entrance.
    texture 'auto' copies from the quieter side above 1 kHz: the side just after a cough often still holds
              its tail, or the next sound.
    tail    : up to this many seconds, extend the event while the level above 1 kHz is still 3 dB over the
              level before it (a cough's tail outlasts what you mark). 0 = use the event as given.
    """
    y = x.copy()
    for (a, b) in events:
        if tail:
            b = _tail_end(y, sr, a, b, tail)
        pre, post = windows if windows is not None else _windows_beside(a, b, ramp, gap, texture)
        side = _quieter_side(y, sr, pre, post) if texture == "auto" else texture
        if pre[1] < 0:                   # nothing before the noise: copy from after it, and look at enough of it
            side = "post"
            if windows is None:
                post = _windows_beside(a, b, ramp, gap, "post")[1]
        s0 = max(0, int((pre[0] - 0.3) * sr))
        s1 = int((post[1] + 0.3) * sr)
        if post[0] > len(y) / sr:        # nothing after it; the STFT's last frame can lie past the end, so rule it out
            side, post = "pre", (np.inf, np.inf)
        seg = y[s0:s1].copy()
        for c in range(seg.shape[1]):
            f, t, Z = _spectrum(seg[:, c], sr, n, hop, s0)
            M = np.abs(Z)
            before, after = _levels_beside(M, t, pre, post)
            ref = uniform_filter1d(np.minimum(before, after) if refmode == "min" else np.maximum(before, after), 5)
            ke = np.where((t >= a - ramp) & (t <= b + ramp))[0]        # the event's frames
            amount = _noise_amount(M[:, ke], ref, thr_db, smooth)      # 0 = leave alone, 1 = repair fully
            amount = amount * _fade_in_out(t[ke], a - ramp, b + ramp, ramp)[None, :]
            amount[f < lowcut] = 0
            Z2 = Z.copy()
            if mode == "clamp":
                Z2[:, ke] = _clamp(Z[:, ke], M[:, ke], ref, amount)
            else:
                Z2[:, ke] = _fill(Z, ke, _texture_frames(t, pre, post, side, len(ke)), before, after, amount)
            _put_back(y, seg, c, Z2, sr, n, hop, s0, a, b, ramp)
    return y


def _windows_beside(a, b, ramp, gap, texture):
    """The moments to compare the noise with: just before it and just after it.

    In plain words: close enough to have the same music and room, with a small gap so the noise itself isn't included.

    Technically: gap seconds away from the event. A side that texture may be copied from is as long as the repaired
    region (the event and a ramp at each end) plus 50 ms, so that there are enough frames to copy without repeating
    any. Otherwise the side after it is 0.3 s. Returns (pre, post), each (start, end) in seconds.
    """
    dur = b - a + 2 * ramp
    pre = (a - gap - dur - 0.05, a - gap)
    post = (b + gap, b + gap + (dur + 0.05 if texture in ("post", "auto") else 0.3))
    return pre, post


def _quieter_side(y, sr, pre, post):
    """Which side to copy background from: "pre" or "post".

    In plain words: the quieter side is more likely to be plain room sound, without the end of the cough or the start
    of the next note.

    Technically: compares the median level above 1 kHz, where coughs and rustles stand out most from the room. "pre" if
    they are equal. A side cut so short by the start or end of the recording that its level can't be measured loses.
    """
    before, after = _hi_level(y, sr, *pre), _hi_level(y, sr, *post)
    return "post" if before is None or (after is not None and after < before) else "pre"


def _noise_amount(M, ref, thr_db, smooth):
    """How much of each bin is noise, from 0 (leave it alone) to 1 (repair it fully).

    In plain words: the further a pitch sticks out above its normal level, the more of it is treated as noise. The
    decision is blurred a little, so neighbouring pitches and moments are treated alike.

    Technically: D = 20 log10(M / ref), in dB, averaged over a box of smooth = (bins, frames); then
    (D - thr_db) / 6, limited to 0..1. The smoothing is done on dB values, so it is a geometric mean of the ratios. The
    1e-12 only avoids dividing by, or taking the log of, zero.
    """
    over = uniform_filter(20 * np.log10((M + 1e-12) / (ref[:, None] + 1e-12)), size=tuple(smooth))
    return np.clip((over - thr_db) / 6.0, 0, 1)


def _clamp(Z, M, ref, amount):
    """Turn the noise down to the level of its surroundings.

    In plain words: an automatic volume control for each pitch. Whatever is louder than normal comes down to normal;
    whatever isn't stays. Notes held through the noise survive, because they are part of "normal".

    Technically: the gain g = min(1, ref / M) brings a bin's magnitude down to ref and never raises it. It is averaged
    over 5 frames so that it doesn't flutter, then mixed in by `amount`. Phase is kept.
    """
    g = uniform_filter(np.minimum(1.0, ref[:, None] / np.maximum(M, 1e-12)), size=(1, 5))
    return Z * (1 - amount + amount * g)


def _texture_frames(t, pre, post, side, count):
    """Which frames to copy background from (their indices).

    In plain words: the piece of background nearest to the noise, as long as the noise.

    Technically: the last `count` frames of the window before the event, or the first `count` of the one after it, in
    their original order. If the window is too short its frames are repeated from the start, which can be heard as a
    pattern if it happens many times: give longer windows.
    """
    a, b = pre if side == "pre" else post
    pool = np.where((t >= a) & (t <= b))[0]
    if len(pool) < count:
        return np.resize(pool, count)
    return pool[-count:] if side == "pre" else pool[:count]


def _fill(Z, ke, src, before, after, amount):
    """Replace the noise with background copied from beside it.

    In plain words: paints over the noise with a real piece of the same room. If the music is dying away, the copy is
    made a little quieter, so it doesn't sound like a step back in time.

    Technically: a crossfade by `amount` between frames ke (the event) and src (the background), on complex values, so
    the background keeps its own phase and natural texture. scale is sqrt(after / before) for each bin, at most 1: half
    the drop in dB from one side to the other, the level midway between them. It is averaged over 5 bins, and applied
    whichever side the frames came from.
    """
    scale = uniform_filter1d(np.minimum(1.0, (after + 1e-12) / (before + 1e-12)) ** 0.5, 5)
    return Z[:, ke] * (1 - amount) + Z[:, src] * scale[:, None] * amount


def _hi_env(x, sr, a, b, n=512, hop=240):
    """How loud the high sounds are, moment by moment, over [a, b] seconds.

    In plain words: listens only to the hiss of a cough, where the music and the room are weaker.

    Technically: the power at and above 1 kHz summed over the bins of a mono mix, in dB (no absolute reference: only
    differences matter). At 48 kHz the frames are 11 ms, every 5 ms. Returns (times in the recording, levels).
    """
    s0, s1 = max(0, int(a * sr)), min(len(x), int(b * sr))
    f, t, Z = stft(x[s0:s1].mean(axis=1), sr, nperseg=n, noverlap=n - hop)
    return t + s0 / sr, 10 * np.log10((np.abs(Z[f >= 1000]) ** 2).sum(axis=0) + 1e-20)


def _hi_level(x, sr, a, b, n=512, hop=240):
    """The usual level above 1 kHz over [a, b] seconds: the median of _hi_env. None if less of it lies inside the recording
    than two overlapping frames share (n - hop samples, 6 ms at 48 kHz), which is too little to measure."""
    if min(len(x), int(b * sr)) - max(0, int(a * sr)) <= n - hop:
        return None
    return float(np.median(_hi_env(x, sr, a, b)[1]))


def _tail_end(x, sr, a, b, max_s, over_db=3.0):
    """Where a noise really ends.

    In plain words: a cough dies away more slowly than it seems. This follows it until it has sunk back to nearly the
    level before it started.

    Technically: from b, the first frame whose level above 1 kHz (averaged over 3 frames) is at most over_db above the
    median of the 0.6 s before the event, leaving out the last 20 ms, where the noise may already have begun. Never
    earlier than b, nor later than b + max_s or the end of the recording. If the recording starts with the noise there is
    no level before it to sink back to, so the end you marked is kept.
    """
    t, e = _hi_env(x, sr, a - 0.6, b + max_s)
    earlier = e[t < a - 0.02]
    if not len(earlier):
        return float(b)
    ref = np.median(earlier)
    e = uniform_filter1d(e, 3)
    k = np.where(t >= b)[0]
    for i in k:
        if e[i] <= ref + over_db:
            return float(max(b, t[i]))
    return float(min(b + max_s, len(x) / sr))


# ---------- a noise on a note (harmonic_clamp) ----------
def harmonic_clamp(x, sr, region, note_on, pre, post, tone=None, n=4096, hop=256, peak_db=6, dil=3, fmin=60,
                   ramp=0.03, harm_hz=None, width=0.03):
    """Remove an UNPITCHED noise on a real note: protect the note's partials after `note_on`, clamp the rest.

    In plain words: a note is a stack of thin lines in the picture (its partials), while a knock or a breath is spread
    over everything. This turns down everything except the lines, from the moment the note starts.

    Technically: the same gain as clamp, min(1, ref / M) with ref the louder of the two sides, but applied to every bin
    (no threshold), and set to 1 for the note's bins from note_on and for everything below fmin. The gain is faded over
    the event's edges and averaged over 5 frames. All times are in seconds:
      region        (start, end) of the noise
      note_on       when the note starts; before that nothing is protected
      pre, post     (start, end) windows to compare with
      tone          (start, end) where the note sounds alone, to find its partials (peak_db, dil: see _find_partials)
      harm_hz       or list the partials yourself, in Hz (width: see _given_partials)

    Caution: a voiced noise (the "choo" of a sneeze) has partials of its own that look like a note.
    Check a narrowband spectrogram: voice bands are thick and glide; instrument partials are thin and steady.
    """
    a, b = region
    s0 = int((pre[0] - 0.3) * sr)
    s1 = int((post[1] + 0.3) * sr)
    y = x.copy()
    seg = x[s0:s1]
    for c in range(x.shape[1]):
        f, t, Z = _spectrum(seg[:, c], sr, n, hop, s0)
        M = np.abs(Z)
        ref = uniform_filter1d(np.maximum(*_levels_beside(M, t, pre, post)), 5)
        note = _given_partials(f, harm_hz, width) if harm_hz is not None else _find_partials(M, t, tone, peak_db, dil)
        ke = (t >= a - ramp) & (t <= b + ramp)
        g = np.minimum(1, ref[:, None] / np.maximum(M[:, ke], 1e-12))
        g[note[:, None] & (t[ke] >= note_on)[None, :]] = 1
        g[f < fmin] = 1
        g = uniform_filter1d(1 - (1 - g) * _fade_in_out(t[ke], a - ramp, b + ramp, ramp)[None, :], 5, axis=1)
        Z2 = Z.copy()
        Z2[:, ke] *= g
        _put_back(y, seg, c, Z2, sr, n, hop, s0, a, b, ramp)
    return y


def _given_partials(f, harm_hz, width):
    """The note's bins, from a list of its partials in Hz.

    In plain words: you say which pitches belong to the note, and each gets a little room either side for vibrato.

    Technically: a mask of the bins within width * h of each partial h (3% is about half a semitone), and at least 12 Hz,
    about one bin at n=4096 and 48 kHz.
    """
    note = np.zeros(len(f), bool)
    for h in harm_hz:
        note |= np.abs(f - h) <= max(12, width * h)
    return note


def _find_partials(M, t, tone, peak_db, dil):
    """The note's bins, found from a moment where it sounds alone (the window `tone`).

    In plain words: looks for the thin bright lines that make up the note.

    Technically: the median spectrum of the window, in dB, minus its own running median over 31 bins (the smooth
    background between partials). Bins more than peak_db above that are peaks; the mask is widened by dil bins each
    side, for vibrato and the width of the window's main lobe.
    """
    med = 20 * np.log10(np.median(M[:, (t >= tone[0]) & (t <= tone[1])], 1) + 1e-12)
    return maximum_filter1d((med - median_filter(med, 31)) > peak_db, 2 * dil + 1)


# ---------- from the settings ----------
def band_limit(x, repaired, sr, below_hz=None, above_hz=None, at_edge=False):
    """Keep a repair's change only below/above a frequency: x + filter(repaired - x).

    In plain words: a thud is only in the bass, so the treble is left exactly as it was played.

    Technically: 4th-order Butterworth filters run forwards and backwards (sosfiltfilt), so there is no phase shift and
    the change stays in time with the music; at the cutoff the change is halved (-6 dB). A low and a high pass at the
    same cutoff add up to exactly 1, which apply_repair relies on to join two bands. at_edge says that the
    noise touches the start or end of the recording: then 0.1 s of silence is added around the change while filtering.
    Otherwise sosfiltfilt continues it past the end with a guess, which left a blip in the last few ms.

    Used for low thuds under music: a full-band repair also pulled the music above 300 Hz down ~4 dB.
    """
    d = repaired - x
    pad = int(0.1 * sr) if at_edge else 0
    if pad:
        d = np.pad(d, ((pad, pad), (0, 0)))
    if below_hz:
        d = sosfiltfilt(butter(4, below_hz, "low", fs=sr, output="sos"), d, axis=0)
    if above_hz:
        d = sosfiltfilt(butter(4, above_hz, "high", fs=sr, output="sos"), d, axis=0)
    return x + d[pad:len(d) - pad]


def apply_repair(x, sr, entry):
    """Apply one repair, as it is written in the settings (a JSON entry). Returns the repaired recording.

    In plain words: takes the recipe for this kind of noise, makes the changes you asked for, and runs it.

    Technically: settings come from the preset, then the entry's own values, then "aggressive". With above_hz and
    low_params (the click preset) the noise is repaired twice from the same input, with a short window for the band above
    and a long one for the band below, and the two changes are added.

    {"kind": "decough", "preset": "burst", "events": [[48.46, 48.70]], "params": {...}, "windows": [[a,b],[c,d]],
     "below_hz": 350, "aggressive": false}
    {"kind": "harmonic_clamp", "params": {"region": [..], "note_on": .., "pre": [..], "post": [..], ...}}
    """
    if not entry.get("enabled", True):
        return x
    if entry.get("kind", "decough") == "harmonic_clamp":
        return harmonic_clamp(x, sr, **entry["params"])
    preset = PRESETS.get(entry.get("preset"), {})
    setting = lambda k: entry.get(k, preset.get(k))   # the entry's own value wins, also when it is null
    params = dict(preset.get("params", {}), **entry.get("params", {}))
    if entry.get("windows"):
        params["windows"] = tuple(tuple(w) for w in entry["windows"])
    events = [tuple(e) for e in entry["events"]]
    if entry.get("aggressive"):
        params, events = _more_aggressive(params, events, len(x) / sr)
    y = decough(x, sr, events=events, **params)
    below, above, low = setting("below_hz"), setting("above_hz"), setting("low_params")
    at_edge = any(a < 0.015 or b > len(x) / sr - 0.015 for a, b in events)   # 0.015: decough's gap, so nothing beside it
    if below or above:
        y = band_limit(x, y, sr, below, above, at_edge)
    if above and low is not None:
        # below `above`, repair again with the settings for that band (a click's thump needs a longer window)
        y_low = decough(x, sr, events=events, **dict(params, **low))
        y = y + band_limit(x, y_low, sr, above, None, at_edge) - x
    return y


def _more_aggressive(params, events, duration):
    """The same repair, reaching further and removing more. Returns (params, events).

    In plain words: for a noise you can still hear after a normal repair. It takes in more time each side, and turns
    down everything in it to the quieter side's level.

    Technically: AGGRESSIVE's settings replace the preset's, except a short window (n below 2048) with its hop and
    smooth. Each event grows by extend_s at both ends, kept inside the recording.
    """
    changed = dict(params, **AGGRESSIVE["params"])
    if params.get("n", 2048) < 2048:   # a click preset keeps its short window: a long one lets the spikes through
        changed.update({k: params[k] for k in ("n", "hop", "smooth") if k in params})
    ext = AGGRESSIVE["extend_s"]
    return changed, [(max(0.0, a - ext), min(duration, b + ext)) for a, b in events]
