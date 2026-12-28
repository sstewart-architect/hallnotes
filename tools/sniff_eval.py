#!/usr/bin/env python3
# Hallnotes - mastering live acoustic recordings
# SPDX-License-Identifier: GPL-3.0-or-later
"""Score the sniff label (analysis.NOISE_SNIFF) and the sniff repair (dsp/repair PRESETS["sniff"]) on sniffs whose
times are known.

    python tools/sniff_eval.py [--cache DIR] [--count N] [RECORDING ...]

In plain words: real recordings have too few sniffs to tune on, and nobody knows exactly where all of them are. So this
takes sniffs recorded on their own, puts them through a hall, and mixes them into a recording at times it chooses, a
little above the music around them, as a player's sniff reaches the microphones. Then it asks two questions. Does the
detector find each one and call it a sniff, and does it call other noises sniffs? And how well does each repair take a
sniff out, compared with the recording before the sniff was added? Without recordings named, it uses Hallnotes'
synthetic recording (five takes); name your own (the originals) for a truer test, which writes nothing next to them.

Technically: each sniff is the loudest part of one recording (2-15 kHz within 20 dB of its peak, 0.12-0.9 s), kept
only if it is full-band (99% of its energy below a frequency of 12 kHz or more) and at least 60% of its energy above
300 Hz is in 2-15 kHz. It is added direct (0.9 left, 1.0 right) plus 0.35 x itself through master.hall_ir("concert"),
scaled so that its 3.5-10 kHz peak (10 ms steps) stands 8-20 dB (random) above the median of the 1.5 s of music
around it, at least 3 s apart (up to 12 a recording), inside the music, 1.5 s or more away from what the detector already finds. Detection:
an event overlapping a sniff (0.1 s either side) counts as found; "listed" if among the first 15; "named" if its guess
is "sniff or breath". Repairs are given the sniff's span plus 0.15 s, or 0.4 s from where it starts (as from the Noises
list), and scored in 1/3-octave bands from 1 to 20 kHz over the sniff and 0.6 s after it: "left" is the mean dB the
result stands above the clean recording, "lost" the mean dB it falls below it, both in dB per band and 5 ms frame.
Run it after changing NOISE_SNIFF, the sniff preset or decough. It is random but repeatable (fixed seed).

The data, none of it in the repository: VocalSound (Gong, Yu and Glass, ICASSP 2022, MIT), CC BY-SA 4.0,
https://github.com/YuanGongND/vocalsound: 21,024 recordings of laughs, sighs, coughs, throat clearing, sneezes and
sniffs from 3,365 people. Only the sniff files are read out of the 4.5 GB archive (HTTP range requests), the first N
of them (100 by default, a few MB), into the cache.
"""
import argparse
import json
import struct
import sys
import tempfile
import urllib.request
import zlib
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import butter, fftconvolve, resample_poly, sosfiltfilt, stft

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hallnotes import analysis, synthetic  # noqa: E402
from hallnotes.dsp import master, repair  # noqa: E402

URL = "https://www.dropbox.com/s/ybgaprezl8ubcce/vs_release_44k.zip?dl=1"
STEP = 0.01


# ---------- the sniffs ----------
def _get(a, b):
    """Bytes a..b of the archive (the server sends only those)."""
    req = urllib.request.Request(URL, headers={"Range": f"bytes={a}-{b}", "User-Agent": "hallnotes-sniff-eval"})
    data = urllib.request.urlopen(req, timeout=300).read()
    if len(data) != b - a + 1:
        raise OSError(f"asked for {b - a + 1} bytes, got {len(data)}")
    return data


def _size():
    req = urllib.request.Request(URL, method="HEAD", headers={"User-Agent": "hallnotes-sniff-eval"})
    return int(urllib.request.urlopen(req, timeout=60).headers["Content-Length"])


