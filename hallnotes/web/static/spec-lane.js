// Hallnotes - mastering live acoustic recordings
// Copyright (C) 2026 Scott Allen Stewart
// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";

// The spectrogram lane under the waveform: pitch from bottom (50 Hz) to top (16 kHz), each octave the same height,
// brighter where it's louder. Coughs, thuds, hums and beeps that hide in the waveform often show plainly here: a beep
// is a short horizontal line, a click a vertical one, a cough a cloud.
//
// The server draws the part in view (/api/lane, see spectrum.py). While a new picture is on its way, the last one is
// stretched to where its seconds now are, so the lane follows zooming and scrolling at once and sharpens a moment
// later. The mouse over the lane shows the time and pitch under it. "Spectrogram" in the waveform's header hides it,
// for every recording (interface.json).

const LANE = {
  cv: null, ctx: null,
  img: null, imgView: null,   // the last picture and the seconds [a, b] it shows
  want: "",                   // the address of the picture asked for last
  timer: 0,
  hover: null,                // {x, y} of the mouse over the lane
  LOW: 50, HIGH: 16000,       // must match spectrum.LOW_HZ and lane()'s top_hz
};

function setupLane() {
  LANE.cv = $("#spec-lane"); LANE.ctx = LANE.cv.getContext("2d");
  $("#spec-toggle").addEventListener("change", (e) => setLaneShown(e.target.checked));
  LANE.cv.addEventListener("mousemove", (e) => { LANE.hover = { x: e.offsetX, y: e.offsetY }; drawLane(); });
  LANE.cv.addEventListener("mouseleave", () => { LANE.hover = null; drawLane(); });
  LANE.cv.addEventListener("wheel", scrollWave, { passive: false });   // zooms and scrolls like the waveform
  LANE.cv.addEventListener("dblclick", (e) => { if (S.a) playFrom(xToTime(e.offsetX)); });
}
const laneShown = () => !(S.ui && S.ui.hide_spectrogram);

// The pitch at a height in the lane, and the height of a pitch (both on the lane's log scale).
const laneTop = () => Math.min(LANE.HIGH, (S.a && S.a.sr ? S.a.sr : 48000) / 2);
const yToHz = (y, H) => LANE.LOW * Math.pow(laneTop() / LANE.LOW, 1 - y / H);
const hzToY = (hz, H) => H * (1 - Math.log(hz / LANE.LOW) / Math.log(laneTop() / LANE.LOW));

// Called by drawWave() after each redraw of the waveform.
function drawLane() {
  const cv = LANE.cv; if (!cv) return;
  cv.hidden = !laneShown(); $("#spec-toggle").checked = laneShown();
  if (cv.hidden || !S.a) return;
  const dpr = window.devicePixelRatio || 1, w = cv.clientWidth, H = cv.clientHeight;
  if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(H * dpr); }
  const ctx = LANE.ctx; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = "#000004"; ctx.fillRect(0, 0, w, H);
  if (LANE.img && LANE.imgView) {   // the last picture, placed where its seconds are now
    const x0 = timeToX(LANE.imgView[0], w), x1 = timeToX(LANE.imgView[1], w);
    ctx.imageSmoothingEnabled = true; ctx.drawImage(LANE.img, x0, 0, x1 - x0, H);
  }
  drawLaneMarks(ctx, w, H);
  requestLane(w, H, dpr);
}

// The selection, the playhead and pitch marks, and the time and pitch under the mouse.
function drawLaneMarks(ctx, w, H) {
  if (S.sel) {
    const x0 = timeToX(S.sel[0], w), x1 = timeToX(S.sel[1], w);
    ctx.fillStyle = "rgba(255,255,255,.12)"; ctx.fillRect(x0, 0, x1 - x0, H);
    ctx.fillStyle = "rgba(255,255,255,.5)"; ctx.fillRect(Math.round(x0), 0, 1, H); ctx.fillRect(Math.round(x1), 0, 1, H);
  }
  const ph = playheadTime();
  if (ph != null) { ctx.fillStyle = "#fff"; ctx.fillRect(Math.round(timeToX(ph, w)), 0, 1, H); }
  ctx.font = "10px system-ui, sans-serif"; ctx.textBaseline = "middle";
  for (const hz of [100, 200, 500, 1000, 2000, 5000, 10000]) {
    if (hz >= laneTop()) continue;
    const y = hzToY(hz, H);
    const t = hz >= 1000 ? `${hz / 1000}k` : `${hz}`;
    ctx.fillStyle = "rgba(0,0,0,.55)"; ctx.fillRect(0, y - 6, ctx.measureText(t).width + 12, 12);
    ctx.fillStyle = "rgba(255,255,255,.5)"; ctx.fillRect(0, Math.round(y), 4, 1);
    ctx.fillStyle = "rgba(255,255,255,.8)"; ctx.fillText(t, 6, y);
  }
  const m = LANE.hover; if (!m) return;
  ctx.fillStyle = "rgba(255,255,255,.35)"; ctx.fillRect(0, Math.round(m.y), w, 1); ctx.fillRect(Math.round(m.x), 0, 1, H);
  const hz = yToHz(m.y, H), label = `${fmt(xToTime(m.x))} · ${hz >= 1000 ? (hz / 1000).toFixed(2) + " kHz" : Math.round(hz) + " Hz"}`;
  const tw = ctx.measureText(label).width + 10, lx = Math.min(m.x + 8, w - tw), ly = Math.max(m.y - 10, 8);
  ctx.fillStyle = "rgba(0,0,0,.7)"; ctx.fillRect(lx, ly - 8, tw, 16);
  ctx.fillStyle = "#fff"; ctx.fillText(label, lx + 5, ly);
}

// Ask for a sharp picture of the view a moment after it stops moving (so a scroll doesn't send dozens of requests).
function requestLane(w, H, dpr) {
  const [a, b] = S.view, path = S.path;
  const q = `/api/lane?path=${encodeURIComponent(path)}&a=${a.toFixed(4)}&b=${b.toFixed(4)}` +
    `&w=${Math.min(4000, Math.round(w * dpr))}&h=${Math.round(H * dpr)}`;
  if (q === LANE.want) return;
  LANE.want = q; clearTimeout(LANE.timer);
  LANE.timer = setTimeout(() => {
    const img = new Image();
    img.onload = () => { if (LANE.want !== q) return; LANE.img = img; LANE.imgView = [a, b]; drawLane(); };
    img.src = q;
  }, 150);
}

// A new recording: forget the last one's picture.
function resetLane() { LANE.img = null; LANE.imgView = null; LANE.want = ""; }

async function setLaneShown(show) {
  S.ui.hide_spectrogram = !show; drawLane();
  try { S.ui = await api("/api/ui", { ...S.ui, hide_spectrogram: !show }, "PUT"); }
  catch (e) { status("Couldn't remember that for next time: " + e.message); }
}
