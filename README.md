# Hallnotes

**Clean up and master live acoustic recordings in a local web app, with recommendations based on measurements.**

Hallnotes is for concert recordings of acoustic music: orchestras, chamber groups, solo instruments.
That means a room you can hear, a cough in the quiet opening, applause that's louder than the music,
and a hall that may be drier than you'd like. It runs on your own computer and reads your files where
they are (concert files can be over a gigabyte). Nothing is uploaded.

- **Analyze first.** Loudness (EBU R128), true peak, loudness range, stereo correlation, clipping, room
  level, noise floor, and where the music, applause and ring-out are. It also checks that the file is
  really a live recording and not a decoded MP3.
- **Recommendations from rules, not AI.** Each suggestion shows the measurement behind it, for example
  *"L/R correlation 0.97 (near mono): add 3 dB side above 150 Hz"* or *"Applause is louder than the music
  and clipped: duck it 18 dB with a fast ramp or the limiter will grab it."* You apply them one at a time
  or all at once. Targets and thresholds live in a preferences file you can edit.
- **Noise candidates you can hear.** A transient detector finds clicks, breaths, rustles and thumps. Click
  a marker to hear 3 seconds at master level, then repair it with a preset that has worked on real
  recordings: cough fill, broadband burst, click, low thud (below 350 Hz only), pitched noise, or clamp to
  room.
- **Repairs checked by measurement.** For each repair, band envelopes before and after: bands the noise hit
  should fall back within their surroundings, and the other bands should be unchanged.
- **A/B variants.** Render the same excerpt with different settings and switch between them during playback.
  A level-matched original is included. Excerpts are cut from full-piece renders, so loudness and limiting
  are real.
- **Deliverables.** A 24-bit master, a 16-bit CD WAV (TPDF dither), a tagged 320 kbps MP3 and optionally
  a website MP3 at -19 LUFS, saved next to the source file.

## The processing chain

```
RAW ──1 repairs──▶ ──2 room reduction (+ quiet-opening pass)──▶ ──3 trim · fades/applause duck · hall reverb ·
     (cached)          (cached)                                     air shelf · width · loudness · true-peak limiter
```

Stages 1 and 2 are slow and cached, so changing the reverb or loudness re-renders in seconds.

- **Room reduction** is a slow 1/3-octave band expander. It does not use per-bin spectral gating, which
  flickers between notes and sounds "underwater" on strings.
- **Reverb** is a synthetic hall (RT60 2.1 s, 22 ms predelay). Nothing below 180 Hz feeds it.
- **No compression by default**, because it lifts the room noise in quiet passages. A downward-only "ride"
  can lower the climaxes while leaving quiet passages untouched.

See [docs/TECHNIQUES.md](docs/TECHNIQUES.md) for what worked, what didn't, and why.

## Install (macOS, Linux, Windows)

You need Python 3.10+ and [ffmpeg](https://ffmpeg.org) on your PATH (macOS: `brew install ffmpeg`).

```bash
git clone https://github.com/sstewart-architect/hallnotes.git
cd hallnotes
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[fast]"        # [fast] adds numba for a quicker limiter; optional
hallnotes serve --root ~/Music/recordings
```

Your browser opens at http://127.0.0.1:8765. The server listens only on your machine and only reads and
writes inside `--root`.

### Command line

```bash
hallnotes analyze concert-RAW.wav          # measurements, noise candidates, recommendations
hallnotes render my-piece.hallnotes.json   # full render + deliverables from saved settings
hallnotes render my-piece.hallnotes.json --web
```

Settings are saved as `<file>.hallnotes.json` next to the recording. All times in a settings file are
seconds in the RAW file, which is the time shown on the waveform. See `examples/`.

### Preferences

Recommendations use targets and thresholds from a preferences file. Copy
`examples/preferences.example.json`, edit it, and pass `--prefs my-prefs.json`. The defaults are -19
LUFS, -1.3 dBTP, reverb -12 dB wet, +1.5 dB air, no compression, and width only for near-mono sources.

## Status

Early (0.1). The DSP has been used on real concert masters; the app around it is new. See
[ROADMAP.md](ROADMAP.md). Issues and pull requests are welcome.

## License

GPL-3.0-or-later. Copyright (C) 2026 Scott Allen Stewart.

The showcase audio in `docs/samples/` is not covered by the GPL: it is copyright the composer and
performers and licensed under [CC BY-NC-ND 4.0](https://creativecommons.org/licenses/by-nc-nd/4.0/).
See [docs/samples/LICENSE.md](docs/samples/LICENSE.md).
