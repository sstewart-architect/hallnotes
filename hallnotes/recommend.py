# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Rule-based recommendations: measurements in, suggested settings + reasons out. No AI.

Each rule returns a Recommendation with the setting it changes, the suggested value, the
measurement behind it and a plain-language reason. Targets and thresholds come from a
preferences dict (DEFAULT_PREFS, overridable by a JSON file), so the rules encode *how to decide*
and the preferences encode *taste*.
"""
import json
import sys
from pathlib import Path

DEFAULT_PREFS = {
    "target_lufs": -19.0,          # integrated, music only (applause excluded)
    "ceiling_db": -1.3,            # true peak
    "reverb_wet_db": -12,          # "more"; -17 = "slight"
    "air_db": 1.5,
    "compression": False,          # compression lifts room noise in quiet passages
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
}

# What each preference may hold: the Preferences dialog and PUT /api/prefs accept nothing else.
# (kind, low, high) for numbers; a tuple of choices for the rest. None in the choices means "off".
PREF_SPEC = {
    "target_lufs": ("num", -30.0, -8.0),
    "ceiling_db": ("num", -6.0, 0.0),
    "reverb_wet_db": ("num_or_none", -30.0, -3.0),
    "air_db": ("num", 0.0, 6.0),
    "compression": ("bool",),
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
}

# Sound presets: named sets of preferences for a kind of sound. In Preferences one fills in the defaults for new
# projects; in Settings one is applied to the current piece (the rules then decide per recording, e.g. widening
# only a near-mono source). Each covers the same keys, so switching presets never leaves a value from another.
SOUND_PRESETS = {
    "concert_hall": {
        "label": "Concert hall",
        "about": "Hallnotes' defaults, from the composer's own mastering decisions across many concerts: a synthetic "
                 "hall at -12 dB (RT60 2.1 s), +1.5 dB air at 10 kHz, stronger room reduction, no compression, "
                 "-19 LUFS with a -1.3 dBTP ceiling. -19 was chosen over -16 and -14 even for loud sources, to keep "
                 "the dynamics and room noise low.",
        "prefs": {"target_lufs": -19.0, "ceiling_db": -1.3, "reverb_wet_db": -12, "air_db": 1.5, "widen_db": 3.0,
                  "denoise_default": "stronger", "ride": None},
    },
    "intimate": {
        "label": "Intimate",
        "about": "Less hall, closer sound: 'slight' reverb (-17 dB) and +1 dB air, otherwise as Concert hall. For solo "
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
                 "loud orchestral premiere mastered at -14. Hall, air and width as Concert hall.",
        "prefs": {"target_lufs": -14.0, "ceiling_db": -1.3, "reverb_wet_db": -12, "air_db": 1.5, "widen_db": 3.0,
                  "denoise_default": "stronger", "ride": {"thr_db": -26.0, "ratio": 1.8}},
    },
}
# The piece's settings a sound preset sets (Settings > Sound preset)
PRESET_SETTINGS = ("denoise", "opening", "widen_db", "reverb_wet_db", "air_db", "ride", "target_lufs", "ceiling_db")


def user_prefs_path():
    """Where the Preferences dialog saves: shared by the Mac app and `hallnotes serve` (unless --prefs names another)."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Hallnotes" / "preferences.json"
    return Path.home() / ".config" / "hallnotes" / "preferences.json"


def check_prefs(values):
    """Validate preferences from the page: known keys, sensible values. Returns a clean dict or raises ValueError."""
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


def save_prefs(values, path):
    """Write only the preferences that differ from the defaults, so later changes to a default still reach you."""
    p = Path(path)
    clean = check_prefs(values)
    _write_json(p, {k: v for k, v in clean.items() if v != DEFAULT_PREFS.get(k)})
    return load_prefs(p)


UI_DEFAULTS = {"hide_steps": False}


def load_ui(path):
    """What the interface remembers for every recording. A missing or damaged file gives the defaults."""
    try:
        d = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    return {k: d[k] if isinstance(d.get(k), bool) else v for k, v in UI_DEFAULTS.items()}


def save_ui(values, path):
    _write_json(Path(path), values)
    return load_ui(path)


