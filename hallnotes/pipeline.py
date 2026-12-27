# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""The processing chain, as cached stages.

In plain words: this is the order of work. First take out the coughs, then quieten the room, then finish: ends, hall, tone,
loudness. Each step is kept, so when you change the reverb, the slow first steps don't have to be done again. The RAW
recording is only ever read.

    RAW --[1 repairs]--> repaired --[2 room reduction + opening]--> cleaned
        --[3 trim, fades/duck, EQ, reverb, compression, air, width, loudness, limiter]--> master

Stages 1 and 2 are slow and cached (memory + disk), keyed by the settings they depend on, so
changing reverb or loudness only re-runs stage 3.

Why this order: repairs need the untouched room to compare a noise with, so they come before room reduction. Reverb comes
after both, because it would smear a noise into a 2-second tail. Loudness is measured on the finished sound, so it comes
near the end, and the limiter last, because every earlier step can create a new peak.

How it fits together:
  normalize              fill in the settings that aren't given
  stage_repair, stage_clean      stages 1 and 2, cached
  _prelimit              stage 3 up to the loudness gain, always on the whole piece
  render                 the whole master, with its measurements
  render_excerpt         a passage of it, for the previews
  master_and_export, web_version     the files
The processing itself is in dsp/; this file decides what runs, when, and with which settings.

Known limits, for anyone looking for something to improve:
  - The cache knows the recording and the settings, but not the code. After changing dsp/repair.py or dsp/denoise.py, clear
    it (clear_cache) or set HALLNOTES_CACHE to an empty folder, or you will hear the old result. If a change to
    dsp/denoise.py alters its output, also raise CLEAN_VERSION, so that nobody else does.
  - The whole piece is held in memory as 64-bit numbers, several times over: hence at most 2 full renders at once.
  - Only the first two channels of a recording are used.

