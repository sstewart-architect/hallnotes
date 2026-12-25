// Hallnotes - mastering live acoustic recordings
// Copyright (C) 2026 Scott Allen Stewart
// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";

// Drawing the waveform. drawWave() redraws everything, on every frame while playing, so it must stay quick.
//
// The picture is made of LAYERS, drawn in order, each by one small function. To add something to the waveform, write a
// function that takes g (below) and put it in LAYERS where it belongs: later layers cover earlier ones. If it needs
// explaining, add it to LEGEND too.

// ---------- colours ----------
// Canvas colours come from the CSS custom properties in style.css, so the waveform follows the theme.
const C = {};
function loadColors() {
  const cs = getComputedStyle(document.documentElement);
  for (const k of ["wave", "music", "applause", "noise", "repair", "accent", "accent-hover", "accent-dim", "text", "muted", "sans", "ok", "bad"])
    C[k] = cs.getPropertyValue(`--${k}`).trim();
}
function rgba(hex, a) {
  const n = parseInt(hex.replace("#", ""), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}

// ---------- tools for the layers ----------
// What every layer gets: g.x(t) is where time t is, and band, line and label draw at times.
function waveTools(ctx, w, H) {
  const x = (t) => timeToX(t, w), outside = (px) => px < 0 || px > w;
  return {
    ctx, w, H, x, outside,
    band(a, b, col) {   // a coloured region from time a to b
      const x0 = x(a), x1 = x(b); if (x1 < 0 || x0 > w) return;
      ctx.fillStyle = col; ctx.fillRect(x0, 0, Math.max(1, x1 - x0), H);
    },
    line(t, col, dash = []) {   // a vertical line
      const px = x(t); if (outside(px)) return;
      ctx.strokeStyle = col; ctx.setLineDash(dash);
      ctx.beginPath(); ctx.moveTo(px + .5, 0); ctx.lineTo(px + .5, H); ctx.stroke(); ctx.setLineDash([]);
    },
    label(t, col, y) {   // the time, written beside a line
      const px = x(t); if (outside(px)) return;
      const s = fmt(t); ctx.font = `11px ${C.sans}`;
      const tw = ctx.measureText(s).width + 8, lx = px + tw + 4 > w ? px - tw - 3 : px + 3;
      ctx.fillStyle = "rgba(0,0,0,.6)"; ctx.fillRect(lx, y, tw, 16);
      ctx.fillStyle = col; ctx.fillText(s, lx + 4, y + 12);
    },
  };
}

// ---------- layers ----------
function drawApplause(g) { (S.a.applause || []).forEach(([a, b]) => g.band(a, b, rgba(C.applause, .16))); }
function drawCuts(g) {   // darkened: not in the master
  const tr = effTrim(S.cfg);
  if (!tr) return;
  g.band(0, tr[0] || 0, "rgba(0,0,0,.5)");
  if (tr[1]) g.band(tr[1], S.a.duration, "rgba(0,0,0,.5)");
}
function drawNoiseSample(g) {
  const region = S.cfg.noise_region;
  if (!region) return;
  g.band(region[0], region[1], rgba(C.noise, .32));
  drawEdges(g, region, C.noise, { kind: "noise" });
}
// Repairs, each with its number from the Repairs tab in a tag at the top ("2+3" for repairs on the same span), so
// overlapping ones can be told apart. S.hiRepair (a card or tag under the mouse) is drawn stronger and the others
// fainter. W.tags keeps where each tag is, for wave-mouse.js.
function drawRepairs(g) {
  const reps = S.cfg.repairs || [], hi = S.hiRepair;
  reps.forEach((r, ri) => (r.events || []).forEach((ev, ei) => {
    const a = r.enabled === false ? .15 : .45;
    g.band(ev[0], ev[1], rgba(C.repair, hi == null ? a : hi === ri ? .75 : a / 3));
    drawEdges(g, ev, C.repair, { kind: "repair", ri, ei });
  }));
  drawRepairTags(g, reps, hi);
}
function drawRepairTags(g, reps, hi) {
  const spans = new Map();
  reps.forEach((r, ri) => (r.events || []).forEach((ev) => {
    const k = `${ev[0]}|${ev[1]}`;
    if (!spans.has(k)) spans.set(k, { t: ev[0], ris: [] });
    if (!spans.get(k).ris.includes(ri)) spans.get(k).ris.push(ri);
  }));
  const ctx = g.ctx, rows = [];
  ctx.font = `bold 11px ${C.sans}`;
  W.tags = [];
  [...spans.values()].sort((p, q) => p.t - q.t).forEach(({ t, ris }) => {
    const px = g.x(t); if (px > g.w) return;
    const s = ris.map((ri) => ri + 1).join("+"), tw = ctx.measureText(s).width + 8, x0 = Math.max(0, px + 2), x1 = x0 + tw;
    let row = rows.findIndex((end) => end < x0);   // the first row where this tag fits beside the one before
    if (row < 0) { row = rows.length; rows.push(0); }
    rows[row] = x1 + 2;
    const y0 = 2 + row * 17, on = ris.includes(hi);
    ctx.fillStyle = on ? rgba(C.repair, .95) : "rgba(0,0,0,.65)"; ctx.fillRect(x0, y0, tw, 15);
    ctx.fillStyle = on ? "#000" : C.repair; ctx.fillText(s, x0 + 4, y0 + 11);
    W.tags.push({ x0, x1, y0, y1: y0 + 15, ris });
  });
}
// The lines at a region's edges, only while they can be dragged (see wave-mouse.js). region says which one it is, as
// hitRegionEdge() does.
function drawEdges(g, pair, col, region) {
  if (!edgesShown(pair)) return;
  const on = W.edgeDrag || W.edgeHover, same = on && on.kind === region.kind && on.ri === region.ri && on.ei === region.ei;
  pair.forEach((t, edge) => {
    const x = g.x(t), active = same && on.edge === edge; if (g.outside(x)) return;
    g.ctx.fillStyle = col;
    g.ctx.fillRect(x - (active ? 1.5 : 0.5), 0, active ? 3 : 1.5, g.H);
  });
}
// The waveform: the lowest and highest sample in each column, of the mono mix, or with Stereo ticked (and a stereo
// recording) the left channel in the top half and the right in the bottom half.
const stereoShown = () => !!(S.ui && S.ui.stereo_wave && S.a && S.a.peaks && S.a.peaks.ch);
function drawPeaks(g) {
  const [v0, v1] = S.view;
  const P = detailCovers() ? S.detail : Object.assign({ t0: 0 }, S.a.peaks);
  scheduleDetail(g.w);
  if (stereoShown() && P.ch) {
    drawPeakRow(g, P, P.ch[0], g.H / 4, g.H / 4, v0, v1);
    drawPeakRow(g, P, P.ch[1], g.H * 3 / 4, g.H / 4, v0, v1);
    const ctx = g.ctx;
    ctx.fillStyle = rgba(C.muted, .5); ctx.fillRect(0, Math.round(g.H / 2), g.w, 1);
    ctx.font = `11px ${C.sans}`; ctx.fillStyle = C.muted;
    ctx.fillText("L", 4, g.H / 2 - 5); ctx.fillText("R", 4, g.H / 2 + 14);   // either side of the line between them
  } else drawPeakRow(g, P, P, g.H / 2, g.H / 2, v0, v1);
}
// One waveform around height mid, reaching half (pixels) at full scale.
function drawPeakRow(g, P, D, mid, half, v0, v1) {
  g.ctx.fillStyle = C.wave;
  const i0 = Math.max(0, Math.floor((v0 - P.t0) / P.dt)), i1 = Math.min(D.max.length, Math.ceil((v1 - P.t0) / P.dt));
  const step = Math.max(1, Math.floor((i1 - i0) / g.w));
  for (let i = i0; i < i1; i += step) {
    let mn = 1, mx = -1;
    for (let j = i; j < Math.min(i + step, i1); j++) { mn = Math.min(mn, D.min[j]); mx = Math.max(mx, D.max[j]); }
    g.ctx.fillRect(g.x(P.t0 + i * P.dt), mid - mx * half * 0.95, Math.max(1, g.w / ((i1 - i0) / step)), Math.max(1, (mx - mn) * half * 0.95));
  }
}
function drawTimes(g) {   // the times set for the piece
  const c = S.cfg;
  if (c.music) { g.line(c.music[0], C.music); g.line(c.music[1], C.music); }
  if (c.opening) g.line(c.opening.end, C.noise, [4, 4]);
  if (c.duck) g.line(c.duck[1], C.applause, [2, 3]);   // where it's fully down
  if (c.fade_out) g.line(c.fade_out[0], C.applause);
}
function drawCandidates(g) {   // a triangle at the top for each possible noise
  (S.a.noise_candidates || []).forEach((n) => {
    const x = g.x((n.t0 + n.t1) / 2), ctx = g.ctx; if (g.outside(x)) return;
    ctx.fillStyle = n === S.hlCand ? C.text : isFalse(n) ? C.bad : hasRepair(n) ? C.ok : (n.at_loud_peak ? C["accent-dim"] : C["accent-hover"]);
    ctx.beginPath(); ctx.moveTo(x, 2); ctx.lineTo(x - 5, 12); ctx.lineTo(x + 5, 12); ctx.fill();
  });
}
function drawSelection(g) { if (S.sel) g.band(S.sel[0], S.sel[1], rgba(C.text, .1)); }
function drawPlayheads(g) {
  const pl = $("#player"), ph = playheadTime();
  // a variant's (preview time -> RAW time)
  if (S.excerpt && S.active >= 0 && (!pl.paused || pl.currentTime > 0)) g.line(S.excerpt[0] + pl.currentTime, C.text);
  // the original's (also when paused, so you can stop on a moment and set a marker there)
  if (ph != null) { g.line(ph, C.text); g.label(ph, C.text, 4); }
  // the time under the mouse
  if (S.hover != null && W.drag == null) { g.line(S.hover, rgba(C.text, .35)); g.label(S.hover, C.muted, ph != null ? 24 : 4); }
}
function drawRuler(g) {   // times along the bottom
  const ctx = g.ctx, [v0, v1] = S.view, span = v1 - v0;
  const every = [1, 2, 5, 10, 15, 30, 60, 120].find((s) => span / s < 12) || 300;
  ctx.fillStyle = C.muted; ctx.font = `10px ${C.sans}`;
  for (let t = Math.ceil(v0 / every) * every; t < v1; t += every) {
    const x = g.x(t);
    ctx.fillRect(x, g.H - 4, 1, 4); ctx.fillText(fmt(t).replace(/\.\d+$/, ""), x + 3, g.H - 5);
  }
}
const LAYERS = [drawApplause, drawCuts, drawNoiseSample, drawRepairs, drawPeaks, drawTimes, drawCandidates, drawSelection,
  drawPlayheads, drawRuler];

function drawWave() {
  const cv = W.cv, ctx = W.ctx, dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth, H = cv.clientHeight;
  cv.width = w * dpr; cv.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, H);
  updateScroll();
  if (!S.a) return;
  const g = waveTools(ctx, w, H);
  for (const draw of LAYERS) draw(g);
  renderLegend(); updateMarkSource(); drawLane();
}
// Beside the Music start, Music end and Applause duck buttons: where they would take the time from (see markAt).
function updateMarkSource() {
  const ph = playheadTime();
  $("#mark-src").textContent = ph != null ? `Set at the playhead (${fmt(ph)}):`
    : S.sel ? "Set at the selection (start, or end for Music end):" : "Play the original or select, then set:";
}

