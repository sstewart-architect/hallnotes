# Contributing to Hallnotes

Thank you for helping. You don't need to write code: hearing how Hallnotes does on recordings other than the
maintainer's is one of the most useful things you can offer.

Hallnotes is maintained by one person, who aims to reply within a week or so. If you hear nothing after two weeks,
a reminder is welcome. Everyone taking part is expected to follow the [code of conduct](CODE_OF_CONDUCT.md).

## If you record or play

Try Hallnotes on a live acoustic recording and tell us what happened, especially if:

- it put the music start, music end or applause in the wrong place,
- it missed an obvious noise, or listed notes as noises,
- a repair left the noise audible or damaged the music,
- a recommendation didn't suit the recording.

Open a [recording report](https://github.com/sstewart-architect/hallnotes/issues/new?template=recording.yml). The
measurements and times are often enough, and **you don't need to share any audio**. If you do, share only a few
seconds, and only if the performers and the composer (or whoever holds the rights) agree. Anything attached to an
issue is public.

Questions and ideas that aren't fully formed are welcome in
[Discussions](https://github.com/sstewart-architect/hallnotes/discussions).

## If you write code

1. Look at the [open issues](https://github.com/sstewart-architect/hallnotes/issues). Those labelled `help wanted`
   are open to anyone; those also labelled `good first issue` are small and say which files to start in.
2. Comment on the issue before you start, so two people don't do the same work.
3. **Open an issue first for anything large, and for any change to how Hallnotes sounds.** Small fixes can go
   straight to a pull request.

### Set up

You need Python 3.10 or newer and ffmpeg. Fork the repository, then:

```bash
git clone https://github.com/YOUR-USERNAME/hallnotes.git
cd hallnotes
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest -q
hallnotes serve --root /path/to/some/recordings
```

The tests make their own synthetic recording, so you need no audio to run them. `tests/test_interface.py` tries the
interface in Google Chrome, and is skipped if you don't have it. If the install misbehaves on macOS,
see [Troubleshooting](README.md#troubleshooting).

### Where things are

| Path | What it does |
|---|---|
| `hallnotes/analysis.py` | Measurements, music and applause detection, noise candidates |
| `hallnotes/recommend.py` | The rules that turn measurements into suggestions |
| `hallnotes/preferences.py` | The targets and limits the rules use, sound profiles, and where they are saved |
| `hallnotes/dsp/` | Repairs, room reduction, reverb, width, limiter |
| `hallnotes/pipeline.py` | The processing stages, caching and export |
| `hallnotes/project.py` | Project files, history and the `hallnotes` folder |
| `hallnotes/server.py` | The local API |
| `hallnotes/web/static/` | The interface: plain JavaScript, HTML and CSS |
| `packaging/` | The Mac app |
| `tests/` | The tests and the synthetic recording |

In `hallnotes/web/static/`, each script starts with a comment saying how it works:

| File | What it does |
|---|---|
| `index.html`, `style.css` | The page and its looks. Colours, including the waveform's, are at the top of `style.css` |
| `wave-view.js` | The visible part of the recording: zooming, scrolling, and converting between seconds and pixels |
| `wave-draw.js` | Drawing the waveform, one small function per layer |
| `wave-mouse.js` | The mouse on the waveform: selecting, clicking, dragging the edges of regions |
| `playback.js` | Playing the original, and the playhead |
| `app.js` | Everything else: startup, projects, the tabs on the right, sound profiles, variants, export, the steps |
| `guide.html` | The guide the **Help** button opens |

They are plain scripts that share one scope, so any of them can use the state in `S` (top of `app.js`). Every time in
it is in seconds in the RAW file. After changing `S`, call `drawWave()` if only the waveform shows it, or `refresh()` if
a setting changed: that redraws the tabs too and saves the project.

[docs/TECHNIQUES.md](docs/TECHNIQUES.md) explains why the processing works the way it does, including what was tried
and dropped. Read it before changing the DSP.

### Ground rules

- **The interface has no dependencies and no build step.** No CDN, framework or bundler: it must work offline.
- **Nothing is uploaded,** and nothing next to a RAW recording is changed or overwritten.
- **Recommendations cite the measurement behind them.** Targets and thresholds belong in the preferences, not in
  rule code.
- **Times in settings are seconds in the RAW file.** The interface shows them as minutes:seconds.
- **Measure loudness with `measure.lufs`** and run ffmpeg only through `measure.ffmpeg()`, which finds the copy
  bundled in the Mac app.
- **Don't commit recordings.** If a test needs audio, generate it, as `hallnotes/synthetic.py` does.

### Comments

The code is read by musicians who are new to programming, and by audio engineers and mathematicians who want to improve
it. Please write for both; `hallnotes/dsp/repair.py` is a good example.

- **Start a file** with what it does and how its parts fit together. For the audio code, add its known limits.
- **Explain a step with audio or maths in it twice.** "In plain words": what it does for the sound, and why, without
  jargon. Then "Technically": the method, the formulas, units and thresholds, and what it returns.
- **Give other functions a sentence or two** on what they do and why. Leave out what the code already says.
- **Give a reason only if you know it,** for example because you measured it. Otherwise say what the code does.
- **Update the comment** in the same change as the code.

### Changes to the sound

Changes to `hallnotes/dsp/`, the repair presets, the detectors or the pipeline can alter finished masters, so they
get an extra check. The maintainer compares them with approved masters and hand-made repairs, using
`tools/null_test.py`, `tools/noise_eval.py` and `tools/repair_eval.py`. Those recordings are private, so you
can't run that comparison yourself, and you aren't expected to. The maintainer runs it before merging and posts the
results on your pull request. `tools/room_eval.py` (the room measurement and the halls) and `tools/sniff_eval.py` (the sniff
label and repair) use only open data, so you can run those yourself.

To help it go smoothly:

- Say what should sound different, and on what kind of material.
- Keep the change separate from refactoring. A refactor should leave the output the same.
- Add a test on the synthetic recording that fails without your change.
- Listen as well as measure. You can run the same tools on your own recordings; each one's opening comment says how.

A repair preset changes only if no known case of its kind gets worse.

**Proposing a repair preset.** In the app, adjust a repair, click **Save as repair preset…**, then **Propose to
Hallnotes** on a repair that uses it. That opens a "Repair preset proposal" issue with its values and the Verify
numbers; no audio is needed. The maintainer tries it with `tools/repair_eval.py` on the known noises of its kind, and
adds it (or changes an existing preset) only if none of them gets worse. A new kind of noise with no known cases yet
needs a recording report first, with the times of a few examples.

### Pull requests

- Keep each one to a single change, and say what it does and how you checked it.
- For user-visible changes, add a line under Unreleased in [CHANGELOG.md](CHANGELOG.md).
- Add or update tests when behaviour changes, and the README when people will notice.
- For interface changes, include a screenshot, and add a test to `tests/test_interface.py` if it can be tested there.
- The tests must pass. GitHub runs them on your pull request; on your first one, the maintainer may have to
  approve the run.
- AI tools are fine, but you must understand the change, have tested it, and be able to answer questions about it.

## Licence

Hallnotes is [GPL-3.0-or-later](LICENSE). By contributing, you agree that your contribution is released under the same
licence. You keep your copyright, and there is no contributor agreement to sign. Contribute only work you have the
right to share.

Each file starts with the licence line (`SPDX-License-Identifier: GPL-3.0-or-later`). A new file you write may also
carry your own copyright line, or none; don't copy another person's. Changes to an existing file leave its copyright
line as it is: git history records who wrote what.
