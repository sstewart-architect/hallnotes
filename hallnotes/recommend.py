# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Rule-based recommendations: measurements in, suggested settings + reasons out. No AI.

In plain words: this is the advice an experienced engineer might give after looking at the measurements. "The room is very
quiet, so try no noise reduction." "This is almost mono, so add some width." Each piece of advice says what was
measured, so you can judge whether it is right for your recording.

Technically: each rule reads the dict from analysis.analyze() and the preferences, and returns recommendations (see rec).
Targets and thresholds that are a matter of taste come from the preferences (preferences.py), so the rules encode *how
to decide* and the preferences encode *taste*. The same input always gives the same advice.

How it fits together: recommend() runs the groups of rules below in the order the cards are shown, then _config() turns
the advice into the settings a new project starts with.
  _check_source      is this a real, undamaged live recording?
  _start             fade in, and where the music is
  _noise_sample      a moment with only the room
  _room_reduction    how much to turn the room down, and more for a quiet opening
  _width, _tone, _hall, _low_cut, _loudness    stereo, reverb, hall, air, dynamics, rumble and level
  _ending            the applause and the last fade
  _noises            how many possible noises there are to listen to

To add a rule: write a function that returns a list of rec(...), and add it to the list in recommend(). Cite the
measurement in the reason, and put any number that is a matter of taste in the preferences.

Known limits, for anyone looking for something to improve:
  - The rules know measurements, not music: they can't tell a solo viola from a quartet, or a soft piece from a quiet
    recording.
  - Only the first stretch of applause at the end is turned down and faded.
  - Some limits are fixed in the rules below, not in the preferences: 3 s before the music counts as a long
    start, 3 dB over the music as loud applause.

