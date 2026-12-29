# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Preferences and sound profiles: the taste behind the recommendations, and where it is saved.

In plain words: how loud a master should be, how much hall to add, how far to turn the applause down. These are choices,
not facts, so they are kept apart from the rules that use them (recommend.py). You can change them in the app under
"Edit defaults and profiles", and save a set of them under a name as a profile.

Technically: everything is plain JSON in three files next to each other:
  preferences.json       "My defaults": only the values that differ from DEFAULT_PREFS
  preference-sets.json   your named profiles, each with every value
  repair-presets.json    your own repair presets (Adjust > Save as repair preset), each a built-in preset plus values
  interface.json         what the interface remembers, such as hiding the steps
In the code and the files a profile is called a "set", or a "preset" when it is built in.

To add a preference: give it a default in DEFAULT_PREFS and its limits in PREF_SPEC, use it in a rule in recommend.py, and
add its field to the Defaults dialog (openPrefs in app.js).

Units: LUFS is loudness over time (EBU R128), dBTP is the highest peak including those between samples, and other dB
values are changes, where 0 changes nothing.
"""
import json
import os
import sys
from pathlib import Path

# ---------- the values ----------
# What new pieces start with, until you save your own.
DEFAULT_PREFS = {
    "target_lufs": -19.0,          # integrated, music only (applause excluded)
    "ceiling_db": -1.3,            # true peak
    "reverb_wet_db": -12,          # "more"; -17 = "slight"
    "air_db": 1.5,
    # The EQ belongs to each piece (the EQ tab), not to the preferences, and starts flat. A 40 Hz low cut is suggested for
    # a recording whose 10-40 Hz share of the music's power is above low_cut_suggest_db: of four approved concert
    # masters, only one with clear rumble below 25 Hz was above -30 dB (-24.6); the others were at -36 to -50 dB.
    "low_cut_suggest_db": -30.0,
    "widen_corr_above": 0.9,       # widen only near-mono sources
    "widen_db": 3.0,
    "quiet_room_at_target_db": -75,  # room this quiet at master level -> offer no room reduction
    "denoise_default": "stronger",
    "opening_over_db": 3.0,
    "head_room_s": 1.0,            # start this long before the first note, fade in over room only
    "duck_db_ensemble": -6,
    "duck_db_loud_applause": -18,  # applause much louder than the music (solo instrument)
    "applause_fade_s": 5.0,
    "duck_ramp_s": 0.05,           # the duck drops this fast: immediate to the ear, without a click
    # Apply the detected music start/end (head cut, applause duck, fade-out, loudness span) to new projects.
    # Off: a new project covers the whole file; the detected times are offered to apply after checking them.
    "auto_timing": False,
    "ride": None,                  # {"thr_db": -26, "ratio": 1.8}: downward-only ride, keeps quiet parts, lowers peaks
    "noise_list_first": 15,        # the Noises tab lists this many likeliest noises, and Show more adds as many again
    # Find more like this (a repair card) lists at most similar_n noises whose shape is within similar_max of the repaired
    # one (similar.py: 1 is about one step of 6 dB in one band, a doubled length or a clear change in noisiness).
    "similar_n": 10,
    "similar_max": 2.5,
    # The suggested hall (Settings > Reverb > Hall) matches the recording's own decay. It is "fairly sure" with at least
    # room_falls_sure measured falls whose pitches agree within room_band_spread (a fraction), "less sure" from
    # room_falls_least, and below that not measured (Concert hall is suggested). On four approved concert recordings two
    # had over 200 falls, two had 7 and 25.
    "room_falls_sure": 100,
    "room_falls_least": 30,
    "room_band_spread": 0.25,
}

# What each preference may hold: the Preferences dialog and PUT /api/prefs accept nothing else.
# (kind, low, high) for numbers; a tuple of choices for the rest. None in the choices means "off".
PREF_SPEC = {
    "target_lufs": ("num", -30.0, -8.0),
    "ceiling_db": ("num", -6.0, 0.0),
    "reverb_wet_db": ("num_or_none", -30.0, -3.0),
    "air_db": ("num", 0.0, 6.0),
    "low_cut_suggest_db": ("num", -60.0, -10.0),
    "widen_corr_above": ("num", 0.5, 1.0),
    "widen_db": ("num", 0.0, 6.0),
    "quiet_room_at_target_db": ("num", -100.0, -50.0),
    "denoise_default": ("choice", None, "light", "stronger"),
    "opening_over_db": ("num", 0.0, 6.0),
    "head_room_s": ("num", 0.0, 5.0),
    "duck_db_ensemble": ("num", -30.0, 0.0),
    "duck_db_loud_applause": ("num", -40.0, 0.0),
    "applause_fade_s": ("num", 0.5, 20.0),
    "duck_ramp_s": ("num", 0.005, 1.0),
    "auto_timing": ("bool",),
    "ride": ("ride",),
    "noise_list_first": ("num", 5, 100),
    "similar_n": ("num", 1, 50),
    "similar_max": ("num", 0.5, 10.0),
    "room_falls_sure": ("num", 10, 2000),
    "room_falls_least": ("num", 1, 1000),
    "room_band_spread": ("num", 0.05, 1.0),
}

# Sound presets: named sets of preferences for a kind of sound. In Preferences one fills in the defaults for new
# projects; in Settings one is applied to the current piece (the rules then decide per recording, e.g. widening
# only a near-mono source). Each covers the same keys, so switching presets never leaves a value from another.
SOUND_PRESETS = {
    # The id stays "concert_hall" (it is saved in projects and preferences); the label became Standard in 0.8.1, so
    # that it isn't mistaken for the Concert hall among the halls (dsp/master.HALLS), which a profile doesn't choose.
    "concert_hall": {
        "label": "Standard",
        "about": "Hallnotes' defaults, from the composer's own mastering decisions across many concerts: reverb at "
                 "-12 dB in the hall that suits the room, +1.5 dB air at 10 kHz, stronger room reduction, no compression, "
                 "-19 LUFS with a -1.3 dBTP ceiling. -19 was chosen over -16 and -14 even for loud sources, to keep "
                 "the dynamics and room noise low.",
        "prefs": {"target_lufs": -19.0, "ceiling_db": -1.3, "reverb_wet_db": -12, "air_db": 1.5, "widen_db": 3.0,
                  "denoise_default": "stronger", "ride": None},
    },
    "intimate": {
        "label": "Intimate",
        "about": "Less hall, closer sound: 'slight' reverb (-17 dB) and +1 dB air, otherwise as Standard. For solo "
                 "and chamber music in a room that already has some warmth. It's the 'slight' alternative offered "
                 "in the opening comparisons.",
        "prefs": {"target_lufs": -19.0, "ceiling_db": -1.3, "reverb_wet_db": -17, "air_db": 1.0, "widen_db": 3.0,
                  "denoise_default": "stronger", "ride": None},
    },
    "natural": {
        "label": "Natural, no additions",
        "about": "Nothing added: no synthetic reverb, air or widening, and only light room reduction (above about "
                 "900 Hz). Closest to what the microphones heard. For auditions and competitions that forbid "
                 "processing beyond level, archival copies, or a hall that already sounds right.",
        "prefs": {"target_lufs": -19.0, "ceiling_db": -1.3, "reverb_wet_db": None, "air_db": 0.0, "widen_db": 0.0,
                  "denoise_default": "light", "ride": None},
    },
    "streaming": {
        "label": "Louder for streaming",
        "about": "-14 LUFS, the level Spotify and YouTube play everything at, so it doesn't sound quieter than the "
                 "track before it. A slow downward ride (threshold -26 dB, ratio 1.8) takes the loudest passages down "
                 "first, so the limiter works less and quiet openings keep their level; it was used this way on a "
                 "loud orchestral premiere mastered at -14. Reverb, air and width as Standard.",
        "prefs": {"target_lufs": -14.0, "ceiling_db": -1.3, "reverb_wet_db": -12, "air_db": 1.5, "widen_db": 3.0,
                  "denoise_default": "stronger", "ride": {"thr_db": -26.0, "ratio": 1.8}},
    },
}


# ---------- where they are saved ----------
def user_prefs_path():
    """Where the Preferences dialog saves: shared by the Mac app and `hallnotes serve` (unless --prefs names another)."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Hallnotes" / "preferences.json"
    if sys.platform == "win32":
        base = os.environ.get("APPDATA")
        return (Path(base) if base else Path.home() / "AppData" / "Roaming") / "Hallnotes" / "preferences.json"
    return Path.home() / ".config" / "hallnotes" / "preferences.json"


