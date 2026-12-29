# Hallnotes: notes for Claude Code

Local web app (FastAPI + plain JS, no build step) for cleaning up and mastering live acoustic recordings.
GPL-3.0-or-later. Owner: Scott Allen Stewart (composer/violist, also does DevOps).

## Layout
- `hallnotes/dsp/` DSP. `repair.py` (decough, harmonic_clamp, band_limit, repair PRESETS), `denoise.py` (band
  expander + PRESETS), `master.py` (hall IR, reverb, fades, compress, ride, air, widen, limiter, trim_tail).
  These came from proven mastering scripts: change behaviour deliberately and keep outputs bit-comparable
  when refactoring (see "Null test").
- `hallnotes/pipeline.py` cached stages: repair -> clean (room reduction + opening) -> finish. Config = JSON dict,
  ALL times are RAW-file seconds (the old master_piece.py used the trimmed timeline for fades/duck/music).
- `hallnotes/analysis.py` measurements + structure + noise candidates; `hallnotes/suggest.py` the repair preset suggested
  for each (it also measures repairs for `tools/repair_eval.py`); `hallnotes/similar.py` Find more like this. `hallnotes/recommend.py` rules -> suggestions;
  `hallnotes/preferences.py` the targets and limits they use, sound profiles, and their files.
- `hallnotes/update.py` which suggestions are new or changed since a project was saved (the project's "suggestions"
  record) and `hallnotes update`; app.js `newSuggestions` follows the same rules: keep them in step.
- `hallnotes/limits.py` the bounds every render's settings must keep to (server._full_cfg checks them): wide, against
  abuse, not taste. `server.Guard` refuses other websites' requests and oversized ones; paths from the page or a project
  file go through `server._safe` / `project.inside`. `tests/test_security.py` covers what is refused.
- `hallnotes/server.py` API; `hallnotes/web/static/` UI (index.html, style.css, and plain scripts sharing one
  scope: wave-view.js, wave-draw.js (LAYERS), wave-mouse.js, spec-lane.js (the spectrogram lane, drawn by
  spectrum.py), playback.js, eq.js (the EQ tab: its filters must match
  dsp/master.eq; eq-worklet.js runs them in the audio thread), meters.js (the meters under the player; meter-worklet.js measures in the audio thread), undo.js (undo and redo, fed by markDirty), then app.js, which starts the page).
- `hallnotes/web/static/guide.html` the in-app guide (Help button, Mac Help menu), written for people new to mastering:
  keep its button names in step with the UI. Its pictures come from `tools/make_guide_shots.py` (synthetic recording,
  needs playwright and Chrome); retake them when the interface changes. The steps strip is `STEPS` in app.js; what the
  interface remembers for every recording (steps hidden) is `interface.json` next to the preferences, because the Mac
  app's port changes at each launch and browser storage would be lost.
- `hallnotes/project.py` per-recording `hallnotes/` folder: `<stem>.hallnotes-project.json` + `<stem>/variants|exports/`.
  Exports default there (pipeline.output_paths), so nothing next to the RAW, including approved masters, is written.
- `hallnotes/desktop.py` + `packaging/` the Mac app: server on a thread + pywebview window; `packaging/build_mac.sh`
  bundles a self-contained ffmpeg with PyInstaller (build output in ~/Library/Caches/hallnotes-build, outside
  iCloud); `packaging/build_ffmpeg.sh` builds that ffmpeg (LGPL, only the parts we use); `--dmg` makes the DMG.
  `.github/workflows/release.yml` builds Intel + Apple Silicon DMGs on each `v*` tag (and on `ci/**` branches, as
  artifacts), signs them with the Developer ID and notarizes them (repository secrets), runs `Hallnotes --self-test`
  on the signed app and attaches them to the release. `tests.yml` runs pytest on Linux and Windows on pull requests and pushes to main. Run ffmpeg only through `measure.ffmpeg()`, which finds the bundled copy; `tools/ffmpeg_check.py`
  checks a new ffmpeg against the reference loudness numbers.
- `hallnotes/cli.py` `hallnotes serve | analyze | render` (render takes a project file or a settings JSON).
- `hallnotes/demo.py` + `packaging/demo/` the demo (`hallnotes serve --demo`, a container published per release by
  `.github/workflows/demo-image.yml`): its recordings ($HALLNOTES_DEMO_URL), a folder per visitor (cookie), saving for everyone refused, MP3
  export only. `.dockerignore` lets only the package in: never `private/`.
