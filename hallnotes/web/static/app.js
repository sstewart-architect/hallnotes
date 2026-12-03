// Hallnotes - mastering live acoustic recordings
// Copyright (C) 2026 Scott Allen Stewart
// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";

const $ = (s) => document.querySelector(s);
const S = {
  path: null, a: null, recs: [], cfg: {}, presets: {}, sel: null, view: null,
  variants: [], active: -1, excerpt: null, applied: new Set(), hlCand: null,
  prev: {},        // rec id -> the setting's value before you applied it, restored by "Turn off"
  defaults: {},    // pipeline defaults, from /api/info
};

// ---------- helpers ----------
const fmt = (t) => {
  if (t == null || isNaN(t)) return "–";
  const m = Math.floor(t / 60), s = t - m * 60;
  return `${m}:${s.toFixed(2).padStart(5, "0")}`;
};
const r2 = (x) => Math.round(x * 100) / 100;
const clone = (o) => JSON.parse(JSON.stringify(o));
function status(msg, busy = false) { const el = $("#status"); el.textContent = msg; el.className = busy ? "busy" : ""; }
async function api(url, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(url, opt);
  if (!r.ok) { let m = r.statusText; try { m = (await r.json()).detail || m; } catch (e) {} throw new Error(m); }
  return r.json();
}
async function busy(msg, fn) {
  status(msg, true);
  try { const v = await fn(); status(""); return v; }
  catch (e) { status("Error: " + e.message); console.error(e); }
}
function h(tag, attrs = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "class") el.className = v;
    else if (v !== false && v != null) el.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k != null) el.append(k.nodeType ? k : document.createTextNode(k));
  return el;
}

// ---------- startup ----------
async function init() {
  const info = await api("/api/info");
  S.presets = info.repair_presets;
  S.defaults = info.defaults || {};
  const f = await api("/api/files");
  const sel = $("#file");
  sel.innerHTML = "";
  sel.append(h("option", { value: "" }, `— ${f.files.length} recordings in ${f.root} —`));
  for (const p of f.files) sel.append(h("option", { value: p }, p));
  document.querySelectorAll(".tabs button").forEach((b) => b.onclick = () => showTab(b.dataset.tab));
  $("#analyze").onclick = analyze;
  setupWave();
  $("#btn-preview").onclick = renderPreview;
  $("#btn-orig").onclick = () => playClip(S.sel[0], S.sel[1], 0);
  $("#btn-noise").onclick = () => { S.cfg.noise_region = S.sel.map(r2); refresh(); };
  $("#btn-repair").onclick = () => { addRepair(S.sel[0], S.sel[1], "burst"); showTab("repairs"); };
  $("#btn-music").onclick = () => { S.cfg.music = S.sel.map(r2); refresh(); };
  $("#btn-selall").onclick = selectAll;
  $("#btn-save").onclick = () => busy("Saving…", async () => {
    const r = await api("/api/config", { path: S.path, config: S.cfg }); status("Saved " + r.saved);
  });
  $("#btn-export").onclick = exportFull;
}
function showTab(t) {
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === t));
  document.querySelectorAll(".tab").forEach((d) => d.classList.toggle("on", d.id === "tab-" + t));
}

async function analyze() {
  const path = $("#file").value;
  if (!path) return;
  await busy("Analyzing (loudness, structure, noises)…", async () => {
    const r = await api("/api/analyze", { path });
    S.path = path; S.a = r.analysis; S.recs = r.recommendations; S.applied = new Set(); S.prev = {};
    S.view = [0, S.a.duration]; S.sel = null; S.variants = []; S.active = -1;
    const base = r.saved || r.suggested;
    S.cfg = Object.assign({ title: path.split("/").pop().replace(/\.[^.]+$/, "").replace(/[-_]RAW$/i, ""), artist: "" }, clone(base));
    if (r.saved) status("Loaded your saved settings for this file.");
    else S.recs.forEach((x) => { if (x.setting && x.level === "suggest") S.applied.add(x.id); });
    refresh(); updateSel(); renderVariants(); showTab("recs");
  });
}

function refresh() { renderRecs(); renderSettings(); renderRepairs(); renderNoises(); renderAnalysis(); drawWave(); }