ALL times in a project config are RAW-file seconds (the time shown on the waveform), including
fades, duck and the music span. The pipeline converts them after trimming. (The older
master_piece.py used the trimmed timeline for fades.)
"""
import copy
import hashlib
import json
import os
import threading
from collections import OrderedDict
from pathlib import Path

import numpy as np
import soundfile as sf

from .dsp import master as M
from .dsp.denoise import dehiss_mb, PRESETS as DENOISE_PRESETS
from .dsp.repair import apply_repair
from . import measure, project

# Every setting of a piece, with the value used when it isn't given. JSON's null is None here.
DEFAULTS = {
    "src": None,              # RAW file path
    "stem": None,             # output name stem (default: RAW stem without -RAW)
    "title": "",
    "artist": "",
    "out_dir": None,          # default: hallnotes/<recording>/exports/ next to the RAW (see project.py)
    "trim": None,             # [head_s, tail_s or null]; set from music + pre_roll when pre_roll is given
    "pre_roll": None,         # seconds kept before the music start; the head before that is cut. null = use trim
    "repairs": [],            # see dsp/repair.apply_repair
    "noise_region": None,     # [a, b] room-only stretch; null = estimate from quietest moments
    "denoise": "stronger",    # null/"off" | "light" | "stronger" | {custom dehiss_mb kwargs}
    "opening": None,          # {"region": [a, b], "over_db": 3, "end": 13}
    "fade_in": 1.0,
    "fade_out": None,         # [start, end]; end null = end of file
    "duck": None,             # [t0, t1, dB]
    "music": None,            # [start, end] span used for loudness and reverb level; null = whole file
    "reverb_wet_db": -12,     # null = no reverb
    "reverb_hall": "concert", # one of dsp/master.HALLS: small, concert, large, church
    "reverb_rt60": None,      # decay time in s at middle pitches; null = the hall's own
    "compress": None,         # {"thr_db": -36, "ratio": 2}
    "ride": None,             # {"thr_db": -26, "ratio": 1.8} downward-only, before loudness
    "air_db": 1.5,
    "low_cut_hz": None,       # EQ: null = off, else a high-pass at 40, 60 or 80 Hz
    "eq": [],                 # EQ: bands [{"type": "low_shelf"|"bell"|"high_shelf", "hz", "gain_db"}]; see dsp/master.eq
    "widen_db": 0,
    "target_lufs": -19.0,
    "ceiling_db": -1.3,
}

# The cache: the last _MEM_MAX results in memory, and on disk up to CACHE_MAX_BYTES ($HALLNOTES_CACHE_MAX_GB, else 20 GB;
# the demo sets 2 GB), the least recently used going first.
_CACHE_DIR = Path(os.environ.get("HALLNOTES_CACHE", Path.home() / ".cache" / "hallnotes"))
CACHE_MAX_BYTES = int(float(os.environ.get("HALLNOTES_CACHE_MAX_GB") or 20) * 1024 ** 3)
_MEM = OrderedDict()
_MEM_MAX = 6
_LOCK = threading.Lock()


def normalize(cfg):
    """The settings with every gap filled in from DEFAULTS, as a copy. Everything below expects settings like this.

    pre_roll, if given, decides where the master starts, and replaces the start and end in `trim`."""
    c = copy.deepcopy(DEFAULTS)
    c.update(copy.deepcopy(cfg or {}))
    _old_tone(c)
    if c["pre_roll"] is not None:   # the master starts pre_roll s before the music; the fade-out decides the end
        head = (c["music"] or [0.0])[0] - float(c["pre_roll"])
        c["trim"] = [round(head, 6), None] if head > 0 else None
    return c


def _old_tone(c):
    """Settings from 0.6.6 kept the EQ as three named gains (tone_low_db, tone_mid_db, tone_high_db, for the bands in
    master.TONE_066_BANDS): turn them into the list of bands, unless the settings already have one. Changes c in place."""
    old = {k: c.pop(k) for k in ("tone_low_db", "tone_mid_db", "tone_high_db") if k in c}
    if any(old.values()) and not c.get("eq"):
        c["eq"] = [dict(b, gain_db=float(old.get(k) or 0)) for b, k in
                   zip(M.TONE_066_BANDS, ("tone_low_db", "tone_mid_db", "tone_high_db"))]


def _key(*parts):
    """A short name for a result, made from everything it depends on: the same parts always give the same name."""
    return hashlib.sha1(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _cached(key, fn):
    """The result called `key`: from memory, from disk, or else made by fn() and kept in both.

    Technically: the disk copy is 32-bit float, so a result read back can differ from a new one by rounding: less
    than the last bit of a 24-bit file. Callers must not change the array they get, since it is shared. A file is
    written under a temporary name and then renamed, so another thread never reads half of one; reading one marks it
    as just used (its modification time), which is what _trim_cache goes by.
    """
    with _LOCK:
        if key in _MEM:
            _MEM.move_to_end(key)
            return _MEM[key]
    p = _CACHE_DIR / f"{key}.npy"
    if p.exists():
        y = np.load(p).astype(np.float64)
        try:
            os.utime(p)
        except OSError:
            pass
    else:
        y = fn()
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _CACHE_DIR / f"{key}.{threading.get_ident()}.tmp.npy"
        np.save(tmp, y.astype(np.float32))
        os.replace(tmp, p)
        _trim_cache(keep=p)
    with _LOCK:
        _MEM[key] = y
        while len(_MEM) > _MEM_MAX:
            _MEM.popitem(last=False)
    return y


def _trim_cache(keep=None):
    """Delete the least recently used results on disk until they fit in CACHE_MAX_BYTES; `keep` (the one just written)
    always stays. A file another thread removes first is skipped."""
    files = []
    for f in _CACHE_DIR.glob("*.npy"):
        if f.name.endswith(".tmp.npy"):
            continue
        try:
            st = f.stat()
        except OSError:
            continue
        files.append((st.st_mtime, st.st_size, f))
    total = sum(size for _, size, _ in files)
    for _, size, f in sorted(files, key=lambda t: t[0]):
        if total <= CACHE_MAX_BYTES:
            break
        if f == keep:
            continue
        try:
            f.unlink()
        except OSError:
            pass
        total -= size


def clear_cache():
    """Forget every result, in memory and on disk."""
    with _LOCK:
        _MEM.clear()
    for p in _CACHE_DIR.glob("*.npy"):
        p.unlink()


def load(path, start=0, stop=None):
    """Read a recording (or samples start to stop of it) as (samples, 2) and its sample rate. Mono is copied to both
    sides."""
    x, sr = sf.read(path, start=start, stop=stop, dtype="float64", always_2d=True)
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    return x[:, :2], sr


# The demo's one recording (demo.setup): each visitor reaches it through a hard link of their own, and these links are
# the same file, so canonical() names them by this path and every visitor shares the caches. Empty outside the demo.
CANONICAL = []


def canonical(path):
    """The path that names a recording in the caches: itself, or in the demo the one recording it is a link to."""
    for c in CANONICAL:
        try:
            if os.path.samefile(path, c):
                return c
        except OSError:
            pass
    return path


def _src_id(path):
    """What identifies a recording for the cache: where it is, its size, and when it was last changed."""
    path = canonical(path)
    st = os.stat(path)
    return [os.path.abspath(path), st.st_size, int(st.st_mtime)]


# ---------- stages 1 and 2 ----------
CLEAN_VERSION = 2   # part of stage 2's cache key. 2: high sample rates and digital silence (issue 26)


# ---------- progress ----------
# What a render is doing, for the page to show while it waits (server.py, /api/progress). The server runs each request
# in a thread of its own, so the listener is kept per thread. With no listener (the command line) nothing happens.
_PROGRESS = threading.local()


def on_progress(callback):
    """From now on, tell callback(stage) each time a render in this thread starts a new stage; None to stop."""
    _PROGRESS.callback = callback


def _stage(name):
    """A render in this thread starts the stage `name` (words for the page, e.g. "room reduction")."""
    cb = getattr(_PROGRESS, "callback", None)
    if cb:
        cb(getattr(_PROGRESS, "prefix", "") + name)


def stage_repair(c):
    """Stage 1: the recording with its repairs, one after another (see dsp/repair.py). Returns (samples, cache key)."""
    sid = _src_id(c["src"])
    k = _key("repair", sid, c["repairs"])

    def run():
        _stage("reading the recording and repairing" if c["repairs"] else "reading the recording")
        x, sr = load(c["src"])
        for entry in c["repairs"]:
            x = apply_repair(x, sr, entry)
        return x

    return _cached(k, run), k


def _denoise_kwargs(d):
    """The room reduction setting as arguments for dehiss_mb: a preset's name, your own values, or None for off."""
    if d in (None, "off", False):
        return None
    if isinstance(d, str):
        return dict(DENOISE_PRESETS[d])
    return dict(d)


