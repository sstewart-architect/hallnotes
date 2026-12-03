# Hallnotes

**Clean up and master live acoustic recordings in a local web app, with recommendations based on measurements.**

Hallnotes is for concert recordings of acoustic music: orchestras, chamber groups, solo instruments.
That means a room you can hear, a cough in the quiet opening, and a hall that may be drier than you'd
like. It runs on your own computer and reads your files where they are (concert files can be over a
gigabyte). Nothing is uploaded.

## Quick start

You need **Python 3.10 or newer** and **[ffmpeg](https://ffmpeg.org)** on your PATH. Hallnotes is developed
and tested on macOS; Linux should work, and Windows is untested.

On macOS, the built-in `python3` is 3.9, which is too old. Install both with [Homebrew](https://brew.sh):

```bash
brew install python ffmpeg
```

Then install Hallnotes and start it:

```bash
git clone https://github.com/sstewart-architect/hallnotes.git
cd hallnotes
python3 --version                 # must be 3.10 or newer
python3 -m venv .venv
source .venv/bin/activate
pip install .
hallnotes serve --root ~/Music/recordings
```

Your browser opens at http://127.0.0.1:8765. The server listens only on your own machine and only reads
and writes inside the `--root` folder. To update later, run `git pull`, then `pip install .` again.

In the app:

1. Choose a recording from the list and click **Analyze**.
2. Read the **Recommendations**: apply them one at a time or with **Apply all suggestions**.
3. Check the **Noises** tab: **Play** a candidate to hear 3 seconds at master level, and choose a preset
   from **repair as…** for the ones you want removed.
4. Select a passage on the waveform and click **Render preview of selection**. Change a setting and render
   again to compare versions A, B, C… against the level-matched original.
5. Click **Save settings**, then **Render full piece and export**.

> **Export overwrites.** Exported files are written next to the recording, and an existing file with the
> same name (for example an earlier `_master_24bit_` file) is replaced without asking. Rename or move
> masters you want to keep.

### Optional: faster limiter

```bash
pip install ".[fast]"
```

This adds [numba](https://numba.pydata.org), which speeds up the limiter. Results are the same without it.
numba often lags behind the newest Python release: if the install fails while building `llvmlite`, skip it
or use an older Python for the virtual environment.

## What it does

- **Analyze first.** Loudness (EBU R128), true peak, loudness range, stereo correlation, clipping, room
  level, noise floor, and where the music, applause and ring-out are. It also checks that the file is
  really a live recording and not a decoded MP3.
- **Recommendations from rules, not AI.** Each suggestion shows the measurement behind it, for example
  *"L/R correlation 0.97 (near mono): add 3.0 dB side above 150 Hz."* or *"Room at about -68.4 dBFS at
  master level: stronger band reduction (down to ~60 Hz rumble)."* Targets and thresholds live in a
  preferences file you can edit.
- **Noise candidates you can hear.** A transient detector finds clicks, breaths, rustles and thumps. Click
  a marker to hear 3 seconds at master level, then repair it with a preset that has worked on real
  recordings: cough fill, knock, broadband burst, click, low thud (below 350 Hz only), pitched noise, or
  clamp to room.
- **Repairs checked by measurement.** For each repair, band envelopes before and after: bands the noise hit
  should fall back within their surroundings, and the other bands should be unchanged.
- **A/B variants.** Render the same excerpt with different settings and switch between them during playback
  (keys 1, 2, 3…; space to play or pause). A level-matched original is included. Excerpts are cut from
  full-piece renders, so loudness and limiting are real.
- **Deliverables.** A 24-bit master at the recording's sample rate, a 16-bit 44.1 kHz CD WAV (TPDF dither),
  a tagged 320 kbps MP3 and, optionally, a website MP3 at -19 LUFS. All are saved next to the recording.

## The processing chain

```
RAW ──1 repairs──▶ ──2 room reduction (+ quiet-opening pass)──▶ ──3 trim · fades/applause duck · hall reverb ·
     (cached)          (cached)                                     air shelf · width · loudness · true-peak limiter
```

Stages 1 and 2 are cached (in memory and in `~/.cache/hallnotes`), so changing the reverb, air or loudness
only re-runs stage 3: about 15–20 seconds for a 4-minute piece.

- **Room reduction** is a slow 1/3-octave band expander. It does not use per-bin spectral gating, which
  flickers between notes and sounds "underwater" on strings.
- **Reverb** is a synthetic hall (RT60 2.1 s, 22 ms predelay). Nothing below 180 Hz feeds it.
- **No compression by default**, because it lifts the room noise in quiet passages. A downward-only "ride"
  can lower the climaxes while leaving quiet passages untouched.

See [docs/TECHNIQUES.md](docs/TECHNIQUES.md) for what worked, what didn't, and why.

## Command line

```bash
hallnotes serve --root DIR [--port 8765] [--prefs FILE] [--no-browser]
hallnotes analyze concert-RAW.wav [--prefs FILE] [--json]   # measurements, noise candidates, recommendations
hallnotes render my-piece.hallnotes.json [--web]            # full render + deliverables from saved settings
```

`render` writes the same files as **Render full piece and export** and overwrites them the same way;
`--web` adds the website MP3.

Settings are saved as `<recording>.hallnotes.json` next to the recording. All times in a settings file are
seconds in the RAW file, which is the time shown on the waveform. See [examples/](examples/).

## Preferences

Recommendations use targets and thresholds from a preferences file. Copy
[examples/preferences.example.json](examples/preferences.example.json), edit it, and pass
`--prefs my-prefs.json`. The defaults are -19 LUFS, -1.3 dBTP, reverb -12 dB wet, +1.5 dB air, no
compression, and widening only for near-mono sources (L/R correlation above 0.9).

## Troubleshooting

- **`hallnotes: command not found`**: activate the virtual environment first (`source .venv/bin/activate`).
- **`requires a different Python: 3.9.6 not in '>=3.10'`**: the virtual environment was made with macOS's
  built-in Python. Delete `.venv`, check that `python3 --version` shows 3.10 or newer (open a new terminal
  after `brew install python`), and create it again.
- **`No module named 'hallnotes'` after an editable install (`pip install -e .`) on macOS**: Python 3.13 and
  newer skip `.pth` files that macOS marks as hidden, and iCloud's Desktop & Documents sync marks everything
  inside dot-folders such as `.venv` as hidden. Use `pip install .`, or create the virtual environment
  outside iCloud, for example `python3 -m venv ~/.venvs/hallnotes`.

## Development

```bash
pip install -e ".[dev]"
pytest -q            # runs on a synthetic recording; no real audio is needed
```

The editable install (`-e`) picks up code changes without reinstalling; see Troubleshooting if your clone
is in an iCloud-synced folder. If you keep the venv outside the repo, activate it with
`source ~/.venvs/hallnotes/bin/activate` (adjust the path to wherever you created it).

## Status

Early (0.1). The DSP has been used on real concert masters; the app around it is new. See
[ROADMAP.md](ROADMAP.md). Issues and pull requests are welcome.

## License

GPL-3.0-or-later. Copyright (C) 2026 Scott Allen Stewart.

The showcase audio in `docs/samples/` is not covered by the GPL: it is copyright the composer and
performers and licensed under [CC BY-NC-ND 4.0](https://creativecommons.org/licenses/by-nc-nd/4.0/).
See [docs/samples/LICENSE.md](docs/samples/LICENSE.md).

The bundled fonts in `hallnotes/web/static/fonts/` (Cormorant Garamond and Inter) are licensed under the
SIL Open Font License 1.1; see [their README](hallnotes/web/static/fonts/README.md).
