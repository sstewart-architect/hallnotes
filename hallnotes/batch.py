# Hallnotes - mastering live acoustic recordings
# SPDX-License-Identifier: GPL-3.0-or-later
"""Master recordings from one concert with a common sound, one recording at a time.

The analysis still finds the times and room sample for each recording. Repairs,
titles, output names and destinations are never borrowed from the template.
Detected times are estimates; listen to the exports before using them.
"""
import json
from pathlib import Path

from . import pipeline, project
from .analysis import analyze
from .preferences import load_prefs, user_prefs_path
from .recommend import recommend

SOUND_KEYS = (
    "target_lufs", "ceiling_db", "reverb_wet_db", "reverb_rt60", "air_db",
    "widen_db", "denoise", "ride", "compress", "low_cut_hz", "eq",
)


def read_sound(path):
    """Extract just the shared settings from either kind of render input."""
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
    """Apply the detected times, just as a new project with automatic timing on.

    Opening reduction can share its strength, but not the sample or end time.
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
    """Render only recordings without saved work. Report each result, including skips and errors."""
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