// ---------- waveform ----------
const W = { cv: null, ctx: null, drag: null };
// Canvas colours come from the CSS custom properties in style.css, so the waveform follows the theme.
const C = {};
function loadColors() {
  const cs = getComputedStyle(document.documentElement);
  for (const k of ["wave", "music", "applause", "noise", "repair", "accent", "accent-hover", "accent-dim", "text", "muted", "sans"])
    C[k] = cs.getPropertyValue(`--${k}`).trim();
}
function rgba(hex, a) {
  const n = parseInt(hex.replace("#", ""), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
}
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
function selectAll() {
  if (!S.a) return;
  S.sel = [0, S.a.duration]; updateSel(); drawWave();
}
function setupWave() {
  W.cv = $("#wave"); W.ctx = W.cv.getContext("2d"); loadColors(); setupScroll();
  const x2t = (x) => S.view[0] + (x / W.cv.clientWidth) * (S.view[1] - S.view[0]);
  W.cv.addEventListener("mousedown", (e) => { if (!S.a) return; W.drag = x2t(e.offsetX); S.sel = [W.drag, W.drag]; });
  W.cv.addEventListener("mousemove", (e) => {
    if (W.drag == null) return;
    const t = x2t(e.offsetX); S.sel = [Math.min(W.drag, t), Math.max(W.drag, t)]; drawWave();
  });
  window.addEventListener("mouseup", (e) => {
    if (W.drag == null) return;
    W.drag = null;
    if (S.sel && S.sel[1] - S.sel[0] < 0.05) {  // a click: candidate marker or 20 s selection
      const t = S.sel[0];
      const c = (S.a.noise_candidates || []).find((c) => Math.abs((c.t0 + c.t1) / 2 - t) < (S.view[1] - S.view[0]) / 150);
      if (c) { auditionCandidate(c); S.sel = null; }
      else S.sel = [t, Math.min(S.a.duration, t + 20)];
    }
    updateSel(); drawWave();
  });
  W.cv.addEventListener("wheel", (e) => {
    if (!S.a) return; e.preventDefault();
    if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {   // sideways: move through the recording
      const span = S.view[1] - S.view[0], d = ((e.deltaX || e.deltaY) / W.cv.clientWidth) * span;
      setView(S.view[0] + d, S.view[1] + d); return;
    }
    const t = x2t(e.offsetX), k = e.deltaY > 0 ? 1.25 : 0.8;
    let a = t - (t - S.view[0]) * k, b = t + (S.view[1] - t) * k;
    if (b - a < 0.5) return;
    S.view = [Math.max(0, a), Math.min(S.a.duration, b)]; drawWave();
  }, { passive: false });
  W.cv.addEventListener("dblclick", () => { if (S.a) { S.view = [0, S.a.duration]; drawWave(); } });
  window.addEventListener("resize", drawWave);
  $("#player").addEventListener("timeupdate", drawWave);
}
function updateSel() {
  const on = !!S.sel;
  ["#btn-preview", "#btn-orig", "#btn-noise", "#btn-repair", "#btn-music"].forEach((b) => $(b).disabled = !on);
  $("#btn-selall").disabled = !S.a;
  $("#selinfo").classList.toggle("nums", on);
  $("#selinfo").textContent = on ? `Selection ${fmt(S.sel[0])} – ${fmt(S.sel[1])} (${(S.sel[1] - S.sel[0]).toFixed(2)} s, RAW time)`
    : "Drag on the waveform to select. Click a marker to hear a noise candidate. Scroll to zoom, Shift+scroll or drag the bar below to move, double-click to see it all.";
}
function drawWave() {
  const cv = W.cv, ctx = W.ctx, dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth, H = cv.clientHeight;
  cv.width = w * dpr; cv.height = H * dpr; ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, H);
  updateScroll();
  if (!S.a) return;
  const [v0, v1] = S.view, t2x = (t) => ((t - v0) / (v1 - v0)) * w;
  const band = (a, b, col, y0 = 0, y1 = H) => { const x0 = t2x(a), x1 = t2x(b); if (x1 < 0 || x0 > w) return; ctx.fillStyle = col; ctx.fillRect(x0, y0, Math.max(1, x1 - x0), y1 - y0); };
  const c = S.cfg, A = S.a;
  (A.applause || []).forEach(([a, b]) => band(a, b, rgba(C.applause, .16)));
  if (c.trim) { band(0, c.trim[0] || 0, "rgba(0,0,0,.5)"); if (c.trim[1]) band(c.trim[1], A.duration, "rgba(0,0,0,.5)"); }
  if (c.noise_region) band(c.noise_region[0], c.noise_region[1], rgba(C.noise, .32));
  (c.repairs || []).forEach((r) => (r.events || []).forEach(([a, b]) => band(a, b, r.enabled === false ? rgba(C.repair, .15) : rgba(C.repair, .45))));
  // waveform
  const P = A.peaks, mid = H / 2;
  ctx.fillStyle = C.wave;
  const i0 = Math.max(0, Math.floor(v0 / P.dt)), i1 = Math.min(P.max.length, Math.ceil(v1 / P.dt));
  const step = Math.max(1, Math.floor((i1 - i0) / w));
  for (let i = i0; i < i1; i += step) {
    let mn = 1, mx = -1;
    for (let j = i; j < Math.min(i + step, i1); j++) { mn = Math.min(mn, P.min[j]); mx = Math.max(mx, P.max[j]); }
    const x = t2x(i * P.dt);
    ctx.fillRect(x, mid - mx * mid * 0.95, Math.max(1, w / ((i1 - i0) / step)), Math.max(1, (mx - mn) * mid * 0.95));
  }
  // markers
  const vline = (t, col, dash = []) => { const x = t2x(t); if (x < 0 || x > w) return; ctx.strokeStyle = col; ctx.setLineDash(dash); ctx.beginPath(); ctx.moveTo(x + .5, 0); ctx.lineTo(x + .5, H); ctx.stroke(); ctx.setLineDash([]); };
  if (c.music) { vline(c.music[0], C.music); vline(c.music[1], C.music); }
  if (c.opening) vline(c.opening.end, C.noise, [4, 4]);
  if (c.duck) vline(c.duck[0], C.applause, [2, 3]);
  if (c.fade_out) { vline(c.fade_out[0], C.applause); }
  (A.noise_candidates || []).forEach((n) => {
    const x = t2x((n.t0 + n.t1) / 2); if (x < 0 || x > w) return;
    ctx.fillStyle = n === S.hlCand ? C.text : (n.at_loud_peak ? C["accent-dim"] : C["accent-hover"]);
    ctx.beginPath(); ctx.moveTo(x, 2); ctx.lineTo(x - 5, 12); ctx.lineTo(x + 5, 12); ctx.fill();
  });
  if (S.sel) band(S.sel[0], S.sel[1], rgba(C.text, .1));
  // playhead of the current variant (preview time -> RAW time)
  const pl = $("#player");
  if (S.excerpt && !pl.paused) vline(S.excerpt[0] + pl.currentTime, C.text);
  // time ruler
  ctx.fillStyle = C.muted; ctx.font = `10px ${C.sans}`;
  const span = v1 - v0, ticks = [1, 2, 5, 10, 15, 30, 60, 120].find((s) => span / s < 12) || 300;
  for (let t = Math.ceil(v0 / ticks) * ticks; t < v1; t += ticks) { const x = t2x(t); ctx.fillRect(x, H - 4, 1, 4); ctx.fillText(fmt(t).replace(/\.\d+$/, ""), x + 3, H - 5); }
}