Times are seconds in the RAW recording.
"""
import math

from .dsp.master import DEFAULT_HALL, HALLS
from .preferences import DEFAULT_PREFS

# The piece's settings a sound preset sets (Settings > Sound preset)
PRESET_SETTINGS = ("denoise", "opening", "widen_db", "reverb_wet_db", "air_db", "ride", "target_lufs", "ceiling_db")


def ts(t):
    """A time in the recording as the app shows it: m:ss.xx."""
    m, s = divmod(max(0.0, float(t)), 60)
    return f"{int(m)}:{s:05.2f}"


def rec(rid, setting, value, reason, evidence=None, level="suggest"):
    """One recommendation, shown as a card.

    rid       a fixed name for the rule; the project remembers which ones are applied by it
    setting   the setting it changes (see pipeline.DEFAULTS), or None if it only informs
    value     what to set it to
    reason    the advice in words, with the measurement behind it
    evidence  the measurements as numbers
    level     'suggest' (apply-able, applied to new projects), 'option' (apply-able, not applied unless you
              choose it), 'warn' (check before mastering), 'info'
    """
    return dict(id=rid, setting=setting, value=value, reason=reason, evidence=evidence or {}, level=level)


def recommend(a, prefs=None):
    """All the advice for one recording. Returns (recommendations, suggested settings).

    a is the dict from analyze(); its "room_at_target_dbfs" is filled in here. prefs replaces DEFAULT_PREFS where given.

    The times are found by the analysis, which can be wrong, so advice that depends on them is only offered ('option')
    unless the preference auto_timing is on.
    """
    P = dict(DEFAULT_PREFS, **(prefs or {}))
    timing = "suggest" if P["auto_timing"] else "option"
    head = _head_cut(a, P)
    sample = _room_only_stretch(a, head)
    a["room_at_target_dbfs"] = _room_at_target(a, P)
    R = [*_check_source(a), *_start(a, P, head, timing), *_noise_sample(sample), *_room_reduction(a, P, sample),
         *_width(a, P), *_tone(P), *_hall(a, P), *_low_cut(a, P), *_loudness(a, P), *_ending(a, P, timing), *_noises(a)]
    return R, _config(a, P, R, sample)


def preset_settings(a, prefs, values):
    """The current piece's settings for a preference set: the rules run on this recording with the set's values."""
    _, cfg = recommend(dict(a), dict(prefs, **values))
    return {k: cfg[k] for k in PRESET_SETTINGS}


def _config(a, P, R, sample):
    """The settings a new project starts with, from the recommendations in R.

    In plain words: a new project already has the suggested sound, but covers the whole recording. Nothing is cut or faded
    because of a detected time until you have checked it.

    Technically: the keys are those of pipeline.DEFAULTS. Without auto_timing, music is the whole file and duck and
    fade_out are off. The cut at the start follows from music and pre_roll, so trim stays empty.
    """
    auto = bool(P["auto_timing"])
    value = lambda rid: next((r["value"] for r in R if r["id"] == rid), None)
    return {
        "trim": None, "pre_roll": P["head_room_s"],   # the head cut follows the music start
        "fade_in": value("fade_in"),
        "noise_region": sample,
        "denoise": value("denoise"),
        "opening": value("opening"),
        "music": [a["music_start"], a["music_end"]] if auto else [0.0, round(a["duration"], 2)],
        "widen_db": value("widen"),
        "reverb_wet_db": P["reverb_wet_db"], "reverb_hall": value("hall"), "air_db": P["air_db"], "compress": None,
        "low_cut_hz": value("low_cut"), "eq": [],   # the EQ starts flat; a low cut only if there is rumble
        "ride": dict(P["ride"]) if P["ride"] else None,
        "target_lufs": P["target_lufs"], "ceiling_db": P["ceiling_db"],
        "duck": value("duck") if auto else None, "fade_out": value("fade_out") if auto else None, "repairs": [],
    }


# ---------- is this really the live recording? ----------
def _check_source(a):
    """Warn about a file that may not be the original live recording, or is damaged.

    In plain words: mastering can't bring back what an MP3 threw away, and a computer rendering needs different treatment
    from a concert. Better to find out before you start.

    Technically:
      render_check  at least two of four signs of a sample-library render: over 0.5 s of exact digital silence, highs in
                    the gaps below -125 dB, a noise floor under one 16-bit step, and less than -120 dB below 40 Hz in
                    the gaps. One alone isn't enough, since a very quiet live room can show it
      decoded_mp3   the analysis found a sudden end to the highs (analysis._lowpass_hz)
      clipping      a warning if any of the listed clipped runs is in the music; only a note if all are within applause,
                    or up to 0.5 s after it
      channels      a warning for more than two channels: only the first two are used (pipeline.load)
      mono          a note for one channel: it is copied to both sides, and the master is stereo
    """
    R = []
    n = a.get("channels", 2)
    if n > 2:
        R.append(rec("channels", None, None,
                     f"{n} channels: Hallnotes uses only the first two, as left and right, and leaves channels 3 to {n} "
                     "out of the master. To include them, mix the recording to stereo first and open that file.",
                     dict(channels=n), "warn"))
    elif n == 1:
        R.append(rec("mono", None, None,
                     "Mono recording: the same sound goes to both sides, and the master is a stereo file. The hall "
                     "reverb differs between the sides, so it adds a little width; with no reverb both sides stay the same.",
                     dict(channels=n), "info"))
    render_signs = sum([a["digital_silence_s"] > 0.5, a["highs_in_gaps_db"] < -125, a["noise_floor_lsb16"] < 1.0,
                        a["sub40_in_gaps_db"] < -120])
    if render_signs >= 2:
        R.append(rec("render_check", None, None,
                     "Several signs of a MIDI / sample-library render, not a live recording: "
                     f"{a['digital_silence_s']} s of digital silence, highs in the gaps at {a['highs_in_gaps_db']} dB, "
                     f"noise in the quietest second {a['noise_floor_lsb16']} × 16-bit step. A very quiet live room can look the same; confirm "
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
    return R


# ---------- the start ----------
def _head_cut(a, P):
    """Where the master would start if the detected music is right, or None to keep the recording's own start.

    Only worth cutting if there is applause before the music, or more than 3 s of anything else. It leaves head_room_s of
    room sound before the first note.
    """
    if a["entrance_applause"] or a["music_start"] > 3.0:
        return round(max(0.0, a["music_start"] - P["head_room_s"]), 2)
    return None


def _start(a, P, head, timing):
    """Fade in, and the part of the recording that is music.

    In plain words: let the listener hear a moment of the hall before the first note, and fade it in so it doesn't start
    with a bump. If the music starts almost at once, the fade has to be shorter, to be over before the first note.

    Technically: the fade is head_room_s, or with no cut 80% of the time before the music, between 0.2 s and
    head_room_s. If the music starts sooner than 0.2 s the fade reaches into it.
    """
    onset, end = a["music_start"], a["music_end"]
    R = []
    if head is not None:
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
    return R


# ---------- the room ----------
def _room_only_stretch(a, head):
    """A moment just before the music with only the room in it, [start, end], or None if there is none.

    In plain words: the best example of the hall's own noise is the hush right before the first note.

    Technically: up to about 1.5 s, ending 0.05 s before the music. It starts no earlier than the cut, and at least 0.3 s
    after the entrance applause. None if less than 0.6 s is left.
    """
    onset = a["music_start"]
    app_end = max([b for _, b in a["entrance_applause"]], default=0.0)
    start = max(head if head is not None else 0.0, app_end + 0.3)
    if onset - start < 0.6:
        return None
    return [round(max(start, onset - 1.6), 2), round(onset - 0.05, 2)]


def _noise_sample(sample):
    """Use the moment before the music, if there is one, to learn what the room sounds like."""
    if sample:
        return [rec("noise_region", "noise_region", sample,
                    f"Room-only stretch {ts(sample[0])} – {ts(sample[1])} before the first note: use it as the noise sample.")]
    return [rec("noise_region", "noise_region", None,
                "No clean room-only stretch before the music: estimate the room from the quietest moments.",
                level="info")]


def _room_at_target(a, P):
    """How loud the room will be in the finished master, in dBFS.

    In plain words: making a quiet recording louder makes its room louder too, so what matters is the room after that.

    Technically: the room level plus the gain from the music's loudness (the whole file's, if that is missing) to
    target_lufs. Room reduction and the limiter aren't counted.
    """
    return round(a["room_dbfs"] + (P["target_lufs"] - a.get("lufs_music", a["lufs_file"])), 1)


def _room_reduction(a, P, sample):
    """How much to turn the room down between and under the notes.

    In plain words: any noise reduction takes a little of the sound with it, so a room that is quiet anyway is better left
    alone. A quiet opening gets extra help, because that is where the room is easiest to hear.

    Technically: none if the room at master level is below quiet_room_at_target_db; otherwise denoise_default from the
    preferences. With reduction on and music starting within the first minute, "opening" adds a deeper pass from the room
    sample (or the quietest second) until 10 s after the music start, and blends it out over the next 2 s. over_db
    raises the noise level it works from.
    """
    onset, room_t = a["music_start"], a["room_at_target_dbfs"]
    R = []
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
            o = dict(region=sample or a["quietest_second"], over_db=P["opening_over_db"], end=round(onset + 10, 1))
            R.append(rec("opening", "opening", o,
                         "Extra reduction for the quiet opening, from the opening's own room sound, blended out "
                         f"by {ts(o['end'] + 2)}. If the quiet opening goes on longer, move Opening reduction ends at "
                         "(Settings) past it. If soft high notes in it sound dulled, lower the opening's extra reduction "
                         "to 1.5 dB."))
    return R


# ---------- stereo, tone and level ----------
def _width(a, P):
    """Widen a recording that is nearly mono.

    In plain words: if both speakers play almost the same thing, the music sounds as if it came from one point. Adding a
    little of the difference between them opens it up. A recording that is already wide is left alone.

    Technically: widen_db of extra side signal (left minus right) above 150 Hz, if the correlation of left and right
    is above widen_corr_above.
    """
    R = []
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
    return R


def _low_cut(a, P):
    """Whether to cut the rumble below the music.

    In plain words: a low cut (the EQ tab) takes away what is below the lowest notes: ventilation, traffic, the stage.
    It is suggested when there is a lot of it during the music.

    Technically: a's sub40_in_music_db is the 10-40 Hz share of the music's power. Above low_cut_suggest_db it suggests
    40 Hz, the lowest choice, which takes 2.8 dB off a double bass's low E. A recording analysed before this
    measurement existed gets no suggestion.
    """
    sub, thr = a.get("sub40_in_music_db"), P["low_cut_suggest_db"]
    ev = dict(sub40_in_music_db=sub, threshold_db=thr)
    if sub is not None and sub > thr:
        return [rec("low_cut", "low_cut_hz", 40, f"Rumble: the sound below 40 Hz is {sub:g} dB against the music's total, "
                    f"above your limit of {thr:g} dB. A 40 Hz low cut takes it away and keeps the notes above it.", ev)]
    why = f"the sound below 40 Hz is {sub:g} dB against the music's total, within your limit of {thr:g} dB" if sub is not None else "not measured"
    return [rec("low_cut", "low_cut_hz", None, f"No low cut: little rumble below the music ({why}).", ev, "info")]


def _hall(a, P):
    """Which hall to add: the one whose decay is nearest the recording's own room, always with how sure that is.

    In plain words: added reverb blends best when it dies away at about the rate of the hall the music was played in, so
    it sounds like more of the same room rather than a second room around the first. The recording's own decay is
    measured (analysis.room_decay); when there are few clean moments to measure, the advice says it is less sure, and
    with almost none it suggests Concert hall and says why.

    Technically: the hall in dsp/master.HALLS whose rt60 is nearest the measured rt60_s on a log scale. Sure when at
    least room_falls_sure falls were found and every band with 20 or more falls has a median within room_band_spread
    (a fraction) of the overall one, of at least two such bands; less sure from room_falls_least falls; below that, not
    measured. The card is shown even with no reverb, as the hall to use if you add some.
    """
    d = a.get("room_decay") or {}
    rt, n = d.get("rt60_s"), d.get("falls") or 0
    label = lambda h: f"{HALLS[h]['label']} ({HALLS[h]['rt60']:g} s)"
    if rt is None or n < P["room_falls_least"]:
        why = f"only {n} moments where a note dies away cleanly" if n else "no moment where a note dies away cleanly"
        return [rec("hall", "reverb_hall", DEFAULT_HALL,
                    f"{label(DEFAULT_HALL)}: the recording's own hall couldn't be measured ({why}; close microphones "
                    f"and music without rests give few). Choose another by ear if it doesn't suit the room.", d)]
    hall = min(HALLS, key=lambda h: abs(math.log(HALLS[h]["rt60"] / rt)))
    meds = [m for k, m in (d.get("bands") or {}).values() if k >= 20 and m]
    overall = rt
    agree = len(meds) >= 2 and all(abs(m / overall - 1) <= P["room_band_spread"] for m in meds)
    sure = n >= P["room_falls_sure"] and agree
    how = (f"measured from {n} moments where a note dies away" + ("" if sure else
           (", fewer than usual" if n < P["room_falls_sure"] else ", but the low and high pitches disagree")))
    conf = "Fairly sure" if sure else "Less sure"
    long = (" Long halls (over about 2.5 s) are hard to measure and tend to read short, so trust your ears here."
            if rt > 2.5 else "")
    return [rec("hall", "reverb_hall", hall,
                f"{label(hall)}: the recording's own hall dies away in about {rt:.1f} s ({how}). {conf}: a hall that "
                f"decays at the same rate sounds like more of the same room.{long}", d)]


def _tone(P):
    """The hall, the air and the dynamics. These come straight from the preferences: no measurement changes them.

    In plain words: a hall around the sound, a touch of brightness, and gentle control of the loudest passages. There is
    no ordinary compression, because it would bring the room noise up in the quiet ones.

    Technically: reverb_wet_db is the level of the synthetic hall against the dry sound; air_db is a high shelf at 10 kHz;
    ride is slow, downward only and before the loudness gain, so it only ever turns loud passages down.
    """
    R = []
    if P["reverb_wet_db"] is None:
        R.append(rec("reverb", "reverb_wet_db", None, "No synthetic hall: your preferences add no reverb.", level="info"))
    else:
        R.append(rec("reverb", "reverb_wet_db", P["reverb_wet_db"],
                     f"Synthetic hall at {P['reverb_wet_db']:g} dB wet (nothing below 180 Hz feeds it)."))
    if P["air_db"]:
        R.append(rec("air", "air_db", P["air_db"], f"+{P['air_db']:g} dB high shelf at 10 kHz."))
    else:
        R.append(rec("air", "air_db", 0, "No air shelf: your preferences add none.", level="info"))
    if P["ride"]:
        R.append(rec("ride", "ride", dict(P["ride"]),
                     f"Downward-only ride (threshold {P['ride']['thr_db']:g} dB RMS, ratio {P['ride']['ratio']:g}): the "
                     "loudest passages come down slowly before the loudness gain, so the limiter works less and quiet "
                     "parts keep their level."))
    R.append(rec("compress", "compress", None,
                 "Compression isn't suggested: it lifts the room noise in quiet passages. It's under Settings > Dynamics "
                 "if you want it; Downward ride, in the sound profile, lowers only the loud passages instead.", level="info"))
    return R


def _loudness(a, P):
    """Bring the music to the target loudness, with a ceiling for the peaks.

    In plain words: makes the piece as loud as your others, without its loudest instants distorting.

    Technically: integrated loudness (EBU R128) of the music only, brought to target_lufs; then a limiter keeps the true
    peak at ceiling_db. LRA is the loudness range: how far the loud and soft passages are apart.
    """
    return [rec("loudness", "target_lufs", P["target_lufs"],
                f"The detected music measures {a.get('lufs_music')} LUFS (LRA {a.get('lra_music')} LU), the whole file "
                f"{a.get('lufs_file')} LUFS. The master is brought to {P['target_lufs']} LUFS, measured over the Music "
                f"span in Settings, with a {P['ceiling_db']} dBTP true-peak limiter. Until you apply the detected music "
                "span or set your own, that span is the whole file, applause included.",
                dict(lufs_music=a.get("lufs_music"), lufs_file=a.get("lufs_file"), peak_dbfs=a["peak_dbfs"]))]


# ---------- the ending ----------
def _ending(a, P, timing):
    """Turn the applause down and fade it out, or fade the room after the last note.

    In plain words: applause right after a quiet ending can be a shock, so it is turned down as it starts and fades away.
    If there is no applause, the recording fades soon after the last note has died away.

    Technically: the level drops over duck_ramp_s, so that it is already down when the applause starts. It drops by
    duck_db_loud_applause if the applause is clipped or peaks more than 3 dB over the music's loudest moments (its 99th
    percentile), otherwise by duck_db_ensemble. The fade starts 0.25 s later and lasts applause_fade_s. Without applause
    the fade is 2 s from the end of the music, if there is over 0.5 s after it.
    """
    end, dur = a["music_end"], a["duration"]
    R = []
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
    return R


# ---------- noises ----------
def _noises(a):
    """How many possible noises there are to listen to. It never suggests a repair by itself: that needs your ears."""
    nc, more = a["noise_candidates"], len(a.get("more_candidates", []))
    if not nc:
        return []
    acc = sum(h["at_loud_peak"] for h in nc)
    also = f" {more} less likely ones are under Show more in the Noises tab." if more else ""
    return [rec("noises", None, None,
                f"{len(nc)} noise candidates to audition ({acc} coincide with loud peaks: likely accents). "
                f"Listen before repairing: extended techniques and pizzicato trip detectors.{also}", level="info")]
