// Hallnotes - mastering live acoustic recordings
// Copyright (C) 2026 Scott Allen Stewart
// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";

// The waveform's view: which part of the recording is visible, and where a time is on the screen.
//
// S.view is [first, last] visible second. Change it with setView() or zoomAll(), then everything is redrawn.
// Convert between seconds and pixels only with timeToX(), xToTime() and secondsAcross().
// Also here: the scroll bar under the waveform, and fetching a more detailed waveform when zoomed in.

const W = {
  cv: null, ctx: null,   // the canvas and its 2D context
  drag: null,            // selecting: the time where the drag began (wave-mouse.js)
  edgeDrag: null,        // dragging a region's edge (wave-mouse.js)
  edgeHover: null,       // the edge under the mouse, drawn thicker
};

// ---------- seconds and pixels ----------
const waveWidth = () => W.cv.clientWidth;
const timeToX = (t, w = waveWidth()) => ((t - S.view[0]) / (S.view[1] - S.view[0])) * w;
const secondsAcross = (px) => (px / waveWidth()) * (S.view[1] - S.view[0]);
const xToTime = (x) => Math.min(S.a.duration, Math.max(0, S.view[0] + secondsAcross(x)));   // never outside the recording

function setupWaveView() {
  W.cv = $("#wave"); W.ctx = W.cv.getContext("2d");
  loadColors(); setupScroll();
  window.addEventListener("resize", drawWave);
}

// ---------- zooming and moving ----------
// Move or zoom the visible window, kept inside the recording.
function setView(a, b) {
  const D = S.a.duration, span = Math.min(b - a, D);
  if (a < 0) { a = 0; b = span; }
  if (b > D) { b = D; a = D - span; }
  S.view = [a, b]; drawWave();
}
function setupScroll() {
  const bar = $("#wave-scroll"), thumb = bar.querySelector(".thumb");
  let drag = null;
  thumb.addEventListener("pointerdown", (e) => {
    if (!S.a) return; e.preventDefault(); e.stopPropagation();
    thumb.setPointerCapture(e.pointerId); drag = { x: e.clientX, v: S.view.slice() };
    bar.classList.add("dragging");
  });
  thumb.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const dt = ((e.clientX - drag.x) / bar.clientWidth) * S.a.duration;
    setView(drag.v[0] + dt, drag.v[1] + dt);
  });
  const end = () => { drag = null; bar.classList.remove("dragging"); };
  thumb.addEventListener("pointerup", end); thumb.addEventListener("pointercancel", end);
  bar.addEventListener("pointerdown", (e) => {   // click beside the thumb: centre the view there
    if (!S.a || e.target === thumb) return;
    const t = (e.offsetX / bar.clientWidth) * S.a.duration, half = (S.view[1] - S.view[0]) / 2;
    setView(t - half, t + half);
  });
  bar.addEventListener("dblclick", zoomAll);   // see it all
  bar.addEventListener("keydown", (e) => {
    if (!S.a) return;
    const span = S.view[1] - S.view[0];
    const step = { ArrowLeft: -0.1, ArrowRight: 0.1, PageUp: -0.9, PageDown: 0.9 }[e.key];
    if (step) { e.preventDefault(); setView(S.view[0] + step * span, S.view[1] + step * span); }
    else if (e.key === "Home") { e.preventDefault(); setView(0, span); }
    else if (e.key === "End") { e.preventDefault(); setView(S.a.duration - span, S.a.duration); }
  });
}
function updateScroll() {
  const bar = $("#wave-scroll"), thumb = bar.querySelector(".thumb");
  if (!S.a) { bar.classList.add("full"); return; }
  const D = S.a.duration, [v0, v1] = S.view;
  thumb.style.left = `${(v0 / D) * 100}%`;
  thumb.style.width = `${Math.max(((v1 - v0) / D) * 100, 2)}%`;
  bar.classList.toggle("full", v1 - v0 >= D * 0.999);
  bar.setAttribute("aria-valuemin", "0"); bar.setAttribute("aria-valuemax", D.toFixed(1));
  bar.setAttribute("aria-valuenow", v0.toFixed(1));
  bar.setAttribute("aria-valuetext", `${fmt(v0)} to ${fmt(v1)}`);
}
function zoomAll() {
  if (!S.a) return;
  S.view = [0, S.a.duration]; drawWave();
}

// ---------- detail when zoomed in ----------
// Detailed waveform for a zoomed-in view: the overview has 4000 points for the whole file, too coarse to see
// where a note starts. Fetched for the view plus half a view either side, once the view settles.
function detailCovers() {
  const d = S.detail, [v0, v1] = S.view;
  return !!(d && d.path === S.path && d.a <= v0 && d.b >= v1 && d.dt <= (v1 - v0) / (waveWidth() || 1000) * 1.5);
}
function scheduleDetail(w) {
  const [v0, v1] = S.view, span = v1 - v0;
  if (span / S.a.peaks.dt > w * 1.2 || detailCovers()) return;   // the overview is fine here
  clearTimeout(S.detailTimer);
  S.detailTimer = setTimeout(async () => {
    const [u0, u1] = S.view, sp = u1 - u0, a = Math.max(0, u0 - sp / 2), b = Math.min(S.a.duration, u1 + sp / 2);
    const n = Math.ceil(((b - a) / sp) * w), path = S.path;
    try {
      const r = await fetch(`/api/peaks?path=${encodeURIComponent(path)}&a=${a}&b=${b}&n=${n}`);
      if (!r.ok || path !== S.path) return;
      S.detail = Object.assign(await r.json(), { path, a, b }); drawWave();
    } catch (e) { /* keep the overview */ }
  }, 120);
}