// ---------- recommendations ----------
const NAMES = { trim: "Cut the head", fade_in: "Fade in", noise_region: "Noise sample", denoise: "Room reduction",
  opening: "Opening reduction", widen_db: "Stereo width", reverb_wet_db: "Reverb", air_db: "Air EQ", compress: "Compression",
  target_lufs: "Loudness", duck: "Applause duck", fade_out: "Fade out" };
function valStr(v) {
  if (v === null) return "off";
  if (Array.isArray(v)) return v.map((x) => (x == null ? "end" : typeof x === "number" ? r2(x) : x)).join(" – ");
  if (typeof v === "object") return Object.entries(v).map(([k, x]) => `${k} ${Array.isArray(x) ? x.join("–") : x}`).join(", ");
  return String(v);
}
function renderRecs() {
  const el = $("#tab-recs"); el.innerHTML = "";
  if (!S.a) return;
  const sugg = S.recs.filter((r) => r.setting && r.level === "suggest");
  el.append(h("div", { class: "row", style: "margin-bottom:10px" },
    h("button", { class: "primary", onclick: () => { sugg.forEach(apply); refresh(); } }, "Apply all suggestions"),
    h("span", { class: "muted" }, "Rules from measurements; nothing is applied without you.")));
  for (const r of S.recs) {
    const applied = S.applied.has(r.id);
    let btn = null;
    if (r.setting && !applied) {
      btn = h("button", { class: "small", onclick: () => { apply(r); refresh(); } }, "Apply");
    } else if (r.setting) {
      const back = offValue(r);
      btn = back === undefined
        ? h("button", { class: "small", disabled: true, title: r.setting === "target_lufs"
            ? "Loudness is always applied. Change the target in Settings." : "There is no other value to go back to." }, "Turn off")
        : h("button", { class: "small", title: `Set ${NAMES[r.setting] || r.setting} to ${valStr(back)}`,
            onclick: () => { unapply(r); refresh(); } }, "Turn off");
    }
    el.append(h("div", { class: `rec ${r.level} ${applied ? "applied" : ""}` },
      h("div", { class: "head" },
        h("span", { class: "what" }, r.setting ? NAMES[r.setting] || r.setting : ({ warn: "Check", info: "Note" }[r.level] || "")),
        r.setting ? h("span", { class: "acts" }, h("span", { class: "val" }, valStr(r.value)),
          applied ? h("span", { class: "state" }, "Applied") : null, btn) : null),
      h("p", {}, r.reason)));
  }
}
// What each setting is when its effect is switched off. Loudness has no off state.
const OFF = { trim: null, fade_in: 0, noise_region: null, denoise: null, opening: null, widen_db: 0,
  reverb_wet_db: null, air_db: 0, compress: null, duck: null, fade_out: null };