def stage_clean(c, sr):
    """Stage 2: room reduction, and more of it for a quiet opening. Returns (samples, cache key).

    In plain words: learns the sound of the room from the moment you chose, or from the quietest moments, and turns it down
    throughout. At a quiet opening the room is easiest to hear, so there it works harder, and slides back to normal as the
    music grows.

    Technically: dehiss_mb for each channel. With no noise_region, the noise is the 3rd percentile of the level. The
    opening is processed again from the repaired sound, with its own noise sample raised by over_db, 3 dB more maximum cut
    and slower gains (80 ms attack, 0.8 s release), and crossfaded to the normal version over the 2 s after opening.end.
    """
    x, k1 = stage_repair(c)
    dk = _denoise_kwargs(c["denoise"])
    k = _key("clean", CLEAN_VERSION, k1, dk, c["noise_region"], c["opening"])
    if dk is None:
        return x, k

    def run():
        _stage("room reduction")
        if c["noise_region"]:
            a, b = c["noise_region"]
            nz = x[int(a * sr):int(b * sr)]
            y = np.stack([dehiss_mb(x[:, ch], sr, nz[:, ch], **dk) for ch in range(2)], 1)
        else:
            y = np.stack([dehiss_mb(x[:, ch], sr, None, noise_pctl=3, **dk) for ch in range(2)], 1)
        o = c["opening"]
        if o:  # deeper, slower reduction for a quiet opening, from the opening's own room sound
            seg = x[:int((o["end"] + 6) * sr)]
            nz = x[int(o["region"][0] * sr):int(o["region"][1] * sr)] * 10 ** (o.get("over_db", 3) / 20)
            d = dict(dk, depth_db=dk.get("depth_db", 6) + 3, att=0.08, rel=0.8)
            if dk.get("depth_low_db") is not None:
                d["depth_low_db"] = dk["depth_low_db"] + 3
            yo = np.stack([dehiss_mb(seg[:, ch], sr, nz[:, ch], **d) for ch in range(2)], 1)
            w = np.clip((np.arange(len(yo)) / sr - o["end"]) / 2.0, 0, 1)[:, None]
            y[:len(yo)] = yo * (1 - w) + y[:len(yo)] * w
        return y

    return _cached(k, run), k


