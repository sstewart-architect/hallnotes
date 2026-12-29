// Hallnotes - mastering live acoustic recordings
// Copyright (C) 2026 Scott Allen Stewart
// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";

// The mouse on the waveform:
//   drag                      select a passage (S.sel, [start, end] in seconds)
//   click a noise's triangle  hear that noise candidate
//   click                     select 20 seconds
//   click a repair's number   show its card in the Repairs tab
//   double-click              play the original from there
//   drag a region's edge      change where the noise sample or a repair starts or ends
//   scroll, Shift+scroll      zoom, move
//
// A press starts either an edge drag (W.edgeDrag) or a selection (W.drag). Moving and letting go are listened for on
// the window, so a drag that leaves the waveform carries on.

function setupWaveMouse() {
  W.cv.addEventListener("mousedown", pressWave);
  W.cv.addEventListener("mousemove", hoverWave);
  W.cv.addEventListener("mouseleave", leaveWave);
  W.cv.addEventListener("wheel", scrollWave, { passive: false });
  W.cv.addEventListener("dblclick", (e) => { if (S.a) playFrom(xToTime(mouseX(e))); });
  window.addEventListener("mousemove", dragWave);
  window.addEventListener("mouseup", releaseWave);
}
const mouseX = (e) => e.clientX - W.cv.getBoundingClientRect().left;   // works outside the waveform too

// A repair's number tag at the top of the waveform (wave-draw.js drawRepairTags) under the mouse, or null.
const mouseY = (e) => e.clientY - W.cv.getBoundingClientRect().top;
function hitTag(e) {
  const x = mouseX(e), y = mouseY(e);
  return (W.tags || []).find((t) => x >= t.x0 && x <= t.x1 && y >= t.y0 && y <= t.y1) || null;
}
// The noise candidate whose triangle (wave-draw.js drawCandidates, the top 14 px) is under the mouse, or null. The
// triangle is 10 px wide; a little more counts, so it is easy to hit.
const MARKER_PX = 7;
function hitMarker(e) {
  if (mouseY(e) > 14) return null;
  const x = mouseX(e);
  let best = null, bd = MARKER_PX;
  for (const c of S.a.noise_candidates || []) {
    const d = Math.abs(timeToX((c.t0 + c.t1) / 2) - x);
    if (d <= bd) { best = c; bd = d; }
  }
  return best;
}
// A press that moves less than this many pixels before it is let go is a click, not a selection. In seconds, a fixed
// amount was under one pixel when zoomed out, so the smallest movement made a selection.
const CLICK_PX = 4;
function pressWave(e) {
  if (!S.a) return;
  const tag = hitTag(e);
  if (tag) { focusRepair(tag.ris[0]); return; }   // a click on a number: its card in the Repairs tab
  const mark = hitMarker(e);
  if (mark) { auditionCandidate(mark, true); S.sel = null; updateSel(); drawWave(); return; }   // a noise's triangle: hear it
  const x = mouseX(e), hit = hitRegionEdge(x);
  if (hit) W.edgeDrag = { ...hit, x0: x, from: regionPair(hit)[hit.edge], moved: false };
  else startSelecting(xToTime(x));
}
function hoverWave(e) {
  if (!S.a || W.drag != null || W.edgeDrag) return;
  const tag = hitTag(e), mark = tag ? null : hitMarker(e);
  if (tag || W.tagHover) { S.hiRepair = tag ? tag.ris[0] : null; W.tagHover = !!tag; }
  const x = mouseX(e), hit = tag || mark ? null : hitRegionEdge(x);
  W.edgeHover = hit;
  W.cv.style.cursor = tag || mark ? "pointer" : hit ? "ew-resize" : "";
  S.hover = hit ? null : xToTime(x);
  drawWave();
}
function leaveWave() {
  S.hover = null; W.edgeHover = null;
  if (!W.edgeDrag) W.cv.style.cursor = "";
  drawWave();
}
function dragWave(e) {
  if (W.edgeDrag) { moveEdge(mouseX(e)); return; }
  if (W.drag == null) return;
  const t = xToTime(mouseX(e));   // past either end stops at 0 or the end
  S.sel = [Math.min(W.drag, t), Math.max(W.drag, t)]; drawWave();
}
function releaseWave() {
  if (W.edgeDrag) {
    const d = W.edgeDrag;
    W.edgeDrag = null; W.edgeHover = null; W.cv.style.cursor = "";
    if (d.moved) { refresh(); return; }
    startSelecting(xToTime(d.x0));   // not dragged: a click like any other
  }
  if (W.drag == null) return;
  W.drag = null;
  if (S.sel && timeToX(S.sel[1]) - timeToX(S.sel[0]) < CLICK_PX) clickWave(S.sel[0]);
  updateSel(); drawWave();
}
function clickWave(t) {
  const c = (S.a.noise_candidates || []).find((c) => Math.abs((c.t0 + c.t1) / 2 - t) < (S.view[1] - S.view[0]) / 150);
  if (c) { auditionCandidate(c); S.sel = null; }
  else S.sel = [t, Math.min(S.a.duration, t + 20)];
}
function scrollWave(e) {
  if (!S.a) return; e.preventDefault();
  if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {   // sideways: move through the recording
    const d = secondsAcross(e.deltaX || e.deltaY);
    setView(S.view[0] + d, S.view[1] + d); return;
  }
  const t = xToTime(e.offsetX), k = e.deltaY > 0 ? 1.25 : 0.8;   // the time under the mouse stays there
  const a = t - (t - S.view[0]) * k, b = t + (S.view[1] - t) * k;
  if (b - a < 0.05) return;   // down to 50 ms across, to find where a note or the applause starts
  S.view = [Math.max(0, a), Math.min(S.a.duration, b)]; drawWave();
}