const same = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
function apply(r) {
  if (!S.applied.has(r.id)) S.prev[r.id] = clone(S.cfg[r.setting] ?? null);
  S.cfg[r.setting] = clone(r.value); S.applied.add(r.id);
}
// The value "Turn off" restores: what you had before applying it, else the effect switched off, else the
// pipeline default. undefined when none of these differs from the recommendation (nothing to turn off).
function offValue(r) {
  const cands = [];
  if (r.id in S.prev) cands.push(S.prev[r.id]);
  if (r.setting in OFF) cands.push(OFF[r.setting]);
  if (r.setting in S.defaults && r.setting !== "target_lufs") cands.push(S.defaults[r.setting]);
  return cands.find((v) => !same(v, r.value));
}
function unapply(r) {
  const v = offValue(r);
  if (v === undefined) return;
  S.cfg[r.setting] = clone(v); S.applied.delete(r.id); delete S.prev[r.id];
}

// ---------- settings ----------
function num(obj, key, idx, stepv = 0.01, opts = {}) {
  const cur = idx == null ? obj[key] : (obj[key] || [])[idx];
  return h("input", { type: "number", step: stepv, value: cur ?? "", placeholder: opts.ph || "", onchange: (e) => {
    const v = e.target.value === "" ? null : parseFloat(e.target.value);
    if (idx == null) obj[key] = v; else { obj[key] = obj[key] || (opts.init ? clone(opts.init) : [null, null]); obj[key][idx] = v; }
    if (opts.after) opts.after(); drawWave();
  } });
}
function toggle(label, on, onChange) {
  return h("label", { class: "chk" }, h("input", { type: "checkbox", checked: on, onchange: (e) => { onChange(e.target.checked); renderSettings(); drawWave(); } }), label);
}
function field(label, ...kids) { return h("div", { class: "field" }, h("label", {}, label), h("div", { class: "inline" }, ...kids)); }
function renderSettings() {
  const el = $("#tab-settings"); el.innerHTML = "";
  if (!S.a) return;
  const c = S.cfg;
  const dn = c.denoise == null ? "off" : typeof c.denoise === "string" ? c.denoise : "custom";
  const rv = c.reverb_wet_db == null ? "off" : c.reverb_wet_db === -12 ? "more" : c.reverb_wet_db === -17 ? "slight" : "custom";
  el.append(...[
    h("h3", {}, "Labels"),
    field("Title", h("input", { type: "text", value: c.title || "", onchange: (e) => c.title = e.target.value })),
    field("Artist", h("input", { type: "text", value: c.artist || "", onchange: (e) => c.artist = e.target.value })),
    h("h3", {}, "Start and end (RAW seconds)"),
    field("Cut head / tail", num(c, "trim", 0, 0.01, { ph: "none" }), num(c, "trim", 1, 0.01, { ph: "end" })),
    field("Fade in (s)", num(c, "fade_in", null, 0.1)),
    field("Music span", num(c, "music", 0), num(c, "music", 1)),
    field("Applause duck", num(c, "duck", 0, 0.01, { init: [null, null, -6] }), num(c, "duck", 1, 0.01, { init: [null, null, -6] }),
      num(c, "duck", 2, 1, { init: [null, null, -6] }), h("span", { class: "muted" }, "dB"),
      c.duck ? h("button", { class: "small", onclick: () => { c.duck = null; refresh(); } }, "none") : null),
    field("Fade out", num(c, "fade_out", 0), num(c, "fade_out", 1, 0.01, { ph: "end" }),
      c.fade_out ? h("button", { class: "small", onclick: () => { c.fade_out = null; refresh(); } }, "none") : null),
    h("h3", {}, "Room noise"),
    field("Reduction", h("select", { onchange: (e) => { c.denoise = e.target.value === "off" ? null : e.target.value; renderSettings(); } },
      ...["off", "light", "stronger"].concat(dn === "custom" ? ["custom"] : []).map((o) => h("option", { value: o, selected: o === dn }, o)))),
    field("Noise sample", num(c, "noise_region", 0), num(c, "noise_region", 1),
      c.noise_region ? h("button", { class: "small", onclick: () => { c.noise_region = null; refresh(); } }, "auto") : h("span", { class: "muted" }, "auto (quietest moments)")),
    field("Opening", toggle("extra reduction", !!c.opening, (on) => {
      c.opening = on ? { region: c.noise_region || S.a.quietest_second, over_db: 3, end: r2((S.a.music_start || 0) + 10) } : null; })),
    c.opening ? field("", h("span", { class: "muted" }, "over"), num(c.opening, "over_db", null, 0.5), h("span", { class: "muted" }, "dB, ends at"), num(c.opening, "end", null, 0.5), h("span", { class: "muted" }, "s")) : null,
    h("h3", {}, "Space and tone"),
    field("Reverb", h("select", { onchange: (e) => { c.reverb_wet_db = { off: null, slight: -17, more: -12, custom: c.reverb_wet_db ?? -14 }[e.target.value]; renderSettings(); } },
      ...["off", "slight", "more", "custom"].map((o) => h("option", { value: o, selected: o === rv }, o))),
      rv === "custom" ? num(c, "reverb_wet_db", null, 0.5) : null, h("span", { class: "muted" }, "RT60"), num(c, "reverb_rt60", null, 0.1, { ph: "2.1" })),
    field("Air shelf 10 kHz", num(c, "air_db", null, 0.5), h("span", { class: "muted" }, "dB")),
    field("Width (side)", num(c, "widen_db", null, 0.5), h("span", { class: "muted" }, "dB above 150 Hz")),
    h("h3", {}, "Level"),
    field("Compression", toggle("on", !!c.compress, (on) => c.compress = on ? { thr_db: -36, ratio: 2 } : null)),
    c.compress ? field("", h("span", { class: "muted" }, "thr"), num(c.compress, "thr_db", null, 1), h("span", { class: "muted" }, "ratio"), num(c.compress, "ratio", null, 0.1)) : null,
    field("Downward ride", toggle("on (keeps quiet parts, lowers peaks)", !!c.ride, (on) => c.ride = on ? { thr_db: -26, ratio: 1.8 } : null)),
    c.ride ? field("", h("span", { class: "muted" }, "thr"), num(c.ride, "thr_db", null, 1), h("span", { class: "muted" }, "ratio"), num(c.ride, "ratio", null, 0.1)) : null,
    field("Target", num(c, "target_lufs", null, 0.5), h("span", { class: "muted" }, "LUFS, ceiling"), num(c, "ceiling_db", null, 0.1), h("span", { class: "muted" }, "dBTP")),
    h("h3", {}, "Raw JSON"),
    h("textarea", { rows: 8,
      onchange: (e) => { try { S.cfg = JSON.parse(e.target.value); refresh(); } catch (err) { status("JSON error: " + err.message); } } }, JSON.stringify(c, null, 1)),
  ].filter(Boolean));
}

