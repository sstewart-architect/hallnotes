# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Analyze a live recording before touching it.

Everything here is deterministic measurement: loudness, peaks, stereo correlation, clipping,
room level, noise floor, a decoded-MP3 check, structure (room / applause / music / ring-out) and
noise candidates. recommend.py turns these numbers into suggested settings.
"""
import numpy as np
import soundfile as sf
from scipy.signal import stft
from scipy.ndimage import median_filter, uniform_filter1d

from . import measure
from .pipeline import load

HOP_S = 0.01  # feature frame hop (10 ms)


def _db(p):
    return 10 * np.log10(np.maximum(p, 1e-20))


def _segments(mask, hop, min_len=0.0, gap=0.0):
    """Boolean frame mask -> [[t0, t1], ...] seconds, bridging gaps <= gap, dropping runs < min_len."""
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


def frame_features(x, sr, chunk_s=30.0):
    """Per-frame (10 ms) features from a chunked STFT, plus the average spectrum of loud frames."""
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
    """Time-domain RMS level (dBFS) per 10 ms frame, mean of channel powers."""
    hop = int(round(sr * HOP_S))
    nb = len(x) // hop
    p = (x[:nb * hop] ** 2).mean(1).reshape(nb, hop).mean(1)
    return _db(p)


def clipping_runs(x, thr=0.999, min_run=3):
    a = (np.abs(x) >= thr).any(1).astype(np.int8)
    d = np.diff(np.r_[0, a, 0])
    starts, ends = np.where(d == 1)[0], np.where(d == -1)[0]
    keep = (ends - starts) >= min_run
    return starts[keep], ends[keep]


def peaks(x, sr, n=4000):
    """Min/max envelope of the mono mix for drawing a waveform."""
    mono = x.mean(1)
    blk = max(1, len(mono) // n)
    nb = len(mono) // blk
    m = mono[:nb * blk].reshape(nb, blk)
    return {"min": np.round(m.min(1), 4).tolist(), "max": np.round(m.max(1), 4).tolist(), "dt": blk / sr}


def analyze(path, max_candidates=15):
    info = sf.info(path)
    x, sr = load(path)
    dur = len(x) / sr
    res = {"path": path, "sr": sr, "channels": info.channels, "subtype": info.subtype, "duration": round(dur, 2)}
    res["peak_dbfs"] = round(float(20 * np.log10(np.abs(x).max() + 1e-12)), 1)
    I, TP, LRA = measure.lufs(x, sr)
    res.update(lufs_file=round(I, 1), true_peak=round(TP, 1), lra_file=round(LRA, 1))

    lv = level_db(x, sr)
    F = frame_features(x, sr)
    nf = min(len(lv), len(F["all"]))
    lv = lv[:nf]
    F = {k: (v[:nf] if k not in ("spectrum_db", "freqs") else v) for k, v in F.items()}
    hop = HOP_S
    t = np.arange(nf) * hop

    # stereo correlation on frames with signal
    if info.channels >= 2:
        loud = np.repeat(lv > np.percentile(lv, 50), int(round(sr * hop)))[:len(x)]
        xs = x[:len(loud)][loud] if loud.any() else x
        res["lr_correlation"] = round(float(np.corrcoef(xs[:, 0], xs[:, 1])[0, 1]), 2)
    else:
        res["lr_correlation"] = 1.0

    s0, s1 = clipping_runs(x)
    res["clipping_runs"] = int(len(s0))
    res["clipping_times"] = [round(float(s) / sr, 2) for s in s0[:30]]

    # room level and the quietest second
    sm = uniform_filter1d(lv, int(0.5 / hop))
    room = float(np.percentile(sm, 3))
    res["room_dbfs"] = round(room, 1)
    w = int(1.0 / hop)
    qi = int(np.argmin(uniform_filter1d(lv, w)[w // 2: nf - w // 2])) if nf > w else 0
    q0, q1 = qi * hop, qi * hop + 1.0
    seg = x[int(q0 * sr):int(q1 * sr)]
    res["quietest_second"] = [round(q0, 2), round(q1, 2)]
    res["noise_floor_lsb16"] = round(float(seg.std() * 32768), 2) if len(seg) else 0.0
    qf = slice(int(q0 / hop), int(q1 / hop))
    rel = lambda band: float(_db(F[band][qf].mean() / max(F["all"][qf].mean(), 1e-20)))
    res["highs_in_gaps_db"] = round(room + rel("hi8k"), 1)
    res["sub40_in_gaps_db"] = round(room + rel("sub"), 1)
    z = (x == 0).all(1).astype(np.int8)
    d = np.diff(np.r_[0, z, 0])
    zr = (np.where(d == -1)[0] - np.where(d == 1)[0])
    res["digital_silence_s"] = round(float(zr[zr >= int(0.1 * sr)].sum()) / sr, 2)

    # decoded-MP3 check: brick-wall lowpass around 16 kHz
    fq, sp = F["freqs"], F["spectrum_db"]
    res["lowpass_hz"] = None
    if sr >= 44100:
        ref = sp[(fq >= 8000) & (fq < 12000)].mean()
        above = np.where((fq > 12000) & (sp > ref - 35))[0]
        cutoff = float(fq[above[-1]]) if len(above) else 12000.0
        hi_band = sp[(fq > cutoff + 500) & (fq < min(20000, sr / 2 - 500))]
        if cutoff < 19000 and len(hi_band) and ref - hi_band.mean() > 45:
            res["lowpass_hz"] = round(cutoff, -2)

    # structure: music is tonal (low spectral flatness at 300 Hz-8 kHz); applause is loud, irregular clapping
    # (the high band jumps from frame to frame) and not clearly tonal. Measured against the quietest moments
    # (1st percentile), because a quiet opening can be the quietest part of a recording: a level rule placed
    # an orchestral recording's start at 21 s when its strings start at about 3 s. Tuned on five real recordings.
    fm = uniform_filter1d(F["flat_mid"], int(0.3 / hop))
    lvs = uniform_filter1d(lv, int(0.2 / hop))
    floor = float(np.percentile(uniform_filter1d(lv, int(0.5 / hop)), 1))
    hi_db = _db(F["hi"])
    flutter = uniform_filter1d(np.r_[0.0, np.abs(np.diff(hi_db))], int(0.5 / hop))
    clap = (fm > 0.04) & (lvs > floor + 15) & (flutter > 0.7)
    clap = uniform_filter1d(clap.astype(float), int(0.5 / hop)) > 0.5
    applause = []
    for a0, b0 in _segments(clap, hop, min_len=1.5, gap=0.5):
        k = int(b0 / hop)     # applause dies away: follow it while it stays loud and isn't clearly tonal
        while k < nf - 1 and lvs[k] > floor + 10 and fm[k] > 0.02:
            k += 1
        b0 = round(k * hop, 2)
        if applause and a0 <= applause[-1][1]:
            applause[-1][1] = max(applause[-1][1], b0)
        else:
            applause.append([float(a0), float(b0)])
    in_app = np.zeros(nf, bool)
    for a0, b0 in applause:
        in_app[int(a0 / hop):int(b0 / hop)] = True
    tonal = (fm < 0.06) & (lvs > floor + 4) & ~in_app
    w = int(1.0 / hop)
    ahead = uniform_filter1d(tonal.astype(float), w, origin=-(w // 2))
    on_idx = np.where(ahead > 0.7)[0]
    if len(on_idx):
        i = on_idx[0]
        j = i       # a soft entrance can be noisy before it turns tonal: go back while it's above the floor
        while j > 0 and lvs[j - 1] > floor + 4 and not in_app[j - 1] and (i - j) * hop < 4.0:
            j -= 1
        onset = j * hop
        behind = uniform_filter1d(tonal.astype(float), w, origin=w // 2 - 1)
        last = np.where((behind > 0.5) & (t > onset))[0]
        e = last[-1] if len(last) else i
        k = e       # let the last note ring out
        while k < nf - 1 and lvs[k + 1] > floor + 6 and not in_app[k + 1] and (k - e) * hop < 4:
            k += 1
        end = (k + 1) * hop
    else:
        onset, end = 0.0, dur
    # applause is before or after the music; a loud, rough passage inside it is music
    applause = [s_ for s_ in applause if s_[1] <= onset + 0.5 or s_[0] >= end - 1.0]
    in_app = np.zeros(nf, bool)
    for a0, b0 in applause:
        in_app[int(a0 / hop):int(b0 / hop)] = True
    res["music_start"] = round(onset, 2)
    res["music_end"] = round(min(end, dur), 2)
    res["entrance_applause"] = [s for s in applause if s[1] <= onset + 0.5]
    res["end_applause"] = [s for s in applause if s[0] >= end - 1.0]
    res["applause"] = applause
    mus = slice(int(onset / hop), int(end / hop))
    res["music_level_p99"] = round(float(np.percentile(lv[mus], 99)), 1) if end > onset else None
    if res["end_applause"]:
        a, b = res["end_applause"][0]
        res["end_applause_peak_db"] = round(float(lv[int(a / hop):int(b / hop)].max()), 1)
        res["end_applause_clipped"] = any(a <= ct <= b + 0.5 for ct in res["clipping_times"])
    try:
        Im, TPm, LRAm = measure.lufs(x[int(onset * sr):int(end * sr)], sr)
        res.update(lufs_music=round(Im, 1), lra_music=round(LRAm, 1))
    except Exception:
        res.update(lufs_music=res["lufs_file"], lra_music=res["lra_file"])
    res["room_at_target_dbfs"] = None  # filled by recommend() with the chosen target

    # noise candidates inside the music
    res["noise_candidates"] = noise_candidates(x, sr, F, lv, onset, end, in_app, max_candidates)
    res["peaks"] = peaks(x, sr)
    step = max(1, nf // 4000)
    res["envelope"] = {"dt": hop * step, "db": np.round(lvs[::step], 1).tolist()}
    return res


# How a candidate is scored (tuned on the known noises of five real recordings: coughs, breaths, clicks,
# bursts, thumps, against music that set off the old detector). Higher = more likely a noise.
NOISE_SCORE = dict(flat=20.0, low_over=8.0, sustain=1.0)


def noise_candidates(x, sr, F, lv, onset, end, in_app, max_n=15):
    """Find events that may be noises, anywhere outside the applause (a cough before the detected music
    start is still in the master), and return the max_n most likely, in time order.

    Events are found where the 1.5-12 kHz band rises > 6 dB over its 1 s running median with some
    noise-like flatness (> 0.12, measured on that band only, so a solo instrument doesn't hide it), the
    band above 4 kHz rises > 8 dB, or the 30-150 Hz band rises > 10 dB (thumps). Each is scored by
      high-band rise + 20 x flatness + (low-band rise - 8 dB, if positive) - (level gain after it, if positive)
    A note entering raises the level and keeps it up; a cough, click or thump comes and goes, so the last
    term pushes entrances down the list. Low-band hits at the loudest moments with harmonic energy are
    flagged as likely accents."""
    hop = HOP_S
    nf = len(lv)
    med = lambda v: median_filter(v, size=int(1.0 / hop) + 1, mode="nearest")
    D = {k: _db(F[k]) for k in ("hi", "hi4k", "low", "mid")}
    R = {k: v - med(v) for k, v in D.items()}
    inside = ~in_app[:nf]
    t = np.arange(nf) * hop
    music = (t >= onset) & (t <= end) & inside
    loud_thr = np.percentile(lv[music if music.any() else inside], 99.5) if inside.any() else np.inf
    found = ((R["hi"] > 6) & (F["flat_hi"] > 0.12)) | (R["hi4k"] > 8) | (R["low"] > 10)
    W = NOISE_SCORE
    hits = []
    for a, b in _segments(found & inside, hop, gap=0.05):
        ia, ib = int(a / hop), max(int(b / hop), int(a / hop) + 1)
        pre, post = slice(max(0, ia - 50), max(1, ia - 5)), slice(min(nf - 1, ib + 15), min(nf, ib + 50))
        hi = float(max(R["hi"][ia:ib].max(), R["hi4k"][ia:ib].max()))
        low = float(R["low"][ia:ib].max())
        flat = float(F["flat_hi"][ia:ib].mean())
        sustain = float(np.median(D["mid"][post]) - np.median(D["mid"][pre])) if post.stop > post.start else 0.0
        score = hi + W["flat"] * flat + max(low - W["low_over"], 0.0) - W["sustain"] * max(sustain, 0.0)
        # an accent is loud AND has harmonic (mid-band) energy; a thump is low-band only
        peak_loud = bool(lv[max(0, ia - 5):ib + 5].max() >= loud_thr and R["mid"][ia:ib].max() > 6)
        if low - W["low_over"] > hi:
            kind, guess = "low", ("likely a strong accent (coincides with a loud peak)" if peak_loud else "thump / knock")
        elif b - a >= 0.12 and flat > 0.15:
            kind, guess = "high", "cough, breath or rustle"
        elif b - a <= 0.05:
            kind, guess = "high4k" if R["hi4k"][ia:ib].max() >= R["hi"][ia:ib].max() else "high", "click or sharp attack"
        else:
            kind, guess = "high", "burst, breath or click"
        if sustain > 4:
            guess += "; the level stays up after it, so it may be a note entering"
        hits.append(dict(t0=round(float(a), 2), t1=round(float(b), 2), kind=kind, rise_db=round(max(hi, low), 1), guess=guess,
                         at_loud_peak=peak_loud, score=round(score, 1)))
    hits.sort(key=lambda h: h["t0"])
    merged = []
    for h in hits:  # one event, even if its parts were found separately (a cough's lead-in and burst)
        if merged and h["t0"] <= merged[-1]["t1"] + 0.15:
            m = merged[-1]
            m["t1"] = max(m["t1"], h["t1"])
            if h["score"] > m["score"]:
                m.update(kind=h["kind"], rise_db=h["rise_db"], guess=h["guess"], score=h["score"])
            m["at_loud_peak"] = m["at_loud_peak"] or h["at_loud_peak"]
        else:
            merged.append(dict(h))
    merged = sorted(merged, key=lambda h: -h["score"])[:max_n]
    for r, h in enumerate(merged, 1):
        h["rank"] = r          # 1 = most likely a noise
    merged.sort(key=lambda h: h["t0"])
    for i, h in enumerate(merged, 1):
        h["n"] = i
    return merged