def removed(cfg, a, b):
    """What the repairs and room reduction take out of the RAW between a and b (seconds). Returns (samples, sr).

    In plain words: the original minus the cleaned sound, so you hear only what was removed. It should be coughs,
    clicks and hiss. If you hear the music in it, a repair or the room reduction is taking too much.

    Technically: RAW[a:b] - stage_clean[a:b], both in the RAW timeline and sample-aligned, before fades, reverb and
    loudness (after those, the difference would be mostly the music). Both come through load(), so with no repairs and
    no room reduction the result is exactly zero. Stage 2 is the cached whole-piece result, so the first call on a
    recording takes as long as its room reduction.
    """
    c = normalize(cfg)
    sr = sf.info(c["src"]).samplerate
    y, _ = stage_clean(c, sr)
    i0, i1 = max(0, int(a * sr)), min(len(y), int(b * sr))
    x, _ = load(c["src"], i0, i1)
    return x - y[i0:i1], sr


# ---------- stage 3 ----------
def _prelimit(c):
    """Everything up to and including the loudness gain, on the whole piece: the gain depends on the
    integrated loudness of the processed music span, so it cannot be measured on an excerpt.
    `c` must be normalized. Returns (y, sr, ctx) with y in the output timeline.

    In plain words: everything except the safety net for peaks. A piece is made louder or softer as a whole, by one amount,
    so the balance between its loud and soft passages stays as it was played.

    Technically: the output timeline starts at the cut: output time = RAW time - head. ctx holds head, the music span
    (seconds, and samples a to b), the largest reductions by compress and ride, and the loudness gain in dB, which is
    target_lufs minus the integrated loudness of the music span.
    """
    sr = sf.info(c["src"]).samplerate
    y, _ = stage_clean(c, sr)
    _stage("fades, EQ, reverb, air and width")
    y = y.copy()
    raw_dur = len(y) / sr
    if c["fade_out"] and c["fade_out"][1] is None:  # null end = end of the file
        c["fade_out"] = [c["fade_out"][0], raw_dur - 0.05]
    head = 0.0
    if c["trim"]:
        head = float(c["trim"][0] or 0)
        tail = c["trim"][1]
        y = y[int(head * sr):int(tail * sr) if tail else None]
    sh = lambda p: None if p is None else [p[0] - head, p[1] - head] + list(p[2:])  # RAW -> output time
    dur = len(y) / sr
    music = sh(c["music"]) or [0.0, dur]
    music = [max(0.0, music[0]), min(dur, music[1])]
    y = M.fades(y, sr, c["fade_in"], sh(c["fade_out"]), sh(c["duck"]))
    y = M.eq(y, sr, c["low_cut_hz"], c["eq"])   # flat: unchanged
    if c["reverb_wet_db"] is not None:
        y = M.reverb(y, sr, c["reverb_wet_db"], music, c["reverb_hall"] or M.DEFAULT_HALL, c["reverb_rt60"])
    else:
        y = np.vstack([y, np.zeros((int(.5 * sr), 2))])
    gr = 0.0
    if c["compress"]:
        y, gr = M.compress(y, sr, **c["compress"])
    if c["air_db"]:
        y = M.air_shelf(y, sr, gain_db=c["air_db"])
    if c["widen_db"]:
        y = M.widen(y, sr, c["widen_db"])
    ride_gr = 0.0
    if c["ride"]:
        y, ride_gr = M.ride(y, sr, **c["ride"])
    a, b = int(music[0] * sr), int(music[1] * sr)
    _stage("measuring the loudness")
    I, _, _ = measure.lufs(y[a:b], sr)
    gain_db = c["target_lufs"] - I
    y *= 10 ** (gain_db / 20)
    return y, sr, dict(head=head, music=music, a=a, b=b, gr=gr, ride_gr=ride_gr, gain_db=gain_db)