// ---------- repairs ----------
function addRepair(a, b, preset) {
  S.cfg.repairs = S.cfg.repairs || [];
  S.cfg.repairs.push({ preset, events: [[r2(a), r2(b)]], enabled: true });
  S.cfg.repairs.sort((x, y) => x.events[0][0] - y.events[0][0]);
  refresh();
}
function renderRepairs() {
  const el = $("#tab-repairs"); el.innerHTML = "";
  if (!S.a) return;
  el.append(h("p", { class: "muted" }, "Repairs run on the RAW audio, in time order, before room reduction and reverb. Verify each one by measurement, then listen at its time."));
  (S.cfg.repairs || []).forEach((r, i) => {
    const out = h("div");
    const ev = r.events[0];
    el.append(h("div", { class: "repair" },
      h("div", { class: "row" },
        h("input", { type: "checkbox", checked: r.enabled !== false, onchange: (e) => { r.enabled = e.target.checked; drawWave(); } }),
        num(ev, 0, null, 0.01), "–", num(ev, 1, null, 0.01),
        h("select", { onchange: (e) => r.preset = e.target.value },
          ...Object.entries(S.presets).map(([k, lab]) => h("option", { value: k, selected: k === r.preset, title: lab }, k)))),
      h("div", { class: "muted", style: "margin:4px 0" }, S.presets[r.preset] || "custom parameters"),
      h("div", { class: "row" },
        h("button", { class: "small", onclick: () => playClip(ev[0] - 1.5, ev[1] + 1.5, gainToMaster()) }, "Play raw"),
        h("button", { class: "small", onclick: () => verify(r, out) }, "Verify"),
        h("button", { class: "small", onclick: () => spectro(r, out) }, "Spectrogram before / after"),
        h("button", { class: "small", onclick: () => { S.view = [Math.max(0, ev[0] - 2), Math.min(S.a.duration, ev[1] + 2)]; S.sel = [ev[0] - 1.5, ev[1] + 1.5]; updateSel(); drawWave(); } }, "Zoom"),
        h("button", { class: "small", onclick: () => { S.cfg.repairs.splice(i, 1); refresh(); } }, "Remove")),
      out));
  });
  if (!(S.cfg.repairs || []).length) el.append(h("p", { class: "muted" }, "No repairs. Add one from a selection, or from the Noises tab."));
}
async function verify(r, out) {
  await busy("Repairing and measuring…", async () => {
    const res = await api("/api/verify", { path: S.path, config: S.cfg, event: r.events[0] });
    out.innerHTML = "";
    out.append(h("p", { class: res.all_ok ? "ok" : "bad" }, res.all_ok ? "Noise bands are back within their surroundings; other bands unchanged." : "Check the flagged bands, then listen at this time."),
      h("table", {}, h("tr", {}, ...["band Hz", "before", "after", "surroundings", ""].map((x) => h("th", {}, x))),
        ...res.rows.map((x) => h("tr", {}, h("td", {}, x.band), h("td", { class: "num" }, x.orig_max), h("td", { class: "num" }, x.fixed_max),
          h("td", { class: "num" }, `${x.sur_min} … ${x.sur_max}`), h("td", { class: x.ok ? "ok" : "bad" }, x.state)))));
  });
}
function spectro(r, out) {
  const [a, b] = r.events[0], q = `path=${encodeURIComponent(S.path)}&a=${a - 0.6}&b=${b + 0.6}`;
  out.innerHTML = "";
  out.append(h("div", { class: "spec" }, h("div", { class: "muted" }, "before"), h("img", { src: `/api/spectrogram?${q}&stage=raw` }),
    h("div", { class: "muted" }, "after repairs"), h("img", { src: `/api/spectrogram?${q}&stage=repaired&config=${encodeURIComponent(JSON.stringify(S.cfg))}` })));
}

