#!/usr/bin/env python3
# Hallnotes - mastering live acoustic recordings
# Copyright (C) 2026 Scott Allen Stewart
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build short before/after showcase clips for the README.

    python tools/make_showcase.py showcase.json

showcase.json:
{
  "out_dir": "docs/samples",
  "clips": [
    {"config": "private/configs/lament.hallnotes.json", "slug": "sneeze",
     "at": 32.5, "length": 5, "title": "A sneeze in a quiet viola passage",
     "what": "Whole event clamped to the room at all frequencies (preset room_clamp)",
     "credit": "Composed by ..., performed by ..."}
  ]
}

For each clip: before = the RAW span, level-matched to the master; after = the same span of the full-piece
render (so loudness and limiting are real). Writes <slug>_before.mp3, <slug>_after.mp3 and SAMPLES.md with the
settings that were used. "at" is the RAW time of the clip's centre.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hallnotes import pipeline, measure  # noqa: E402

# Embedded in every clip's MP3 tags; the full terms are in docs/samples/LICENSE.md.
COPYRIGHT = ("(C) 2026 Scott Allen Stewart and performers. Licensed CC BY-NC-ND 4.0 "
             "(https://creativecommons.org/licenses/by-nc-nd/4.0/), not the GPL.")


def mp3(y, sr, path, fade=0.15):
    n = int(fade * sr)
    y = y.copy()
    y[:n] *= np.linspace(0, 1, n)[:, None]
    y[-n:] *= np.linspace(1, 0, n)[:, None]
    with tempfile.NamedTemporaryFile(suffix=".wav") as t:
        sf.write(t.name, y, sr, subtype="PCM_24")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", t.name, "-c:a", "libmp3lame", "-b:a", "192k",
                        "-metadata", f"copyright={COPYRIGHT}", str(path)], check=True)


def settings_line(c):
    c = pipeline.normalize(c)
    dn = "none" if c["denoise"] in (None, "off") else (c["denoise"] if isinstance(c["denoise"], str) else "custom")
    parts = [f"room reduction {dn}" + (f" + opening {c['opening']['over_db']} dB" if c["opening"] else ""),
             "no reverb" if c["reverb_wet_db"] is None else f"reverb {c['reverb_wet_db']} dB wet",
             f"air +{c['air_db']} dB" if c["air_db"] else None, f"width +{c['widen_db']} dB" if c["widen_db"] else None,
             f"{c['target_lufs']} LUFS / {c['ceiling_db']} dBTP"]
    return ", ".join(p for p in parts if p)


def main(spec_path):
    spec = json.loads(Path(spec_path).read_text())
    out = Path(spec.get("out_dir", "docs/samples"))
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    renders = {}
    for clip in spec["clips"]:
        cfg_path = clip["config"]
        cfg = json.loads(Path(cfg_path).read_text())
        if cfg_path not in renders:
            renders[cfg_path] = pipeline.render(cfg)
        y, sr, rep = renders[cfg_path]
        L = clip.get("length", 5)
        a = clip["at"] - L / 2
        b = a + L
        after = y[int((a - rep["offset"]) * sr):int((b - rep["offset"]) * sr)]
        x, _ = pipeline.load(cfg["src"])
        before = x[int(a * sr):int(b * sr)]
        Ia, _, _ = measure.lufs(after, sr)
        Ib, _, _ = measure.lufs(before, sr)
        before = np.clip(before * 10 ** ((Ia - Ib) / 20), -1, 1) if Ib > -70 else before
        slug = clip["slug"]
        mp3(before, sr, out / f"{slug}_before.mp3")
        mp3(after, sr, out / f"{slug}_after.mp3")
        rows.append((clip, settings_line(cfg)))
        print("wrote", slug)
    md = ["# Before / after", "",
          "Short excerpts from real concert recordings. *Before* is the raw recording, level-matched to the master; "
          "*after* is the same moment from the full-piece master.", ""]
    for clip, s in rows:
        md += [f"### {clip['title']}", "", clip.get("what", ""), "",
               f"- Before: [{clip['slug']}_before.mp3]({clip['slug']}_before.mp3)",
               f"- After: [{clip['slug']}_after.mp3]({clip['slug']}_after.mp3)",
               f"- Settings: {s}"]
        if clip.get("credit"):
            md += [f"- Credit: {clip['credit']}"]
        md += [""]
    md += ["---", "",
           "The audio clips are copyright the composer and performers and licensed under "
           "[CC BY-NC-ND 4.0](https://creativecommons.org/licenses/by-nc-nd/4.0/), not the GPL. "
           "See [LICENSE.md](LICENSE.md).", ""]
    (out / "SAMPLES.md").write_text("\n".join(md))
    print("wrote", out / "SAMPLES.md")


if __name__ == "__main__":
    main(sys.argv[1])