def render(cfg, verbose=False):
    """Run the whole chain. Returns (master, sr, report). report times are in the OUTPUT timeline;
    report['offset'] is the RAW time of output 0 (= trim head).

    In plain words: makes the finished master in memory, and measures it. Nothing is written.

    Technically, in the report: loudness (lufs), true peak and loudness range (lra) are measured again after limiting, on the
    music. limiter_active_s is how long the limiter turned the music down by more than 0.1 dB, limiter_max_db the most it
    did, and limiter_moments where, so that you can listen there.
    """
    c = normalize(cfg)
    y, sr, ctx = _prelimit(c)
    head, music, a, b = ctx["head"], ctx["music"], ctx["a"], ctx["b"]
    _stage("limiting the peaks")
    y, lim, g = M.limit(y, sr, c["ceiling_db"])
    y = M.trim_tail(y, sr)
    I2, TP, LRA = measure.lufs(y[a:min(b, len(y))], sr)
    gm = g[a:b]
    active = np.where(gm < 10 ** (-0.1 / 20))[0]
    report = dict(lufs=round(I2, 1), true_peak=round(TP, 1), lra=round(LRA, 1), duration=round(len(y) / sr, 2),
                  compression_db=round(ctx["gr"], 1), ride_db=round(ctx["ride_gr"], 1),
                  limiter_max_db=round(float(-20 * np.log10(gm.min())) if len(gm) else 0.0, 1),
                  limiter_active_s=round(len(active) / sr, 2),
                  limiter_moments=_moments(active, sr, music[0]), offset=head, sr=sr)
    if verbose:
        print(json.dumps(report))
    return y, sr, report


EXCERPT_PAD_S = 1.0  # limiter context either side; its look-ahead is 4 ms and its release settles in < 1 s


def render_excerpt(cfg, a, b):
    """The excerpt [a, b] (RAW seconds) exactly as it sounds in a full render, faster: the loudness gain is
    still measured on the whole piece, but the limiter (the slow part) runs only on the excerpt plus
    EXCERPT_PAD_S either side. Returns (excerpt, sr, report) with excerpt-level measurements, or None if
    the excerpt is outside the rendered piece."""
    c = normalize(cfg)
    y, sr, ctx = _prelimit(c)
    head = ctx["head"]
    i0 = max(0, int((a - head) * sr))
    i1 = min(len(y), max(0, int((b - head) * sr)))
    if i1 - i0 < sr * 0.2:
        return None
    pad = int(EXCERPT_PAD_S * sr)
    w0 = max(0, i0 - pad)
    to_end = i1 + pad >= len(y)          # near the end: limit to the end and trim the tail like render()
    w1 = len(y) if to_end else i1 + pad
    _stage("limiting the peaks")
    seg, _, g = M.limit(y[w0:w1], sr, c["ceiling_db"])
    if to_end:
        seg = M.trim_tail(seg, sr)
    exc = seg[i0 - w0:i1 - w0]
    ge = g[i0 - w0:i1 - w0]
    I, TP, _ = measure.lufs(exc, sr)
    report = dict(excerpt=True, lufs=round(I, 1), true_peak=round(TP, 1),
                  limiter_max_db=round(float(-20 * np.log10(ge.min())) if len(ge) else 0.0, 1),
                  gain_db=round(ctx["gain_db"], 2), compression_db=round(ctx["gr"], 1),
                  ride_db=round(ctx["ride_gr"], 1), offset=head, sr=sr,
                  span=[head + i0 / sr, head + i1 / sr])   # the RAW seconds actually rendered (after trimming)
    return exc, sr, report