// ---------- noise candidates ----------
const gainToMaster = () => (S.cfg.target_lufs ?? -19) - (S.a.lufs_music ?? S.a.lufs_file);
function auditionCandidate(c) {
  S.hlCand = c; renderNoises(); showTab("noises");
  const m = (c.t0 + c.t1) / 2;
  playClip(m - 1.5, m + 1.5, gainToMaster());
}
function renderNoises() {
  const el = $("#tab-noises"); el.innerHTML = "";
  if (!S.a) return;
  const nc = S.a.noise_candidates || [];
  el.append(h("p", { class: "muted" }, `${nc.length} candidates. Each plays 3 s at master gain with the event in the middle. Dim markers coincide with loud peaks (often bow accents). Detectors also catch pizzicato and extended techniques, so listen first.`));
  el.append(h("table", {}, h("tr", {}, ...["#", "time", "kind", "rise", "guess", ""].map((x) => h("th", {}, x))),
    ...nc.map((c) => h("tr", { class: c === S.hlCand ? "hl" : "" },
      h("td", {}, c.n), h("td", { class: "num" }, fmt(c.t0)), h("td", {}, c.kind), h("td", { class: "num" }, `+${c.rise_db}`), h("td", {}, c.guess),
      h("td", {}, h("div", { class: "row" },
        h("button", { class: "small", onclick: () => auditionCandidate(c) }, "Play"),
        h("select", { class: "small", onchange: (e) => { if (e.target.value) { addRepair(c.t0 - 0.05, c.t1 + 0.05, e.target.value); showTab("repairs"); } } },
          h("option", { value: "" }, "repair as…"), ...Object.keys(S.presets).map((k) => h("option", { value: k }, k)))))))));
}

