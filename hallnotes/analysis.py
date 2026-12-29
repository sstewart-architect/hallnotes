# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Analyze a live recording before touching it.

Everything here is deterministic measurement: loudness, peaks, stereo correlation, clipping,
room level, noise floor, a decoded-MP3 check, structure (room / applause / music / ring-out) and
noise candidates. recommend.py turns these numbers into suggested settings.

Most steps are explained twice: "In plain words" for anyone, "Technically" for audio engineers and mathematicians who
want to check or improve them.

In plain words: the recording is cut into moments of a hundredth of a second, and for each one we note how loud it is,
how much of it is low, middle and high, and whether it sounds like a note or like noise. The rest follows from those
notes. Music is where it sounds like notes for a while. Applause is loud, rough and irregular. A cough or a click is a
short burst that isn't like what surrounds it.

Technically: features are computed per 10 ms frame (HOP_S), and detection is thresholds on smoothed features. There is
no trained model, so every result can be traced to a number. Names used throughout:
  x, sr       the samples (two channels, from -1 to 1) and the sample rate
  lv[k]       the level of frame k, in dBFS (level_db)
  F[name][k]  the other features of frame k (frame_features)
  hop         the length of a frame in seconds; k * hop is the time of frame k
  floor       the level of the quietest moments, in dBFS
Averages "over 0.5 s" are running means, centred on the frame unless stated.

How it fits together:
  analyze              everything, as one dict; each measurement below adds its part
  frame_features, level_db                      the notes on each moment
  _room, _lowpass_hz, _clipping, ...            the state of the recording
  room_decay           how long the hall the recording was made in takes to die away
  find_structure       applause and music: _find_applause, then _find_music
  noise_candidates     possible noises: find the events, describe and score each, merge, keep the likeliest

Known limits, for anyone looking for something to improve:
  - The thresholds were tuned on five real recordings. Other instruments, halls and microphones may need other values.
  - Levels are judged against the quietest moments. In a clip with none, such as one of applause alone, applause isn't
    recognized.
  - Music is recognized by its notes. A piece that starts with unpitched percussion or breath sounds may start late, and
    someone singing or speaking before it may be taken for music.
  - Noises are compared with the median of the second around them, so one that lasts longer than about half a second
    raises its own reference and stands out less.
  - Features come from the mono mix, so a sound that is opposite in the two channels is partly hidden.
  - room_decay needs notes that stop and leave the hall ringing. Sustained music (voice, winds, organ) gives few such
    moments, and in a long room (a church) the sound rarely falls far enough between notes, so it reads short there.

