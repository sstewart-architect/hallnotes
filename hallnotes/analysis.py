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
    C = int(chunk_s * sr)
    for s in range(0, len(mono), C):
        seg = mono[s:s + C]
        if len(seg) < n:
            seg = np.pad(seg, (0, n - len(seg)))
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


def analyze(path, max_candidates=40):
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

    # structure: applause (broadband, flat, loud) vs music (tonal)
    flat = uniform_filter1d(F["flat_mid"], int(0.3 / hop))
    lvs = uniform_filter1d(lv, int(0.2 / hop))
    clap = (flat > 0.22) & (lvs > room + 15)
    clap = uniform_filter1d(clap.astype(float), int(0.5 / hop)) > 0.5
    applause = _segments(clap, hop, min_len=1.5, gap=0.5)
    in_app = np.zeros(nf, bool)
    for a, b in applause:
        in_app[int(a / hop):int(b / hop)] = True
    act = (lvs > room + 12) & ~in_app & (flat < 0.3)
    sus = uniform_filter1d(act.astype(float), int(0.5 / hop), origin=-(int(0.5 / hop) // 2)) > 0.7
    on_idx = np.where(sus)[0]
    if len(on_idx):
        i = on_idx[0]
        j = i
        while j > 0 and lvs[j - 1] > room + 6 and not in_app[j - 1] and (i - j) * hop < 1.5:
            j -= 1
        onset = j * hop
        last = np.where(act & (t > onset))[0]
        e = last[-1] if len(last) else i
        k = e
        while k < nf - 1 and lvs[k + 1] > room + 6 and not in_app[k + 1] and (k - e) * hop < 4:
            k += 1
        end = (k + 1) * hop
    else:
        onset, end = 0.0, dur
    res["music_start"] = round(onset, 2)
    res["music_end"] = round(min(end, dur), 2)
    res["entrance_applause"] = [s for s in applause if s[1] <= onset + 0.2]
    res["end_applause"] = [s for s in applause if s[0] >= onset + 1]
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


def noise_candidates(x, sr, F, lv, onset, end, in_app, max_n=40):
    """Transient detector from the playbook. High band (1.5-12 kHz) rising > 9 dB over a 1 s running median
    with spectral flatness > 0.15 measured on the high band only (full-band flatness misses noises under
    a solo instrument); > 4 kHz rising > 10 dB; low band (30-150 Hz) rising > 12 dB for thumps.
    Low-band hits that coincide with the loudest moments are flagged as likely bow accents."""
    hop = HOP_S
    nf = len(lv)
    med = lambda v: median_filter(v, size=int(1.0 / hop) + 1, mode="nearest")
    hi, h4, lo, mid = _db(F["hi"]), _db(F["hi4k"]), _db(F["low"]), _db(F["mid"])
    r_hi, r_4k, r_lo, r_mid = hi - med(hi), h4 - med(h4), lo - med(lo), mid - med(mid)
    t = np.arange(nf) * hop
    inside = (t >= onset) & (t <= end) & ~in_app
    loud_thr = np.percentile(lv[inside], 99.5) if inside.any() else np.inf
    hits = []
    for kind, mask, rise in (("high", (r_hi > 9) & (F["flat_hi"] > 0.15), r_hi),
                             ("high4k", r_4k > 10, r_4k),
                             ("low", r_lo > 12, r_lo)):
        for a, b in _segments(mask & inside, hop, gap=0.05):
            ia, ib = int(a / hop), max(int(b / hop), int(a / hop) + 1)
            # an accent is loud AND has harmonic (mid-band) energy; a thump is low-band only
            peak_loud = bool(lv[max(0, ia - 5):ib + 5].max() >= loud_thr and r_mid[ia:ib].max() > 6)
            guess = {"high": "click / burst / breath", "high4k": "click or sharp attack",
                     "low": "thump / knock"}[kind]
            if kind == "low" and peak_loud:
                guess = "likely a strong accent (coincides with a loud peak)"
            hits.append(dict(t0=a, t1=b, kind=kind, rise_db=round(float(rise[ia:ib].max()), 1), guess=guess,
                             at_loud_peak=peak_loud))
    hits.sort(key=lambda h: h["t0"])
    merged = []
    for h in hits:  # merge overlapping hits of different kinds
        if merged and h["t0"] <= merged[-1]["t1"] + 0.05:
            m = merged[-1]
            m["t1"] = max(m["t1"], h["t1"])
            if h["rise_db"] > m["rise_db"]:
                m.update(kind=h["kind"], rise_db=h["rise_db"], guess=h["guess"])
            m["at_loud_peak"] = m["at_loud_peak"] or h["at_loud_peak"]
        else:
            merged.append(dict(h))
    merged = sorted(merged, key=lambda h: -h["rise_db"])[:max_n]
    merged.sort(key=lambda h: h["t0"])
    for i, h in enumerate(merged, 1):
        h["n"] = i
    return merged
