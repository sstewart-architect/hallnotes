# Hallnotes

**Clean up and master live acoustic recordings, in a Mac app or a local web app, with recommendations based on measurements.**

Hallnotes is for concert recordings of acoustic music: orchestras, chamber groups, solo instruments.
That means a room you can hear, a cough in the quiet opening, and a hall that may be drier than you'd
like. It runs on your own computer and reads your files where they are (concert files can be over a
gigabyte). Nothing is uploaded.

It's made for composers, performers and anyone who records live performances and wants those recordings to sound
better when they share them. It isn't meant to replace a mastering engineer. For a commercial release, or a recording
that needs an expert ear, work with one. It is growing into a tool audio engineers can add to their kit, beside the DAW
they already use: it isn't a DAW and won't become one (see [where it is heading](ROADMAP.md#direction)).

**Hear it:** [before / after clips](docs/samples/SAMPLES.md) from real concerts: a sneeze in a quiet viola
passage, a cough, a meow over held notes, a low thud, and room noise in a quiet opening. Each *after* is the
same moment from the finished master, and each *before* is level-matched to it.

## Quick start

On a Mac, the simplest way is to [download the app](#mac-app), which needs nothing else installed. The steps below are
for running Hallnotes from Python, on any system.

You need **Python 3.10 or newer** and **[ffmpeg](https://ffmpeg.org)** on your PATH. Hallnotes is developed
on macOS, and every change is also tested on Linux (Python 3.10 and 3.13) and Windows (Python 3.13). The
steps for [macOS and Linux](#macos-and-linux) and for [Windows](#windows) follow.

### macOS and Linux

On macOS, the built-in `python3` is 3.9, which is too old. Install both with [Homebrew](https://brew.sh):

```bash
brew install python ffmpeg
```

Then install Hallnotes and start it. The short way uses [pipx](https://pipx.pypa.io/) (on macOS, `brew install pipx`)
and [git](https://git-scm.com):

```bash
pipx install git+https://github.com/sstewart-architect/hallnotes.git
hallnotes serve --root ~/Music/recordings
```

If the `hallnotes` command isn't found, run `pipx ensurepath` and open a new terminal. To update later, run
`pipx reinstall hallnotes`.

Or, to have the source code too, clone the repository:

```bash
git clone https://github.com/sstewart-architect/hallnotes.git
cd hallnotes
python3 --version                 # must be 3.10 or newer
python3 -m venv .venv
source .venv/bin/activate
pip install .
hallnotes serve --root ~/Music/recordings
```

To update a clone later, run `git pull`, then `pip install .` again.

### Windows

Install [Python](https://www.python.org/downloads/windows/) 3.10 or newer and [Git for Windows](https://git-scm.com/download/win).
Install FFmpeg from the [official FFmpeg download page](https://ffmpeg.org/download.html#build-windows) (for example, the
Windows build linked there), extract it, and add its `bin` directory to your user PATH. In **Environment Variables**, edit
the user `Path`, choose **New**, add the full path ending in `ffmpeg\bin`, then open a new PowerShell window. Verify both
commands before continuing:

```powershell
py -3 --version
ffmpeg -version
```

Clone Hallnotes, create and activate a virtual environment, install the package, and start the server:

```powershell
git clone https://github.com/sstewart-architect/hallnotes.git
cd hallnotes
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install .
hallnotes serve --root "C:\Recordings"
```

Replace `C:\Recordings` with the folder containing your recordings. If PowerShell blocks activation, keep the environment
isolated by using its executables directly:

```powershell
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\hallnotes.exe serve --root "C:\Recordings"
```

This fallback does not require changing PowerShell's execution policy.

### Using it

Your browser opens at http://127.0.0.1:8765. The server listens only on your own machine and only reads
and writes inside the `--root` folder.

In the app, a strip at the top lists the five steps (analyze, check the start and end, fix noises, preview, export);
click one to go there, or **Hide** it for good. **Help** opens a guide for people new to mastering: the steps with
pictures, what to listen for, what to try when something sounds wrong, and what the terms mean. The running version
is at the bottom of the guide and in the tooltip on the **hallnotes** name in the header. In more detail:

1. Choose a recording from the list and click **Analyze**.
2. Read the **Recommendations**. **Check first** lists problems in the file; **Suggested settings** are
   already applied (turn off any you don't want); **Detected times to check** are where the analysis thinks
   the music starts and ends and the applause starts, applied only when you choose; **Notes** explain what
   was measured. If you change a value yourself (in Settings, with a marker, or by loading a variant's
   settings), its card shows your value next to the suggested one, with **Use suggested** to switch back.
   **Whole original recording**, under **Variants**, plays all of it as it is.
3. Check the **Noises** tab: **Play** a candidate to hear 3 seconds at master level, and choose a preset
   from **repair as…** for the ones you want removed.
4. Check where the music starts and ends and where the applause starts. The cards under **Detected times to
   check** have buttons that play a few seconds around each time; click **Apply** if it's right. To set one
   yourself, zoom in until you can see the moment (the time under the mouse is shown), or click there,
   **Play original**, and pause on what you hear.
   Then click **Music start**, **Music end** or **Applause duck start** (keys S, E, D): each is set at the
   playhead, or at the selection if nothing is playing.
5. Select a passage on the waveform and click **Render preview of selection**. Change a setting and render
   again to compare versions A, B, C… against the level-matched original, or click **Compare profiles** to render
   it once with each sound profile you tick. **Hear what was removed** plays only what the repairs and room
   reduction take out of the selection, to check they leave the music alone.
6. Tick the files you want under **Files to export** (all four are ticked to start with) and click
   **Render full piece and export**. The page shows what the render is doing as it goes, and afterwards each file's
   loudness and true peak. Your work is saved in a project automatically as you go (see below).

## Projects

Everything Hallnotes writes for a recording goes in a `hallnotes` folder next to it, so nothing next to the
RAW file is ever changed or overwritten:

```
Concert/
  piece-RAW.wav
  hallnotes/
    piece.hallnotes-project.json      settings, applied recommendations, previews, export history
    piece/
      variants/excerpt-0012.57-0018.88/O.wav, A.wav, B.wav
      exports/piece_master_24bit_48k.wav, piece_CD_16bit_44k.wav, piece_320k.mp3, piece_web_320k.mp3
              (and on request piece_master_32f_48k.wav, piece_cleaned_32f_48k.wav)
```

Analyze a recording that has a project and you're back where you left off: the same settings, zoom and
selection, every excerpt you previewed with its variants, and the last export. The project saves itself a moment after
each change, preview and export, and the zoom and selection are saved when you leave the page. A folder with several
recordings gets one project per recording, including recordings that differ only in their extension
(`piece-RAW.wav` and `piece-RAW.mp3` get `piece.wav.hallnotes-project.json` and
`piece.mp3.hallnotes-project.json`). Settings saved by Hallnotes 0.1 (`<recording>.hallnotes.json`)
are imported the first time you open the recording.

Exports are named like the approved masters you may already keep next to the RAW, but they stay in
`exports/` until you copy one out.

A project is never overwritten by accident. If you open the same recording in two windows and both save, the
second save stops and asks before replacing the other window's version. Each save also keeps the version it
replaces in `hallnotes/<recording>/history/` (the last 30), so a save you regret can be undone by copying
one back. Variants are never overwritten either: each new one gets the next free letter. The Analyze button
reads **Open project** for recordings that already have one, and the list marks them.

To begin again, click **Start fresh** in the Finish panel. The recording is analyzed again and gets new
recommendations, based on your current defaults; with **keep repairs** ticked (the default) its repairs and the
noises marked as not a noise come with it. The old project moves to
`history/` as `archived-…`, where it is kept for good, and its preview variants are deleted. Exports stay
where they are.

### Optional: faster limiter

```bash
pip install ".[fast]"
```

This adds [numba](https://numba.pydata.org), which speeds up the limiter. Results are the same without it.
numba often lags behind the newest Python release: if the install fails while building `llvmlite`, skip it
or use an older Python for the virtual environment.

## Mac app

Hallnotes can be built into a `Hallnotes.app` that has Python, its libraries and ffmpeg inside, so the Mac
it runs on needs nothing installed first. It opens in its own window, asks for your recordings folder the first
time, and remembers it (change it with **Hallnotes > Choose Recordings Folder…**). To change what new pieces start
with, see [Sound profiles and defaults](#sound-profiles-and-defaults).

See the [changelog](CHANGELOG.md) for release changes and their effect on masters.

**Download:** each [release](https://github.com/sstewart-architect/hallnotes/releases) has two DMGs, built by
GitHub Actions from the tagged source: `Hallnotes-<version>-apple-silicon.dmg` for M1 and later Macs, and
`Hallnotes-<version>-intel.dmg` for Intel Macs. Open the DMG and drag Hallnotes into Applications, then open it as
any other app. From 0.3.2 the app and the DMG are signed with an Apple Developer ID and notarized by Apple. The
first time you open it, macOS asks once to confirm: "Hallnotes is an app downloaded from the Internet. Are you
sure you want to open it?", noting that Apple checked it for malicious software and found none. Click **Open**;
macOS doesn't ask again for that copy. (Every app downloaded outside the App Store gets this question.)

(0.3.1 and earlier aren't signed: macOS says it "could not verify" Hallnotes. Close that message, open **System
Settings > Privacy & Security**, scroll down to "Hallnotes was blocked" and click **Open Anyway**.)

**Build it yourself:**

```bash
python3 -m venv ~/.venvs/hallnotes-build
source ~/.venvs/hallnotes-build/bin/activate
pip install ".[app]"
packaging/build_ffmpeg.sh          # once: a small ffmpeg with only what Hallnotes uses, from pinned sources
packaging/build_mac.sh --dmg       # leave out --dmg for just the app
```

The app (about 120 MB, a 60 MB DMG) is built for your Mac's processor in `~/Library/Caches/hallnotes-build/dist/`,
outside iCloud. `build_mac.sh` also takes the path of another ffmpeg, but it must be self-contained: Homebrew's
depends on other Homebrew libraries and won't work inside the app. `python tools/ffmpeg_check.py path/to/ffmpeg`
checks that an ffmpeg measures loudness exactly like the reference build, so masters come out the same. To try
the window without building, run `python -m hallnotes.desktop`.

To release, push a version tag (`git push origin v0.8.5`): [.github/workflows/release.yml](.github/workflows/release.yml)
runs the tests on both processors, builds both DMGs, signs and notarizes them (with the repository's signing
secrets; see the top of the workflow), checks that the signed app runs (`Hallnotes --self-test`) and attaches the
DMGs to the tag's release, with the ffmpeg and LAME sources. A build you make yourself is signed ad hoc unless you
set `HALLNOTES_SIGN_IDENTITY` (see `packaging/build_mac.sh`). To try a release build first, push a branch whose name
starts with `ci/`: it builds both DMGs without making a release. The tests also run on Linux and Windows, on every
pull request and every push to main ([.github/workflows/tests.yml](.github/workflows/tests.yml)).

## Try the demo

The demo is the whole app on a few chosen recordings, in a container: nothing to install but Docker (or Podman), and a good way
to get to know Hallnotes before using it on your own recordings.

```bash
docker run --rm -p 8080:8080 ghcr.io/sstewart-architect/hallnotes-demo
```

Then open http://localhost:8080 and click **Analyze**. Everything works: repairs, room reduction, the EQ, Compare
profiles, previews. Each browser gets its own project, kept for an hour after its last use (`-e HALLNOTES_DEMO_KEEP_MINUTES=15` for 15
minutes; **Start over** clears it),
and exports the MP3 only. Defaults, sound profiles and repair presets can't be saved. Without a recording given, it uses
a synthetic one (42 s, with a click at 0:15 and a low thump at 0:21); to use your own, pass the URLs of one or more
WAVs, separated by spaces: `-e HALLNOTES_DEMO_URL="https://…/First.wav https://…/Second.wav"`. Visitors choose between
them by file name, in that order, and each keeps its own project. Without Docker: `hallnotes serve --demo`.

Each release publishes the image ([.github/workflows/demo-image.yml](.github/workflows/demo-image.yml)) and can tell a
website that hosts the demo to move to the new version (see the top of that workflow). A website can check
`/api/demo/status` (`{"ready": true, …}`, open to any site) while the container starts. The code is in
[hallnotes/demo.py](hallnotes/demo.py) and [packaging/demo/Dockerfile](packaging/demo/Dockerfile).

## What it does

- **Analyze first.** Loudness (EBU R128), true peak, loudness range, stereo correlation, clipping, room
  level, noise floor, and where the music, applause and ring-out are. It also checks that the file is
  really a live recording and not a decoded MP3. A mono recording is mastered as stereo; with more than two
  channels, only the first two are used, and the analysis says so.
- **Recommendations from rules, not AI.** Each suggestion shows the measurement behind it, for example
  *"L/R correlation 0.97 (near mono): add 3.0 dB side above 150 Hz."* or *"Room at about -68.4 dBFS at
  master level: stronger band reduction (down to ~60 Hz rumble)."* Targets and thresholds are your
  defaults, set in the app, with sound profiles (presets and your own) to start from.
- **Noise candidates you can hear.** A transient detector finds coughs, clicks, breaths, rustles and thumps
  anywhere outside the applause, and lists the 15 most likely, most likely first (**Show more** adds the next 15;
  change how many under **Edit defaults and profiles…**). To repair a sound that isn't listed, select it and click
  **Add repair here**. Note entrances, where the
  level rises and stays up, are pushed down the list. Click a marker to hear 3 seconds at master level, then
  repair it with a preset that has worked on real recordings: cough, knock, broadband burst, click, low
  thud (below 350 Hz only), pitched noise, or clamp to room. Tick **aggressive** for a noise the preset leaves
  audible: the repair reaches 0.2 s further each side and pulls the whole region down to the quieter side
  around it (a note that starts or stops under the noise can be lowered too). The cough preset follows a
  cough's tail past the end you marked, and fills with room sound from the quieter side.
- **Drag to adjust.** Drag either edge of a repair or of the noise sample on the waveform to change its start or end.
  For a short repair, click **Zoom** first: its edges can be dragged once they are far enough apart on screen.
- **Adjust a repair.** Under **Adjust** on a repair card: the frequency range it works in, its strength, its fade,
  whether it compares the noise with the louder or the quieter side, and whether it clamps or fills with room sound.
  They start at the preset's values. Changing one makes the repair "adjusted" (an aggressive one keeps Aggressive's
  values and its wider times), and **Reset** goes back. The preset itself never changes.
- **Your own repair presets.** **Save as repair preset…** on an adjusted repair keeps its values under a name, such as
  "Page turn", in the repair menus for every recording. A repair made with one keeps its own copy of the values, so a
  project renders the same on another computer or after the preset changes. Delete them in **Edit defaults and
  profiles…**. **Propose to Hallnotes** opens a new GitHub issue filled in with the preset's values and what **Verify**
  measured, for you to check and submit; nothing is sent without you.
- **Repairs you can hear and measure.** **Before** and **After** play 3 seconds around the noise at master
  level, with and without the repair, and keep your place when you switch. Only the repair runs, on those
  seconds, so it plays at once. **Verify** shows band envelopes before and after: bands the noise hit should
  fall back within their surroundings, and the other bands should be unchanged.
- **Hear what was removed.** Select a passage and click **Hear what was removed** to hear only what the repairs and
  room reduction take out of it (the original minus the cleaned sound, before reverb and loudness), turned up so you
  can hear it; the page says by how much. Coughs, clicks and an even hiss are right; if you hear the music, a repair or
  the room reduction is taking too much.
- **A/B variants.** Render the same excerpt with different settings and switch between them during playback
  (keys 1 to 9; space to play or pause). Switching keeps your place; Shift-click a variant, or press Shift
  with its number, to play it from the start. A level-matched original is included. The loudness gain is
  measured on the whole piece and only the excerpt is limited, so a preview sounds exactly like the same
  moment of the full master. While a preview, Compare profiles or an export renders, the page shows the stage it is at
  (room reduction, limiting the peaks, writing the MP3…) and for how long, or that it is waiting for another render to
  finish (two run at a time).
- **Deliverables.** A 24-bit master at the recording's sample rate, a 16-bit 44.1 kHz CD WAV (TPDF dither),
  a tagged 320 kbps MP3 and, optionally, a website MP3 at -19 LUFS, in the recording's `hallnotes` folder.
  Converting to 44.1 kHz and MP3 encoding move the peaks, so the CD WAV and MP3 are limited again afterwards and
  checked against the ceiling (the MP3 starts 0.3 dB lower). After an export, each file's loudness and true peak is
  listed. The master is written as rendered; its true peak can end up a few tenths of a dB over the ceiling.
- **For engineers, on request.** A 32-bit float master (the same samples, not rounded to 24 bits), and a **cleaned WAV
  for a DAW**: the whole recording with only the repairs and room reduction, no cut, fades, hall, air, width or
  loudness, in 32-bit float. It lines up with the original sample for sample, so you can finish in your own DAW.

## The processing chain

```
RAW ──1 repairs──▶ ──2 room reduction (+ quiet-opening pass)──▶ ──3 head cut · fades/applause duck · EQ · hall reverb ·
     (cached)          (cached)                                     air shelf · width · loudness · true-peak limiter
```

Stages 1 and 2 are cached (in memory and in `~/.cache/hallnotes`), so changing the reverb, air or loudness
only re-runs stage 3: about 15–20 seconds for a 4-minute piece.

- **Room reduction** is a slow 1/3-octave band expander. It does not use per-bin spectral gating, which
  flickers between notes and sounds "underwater" on strings.
- **EQ** (its own tab) is a low cut (off, 40, 60 or 80 Hz, 12 dB per octave) and a list of bands, shown as five faders
  from -6 to +6 dB: a low shelf at 100 Hz, bells (Q 1) at 300 Hz, 1 kHz and 3 kHz, and a high shelf at 8 kHz, each
  frequency adjustable. Behind its curve, a shaded shape shows where the music's own sound is (its peaks are mostly the
  piece's notes, so nothing is suggested from it). It belongs to the piece, not to a sound profile. Flat by default, and
  then skipped entirely. While anything plays, a change is heard at once (the same filters in the browser, level-matched, with **Bypass**); live it comes after
  the hall and limiter, so render to hear it exactly. A 40 Hz low cut is
  suggested when the sound below 40 Hz during the music is more than -30 dB against the music's total (a preference).
- **Reverb** is a synthetic hall: early echoes of a shoebox room, then a wash whose highs die away first and whose bass
  stays centred. Four to choose from (Small hall 1.4 s, Concert hall 2.0 s, Large hall 2.6 s, Church 3.5 s); the one whose
  decay is nearest the recording's own room is suggested, with how sure the measurement is. Nothing below 180 Hz feeds it.
- **No compression by default**, because it lifts the room noise in quiet passages. A downward-only "ride"
  can lower the climaxes while leaving quiet passages untouched.

See [docs/TECHNIQUES.md](docs/TECHNIQUES.md) for what worked, what didn't, and why.

## Command line

```bash
hallnotes serve --root DIR [--port 8765] [--prefs FILE] [--no-browser]
hallnotes analyze concert-RAW.wav [--prefs FILE] [--json]   # measurements, noise candidates, recommendations
hallnotes render hallnotes/piece.hallnotes-project.json [--web] [--formats LIST]   # full render + deliverables
hallnotes batch settings.json first-RAW.wav second-RAW.wav [--formats LIST]
hallnotes update DIR-or-project-files [--dry-run] [--include-unknown]   # take new and changed suggestions
```

`render` takes a project file, or a settings file with a `"src"` key (see [examples/](examples/)), and
writes the 24-bit master, CD WAV and MP3 to `hallnotes/<recording>/exports/` unless the settings give an
`out_dir`. `--formats` chooses the files instead, comma-separated, from `master`, `cd`, `mp3`, `master_float` (the
32-bit float master) and `cleaned` (the cleaned WAV for a DAW). `--web` adds the website MP3. All times in settings files are seconds in the RAW file; the app shows
and takes them as minutes:seconds, like the waveform.

`batch` takes the same kind of project or settings file as `render`, but shares only its sound settings
(including EQ and low cut). It analyzes each recording separately, using automatic timing, and never copies
the template's times, noise samples, repairs, names or output directory. It renders one at a time to the
usual `hallnotes/<recording>/exports/` folder, skips recordings with saved projects or previous exports,
and prints a JSON summary of each recording's music loudness, peaks, files and skips. A failed render
may leave a partial output folder; subsequent runs skip it too, rather than overwrite it. Per-recording
errors are reported and the batch continues with an unsuccessful exit status. Use `--prefs FILE`
to choose timing preferences. The analysis can get the times wrong: listen to the exports before using them.

`update` brings saved projects up to date with the current recommendations, as **Use the new suggestions** does in
the app: it analyzes each recording again and takes the suggested settings that are new or have changed since the
project was saved. It never changes times, repairs, or values you set yourself, keeps the old version in the
project's history folder, and prints what changed for each piece. `--dry-run` only reports. Projects saved before
0.8.3 don't record their earlier suggestions; for those, a value that differs from an applied suggestion may be
yours, so it is left (and listed) unless you add `--include-unknown`. It doesn't render: open or `render` the
projects afterwards.

## Sound profiles and defaults

Each piece's **Sound profile** box (Settings tab) holds the values a profile controls: room reduction, opening
reduction, reverb, air, width, downward ride and loudness (the EQ belongs to the piece, in its own tab). Its
**Profile** menu says where they come from:

- **My defaults**: what every new piece starts with.
- **A preset**: a built-in profile for a kind of sound (below).
- **One of your profiles**: values you saved under a name.
- **Custom**: your own values for this piece.

Change any value in the box and the piece switches to Custom, starting from the profile's values; the profile itself
isn't changed (**Customize** does the same without changing anything yet). Switching to a
profile keeps your Custom values, so choosing Custom again brings them back. The rules still decide per recording
(width only for a near-mono source, no room reduction for a very quiet room). Everything under **This piece** stays
as it is, including where the opening reduction ends. A recommendation card that would change a value the profile
controls says so, since applying it switches the piece to Custom.

| Preset | What it does |
|---|---|
| Standard | Hallnotes' own defaults: reverb at -12 dB in the hall that suits the room, +1.5 dB air, stronger room reduction, -19 LUFS. |
| Intimate | Slight hall (-17 dB) and +1 dB air: solo and chamber music in a room with some warmth. |
| Natural, no additions | No reverb, air or widening, light room reduction: auditions, archival, a hall that already sounds right. |
| Louder for streaming | -14 LUFS with a slow downward ride, so loud passages need less limiting and quiet ones keep their level. |

**Comparing them:** select a passage, click **Compare profiles** and tick the profiles to render it with (Custom too,
if the piece has Custom values). The project remembers your choice; until you make one, all are ticked. Each variant is
labelled with its profile; click between them while playing. Profiles with a different loudness target play at that
level, and louder tends to sound better, so listen past it. **Use this sound** on a variant switches the piece to that profile.

**Changing My defaults, and making profiles** (most people never need to): click **Edit defaults and profiles…** in
the Sound profile box. Each value has an **i** button explaining it and a suggestion under it. **Save as my
defaults** changes what new pieces start with and what the recommendations suggest. Pieces already started keep
their settings; a piece that uses My defaults offers **Update** to take the new values. **Save as profile…** keeps
the values under a name (a profile needs one) instead, for the Profile menu and Compare profiles. To start from
another profile, or to change one of yours, choose it in **Load values from**: its values fill the fields (nothing is
saved yet), and it asks first if that would replace changes you haven't saved.

My defaults are saved in `~/Library/Application Support/Hallnotes/preferences.json` (on Linux,
`~/.config/hallnotes/preferences.json`; on Windows, `%APPDATA%\Hallnotes\preferences.json`), shared by the Mac app,
`hallnotes serve` and `hallnotes analyze`. Only values that differ from the defaults are written. Your named profiles
go in `preference-sets.json` next to it. `--prefs FILE` uses another file instead; see
[examples/preferences.example.json](examples/preferences.example.json) for every key.

A new project covers the whole file: no applause duck or fade-out, and loudness measured from start to end.
The music start and end that Hallnotes detects are offered as recommendations (**Music span**, **Applause
duck**, **Fade out**) for you to apply once you've checked the markers on the waveform. Set
`"auto_timing": true` to apply them to new projects automatically.

The music span also decides where the master starts: **Start before the music** (1 s by default) is kept before
the music start, and everything earlier is cut. The fade-out decides where it ends; the silence after it is cut
automatically.

## Troubleshooting

- **`hallnotes: command not found`**: if you installed with pipx, run `pipx ensurepath` and open a new terminal. If you
  cloned the repository, activate the virtual environment first (`source .venv/bin/activate`).
- **`ffmpeg was not found on your PATH`**: install ffmpeg with the command the message gives for your system, then start
  Hallnotes again. If it is installed somewhere else, set `HALLNOTES_FFMPEG` to its full path.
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

The tests of the interface run in Google Chrome, and are skipped if you don't have it.

The editable install (`-e`) picks up code changes without reinstalling; see Troubleshooting if your clone
is in an iCloud-synced folder. If you keep the venv outside the repo, activate it with
`source ~/.venvs/hallnotes/bin/activate` (adjust the path to wherever you created it).

## Status

Early (0.6). The DSP has been used on real concert masters; the app around it is new. Every release is listed, with
what changed, on the [releases page](https://github.com/sstewart-architect/hallnotes/releases). See
[ROADMAP.md](ROADMAP.md) for what's planned and the direction it is taking.

## Contributing

Musicians, recording engineers and developers are all welcome. The most useful help right now is trying Hallnotes on
your own live recordings and reporting what it gets wrong; you don't need to share any audio. New here? Start with the
[welcome issue](https://github.com/sstewart-architect/hallnotes/issues/46). Issues labelled
[help wanted](https://github.com/sstewart-architect/hallnotes/labels/help%20wanted) are open to anyone, and those
also labelled [good first issue](https://github.com/sstewart-architect/hallnotes/labels/good%20first%20issue) are a
good place to start.
[CONTRIBUTING.md](CONTRIBUTING.md) covers both, and questions go in
[Discussions](https://github.com/sstewart-architect/hallnotes/discussions).

## License

GPL-3.0-or-later. Copyright (C) 2026 Scott Allen Stewart.

The showcase audio in `docs/samples/` is not covered by the GPL: it is copyright the composer and
performers and licensed under [CC BY-NC-ND 4.0](https://creativecommons.org/licenses/by-nc-nd/4.0/).
See [docs/samples/LICENSE.md](docs/samples/LICENSE.md).

The bundled fonts in `hallnotes/web/static/fonts/` (Cormorant Garamond and Inter) are licensed under the
SIL Open Font License 1.1; see [their README](hallnotes/web/static/fonts/README.md).
