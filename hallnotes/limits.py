# SPDX-License-Identifier: GPL-3.0-or-later
"""Limits on the settings a render accepts, checked before any work starts.

The page only sends sensible values, but the settings also come from project files, which people share, and in the
demo from anyone on the internet. A value far outside what any recording needs (a 100 000 s reverb, a repair window
of 2^28 samples, NaN) would make one request use all the memory or run for hours. check_config refuses those with a
message, and leaves everything a real piece uses alone.

How it fits together: server._full_cfg calls check_config on every request that renders (preview, export, verify, the
repaired spectrogram, what was removed); check_repairs is also used alone for a repair's "after" clip. The bounds are
wide: about ten times what the presets, the interface and the approved pieces use, so they guard against abuse, not
taste. Targets and thresholds that are a matter of taste belong in preferences.py, not here.
"""
import inspect
import math

# Numbers: (low, high). None as a value is accepted where the setting allows "off".
BOUNDS = {
    "reverb_wet_db": (-60.0, 0.0),
    "reverb_rt60": (0.1, 12.0),
    "air_db": (-24.0, 24.0),
    "widen_db": (-24.0, 24.0),
    "target_lufs": (-60.0, 0.0),
    "ceiling_db": (-30.0, 0.0),
    "fade_in": (0.0, 600.0),
    "pre_roll": (0.0, 600.0),
    "low_cut_hz": (10.0, 1000.0),
}
MAX_EQ_BANDS = 32
MAX_REPAIRS = 1000
MAX_EVENTS = 100            # events or windows in one repair
FFT_N = (16, 32768)         # window sizes, in samples, for repairs and room reduction
TIME_MAX = 24 * 3600.0      # no time in the settings is more than a day


def _num(v, what, lo=-1e9, hi=1e9):
    """A finite number between lo and hi, or ValueError naming the setting."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise ValueError(f"{what} must be a number from {lo:g} to {hi:g}")
    return v


def _finite(o, what="a setting"):
    """Every number anywhere in o is finite (JSON from Python can carry NaN and Infinity)."""
    if isinstance(o, float) and not math.isfinite(o):
        raise ValueError(f"{what} isn't a number")
    if isinstance(o, dict):
        for k, v in o.items():
            _finite(v, k)
    elif isinstance(o, (list, tuple)):
        for v in o:
            _finite(v, what)


def _times(v, what, size=2):
    """A list of `size` times in seconds (a span, or a span and a level)."""
    if not isinstance(v, (list, tuple)) or len(v) != size:
        raise ValueError(f"{what} must be a list of {size} numbers")
    for t in v:
        if t is not None:
            _num(t, what, -TIME_MAX, TIME_MAX)


def _params(params, fn, what, skip=()):
    """A repair's or room reduction's own values: only fn's arguments, numbers finite, window sizes and hops within
    FFT_N, lists short."""
    if params is None:
        return
    if not isinstance(params, dict):
        raise ValueError(f"{what} must be a set of values")
    allowed = set(inspect.signature(fn).parameters) - {"x", "sr"} - set(skip)
    unknown = set(params) - allowed
    if unknown:
        raise ValueError(f"unknown {what}: {', '.join(sorted(unknown))}")
    for k, v in params.items():
        if k in ("n", "hop") and v is not None:
            _num(v, f"{what} {k}", *FFT_N)
        elif k == "smooth" and v is not None:
            if not isinstance(v, (list, tuple)) or len(v) > 2:
                raise ValueError(f"{what} smooth must be two numbers")
            for s in v:
                _num(s, f"{what} smooth", 1, 99)
        elif k == "chunk_s" and v is not None:
            _num(v, f"{what} chunk_s", 1, 600)
        elif isinstance(v, (list, tuple)):
            if len(v) > MAX_EVENTS * 2:
                raise ValueError(f"{what} {k} is too long")
            for x in v:
                if isinstance(x, (list, tuple)):
                    _times(x, f"{what} {k}", len(x) if 1 <= len(x) <= 3 else 2)
                elif x is not None and not isinstance(x, str):
                    _num(x, f"{what} {k}")
        elif v is not None and not isinstance(v, str):
            _num(v, f"{what} {k}")


def check_repairs(repairs):
    """The repairs list: at most MAX_REPAIRS, each a known kind, with at most MAX_EVENTS events of two times, and only
    its function's own values. ValueError with a message otherwise."""
    from .dsp.repair import decough, harmonic_clamp
    if not isinstance(repairs, list) or len(repairs) > MAX_REPAIRS:
        raise ValueError(f"repairs must be a list of at most {MAX_REPAIRS}")
    for r in repairs:
        if not isinstance(r, dict):
            raise ValueError("each repair must be a set of values")
        kind = r.get("kind", "decough")
        if kind == "harmonic_clamp":
            _params(r.get("params"), harmonic_clamp, "repair values")
            continue
        if kind != "decough":
            raise ValueError(f"unknown repair kind: {kind}")
        for key in ("events", "windows"):
            spans = r.get(key) or []
            if not isinstance(spans, list) or len(spans) > MAX_EVENTS:
                raise ValueError(f"a repair's {key} must be a list of at most {MAX_EVENTS}")
            for e in spans:
                _times(e, f"a repair's {key}")
        _params(r.get("params"), decough, "repair values", skip=("events", "windows"))
        _params(r.get("low_params"), decough, "repair values", skip=("events", "windows"))
        for k in ("below_hz", "above_hz"):
            if r.get(k) is not None:
                _num(r[k], k, 1, 200000)


