# Changelog

## Unreleased

## [0.8.7](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.8.7) · 2026-12-29

A suggested repair for each noise, Find more like this, and steadier clicking and playing on the waveform.

- **No leftover sound after a jump, in the Mac app and Safari.** After a double-click elsewhere on the waveform,
  paused or playing, up to 1.5 s of what was playing before could be heard first while the playhead was already at
  the new place. WebKit kept that sound in the player's link to the live EQ; Hallnotes now gives the player a fresh
  link at each jump there. A jump starts after about 0.2 s of silence instead.
- **Clicking a noise's triangle on the waveform works when zoomed out.** It played the noise only if the mouse
  didn't move at all between press and release, since any movement of more than 0.05 s counted as a selection, and
  zoomed out that is less than a pixel. A triangle now plays its noise as soon as it is pressed, like a repair's
  number, with a pointer over it, and brings that noise's row to the top of the Noises tab. A click elsewhere is
  counted in pixels.
- **Find more like this.** A repair card's new button lists the other noises shaped like the one it repairs, most alike
  first, each with Play and **Repair the same way**, which copies the repair onto it, with its preset, Range and
  adjustments. For one person coughing through a concert, repair one cough and find the rest. The preferences file's
  `similar_n` and `similar_max` set how many are listed and how alike they must be
  ([#64](https://github.com/sstewart-architect/hallnotes/issues/64)).
- **A suggested repair for each noise.** Each noise in the Noises tab has a button for the preset that suits it,
  such as **Repair as click** or **Repair as cough**; hold the mouse over it to see why. A thump is given Low thud, a
  click Click and a sniff Sniff or breath. For a cough or rustle, which the detector can't tell apart, both Cough fill
  and Click are tried on that noise and the one that removes more of it without changing the music is suggested. On
  the noises repaired by hand, nothing worked well for bursts, so those, and anything that may be a note starting, say
  *no suggestion*, with the reason ([#38](https://github.com/sstewart-architect/hallnotes/issues/38)).

## [0.8.6](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.8.6) · 2026-12-28

Steady pitch while you move an EQ fader.

- **No pitch jump while you move an EQ fader.** Dragging a fader while music played could make it play faster and
  higher for a few seconds, because every small move rebuilt the live EQ. Its filters now run in the audio thread and
  take each new setting as it comes, so the sound keeps flowing. The filters are the same, so what you hear and the
  render still match as before.

## [0.8.5](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.8.5) · 2026-12-28

Playback that follows your speakers or earphones.

- **Sound follows your speakers or earphones.** When AirPods moved to a phone and back, or earphones were plugged in
  or out, playback could go silent until Hallnotes was reopened. It now picks up the new output by itself, and
  **No sound? Reconnect** under the player does the same by hand if the browser doesn't report the change.

## [0.8.4](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.8.4) · 2026-12-28

A repair for sniffs and breaths, and Start fresh that keeps your repairs.

- **A repair keeps its Range when you choose another preset** on its card. A repair drawn as a box on the
  spectrogram used to lose its pitch range and work on every pitch.
- **Sniffs and breaths get their own repair.** The new **Sniff or breath** preset rebuilds a sniff's highs, from
  1.2 kHz up, out of the sound around it, so it doesn't warble and the notes under it keep their body. A noise the
  Noises tab calls a sniff has **Repair as sniff**, which covers the 0.4 s a sniff usually lasts.
- **The sniff label is retuned:** on sniffs mixed into chamber recordings it names three times as many as before and
  fewer other noises. On real recordings sniffs and some soft bow or key noises still look alike, so listen first.
- **Start fresh, keeping repairs:** a **keep repairs** tickbox beside Start fresh (ticked at first) brings the piece's
  repairs and the noises marked as not a noise into the new project, so a piece can be mastered again from today's
  defaults without redoing its repairs. Start fresh also no longer reopens the old project when a change made just
  before it was still waiting to be saved.
- **`tools/sniff_eval.py`** tests the sniff label and repairs on open sniff recordings (VocalSound) mixed into the
  synthetic recording or your own, so contributors can improve them without private recordings.

## [0.8.3](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.8.3) · 2026-12-28

Take an older project's new suggestions, steadier playback in the Mac app, and sniffs named as such.

- **The guide** shows the version next to its title, keeps its title and close button in view while you scroll, and
  closes when you click outside it.
- **Use the new suggestions** (Recommendations): an older project's suggestions that are new or have changed since it
  was saved say so on their cards, and one button takes them, never touching values you set yourself, detected times
  or repairs. `hallnotes update` does the same for a folder of projects (`--dry-run` to see first).
- **Compare halls** names each variant by its hall and decay first ("Church, 3.5 s: …").
- **Playback** no longer briefly speeds up (and rises in pitch) after switching variants, which happened in the Mac
  app since 0.8.1.
- **Sniffs and breaths** get their own label in the Noises tab: a soft hiss at the very top that leaves the middle
  and the bass alone is now called "sniff or breath", and the rest "cough or rustle" or "burst or click". A sniff
  repair that rebuilds the highs is planned (#124).

## [0.8.2](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.8.2) · 2026-12-27

Security hardening; no change to how anything sounds.

- **Security hardening**, from a review of the whole code. Nothing found let anyone run code or read another demo
  visitor's work; the fixes keep files where they belong and the demo up for everyone.
  - Exports and a project's variant files can only be written inside the recordings folder, whatever a shared
    project file says.
  - Settings far outside what any recording needs are refused before work starts, with a message saying which.
  - Hallnotes answers only its own page: requests that other websites send it from your browser are refused.
  - Requests over 50 MB are refused; `hallnotes serve` refuses a network address without `--allow-network`.
  - The render cache is capped at 20 GB (`$HALLNOTES_CACHE_MAX_GB`), least recently used first.
  - The demo keeps previews to 60 s, 12 per visitor, all visitors' files to 2 GB, and its cache to 2 GB.
  - The workflows' actions are pinned to commits (updated by Dependabot), as is the demo image's base; the dependency
    floors exclude versions with known problems.

## [0.8.1](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.8.1) · 2026-12-27

Hear the four halls side by side, and meters while you listen.

- **Compare halls** (#104). Select a passage and click **Compare halls** to render it once in each of the four halls,
  each at its own decay time, and switch between them while it plays; **use this hall** sets the piece's Hall.
- **The hall in a variant's description** (#105): "reverb -12 Church", with the decay when the piece sets its own.
- **Meters while playing** (#106). Under the player: short-term loudness (the last 3 s, LUFS) with the piece's target
  marked, and true peak per channel with the ceiling marked and the highest peak held (click to reset). They measure
  what you hear, after the live EQ, for anything that plays.
- **The Concert hall sound profile is now called Standard**, so it isn't mistaken for the Concert hall among the
  halls: a profile doesn't choose the hall. Its settings are the same, and projects that use it need no change.
- **Override the hall's decay time** with a tickbox under Hall in Settings: ticking it shows the decay (RT60), starting
  from the hall's own; unticking goes back to the hall's own.
- **Windows setup steps** in the README (Python, Git, ffmpeg on the PATH, a PowerShell virtual environment), and a test
  that recordings in subfolders reach the page with forward-slash paths on every system, by
  [@Yashzz26](https://github.com/Yashzz26) (#15).

## [0.8.0](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.8.0) · 2026-12-26

A new synthetic hall, four halls to choose from, and a suggestion of the one that matches the room you played in.

- **A more natural hall, and four to choose from** (#101). The synthetic reverb now starts with the early echoes of a
  room of the hall's size, which thicken gradually into the wash; its highs fade smoothly; its bass is nearly the same in
  both channels (centred, as in a real hall) while its higher sounds differ (wide); and its length follows its decay
  time, so a long tail is never cut off. Settings > **Hall**: Small hall (1.4 s), Concert hall (2.0 s, the default),
  Large hall (2.6 s) and Church (3.5 s); RT60 still overrides the decay time.
- **A hall matched to the recording.** The analysis measures how long the recording's own room takes to die away, from
  the moments where a note fades out, and suggests the hall nearest to it, saying how sure it is ("fairly sure", "less
  sure", or not measured, then Concert hall). Close microphones and music without rests give few such moments.

- **Mac builds retry signing** when Apple's timestamp server fails, instead of failing the release.

**Mastering output.** Different with reverb on: the hall is new (Concert hall replaces the old 2.1 s hall). Re-render
to hear it; with reverb off, masters are identical to 0.7.5's.

## [0.7.5](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.7.5) · 2026-12-25

Adds undo and redo, so trying a setting or a repair is always safe to take back.

- **Undo and redo.** ⌘Z / Ctrl+Z undoes the last change to the piece (a setting, the EQ, a repair added, changed or
  deleted, an edge dragged, a time, the noise sample, a recommendation, a sound profile) and ⇧⌘Z / Ctrl+Y redoes it;
  **Undo** and **Redo** at the top do the same and say what they will change. A slider dragged counts as one change.
  Up to 100 changes, for this session. (#35)

**Mastering output.** Identical with the same settings.

## [0.7.4](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.7.4) · 2026-12-25

Adds a spectrogram under the waveform, so you can see a noise the waveform hides, draw a box around it and repair only
that box.

- **A spectrogram under the waveform**, following its zoom and position: pitch from 50 Hz to 16 kHz on a musical scale,
  so a beep, a click or a cough that the waveform hides shows plainly. The mouse over it shows the time and pitch.
  **Spectrogram** above the waveform hides it, for every recording. It reads only what the picture needs: a whole
  one-hour, 2 GB recording draws in about 2 s, using about 35 MB of memory while it draws. (#8)
- **Repair a box.** Drag a box around a noise on the spectrogram (a time span and a pitch range), then click
  **Repair this box** to add a Room clamp repair working only there; the music outside the box is left alone. Every
  repair shows on the spectrogram as a box with its number, and its edges can be dragged: left and right for its times,
  top and bottom for its Range. (#65)
- **Stereo waveform.** Tick **Stereo** above the waveform to see the left channel above and the right below, for
  a noise nearer one microphone or a difference in level. Off at first, remembered for every recording; repairs still
  work on both channels.
- **A new repair is shown at once.** Adding a repair (Add repair here, Repair this box, or from the Noises tab) opens
  the Repairs tab with its card at the top of the panel, lit up, and its region drawn stronger on the waveform.
- **Short selections can be heard.** Hear what was removed and Render preview widen a selection shorter than a second
  (a box around a beep is often under the 0.2 s they need) to a second around its middle, instead of an error.

**Mastering output.** Identical with the same settings.

## [0.7.3](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.7.3) · 2026-12-23

Makes overlapping repairs easy to tell apart and to check by ear, and lets a website set how long the demo keeps a
visitor's work.

- **The demo's keep time is a setting**: `HALLNOTES_DEMO_KEEP_MINUTES` sets how long a visitor's work is kept after
  their last request (else an hour), and the demo bar and status say the same, for a website that stops the
  container sooner.

- **Range only**, beside Before and After on a repair limited to part of the range (an adjusted Range, a narrow
  second pass, or a preset such as Burst): they play with only that range left in, filtered live in the browser, so
  you can hear whether the noise is in it.
- **Repairs are numbered**, on their cards and in a tag on the waveform ("2+3" for two on the same span), so
  overlapping repairs can be told apart. The mouse over a card lights up its region; a click on a number shows its
  card. Repairs stay in time order after their times change, as the Repairs tab says they run, keeping a second pass
  after the repair it works on.

**Mastering output.** Identical with the same settings.

## [0.7.2](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.7.2) · 2026-12-23

Makes repairs easier to aim and to stack, and adds batch mastering from the command line.

- **Set range to the noise makes no guess when nothing stands out clearly**, and says how to try again: set the
  repair's start and end just around the noise, look for it on the spectrogram, or set Range by hand. On a real
  recording, a repair 0.67 s long around a 0.22 s beep gave a wrong range that stood only 2 dB above the sound beside
  it; set just around the beep, it found 640–806 Hz at 8.4 dB. Below 6 dB there is now no answer.
- **An adjusted repair's card says what it does differently**, such as "640–806 Hz only, compares with the quieter
  side", so a repair and its narrow second pass no longer look the same.
- **The guide says when to use which**: for a pitched noise over music, Room clamp, then Add a narrow second pass on
  that card, leaving the first repair's Range as it is; Set range to the noise for a single repair such as a low thud.

- **Batch mastering from the command line.** Share the sound settings of one concert, analyze each recording separately, and skip existing projects. By @sunxiuguo. (#37)

- **Set range to the noise** and **Add a narrow second pass**, under Adjust on each repair. The first finds where in pitch the noise between the repair's start and end stands out from the sound beside it, and sets Range there; the second adds a repair on the same span in that range, comparing with the quieter side, run on what the first left. On a 660 Hz beep over fading strings it found 640–806 Hz. It is a suggestion: on a click right after a note it can pick the note's pitch.
- **The repair spectrogram has pitch on a musical scale**, 50 Hz to 16 kHz with each octave the same height, so a beep or a low thump shows as clearly as a hiss. A repair limited to part of the range is outlined on it.

- **Repair again here**, on each repair card: a second repair on the same span, run on what the first left. A broad repair, then a second whose Range covers only the noise's pitch, can remove more than one stronger repair while changing less of the music. On a 660 Hz beep over fading strings, Room clamp alone left it 8.7 dB above its surroundings; Room clamp, then Room clamp at 620–700 Hz comparing with the quieter side, left 3.1 dB, with the strings outside that range changed no more.

- **Noises are marked from their soft start to their end.** A breath often begins softly before its loud part, and a beep can swell in. A noise in the list now reaches back and forward while it is still 3 dB above the sound around it (at most 0.3 s each side), so a repair made from the list covers it. On the known noises of five real recordings, repairs from the list cover 81% of each noise instead of 65%, and leave 2.9 dB above the surroundings on average instead of 3.9. The same noises are found.

**Mastering output.** Identical with the same settings. Noises in the list now span more of each noise, so a repair
added from the list covers more than before.

## [0.7.1](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.7.1) · 2026-12-22

Adds a demo: the whole app in a browser, on a few chosen recordings, without installing Hallnotes.

- **A demo container**: the whole app on a few chosen recordings, with a fresh project for each visitor, nothing saved for everyone, and the MP3 export. `docker run --rm -p 8080:8080 ghcr.io/sstewart-architect/hallnotes-demo`, or `hallnotes serve --demo`. Each release publishes it (#77).

**Mastering output.** Identical with the same settings.

## [0.7.0](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.7.0) · 2026-12-22

Gives the EQ its own tab. It belongs to the piece, not to a sound profile: five faders, a low cut, a response curve with the music's own spectrum shaded behind it, Reset to flat, and changes heard at once while anything plays.

**Older versions.** Projects from 0.6.6 open with their tone settings on the same bands, so they sound the same. A project saved by 0.7.0 and opened again in 0.6.6 loses its EQ. Sound profiles saved by 0.6.6 drop their tone values: set the EQ on each piece instead.

Details:

- **The music's spectrum behind the EQ curve**, shaded, so you can see where its sound is while you set the EQ. Nothing is suggested from it: its peaks are mostly the piece's own notes.
- **An EQ tab.** The low cut and bands moved out of the sound profile into their own tab: they belong to the piece, so choosing a profile never changes them and nothing becomes Custom. **Reset to flat** takes them back to no effect. Five faders (Low, Low mid, Middle, High mid, High) set the bands, each frequency can be changed, a curve shows the response, and while anything plays you hear changes at once, level-matched, with **Bypass** to compare. The EQ is stored as a list of bands, ready for more; settings from 0.6.6 are read as the same bands, and profiles saved by 0.6.6 drop their tone values.

**Mastering output.** Identical with the same settings.

## [0.6.6](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.6.6) · 2026-12-22

Shows more noise candidates on request, lets you adjust a repair and save it as your own preset (and propose it to the project), and adds Tone: a low cut and three broad bands, with a low cut suggested for rumble. Adds this changelog, thanks to @jwalith4418-Mj.

Details:

- **Show more noise candidates.** The Noises tab lists the 15 likeliest, then **Show 15 more** adds the next ones; how many come first is a default. It also says how to repair a sound that isn't listed (#61).
- **Adjust a repair.** Each repair card has an **Adjust** section: the frequency range it works in, its strength, the fade at each edge, which side it compares with, and clamp or fill. **Reset** puts it back to its preset (#62).
- **Your own repair presets.** **Save as repair preset…** keeps an adjusted repair's values under a name for every recording; **Propose to Hallnotes** opens a filled-in GitHub issue to suggest one for everyone (#63).
- **Tone.** A low cut (off, 40, 60 or 80 Hz) and Low, Middle and High from -6 to +6 dB in the Sound profile box, flat by default, with a **Flat** button. A 40 Hz low cut is suggested for a recording with a lot of rumble below the music (#58).
- **This changelog** (#50), thanks to @jwalith4418-Mj.

**Mastering output.** Identical with the same settings, since Tone is flat by default; only repairs you adjust change. A new project of a recording with a lot of rumble gets a 40 Hz low cut suggested.

## [0.6.5](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.6.5) · 2026-12-22

Shows what a long render is doing, lets you hear what the repairs and room reduction remove, and adds a 32-bit float master and a cleaned WAV for a DAW. Shows the running version in Help, thanks to @osamaPY.

**Mastering output.** Identical with the same settings. The new files are written only when you tick them.

## [0.6.4](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.6.4) · 2026-12-21

Clarifies the mastering workflow, flags mono and multichannel input, and reports export peaks.

**Mastering output.** 24-bit output is unchanged. CD WAV and MP3 peaks can be lower when they previously exceeded the ceiling.

## [0.6.3](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.6.3) · 2026-12-21

Rewords and reorganizes the five mastering steps for new users.

**Mastering output.** Identical with the same settings.

## [0.6.2](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.6.2) · 2026-12-21

Fixes repairs near either end of a recording, including with the Aggressive preset. A repair with no sound beside it now says so instead of failing, thanks to @AbuSufian777.

**Mastering output.** Existing working repairs are unchanged. Edge repairs that previously failed can now render.

## [0.6.1](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.6.1) · 2026-12-19

Fixes invalid room-reduction audio in some recordings and refreshes cached reduction on the next render.

**Mastering output.** Recordings with digital silence and no chosen noise region, or above 96 kHz, can sound different. Other masters are unchanged.

## [0.6.0](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.6.0) · 2026-12-19

Lets users drag repairs on the waveform and select the sound profiles they want to compare. Thanks to @iannini25 for dragging edges, choosing profiles, the ffmpeg check, and the Windows and Python 3.10 tests, and to @Song-d-s for removing an unused preference.

**Mastering output.** Identical with the same settings.

## [0.5.0](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.5.0) · 2026-12-18

Adds a dismissible workflow strip linking each mastering step to the relevant controls.

**Mastering output.** Identical with the same settings.

## [0.4.0](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.4.0) · 2026-12-04

Adds built-in and custom sound profiles and lets users clear cached preview variants.

**Mastering output.** Choosing a different sound profile can change the result. The release notes do not claim bit-for-bit parity.

## [0.3.2](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.3.2) · 2026-12-04

Signs and notarizes the macOS app and pins telemetry below the version that broke server requests.

**Mastering output.** The release notes list installation and dependency fixes without a mastering change.

## [0.3.1](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.3.1) · 2026-12-04

Ships the first downloadable macOS app with bundled ffmpeg.

**Mastering output.** Reference renders match the previous ffmpeg build to within one least significant bit.

## [0.3.0](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.3.0) · 2026-12-04

Adds a standalone macOS app build and keeps manual settings in the recommendation workflow.

**Mastering output.** Existing projects open unchanged. The release notes do not specify render parity.

## [0.2.0](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.2.0) · 2026-12-03

Adds autosaved recording projects and audible repair previews. Fixes increasingly early noise markers on long recordings.

**Mastering output.** Changes music boundaries and applause handling, so exports can differ.