// ---------- selection ----------
function startSelecting(t) { W.drag = t; S.sel = [t, t]; }
function selectAll() {
  if (!S.a) return;
  S.sel = [0, S.a.duration]; updateSel(); drawWave();
}
// The text above the waveform, and the buttons that need a selection.
function updateSel() {
  const on = !!S.sel;
  ["#btn-preview", "#btn-orig", "#btn-noise", "#btn-repair", "#btn-compare", "#btn-halls", "#btn-removed"].forEach((b) => $(b).disabled = !on);
  $("#btn-selall").disabled = !S.a;
  $("#btn-zoomall").disabled = !S.a;
  ["#mk-start", "#mk-end", "#mk-duck"].forEach((b) => $(b).disabled = !S.a);
  $("#selinfo").classList.toggle("nums", on);
  const box = laneBox();   // a box drawn on the spectrogram (spec-lane.js)
  $("#btn-repair").textContent = box ? "Repair this box" : "Add repair here";
  $("#btn-repair").title = box ? "Add a Room clamp repair at the box's times, working only in its pitch range" : "";
  $("#selinfo").textContent = on ? `Selection ${fmt(S.sel[0])} – ${fmt(S.sel[1])} (${(S.sel[1] - S.sel[0]).toFixed(2)} s, RAW time)` +
    (box ? `, ${rangeText(box.lo, box.hi)}` : "")
    : "Press Play below to hear the whole recording, or double-click the waveform to play from that point. Drag to select. Click a marker to hear a noise candidate. Scroll to zoom, Shift+scroll or drag the bar below to move; Zoom out (or double-click the bar) to see it all.";
}

// ---------- dragging the edges of regions ----------
// Edges of the noise sample and the repairs can be dragged, but only where the region is wide enough on screen to tell
// its two edges apart (zoom in for a short repair), so a click or selection near one never changes it by accident.
const EDGE_PX = 6;         // how near the mouse must be
const EDGE_MIN_W = 18;     // the narrowest region whose edges can be dragged
const EDGE_MOVE_PX = 3;    // moving less than this is still a click
const EDGE_MIN_GAP = 0.02; // seconds: the shortest a region can be made
const edgesShown = ([a, b]) => ((b - a) / (S.view[1] - S.view[0])) * waveWidth() >= EDGE_MIN_W;

// The nearest draggable edge within reach of x, or null: { kind: "noise", edge } or { kind: "repair", ri, ei, edge },
// where edge is 0 for the start and 1 for the end, ri is the repair and ei the event in it.
function hitRegionEdge(x) {
  const w = waveWidth();
  if (!S.a || !S.view || !w) return null;
  let best = null, dist = EDGE_PX;
  const look = (pair, hit) => {
    if (!edgesShown(pair)) return;
    pair.forEach((t, edge) => {
      const ex = timeToX(t, w), d = Math.abs(x - ex);
      if (ex >= 0 && ex <= w && (d < dist || (!best && d === dist))) { dist = d; best = { ...hit, edge }; }
    });
  };
  (S.cfg.repairs || []).forEach((r, ri) => (r.events || []).forEach((ev, ei) => look(ev, { kind: "repair", ri, ei })));
  if (S.cfg.noise_region) look(S.cfg.noise_region, { kind: "noise" });
  return best;
}
// The [start, end] in the settings that a hit belongs to: changing it changes the setting.
function regionPair(hit) {
  if (hit.kind === "noise") return S.cfg.noise_region || null;
  const r = (S.cfg.repairs || [])[hit.ri];
  return r && r.events ? r.events[hit.ei] || null : null;
}
// Moves by the distance dragged, so the edge doesn't jump to the mouse. Start stays before end, inside the recording.
function moveEdge(x) {
  const d = W.edgeDrag, pair = regionPair(d), dx = x - d.x0;
  if (!d.moved && Math.abs(dx) < EDGE_MOVE_PX) return;
  d.moved = true;
  if (!pair) return;
  const t = r3(d.from + secondsAcross(dx));   // to the millisecond, like typed times
  if (d.edge === 0) pair[0] = Math.max(0, Math.min(t, r3(pair[1] - EDGE_MIN_GAP)));
  else pair[1] = Math.min(r3(S.a.duration), Math.max(t, r3(pair[0] + EDGE_MIN_GAP)));
  drawWave();
}
