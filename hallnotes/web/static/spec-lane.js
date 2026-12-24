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
// for every recording (interface.json). The "Stereo" tickbox beside it (the waveform's channels) is handled here too.
//
// The mouse on the lane:
//   drag                      draw a box: a time span and a pitch range (S.box). Its time span becomes the selection,
//                             so Play and Hear what was removed work on it, and Add repair here becomes Repair this box
//                             (a Room clamp repair with its Range set to the box). A drag that is only a few pixels
//                             tall selects time, as on the waveform; a click clears the box.
//   click a repair's number   show its card in the Repairs tab
//   drag a repair's edge      left and right change its times; top and bottom change its Range, on a repair limited
//                             to part of the range (one working on every frequency fills the lane's height)
//   double-click, scroll      play from there, zoom and move, as on the waveform
//
// Every repair is drawn as a box at its times and Range, with the number from its card.

const LANE = {
  cv: null, ctx: null,
  img: null, imgView: null,   // the last picture and the seconds [a, b] it shows
  want: "",                   // the address of the picture asked for last
  timer: 0,
  hover: null,                // {x, y} of the mouse over the lane
  drag: null,                 // a box being drawn: where the press was
  edge: null,                 // a repair's edge being dragged
  boxes: [], tags: [],        // where each repair's box and number are drawn, for the mouse
  tagHover: false,
  LOW: 50, HIGH: 16000,       // must match spectrum.LOW_HZ and lane()'s top_hz
};
const BOX_MIN_PX = 6;         // a drag at least this tall draws a box; a flatter one selects time
const SNAP = 1.03;            // a box edge this near the lane's top or bottom means "no limit" that side

function setupLane() {
  LANE.cv = $("#spec-lane"); LANE.ctx = LANE.cv.getContext("2d");
  $("#spec-toggle").addEventListener("change", (e) => setLaneShown(e.target.checked));
  $("#stereo-toggle").addEventListener("change", (e) => setStereo(e.target.checked));
  const st = $("#stereo-toggle").parentElement; st.dataset.title = st.title;   // its tooltip, for a stereo recording
  LANE.cv.addEventListener("mousedown", pressLane);
  LANE.cv.addEventListener("mousemove", hoverLane);
  LANE.cv.addEventListener("mouseleave", () => {
    LANE.hover = null;
    if (LANE.tagHover) { S.hiRepair = null; LANE.tagHover = false; }
    drawWave();
  });
  window.addEventListener("mousemove", dragLane);
  window.addEventListener("mouseup", releaseLane);
  LANE.cv.addEventListener("wheel", scrollWave, { passive: false });   // zooms and scrolls like the waveform
  LANE.cv.addEventListener("dblclick", (e) => { if (S.a) playFrom(xToTime(e.offsetX)); });
}
const laneShown = () => !(S.ui && S.ui.hide_spectrogram);