// ---------- analysis ----------
function renderAnalysis() {
  const el = $("#tab-analysis"); el.innerHTML = "";
  if (!S.a) return;
  const A = S.a;
  const rows = [["Duration", fmt(A.duration)], ["Format", `${A.sr} Hz, ${A.channels} ch, ${A.subtype}`],
    ["Music", `${fmt(A.music_start)} – ${fmt(A.music_end)}`], ["Loudness (music)", `${A.lufs_music} LUFS, LRA ${A.lra_music}`],
    ["Loudness (file)", `${A.lufs_file} LUFS`], ["Peak / true peak", `${A.peak_dbfs} dBFS / ${A.true_peak} dBTP`],
    ["L/R correlation", A.lr_correlation], ["Room level", `${A.room_dbfs} dBFS raw`], ["Room at target", `${A.room_at_target_dbfs} dBFS`],
    ["Noise floor", `${A.noise_floor_lsb16} LSB (16-bit)`], ["Highs in gaps", `${A.highs_in_gaps_db} dB`], ["Digital silence", `${A.digital_silence_s} s`],
    ["Lowpass (decoded MP3?)", A.lowpass_hz ? `${A.lowpass_hz} Hz` : "none"], ["Clipped runs", A.clipping_runs],
    ["Entrance applause", (A.entrance_applause || []).map((s) => s.map(fmt).join("–")).join(", ") || "none"],
    ["End applause", (A.end_applause || []).map((s) => s.map(fmt).join("–")).join(", ") || "none"]];
  el.append(h("div", { class: "kv" }, ...rows.flatMap(([k, v]) => [h("div", {}, k), h("div", {}, String(v))])));
}