# ---------- My defaults ----------
def check_prefs(values):
    """Make sure preferences from the page make sense, before they are used or saved.

    In plain words: refuses a value that can't be right, such as a loudness of +20, and says what was wrong.

    Technically: every key must be in PREF_SPEC and its value of the kind and in the range given there (limits included).
    True and False are refused as numbers, which Python would otherwise accept as 1 and 0. Returns a new dict with
    numbers as floats, or raises ValueError with a message for the person.
    """
    out = {}
    for k, v in values.items():
        if k not in PREF_SPEC:
            raise ValueError(f"unknown preference {k!r}")
        kind = PREF_SPEC[k][0]
        if kind in ("num", "num_or_none"):
            if v is None and kind == "num_or_none":
                out[k] = None
                continue
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise ValueError(f"{k} must be a number")
            lo, hi = PREF_SPEC[k][1:]
            if not lo <= v <= hi:
                raise ValueError(f"{k} must be between {lo} and {hi}")
            out[k] = float(v)
        elif kind == "bool":
            if not isinstance(v, bool):
                raise ValueError(f"{k} must be true or false")
            out[k] = v
        elif kind == "choice":
            if v not in PREF_SPEC[k][1:]:
                raise ValueError(f"{k} must be one of {PREF_SPEC[k][1:]}")
            out[k] = v
        elif kind == "ride":
            if v is not None:
                if not isinstance(v, dict) or set(v) != {"thr_db", "ratio"}:
                    raise ValueError("ride must be off or {thr_db, ratio}")
                thr, ratio = v["thr_db"], v["ratio"]
                if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (thr, ratio)) \
                        or not (-60 <= thr <= 0 and 1 <= ratio <= 10):
                    raise ValueError("ride: thr_db -60 to 0, ratio 1 to 10")
                v = {"thr_db": float(thr), "ratio": float(ratio)}
            out[k] = v
    return out