// The pitch at a height in the lane, and the height of a pitch (both on the lane's log scale).
const laneTop = () => Math.min(LANE.HIGH, (S.a && S.a.sr ? S.a.sr : 48000) / 2);
const yToHz = (y, H) => LANE.LOW * Math.pow(laneTop() / LANE.LOW, 1 - y / H);
const hzToY = (hz, H) => H * (1 - Math.log(hz / LANE.LOW) / Math.log(laneTop() / LANE.LOW));
const fmtHz = (hz) => hz >= 1000 ? `${(hz / 1000).toFixed(2)} kHz` : `${Math.round(hz)} Hz`;
const lanePos = (e) => { const r = LANE.cv.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
// The box drawn on the lane, while the selection is still its time span (any other selection replaces it).
const laneBox = () => (S.box && S.sel && S.sel[0] === S.box.t0 && S.sel[1] === S.box.t1 ? S.box : null);
// "640–806 Hz", "900 Hz and up", "up to 350 Hz": a range in words.
function rangeText(lo, hi) {
  if (lo && hi) return `${fmtHz(lo).replace(" Hz", "")}–${fmtHz(hi)}`.replace(" kHz–", "–");
  return lo ? `${fmtHz(lo)} and up` : hi ? `up to ${fmtHz(hi)}` : "every frequency";
}

// Called by drawWave() after each redraw of the waveform.
function drawLane() {
  const cv = LANE.cv; if (!cv) return;
  cv.hidden = !laneShown(); $("#spec-toggle").checked = laneShown();
  const st = $("#stereo-toggle"), mono = !!(S.a && S.a.peaks && !S.a.peaks.ch);
  st.checked = !!(S.ui && S.ui.stereo_wave); st.disabled = mono;
  st.parentElement.title = mono ? "This recording has one channel." : st.parentElement.dataset.title;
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

// The repairs, the selection or box, the playhead and pitch marks, and the time and pitch under the mouse.
function drawLaneMarks(ctx, w, H) {
  drawLaneRepairs(ctx, w, H);
  const box = laneBox();
  if (box) {
    const x0 = timeToX(box.t0, w), x1 = timeToX(box.t1, w);
    const y0 = box.hi ? hzToY(box.hi, H) : 0, y1 = box.lo ? hzToY(box.lo, H) : H;
    ctx.fillStyle = "rgba(255,255,255,.14)"; ctx.fillRect(x0, y0, x1 - x0, y1 - y0);
    ctx.strokeStyle = "#fff"; ctx.lineWidth = 1; ctx.setLineDash([4, 3]);
    ctx.strokeRect(Math.round(x0) + .5, Math.round(y0) + .5, Math.round(x1 - x0) - 1, Math.round(y1 - y0) - 1);
    ctx.setLineDash([]);
    ctx.font = "11px system-ui, sans-serif"; ctx.textBaseline = "middle";
    const t = rangeText(box.lo, box.hi), tw = ctx.measureText(t).width + 10;
    const lx = Math.min(Math.max(0, x0), w - tw), ly = y0 > 18 ? y0 - 9 : Math.min(H - 9, y1 + 9);
    ctx.fillStyle = "rgba(0,0,0,.75)"; ctx.fillRect(lx, ly - 8, tw, 16);
    ctx.fillStyle = "#fff"; ctx.fillText(t, lx + 5, ly);
  } else if (S.sel) {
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
  const label = `${fmt(xToTime(m.x))} · ${fmtHz(yToHz(m.y, H))}`;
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
function resetLane() { LANE.img = null; LANE.imgView = null; LANE.want = ""; S.box = null; }

// Stereo (the waveform's left and right channels, wave-draw.js), remembered like the spectrogram.
async function setStereo(on) {
  S.ui.stereo_wave = on; drawWave();
  try { S.ui = await api("/api/ui", { ...S.ui, stereo_wave: on }, "PUT"); }
  catch (e) { status("Couldn't remember that for next time: " + e.message); }
}
async function setLaneShown(show) {
  S.ui.hide_spectrogram = !show; drawLane();
  try { S.ui = await api("/api/ui", { ...S.ui, hide_spectrogram: !show }, "PUT"); }
  catch (e) { status("Couldn't remember that for next time: " + e.message); }
}

// ---------- repairs on the lane ----------
// One box per repair and event, at its times and Range: from its Range's bottom to its top, or the lane's whole
// height for a repair that works on every frequency. While a Range edge is dragged, the box follows the mouse.
function repairBoxes(w, H) {
  const out = [];
  ((S.cfg && S.cfg.repairs) || []).forEach((r, ri) => {
    const drag = LANE.edge && LANE.edge.ri === ri && LANE.edge.range;
    const rg = drag || repairRange(r) || { lo: null, hi: null };
    const y0 = rg.hi ? hzToY(Math.min(rg.hi, laneTop()), H) : 0, y1 = rg.lo ? hzToY(Math.max(rg.lo, LANE.LOW), H) : H;
    (r.events || []).forEach((ev, ei) => out.push({ ri, ei, ev, x0: timeToX(ev[0], w), x1: timeToX(ev[1], w), y0, y1,
      ranged: !!(rg.lo || rg.hi), off: r.enabled === false }));
  });
  return out;
}
// Drawn stronger for the repair whose card (or number) is under the mouse, fainter for the others, as on the
// waveform. Numbers sit inside each box's top-left corner (above a thin one); boxes on the same span and range share
// one ("2+3").
function drawLaneRepairs(ctx, w, H) {
  LANE.boxes = repairBoxes(w, H); LANE.tags = [];
  const hi = S.hiRepair, groups = new Map();
  for (const b of LANE.boxes) {
    if (b.x1 < 0 || b.x0 > w) continue;
    const on = hi === b.ri, faint = (hi != null && !on) || b.off;
    ctx.fillStyle = rgba(C.repair, on ? .2 : faint ? .04 : .1); ctx.fillRect(b.x0, b.y0, b.x1 - b.x0, b.y1 - b.y0);
    ctx.strokeStyle = rgba(C.repair, on ? 1 : faint ? .35 : .8); ctx.lineWidth = on ? 2 : 1;
    ctx.strokeRect(Math.round(b.x0) + .5, Math.round(b.y0) + .5, Math.max(1, Math.round(b.x1 - b.x0) - 1), Math.max(1, Math.round(b.y1 - b.y0) - 1));
    const k = `${b.ev[0]}|${b.ev[1]}|${Math.round(b.y0)}|${Math.round(b.y1)}`;
    if (!groups.has(k)) groups.set(k, { b, ris: [] });
    if (!groups.get(k).ris.includes(b.ri)) groups.get(k).ris.push(b.ri);
  }
  ctx.font = `bold 11px ${C.sans || "system-ui, sans-serif"}`; ctx.textBaseline = "alphabetic";
  for (const { b, ris } of groups.values()) {
    const s = ris.map((ri) => ri + 1).join("+"), tw = ctx.measureText(s).width + 8;
    const x0 = Math.max(0, b.x0 + 2);
    let y0 = b.y1 - b.y0 >= 19 ? b.y0 + 2 : b.y0 - 17;   // inside the corner, or above a box too thin to hold it
    y0 = Math.max(0, Math.min(H - 15, y0));
    while (LANE.tags.some((t) => t.x0 < x0 + tw && x0 < t.x1 && t.y0 < y0 + 15 && y0 < t.y1)) y0 += 17;   // beside another
    const on = ris.includes(hi);
    ctx.fillStyle = on ? rgba(C.repair, .95) : "rgba(0,0,0,.7)"; ctx.fillRect(x0, y0, tw, 15);
    ctx.fillStyle = on ? "#000" : C.repair; ctx.fillText(s, x0 + 4, y0 + 11);
    LANE.tags.push({ x0, x1: x0 + tw, y0, y1: y0 + 15, ris });
  }
}
const laneTagAt = (x, y) => LANE.tags.find((t) => x >= t.x0 && x <= t.x1 && y >= t.y0 && y <= t.y1) || null;
// The nearest repair edge within reach, or null: { b (its box), edge: "t0" | "t1" | "lo" | "hi" }. As on the waveform
// (wave-mouse.js EDGE_*), only boxes wide enough on screen have draggable edges; top and bottom only on a repair
// limited to part of the range, and only where the box is at least 6 px tall (the nearer edge wins).
function laneEdgeAt(x, y) {
  let best = null, dist = EDGE_PX;
  for (const b of LANE.boxes) {
    if (b.x1 - b.x0 < EDGE_MIN_W) continue;
    const inY = y >= b.y0 - EDGE_PX && y <= b.y1 + EDGE_PX, inX = x >= b.x0 - EDGE_PX && x <= b.x1 + EDGE_PX;
    const near = [];
    if (inY) near.push(["t0", Math.abs(x - b.x0)], ["t1", Math.abs(x - b.x1)]);
    if (b.ranged && inX && b.y1 - b.y0 >= 6) near.push(["hi", Math.abs(y - b.y0)], ["lo", Math.abs(y - b.y1)]);
    for (const [edge, d] of near) if (d < dist) { dist = d; best = { b, edge }; }
  }
  return best;
}

// ---------- the mouse on the lane ----------
function pressLane(e) {
  if (!S.a || e.button !== 0) return;
  e.preventDefault();   // no text selection while dragging
  const { x, y } = lanePos(e), H = LANE.cv.clientHeight;
  const tag = laneTagAt(x, y);
  if (tag) { focusRepair(tag.ris[0]); return; }
  const hit = laneEdgeAt(x, y);
  if (hit) {
    const r = S.cfg.repairs[hit.b.ri], ev = r.events[hit.b.ei];
    LANE.edge = { ri: hit.b.ri, ei: hit.b.ei, edge: hit.edge, x0: x, y0: y, moved: false,
      from: hit.edge === "t1" ? ev[1] : ev[0], range: null, start: Object.assign({ lo: null, hi: null }, repairRange(r)) };
    return;
  }
  LANE.drag = { x, y, t: xToTime(x), hz: yToHz(Math.max(0, Math.min(H, y)), H), moved: false };
}
function hoverLane(e) {
  if (!S.a) return;
  const { x, y } = lanePos(e);
  LANE.hover = { x, y };
  if (!LANE.drag && !LANE.edge) {
    const tag = laneTagAt(x, y), hit = tag ? null : laneEdgeAt(x, y);
    if (tag || LANE.tagHover) { S.hiRepair = tag ? tag.ris[0] : null; LANE.tagHover = !!tag; drawWave(); }
    LANE.cv.style.cursor = tag ? "pointer" : hit ? (hit.edge[0] === "t" ? "ew-resize" : "ns-resize") : "";
  }
  drawLane();
}
function dragLane(e) {
  if (!LANE.drag && !LANE.edge) return;
  const { x, y } = lanePos(e), H = LANE.cv.clientHeight, yc = Math.max(0, Math.min(H, y));
  if (LANE.edge) { moveLaneEdge(x, yc, H); return; }
  const d = LANE.drag;
  if (!d.moved && Math.abs(x - d.x) < EDGE_MOVE_PX && Math.abs(y - d.y) < EDGE_MOVE_PX) return;
  d.moved = true;
  const t = xToTime(x);
  S.sel = [Math.min(d.t, t), Math.max(d.t, t)];
  S.box = null;
  if (Math.abs(yc - d.y) >= BOX_MIN_PX) {
    const a = yToHz(yc, H), lo = Math.min(a, d.hz), hi = Math.max(a, d.hz);
    const box = { t0: S.sel[0], t1: S.sel[1], lo: lo <= LANE.LOW * SNAP ? null : Math.round(lo),
      hi: hi >= laneTop() / SNAP ? null : Math.round(hi) };
    if (box.lo || box.hi) S.box = box;   // from bottom to top is just a time selection
  }
  updateSel(); drawWave();
}
// Times move by the distance dragged, as on the waveform; a Range edge goes to the pitch under the mouse, staying at
// least 10% from the other edge. Near the lane's top or bottom it means "no limit" that side.
function moveLaneEdge(x, y, H) {
  const d = LANE.edge, r = S.cfg.repairs[d.ri];
  if (!r) return;
  if (!d.moved && Math.abs(x - d.x0) < EDGE_MOVE_PX && Math.abs(y - d.y0) < EDGE_MOVE_PX) return;
  d.moved = true;
  if (d.edge === "t0" || d.edge === "t1") {
    const pair = r.events[d.ei], t = r3(d.from + secondsAcross(x - d.x0));
    if (d.edge === "t0") pair[0] = Math.max(0, Math.min(t, r3(pair[1] - EDGE_MIN_GAP)));
    else pair[1] = Math.min(r3(S.a.duration), Math.max(t, r3(pair[0] + EDGE_MIN_GAP)));
  } else {
    const hz = yToHz(y, H), rg = d.range = Object.assign({}, d.range || d.start);
    if (d.edge === "hi") rg.hi = hz >= laneTop() / SNAP ? null : Math.round(Math.max(hz, (rg.lo || LANE.LOW) * 1.1));
    else rg.lo = hz <= LANE.LOW * SNAP ? null : Math.round(Math.min(hz, (rg.hi || laneTop()) / 1.1));
  }
  drawWave();
}
function releaseLane() {
  if (LANE.edge) {
    const d = LANE.edge;
    LANE.edge = null;
    if (d.moved && d.range) adjustRepairTo(d.ri, { lowcut: d.range.lo || 20, below_hz: d.range.hi || null });
    else if (d.moved) refresh();
    else drawWave();
    return;
  }
  if (!LANE.drag) return;
  const d = LANE.drag;
  LANE.drag = null;
  if (!d.moved) S.box = null;   // a click clears the box (the selection stays)
  updateSel(); drawWave();
}
// Repair this box: a Room clamp repair (it compares with the louder side, so notes entering under the noise are kept)
// at the box's times, with its Range set to the box, as if set in Adjust. Returns the repair.
function repairBox(b) {
  const r = addRepair(b.t0, b.t1, "room_clamp");
  adjustRepairTo(S.cfg.repairs.indexOf(r), { lowcut: b.lo || 20, below_hz: b.hi || null });
  S.box = null;
  updateSel();
  return r;
}