def ts(t):
    """A time in the recording as the app shows it: m:ss.xx."""
    m, s = divmod(max(0.0, float(t)), 60)
    return f"{int(m)}:{s:05.2f}"


def load_prefs(path=None):
    p = dict(DEFAULT_PREFS)
    if path and Path(path).exists():
        p.update(json.loads(Path(path).read_text()))
    return p


def preset_settings(a, prefs, values):
    """The current piece's settings for a preference set: the rules run on this recording with the set's values."""
    _, cfg = recommend(dict(a), dict(prefs, **values))
    return {k: cfg[k] for k in PRESET_SETTINGS}


# Preference sets you name (Preferences > Save as set): {name: preferences}, in their own file next to the
# preferences file. Each set holds every preference, as it was in the dialog when saved.
def load_sets(path):
    try:
        d = json.loads(Path(path).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_set(path, name, values):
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
    sets = load_sets(path)
    if name not in sets:
        raise ValueError(f"there is no profile called '{name}'")
    del sets[name]
    _write_json(path, sets)
    return sets


def _write_json(path, d):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, indent=1) + "\n")
    tmp.replace(p)


def rec(rid, setting, value, reason, evidence=None, level="suggest"):
    """level: 'suggest' (apply-able, applied to new projects), 'option' (apply-able, not applied unless you
    choose it), 'warn' (check before mastering), 'info'."""
    return dict(id=rid, setting=setting, value=value, reason=reason, evidence=evidence or {}, level=level)