def _moments(idx, sr, t0, gap=0.3):
    """Group limiter-active samples into moments (output-timeline seconds).

    Technically: idx are sample numbers counted from t0. Samples at most `gap` seconds apart belong together. Returns the
    first 20 as [start, end].
    """
    if not len(idx):
        return []
    t = idx / sr + t0
    out, s, prev = [], t[0], t[0]
    for v in t[1:]:
        if v - prev > gap:
            out.append([round(s, 2), round(prev, 2)])
            s = v
        prev = v
    out.append([round(s, 2), round(prev, 2)])
    return out[:20]


# ---------- files ----------
def output_paths(cfg):
    """Where the files go, and how their names begin: (folder, stem). The stem is the recording's name without "RAW"."""
    c = normalize(cfg)
    src = Path(c["src"])
    stem = c["stem"] or src.stem.replace("-RAW", "").replace("_RAW", "")
    if not isinstance(stem, str) or any(ch in stem for ch in "/\\:") or stem.strip(". ") == "" or ".." in stem:
        raise ValueError(f"The exported files' name can't contain / \\ : or .. ({stem!r}).")
    out_dir = Path(c["out_dir"] or project.exports_dir(src))
    return out_dir, stem


EXPORT_FORMATS = ("master", "cd", "mp3")   # 24-bit master WAV, 16-bit 44.1 kHz CD WAV, tagged 320k MP3
# Also on request, for engineers: "master_float", the master as 32-bit float; "cleaned", the sound after the repairs and
# room reduction only (32-bit float, the whole recording, lined up with it), to finish in a DAW.
ALL_FORMATS = EXPORT_FORMATS + ("master_float", "cleaned")
MP3_MARGIN_DB = 0.3   # MP3 encoding adds a few tenths of a dB to the peaks: the MP3 is limited this much lower first


def check_file(path, ceiling_db):
    """What a written file measures, for the export report: its name, loudness over the whole file, true peak, and
    whether that peak is over the ceiling (never, with ceiling_db None: the cleaned WAV isn't limited). The MP3 is
    measured as a player decodes it."""
    I, TP, _ = measure.measure_file(path)
    over = ceiling_db is not None and round(TP, 1) > ceiling_db
    return dict(file=Path(path).name, lufs=round(I, 1), true_peak=round(TP, 1), over=bool(over))


def _under_ceiling(x, sr, ceiling_db, write, start_db=0.0):
    """Limit x and write it, again lower if the written file's true peak is still over ceiling_db.

    In plain words: converting to 44.1 kHz, rounding to 16 bits and MP3 encoding all move the peaks a little, so the
    CD WAV and the MP3 can go over the ceiling the master kept to. Each is limited again after the conversion, and
    checked: if it is still over, it is made again with the limiter set lower by what was over.

    Technically: M.limit at ceiling_db - start_db, then write(y) writes the file and returns its path; check_file
    measures it. At most three tries, each lowering the limiter by the excess plus 0.05 dB. Returns the last check.
    """
    aim = ceiling_db - start_db
    for _ in range(3):
        path = write(M.limit(x, sr, aim)[0])
        chk = check_file(path, ceiling_db)
        if not chk["over"]:
            break
        aim -= chk["true_peak"] - ceiling_db + 0.05
    return chk


