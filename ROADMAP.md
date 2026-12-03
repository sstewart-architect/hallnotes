# Roadmap

## 0.1 (this version)
- [x] Engine: cached pipeline (repairs, room reduction + quiet-opening pass, reverb, air, width, ride, loudness, limiter)
- [x] Analysis: loudness, peaks, correlation, clipping, room level, noise floor, render / decoded-MP3 checks,
      structure (music, entrance/end applause), noise candidates
- [x] Rule-based recommendations with evidence and editable preferences
- [x] Web app: waveform with overlays, selection, A/B variants with a level-matched original, settings,
      repairs with measurement checks and spectrograms, noise candidate audition, export
- [x] CLI: serve / analyze / render

## Next
- [ ] Null test: reproduce the approved masters from their JSON configs
- [ ] Calibrate the detectors on more real recordings; regression tests with expected numbers
- [ ] Showcase clips: 5 s before/after pairs with the settings used (tools/make_showcase.py)
- [ ] Zoomed waveform detail (fetch peaks for the visible range) and a spectrogram lane
- [ ] Drag handles to edit regions (trim, noise sample, repairs) directly on the waveform
- [ ] Undo/redo for settings; "difference" listening (variant minus original)
- [ ] Progress reporting for long renders (server-sent events)
- [ ] Repair suggestions: pick the preset from the candidate's measurements (band, duration, pitched or not)
- [ ] Gap fill for destroyed audio (dropouts / digital corruption)
- [ ] Batch: apply one settings file to several recordings from the same concert
- [ ] Packaging: `pipx install hallnotes`, a Homebrew formula, maybe a Mac app wrapper
- [ ] Optional: an "ask Claude" button that sends a short excerpt + measurements for a second opinion on odd cases