def recommend(a, prefs=None):
    """a: analysis dict. Returns (recommendations, suggested_config)."""
    P = dict(DEFAULT_PREFS, **(prefs or {}))
    R = []
    onset, end, dur = a["music_start"], a["music_end"], a["duration"]
    auto = bool(P["auto_timing"])
    timing = "suggest" if auto else "option"   # rules that depend on where the music was detected

    # --- is this really the live recording? ---
    render_signs = sum([a["digital_silence_s"] > 0.5, a["highs_in_gaps_db"] < -125, a["noise_floor_lsb16"] < 1.0,
                        a["sub40_in_gaps_db"] < -120])
    if render_signs >= 2:
        R.append(rec("render_check", None, None,
                     "Several signs of a MIDI / sample-library render, not a live recording: "
                     f"{a['digital_silence_s']} s of digital silence, highs in the gaps at {a['highs_in_gaps_db']} dB, "
                     f"noise floor {a['noise_floor_lsb16']} LSB. A very quiet live room can look the same; confirm "
                     "before mastering (live signs: a non-zero noise floor, clicks after the last note, an abrupt end).",
                     dict(digital_silence_s=a["digital_silence_s"], highs_in_gaps_db=a["highs_in_gaps_db"],
                          noise_floor_lsb16=a["noise_floor_lsb16"]), "warn"))
    if a.get("lowpass_hz"):
        R.append(rec("decoded_mp3", None, None,
                     f"Brick-wall lowpass at about {a['lowpass_hz']:.0f} Hz: this WAV may be a decoded MP3. "
                     "Look for an original source before mastering.", dict(lowpass_hz=a["lowpass_hz"]), "warn"))
    if a["clipping_runs"]:
        where = "in the applause only" if all(
            any(s <= ct <= e + 0.5 for s, e in a["applause"]) for ct in a["clipping_times"]) else "in the music"
        R.append(rec("clipping", None, None, f"{a['clipping_runs']} clipped runs (3+ samples), {where}. "
                     "Isolated 1-2 sample overs are inaudible and left alone.",
                     dict(times=a["clipping_times"][:10]), "warn" if where == "in the music" else "info"))

    # --- start ---
    head = None   # where the master would start if the detected music span is applied
    if a["entrance_applause"] or onset > 3.0:
        head = round(max(0.0, onset - P["head_room_s"]), 2)
        R.append(rec("fade_in", "fade_in", P["head_room_s"],
                     f"Fade in over the {P['head_room_s']:.0f} s of room sound kept before the first note."))
    else:
        fi = round(min(P["head_room_s"], max(0.2, onset * 0.8)), 2)
        R.append(rec("fade_in", "fade_in", fi,
                     f"The music starts at {ts(onset)}, right away: fade in over {fi} s.", dict(music_start=onset)))

    why = (" after entrance applause" if a["entrance_applause"] else
           f" after {onset:.1f} s of room or talk" if onset > 3.0 else "")
    R.append(rec("music", "music", [round(onset, 2), round(end, 2)],
                 f"Music detected from {ts(onset)}{why} to {ts(end)}. Loudness is measured on that span, so the "
                 f"applause and room before and after don't count, and the master starts {P['head_room_s']:.0f} s "
                 "before the music: " + (f"everything before {ts(head)} is cut." if head else "nothing is cut."),
                 dict(music_start=onset, music_end=end, entrance_applause=a["entrance_applause"]), timing))

    # --- noise region (room-only stretch before the music) ---
    nr = None
    lo = head if head is not None else 0.0
    app_end = max([b for _, b in a["entrance_applause"]], default=0.0)
    start_room = max(lo, app_end + 0.3)
    if onset - start_room >= 0.6:
        nr = [round(max(start_room, onset - 1.6), 2), round(onset - 0.05, 2)]
        R.append(rec("noise_region", "noise_region", nr,
                     f"Room-only stretch {ts(nr[0])} – {ts(nr[1])} before the first note: use it as the noise sample."))
    else:
        R.append(rec("noise_region", "noise_region", None,
                     "No clean room-only stretch before the music: estimate the room from the quietest moments.",
                     level="info"))

    # --- room reduction ---
    gain = P["target_lufs"] - a.get("lufs_music", a["lufs_file"])
    room_t = round(a["room_dbfs"] + gain, 1)
    a["room_at_target_dbfs"] = room_t
    if room_t < P["quiet_room_at_target_db"]:
        R.append(rec("denoise", "denoise", None,
                     f"The room is very quiet: about {room_t} dBFS at master level. Try NO room reduction first "
                     "and compare with the stronger setting; at this level any reduction risks the sound for little gain.",
                     dict(room_dbfs=a["room_dbfs"], room_at_target=room_t)))
    elif P["denoise_default"] is None:
        R.append(rec("denoise", "denoise", None,
                     f"Room at about {room_t} dBFS at master level; your preferences turn room reduction off.",
                     dict(room_dbfs=a["room_dbfs"], room_at_target=room_t), "info"))
    else:
        how = ("stronger band reduction (down to ~60 Hz rumble)" if P["denoise_default"] == "stronger"
               else "light band reduction (above about 900 Hz)")
        R.append(rec("denoise", "denoise", P["denoise_default"],
                     f"Room at about {room_t} dBFS at master level: {how}.",
                     dict(room_dbfs=a["room_dbfs"], room_at_target=room_t)))
        if onset < 60:
            o = dict(region=nr or a["quietest_second"], over_db=P["opening_over_db"], end=round(onset + 10, 1))
            R.append(rec("opening", "opening", o,
                         "Extra reduction for the quiet opening, from the opening's own room sound, blended out "
                         f"by {ts(o['end'] + 2)}. Extend 'end' past any early pause; lower over_db (1.5) if soft "
                         "harmonics sit close to the noise."))

    # --- stereo ---
    corr = a["lr_correlation"]
    if corr > P["widen_corr_above"] and not P["widen_db"]:
        R.append(rec("widen", "widen_db", 0, f"L/R correlation {corr} (near mono), but your preferences add no width.",
                     dict(corr=corr), "info"))
    elif corr > P["widen_corr_above"]:
        R.append(rec("widen", "widen_db", P["widen_db"],
                     f"L/R correlation {corr} (near mono): add {P['widen_db']} dB side above 150 Hz.", dict(corr=corr)))
    else:
        R.append(rec("widen", "widen_db", 0, f"L/R correlation {corr}: the image is already wide enough.",
                     dict(corr=corr), "info"))

    # --- tone, space, dynamics ---
    if P["reverb_wet_db"] is None:
        R.append(rec("reverb", "reverb_wet_db", None, "No synthetic hall: your preferences add no reverb.", level="info"))
    else:
        R.append(rec("reverb", "reverb_wet_db", P["reverb_wet_db"],
                     f"Synthetic hall at {P['reverb_wet_db']:g} dB wet (RT60 2.1 s; nothing below 180 Hz feeds it)."))
    if P["air_db"]:
        R.append(rec("air", "air_db", P["air_db"], f"+{P['air_db']:g} dB high shelf at 10 kHz."))
    else:
        R.append(rec("air", "air_db", 0, "No air shelf: your preferences add none.", level="info"))
    if P["ride"]:
        R.append(rec("ride", "ride", dict(P["ride"]),
                     f"Downward-only ride (threshold {P['ride']['thr_db']:g} dB RMS, ratio {P['ride']['ratio']:g}): the "
                     "loudest passages come down slowly before the loudness gain, so the limiter works less and quiet "
                     "parts keep their level."))
    if not P["compression"]:
        R.append(rec("compress", "compress", None, "No compression: it lifts room noise in quiet passages.", level="info"))
    R.append(rec("loudness", "target_lufs", P["target_lufs"],
                 f"Music measures {a.get('lufs_music')} LUFS (LRA {a.get('lra_music')}); normalize to "
                 f"{P['target_lufs']} LUFS with a {P['ceiling_db']} dBTP true-peak limiter.",
                 dict(lufs_music=a.get("lufs_music"), peak_dbfs=a["peak_dbfs"])))

    # --- ending ---
    duck = fade_out = None
    if a["end_applause"]:
        s, e = a["end_applause"][0]
        loud = (a.get("end_applause_clipped") or
                (a.get("music_level_p99") is not None and a.get("end_applause_peak_db", -99) > a["music_level_p99"] + 3))
        dd = P["duck_db_loud_applause"] if loud else P["duck_db_ensemble"]
        ramp = P["duck_ramp_s"]
        duck = [round(max(0.0, s - ramp), 2), round(s, 2), dd]   # already down when the applause starts
        fade_out = [round(s + 0.25, 2), round(min(dur, s + 0.25 + P["applause_fade_s"]), 2)]
        R.append(rec("duck", "duck", duck,
                     f"Applause from {ts(s)}. " + ("It is louder than the music (or clipped), so turn it down "
                     f"{-dd} dB as it starts or the limiter will grab it." if loud else
                     f"Turn it down {-dd} dB as it starts."),
                     dict(applause=[s, e], applause_peak=a.get("end_applause_peak_db"),
                          music_p99=a.get("music_level_p99")), timing))
        R.append(rec("fade_out", "fade_out", fade_out, f"Fade the applause over {P['applause_fade_s']:.0f} s and let "
                     "the reverb ring out. Or fade before it if you'd rather not keep it.", level=timing))
    elif dur - end > 0.5:
        fade_out = [round(end, 2), round(min(dur, end + 2.0), 2)]
        R.append(rec("fade_out", "fade_out", fade_out,
                     f"Music rings out by {ts(end)}; fade before any clicks after it.", level=timing))

    # --- noises ---
    nc = a["noise_candidates"]
    if nc:
        acc = sum(h["at_loud_peak"] for h in nc)
        R.append(rec("noises", None, None,
                     f"{len(nc)} noise candidates to audition ({acc} coincide with loud peaks: likely accents). "
                     "Listen before repairing: extended techniques and pizzicato trip detectors.", level="info"))

    if not auto:   # a new project covers the whole file until you apply the detected times
        duck = fade_out = None
    cfg = {
        "trim": None, "pre_roll": P["head_room_s"],   # the head cut follows the music start
        "fade_in": next(r["value"] for r in R if r["id"] == "fade_in"),
        "noise_region": nr,
        "denoise": next(r["value"] for r in R if r["id"] == "denoise"),
        "opening": next((r["value"] for r in R if r["id"] == "opening"), None),
        "music": [onset, end] if auto else [0.0, round(dur, 2)],
        "widen_db": next(r["value"] for r in R if r["id"] == "widen"),
        "reverb_wet_db": P["reverb_wet_db"], "air_db": P["air_db"], "compress": None,
        "ride": dict(P["ride"]) if P["ride"] else None,
        "target_lufs": P["target_lufs"], "ceiling_db": P["ceiling_db"],
        "duck": duck, "fade_out": fade_out, "repairs": [],
    }
    return R, cfg
