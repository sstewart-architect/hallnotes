# Changelog

## Unreleased

## [0.6.4](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.6.4) · 2026-12-21

Clarifies the mastering workflow, flags mono and multichannel input, and reports export peaks.

**Mastering output.** 24-bit output is unchanged. CD WAV and MP3 peaks can be lower when they previously exceeded the ceiling.

## [0.6.3](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.6.3) · 2026-12-21

Rewords and reorganizes the five mastering steps for new users.

**Mastering output.** Identical with the same settings.

## [0.6.2](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.6.2) · 2026-12-21

Fixes repairs near either end of a recording, including with the Aggressive preset.

**Mastering output.** Existing working repairs are unchanged. Edge repairs that previously failed can now render.

## [0.6.1](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.6.1) · 2026-12-19

Fixes invalid room-reduction audio in some recordings and refreshes cached reduction on the next render.

**Mastering output.** Recordings with digital silence and no chosen noise region, or above 96 kHz, can sound different. Other masters are unchanged.

## [0.6.0](https://github.com/sstewart-architect/hallnotes/releases/tag/v0.6.0) · 2026-12-19

Lets users drag repairs on the waveform and select the sound profiles they want to compare.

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
