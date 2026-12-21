// Hallnotes - mastering live acoustic recordings
// Copyright (C) 2026 Scott Allen Stewart
// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";

// Playing the original recording, and where the playhead is.
//
// One player (#player) plays everything. What it holds decides how its position becomes a time in the recording:
//   the whole recording, or a clip of it    S.clip = { a, b }: starts at second a
//   a preview variant or its original       S.active >= 0: starts at S.excerpt[0]. See "previews / variants" in app.js
//   a repair's Before or After              S.ab. See "repairs" in app.js

function setupPlayer() {
  const pl = $("#player");
  pl.addEventListener("timeupdate", drawWave);
  // Moving the player's position: the line on the waveform follows (scrolling to it if it's off screen),
  // and playback starts from there.
  pl.addEventListener("seeked", () => {
    if (S.codeSeek && Date.now() - S.codeSeek < 1000) { S.codeSeek = 0; return; }
    const t = rawPlayTime();
    if (t != null && S.a && (t < S.view[0] || t > S.view[1])) { const half = (S.view[1] - S.view[0]) / 2; setView(t - half, t + half); }
    drawWave();
    if (pl.paused && pl.getAttribute("src") && pl.currentTime < pl.duration - 0.05) play(pl);
  });
  pl.addEventListener("play", () => { const tick = () => { drawWave(); if (!pl.paused) requestAnimationFrame(tick); }; tick(); });
  pl.addEventListener("play", renderVariants); pl.addEventListener("pause", renderVariants);
  pl.addEventListener("error", () => {   // say so instead of failing silently
    if (!pl.getAttribute("src")) return;
    if (S.preloading && pl.getAttribute("src") === S.preloading) { S.preloading = null; pl.removeAttribute("src"); renderVariants(); return; }
    const what = S.active >= 0 && S.variants[S.active] ? (S.variants[S.active].original ? "the original" : `variant ${S.variants[S.active].label}`) : "this clip";
    status(`Couldn't load ${what} (the server returned an error). If you just updated Hallnotes, restart hallnotes serve and reload the page.`);
  });
}

// ---------- playing ----------
const recordingUrl = () => `/api/recording?path=${encodeURIComponent(S.path)}`;
// A recording just opened: the player holds all of it, so Play (or Space) plays it from the start. A format the
// browser can't stream leaves the player empty; double-click still plays a minute of it (see playFrom).
function loadOriginal() {
  const pl = $("#player");
  pl.pause(); S.ab = null; S.active = -1; S.clip = { a: 0, b: S.a.duration };
  S.preloading = recordingUrl();
  pl.addEventListener("loadedmetadata", () => { S.preloading = null; }, { once: true });
  pl.src = S.preloading;
}
// Double-click on the waveform: the original plays from there to the end (streamed, so a long recording doesn't
// fill memory), also while a variant was playing.
function playFrom(t) {
  const pl = $("#player");
  S.ab = null; S.active = -1; renderVariants();
  S.clip = { a: 0, b: S.a.duration };   // the playhead and markers use RAW time = currentTime
  const url = recordingUrl();
  S.preloading = null;
  const go = () => { if (pl.getAttribute("src") !== url) return; pl.currentTime = t; play(pl); };   // not the clip played instead
  if (pl.getAttribute("src") === url && pl.readyState >= 1) go();
  else {
    pl.addEventListener("loadedmetadata", go, { once: true });
    pl.addEventListener("error", () => {   // a format the browser can't stream: a minute from there instead
      if (pl.getAttribute("src") === url) playClip(t, Math.min(S.a.duration, t + 60), 0);
    }, { once: true });
    pl.src = url;
  }
  status(`Original from ${fmt(t)}. Double-click elsewhere to jump; Space pauses.`, false, $("#sel-status"));
}
function playClip(a, b, gain) {
  const pl = $("#player");
  S.ab = null;
  S.active = -1; renderVariants();
  S.clip = { a: Math.max(0, a), b };   // so the playhead can be drawn, and markers set at it
  pl.src = `/api/clip?path=${encodeURIComponent(S.path)}&a=${Math.max(0, a)}&b=${b}&gain_db=${gain.toFixed(1)}`;
  pl.play().catch(() => {});
}
function play(pl) {
  // Browsers may block playback that doesn't follow a click (e.g. after a long render): then wait for Play.
  return pl.play().catch((err) => { if (err.name === "NotAllowedError") status("Ready: press Play."); });
}

// ---------- the playhead ----------
// RAW time of whatever the player holds: a variant or original of the shown excerpt, or a clip of the original.
function rawPlayTime() {
  const pl = $("#player");
  if (S.active >= 0 && S.excerpt) return S.excerpt[0] + pl.currentTime;
  return playheadTime();
}
// RAW time of the original's playhead, or null when the original isn't loaded.
function playheadTime() {
  const pl = $("#player");
  if (!S.clip || S.active >= 0 || !/^\/api\/((repair-|removed-)?clip|recording)\b/.test(pl.getAttribute("src") || "") || !(pl.currentTime > 0)) return null;
  return Math.min(S.clip.b, S.clip.a + pl.currentTime);
}
