# Roadmap

Want to help with something here? See [CONTRIBUTING.md](CONTRIBUTING.md). Items with an issue link have the details
there; comment on the issue to say you're working on it.

## Direction

Hallnotes is not a DAW and isn't meant to become one: no multitrack editing, plugin hosting or mixing. It does one job,
taking a live acoustic concert recording to a finished master, and fits beside the DAW an engineer already uses.

What sets it apart:
- **From one recording to a finished master in a few guided steps,** with suggestions that cite the measurements behind
  them, for musicians new to mastering.
- **Reproducible:** a settings file renders the same master every time, to the last bit (`tools/null_test.py` checks
  this against approved masters).
- **Tuned for live acoustic recordings:** finding the music and the applause, listing likely noises, repairs that fill
  from the room around them, and room reduction that doesn't sound underwater on strings.

Where it is heading:
1. **Working beside a DAW:** export the repaired and cleaned sound, before reverb and loudness, to finish elsewhere
   (done, with a 32-bit float master); read markers or a cue list from a DAW for the start, the end and the noises.
2. **Batch:** one settings file for every recording from the same concert (done, from the command line, by
   [@sunxiuguo](https://github.com/sunxiuguo): [#37](https://github.com/sstewart-architect/hallnotes/issues/37)).
3. **Measurements you can trust:** meters while listening, and every exported file measured and checked against the
   ceiling (begun in 0.6.4).

## 0.8 (this version)
- [x] A more natural synthetic hall, checked against eight measured rooms; four halls to choose from (Small hall,
      Concert hall, Large hall, Church); the hall nearest the recording's own room suggested, with how sure it is
      ([#101](https://github.com/sstewart-architect/hallnotes/issues/101))
- [x] 0.8.1: Compare halls ([#104](https://github.com/sstewart-architect/hallnotes/issues/104)); the hall named in a
      variant's description ([#105](https://github.com/sstewart-architect/hallnotes/issues/105)); loudness and
      true-peak meters while playing ([#106](https://github.com/sstewart-architect/hallnotes/issues/106)); Windows setup
      steps by [@Yashzz26](https://github.com/Yashzz26) ([#15](https://github.com/sstewart-architect/hallnotes/issues/15))
- [x] 0.8.2: security hardening from a review of the whole code: paths, settings limits, other websites, request
      size, the demo's limits, the cache, pinned CI actions
- [x] 0.8.3: Use the new suggestions and `hallnotes update` for older projects; steadier playback after switching
      variants; sniffs and breaths labelled; Compare halls variants named by hall; the guide's header stays in view
- [x] 0.8.4: a Sniff or breath repair preset and Repair as sniff, a retuned sniff label and `tools/sniff_eval.py`;
      Start fresh can keep repairs; a repair keeps its Range when its preset changes
- [x] 0.8.5: playback follows a change of speakers or earphones (AirPods), with a No sound? Reconnect button
- [x] 0.8.6: the live EQ runs in the audio thread, so moving a fader while playing no longer raises the pitch
- [x] 0.8.7: a suggested repair preset for each noise, Find more like this, noise triangles that play on press, and no leftover sound after a jump in the Mac app

## 0.7
- [x] An EQ tab for each piece, separate from sound profiles: low cut, five faders with adjustable frequencies, a
      response curve with the music's spectrum behind it, Reset to flat, and live, level-matched listening with Bypass
- [x] 0.7.1: a demo container, the whole app on a few chosen recordings with a fresh project per visitor
      ([#77](https://github.com/sstewart-architect/hallnotes/issues/77))
- [x] 0.7.2: noises in the list cover their soft start and end; Repair again here; Set range to the noise and a
      narrow second pass; the repair spectrogram on a musical scale; batch mastering from the command line by
      [@sunxiuguo](https://github.com/sunxiuguo) ([#37](https://github.com/sstewart-architect/hallnotes/issues/37))
- [x] 0.7.3: repairs numbered on their cards and the waveform; Range only to hear a repair's range; the demo's
      keep time as a setting
- [x] 0.7.4: a spectrogram lane under the waveform ([#8](https://github.com/sstewart-architect/hallnotes/issues/8));
      repair a box drawn on it ([#65](https://github.com/sstewart-architect/hallnotes/issues/65)); a Stereo waveform;
      a new repair shown at once; short selections can be heard
- [x] 0.7.5: undo and redo ([#35](https://github.com/sstewart-architect/hallnotes/issues/35))

## 0.6
- [x] Drag the edges of repairs and of the noise sample on the waveform
- [x] Choose which profiles Compare profiles renders, remembered per project
- [x] Install with pipx from GitHub, and a clear message when ffmpeg is missing
- [x] Tests on Linux, Windows and Python 3.10, and browser tests of the interface
- [x] The audio, analysis, recommendation and waveform code split up and explained for contributors
- [x] 0.6.1: room reduction gives valid audio at 176.4 and 192 kHz, and with digital silence in the recording
- [x] 0.6.2: repairs work at the very start and end of a recording, and a repair with no sound beside it says so
- [x] 0.6.3: the five steps say what Hallnotes has already done at each one
- [x] 0.6.4: clearer settings and labels, the CD WAV and MP3 kept under the ceiling, every export measured
- [x] 0.6.5: what a long render is doing ([#6](https://github.com/sstewart-architect/hallnotes/issues/6)), hear what was removed ([#36](https://github.com/sstewart-architect/hallnotes/issues/36)), a cleaned WAV for
      a DAW ([#57](https://github.com/sstewart-architect/hallnotes/issues/57)) and a 32-bit float master ([#56](https://github.com/sstewart-architect/hallnotes/issues/56)), the version in Help ([#48](https://github.com/sstewart-architect/hallnotes/issues/48), by a contributor)
- [x] 0.6.6: show more noise candidates ([#61](https://github.com/sstewart-architect/hallnotes/issues/61)), adjust a repair ([#62](https://github.com/sstewart-architect/hallnotes/issues/62)),
      save your own repair presets and propose one ([#63](https://github.com/sstewart-architect/hallnotes/issues/63)), a simple tone EQ with a low cut ([#58](https://github.com/sstewart-architect/hallnotes/issues/58)),
      and a changelog ([#50](https://github.com/sstewart-architect/hallnotes/issues/50), by a contributor)

## 0.5
- [x] For people new to mastering: the five steps at the top, a first screen that says how to start, a guide in the
      app (Help), and a colour key with only what's on the waveform
- [x] The whole original is ready to play when a recording opens, and has its own row under Variants
- [x] Detected times can be played from their cards

## 0.4
- [x] Sound profiles per piece: My defaults, built-in presets, your own profiles and Custom, with Compare profiles
- [x] Preferences edited in the app
- [x] An app icon: the tab icon's bronze Georgia H on the app's dark tile (tools/make_icon.py)

## 0.3
- [x] Mac app: `Hallnotes.app` with Python, the libraries and ffmpeg inside, in its own window
      (`packaging/build_mac.sh`, `python -m hallnotes.desktop`)
- [x] Recommendation cards follow Settings (applied / your value / not applied)
- [x] Showcase clips: 5 s before/after pairs from real concerts (docs/samples, tools/make_showcase.py)
- [x] Opening a project goes straight in (no "already has a project" notice)

## 0.2
- [x] Null test: the approved masters are reproduced from their settings files to 1 LSB (tools/null_test.py)
- [x] Detectors calibrated on five real recordings: music found by tonality (a quiet opening counts),
      applause by clapping texture, noise candidates scored and ranked (top 15), exact frame timing
- [x] Evaluation tools: tools/noise_eval.py (detector vs known noises), tools/repair_eval.py (presets vs
      approved hand-made repairs)
- [x] Projects: a `hallnotes` folder next to each recording, autosave, overwrite protection, history,
      Start fresh, separate projects for recordings that differ only in extension
- [x] Waveform: zoomed detail for the visible range, the time under the mouse, music start/end and applause
      duck set at the playhead, seek follows the player, false-positive marks, repaired noises shown
- [x] Repairs: Before / After playback without rendering, an aggressive option, cough preset that follows
      the tail, two-resolution click preset
- [x] Settings in minutes:seconds with info buttons; the music span sets the head cut; one-time applause duck
- [x] Recommendations grouped (check first, suggested, detected times, notes); new projects cover the whole file
- [x] Export: choose which files to write
- [x] Start fresh deletes preview variants

## 0.1
- [x] Engine: cached pipeline (repairs, room reduction + quiet-opening pass, reverb, air, width, ride, loudness, limiter)
- [x] Analysis: loudness, peaks, correlation, clipping, room level, noise floor, render / decoded-MP3 checks,
      structure (music, entrance/end applause), noise candidates
- [x] Rule-based recommendations with evidence and editable preferences
- [x] Web app: waveform with overlays, selection, A/B variants with a level-matched original, settings,
      repairs with measurement checks and spectrograms, noise candidate audition, export
- [x] CLI: serve / analyze / render

## Next
- [ ] Calibrate the detectors on more recordings (other ensembles and halls) ([#5](https://github.com/sstewart-architect/hallnotes/issues/5))
- [ ] Performer credits for the showcase clips
- [ ] Drag the music start, music end and applause duck lines on the waveform, as for repairs and the noise sample ([#34](https://github.com/sstewart-architect/hallnotes/issues/34))
- [x] Repair suggestions: pick the preset from the candidate's measurements (band, duration, pitched or not) ([#38](https://github.com/sstewart-architect/hallnotes/issues/38))
- [ ] Gap fill for destroyed audio (dropouts / digital corruption)
- [ ] Read markers or a cue list from a DAW for the music start, the end and the noises
- [x] Repairs: find more noises like one you marked ([#64](https://github.com/sstewart-architect/hallnotes/issues/64))
- [x] An installable DMG for the Mac app (drag to Applications), with a small ffmpeg built from source
- [x] DMGs built by GitHub Actions for each tagged version, for Intel and Apple Silicon, attached to the release
      (GitHub's Intel runners end with macOS 15 in fall 2027: [#107](https://github.com/sstewart-architect/hallnotes/issues/107))
- [x] Mac app, for sharing: a Developer ID signature and notarization, in the release workflow (0.3.2)
- [ ] Packaging: `pipx install hallnotes` (from PyPI), a Homebrew formula ([#9](https://github.com/sstewart-architect/hallnotes/issues/9))
- [ ] Optional: an "ask Claude" button that sends a short excerpt + measurements for a second opinion on odd cases