- `tests/` pytest on a synthetic recording (`hallnotes/synthetic.py`, also the demo's default); no real audio in the repo. `test_interface.py` drives
  the interface in Chrome with Playwright: skipped without them, except on GitHub (`CI` set), where it must run.
- `tools/noise_eval.py` (also after touching `NOISE_SNIFF`) scores the noise detector against known noises (the repairs in private configs plus
  `private/noise_truth.json`). Run it after touching `analysis.noise_candidates` / `NOISE_SCORE` / `NOISE_EDGE`.
- `tools/repair_eval.py` scores each repair preset against the approved hand-made repairs (residual left above the
  surroundings, music cut). Run it after touching `PRESETS`, `AGGRESSIVE` or `decough`; change a preset only if no
  case of its kind gets worse. It measures levels, not artifacts, so listen too.
- `tools/room_eval.py` checks `analysis.room_decay` and the synthetic halls against eight rooms measured in open
  datasets (CC BY impulse responses on Zenodo, Aalto's anechoic orchestra), downloaded once into a cache. Run it after
  touching `room_decay` or `ROOM_DECAY`; unlike the other evaluations it needs no private recordings.
- `tools/sniff_eval.py` mixes open sniff recordings (VocalSound, CC BY-SA, 100 files downloaded once into a cache)
  through a hall into the synthetic recording, or recordings you name, and scores the sniff label and the repairs
  against the clean sound. Run it after touching `NOISE_SNIFF` or the sniff preset; it needs no private recordings.
- `tools/make_icon.py` draws the app icon (packaging/hallnotes.icns): the tab icon's bronze Georgia "H".
- `tools/make_showcase.py` builds 5 s before/after MP3 pairs + docs/samples/SAMPLES.md from a project JSON.
- `private/` is gitignored: Scott's real piece configs (`private/configs/*.hallnotes.json`), his mastering playbook
  (`private/MASTERING_PLAYBOOK.md`, the source of the rules and presets), and the original scripts. Read them for
  context; never copy personal paths or piece data into tracked files.

## Run
```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -e ".[fast,dev]"
brew install ffmpeg   # loudness is measured with ffmpeg ebur128
pytest -q
hallnotes serve --root ~/Documents/recordings/my_compositions --prefs private/preferences.json
```

## Conventions
- Before starting a change, ask the questions whose answers would change what you build: who it's for, how it
  should behave in edge cases, what it should be called, what existing work it touches. Ask them together, up front,
  with a recommended answer for each. Don't ask about things you can find out from the code or decide by convention.
- Measure loudness only through `measure.lufs` (temp file per call, safe in parallel).
- Max 2 concurrent full renders (memory). The server enforces it with a semaphore.
- Recommendations must cite the measurement behind them; targets/thresholds belong in prefs, not in rule code.
- Keep the UI dependency-free (no CDN, no bundler) so it works offline.
- Comments are for two readers: musicians new to code, and audio engineers or mathematicians who want to improve it.
  `dsp/repair.py` is the model.
  - A file opens with what it does, how its parts fit together, and, for the audio code, its known limits.
  - A step with audio or maths in it is explained twice: "In plain words:" (no jargon; what it does for the sound and
    why), then "Technically:" (the method, formulas, units, thresholds, and what is returned).
  - Other functions get a sentence or two on what they do and why, in plain words. Skip what the code already says.
  - Give a reason only if it is known (measured, in the playbook, or from Scott); otherwise say what the code does.
    Check numbers against the code, and update the comment in the same change as the code.

## First tasks (suggested order)
1. **Null test against approved masters.** Render each `private/configs/*.hallnotes.json` and compare with the
   approved `_master_24bit_` file next to its RAW (align, subtract, report residual dB). Expect rounding-level
   differences. Investigate anything larger before changing DSP.
2. Calibrate analysis on the real recordings: does `music_start`, applause detection and the noise-candidate list
   match what the playbook's piece log says? Tune thresholds in analysis.py, add regression tests with the numbers.
3. Generate the showcase clips (tools/make_showcase.py) for the README.
4. Then the ROADMAP.
