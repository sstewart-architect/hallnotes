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
}


def ts(t):
    """A time in the recording as the app shows it: m:ss.xx."""
    m, s = divmod(max(0.0, float(t)), 60)
    return f"{int(m)}:{s:05.2f}"


def load_prefs(path=None):
    p = dict(DEFAULT_PREFS)
    if path and Path(path).exists():
        p.update(json.loads(Path(path).read_text()))
    return p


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
    check = "" if auto else " Not applied until you choose it: check the markers on the waveform first."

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
                 "before the music: " + (f"everything before {ts(head)} is cut." if head else "nothing is cut.") + check,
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
    else:
        R.append(rec("denoise", "denoise", P["denoise_default"],
                     f"Room at about {room_t} dBFS at master level: stronger band reduction (down to ~60 Hz rumble).",
                     dict(room_dbfs=a["room_dbfs"], room_at_target=room_t)))
        if onset < 60:
            o = dict(region=nr or a["quietest_second"], over_db=P["opening_over_db"], end=round(onset + 10, 1))
            R.append(rec("opening", "opening", o,
                         "Extra reduction for the quiet opening, from the opening's own room sound, blended out "
                         f"by {ts(o['end'] + 2)}. Extend 'end' past any early pause; lower over_db (1.5) if soft "
                         "harmonics sit close to the noise."))

    # --- stereo ---
    corr = a["lr_correlation"]
    if corr > P["widen_corr_above"]:
        R.append(rec("widen", "widen_db", P["widen_db"],
                     f"L/R correlation {corr} (near mono): add {P['widen_db']} dB side above 150 Hz.", dict(corr=corr)))
    else:
        R.append(rec("widen", "widen_db", 0, f"L/R correlation {corr}: the image is already wide enough.",
                     dict(corr=corr), "info"))

    # --- tone, space, dynamics ---
    R.append(rec("reverb", "reverb_wet_db", P["reverb_wet_db"],
                 f"Synthetic hall at {P['reverb_wet_db']} dB wet (RT60 2.1 s; nothing below 180 Hz feeds it)."))
    R.append(rec("air", "air_db", P["air_db"], f"+{P['air_db']} dB high shelf at 10 kHz."))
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
                     f"Turn it down {-dd} dB as it starts.") + check,
                     dict(applause=[s, e], applause_peak=a.get("end_applause_peak_db"),
                          music_p99=a.get("music_level_p99")), timing))
        R.append(rec("fade_out", "fade_out", fade_out, f"Fade the applause over {P['applause_fade_s']:.0f} s and let "
                     "the reverb ring out. Or fade before it if you'd rather not keep it." + check, level=timing))
    elif dur - end > 0.5:
        fade_out = [round(end, 2), round(min(dur, end + 2.0), 2)]
        R.append(rec("fade_out", "fade_out", fade_out,
                     f"Music rings out by {ts(end)}; fade before any clicks after it." + check, level=timing))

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
        "target_lufs": P["target_lufs"], "ceiling_db": P["ceiling_db"],
        "duck": duck, "fade_out": fade_out, "repairs": [],
    }
    return R, cfg