def master_and_export(cfg, formats=EXPORT_FORMATS):
    """Full render + deliverables in the output folder (default hallnotes/<recording>/exports/, so nothing next
    to the RAW is overwritten): any of ALL_FORMATS. The CD WAV and MP3 are made from the master at 44.1 kHz and limited
    again (_under_ceiling). report["checks"] has what each file measures.

    The master itself is written as rendered, as 24-bit and/or 32-bit float (the same samples, the float one not
    rounded). Its true peak can be a little over the ceiling (see dsp/master.limit's known limits), and its check says so.

    The cleaned WAV, for finishing in a DAW: in plain words, the recording with the noises repaired and the room turned
    down, and nothing else: no cut, fades, hall, air, width or loudness. It lines up with the original sample for sample,
    so it sits on top of it in a DAW and Hallnotes' times are right for it. Technically: stage 2 (stage_clean, cached)
    over the whole RAW timeline, written as 32-bit float at the recording's rate, without limiting; being float, any peak
    above 0 dBFS would be kept rather than clipped. Its check has no ceiling."""
    formats = set(formats)
    c = normalize(cfg)
    y, sr, rep = render(c)
    out_dir, stem = output_paths(c)
    out_dir.mkdir(parents=True, exist_ok=True)
    base = str(out_dir / stem)
    ceiling = c["ceiling_db"]
    files, checks = [], []
    if "master" in formats:
        _stage("writing the master")
        master_wav = f"{base}_master_24bit_{sr // 1000}k.wav"
        sf.write(master_wav, y, sr, subtype="PCM_24")
        files.append(master_wav)
        checks.append(check_file(master_wav, ceiling))
    if "master_float" in formats:
        _stage("writing the 32-bit float master")
        master_f = f"{base}_master_32f_{sr // 1000}k.wav"
        sf.write(master_f, y, sr, subtype="FLOAT")
        files.append(master_f)
        checks.append(check_file(master_f, ceiling))
    if "cleaned" in formats:
        _stage("writing the cleaned WAV")
        cleaned = f"{base}_cleaned_32f_{sr // 1000}k.wav"
        sf.write(cleaned, stage_clean(c, sr)[0], sr, subtype="FLOAT")
        files.append(cleaned)
        checks.append(check_file(cleaned, None))
    if formats & {"cd", "mp3"}:
        _stage("converting to 44.1 kHz")
        y44 = measure.resample(y, sr, 44100)
        if "cd" in formats:
            cd = f"{base}_CD_16bit_44k.wav"

            def write_cd(z):
                measure.write_cd(z, cd)
                return cd
            _stage("writing and checking the CD WAV")
            checks.append(_under_ceiling(y44, 44100, ceiling, write_cd))
            files.append(cd)
        if "mp3" in formats:
            mp3 = f"{base}_320k.mp3"

            def write_mp3(z):
                wav = measure.temp_wav(z, 44100)
                try:
                    measure.write_mp3(wav, mp3, c["title"], c["artist"])
                finally:
                    os.remove(wav)
                return mp3
            _stage("writing and checking the MP3")
            checks.append(_under_ceiling(y44, 44100, ceiling, write_mp3, start_db=MP3_MARGIN_DB))
            files.append(mp3)
    rep["files"], rep["checks"] = files, checks
    return rep


def web_version(cfg, target_lufs=-19.0, pre_ceiling=-1.6):
    """Website copy: from the master, optional downward ride, gain to target, limit to -1.6 before encoding
    (MP3 encoding adds a few tenths of a dB to the peaks).

    In plain words: on a web page, every piece should play about equally loud, so nobody has to reach for the volume.

    Technically: a new render from the same settings with this loudness and ceiling, then a 320 kbps MP3 at 44.1 kHz.
    Returns the MP3's path.
    """
    c = normalize(cfg)
    _PROGRESS.prefix = "website MP3: "
    try:
        y, sr, _ = render(dict(c, target_lufs=target_lufs, ceiling_db=pre_ceiling))
    finally:
        _PROGRESS.prefix = ""
    out_dir, stem = output_paths(c)
    out_dir.mkdir(parents=True, exist_ok=True)
    wav = str(out_dir / f"{stem}_web_tmp.wav")
    sf.write(wav, y, sr, subtype="PCM_24")
    mp3 = str(out_dir / f"{stem}_web_320k.mp3")
    measure.write_mp3(wav, mp3, c["title"], c["artist"])
    os.remove(wav)
    return mp3