// ---------- previews / variants ----------
function summary(c) {
  const dn = c.denoise == null ? "no room reduction" : `room ${typeof c.denoise === "string" ? c.denoise : "custom"}${c.opening ? ` + opening ${c.opening.over_db} dB` : ""}`;
  const rv = c.reverb_wet_db == null ? "no reverb" : `reverb ${c.reverb_wet_db}`;
  return [dn, rv, c.air_db ? `air +${c.air_db}` : "no air", c.widen_db ? `width +${c.widen_db}` : null,
    c.compress ? `comp ${c.compress.ratio}:1` : null, c.ride ? `ride ${c.ride.thr_db}/${c.ride.ratio}` : null,
    `${c.target_lufs} LUFS`, `${(c.repairs || []).filter((r) => r.enabled !== false).length} repairs`].filter(Boolean).join(" · ");
}
async function renderPreview() {
  const ex = S.sel.map(r2);
  if (!S.excerpt || S.excerpt[0] !== ex[0] || S.excerpt[1] !== ex[1]) { S.variants = []; S.excerpt = ex; }
  const label = String.fromCharCode(65 + S.variants.filter((v) => !v.original).length);
  await busy(`Rendering variant ${label} (full piece, then the excerpt)…`, async () => {
    const r = await api("/api/preview", { path: S.path, config: S.cfg, excerpt: ex, label });
    if (!S.variants.some((v) => v.original)) S.variants.push({ original: true, label: "O", url: r.original_url, sum: "Original, level-matched to A" });
    const rp = r.report;
    S.variants.push({ label, url: r.url, cfg: clone(S.cfg), sum: summary(S.cfg),
      met: `${rp.lufs} LUFS · TP ${rp.true_peak} · lim ${rp.limiter_max_db} dB` });
    selectVariant(S.variants.length - 1, true);
  });
}
function renderVariants() {
  const el = $("#variants"); el.innerHTML = "";
  if (!S.variants.length) { el.append(h("p", { class: "muted" }, "Render a preview to compare settings. The level-matched original is added automatically.")); return; }
  el.append(h("div", { class: "muted" }, `Excerpt ${fmt(S.excerpt[0])} – ${fmt(S.excerpt[1])}. Click a row (or press 1–9) to switch at the same position.`));
  S.variants.forEach((v, i) => el.append(h("div", { class: `variant ${i === S.active ? "on" : ""}`, onclick: () => selectVariant(i) },
    h("div", { class: "tag" }, v.label), h("div", {}, h("div", {}, v.sum), v.cfg ? h("a", { href: "#", class: "sum", onclick: (e) => { e.preventDefault(); e.stopPropagation(); S.cfg = clone(v.cfg); refresh(); status(`Loaded variant ${v.label} settings.`); } }, "use these settings") : null),
    h("div", { class: "met" }, v.met || ""))));
}
function selectVariant(i, autoplay = false) {
  const pl = $("#player"), t = pl.currentTime, wasPlaying = !pl.paused || autoplay;
  S.active = i; pl.src = S.variants[i].url;
  pl.addEventListener("loadedmetadata", () => { if (!autoplay) pl.currentTime = Math.min(t, pl.duration - 0.05); if (wasPlaying) pl.play(); }, { once: true });
  renderVariants();
}
window.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA" || e.target.tagName === "SELECT") return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "a" && S.a) { e.preventDefault(); selectAll(); return; }
  const n = parseInt(e.key, 10);
  if (n >= 1 && n <= S.variants.length) selectVariant(n - 1);
  if (e.key === " " && S.variants.length) { e.preventDefault(); const pl = $("#player"); pl.paused ? pl.play() : pl.pause(); }
});
function playClip(a, b, gain) {
  const pl = $("#player");
  S.excerpt = null; S.active = -1; renderVariants();
  pl.src = `/api/clip?path=${encodeURIComponent(S.path)}&a=${Math.max(0, a)}&b=${b}&gain_db=${gain.toFixed(1)}`;
  pl.play();
}

// ---------- export ----------
async function exportFull() {
  if (!S.path) return;
  const cfg = Object.assign(clone(S.cfg), { web_version: $("#webver").checked });
  await busy("Rendering the full piece and exporting…", async () => {
    const r = await api("/api/export", { path: S.path, config: cfg });
    $("#export-out").innerHTML = "";
    $("#export-out").append(h("p", {}, `${r.lufs} LUFS · ${r.true_peak} dBTP · LRA ${r.lra} · limiter max ${r.limiter_max_db} dB (${r.limiter_active_s} s) · ${fmt(r.duration)}`),
      h("ul", {}, ...r.files.map((f) => h("li", {}, f))));
    status("Exported next to the RAW file.");
  });
}

init().catch((e) => status("Could not start: " + e.message));