def fetch(cache, count):
    """Download the first `count` sniff files of VocalSound that aren't in the cache yet.

    Technically: reads the zip's end record (zip64 for this archive) and its central directory, then each file's local
    header and compressed bytes alone, and inflates them (raw deflate) or keeps them (stored)."""
    cache.mkdir(parents=True, exist_ok=True)
    have = _sniff_files(cache)
    if len(have) >= count:
        return have[:count]
    size = _size()
    tail = _get(size - 65536, size - 1)
    i = tail.rfind(b"PK\x05\x06")
    n = struct.unpack("<H", tail[i + 10:i + 12])[0]
    cd_size, cd_off = struct.unpack("<II", tail[i + 12:i + 20])
    if cd_off == 0xFFFFFFFF or n == 0xFFFF:
        j = tail.rfind(b"PK\x06\x06")
        n, cd_size, cd_off = struct.unpack("<QQQ", tail[j + 32:j + 56])
    cd, p, todo = _get(cd_off, cd_off + cd_size - 1), 0, []
    while p < len(cd) and cd[p:p + 4] == b"PK\x01\x02":
        meth, = struct.unpack("<H", cd[p + 10:p + 12])
        csz, usz = struct.unpack("<II", cd[p + 20:p + 28])
        fl, el, cl = struct.unpack("<HHH", cd[p + 28:p + 34])
        off, = struct.unpack("<I", cd[p + 42:p + 46])
        name = cd[p + 46:p + 46 + fl].decode("utf-8", "replace")
        extra = cd[p + 46 + fl:p + 46 + fl + el]
        if 0xFFFFFFFF in (csz, usz, off):
            q = 0
            while q < len(extra):
                hid, hl = struct.unpack("<HH", extra[q:q + 4])
                if hid == 1:
                    vals, k = list(struct.unpack("<" + "Q" * (hl // 8), extra[q + 4:q + 4 + hl])), 0
                    if usz == 0xFFFFFFFF:
                        usz, k = vals[k], k + 1
                    if csz == 0xFFFFFFFF:
                        csz, k = vals[k], k + 1
                    if off == 0xFFFFFFFF:
                        off = vals[k]
                q += 4 + hl
        base = Path(name).name
        if name.endswith("_sniff.wav") and "__MACOSX" not in name and not base.startswith("._"):
            todo.append((base, meth, csz, off))
        p += 46 + fl + el + cl
    for base, meth, csz, off in todo[:count]:
        dst = cache / base
        if dst.exists():
            continue
        fl, el = struct.unpack("<HH", _get(off + 26, off + 29))
        data = _get(off + 30 + fl + el, off + 30 + fl + el + csz - 1)
        dst.write_bytes(zlib.decompress(data, -15) if meth == 8 else data)
        print(f"  downloaded {base}", flush=True)
    return _sniff_files(cache)[:count]


def _sniff_files(cache):
    return sorted(p for p in cache.glob("*_sniff.wav") if not p.name.startswith("._"))


def _band(x, sr, lo, hi):
    return sosfiltfilt(butter(4, [lo, min(hi, sr / 2 * 0.95)], "band", fs=sr, output="sos"), x, axis=0)


def _env_db(z, sr):
    """Level in 10 ms steps, in dB."""
    w = int(STEP * sr)
    z = z if z.ndim == 1 else z.mean(1)
    n = len(z) // w
    return 10 * np.log10(np.mean(z[:n * w].reshape(n, w) ** 2, 1) + 1e-20)


def cut_sniff(path, sr_out):
    """The sniff in one file, at sr_out, faded at both ends; None if the file isn't a clean, full-band sniff."""
    x, sr = sf.read(path, always_2d=True)
    x = x.mean(1)
    if sr != sr_out:
        x = resample_poly(x, sr_out, sr)
        sr = sr_out
    P = np.abs(np.fft.rfft(x)) ** 2
    f = np.fft.rfftfreq(len(x), 1 / sr)
    if P[(f > 2000) & (f < 15000)].sum() / (P[f > 300].sum() + 1e-20) < 0.6:
        return None
    if f[np.searchsorted(np.cumsum(P) / P.sum(), 0.99)] < 12000:
        return None
    e = _env_db(_band(x, sr, 2000, 15000), sr)
    k = int(np.argmax(e))
    if e[k] - np.median(e) < 20:
        return None
    a = b = k
    while a > 0 and e[a - 1] > e[k] - 20:
        a -= 1
    while b + 1 < len(e) and e[b + 1] > e[k] - 20:
        b += 1
    if not 0.12 <= (b - a + 1) * STEP <= 0.9:
        return None
    s = x[max(0, int((a * STEP - 0.03) * sr)):int((b * STEP + 0.05) * sr)].copy()
    r = int(0.02 * sr)
    s[:r] *= np.linspace(0, 1, r)
    s[-r:] *= np.linspace(1, 0, r)
    return s


def place(clean, sr, sn, t, rise_db, ir):
    """The sniff through the hall, scaled to stand rise_db above the music around time t. Returns (samples, 2)."""
    tail = len(sn) + int(0.6 * sr)
    y = np.stack([fftconvolve(sn, ir[:, c])[:tail] for c in range(2)], 1) * 0.35
    y[:len(sn)] += np.stack([sn * 0.9, sn], 1)
    i = int(t * sr)
    seg = clean[max(0, i - int(0.75 * sr)):i + int(0.75 * sr)]
    bg = np.median(_env_db(_band(seg, sr, 3500, 10000), sr))
    pk = _env_db(_band(y, sr, 3500, 10000), sr).max()
    return y * 10 ** ((bg + rise_db - pk) / 20)


# ---------- scoring ----------
def _bands_db(z, sr):
    """Level of 1/3-octave bands from 1 to 20 kHz in 5 ms frames (dB), so a copy with its own phase isn't punished."""
    f, t, Z = stft(z.mean(1), sr, nperseg=1024, noverlap=768)
    edges = 1000 * 2 ** np.arange(0, 4.36, 1 / 3)
    return t, np.array([10 * np.log10(np.mean(np.abs(Z[(f >= lo) & (f < hi)]) ** 2, 0) + 1e-20)
                        for lo, hi in zip(edges[:-1], edges[1:]) if hi < sr / 2])


REPAIRS = {"burst": ("burst", "span"), "room_clamp": ("room_clamp", "span"), "cough_fill": ("cough_fill", "span"),
           "sniff": ("sniff", "span"), "sniff, 0.4 s from its start": ("sniff", "from start")}


def evaluate(rec, pool, rng, out):
    """Mix sniffs into one recording, then score the detector and the repairs. Returns a dict of results."""
    clean, sr = sf.read(rec, always_2d=True)
    clean = clean[:, :2] if clean.shape[1] >= 2 else np.repeat(clean, 2, 1)
    before = analysis.analyze(str(rec))
    busy = [(c["t0"], c["t1"]) for c in before["noise_candidates"] + before["more_candidates"]]
    st, en = before["music_start"] + 2, before["music_end"] - 2
    ir = master.hall_ir(sr, "concert")
    times, t = [], st
    while len(times) < 12:
        t += rng.uniform(3, 7)
        if t > en - 1:
            break
        if not any(a - 1.5 < t < b + 1.5 for a, b in busy):
            times.append(t)
    mixed, truth = clean.copy(), []
    for t in times:
        sn = pool[int(rng.integers(len(pool)))]
        y = place(clean, sr, sn, t, float(rng.uniform(8, 20)), ir)
        i = int(t * sr)
        mixed[i:i + len(y)] += y[:len(mixed) - i]
        truth.append(dict(t0=round(t, 2), t1=round(t + len(sn) / sr, 2)))
    path = out / (Path(rec).stem + "-with-sniffs.wav")
    sf.write(path, mixed, sr, subtype="FLOAT")
    after = analysis.analyze(str(path))
    every, top = after["noise_candidates"] + after["more_candidates"], after["noise_candidates"]
    over = lambda c, h: c["t0"] <= h["t1"] + 0.1 and c["t1"] >= h["t0"] - 0.1
    found = listed = named = 0
    for h in truth:
        hit = [c for c in every if over(c, h)]
        found += bool(hit)
        listed += any(c in top for c in hit)
        named += any(c["guess"].startswith("sniff") for c in hit)
    false = sum(1 for c in every if c["guess"].startswith("sniff") and not any(over(c, h) for h in truth))
    scores = {k: [] for k in REPAIRS}
    for h in truth:
        a = h["t0"] - 3
        m, c = mixed[int(a * sr):int((h["t1"] + 3) * sr)], clean[int(a * sr):int((h["t1"] + 3) * sr)]
        tt, C = _bands_db(c, sr)
        span = (tt >= h["t0"] - a - 0.05) & (tt <= h["t1"] - a + 0.6)
        for name, (preset, how) in REPAIRS.items():
            ev = [[h["t0"] - a - 0.02, h["t1"] - a + 0.15]] if how == "span" else [[h["t0"] - a - 0.05, h["t0"] - a + 0.4]]
            d = _bands_db(repair.apply_repair(m, sr, {"preset": preset, "events": ev}), sr)[1][:, span] - C[:, span]
            scores[name].append((float(np.mean(np.maximum(d, 0))), float(np.mean(np.maximum(-d, 0)))))
        d0 = _bands_db(m, sr)[1][:, span] - C[:, span]
        h["left_before"] = float(np.mean(np.maximum(d0, 0)))
    return dict(file=Path(rec).name, sniffs=len(truth), found=found, listed=listed, named=named, false_named=false,
                scores=scores, left_before=[h["left_before"] for h in truth])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("recordings", nargs="*", type=Path, help="recordings to mix the sniffs into (default: synthetic)")
    ap.add_argument("--cache", type=Path, default=Path.home() / ".cache" / "hallnotes" / "sniff_eval")
    ap.add_argument("--count", type=int, default=100, help="how many sniff files to use (default 100)")
    args = ap.parse_args()
    files = fetch(args.cache / "vocalsound", args.count)
    rng = np.random.default_rng(11)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        recs = args.recordings
        if not recs:                    # five takes of the synthetic recording, each with its own notes and noises
            recs = [tmp / f"synthetic-{k}.wav" for k in range(1, 6)]
            for k, rec in enumerate(recs, 1):
                synthetic.make(str(rec), seed=k)
        results = []
        for rec in recs:
            sr = sf.info(str(rec)).samplerate
            pool = [s for s in (cut_sniff(f, sr) for f in files) if s is not None]
            print(f"{rec.name}: {len(pool)} of {len(files)} sniff files usable", flush=True)
            if not pool:
                sys.exit("no usable sniff files: give --count a larger number")
            results.append(evaluate(rec, pool, rng, tmp))
    print(f"\n{'recording':34s} sniffs found listed named  other events named sniff")
    for r in results:
        print(f"{r['file'][:34]:34s} {r['sniffs']:6d} {r['found']:5d} {r['listed']:6d} {r['named']:5d}  {r['false_named']:5d}")
    t = {k: sum(r[k] for r in results) for k in ("sniffs", "found", "listed", "named", "false_named")}
    print(f"{'all':34s} {t['sniffs']:6d} {t['found']:5d} {t['listed']:6d} {t['named']:5d}  {t['false_named']:5d}")
    before = [v for r in results for v in r["left_before"]]
    print(f"\nrepairs, median over {len(before)} sniffs (dB per band and frame, 1-20 kHz); before any repair the sniff "
          f"adds {np.median(before):.2f}")
    print(f"{'':30s} left  lost")
    for name in REPAIRS:
        s = [v for r in results for v in r["scores"][name]]
        print(f"{name:30s} {np.median([v[0] for v in s]):5.2f} {np.median([v[1] for v in s]):5.2f}")
    print(json.dumps({"named": t["named"], "false_named": t["false_named"]}))


if __name__ == "__main__":
    main()