def check_config(c):
    """The settings of one render, or ValueError with a message for the person. Changes nothing."""
    from .dsp import master
    from .dsp.denoise import dehiss_mb
    if not isinstance(c, dict):
        raise ValueError("the settings must be a set of values")
    _finite(c)
    for k, (lo, hi) in BOUNDS.items():
        if c.get(k) is not None:
            _num(c[k], k, lo, hi)
    if c.get("reverb_hall") not in (None, *master.HALLS):
        raise ValueError(f"unknown hall: {c['reverb_hall']}")
    for k in ("trim", "noise_region", "music", "fade_out"):
        if c.get(k) is not None:
            _times(c[k], k)
    if c.get("duck") is not None:
        _times(c["duck"], "duck", 3)
    eq = c.get("eq") or []
    if not isinstance(eq, list) or len(eq) > MAX_EQ_BANDS:
        raise ValueError(f"the EQ must be a list of at most {MAX_EQ_BANDS} bands")
    for b in eq:
        if not isinstance(b, dict):
            raise ValueError("each EQ band must be a set of values")
        _num(b.get("hz"), "an EQ band's frequency", 10, 30000)
        _num(b.get("gain_db", 0), "an EQ band's gain", -24, 24)
    for k in ("compress", "ride"):
        if c.get(k) is not None:
            if not isinstance(c[k], dict):
                raise ValueError(f"{k} must be a set of values")
            _num(c[k].get("thr_db", -30), f"{k} threshold", -100, 0)
            _num(c[k].get("ratio", 2), f"{k} ratio", 1, 100)
    if isinstance(c.get("denoise"), dict):
        _params(c["denoise"], dehiss_mb, "room reduction values", skip=("noise",))
    elif c.get("denoise") not in (None, "off", "light", "stronger"):
        raise ValueError(f"unknown room reduction: {c['denoise']}")
    if c.get("opening") is not None:
        o = c["opening"]
        if not isinstance(o, dict):
            raise ValueError("opening must be a set of values")
        if o.get("region") is not None:
            _times(o["region"], "the opening's region")
        _num(o.get("over_db", 3), "the opening's extra reduction", 0, 60)
        if o.get("end") is not None:
            _num(o["end"], "the opening's end", 0, TIME_MAX)
    check_repairs(c.get("repairs") or [])