def _known(values):
    """Only the preferences that still exist: a file saved by an older version may hold one that has been removed."""
    return {k: v for k, v in values.items() if k in PREF_SPEC}


def load_prefs(path=None):
    """The preferences in use: the defaults, with the values saved in the file at `path` on top."""
    p = dict(DEFAULT_PREFS)
    if path and Path(path).exists():
        p.update(_known(json.loads(Path(path).read_text())))
    return p


def save_prefs(values, path):
    """Check and save preferences, and return all of them.

    Only the ones that differ from the defaults are written, so later changes to a default still reach you.
    """
    p = Path(path)
    clean = check_prefs(values)
    _write_json(p, {k: v for k, v in clean.items() if v != DEFAULT_PREFS.get(k)})
    return load_prefs(p)


# ---------- what the interface remembers ----------
UI_DEFAULTS = {"hide_steps": False, "hide_spectrogram": False, "stereo_wave": False}


def load_ui(path):
    """What the interface remembers for every recording. A missing or damaged file gives the defaults."""
    try:
        d = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    return {k: d[k] if isinstance(d.get(k), bool) else v for k, v in UI_DEFAULTS.items()}


def save_ui(values, path):
    """Save what the interface remembers, and return it as load_ui would."""
    _write_json(Path(path), values)
    return load_ui(path)


# ---------- your named profiles ----------
# Preference sets you name (Preferences > Save as set): {name: preferences}, in their own file next to the
# preferences file. Each set holds every preference, as it was in the dialog when saved.
def load_sets(path):
    """Your named profiles, {name: preferences}. A missing or damaged file gives none."""
    try:
        d = json.loads(Path(path).read_text())
        return {name: _known(v) for name, v in d.items()} if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_set(path, name, values):
    """Save a profile under a name, replacing one with the same name. Returns (name as saved, all profiles).

    The name is trimmed, must be 1 to 40 characters, and can't be a built-in profile's (capitals don't matter). Raises
    ValueError with a message for the person if it isn't valid.
    """
    name = " ".join(str(name).split())
    if not name or len(name) > 40:
        raise ValueError("a profile needs a name of 1 to 40 characters")
    if name.casefold() in {p["label"].casefold() for p in SOUND_PRESETS.values()} | {"my defaults"}:
        raise ValueError(f"'{name}' is a built-in profile's name; choose another")
    sets = load_sets(path)
    sets[name] = dict(DEFAULT_PREFS, **check_prefs(values))
    _write_json(path, sets)
    return name, sets