// ---------- legend ----------
// The colour key, with only what this recording's waveform has.
const LEGEND = [
  ["music", "music", (c) => c.music], ["app", "applause", (c, A) => (A.applause || []).length],
  ["noise", "noise region", (c) => c.noise_region], ["rep", "repair", (c) => (c.repairs || []).length],
  ["cand", "candidate", (c, A) => (A.noise_candidates || []).some((n) => !isFalse(n) && !hasRepair(n))],
  ["fixed", "repair added", (c, A) => (A.noise_candidates || []).some((n) => !isFalse(n) && hasRepair(n))],
  ["false", "false positive", (c, A) => (A.noise_candidates || []).some(isFalse)],
  ["trim", "cut", (c) => effTrim(c)], ["line open", "opening ends", (c) => c.opening],
  ["line duck", "applause duck", (c) => c.duck], ["line fade", "fade-out", (c) => c.fade_out],
];
function renderLegend() {
  const on = LEGEND.filter(([, , has]) => has(S.cfg, S.a)), key = on.map(([k]) => k).join();
  const el = $("#legend");
  if (el.dataset.key === key) return;   // drawWave runs on every frame while playing
  el.dataset.key = key;
  el.replaceChildren(...on.map(([k, label]) => h("span", {}, h("i", { class: `lg ${k}` }), label)));
}
