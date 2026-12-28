# Techniques: what worked and what didn't

Lessons from mastering real concert recordings (orchestra, string quintet, chamber ensembles, solo
viola). The presets and recommendation rules in Hallnotes come from these.

## Workflow
1. **Analyze before touching anything.** Check that the file really is the live recording. A MIDI or
   sample-library render has no room noise, highs around -128 dB in the gaps, nothing below the lowest
   instrument and digital silence at the end. A very quiet live room can look similar, though. Signs it's
   live: a non-zero noise floor (±25 LSB), bumps or claps after the last note, an abrupt end. Also check
   for a brick-wall lowpass near 16 kHz, which means a decoded MP3.
2. **Find the noises, then listen.** Measurement misses some things (a cough's voiced lead-in) and flags
   things that aren't noises (pizzicato, extended techniques, bow accents).
3. **Decide from short samples, not full masters.** Compare 20-second variants and render the full piece
   only after you choose. Cut each excerpt from a full-piece render so its loudness and limiting are real.
4. **Verify every repair by measurement**, then listen at the exact time.

## Room noise
- **Didn't work:** per-bin Wiener filtering or spectral gating (noisereduce, decision-directed Wiener).
  Each bin flickers between notes and gaps, which sounds "underwater" with garbled hiss around harmonics.
- **Works:** a slow 1/3-octave band expander. Band gains move smoothly (30 ms attack, 300 ms release),
  so nothing flickers. It adds about 0.05 dB of frame-to-frame wobble, against about 1.5 dB for the
  per-bin method.
  - *Light:* 6 dB, above about 900 Hz only.
  - *Stronger:* 9 dB (6 dB below 900 Hz), reaching ventilation rumble down to about 60 Hz.
  - Take the noise estimate from a room-only stretch if there is one. Otherwise use the quietest moments
    (3rd percentile ×1.5), but not on a source with no room noise, where the quietest moments are music.
- **Very quiet rooms** (around -80 dBFS at master level): compare against no reduction at all. At that
  level the gain is small and any reduction risks the sound.
- **Quiet openings:** run a deeper, slower pass (+3 dB, 0.08/0.8 s) over the opening only. Take its noise
  sample from the opening's own room sound, set the threshold 3 dB above it, and blend back to normal
  before the music swells. If soft harmonics sit close to the noise, use 1.5 dB. Making the main setting
  deeper does almost nothing, because the room level sits right at the noise estimate. Over-estimating
  the noise is what makes the difference.

## Repairs (coughs, knocks, thuds, clicks, breaths, sneezes)
- Run repairs on the RAW audio, before room reduction and reverb. A 2-second hall tail smears a noise
  into the next note.
- **refmode 'max'** keeps anything present before OR after the event, such as a note entering under a crash.
- **Fill vs clamp:** fill copies real background frames (coughs, knocks in quiet passages). Clamp pulls
  bins down to the reference spectrum (noises over held notes).
- **Broadband bursts over a note:** clamp with lowcut 900–1000 Hz, which leaves the pitched content alone.
- **Short clicks:** `thr_db=-60, smooth=(3,5)`. The default smoothing blurs short events.
- **Sniffs and breaths over held notes:** fill only the bins that stand out (thr_db 0), compared with the
  louder side, from about 1.2 kHz up with no top limit (much of a sniff is above 10 kHz). A clamp, which
  turns each bin down frame by frame, warbled; starting at 1.8 or 2.5 kHz left the lower part of breaths.
  Mark about 0.4 s from the sniff's start: the detector marks only its loudest part.
- **Low thuds under music:** apply the repair below about 350 Hz only (`x + lowpass(repaired - x)`). A
  full-band repair also pulled the music above 300 Hz down about 4 dB.
- **Keep pizzicato:** start each repair 30–40 ms after the pluck, and split regions at each pluck.
- **Sneezes have a voiced part** that looks like a note. To tell voice from instrument, check a
  narrowband spectrogram: voice bands are thick and wobbly and glide downward, while instrument partials
  are thin and steady. What finally worked was clamping the whole event to the room, at all frequencies.
- **Noises are longer than they look.** Check from 0.4 s before to 0.5 s after: coughs have voiced
  lead-ins and tails.
- **Reference windows must not touch a note entrance.** Set them by hand when an entrance is close.
- **Merge closely spaced bursts into one region**, unless there's a pluck between them that must stay.
- **Seams:** use 0.03–0.05 s crossfades. 0.02 s left a 7 dB dip.
- **Order matters:** repair neighbouring noises first, because each repair reads the already-repaired audio.

## Level and ending
- Applause is often louder than the music, so the limiter grabs the applause. Duck it 6 dB as it starts
  (ensembles). For a solo instrument it can take -18 dB with a 0.2 s ramp.
- Quiet sources usually reach -19 LUFS with very little limiting, because their top peaks are rare,
  isolated accents.
- Compression (2:1) made quiet passages easier to hear in the car but lifted the room noise. Downward-only
  riding avoids that.
- Isolated 1–2 sample overs at full scale are inaudible, so leave them.

## Website copies
- Put every MP3 a listener can play at similar loudness (-19 LUFS). Limit to -1.6 dBTP before encoding,
  because MP3 encoding adds a few tenths of a dB to the peaks. Measure the decoded MP3.
- Make the website copy from the 24-bit master, not from an MP3. If an old MP3 is the only copy, one
  extra 320k encode with only gain and light limiting is inaudible.
