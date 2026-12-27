# Hallnotes - mastering live acoustic recordings
# SPDX-License-Identifier: GPL-3.0-or-later
"""Master recordings from one concert with a common sound, one recording at a time.

What it does: `hallnotes batch settings.json a-RAW.wav b-RAW.wav` takes the sound of one finished piece (its
loudness, reverb, air, width, room reduction, EQ and low cut) and masters each listed recording with it, so pieces
from the same hall and the same evening sound like one concert.

How the parts fit:
- `read_sound` takes only those sound settings from a project file or a settings JSON.
- `settings_for` analyses one recording as a new project would (finding where its music starts and ends, and a
  quiet moment to learn its room from), then lays the shared sound on top.
- `run_batch` goes through the recordings one at a time, skips any that already have work saved, renders the rest
  and prints a JSON summary of each.

What is never shared: times, noise samples, repairs, titles, file names and output folders. They belong to one
recording, so each recording gets its own.

Known limits:
- The times come from the analysis, not from a person, and it can get the music's start or end wrong. Listen to
  each export before using it.
- No repairs are made. Coughs and clicks stay until someone repairs them in the app.
- A recording with a saved project or earlier exports is skipped rather than overwritten, including one left half
  done by a batch that failed.
"""
import json
from pathlib import Path

from . import pipeline, project
from .analysis import analyze
from .preferences import load_prefs, user_prefs_path
from .recommend import recommend

# The settings that make up "the sound" of a concert, shared by every recording in a batch. The opening reduction is
# handled separately in read_sound, because only its strength is shared, not its times.
SOUND_KEYS = (
    "target_lufs", "ceiling_db", "reverb_wet_db", "reverb_hall", "reverb_rt60", "air_db",
    "widen_db", "denoise", "ride", "compress", "low_cut_hz", "eq",
)


def read_sound(path):
    """Read the shared sound settings from a project file or a settings JSON, leaving out everything else.

    Projects saved by 0.6.6 kept their EQ as three tone values; they are turned into the current list of bands the
    same way `render` does. Of the opening reduction only its strength (over_db) is kept, or None if it was off.
    """
    cfg = json.loads(Path(path).read_text())
    if cfg.get("format") == project.FORMAT:
        cfg = cfg["settings"]
    sound = {k: cfg[k] for k in SOUND_KEYS if k in cfg}
    # Read older three-band EQ in the same way as render.
    if any(k in cfg for k in ("tone_low_db", "tone_mid_db", "tone_high_db")):
        sound["eq"] = pipeline.normalize({k: cfg[k] for k in (
            "tone_low_db", "tone_mid_db", "tone_high_db", "eq") if k in cfg})["eq"]
    if "opening" in cfg:
        sound["opening"] = None if cfg["opening"] is None else {
            "over_db": cfg["opening"].get("over_db", 3)}
    return sound


def settings_for(src, sound, prefs):
    """Analyse one recording and return its settings: its own times with the shared sound on top.

    It runs the same recommendations a new project gets with automatic timing on, so the music's start and end, the
    fades and the room sample are found for this recording. The template's loudness target and room reduction choice
    go into those recommendations; then every shared setting replaces the recommended one. The opening reduction, if
    shared, uses this recording's own room sample and lasts until ten seconds after its music starts, as a new
    project's recommendation would.
    """
    a = analyze(str(src))
    P = dict(prefs, auto_timing=True)
    if "target_lufs" in sound:
        P["target_lufs"] = sound["target_lufs"]
    if "denoise" in sound:
        d = sound["denoise"]
        P["denoise_default"] = None if d in (None, False, "off") else (
            d if isinstance(d, str) else "stronger")
    _, cfg = recommend(a, P)
    cfg.update({k: v for k, v in sound.items() if k != "opening"})
    if "opening" in sound:
        if sound["opening"] is None:
            cfg["opening"] = None
        elif cfg["denoise"] not in (None, False, "off"):
            # Use the native opening recommendation's sample and ten-second
            # music lead-in, even when the template explicitly enables it.
            cfg["opening"] = dict(region=cfg["noise_region"] or a["quietest_second"],
                                  end=round(a["music_start"] + 10, 1),
                                  over_db=sound["opening"]["over_db"])
    cfg["src"] = str(src)
    return cfg


def run_batch(config, recordings, formats, prefs_path=None):
    """Master each recording that has no saved work, print a JSON summary, and return the exit status.

    Each recording is checked before it is analysed and again just before it is rendered, so a project saved or a
    folder made in the meantime is never overwritten. An error on one recording is reported and the batch moves on
    to the next. Returns 1 if any recording failed, otherwise 0.
    """
    sound = read_sound(config)
    prefs = load_prefs(prefs_path or user_prefs_path())
    rows = []
    seen = set()
    for filename in recordings:
        src = Path(filename).resolve()
        row = {"recording": str(src)}
        rows.append(row)
        try:
            if not src.is_file():
                raise ValueError("recording not found")
            if src in seen:
                row["status"] = "skipped (duplicate recording)"
                continue
            seen.add(src)
            if project.folder(src).is_symlink():
                row["status"] = "skipped (has a project or exports)"
                continue
            if project.load(src) is not None:
                row["status"] = "skipped (has a project)"
                continue
            out, _ = pipeline.output_paths({"src": str(src)})
            # Respect previous exports (including a partial batch) and do not
            # follow an existing project-folder link to a different location.
            if out.parent.exists() or out.parent.is_symlink():
                row["status"] = "skipped (has a project or exports)"
                continue
            cfg = settings_for(src, sound, prefs)
            # Reserve this new work folder after analysis, before writing a
            # master. Another completed batch must not be overwritten.
            if project.load(src) is not None:
                row["status"] = "skipped (has a project)"
                continue
            out, _ = pipeline.output_paths(cfg)
            try:
                out.parent.mkdir(parents=True, exist_ok=False)
            except FileExistsError:
                row["status"] = "skipped (has a project or exports)"
                continue
            cfg["out_dir"] = str(out)
            rep = pipeline.master_and_export(cfg, formats)
            row.update(status="exported", lufs=rep["lufs"], true_peak=rep["true_peak"],
                       files=rep["files"], checks=rep["checks"],
                       music=cfg["music"], noise_region=cfg["noise_region"])
        except (OSError, ValueError, RuntimeError) as exc:
            row.update(status="error", error=str(exc))
    print(json.dumps({"note": "Template timing, noise samples, repairs and output paths are ignored; "
                              "listen to the exports and check the detected times.",
                      "recordings": rows}, indent=2, default=float))
    return int(any(row["status"] == "error" for row in rows))