Changing this file? Run tools/noise_eval.py before and after, and compare the music start and end on recordings you know.
"""
import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfilt, stft, welch
from scipy.ndimage import maximum_filter1d, median_filter, uniform_filter1d

from . import measure, suggest
from .pipeline import load

HOP_S = 0.01  # feature frame hop (10 ms)


# ---------- helpers ----------
def _db(p):
    """Power to dB. The floor of 1e-20 (-200 dB) avoids the log of zero."""
    return 10 * np.log10(np.maximum(p, 1e-20))


def _smooth(v, seconds, **kw):
    """Running average over this many seconds of frames."""
    return uniform_filter1d(v, int(seconds / HOP_S), **kw)


def _frames_in(spans, nf):
    """A boolean per frame: is it inside any of these [start, end] spans (seconds)?"""
    inside = np.zeros(nf, bool)
    for a, b in spans:
        inside[int(a / HOP_S):int(b / HOP_S)] = True
    return inside


def _segments(mask, hop, min_len=0.0, gap=0.0):
    """The stretches where something is true, as [[start, end], ...] in seconds.

    In plain words: turns "yes, yes, no, yes" for each moment into "from here to there", ignoring short interruptions.

    Technically: mask is a boolean per frame of `hop` seconds. Interruptions of up to `gap` seconds are bridged first,
    then stretches shorter than min_len are dropped.
    """
    idx = np.where(mask)[0]
    if not len(idx):
        return []
    segs, s, p = [], idx[0], idx[0]
    for i in idx[1:]:
        if (i - p) * hop > gap + hop:
            segs.append([s, p])
            s = i
        p = i
    segs.append([s, p])
    return [[round(a * hop, 2), round((b + 1) * hop, 2)] for a, b in segs if (b + 1 - a) * hop >= min_len]


# ---------- what each moment sounds like ----------
def frame_features(x, sr, chunk_s=30.0):
    """What the sound is like every 10 ms: how much there is in each range of pitch, and how noise-like it is.

    In plain words: a note puts its energy in a few thin lines, while a cough or applause spreads it over everything.
    "Flatness" measures this, from near 0 for a pure note to around 0.5 for steady hiss.

    Technically: an STFT of the mono mix (Hann window, 2048 samples up to 50 kHz, 4096 above: about 43 ms either way).
    Returns a dict of arrays with one value per frame, as power (not dB):
      sub, low, mid, hi, hi4k, hi8k   the power in each band (`bands` below, in Hz)
      all                             the power at all frequencies
      flat_hi, flat_mid               spectral flatness, geometric mean / arithmetic mean of the bins' power, for
                                      1.5-12 kHz and 300 Hz-8 kHz
    and two arrays with one value per frequency: freqs (Hz), and spectrum_db, the average spectrum of the louder half of
    the frames. It works through the recording chunk_s seconds at a time to save memory.
    """
    mono = x.mean(1)
    hop = int(round(sr * HOP_S))
    n = 2048 if sr <= 50000 else 4096
    f = np.fft.rfftfreq(n, 1 / sr)
    bands = {"low": (30, 150), "mid": (300, 3000), "hi": (1500, 12000), "hi4k": (4000, sr / 2), "hi8k": (8000, sr / 2),
             "sub": (10, 40)}
    masks = {k: (f >= lo) & (f < hi) for k, (lo, hi) in bands.items()}
    fl_hi = masks["hi"]
    fl_mid = (f >= 300) & (f < 8000)
    feats = {k: [] for k in list(bands) + ["all", "flat_hi", "flat_mid"]}
    spec_sum = np.zeros(len(f))
    spec_cnt = 0
    # Frame k is centred on sample k*hop, the same 10 ms grid as level_db, with no frames lost between
    # chunks (each chunk reads n - hop samples into the next). Before, every 30 s chunk dropped 4 frames
    # and frames were timed by their start, so times drifted early: 0.19 s at 2:05, about 0.5 s by 6 min.
    nf = len(mono) // hop
    padded_mono = np.pad(mono, (n // 2, n))
    K = int(chunk_s / HOP_S)
    for k0 in range(0, nf, K):
        k1 = min(nf, k0 + K)
        seg = padded_mono[k0 * hop:(k1 - 1) * hop + n]
        _, _, Z = stft(seg, sr, nperseg=n, noverlap=n - hop, boundary=None, padded=False)
        P = (np.abs(Z) ** 2).astype(np.float64)
        for k, m in masks.items():
            feats[k].append(P[m].sum(0))
        tot = P.sum(0)
        feats["all"].append(tot)
        for key, m in (("flat_hi", fl_hi), ("flat_mid", fl_mid)):
            Q = P[m] + 1e-20
            feats[key].append(np.exp(np.log(Q).mean(0)) / Q.mean(0))
        loud = tot > np.percentile(tot, 50)
        spec_sum += P[:, loud].sum(1)
        spec_cnt += loud.sum()
    out = {k: np.concatenate(v) for k, v in feats.items()}
    out["spectrum_db"] = _db(spec_sum / max(spec_cnt, 1))
    out["freqs"] = f
    return out


def level_db(x, sr):
    """How loud the recording is, every 10 ms.

    Technically: the RMS level in dBFS, from the samples themselves (no STFT), averaging the power of the channels.
    """
    hop = int(round(sr * HOP_S))
    nb = len(x) // hop
    p = (x[:nb * hop] ** 2).mean(1).reshape(nb, hop).mean(1)
    return _db(p)


def _features(x, sr):
    """level_db and frame_features, cut to the same number of frames. Returns (lv, F)."""
    lv = level_db(x, sr)
    F = frame_features(x, sr)
    nf = min(len(lv), len(F["all"]))
    return lv[:nf], {k: (v[:nf] if k not in ("spectrum_db", "freqs") else v) for k, v in F.items()}


# ---------- the state of the recording ----------
def clipping_runs(x, thr=0.999, min_run=3):
    """Where the recording is clipped: too loud for the recorder, so the tops of the waves are cut off.

    Technically: runs of at least min_run samples in a row at or above thr of full scale, in either channel. A single
    sample there can be a genuine peak; several in a row are a flat top. Returns the (starts, ends) in samples.
    """
    a = (np.abs(x) >= thr).any(1).astype(np.int8)
    d = np.diff(np.r_[0, a, 0])
    starts, ends = np.where(d == 1)[0], np.where(d == -1)[0]
    keep = (ends - starts) >= min_run
    return starts[keep], ends[keep]


def _clipping(x, sr):
    """How many times the recording is clipped, and when (the first 30)."""
    starts, _ = clipping_runs(x)
    return {"clipping_runs": int(len(starts)), "clipping_times": [round(float(s) / sr, 2) for s in starts[:30]]}


def _lr_correlation(x, sr, lv):
    """How alike the left and right channels are.

    In plain words: 1 means the same sound in both (mono), around 0 means unrelated, so very wide, and below 0 means they
    partly cancel when played through one speaker.

    Technically: Pearson correlation of the samples, over the frames louder than the median frame, so that room noise
    between the notes doesn't count.
    """
    loud = np.repeat(lv > np.percentile(lv, 50), int(round(sr * HOP_S)))[:len(x)]
    xs = x[:len(loud)][loud] if loud.any() else x
    return round(float(np.corrcoef(xs[:, 0], xs[:, 1])[0, 1]), 2)


def _room(x, sr, lv, F):
    """The sound of the empty room, and what is in it.

    In plain words: finds the quietest moments, where only the room is heard, and asks how loud it is, whether it has hiss
    or rumble, and whether someone cut to pure silence.

    Technically:
      room_dbfs          the 3rd percentile of the level averaged over 0.5 s
      quietest_second    the second with the lowest average level (averaged in dB)
      noise_floor_lsb16  the standard deviation of its samples, in steps of a 16-bit file. Around 1 or below, the
                         16-bit format itself sets the floor
      highs_in_gaps_db   room_dbfs plus the share (dB) of that second's power above 8 kHz: its hiss
      sub40_in_gaps_db   the same for 10-40 Hz: its rumble
      digital_silence_s  the total length of stretches of at least 0.1 s where every sample is exactly zero, which no
                         microphone produces
    """
    hop, nf, out = HOP_S, len(lv), {}
    room = float(np.percentile(_smooth(lv, 0.5), 3))
    out["room_dbfs"] = round(room, 1)
    w = int(1.0 / hop)
    qi = int(np.argmin(uniform_filter1d(lv, w)[w // 2: nf - w // 2])) if nf > w else 0
    q0, q1 = qi * hop, qi * hop + 1.0
    seg = x[int(q0 * sr):int(q1 * sr)]
    out["quietest_second"] = [round(q0, 2), round(q1, 2)]
    out["noise_floor_lsb16"] = round(float(seg.std() * 32768), 2) if len(seg) else 0.0
    quiet = slice(int(q0 / hop), int(q1 / hop))
    share = lambda band: float(_db(F[band][quiet].mean() / max(F["all"][quiet].mean(), 1e-20)))
    out["highs_in_gaps_db"] = round(room + share("hi8k"), 1)
    out["sub40_in_gaps_db"] = round(room + share("sub"), 1)
    zero = np.diff(np.r_[0, (x == 0).all(1).astype(np.int8), 0])
    runs = np.where(zero == -1)[0] - np.where(zero == 1)[0]
    out["digital_silence_s"] = round(float(runs[runs >= int(0.1 * sr)].sum()) / sr, 2)
    return out


def _lowpass_hz(F, sr):
    """Was this file made from an MP3? Returns the frequency where the highs stop, or None if they don't.

    In plain words: an MP3 throws away the highest sounds, with a sudden edge. A real recording fades out gradually.

    Technically: on the average spectrum of the louder frames, the cutoff is the highest frequency above 12 kHz that is
    still within 35 dB of the 8-12 kHz average. It is reported when it is below 19 kHz and what lies beyond it (from 500 Hz
    above, up to 20 kHz) averages more than 45 dB below the 8-12 kHz average. Needs a sample rate of 44.1 kHz or more.
    """
    if sr < 44100:
        return None
    fq, sp = F["freqs"], F["spectrum_db"]
    ref = sp[(fq >= 8000) & (fq < 12000)].mean()
    above = np.where((fq > 12000) & (sp > ref - 35))[0]
    cutoff = float(fq[above[-1]]) if len(above) else 12000.0
    beyond = sp[(fq > cutoff + 500) & (fq < min(20000, sr / 2 - 500))]
    if cutoff < 19000 and len(beyond) and ref - beyond.mean() > 45:
        return round(cutoff, -2)
    return None


# ---------- applause and music ----------
def find_structure(lv, F, dur):
    """Where the music and the applause are. Returns (music start, music end, applause spans, smoothed level).

    In plain words: first find the clapping, then the stretch that sounds like notes outside it. Clapping found in the
    middle of the music is dropped: it was a loud, rough passage.

    Technically: levels are measured against the quietest moments (the 1st percentile of the level over 0.5 s), because a
    quiet opening can be the quietest part of a recording: a level rule placed an orchestral recording's start at 21 s
    when its strings start at about 3 s. Applause is kept if it ends by 0.5 s after the music start, or starts no
    earlier than 1 s before the music end. Tuned on five real recordings.
    """
    flat = _smooth(F["flat_mid"], 0.3)   # low: notes. High: noise
    level = _smooth(lv, 0.2)
    floor = float(np.percentile(_smooth(lv, 0.5), 1))
    applause = _find_applause(F, flat, level, floor)
    start, end = _find_music(flat, level, floor, _frames_in(applause, len(lv)), dur)
    applause = [s for s in applause if s[1] <= start + 0.5 or s[0] >= end - 1.0]
    return start, end, applause, level


def _find_applause(F, flat, level, floor):
    """Stretches of clapping, [[start, end], ...].

    In plain words: clapping is loud, it isn't made of notes, and it crackles: the high sounds jump up and down from one
    moment to the next, as each pair of hands claps at its own time.

    Technically: a frame claps if its flatness (300 Hz-8 kHz, over 0.3 s) is above 0.04, its level is more than 15 dB over
    the floor, and its "flutter" is above 0.7: the average change in dB of the 1.5-12 kHz band from one frame to the next,
    over 0.5 s. A stretch needs a majority of such frames over 0.5 s, for at least 1.5 s, and may be interrupted for up to
    0.5 s. Applause dies away, so each stretch then goes on for as long as it stays 10 dB over the floor with a flatness
    above 0.02. Stretches that meet are joined.
    """
    hop, nf = HOP_S, len(flat)
    flutter = _smooth(np.r_[0.0, np.abs(np.diff(_db(F["hi"])))], 0.5)
    clap = (flat > 0.04) & (level > floor + 15) & (flutter > 0.7)
    clap = _smooth(clap.astype(float), 0.5) > 0.5
    applause = []
    for a, b in _segments(clap, hop, min_len=1.5, gap=0.5):
        k = int(b / hop)
        while k < nf - 1 and level[k] > floor + 10 and flat[k] > 0.02:
            k += 1
        b = round(k * hop, 2)
        if applause and a <= applause[-1][1]:
            applause[-1][1] = max(applause[-1][1], b)
        else:
            applause.append([float(a), float(b)])
    return applause


def _find_music(flat, level, floor, in_app, dur):
    """Where the music starts and ends, in seconds. (0, dur) if no music is found.

    In plain words: the music starts at the first moment followed by a good second of notes, and ends after the last one.
    A soft first note can begin as little more than breath or bow noise, so we step back to where the sound first rose out
    of the silence. At the end we wait for the last note to ring out.

    Technically: a frame is tonal if its flatness is below 0.06 and its level more than 4 dB over the floor, outside the
    applause.
      start  the first frame with over 70% tonal frames in the second after it, then back while the level stays 4 dB over
             the floor, at most 4 s
      end    the last frame with over 50% tonal frames in the second before it, then on while the level stays 6 dB over the
             floor, at most 4 s
    Neither step goes into applause.
    """
    hop, nf = HOP_S, len(flat)
    t = np.arange(nf) * hop
    tonal = ((flat < 0.06) & (level > floor + 4) & ~in_app).astype(float)
    w = int(1.0 / hop)
    ahead = uniform_filter1d(tonal, w, origin=-(w // 2))        # the share of tonal frames in the second after
    starts = np.where(ahead > 0.7)[0]
    if not len(starts):
        return 0.0, dur
    i = j = starts[0]
    while j > 0 and level[j - 1] > floor + 4 and not in_app[j - 1] and (i - j) * hop < 4.0:
        j -= 1
    start = j * hop
    behind = uniform_filter1d(tonal, w, origin=w // 2 - 1)      # and in the second before
    last = np.where((behind > 0.5) & (t > start))[0]
    e = k = last[-1] if len(last) else i
    while k < nf - 1 and level[k + 1] > floor + 6 and not in_app[k + 1] and (k - e) * hop < 4:
        k += 1
    return start, (k + 1) * hop


def _structure_report(x, sr, lv, start, end, applause, res, dur):
    """The times found, and how loud the music and the end applause are.

    Technically: music_level_p99 is the 99th percentile of the level in the music. lufs_music and lra_music (loudness and
    loudness range, EBU R128) are measured on the music only, so applause doesn't count; if that fails, the whole file's
    are used. `res` is what has been measured so far.
    """
    hop = HOP_S
    out = {"music_start": round(start, 2), "music_end": round(min(end, dur), 2),
           "entrance_applause": [s for s in applause if s[1] <= start + 0.5],
           "end_applause": [s for s in applause if s[0] >= end - 1.0], "applause": applause}
    music = slice(int(start / hop), int(end / hop))
    out["music_level_p99"] = round(float(np.percentile(lv[music], 99)), 1) if end > start else None
    if out["end_applause"]:
        a, b = out["end_applause"][0]
        out["end_applause_peak_db"] = round(float(lv[int(a / hop):int(b / hop)].max()), 1)
        out["end_applause_clipped"] = any(a <= ct <= b + 0.5 for ct in res["clipping_times"])
    try:
        I, _, LRA = measure.lufs(x[int(start * sr):int(end * sr)], sr)
        out.update(lufs_music=round(I, 1), lra_music=round(LRA, 1))
    except Exception:
        out.update(lufs_music=res["lufs_file"], lra_music=res["lra_file"])
    return out


# ---------- everything ----------
def peaks(x, sr, n=4000, t0=None):
    """The waveform to draw: the lowest and highest sample of the mono mix in each of about n equal blocks, and of each
    of the first two channels for a stereo recording ("ch": [left, right], for the Stereo view).
    "dt" is the length of a block in seconds; t0, if given, is where x starts in the recording."""
    blk = max(1, len(x) // max(1, n))
    nb = len(x) // blk

    def minmax(sig):
        m = sig[:nb * blk].reshape(nb, blk) if nb else np.zeros((0, 1), np.float32)
        return {"min": np.round(m.min(1), 4).tolist() if nb else [], "max": np.round(m.max(1), 4).tolist() if nb else []}

    out = dict(minmax(x.mean(1)), dt=blk / sr)
    if x.shape[1] >= 2:
        out["ch"] = [minmax(x[:, 0]), minmax(x[:, 1])]
    if t0 is not None:
        out["t0"] = t0
    return out


def _sub40_in_music(F, start, end):
    """How much of the music's sound is rumble, below the lowest notes.

    In plain words: almost no instrument plays below 40 Hz (a double bass's lowest E is 41 Hz), so sound down there
    during the music is mostly ventilation, traffic or the stage. A lot of it suggests a low cut (the EQ tab).

    Technically: the power in 10-40 Hz (the `sub` band of _features) as a share of all the power, both averaged over
    the frames from the music start to its end, in dB. Around -40 to -50 dB in a quiet hall; -25 in one with clear rumble.
    """
    s = slice(int(start / HOP_S), max(int(start / HOP_S) + 1, int(end / HOP_S)))
    return round(float(_db(F["sub"][s].mean() / max(F["all"][s].mean(), 1e-20))), 1)


def music_spectrum(x, sr, start, end):
    """The music's average spectrum in thirds of an octave.

    In plain words: how the music's sound is spread from low to high, which the EQ tab draws behind its curve. Its
    peaks are mostly the piece's own notes (music centred on a key puts its energy at a few pitches); a room's boom can
    add one. The two can't be told apart from these numbers, so nothing is suggested from them: it is there to look at
    while you listen. On four approved concert recordings of strings, neighbouring bands differed by up to about 13 dB.

    Technically: Welch's average power spectrum (16384-point Hann windows, half overlap) of the left and right channels
    averaged, from start to end, averaged over bands a third of an octave wide centred on 50 Hz * 2^(k/3) up to 12 kHz
    (the mean power density, so a band's level doesn't depend on how many frequency bins fall in it).
    Returns hz (the centres, rounded) and db (each band's level against the loudest band, so 0 at the top).
    """
    a, b = int(max(0.0, start) * sr), int(end * sr)
    if b - a < 16384:
        a, b = 0, len(x)
    y = x[a:b].mean(axis=1) if x.ndim > 1 else x[a:b]
    f, P = welch(y, sr, nperseg=min(16384, len(y)))
    cen = 50.0 * 2 ** (np.arange(int(np.log2(12000 / 50) * 3) + 1) / 3)
    cen = cen[cen * 2 ** (1 / 6) < sr / 2]
    def band(c):   # a band too narrow to hold a bin (a short recording) takes the nearest one
        sel = (f >= c * 2 ** (-1 / 6)) & (f < c * 2 ** (1 / 6))
        return P[sel].mean() if sel.any() else P[np.argmin(np.abs(f - c))]
    L = np.array([10 * np.log10(band(c) + 1e-30) for c in cen])
    return {"hz": [int(round(c)) for c in cen], "db": np.round(L - L.max(), 1).tolist()}


# How room_decay measures the hall's decay, and how its reading is corrected.
#   bands     the octave bands it measures in, Hz
#   win_s     each fall is measured over this long
#   below_db  only falls that start this many dB under the loudest moment of the look_s seconds before (the late part
#             of a fall, after the note's own sound has stopped, which is the hall's)
#   floor_db  and stay this many dB above the quietest moments (the room noise)
#   rise_db   no frame may rise by more than this (a new note)
#   min_dbs   only falls steeper than this many dB per second
#   r2        and this straight (the share of the level's variation a straight line explains)
# Checked with tools/room_eval.py: anechoic orchestra recordings played through eight measured rooms from open datasets
# (a 1.0 s theatre to a 3.8 s church), at the rooms' own seats and with the direct sound 10 dB stronger, as close
# microphones give. Where 30 or more falls were found, the reading was 1.00 of the room's true decay (its T30 from 500
# Hz to 2 kHz) in the median, and between 0.70 and 1.27 of it in 8 cases out of 10. A long room reads short: the church
# read 1.4 to 1.9 s, from fewer than 100 falls.
ROOM_DECAY = dict(bands=(500, 1000, 2000), win_s=0.3, look_s=2.0, below_db=12.0, floor_db=6.0, rise_db=1.5, min_dbs=8.0,
                  r2=0.9)


def room_decay(x, sr, start, end):
    """How long the hall the recording was made in takes to die away (its reverberation time, RT60).

    In plain words: when a note stops, what you hear next is the hall: its sound fades at a rate set by the room, the
    same for every note. This finds moments where the sound is fading steadily after a note, measures how fast, and
    takes the typical rate. Close microphones and music without rests give few such moments, so the answer comes with
    how many were found and whether the pitches agree, for recommend.py to say how sure it is.

    Technically: the mono mix from start to 3 s after end, filtered in each octave band of ROOM_DECAY["bands"] (third-
    order Butterworth band passes), as 10 ms frame levels in dB (smoothed over 3 frames). In every window of win_s the
    level is fitted with a straight line; the window counts as a fall when it starts below_db under the loudest frame of
    the look_s before it, stays floor_db above the 5th percentile of the levels, rises by no more than rise_db from one
    frame to the next, falls faster than min_dbs, and the fit's R^2 is above r2. Each fall's slope s (dB/s) gives a
    decay time -60 / s. Returns
      rt60_s      the median over all falls (None with no falls); see ROOM_DECAY for how close it comes
      falls       how many falls were found
      bands       for each band: [falls, median decay in s or None]
    """
    P = ROOM_DECAY
    a, b = int(max(0.0, start) * sr), min(len(x), int((end + 3.0) * sr))
    y = (x[a:b].mean(axis=1) if x.ndim > 1 else x[a:b]).astype(np.float32)
    hop = int(sr * HOP_S)
    w = int(P["win_s"] / HOP_S)
    tc = np.arange(w) * HOP_S
    tc -= tc.mean()
    every, bands = [], {}
    for fc in P["bands"]:
        hi = min(fc * 2 ** 0.5, 0.45 * sr)
        yb = sosfilt(butter(3, [fc / 2 ** 0.5, hi], "band", fs=sr, output="sos"), y)
        nb = len(yb) // hop
        if nb < 2 * w:
            bands[fc] = [0, None]
            continue
        L = _db(uniform_filter1d((yb[:nb * hop].reshape(nb, hop).astype(np.float64) ** 2).mean(1), 3))
        floor = np.percentile(L, 5)
        before = int(P["look_s"] / HOP_S)
        loudest = maximum_filter1d(L, before, origin=before // 2 - 1)   # the loudest of the look_s before each frame
        W = np.lib.stride_tricks.sliding_window_view(L, w)
        mean = W.mean(1)
        slope = ((W - mean[:, None]) @ tc) / (tc ** 2).sum()
        resid = W - mean[:, None] - slope[:, None] * tc
        r2 = 1 - (resid ** 2).sum(1) / np.maximum(((W - mean[:, None]) ** 2).sum(1), 1e-9)
        ok = ((W[:, 0] <= loudest[:len(W)] - P["below_db"]) & (W.min(1) >= floor + P["floor_db"])
              & (np.diff(W, axis=1).max(1) <= P["rise_db"]) & (slope < -P["min_dbs"]) & (r2 > P["r2"]))
        s = slope[ok]
        every.extend(s.tolist())
        bands[fc] = [int(len(s)), round(float(-60 / np.median(s)), 2) if len(s) else None]
    rt = round(float(-60 / np.median(every)), 2) if every else None
    return {"rt60_s": rt, "falls": len(every), "bands": bands}


def analyze(path, max_candidates=15):
    """Measure a recording. Returns a dict of numbers, times (seconds in the recording) and noise candidates, which the
    Analysis tab shows and recommend.py reads. Nothing is changed or written.

    noise_candidates holds the max_candidates likeliest, in time order; more_candidates every other one found, likeliest
    first, for the Noises tab's Show more. Their ranks continue from the first list's."""
    info = sf.info(path)
    x, sr = load(path)
    dur = len(x) / sr
    res = {"path": path, "sr": sr, "channels": info.channels, "subtype": info.subtype, "duration": round(dur, 2)}
    res["peak_dbfs"] = round(float(20 * np.log10(np.abs(x).max() + 1e-12)), 1)
    I, TP, LRA = measure.lufs(x, sr)
    res.update(lufs_file=round(I, 1), true_peak=round(TP, 1), lra_file=round(LRA, 1))

    lv, F = _features(x, sr)
    res["lr_correlation"] = _lr_correlation(x, sr, lv) if info.channels >= 2 else 1.0
    res.update(_clipping(x, sr))
    res.update(_room(x, sr, lv, F))
    res["lowpass_hz"] = _lowpass_hz(F, sr)

    start, end, applause, level = find_structure(lv, F, dur)
    res.update(_structure_report(x, sr, lv, start, end, applause, res, dur))
    res["sub40_in_music_db"] = _sub40_in_music(F, start, end)
    res["music_spectrum"] = music_spectrum(x, sr, start, end)
    res["room_decay"] = room_decay(x, sr, start, end)
    res["room_at_target_dbfs"] = None  # filled by recommend() with the chosen target

    every = noise_candidates(x, sr, F, lv, start, end, _frames_in(applause, len(lv)), None)
    res["noise_candidates"] = _likeliest([dict(h) for h in every if h["rank"] <= max_candidates], max_candidates)
    res["more_candidates"] = sorted((h for h in every if h["rank"] > max_candidates), key=lambda h: h["rank"])
    suggest.suggest_all(x, sr, res["noise_candidates"] + res["more_candidates"])   # the preset for each (Noises tab)
    res["peaks"] = peaks(x, sr)
    step = max(1, len(lv) // 4000)
    res["envelope"] = {"dt": HOP_S * step, "db": np.round(level[::step], 1).tolist()}
    return res


# ---------- possible noises ----------
# How a candidate is scored (tuned on the known noises of five real recordings: coughs, breaths, clicks,
# bursts, thumps, against music that set off the old detector). Higher = more likely a noise.
#   flat      points for being noise-like: flatness (0 to about 0.5) times this
#   low_over  a low-band rise counts only beyond this many dB
#   sustain   points lost for each dB the music is louder after the event than before it
NOISE_SCORE = dict(flat=20.0, low_over=8.0, sustain=1.0)

# How far a candidate's start and end reach. A noise is found where it jumps out most, but a breath often begins
# softly and a beep can swell in, so the found part can start too late for a repair made from it.
#   rise_db  the span grows while its band is still this many dB over its running median (detection needs 6 to 10)
#   max_s    by at most this many seconds on each side
NOISE_EDGE = dict(rise_db=3.0, max_s=0.3)

# When a noisy event is called a sniff (or breath) rather than a cough, rustle or burst.
# In plain words: a sniff is a soft hiss almost all at the very top, a tenth of a second or longer, that leaves the
# middle and the bass nearly alone.
# Technically: tuned with tools/sniff_eval.py, on 51 open sniff recordings mixed through a hall into five chamber
# recordings at known times. Of the 42 detector events on those sniffs, the rule below names 27, against 8 for the
# rule it replaced, and it names fewer of the noises listeners had confirmed were not sniffs (3 of 7, against 7).
# Tuned on four of the recordings at a time and checked on the fifth, the same rule was chosen four times out of
# five. Known limit: on real recordings sniffs and some high, soft bow or key noises look alike in these numbers
# (one of three confirmed real sniffs is named), so the label is a hint to listen, as every guess is. Only the label
# changes: the score, and so the list, are the same.
#   top_db    the > 4 kHz band rises at least this many dB more than 1.5-12 kHz as a whole
#   mid_db    the middle (300 Hz-3 kHz) rises less than this
#   low_db    the bass (30-150 Hz) rises less than this
#   flat      noise-like at least this much (flatness of 1.5-12 kHz)
#   min_s     lasts at least this many seconds
NOISE_SNIFF = dict(top_db=6.0, mid_db=7.0, low_db=7.0, flat=0.05, min_s=0.08)


def band_rises(F):
    """The level of each band the detector watches, and how far it jumps out from the second around it.

    Technically: level is 10 log10 of each band's power per 10 ms frame (hi 1.5-12 kHz, hi4k above 4 kHz, low 30-150 Hz,
    mid 300 Hz-3 kHz); rise is that minus its running median over 1 s. Returns (level, rise), dicts of arrays in dB.
    """
    level = {k: _db(F[k]) for k in ("hi", "hi4k", "low", "mid")}
    rise = {k: v - median_filter(v, size=int(1.0 / HOP_S) + 1, mode="nearest") for k, v in level.items()}
    return level, rise


def noise_candidates(x, sr, F, lv, onset, end, in_app, max_n=15):
    """Find events that may be noises, anywhere outside the applause (a cough before the detected music
    start is still in the master), and return the max_n most likely, in time order.

    In plain words: looks for moments that suddenly jump out from the second around them, with the hiss of a cough, the
    sharpness of a click or the boom of a thump. Music does that too, when a note starts. But a note stays, while a noise
    comes and goes, so events after which the music stays louder are put lower on the list. These are suggestions to
    listen to, not verdicts.

    Technically: events are found where the 1.5-12 kHz band rises > 6 dB over its 1 s running median with some
    noise-like flatness (> 0.12, measured on that band only, so a solo instrument doesn't hide it), the
    band above 4 kHz rises > 8 dB, or the 30-150 Hz band rises > 10 dB (thumps). Each is scored by
      high-band rise + 20 x flatness + (low-band rise - 8 dB, if positive) - (level gain after it, if positive)
    Low-band hits at the loudest moments with harmonic energy are flagged as likely accents.

    Each candidate has t0, t1 (seconds), kind, guess (in words), rise_db, score, at_loud_peak, rank (1 = most likely a
    noise) and n (its number in time order). t0 and t1 reach over the noise's softer start and end (_grow).
    """
    level, rise = band_rises(F)
    inside = ~in_app[:len(lv)]
    found = ((rise["hi"] > 6) & (F["flat_hi"] > 0.12)) | (rise["hi4k"] > 8) | (rise["low"] > 10)
    loud = _loudest_level(lv, onset, end, inside)
    hits = [_describe(a, b, level, rise, F["flat_hi"], lv, loud) for a, b in _segments(found & inside, HOP_S, gap=0.05)]
    for h in hits:
        h["t0"], h["t1"] = _grow(h["t0"], h["t1"], rise, h["kind"], inside)
    return _likeliest(_merge_close(hits), max_n)


def _grow(a, b, rise, kind, inside):
    """Where an event really starts and ends, for the repair made from it. Returns (t0, t1) in seconds.

    In plain words: the detector finds the moment a noise jumps out most. A breath often starts softly before its
    loud part, and a beep can swell in, so a repair made from that moment alone leaves the soft start audible. This
    reaches back and forward while the noise is still clearly above the sound around it.

    Technically: from the event's frames, each edge moves one 10 ms frame at a time while the event's band (30-150 Hz
    for a thump, else the larger of the 1.5-12 kHz and > 4 kHz bands) rises more than NOISE_EDGE["rise_db"] over its
    1 s running median, by at most NOISE_EDGE["max_s"], and never into the applause. Only the reported span changes:
    the score and the description are measured on the part that was found.
    """
    hop, E = HOP_S, NOISE_EDGE
    up = rise["low"] if kind == "low" else np.maximum(rise["hi"], rise["hi4k"])
    up = (up > E["rise_db"]) & inside[:len(up)]
    n, reach = len(up), int(round(E["max_s"] / hop))
    ia, ib = int(round(a / hop)), int(round(b / hop))
    lo, hi = ia, ib
    while lo > max(0, ia - reach) and up[lo - 1]:
        lo -= 1
    while hi < min(n, ib + reach) and up[hi]:
        hi += 1
    return round(lo * hop, 2), round(hi * hop, 2)


def _loudest_level(lv, onset, end, inside):
    """The level of the loudest moments in the music: the 99.5th percentile, leaving out applause. Infinite if there is
    nothing but applause, so that nothing counts as loud."""
    if not inside.any():
        return np.inf
    t = np.arange(len(lv)) * HOP_S
    music = (t >= onset) & (t <= end) & inside
    return np.percentile(lv[music if music.any() else inside], 99.5)


def _describe(a, b, level, rise, flat_hi, lv, loud):
    """Measure one event from a to b (seconds), and say what it may be.

    In plain words: how far it jumps out, whether it sounds like noise, and whether the music is louder afterwards. A
    thump is mostly low; a sniff or breath is a soft hiss at the very top that leaves the middle and the bass alone; a
    cough or rustle is noisy and lasts a while, and reaches lower; a click is over in an instant.

    Technically, over the event's frames:
      high     the largest rise of the 1.5-12 kHz or the > 4 kHz band, in dB
      low      the largest rise of the 30-150 Hz band
      flat     the average flatness of 1.5-12 kHz
      sustain  the median level of 300 Hz-3 kHz from 0.15 to 0.5 s after it, minus that from 0.5 to 0.05 s before it: a
               note entering makes this positive
    An accent is loud AND has harmonic (mid-band) energy, while a thump is low-band only: that is at_loud_peak.
    """
    hop, nf, W = HOP_S, len(lv), NOISE_SCORE
    ia, ib = int(a / hop), max(int(b / hop), int(a / hop) + 1)
    pre, post = slice(max(0, ia - 50), max(1, ia - 5)), slice(min(nf - 1, ib + 15), min(nf, ib + 50))
    peak = lambda band: rise[band][ia:ib].max()
    high, low = float(max(peak("hi"), peak("hi4k"))), float(peak("low"))
    S = NOISE_SNIFF
    sniff = (b - a >= S["min_s"] and peak("hi4k") - peak("hi") >= S["top_db"] and peak("mid") < S["mid_db"]
             and low < S["low_db"] and flat_hi[ia:ib].mean() >= S["flat"])
    flat = float(flat_hi[ia:ib].mean())
    sustain = float(np.median(level["mid"][post]) - np.median(level["mid"][pre])) if post.stop > post.start else 0.0
    score = high + W["flat"] * flat + max(low - W["low_over"], 0.0) - W["sustain"] * max(sustain, 0.0)
    at_loud_peak = bool(lv[max(0, ia - 5):ib + 5].max() >= loud and peak("mid") > 6)
    if low - W["low_over"] > high:
        kind = "low"
        guess = "likely a strong accent (coincides with a loud peak)" if at_loud_peak else "thump / knock"
    elif sniff:
        kind, guess = "high", "sniff or breath"
    elif b - a >= 0.12 and flat > 0.15:
        kind, guess = "high", "cough or rustle"
    elif b - a <= 0.05:
        kind, guess = "high4k" if peak("hi4k") >= peak("hi") else "high", "click or sharp attack"
    else:
        kind, guess = "high", "burst or click"
    if sustain > 4:
        guess += "; the level stays up after it, so it may be a note entering"
    return dict(t0=round(float(a), 2), t1=round(float(b), 2), kind=kind, rise_db=round(max(high, low), 1), guess=guess,
                at_loud_peak=at_loud_peak, score=round(score, 1))


def _merge_close(hits):
    """One event, even if its parts were found separately (a cough's lead-in and burst).

    Technically: events less than 0.15 s apart become one, described by its highest-scoring part.
    """
    merged = []
    for h in sorted(hits, key=lambda h: h["t0"]):
        if merged and h["t0"] <= merged[-1]["t1"] + 0.15:
            m = merged[-1]
            m["t1"] = max(m["t1"], h["t1"])
            if h["score"] > m["score"]:
                m.update(kind=h["kind"], rise_db=h["rise_db"], guess=h["guess"], score=h["score"])
            m["at_loud_peak"] = m["at_loud_peak"] or h["at_loud_peak"]
        else:
            merged.append(dict(h))
    return merged


def _likeliest(events, max_n):
    """The max_n highest scores (all, with max_n None), ranked (1 = most likely a noise), then numbered in time order."""
    best = sorted(events, key=lambda h: -h["score"])[:max_n]
    for r, h in enumerate(best, 1):
        h["rank"] = r
    best.sort(key=lambda h: h["t0"])
    for i, h in enumerate(best, 1):
        h["n"] = i
    return best


# ---------- the pitch range of a noise ----------
# How noise_range judges what stands out. In 1/6-octave bands:
#   near_s, far_s  the sound beside a moment is measured from near_s to far_s before it, and the same after it
#   over_db        a band counts once it is this many dB over the louder of those two sides
#   quiet_db, fade_db  a band quiet_db below the loudest sound around counts for nothing, fading in over fade_db: a
#                  faint tick in the hiss, far below the music, matters less than a beep at the music's level
#   keep_db        the range keeps the neighbouring bands within keep_db of the band that stands out most
#   sure_db        no answer unless the range found is at least this far above the sound beside it. Measured on one
#                  real recording: spans set just around a beep, a click or a burst gave 7.5 to 25 dB; spans two to four
#                  times longer than a beep gave 2 to 5 dB and the wrong range (a faint high tick, low rumble)
NOISE_RANGE = dict(near_s=0.1, far_s=0.5, over_db=6.0, quiet_db=40.0, fade_db=20.0, keep_db=10.0, sure_db=6.0)


def noise_range(x, sr, a, b):
    """The range of pitch in which the sound from a to b stands out from the sound beside it. Returns a dict with lo and
    hi (Hz), and over_db, how far the noise stands above the sound beside it there; None if nothing stands out.

    In plain words: for a repair whose start and end are already right, this finds where its noise is in pitch, so a
    repair can work only there and leave the music around it alone. A beep is a narrow range, a click a wide one. It
    is a suggestion: on a click right after a note it can pick the note's pitch, so look at the spectrogram. It only
    works when the start and end sit close around the noise: in a longer span something else can stand out more, so
    when nothing stands out clearly it gives no answer rather than a guess.

    Technically: the mono mix from a - 0.8 s to b + 0.8 s, STFT of 4096 samples every 240, averaged into 1/6-octave
    bands from 40 Hz to 16 kHz. Each frame's band level is compared with the louder of the median levels from far_s to
    near_s before it and from near_s to far_s after it (so a note that is there before or after doesn't count). A band's
    excess over over_db, weighted from 0 to 1 by its level between quiet_db and quiet_db - fade_db below the 99th
    percentile of all band levels there, is summed per frame. The frames from a to b within 10% of the highest sum make
    up the noise; its mean excess per band gives the range: the band with the most, and its neighbours within keep_db
    of it (and at least 4 dB over the sides). None if that band's mean excess is under sure_db.
    """
    E = NOISE_RANGE
    m = x.mean(1) if x.ndim > 1 else x
    s0, s1 = max(0, int((a - 0.8) * sr)), min(len(m), int((b + 0.8) * sr))
    hop = 240
    if s1 - s0 < 4096:
        return None
    f, t, Z = stft(m[s0:s1], sr, nperseg=4096, noverlap=4096 - hop)
    t = t + s0 / sr
    edges = 40 * 2 ** (np.arange(0, 54) / 6)
    edges = edges[edges <= min(16000, sr / 2)]
    p = np.abs(Z) ** 2
    P = 10 * np.log10(np.array([p[(f >= lo) & (f < hi)].mean(0) if ((f >= lo) & (f < hi)).any() else np.zeros(p.shape[1])
                                for lo, hi in zip(edges[:-1], edges[1:])]) + 1e-20)
    dt, n = hop / sr, P.shape[1]
    near, far = int(E["near_s"] / dt), int(E["far_s"] / dt)
    side = np.full_like(P, -np.inf)
    for k in range(n):
        for lo, hi in ((k - far, k - near), (k + near, k + far)):
            lo, hi = max(0, lo), min(n, hi)
            if hi > lo:
                side[:, k] = np.maximum(side[:, k], np.median(P[:, lo:hi], axis=1))
    excess = np.where(np.isfinite(side), P - side, 0.0)
    weight = np.clip((P - (np.percentile(P, 99) - E["quiet_db"])) / E["fade_db"], 0, 1)
    score = (np.maximum(excess - E["over_db"], 0) * weight).sum(0)
    inside = (t >= a) & (t <= b)
    if not inside.any() or score[inside].max() <= 0:
        return None
    frames = inside & (score >= 0.1 * score[inside].max())
    d = excess[:, frames].mean(1)
    j = int(np.argmax(d))
    keep = max(4.0, d[j] - E["keep_db"])
    jl, jh = j, j
    while jl > 0 and d[jl - 1] >= keep:
        jl -= 1
    while jh < len(d) - 1 and d[jh + 1] >= keep:
        jh += 1
    if d[j] < E["sure_db"]:
        return None
    return dict(lo=int(round(edges[jl])), hi=int(round(edges[jh + 1])), over_db=round(float(d[j]), 1))