def delete_set(path, name):
    """Delete a named profile. Returns the ones left. Raises ValueError if there is none with that name."""
    sets = load_sets(path)
    if name not in sets:
        raise ValueError(f"there is no profile called '{name}'")
    del sets[name]
    _write_json(path, sets)
    return sets


# ---------- your repair presets ----------
# A repair you adjusted, kept under a name (Adjust > Save as repair preset…), to use on any recording:
# {name: {"base": a built-in preset's key, "params": {...}, "below_hz": Hz or None, "about": "what it's for"}}.
# A repair made with one keeps its own copy of these values, so a project renders the same on another computer or
# after the preset is changed or deleted. The built-in presets (dsp/repair.PRESETS) are never changed.
REPAIR_PRESET_TEXT = 200   # the longest "what it's for", in characters


def _repair_names():
    """The built-in repair presets' keys and the names the menus show for them, in lower case: a preset of yours
    can't use one."""
    from .dsp.repair import PRESETS
    return {k.casefold() for k in PRESETS} | {k.replace("_", " ").casefold() for k in PRESETS} | {"cough"}


def check_repair_preset(entry):
    """A repair preset as it may be saved, or ValueError with a message for the person.

    Technically: base must be a key of repair.PRESETS; params may hold only decough's own arguments, each a number,
    a word, a list of numbers or empty (no windows: those belong to one noise); below_hz is None or 20 to 100000 Hz.
    """
    import inspect
    from .dsp.repair import PRESETS, decough
    if not isinstance(entry, dict) or entry.get("base") not in PRESETS:
        raise ValueError("a repair preset must start from one of the built-in presets")
    allowed = set(inspect.signature(decough).parameters) - {"x", "sr", "events", "windows"}
    params = entry.get("params") or {}
    if not isinstance(params, dict) or set(params) - allowed:
        raise ValueError(f"unknown repair values: {', '.join(sorted(set(params) - allowed)) if isinstance(params, dict) else params}")
    ok = lambda v: v is None or (isinstance(v, (int, float, str)) and not isinstance(v, bool)) or \
        (isinstance(v, list) and all(isinstance(n, (int, float)) and not isinstance(n, bool) for n in v))
    if not all(ok(v) for v in params.values()):
        raise ValueError("each repair value must be a number, a word, a list of numbers or empty")
    below = entry.get("below_hz")
    if below is not None and (isinstance(below, bool) or not isinstance(below, (int, float)) or not 20 <= below <= 100000):
        raise ValueError("the top of the range must be between 20 and 100000 Hz, or empty")
    about = " ".join(str(entry.get("about") or "").split())[:REPAIR_PRESET_TEXT]
    return {"base": entry["base"], "params": dict(params), "below_hz": below, "about": about}


def load_repair_presets(path):
    """Your repair presets, {name: preset}. A missing or damaged file gives none, and a damaged entry is left out."""
    try:
        d = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    out = {}
    for name, entry in (d.items() if isinstance(d, dict) else []):
        try:
            out[name] = check_repair_preset(entry)
        except ValueError:
            pass
    return out


def save_repair_preset(path, name, entry):
    """Save a repair preset under a name, replacing one with the same name. Returns (name as saved, all of them).

    The name is trimmed, must be 1 to 40 characters, and can't be a built-in preset's (capitals don't matter). Raises
    ValueError with a message for the person if the name or the values aren't valid.
    """
    name = " ".join(str(name).split())
    if not name or len(name) > 40:
        raise ValueError("a repair preset needs a name of 1 to 40 characters")
    if name.casefold() in _repair_names():
        raise ValueError(f"'{name}' is a built-in preset's name; choose another")
    presets = load_repair_presets(path)
    presets[name] = check_repair_preset(entry)
    _write_json(path, presets)
    return name, presets


def delete_repair_preset(path, name):
    """Delete one of your repair presets. Returns the ones left. Raises ValueError if there is none with that name.
    Repairs already made with it keep their values."""
    presets = load_repair_presets(path)
    if name not in presets:
        raise ValueError(f"there is no repair preset called '{name}'")
    del presets[name]
    _write_json(path, presets)
    return presets


# ---------- writing ----------
def _write_json(path, d):
    """Write a settings file safely.

    In plain words: if the computer stops halfway, you keep the old file instead of half a new one.

    Technically: writes a .tmp file beside it, then renames it over the old one in a single step.
    """
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1) + "\n")
    tmp.replace(p)
