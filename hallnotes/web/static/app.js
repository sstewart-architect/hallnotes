// Hallnotes - mastering live acoustic recordings
// Copyright (C) 2026 Scott Allen Stewart
// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";

const $ = (s) => document.querySelector(s);
const S = {
  path: null, a: null, recs: [], cfg: {}, presets: {}, sel: null, view: null,
  variants: [], active: -1, excerpt: null, applied: new Set(), hlCand: null,
  prev: {},        // rec id -> the setting's value before you applied it, restored by "Turn off"
  excerpts: [],    // [{excerpt: [a, b], items: [variant…]}]: every excerpt previewed; S.variants is the shown one's items
  exports: [],     // export history, kept in the project file
  project: null,   // what the project file had when opened (created time etc.)
  projectFile: null, savedAt: null, dirty: false,
  compareProfiles: null,   // null: all profiles; string[]: saved subset of profile IDs for Compare profiles
  defaults: {},    // pipeline defaults, from /api/info
};

// ---------- helpers ----------
const fmt = (t) => {
  if (t == null || isNaN(t)) return "–";
  const sign = t < 0 ? "-" : "", u = Math.abs(t), m = Math.floor(u / 60), s = u - m * 60;
  return `${sign}${m}:${s.toFixed(2).padStart(5, "0")}`;
};
const r2 = (x) => Math.round(x * 100) / 100;
// Times you set by hand (typed, or a repair's edges) are kept to the millisecond, enough to place a click.
const r3 = (x) => Math.round(x * 1000) / 1000;
// A time for a field: m:ss.xx, or m:ss.xxx when it has milliseconds.
const fmtIn = (t) => {
  if (t == null || isNaN(t) || t < 0 || Math.abs(t * 100 - Math.round(t * 100)) < 1e-6) return fmt(t);
  const m = Math.floor(t / 60);
  return `${m}:${(t - m * 60).toFixed(3).padStart(6, "0")}`;
};
// "1:23.45", "83.45" or "1:02:03.5" -> seconds; "" -> null; anything else -> NaN
function parseT(s) {
  s = String(s).trim();
  if (!s) return null;
  const parts = s.split(":");
  if (parts.length > 3 || parts.some((p) => !/^\d+(\.\d*)?$|^\.\d+$/.test(p.trim()))) return NaN;
  return parts.reduce((t, p) => t * 60 + parseFloat(p), 0);
}
const clone = (o) => JSON.parse(JSON.stringify(o));
function status(msg, busy = false, el = $("#status")) { el.textContent = msg; el.classList.toggle("busy", busy); }
async function api(url, body, method = "POST") {
  const opt = body === undefined ? {} : { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(url, opt);
  if (!r.ok) {
    let m = r.statusText, detail = null;
    try { detail = (await r.json()).detail; m = (detail && detail.message) || detail || m; } catch (e) {}
    const err = new Error(m); err.status = r.status; err.detail = detail; throw err;
  }
  return r.json();
}
// Run fn with a progress message. opts.where: show it there (next to the control) instead of the header,
// with elapsed seconds; opts.button: disable that button meanwhile.
// opts.progress: the work renders, so name it (S.job, sent with the render) and show the stage the server reports.
async function busy(msg, fn, opts = {}) {
  const el = opts.where ? $(opts.where) : $("#status"), btn = opts.button ? $(opts.button) : null;
  const wasDisabled = btn ? btn.disabled : false, t0 = Date.now();
  const job = opts.progress ? Math.random().toString(36).slice(2) + Date.now().toString(36) : null;
  let done = false, asking = false, stage = null;
  if (job) S.job = job;
  if (btn) btn.disabled = true;
  status(msg, true, el);
  const show = () => { if (!done) status(`${msg} ${stage ? `${stage} · ` : ""}${Math.round((Date.now() - t0) / 1000)} s`, true, el); };
  const tick = opts.where || job ? setInterval(async () => {
    if (job && !asking) {   // one question at a time; a slow answer is skipped, not queued
      asking = true;
      try { stage = (await api(`/api/progress?job=${job}`)).stage; } catch (e) { stage = null; } finally { asking = false; }
    }
    show();
  }, 1000) : null;
  try {
    const v = await fn();
    if (el.classList.contains("busy")) status("", false, el);   // keep a message the work set itself
    return v;
  }
  catch (e) { status("Error: " + e.message, false, el); console.error(e); }
  finally { done = true; clearInterval(tick); if (job && S.job === job) S.job = null; if (btn) btn.disabled = wasDisabled; }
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
  S.version = info.version;
  $(".brand").title = `Hallnotes ${S.version}`;
  S.presets = info.repair_presets;
  S.repairValues = info.repair_values;   // what Adjust starts from (server._repair_values)
  S.repairSaved = info.repair_saved || {};
  S.halls = info.halls || {};   // the halls to choose from (dsp/master.HALLS): label and decay time
  S.eqInfo = info.eq;   // the bands a piece starts with in the EQ tab (dsp/master.EQ_BANDS)   // your repair presets (Adjust > Save as repair preset…)
  S.defaults = info.defaults || {};
  S.demo = info.demo;   // the demo (server --demo): one recording, nothing saved for everyone; null in the app
  S.prefs = await api("/api/prefs");   // {prefs, defaults, path, presets}: the Preferences dialog and Sound preset
  HELP["Profile"] = HELP["Profile"].replace("PRESET_ABOUTS",
    presetList().filter(([, p]) => p.builtin).map(([, p]) => `${p.label}: ${p.about}`).join("\n\n"));
  S.ui = info.ui || {};
  $("#btn-help").onclick = () => openHelp();
  renderSteps();
  const f = await api("/api/files");
  const sel = $("#file");
  sel.innerHTML = "";
  S.root = f.root;
  sel.append(h("option", { value: "" }, `— ${f.files.length} recording${f.files.length === 1 ? "" : "s"} in ${f.root} —`));
  S.withProject = new Set(f.projects || []);
  for (const p of f.files) sel.append(h("option", { value: p }, S.withProject.has(p) ? `${p}  (project)` : p));
  if (S.demo) setupDemo(sel);
  sel.onchange = analyzeLabel; analyzeLabel();
  renderWelcome(f.files.length);
  document.querySelectorAll(".tabs button").forEach((b) => b.onclick = () => showTab(b.dataset.tab));
  $("#analyze").onclick = analyze;
  setupWaveView(); setupWaveMouse(); setupLane(); setupPlayer(); setupEq(); setupAudioOutput(); setupMeters(); setupUndo();
  $("#btn-preview").onclick = renderPreview;
  $("#btn-orig").onclick = () => playClip(S.sel[0], S.sel[1], 0);
  fmtBoxes().forEach((b) => b.addEventListener("change", () => { $("#btn-export").disabled = !chosenFormats().length; markDirty(); }));
  $("#mk-start").onclick = () => markAt("start");
  $("#mk-end").onclick = () => markAt("end");
  $("#mk-duck").onclick = () => markAt("duck");
  $("#btn-noise").onclick = () => { S.cfg.noise_region = S.sel.map(r2); refresh(); };
  $("#btn-repair").onclick = () => showNewRepair(laneBox() ? repairBox(laneBox()) : addRepair(S.sel[0], S.sel[1], "burst"));
  $("#btn-compare").onclick = openCompareDialog;
  $("#btn-halls").onclick = compareHalls;
  $("#btn-removed").onclick = playRemoved;
  $("#btn-zoomall").onclick = zoomAll;
  $("#btn-selall").onclick = selectAll;
  $("#btn-fresh").onclick = () => startFresh();
  // Any edit in the side panel (Settings fields, repairs, raw JSON) is an unsaved change.
  $(".right").addEventListener("change", markDirty);
  $(".right").addEventListener("input", markDirty);
  window.addEventListener("pagehide", saveOnLeave);   // a change still waiting to save, or a new zoom/selection
  $("#btn-export").onclick = exportFull;
}
// "Open project" when the chosen recording has one, so you know what clicking will do.
function markProject(path, has) {
  if (has) S.withProject.add(path); else S.withProject.delete(path);
  const o = [...$("#file").options].find((x) => x.value === path);
  if (o) o.textContent = has ? `${path}  (project)` : path;
  analyzeLabel();
}
function analyzeLabel() {
  const p = $("#file").value;
  $("#analyze").textContent = p && S.withProject && S.withProject.has(p) ? "Open project" : "Analyze";
}
function showTab(t) {
  S.tab = t;   // kept in the project with the zoom and selection, so a piece reopens where you were working
  document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === t));
  document.querySelectorAll(".tab").forEach((d) => d.classList.toggle("on", d.id === "tab-" + t));
}

async function analyze() {
  const path = $("#file").value;
  if (!path) return;
  // Opening a project measures the recording again too (measurements aren't stored in the project).
  const opening = S.withProject && S.withProject.has(path);
  await busy(opening ? "Opening the project (measuring the recording)…" : "Analyzing (loudness, structure, noises)…", async () => {
    const r = await api("/api/analyze", { path });
    U.cur = null;   // another recording: its own undo history, which starts once it is open
    S.path = path; S.a = r.analysis; S.recs = r.recommendations; S.applied = new Set(); S.prev = {}; resetLane();
    showWork();   // before drawing: the waveform needs its width
    S.view = [0, S.a.duration]; S.sel = null; S.variants = []; S.excerpt = null; S.active = -1;
    S.excerpts = []; S.exports = []; S.notNoise = []; S.project = r.project; S.projectFile = r.project_file; S.savedAt = null; S.compareProfiles = null;
    showFormats();   // all four, unless the project says otherwise
    const p = r.project;
    S.suggested = r.suggested;
    S.cfg = Object.assign({ title: defaultTitle(path), artist: "" }, clone(p ? p.settings : r.suggested));
    migrateCfg(S.cfg);
    S.openingKeep = (p && p.opening_times) || null; keepOpening(); S.sound = null; S.kept = clone((p && p.kept) || {}); keepAll();
    if (p) {
      (p.applied || []).forEach((id) => S.applied.add(id));
      S.taken = p.suggestions ? clone(p.suggestions) : seedTaken(p);
      const D = S.a.duration, inRec = (r) => r && [Math.max(0, r[0]), Math.min(D, r[1])];   // older projects could start before 0
      if (p.view) S.view = inRec(p.view);
      S.sel = inRec(p.selection) || null;
      S.excerpts = (p.excerpts || []).map((ex) => ({ excerpt: inRec(ex.excerpt), items: ex.items.map(fromStored) }));
      S.exports = p.exports || [];
      S.notNoise = p.false_positives || [];
      S.compareProfiles = Array.isArray(p.compare_profiles) ? p.compare_profiles.slice() : null;
      showFormats(p.export_formats);
      if (S.excerpts.length) showExcerpt(S.excerpts.length - 1);
      S.savedAt = p.imported_from ? null : p.modified;
      status(p.imported_from ? `Imported your settings from ${p.imported_from}; they'll be saved in the project.`
        : `Opened the project (last saved ${when(p.modified)}).`);
    } else {
      S.taken = {};
      S.recs.forEach((x) => { if (x.setting && x.level === "suggest") { S.applied.add(x.id); S.taken[x.id] = clone(x.value); } });
    }
    refresh();
    await initSound(p);
    S.dirty = !!(p && p.imported_from);   // opening is not a change; imported legacy settings save shortly
    undoReset();
    showTab(p && p.tab && document.getElementById("tab-" + p.tab) ? p.tab : "recs");   // a new piece starts on Recommendations
    S.savedPlace = p && !p.imported_from ? placeKey() : null; S.autosavePaused = false;
    markProject(path, !!(p && !p.imported_from));   // keep the list and button in step with the disk
    loadOriginal();
    updateSel(); renderVariants(); renderProjectInfo(); renderExports();
  });
}

function refresh() { sortRepairs(); renderRecs(); renderSettings(); renderEq(); liveEq(); renderRepairs(); renderNoises(); renderAnalysis(); drawWave(); markDirty(); }

// ---------- project ----------
// The project saves itself: a change marks it dirty and it is saved a moment later (one save for a burst of
// edits, e.g. dragging a slider). Opening a project is not a change, so nothing is written just for opening it.
const AUTOSAVE_MS = 1200;
function markDirty() {
  if (!S.a) return;
  if (!S.dirty) { S.dirty = true; renderProjectInfo(); }
  keepAll(); syncSound(); undoNote();
  clearTimeout(S.recTimer); S.recTimer = setTimeout(renderRecs, 60);   // cards follow what Settings now holds
  clearTimeout(S.saveTimer);
  S.saveTimer = setTimeout(() => { if (S.dirty && !S.autosavePaused) saveProject(true); }, AUTOSAVE_MS);
}
const placeKey = () => JSON.stringify([S.view, S.sel, S.tab]);
// Leaving the page: save what's pending, and the zoom and selection if they moved (not worth a save each time).
function saveOnLeave() {
  if (!S.path || !S.a || S.autosavePaused || !(S.dirty || placeKey() !== S.savedPlace)) return;
  const base = S.project && !S.project.imported_from ? S.project.revision || null : null;
  navigator.sendBeacon("/api/project", new Blob([JSON.stringify({ path: S.path, project: projectData(), base })], { type: "application/json" }));
}
const when = (iso) => { const d = new Date(iso); return isNaN(d) ? iso : d.toLocaleString([], { dateStyle: "medium", timeStyle: "short" }); };
// variants as stored in the project file <-> as shown
function fromStored(v) {
  return { label: v.label, original: !!v.original, url: v.url, file: v.file, missing: !!v.missing, cfg: v.settings, set: v.set, hall: v.hall,
    sum: v.summary, met: v.metrics, report: v.report, rendered: v.rendered,
    title: v.original ? "" : "Measured on this excerpt; the loudness gain comes from the whole piece." };
}
function toStored(v) {
  const o = { label: v.label, file: v.file, summary: v.sum, rendered: v.rendered };
  if (v.original) o.original = true; else Object.assign(o, { settings: v.cfg, metrics: v.met, report: v.report });
  if (v.set) o.set = v.set;   // a Compare profiles variant: "use this sound" switches to that profile
  if (v.hall) o.hall = v.hall;   // a Compare halls variant: "use this hall" sets only the piece's Hall
  return o;
}
// Saves from this window run one after another, so an autosave and a click can't race into a false conflict.
function saveProject(quiet = false, force = false) {
  S.saveChain = (S.saveChain || Promise.resolve()).then(() => saveNow(quiet, force));
  return S.saveChain;
}
function projectData() {
  keepOpening();
  const data = { tab: S.tab, kept: S.kept, sound: S.sound, opening_times: S.openingKeep, created: S.project && S.project.created, settings: S.cfg, applied: [...S.applied], suggestions: S.taken || {}, view: S.view,
    selection: S.sel, excerpts: S.excerpts.map((ex) => ({ excerpt: ex.excerpt, items: ex.items.map(toStored) })),
    exports: S.exports, export_formats: chosenFormats(), false_positives: S.notNoise };
  if (S.compareProfiles) data.compare_profiles = S.compareProfiles;
  return data;
}
async function saveNow(quiet, force) {
  if (!S.path) return;
  clearTimeout(S.saveTimer);
  const proj = projectData(), place = placeKey();
  try {
    // base: the version this window opened, so a save never silently replaces one made in another window
    const base = S.project && !S.project.imported_from ? S.project.revision || null : null;
    const r = await api("/api/project", { path: S.path, project: proj, base, force });
    S.project = Object.assign(S.project || {}, { created: proj.created || r.modified, modified: r.modified, revision: r.revision });
    delete S.project.imported_from;
    S.projectFile = r.saved; S.savedAt = r.modified; S.dirty = false; S.savedPlace = place; S.autosavePaused = false;
    markProject(S.path, true);
    if (!quiet) status(`Saved the project to ${r.saved}.`);
  } catch (e) {
    if (e.status === 409) {
      const at = e.detail && e.detail.current_modified ? when(e.detail.current_modified) : "an unknown time";
      if (confirm(`This project was saved from another window or tab (${at}) after you opened it here.\n\n` +
          "OK: save this window's version. The other version is kept in the project's history folder.\n" +
          "Cancel: don't save. Reload the page to open the other version.")) return saveNow(quiet, true);
      S.dirty = true; S.autosavePaused = true;   // don't ask again on every change
      status(`Autosave is paused: the project was saved elsewhere at ${at}. Reload the page to open that version.`);
    } else status("Couldn't save the project: " + e.message);
  }
  renderProjectInfo();
}
const defaultTitle = (path) => path.split("/").pop().replace(/\.[^.]+$/, "").replace(/[-_]RAW$/i, "");
// Move the project (or imported 0.1 settings) aside, analyze again and start a new project from the new recommendations.
async function startFresh() {
  if (!S.path || !S.a) return false;
  const hasProject = S.project && !S.project.imported_from;
  // Keep repairs: the repairs (as they are, adjusted or switched off ones too) and the noises marked as not a noise go
  // into the new project; everything else, the EQ included, starts again from the new recommendations.
  const keep = $("#fresh-keep").checked ? { repairs: JSON.parse(JSON.stringify((S.cfg && S.cfg.repairs) || [])),
    notNoise: [...(S.notNoise || [])] } : null;
  const msg = (hasProject ? "Move this project to its history folder and start a new one?"
    : S.project && S.project.imported_from ? "Start a new project instead of using the settings saved earlier?"
    : "Start over?") +
    "\n\nThe recording is analyzed again and gets new recommendations, based on your current defaults. " +
    (keep ? `They replace this piece's settings and times; its ${keep.repairs.length} repair${keep.repairs.length === 1 ? "" : "s"} and the noises marked as not a noise are kept.`
      : "They replace this piece's settings, repairs and times.") +
    " The preview variants (A, B, C…) are deleted. Exports stay on disk" +
    (hasProject ? ", and the old project file is kept in history." : ".");
  if (!confirm(msg)) return false;
  // A save still waiting (a change made just before) would write the old project back after it is moved aside, and
  // the analysis would then reopen it: stop autosave and let any save under way finish first.
  clearTimeout(S.saveTimer); S.autosavePaused = true;
  await (S.saveChain || Promise.resolve());
  const pl = $("#player"); pl.pause(); pl.removeAttribute("src");   // stop playing a variant about to be deleted
  let archived = null, removed = 0;
  try { ({ archived, variants_removed: removed } = await api("/api/project/start-fresh", { path: S.path })); }
  catch (e) { S.autosavePaused = false; status("Couldn't start fresh: " + e.message); return false; }
  S.project = null;
  $("#file").value = S.path;
  markProject(S.path, false);       // the project is in history now: this is a new analysis
  await analyze();                  // a new analysis: measurements, noise candidates and recommendations
  if (S.project) return false;      // shouldn't happen: the project was just moved aside
  if (keep) {
    S.cfg.repairs = keep.repairs; S.notNoise = keep.notNoise;
    refresh();
  }
  S.autosavePaused = false;
  await saveProject(true);          // the new project replaces any 0.1 settings for good
  const gone = removed ? ` Deleted ${removed} preview file${removed === 1 ? "" : "s"}.` : "";
  const kept = keep ? ` Kept ${keep.repairs.length} repair${keep.repairs.length === 1 ? "" : "s"}.` : "";
  status((archived ? `Analyzed again and started fresh with new recommendations. The old project is in ${archived}.` : "Analyzed again and started fresh with new recommendations.") + kept + gone);
  return true;
}
function renderProjectInfo() {
  const el = $("#project-info"); if (!el) return;
  $("#fresh-row").hidden = !(S.path && S.a);
  if (!S.path) { el.textContent = ""; return; }
  const f = S.projectFile || "the hallnotes folder next to the recording";
  el.textContent = S.autosavePaused ? `Project ${f}. Autosave is paused: it was saved from another window. Reload to open that version.`
    : S.savedAt ? `Project ${f}, saved automatically${S.dirty ? "; saving changes…" : ` ${when(S.savedAt)}.`}`
    : S.dirty ? `Saving to ${f}…` : `Changes save automatically to ${f}.`;
  el.classList.toggle("unsaved", !!S.autosavePaused);
}
function renderExports() {
  const el = $("#export-out"); el.innerHTML = "";
  const last = S.exports[S.exports.length - 1];
  if (!last) return;
  const r = last.report || {};
  const ceiling = (last.settings || {}).ceiling_db;
  const check = (f) => (r.checks || []).find((c) => f.endsWith(c.file));
  const masterOver = (r.checks || []).some((c) => c.over && c.file.includes("_master_"));
  el.append(h("p", {}, `Last export ${when(last.time)}: the music measures ${r.lufs} LUFS, ${r.true_peak} dBTP, LRA ${r.lra} LU; ` +
      `limiter max ${r.limiter_max_db} dB (${r.limiter_active_s} s); ${fmt(r.duration || 0)}. Each file, measured over the whole file:`),
    h("ul", {}, ...(last.files || []).map((f) => {
      const c = check(f);
      const over = c && c.over ? ` (${(c.true_peak - ceiling).toFixed(1)} dB over the ${ceiling} ceiling)` : "";
      const note = f.includes("_cleaned_") ? " (not limited or levelled: for a DAW)" : "";
      return h("li", { class: over && !c.file.includes("_master_") ? "over" : "" }, `hallnotes/${f}`,
        c ? h("span", { class: "muted" }, ` · ${c.lufs} LUFS, ${c.true_peak} dBTP${over}${note}`) : null,
        S.demo ? h("a", { href: `/api/file?path=${encodeURIComponent("hallnotes/" + f)}`, download: f.split("/").pop(), class: "demo-dl" }, " Download") : null);
    })),
    masterOver ? h("p", { class: "note" }, "The master's true peak is a little over the ceiling: the limiter turns each sample " +
      "down, but a little can get through between samples. The CD WAV and MP3 are limited again after converting, and checked.") : null);
}

// ---------- start, end and applause times ----------
// The waveform itself is in wave-view.js, wave-draw.js and wave-mouse.js; playing the original is in playback.js.
// The head cut, as the pipeline works it out: pre_roll seconds before the music start (or an older project's trim).
function effTrim(c) {
  if (c.pre_roll == null) return c.trim || null;
  const head = (c.music || [0])[0] - c.pre_roll;
  return head > 0 ? [r2(head), null] : null;
}
// Projects from before "Start before the music": turn a head cut into pre_roll so the master is unchanged.
// A cut at the end is kept (and shown) unless dropTail.
function migrateCfg(c, dropTail = false) {
  if (c.pre_roll != null) return;
  if (c.trim && c.trim[1] && !dropTail) return;
  const D = S.a.duration, head = c.trim && c.trim[0] ? c.trim[0] : 0;
  if (!c.music) c.music = [0, r2(D)];
  if (head > c.music[0]) c.music = [r2(head), c.music[1]];
  c.pre_roll = r2(c.music[0] - head);   // keeps the same start: no cut stays no cut
  c.trim = null;
}
// The duck drops at its time, over 50 ms: immediate to the ear, but no click from a sudden gain change.
const DUCK_RAMP = 0.05;
function setDuck(t, db) { S.cfg.duck = [r2(Math.max(0, t - DUCK_RAMP)), r2(t), db ?? -6]; }   // fully down at t
// Set the music start / end or the applause duck at the playhead (or the selection), to the hundredth.
function markAt(kind) {
  if (!S.a) return;
  const D = S.a.duration, ph = playheadTime();
  const t = ph != null ? ph : S.sel ? (kind === "end" ? S.sel[1] : S.sel[0]) : null;
  const say = (m) => status(m, false, $("#sel-status"));
  if (t == null) return say("Play the original (or select on the waveform) to set a marker.");
  const v = r2(t), c = S.cfg, mus = c.music || [0, r2(D)], from = ph != null ? "the playhead" : "the selection";
  if (kind === "start") {
    if (v >= mus[1]) return say(`The music start (${fmt(v)}) must be before the music end (${fmt(mus[1])}).`);
    c.music = [v, mus[1]]; say(`Music start set to ${fmt(v)} (from ${from}).`);
  } else if (kind === "end") {
    if (v <= mus[0]) return say(`The music end (${fmt(v)}) must be after the music start (${fmt(mus[0])}).`);
    c.music = [mus[0], v]; say(`Music end set to ${fmt(v)} (from ${from}).`);
  } else {
    const db = c.duck ? c.duck[2] : -6;
    setDuck(v, db);
    let extra = "";
    if (!c.fade_out) { c.fade_out = [r2(Math.min(D, v + 0.25)), r2(Math.min(D, v + 5.25))]; extra = ` Added a fade-out of the applause, ${fmt(c.fade_out[0])} – ${fmt(c.fade_out[1])}.`; }
    say(`Applause duck at ${fmt(v)}: ${db} dB from there on (from ${from}).${extra}`);
  }
  refresh();
}

// ---------- recommendations ----------
const NAMES = { trim: "Cut the head", fade_in: "Fade in", noise_region: "Noise sample", denoise: "Room reduction",
  opening: "Opening reduction", widen_db: "Stereo width", reverb_wet_db: "Reverb", air_db: "Air EQ", compress: "Compression",
  target_lufs: "Loudness", duck: "Applause duck", fade_out: "Fade out", music: "Music span", ride: "Downward ride",
  low_cut_hz: "Low cut", reverb_hall: "Hall" };
const TIMES = { trim: [0, 1], music: [0, 1], duck: [0, 1], fade_out: [0, 1], noise_region: [0, 1] };
function valStr(v, setting) {
  if (v === null) return "off";
  if (setting === "duck" && Array.isArray(v)) return `${fmt(v[1])}, ${v[2]} dB`;
  if (setting === "low_cut_hz") return `${v} Hz`;
  if (setting === "reverb_hall") return (S.halls[v] || {}).label || String(v);
  if (Array.isArray(v) && TIMES[setting]) return v.slice(0, 2).map((x) => (x == null ? "end" : fmt(x))).join(" – ") + (v.length > 2 ? `, ${v[2]} dB` : "");
  if (setting === "opening" && v && typeof v === "object")
    return `over ${v.over_db} dB, ends at ${fmt(v.end)}`;
  if (Array.isArray(v)) return v.map((x) => (x == null ? "end" : typeof x === "number" ? r2(x) : x)).join(" – ");
  if (typeof v === "object") return Object.entries(v).map(([k, x]) => `${k} ${Array.isArray(x) ? x.join("–") : x}`).join(", ");
  return String(v);
}
// The Recommendations tab, in four groups: checks to read, settings suggested from the measurements, times the
// analysis detected (guesses to check against the waveform), and notes (no buttons).
const REC_GROUPS = [
  ["warn", "Check first", "Problems found in the file. Look into these before mastering."],
  ["suggest", "Suggested settings", "From the measurements, and applied to a new project. Turn off any you don't want."],
  ["option", "Detected times to check", "Where the analysis thinks the music starts and ends and the applause starts. " +
    "Not applied until you choose: play them, then apply, or set them yourself under the waveform."],
  ["info", "Notes", "What was measured, and why something isn't suggested."],
];
function zoomAround(a, b = a) {
  const pad = Math.max(3, (b - a) * 0.25);
  setView(Math.max(0, a - pad), Math.min(S.a.duration, b + pad));
}
// Play a few seconds around a detected time, with the time before and after it. One level for every card: master
// level, or as near as the file's loudest peak allows, so quiet first notes are heard and applause doesn't clip.
function playAround(t, before, after, what) {
  const a = Math.max(0, t - before), b = Math.min(S.a.duration, t + after);
  playClip(a, b, Math.min(gainToMaster(), -(S.a.peak_dbfs ?? 0)));
  status(`Playing ${fmt(a)} – ${fmt(b)}. The detected ${what} is ${(t - a).toFixed(1)} s in, at ${fmt(t)}.`, false, $("#sel-status"));
}
// Buttons that play a detected time or show it on the waveform.
function timeButtons(r) {
  const v = r.value, D = S.a.duration;
  if (!Array.isArray(v)) return [];
  const zb = (label, a, b) => h("button", { class: "small quiet", title: "Show it on the waveform", onclick: () => zoomAround(a, b) }, label);
  const pb = (label, t, before, after, what) => h("button", { class: "small", title: `Play the original from ${before} s before the ${what} to ${after} s after it`,
    onclick: () => playAround(t, before, after, what) }, label);
  if (r.setting === "music") return [pb("Play start", v[0], 1, 3, "music start"), zb("Zoom start", v[0]),
    pb("Play end", v[1] ?? D, 3, 1.5, "music end"), zb("Zoom end", v[1] ?? D)];
  if (r.setting === "duck") return [pb("Play", v[1], 2, 2, "applause start"), zb("Zoom", v[1])];
  if (r.setting === "fade_out") return [zb("Zoom", v[0], v[1] ?? D)];
  return [];
}
// A card's state comes from Settings, not from what was clicked: "applied" when Settings has the
// recommended value; "yours" when you set another value (in Settings, with a marker, or by loading a
// variant's settings): it was applied and then changed, or it differs from what the project started with;
// "off" otherwise (never applied, or turned off).
function recState(r) {
  if (!r.setting) return null;
  const v = S.cfg[r.setting];
  if (same(v, r.value)) return "applied";
  if (S.applied.has(r.id)) return "yours";
  // neutral values: what it was before applying, what the project started with (unless that was this
  // recommendation), the effect switched off, the default
  const neutral = [];
  if (r.id in S.prev) neutral.push(S.prev[r.id]);
  const start = (S.suggested || {})[r.setting];
  if (start !== undefined && !same(start, r.value)) neutral.push(start);
  if (r.setting in OFF) neutral.push(OFF[r.setting]);
  if (S.defaults && r.setting in S.defaults) neutral.push(S.defaults[r.setting]);
  return neutral.some((n) => same(v, n)) ? "off" : "yours";
}
function recCard(r) {
  const st = recState(r), applied = st === "applied", acts = [];
  if (r.setting && r.level !== "info") {
    if (st === "yours") {
      acts.push(h("span", { class: "val" }, `suggested ${valStr(r.value, r.setting)}`),
        h("span", { class: "yours-val" }, `you: ${valStr(S.cfg[r.setting] ?? null, r.setting)}`));
    } else acts.push(h("span", { class: "val" }, valStr(r.value, r.setting)));
    if (applied) acts.push(h("span", { class: "state" }, "Applied"));
    if (r.setting === "target_lufs" && st !== "yours") acts.push(h("span", { class: "muted small-note" }, "always on; change the target in Settings"));
    else if (st === "yours") acts.push(h("button", { class: "small", title: "Replace your value with the suggested one",
      onclick: () => { apply(r); refresh(); } }, "Use suggested"));
    else if (!applied) acts.push(h("button", { class: "small", onclick: () => { apply(r); refresh(); } }, "Apply"));
    else {
      const back = offValue(r);
      if (back !== undefined) acts.push(h("button", { class: "small", title: `Set ${NAMES[r.setting] || r.setting} to ${valStr(back, r.setting)}`,
        onclick: () => { unapply(r); refresh(); } }, "Turn off"));
    }
  }
  const title = r.setting ? NAMES[r.setting] || r.setting : r.level === "warn" ? "Check" : "Note";
  const times = r.level === "info" ? [] : timeButtons(r);
  return h("div", { class: `rec ${r.level} ${applied ? "applied" : st === "yours" ? "yours" : ""}` },
    h("div", { class: "head" }, h("span", { class: "what" }, title), acts.length ? h("span", { class: "acts" }, ...acts) : null),
    h("p", {}, r.reason), times.length ? h("div", { class: "row times" }, ...times) : null, freshNote(r), setNote(r, st));
}
// On a card whose suggestion is new or changed since the project was saved (see newSuggestions).
function freshNote(r) {
  const c = r.level === "suggest" && newSuggestions()[r.id];
  if (!c) return null;
  return h("p", { class: "note fresh-note" }, c.kind === "changed"
    ? `The suggestion changed since this project was saved: it was ${valStr(c.old, r.setting)}.`
    : c.kind === "new" ? "New since this project was saved."
    : "This project was saved before Hallnotes recorded its suggestions, so this may be a value you set yourself.");
}
// On a card whose button would change a setting the piece's sound profile controls: say that it switches to Custom.
function setNote(r, st) {
  const s = S.sound;
  if (!s || s.set === "custom" || !SET_KEYS.includes(r.setting) || r.level === "info" || r.setting === "target_lufs" && st !== "yours") return null;
  if (st === "applied" || same(setPart(r.setting, r.value), setPart(r.setting, S.cfg[r.setting]))) return null;
  const label = (S.prefs.presets[s.set] || {}).label || s.set;
  return h("p", { class: "note set-note" }, `The "${label}" profile sets this. Changing it here switches this piece to Custom` +
    (s.custom ? ", in place of your earlier Custom values (it asks first)." : "."));
}
function renderRecs() {
  const el = $("#tab-recs"); el.innerHTML = "";
  if (!S.a) return;
  el.append(h("p", { class: "muted" }, "Rules from measurements, not AI. Green: applied. Light: you changed the value in Settings. Bronze: not applied (dashed: a detected time). Red: a check. Grey: a note."));
  for (const [level, title, about] of REC_GROUPS) {
    const rs = S.recs.filter((r) => (r.level === level) || (level === "info" && !REC_GROUPS.some((g) => g[0] === r.level)));
    if (!rs.length) continue;
    const head = [h("h3", {}, title)];
    if (level === "suggest") {
      const off = rs.filter((r) => recState(r) === "off");   // never a value you set yourself
      const fresh = Object.keys(newSuggestions()).length;
      head.push(h("div", { class: "row rec-group-row" }, h("span", { class: "muted" }, about),
        fresh ? h("button", { class: "small", id: "btn-new-suggestions", title: "Takes the suggestions that are new or have changed since this project was saved. Values you set yourself, suggestions you turned off, detected times and repairs aren't touched.",
          onclick: useNewSuggestions }, `Use the new suggestions (${fresh})`) : null,
        off.length ? h("button", { class: "small", title: "Applies the suggested settings you turned off. Values you changed yourself and detected times aren't touched.",
          onclick: () => { off.forEach(apply); refresh(); } }, `Reapply suggested settings (${off.length})`) : null));
    } else head.push(h("p", { class: "muted rec-about" }, about));
    el.append(h("section", { class: `rec-group ${level}` }, ...head, ...rs.map(recCard)));
  }
}
// What each setting is when its effect is switched off. Loudness has no off state.
const OFF = { trim: null, fade_in: 0, noise_region: null, denoise: null, opening: null, widen_db: 0,
  reverb_wet_db: null, air_db: 0, compress: null, duck: null, fade_out: null, music: null, ride: null, low_cut_hz: null };
const same = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
function apply(r) {
  if (recState(r) === "off") S.prev[r.id] = clone(S.cfg[r.setting] ?? null);
  S.cfg[r.setting] = clone(r.value); S.applied.add(r.id);
  if (r.level === "suggest") (S.taken = S.taken || {})[r.id] = clone(r.value);
}
// ---------- suggestions new or changed since the project was saved ----------
// The same rules as hallnotes/update.py (used by `hallnotes update`): keep the two in step.
// The project records, in "suggestions", the value each suggested setting had when it was taken (applied, or turned
// off). For a project saved before that record existed, seedTaken records what its settings show.
function seedTaken(p) {
  const raw = (p && p.settings) || {}, taken = {};
  for (const r of S.recs.filter((x) => x.setting && x.level === "suggest")) {
    if (S.applied.has(r.id) && same(S.cfg[r.setting], r.value)) taken[r.id] = clone(r.value);
    else if (!S.applied.has(r.id) && r.setting in raw) taken[r.id] = clone(r.value);   // seen and turned off
  }
  return taken;
}
// The suggestions to offer: {id: {kind, old}} with kind "changed" (you have the old suggestion; the rule now
// suggests another value), "new" (not seen when the project was saved) or "unknown" (an older project applied it,
// and whether the difference is yours or the rule's isn't recorded). Values you set yourself and suggestions you
// turned off aren't offered.
function newSuggestions() {
  const out = {}, taken = S.taken || {};
  for (const r of (S.recs || []).filter((x) => x.setting && x.level === "suggest")) {
    const v = S.cfg[r.setting];
    if (same(v, r.value)) continue;
    if (r.id in taken) {
      if (S.applied.has(r.id) && same(v, taken[r.id]) && !same(taken[r.id], r.value)) out[r.id] = { kind: "changed", old: taken[r.id] };
    } else out[r.id] = { kind: S.applied.has(r.id) ? "unknown" : "new", old: v ?? null };
  }
  return out;
}
function useNewSuggestions() {
  const fresh = newSuggestions(), recs = S.recs.filter((r) => r.id in fresh);
  const unsure = recs.filter((r) => fresh[r.id].kind === "unknown");
  let take = recs;
  if (unsure.length && !confirm("This project was saved before Hallnotes recorded its suggestions, so these may be values you set yourself:\n\n" +
      unsure.map((r) => `${NAMES[r.setting] || r.setting}: you have ${valStr(S.cfg[r.setting] ?? null, r.setting)}, suggested ${valStr(r.value, r.setting)}`).join("\n") +
      "\n\nOK takes them too; Cancel keeps them and takes only the others."))
    take = recs.filter((r) => fresh[r.id].kind !== "unknown");
  take.forEach(apply);
  refresh();
  status(take.length ? `Took ${take.length} new or changed suggestion${take.length > 1 ? "s" : ""}: ${take.map((r) => NAMES[r.setting] || r.setting).join(", ")}.` : "Kept your values.");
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
  if (r.level === "suggest") (S.taken = S.taken || {})[r.id] = clone(r.value);   // seen and turned off: not offered again
}

// ---------- settings ----------
function num(obj, key, idx, stepv = 0.01, opts = {}) {
  const cur = idx == null ? obj[key] : (obj[key] || [])[idx];
  return h("input", { type: "number", class: opts.cls || "", step: stepv, value: cur ?? "", placeholder: opts.ph || "", onchange: (e) => {
    const v = e.target.value === "" ? null : parseFloat(e.target.value);
    if (idx == null) obj[key] = v; else { obj[key] = obj[key] || (opts.init ? clone(opts.init) : [null, null]); obj[key][idx] = v; }
    if (opts.after) opts.after(); drawWave();
  } });
}
// A time in the recording, shown and typed as m:ss.xx like the waveform (plain seconds are accepted too).
function tnum(obj, key, idx, opts = {}) {
  const cur = idx == null ? obj[key] : (obj[key] || [])[idx];
  return h("input", { type: "text", class: "time", value: cur == null ? "" : fmtIn(cur), placeholder: opts.ph || "m:ss.xx",
    title: "Minutes:seconds, as on the waveform (e.g. 1:23.45), to the millisecond if you need it (1:23.456). Plain seconds work too.", onchange: (e) => {
      const v = parseT(e.target.value);
      if (Number.isNaN(v)) { e.target.classList.add("bad"); status(`"${e.target.value}" isn't a time: use minutes:seconds, e.g. 1:23.45.`); return; }
      e.target.classList.remove("bad");
      const t = v == null ? null : r3(Math.min(S.a.duration, v));
      if (idx == null) obj[key] = t; else { obj[key] = obj[key] || (opts.init ? clone(opts.init) : [null, null]); obj[key][idx] = t; }
      e.target.value = t == null ? "" : fmtIn(t);
      if (opts.after) opts.after(); drawWave();
    } });
}
function toggle(label, on, onChange) {
  return h("label", { class: "chk" }, h("input", { type: "checkbox", checked: on, onchange: (e) => { onChange(e.target.checked); renderSettings(); drawWave(); } }), label);
}
// What each setting does and how, shown by its "i" button.
const HELP = {
  "Title": "The title written into the MP3 and website MP3 tags, which music players show. The WAV files have no tags, and " +
    "file names come from the recording's name. It starts as the recording's name without -RAW.",
  "Artist": "The artist written into the MP3 and website MP3 tags, which music players show. Empty leaves it out.",
  "Start before the music": "How much room sound to keep before the music start. Everything earlier (tuning, talk, entrance " +
    "applause) is cut from the master and the previews, and is shaded dark on the waveform. The fade-in runs over this " +
    "stretch. The end of the master is set by the fade-out: the silence after it is cut automatically.",
  "Opening reduction ends at": "Where the extra room reduction for the quiet opening stops, in RAW time. It belongs to " +
    "this piece: choosing a sound profile leaves it where you put it. Detected as about 10 s after the music starts.",
  "Fade in (s)": "Fades in from silence over this many seconds at the start of the master (after any cut), on a smooth curve, " +
    "so the master doesn't start abruptly on room sound. It's a length of time, not a point in the recording.",
  "Music span": "Where the music starts and ends (the green lines). Loudness is measured only over this span, so applause, talk and " +
    "room sound before and after don't count, and the reverb level is set from it. The master starts 'Start before the music' " +
    "seconds before it. Set it with Music start and Music end under the waveform.",
  "Applause duck": "Turns the applause down after the last note. From the time given (the dotted line) the level is lower by the " +
    "dB given (e.g. -6) for the rest of the recording. It drops over 50 ms, which sounds immediate but doesn't click. This " +
    "keeps applause from sounding louder than the music and stops the limiter reacting to it. Usually paired with a " +
    "fade-out. None removes it.",

  "Fade out": "Fades to silence between the two times (the solid orange line marks the start) on a smooth curve. Leave the end " +
    "empty to fade until the end of the file. After it, the reverb rings out and the silence at the end is cut.",
  "Reduction": "Lowers steady room noise (hiss, air conditioning) in the gaps without touching the music. Each 1/3-octave band is " +
    "turned down slowly while it's near the room's noise level and left alone when the music is above it, so it doesn't " +
    "flicker or sound underwater. Light: above about 900 Hz, up to 6 dB. Stronger: down to about 60 Hz rumble, up to 9 dB.",
  "Noise sample": "A stretch of room sound only (no music, applause or coughs), usually just before the first note. Room " +
    "reduction learns what the noise sounds like from it. Empty: it's estimated from the quietest moments.",
  "Opening": "Extra room reduction for a quiet opening, where noise is easiest to hear: 3 dB deeper and slower, learned from the " +
    "opening's own room sound. 'Over' raises the noise estimate by that many dB (more reduction; lower it to 1.5 if soft " +
    "notes suffer). It blends back to normal reduction over the 2 s after it ends (the blue dashed line), which you set " +
    "under This piece > Start and end.",
  "Reverb": "Adds a synthetic concert hall to a dry room. Slight is -17 dB and more is -12 dB of hall relative to the direct sound, " +
    "measured over the music span. Nothing below 180 Hz feeds it, so the bass stays clear.",
  "Hall": "The hall the reverb puts the music in. Small hall suits solo and chamber music, Concert hall most concerts, Large " +
    "hall an orchestra or choir, Church a long, dark stone space. The suggestion matches the recording's own room. Each hall " +
    "has its own decay time (RT60: how long it takes to die away, 60 dB quieter, at middle pitches); tick 'override' to " +
    "set another, untick it to go back to the hall's own.",
  "Air shelf 10 kHz": "Raises everything above about 10 kHz by this many dB, for the openness distant microphones lose. 0 is off.",
  "Width (side)": "Widens a narrow, near-mono recording: the difference between left and right (the side) is raised by this many dB " +
    "above 150 Hz, so the bass stays centred. 0 is off. Use it only when the recording sounds mono.",
  "Compression": "Evens out loud and soft passages by turning down whatever is above the threshold, by the ratio. Off by default: " +
    "in quiet passages it brings the room noise up with the music.",
  "Downward ride": "A slow level ride that only turns down: passages above the threshold are lowered (by the ratio) and quiet " +
    "passages and the room noise stay where they are. Use it to tame the climaxes so the rest can be louder.",
  "Target": "How loud the master is, in LUFS, measured over the music span (Start and end, below). -19 LUFS keeps the " +
    "dynamics and the room noise low; -14 is the level Spotify and YouTube play everything at.",
  "Ceiling": "The level no peak may go over, as a true peak (dBTP: including the peaks between samples). A look-ahead " +
    "limiter catches the peaks above it; the export reports where each file ends up.",
};
function field(label, ...kids) { return infoField(label, HELP[label], null, kids); }
// A labelled row with an "i" button that opens its help text, and an optional note under the controls
// (the Preferences dialog uses it for suggestions).
function infoField(label, help, note, kids) {
  const open = !!(help && S.helpOpen && S.helpOpen.has(label));
  const row = h("div", { class: "field" },
    h("label", {}, label, help ? h("button", { type: "button", class: "info", "aria-expanded": String(open),
      "aria-label": `What ${label} does`, title: "What does this do?", onclick: (e) => {
        S.helpOpen = S.helpOpen || new Set();
        const p = row.querySelector(".help"), now = p.hidden;
        p.hidden = !now; e.currentTarget.setAttribute("aria-expanded", String(now));
        now ? S.helpOpen.add(label) : S.helpOpen.delete(label);   // stays open when the tab redraws
      } }, "i") : null),
    h("div", { class: "inline" }, ...kids));
  if (note) row.append(h("p", { class: "note" }, note));
  if (help) row.append(h("p", { class: "help", hidden: !open }, help));
  return row;
}
function renderSettings() {
  const el = $("#tab-settings"); el.innerHTML = "";
  if (!S.a) return;
  const c = S.cfg;
  const dn = c.denoise == null ? "off" : typeof c.denoise === "string" ? c.denoise : "custom";
  const rv = c.reverb_wet_db == null ? "off" : c.reverb_wet_db === -12 ? "more" : c.reverb_wet_db === -17 ? "slight" : "custom";
  const sound = h("section", { class: "sound-box", "aria-label": "Sound profile: the settings a profile controls" },
    h("div", { class: "sound-head" }, h("h3", {}, "Sound profile"),
      S.demo ? null : h("button", { type: "button", class: "quiet small sound-edit", title: "My defaults (what new pieces start with) and your own profiles",
        onclick: openPrefs }, "Edit defaults and profiles…")),
    setPickerRow(),
    field("Reduction", h("select", { onchange: (e) => { c.denoise = e.target.value === "off" ? null : e.target.value; renderSettings(); } },
      ...["off", "light", "stronger"].concat(dn === "custom" ? ["custom"] : []).map((o) => h("option", { value: o, selected: o === dn }, o)))),
    field("Opening", toggle("extra reduction", !!c.opening, (on) => { keepOpening();
      c.opening = on ? Object.assign({ over_db: 3 }, openingTimes()) : null; })),
    c.opening ? field("", h("span", { class: "muted" }, "over"), num(c.opening, "over_db", null, 0.5), h("span", { class: "muted" }, "dB")) : null,
    field("Reverb", h("select", { onchange: (e) => { c.reverb_wet_db = { off: null, slight: -17, more: -12, custom: customReverb(c.reverb_wet_db) }[e.target.value]; renderSettings(); } },
      ...["off", "slight", "more", "custom"].map((o) => h("option", { value: o, selected: o === rv }, o))),
      rv === "custom" ? num(c, "reverb_wet_db", null, 0.5) : null),
    field("Hall", h("select", { onchange: (e) => { c.reverb_hall = e.target.value; renderSettings(); } },
      ...Object.entries(S.halls).map(([k, v]) => h("option", { value: k, selected: k === (c.reverb_hall || "concert") }, `${v.label} (${v.rt60} s)`)))),
    // The hall's own decay time unless overridden: ticking starts from the hall's own, unticking clears it.
    field("", toggle("override the hall's decay time", c.reverb_rt60 != null,
      (on) => c.reverb_rt60 = on ? ((S.halls[c.reverb_hall || "concert"] || {}).rt60 || 2.0) : null)),
    c.reverb_rt60 != null ? field("", h("span", { class: "muted" }, "decay (RT60)"), num(c, "reverb_rt60", null, 0.1,
      { after: () => { if (c.reverb_rt60 == null) renderSettings(); } }), h("span", { class: "muted" }, "s")) : null,
    field("Air shelf 10 kHz", num(c, "air_db", null, 0.5), h("span", { class: "muted" }, "dB")),
    field("Width (side)", num(c, "widen_db", null, 0.5), h("span", { class: "muted" }, "dB above 150 Hz")),
    field("Downward ride", toggle("on (keeps quiet parts, lowers peaks)", !!c.ride, (on) => c.ride = on ? keptOr("ride", { thr_db: -26, ratio: 1.8 }) : null)),
    c.ride ? field("", h("span", { class: "muted" }, "thr"), num(c.ride, "thr_db", null, 1), h("span", { class: "muted" }, "ratio"), num(c.ride, "ratio", null, 0.1)) : null,
    field("Target", num(c, "target_lufs", null, 0.5), h("span", { class: "muted" }, "LUFS")),
    field("Ceiling", num(c, "ceiling_db", null, 0.1), h("span", { class: "muted" }, "dBTP (true peak)")));
  el.append(...[
    sound,
    h("h3", { class: "piece-head" }, "This piece"),
    h("h3", { class: "sub" }, "MP3 tags"),
    field("Title", h("input", { type: "text", value: c.title || "", onchange: (e) => c.title = e.target.value })),
    field("Artist", h("input", { type: "text", value: c.artist || "", onchange: (e) => c.artist = e.target.value })),
    h("h3", { class: "sub" }, "Start and end (RAW time, minutes:seconds)"),
    field("Start before the music", num(c, "pre_roll", null, 0.1, { ph: "1" }), h("span", { class: "muted" }, "s"),
      effTrim(c) ? h("span", { class: "muted" }, `the master starts at ${fmt(effTrim(c)[0])}`) : h("span", { class: "muted" }, "nothing is cut")),
    c.pre_roll == null && c.trim && c.trim[1] ? field("", h("span", { class: "muted" }, `Also cut after ${fmt(c.trim[1])} (set by an earlier version).`),
      h("button", { class: "small", onclick: () => { migrateCfg(c, true); refresh(); } }, "remove")) : null,
    field("Fade in (s)", num(c, "fade_in", null, 0.1)),
    c.opening ? field("Opening reduction ends at", tnum(c.opening, "end", null)) : null,
    field("Music span", tnum(c, "music", 0), tnum(c, "music", 1)),
    field("Applause duck", tnum(c, "duck", 1, { ph: "none", init: [null, null, -6],
        after: () => { if (c.duck[1] == null) c.duck = null; else setDuck(c.duck[1], c.duck[2]); } }),
      num(c, "duck", 2, 1, { init: [null, null, -6], cls: "narrow", after: () => { if (c.duck && c.duck[1] == null) c.duck = null; } }),
      h("span", { class: "muted" }, "dB"),
      c.duck ? h("button", { class: "small", onclick: () => { c.duck = null; refresh(); } }, "none") : restoreBtn("duck")),
    field("Fade out", tnum(c, "fade_out", 0), tnum(c, "fade_out", 1, { ph: "end" }),
      c.fade_out ? h("button", { class: "small", onclick: () => { c.fade_out = null; refresh(); } }, "none") : restoreBtn("fade_out")),
    h("h3", { class: "sub" }, "Room noise sample"),
    field("Noise sample", tnum(c, "noise_region", 0), tnum(c, "noise_region", 1),
      c.noise_region ? h("button", { class: "small", onclick: () => { c.noise_region = null; refresh(); } }, "auto") : h("span", { class: "muted" }, "auto (quietest moments)"),
      restoreBtn("noise_region")),
    h("h3", { class: "sub" }, "Dynamics"),
    field("Compression", toggle("on (off by default: it lifts room noise in quiet passages)", !!c.compress, (on) => c.compress = on ? keptOr("compress", { thr_db: -36, ratio: 2 }) : null)),
    c.compress ? field("", h("span", { class: "muted" }, "thr"), num(c.compress, "thr_db", null, 1), h("span", { class: "muted" }, "ratio"), num(c.compress, "ratio", null, 0.1)) : null,
    h("h3", { class: "sub" }, "Raw JSON"),
    h("textarea", { rows: 8,
      onchange: (e) => { try { S.cfg = JSON.parse(e.target.value); refresh(); } catch (err) { status("JSON error: " + err.message); } } }, JSON.stringify(c, null, 1)),
  ].filter(Boolean));
}

// "custom" reverb starts from -14 unless the value is already a custom one (else the menu snaps back to slight/more)
const customReverb = (v) => (v == null || v === -12 || v === -17 ? -14 : v);
// ---------- sound presets and preferences ----------
const presetList = () => Object.entries((S.prefs && S.prefs.presets) || {});
HELP["Profile"] = "Where this piece's sound settings (this box) come from: My defaults, a preset or one of your profiles, worked out for this " +
  "recording (width only for a near-mono source, no room reduction for a very quiet room), or Custom, your own values. " +
  "Change any value in this box and the piece switches to Custom, starting from the profile's values; the profile itself " +
  "isn't changed (to change it, use Edit defaults and profiles). Switching to a profile keeps your " +
  "Custom values, so choosing Custom again brings them back. Profiles decide whether the opening gets extra reduction and " +
  "how much, but not where it ends: that is this piece's own time, under Start and end. To hear them side by side, " +
  "select a passage and click Compare profiles.\n\n" + "PRESET_ABOUTS";
// The profile menu: My defaults, built-in presets, then your named profiles (Defaults > Save as profile).
function setOptions(selected) {
  const sets = presetList(), mine = sets.filter(([, p]) => !p.builtin && !p.defaults);
  const opt = ([k, p]) => h("option", { value: k, selected: k === selected }, p.label);
  return [...sets.filter(([, p]) => p.defaults).map(opt), h("optgroup", { label: "Presets" }, ...sets.filter(([, p]) => p.builtin).map(opt)),
    mine.length ? h("optgroup", { label: "Your profiles" }, ...mine.map(opt)) : null];
}
const SET_KEYS = ["denoise", "opening", "reverb_wet_db", "air_db", "widen_db", "ride", "target_lufs", "ceiling_db"];
const SET_NAMES = { denoise: "Room reduction", opening: "Opening reduction", reverb_wet_db: "Reverb", air_db: "Air",
  widen_db: "Width", ride: "Downward ride", target_lufs: "Loudness target", ceiling_db: "Ceiling" };
// A set decides whether the opening gets extra reduction and how much (over_db). Where the opening is (its noise
// region and end time) belongs to the piece, so a piece that already has an opening keeps its times.
function withSet(cfg, settings) {
  const out = Object.assign(clone(cfg), clone(settings));
  const times = cfg.opening ? { region: cfg.opening.region, end: cfg.opening.end } : S.openingKeep ||
    (settings.opening && settings.opening.end != null ? { region: settings.opening.region, end: settings.opening.end }
      : settings.opening && S.a ? openingTimes() : null);
  if (settings.opening && times) out.opening = Object.assign(clone(times), { over_db: settings.opening.over_db });
  return out;
}
// The last values of settings you can switch off or clear, kept in the project, so switching one back on (or
// "restore") brings back your times and amounts instead of the defaults. The opening's are kept by keepOpening.
const KEEP_KEYS = ["fade_out", "noise_region", "duck", "compress", "ride"];
function keepAll() {
  if (!S.cfg || !S.kept) return;
  for (const k of KEEP_KEYS) if (S.cfg[k] != null) S.kept[k] = clone(S.cfg[k]);
}
const keptOr = (k, dflt) => clone((S.kept && S.kept[k]) || dflt);
function restoreBtn(k) {
  const v = S.kept && S.kept[k];
  if (S.cfg[k] != null || !v) return null;
  return h("button", { class: "small", title: "Bring back the values this had before it was cleared",
    onclick: () => { S.cfg[k] = clone(v); refresh(); } }, `restore ${valStr(v, k)}`);
}
// The piece's opening times (noise region and end), kept in the project while the opening reduction is off, so
// turning it back on (by hand or with a set) brings back your times, not the detected ones.
function keepOpening() {
  const o = S.cfg && S.cfg.opening;
  if (o && o.region && o.end != null) S.openingKeep = { region: clone(o.region), end: o.end };
}
const openingTimes = () => clone(S.openingKeep) ||
  { region: S.cfg.noise_region || S.a.quietest_second, end: r2((S.a.music_start || 0) + 10) };
// The part of a setting a set controls, for comparing a piece with a set.
const setPart = (k, v) => (k === "opening" ? (v ? { over_db: v.over_db } : null) : (v ?? null));
const setChanges = (cfg, settings) => SET_KEYS.filter((k) => !same(setPart(k, cfg[k]), setPart(k, settings[k])));
// Each set worked out for this recording: fetched once per recording, cleared when Preferences change the sets.
async function setsForPiece() {
  if (S.setCache && S.setCache.path === S.path) return S.setCache.sets;
  const path = S.path, ids = presetList().map(([id]) => id);
  const got = await Promise.all(ids.map((id) => api("/api/sound-preset", { path, preset: id }).catch(() => null)));
  const sets = {};
  ids.forEach((id, i) => { if (got[i]) sets[id] = got[i].settings; });
  if (path === S.path) S.setCache = { path, sets };
  return sets;
}
// The piece's sound comes from one source at a time, kept in the project as S.sound:
//   { set: a preset or set id, or "custom"; custom: your own values (kept while a preset is used); applied: the
//     values the chosen set gave, to notice when something else (a recommendation, Raw JSON) changes them }.
// A preset is read-only here: Customize copies it into Custom, which you then edit. Switching never loses Custom.
const soundOf = (cfg) => Object.fromEntries(SET_KEYS.map((k) => [k, setPart(k, cfg[k])]));
// Older projects have no S.sound: they use the set they match, else their own values become Custom.
async function initSound(p) {
  S.sound = (p && p.sound) ? clone(p.sound) : null;
  if (!S.sound && !p) S.sound = { set: "defaults", custom: null, applied: soundOf(S.cfg) };   // a new piece starts from My defaults
  if (!S.sound) {
    const sets = await setsForPiece(), now = soundOf(S.cfg);
    const match = Object.keys(sets).find((id) => same(soundOf(sets[id]), now));
    S.sound = match ? { set: match, custom: null, applied: now } : { set: "custom", custom: now, applied: null };
  }
  if (S.sound.set !== "custom" && !(S.prefs.presets || {})[S.sound.set])   // a set deleted since: its values are Custom now
    S.sound = { set: "custom", custom: soundOf(S.cfg), applied: null };
  renderSettings();
}
// After any change: Custom follows the fields; a preset changed from elsewhere turns into Custom.
function syncSound() {
  const s = S.sound;
  if (!s || !S.a) return;
  const now = soundOf(S.cfg);
  if (s.set === "custom") { s.custom = now; return; }
  if (same(now, s.applied)) return;
  const label = (S.prefs.presets[s.set] || {}).label || s.set;
  if (s.custom && !same(now, s.custom) && !confirm(`This changes sound settings that the "${label}" profile controls, so the piece would use ` +
      "Custom with the changed values, in place of your current Custom values.\n\nOK: make them your Custom values. " +
      `Cancel: undo the change and keep "${label}".`)) {
    const back = withSet(S.cfg, s.applied);
    for (const k of SET_KEYS) S.cfg[k] = back[k];
    refresh(); status(`Kept "${label}"; the change to its settings was undone.`);
    return;
  }
  Object.assign(s, { set: "custom", custom: now, applied: null });
  renderSettings();
  status(`This piece now uses Custom, starting from "${label}" with your change. "${label}" itself is unchanged.`);
}
function setPickerRow() {
  const s = S.sound || { set: "custom" }, isCustom = s.set === "custom";
  // after a choice the menu lets go of the keyboard: in Safari, arrow keys or a letter on a focused menu choose again
  const sel = h("select", { id: "set-pick", "aria-label": "Sound profile", onchange: (e) => { e.target.blur(); useSound(e.target.value); } },
    s.custom || isCustom ? h("option", { value: "custom", selected: isCustom }, "Custom (your own values)") : null,
    ...setOptions(isCustom ? null : s.set));
  const customize = !isCustom && !s.custom
    ? h("button", { class: "small", title: "Copy this profile's values into Custom and edit them there", onclick: customizeSound }, "Customize") : null;
  const note = isCustom ? "your own values: edit them below"
    : "change any value below and this piece uses Custom; the profile itself stays as it is";
  const row = field("Profile", sel, customize, h("span", { class: "muted set-state" }, note));
  if (!isCustom && s.applied) setsForPiece().then((sets) => {   // the set was changed (Defaults) after this piece used it
    if (!sets[s.set] || same(soundOf(sets[s.set]), s.applied)) return;
    row.querySelector(".set-state").textContent = "as it was when chosen; the profile has changed since";
    row.querySelector(".inline").insertBefore(h("button", { class: "small", title: "Use the profile's current values for this piece",
      onclick: () => useSound(s.set) }, "Update"), row.querySelector(".set-state"));
  });
  return row;
}
// Use a preset, your set or Custom. Custom is kept while a set is used, so nothing is lost and nothing is asked.
async function useSound(id) {
  if (!S.sound) return;
  const was = S.sound.set;
  keepOpening();
  if (id === "custom") {
    const next = withSet(S.cfg, S.sound.custom || soundOf(S.cfg));
    S.sound.set = "custom";
    for (const k of SET_KEYS) S.cfg[k] = next[k];
    refresh(); status("Using your Custom sound settings."); undoSound(was);
    return true;
  }
  const p = S.prefs.presets[id], sets = await busy(`Working out "${p.label}" for this recording…`, setsForPiece);
  if (!sets || !sets[id]) { renderSettings(); return false; }
  const next = withSet(S.cfg, sets[id]);
  for (const k of SET_KEYS) S.cfg[k] = next[k];
  Object.assign(S.sound, { set: id, applied: soundOf(S.cfg) });
  refresh();
  status(`Using "${p.label}".` + (S.sound.custom ? " Your Custom settings are kept." : "")); undoSound(was);
  return true;
}
// An Undo after the status line, back to the profile the piece used before (Custom values are kept, so nothing is lost).
function undoSound(was) {
  if (!was || was === S.sound.set) return;
  $("#status").append(" ", h("button", { class: "small", onclick: (e) => { e.currentTarget.remove(); useSound(was); } }, "Undo"));
}
function customizeSound() {
  Object.assign(S.sound, { set: "custom", custom: soundOf(S.cfg), applied: null });
  renderSettings(); markDirty();
  status("Custom now starts from these values. Change what you like; the presets stay as they are.");
}

const hasCustomSound = () => !!(S.sound && (S.sound.custom || (S.sound.set === "custom" && soundOf(S.cfg))));
function availableCompareProfiles() {
  const out = [];
  if (hasCustomSound()) out.push({ id: "custom", label: "Custom" });
  for (const [id, p] of presetList()) out.push({ id, label: p.label });
  return out;
}
function chosenCompareIds() {
  const avail = availableCompareProfiles().map((x) => x.id);
  if (!S.compareProfiles) return avail;
  const want = new Set(S.compareProfiles);
  return avail.filter((id) => want.has(id));
}
function openCompareDialog() {
  if (!previewRange()) return;   // nothing is added until Render, so Cancel leaves the variants as they were
  const dlg = $("#compare-dlg"), avail = availableCompareProfiles(), selected = new Set(chosenCompareIds());
  const boxes = avail.map(({ id, label }) => {
    const cb = h("input", { type: "checkbox", value: id, checked: selected.has(id) });
    return { id, cb, row: h("div", { class: "row" }, h("label", { class: "chk" }, cb, label)) };
  });
  const renderBtn = h("button", { type: "button", class: "primary", onclick: async () => {
    // all ticked is saved as no choice, so profiles made later are included too
    S.compareProfiles = boxes.every((b) => b.cb.checked) ? null : boxes.filter((b) => b.cb.checked).map((b) => b.id);
    markDirty(); dlg.close();
    await compareSets();
  } }, "Render selected");
  const sync = () => { renderBtn.disabled = !boxes.some((b) => b.cb.checked); };
  boxes.forEach((b) => b.cb.addEventListener("change", sync));
  sync();
  dlg.replaceChildren(
    h("div", { class: "prefs-head" },
      h("button", { type: "button", class: "dlg-close", "aria-label": "Close compare profiles", title: "Close (Esc)", onclick: () => dlg.close() }, "×"),
      h("h2", {}, "Compare profiles"),
      h("p", { class: "muted" }, "Choose which profiles to render for this selection. Your choice is remembered in this project.")),
    h("div", { style: "margin:10px 0;" }, ...boxes.map((b) => b.row)),
    h("div", { class: "row", style: "margin-top:14px;" },
      renderBtn,
      h("button", { type: "button", class: "quiet", onclick: () => { boxes.forEach((b) => { b.cb.checked = true; }); sync(); } }, "All"),
      h("button", { type: "button", class: "quiet", onclick: () => { boxes.forEach((b) => { b.cb.checked = false; }); sync(); } }, "None"),
      h("button", { type: "button", class: "quiet", onclick: () => dlg.close() }, "Cancel"))
  );
  dlg.showModal();
}

// Compare halls: one variant of the selection per hall (dsp/master.HALLS), each at its own decay time, with every other
// setting as the piece has it. "use this hall" then sets only the piece's Hall.
async function compareHalls() {
  const ex = previewExcerpt();
  if (!ex) return;
  const halls = Object.entries(S.halls);
  if (S.cfg.reverb_wet_db == null) { status("Reverb is off for this piece: turn it on in Settings to compare halls.", false, $("#sel-status")); return; }
  let n = 0;
  await busy(`Rendering ${halls.length} halls…`, async () => {
    for (const [id, hl] of halls) {
      n += 1;
      status(`Rendering ${hl.label} (${n} of ${halls.length})…`, true, $("#sel-status"));
      // Named first, like Compare profiles' rows ("Church, 3.5 s: …"), so the four rows differ at a glance.
      await renderVariant(ex, Object.assign(clone(S.cfg), { reverb_hall: id, reverb_rt60: null }), `${hl.label}, ${hl.rt60} s`, null, id);
    }
    await saveProject(true);
  }, { where: "#sel-status", button: "#btn-halls", progress: true });
  status(`Rendered the ${halls.length} halls, each at its own decay time` + (S.cfg.reverb_rt60 ? ` (not your RT60 of ${S.cfg.reverb_rt60} s)` : "") +
    ". Click one while playing to switch at the same moment; 'use this hall' sets it for the piece.", false, $("#sel-status"));
}

// Compare profiles: one variant of the selection per chosen sound profile, to switch between while playing.
async function compareSets() {
  const ex = previewExcerpt();
  if (!ex) return;
  const chosen = new Set(chosenCompareIds());
  const mine = chosen.has("custom") && S.sound && (S.sound.custom || (S.sound.set === "custom" && soundOf(S.cfg)));
  const sets = presetList().filter(([id]) => chosen.has(id));
  const custom = !!mine;
  if (!custom && !sets.length) return;
  let n = 0;
  const total = sets.length + (custom ? 1 : 0);
  await busy(`Rendering ${total} profile${total === 1 ? "" : "s"}…`, async () => {
    if (custom) {   // the piece's own (custom) sound first, to hear it against the sets
      status(`Rendering your Custom settings…`, true, $("#sel-status"));
      await renderVariant(ex, withSet(S.cfg, mine), "Custom", "custom");
    }
    for (const [id, p] of sets) {
      n += 1;
      status(`Rendering ${p.label} (${n} of ${sets.length})…`, true, $("#sel-status"));
      const r = await api("/api/sound-preset", { path: S.path, preset: id });
      await renderVariant(ex, withSet(S.cfg, r.settings), p.label, id);
    }
    await saveProject(true);
  }, { where: "#sel-status", button: "#btn-compare", progress: true });
  const loud = sets.some(([, p]) => p.prefs.target_lufs != null && p.prefs.target_lufs !== (S.cfg.target_lufs ?? -19));
  const what = [sets.length ? `${sets.length} profile${sets.length === 1 ? "" : "s"}` : "", custom ? "your Custom settings" : ""].filter(Boolean).join(" and ");
  status(`Rendered ${what}. Click one while playing to switch at the same moment.` +
    (loud ? " Profiles with a different loudness target play at that level: louder tends to sound better, so listen past it." : ""),
    false, $("#sel-status"));
}

// What each preference does ("i") and what to choose (the note under it). The values are the defaults for new
// projects and what the recommendations suggest; each piece keeps its own settings.
const PREF_HELP = {
  "Loudness target": "How loud new masters are, in LUFS, measured over the music only (applause and room before and after " +
    "don't count). The recommendations and new projects use it; each piece can still have its own target in Settings.",
  "True-peak ceiling": "The highest a peak may go after the loudness gain, in dBTP (true peak, which includes the peaks " +
    "between samples). A look-ahead limiter catches anything above it.",
  "Downward ride": "A slow level ride that only turns down: passages above the threshold come down by the ratio before the " +
    "loudness gain, so a loud piece can reach a higher target with less limiting, and quiet passages stay where they are.",
  "Reverb": "The synthetic hall added to new projects, in dB of hall relative to the direct sound. Slight is -17, more is -12. " +
    "Off adds none.",
  "Air shelf": "Raises everything above about 10 kHz, for the openness distant microphones lose. 0 is off.",
  "Width": "Raises the side (left minus right) above 150 Hz by this many dB, but only for recordings whose left/right " +
    "correlation is above the threshold: those that sound nearly mono. 0 never widens.",
  "Room reduction": "The room-noise reduction suggested for new projects. Light treats hiss above about 900 Hz, up to 6 dB; " +
    "stronger reaches down to about 60 Hz rumble, up to 9 dB. Off suggests none.",
  "Quiet room": "Rooms quieter than this at master level get no room reduction suggested: at that level, any reduction risks " +
    "the sound for little gain.",
  "Opening over": "For a quiet opening, the extra reduction raises its noise estimate by this many dB (more reduction).",
  "Room before music": "How much room sound to keep before the first note; the master fades in over it.",
  "Applause duck": "How far applause is turned down as it starts, so it doesn't sound louder than the music or make the " +
    "limiter react to it.",
  "Applause fade": "How long the applause fades out after the duck, before the reverb rings out.",
  "Detected times": "Whether new projects start with the detected music start and end, applause duck and fade-out applied. " +
    "Off: a new project covers the whole file and the detected times wait for you to check and apply them.",
  "Low cut suggested": "A 40 Hz low cut (in the EQ tab) is suggested for a recording when the sound below 40 Hz during " +
    "the music is more than this many dB against the music's total. The EQ itself belongs to each piece and starts flat.",
  "Noises listed": "How many of the likeliest noises the Noises tab lists for a recording. Show more adds as many again. " +
    "Changing it applies to recordings you open from now on.",
};
const PREF_NOTE = {
  "Loudness target": "Default -19. Spotify and YouTube play at about -14, Apple Music at -16; classical releases often sit " +
    "between -18 and -23. Lower keeps more dynamics and needs less limiting.",
  "True-peak ceiling": "Default -1.3. Streaming services ask for -1 or lower. The website MP3 always uses -1.6.",
  "Downward ride": "Default off. -26 dB and 1.8 kept a quiet opening untouched when a loud piece went to -14.",
  "Reverb": "Default more (-12). Slight for a room with some warmth; off when the hall already sounds right.",
  "Air shelf": "Default +1.5. Up to about 3; more also brings up hiss.",
  "Width": "Default +3 dB, only above 0.9 correlation (near mono). Wider recordings are left alone.",
  "Room reduction": "Default stronger. Light if stronger makes soft high notes sound dull.",
  "Quiet room": "Default -75 dBFS. Raise it (e.g. -70) to leave more rooms untouched.",
  "Opening over": "Default 3 dB. Lower it to 1.5 if soft opening notes suffer.",
  "Room before music": "Default 1 s.",
  "Applause duck": "Default -6 dB.",
  "Applause fade": "Default 5 s; 4 to 6 s sounds natural.",
  "Detected times": "Default off: check the detected times on the waveform first.",
  "Low cut suggested": "Default -30 dB: of four concert recordings, only one with clear rumble was above it (-25 dB); " +
    "the others were at -36 to -50.",
  "Noises listed": "Default 15. The list is in order of likelihood, so a longer one adds less likely events.",
};
function prefNum(P, key, step, opts = {}) {
  const v = opts.idx ? (P[key] || {})[opts.idx] : P[key];
  return h("input", { type: "number", step, value: v ?? "", class: opts.cls || "", "aria-label": opts.label || key, onchange: (e) => {
    const x = e.target.value === "" ? null : parseFloat(e.target.value);
    if (opts.idx) P[key] = Object.assign({}, P[key], { [opts.idx]: x }); else P[key] = x;
  } });
}
function openPrefs() {
  const info = S.prefs, P = clone(info.prefs);
  S.prefsPreset = "defaults";   // the fields open with My defaults
  let loaded = clone(P);        // the values last loaded, to tell whether the fields have unsaved changes
  const dlg = $("#prefs-dlg");
  const unit = (t) => h("span", { class: "muted" }, t);
  const pf = (label, ...kids) => infoField(label, PREF_HELP[label], PREF_NOTE[label], kids);
  function body() {
    const rv = P.reverb_wet_db == null ? "off" : P.reverb_wet_db === -12 ? "more" : P.reverb_wet_db === -17 ? "slight" : "custom";
    if (!info.presets[S.prefsPreset]) S.prefsPreset = "defaults";
    const presetSel = h("select", { "aria-label": "Load values from" }, ...setOptions(S.prefsPreset));
    const aboutOf = (k) => info.presets[k].about || (info.presets[k].builtin ? "" : "Your profile. Change what you like, then Save as profile with the same name to update it.");
    const about = h("p", { class: "note" }, aboutOf(presetSel.value));
    // Choosing loads that profile's values into the fields below; nothing is saved until you click a Save button.
    presetSel.onchange = () => {
      const p = info.presets[presetSel.value];
      if (!same(P, loaded) && !confirm(`Load "${p.label}" into the fields below? The changes you've made there, not saved yet, are replaced.`)) {
        presetSel.value = S.prefsPreset; return;
      }
      Object.assign(P, clone(p.prefs)); loaded = clone(P); S.prefsPreset = presetSel.value; redraw();
      $("#prefs-status").textContent = `Loaded "${p.label}". Change what you like, then save it below.`;
    };
    const mine = !info.presets[presetSel.value].builtin && !info.presets[presetSel.value].defaults;
    return [
      h("div", { class: "prefs-head" }, h("button", { type: "button", class: "dlg-close", "aria-label": "Close defaults",
          title: "Close without saving (Esc)", onclick: () => dlg.close() }, "×"), h("h2", {}, "Defaults and profiles"),
        h("p", { class: "muted" }, "My defaults are what new pieces start with, and what the recommendations suggest. " +
          "Save as profile keeps these values under a name instead, to choose for a piece in Settings. Pieces you've already " +
          "started keep their own settings.")),
      h("div", { class: "field preset-pick" }, h("label", {}, "Load values from"),
        h("div", { class: "inline" }, presetSel,
          mine ? h("button", { type: "button", class: "quiet small", onclick: async () => {
            const name = info.presets[presetSel.value].label;
            if (!confirm(`Delete the profile "${name}"? This can't be undone.`)) return;
            try {
              const r = await api("/api/pref-sets/delete", { path: name });
              info.presets = r.presets; S.prefsPreset = "defaults"; S.setCache = null; redraw(); renderSettings();
              $("#prefs-status").textContent = `Deleted "${name}".`;
            } catch (e) { $("#prefs-status").textContent = e.message; }
          } }, "Delete") : null), about),
      h("h3", {}, "Level"),
      pf("Loudness target", prefNum(P, "target_lufs", 0.5), unit("LUFS")),
      pf("True-peak ceiling", prefNum(P, "ceiling_db", 0.1), unit("dBTP")),
      pf("Downward ride", h("label", { class: "chk" }, h("input", { type: "checkbox", checked: !!P.ride, onchange: (e) => {
          P.ride = e.target.checked ? { thr_db: -26, ratio: 1.8 } : null; redraw(); } }), "on"),
        P.ride ? [unit("thr"), prefNum(P, "ride", 1, { idx: "thr_db", cls: "narrow", label: "Ride threshold" }), unit("dB, ratio"),
          prefNum(P, "ride", 0.1, { idx: "ratio", cls: "narrow", label: "Ride ratio" })] : null),
      h("h3", {}, "Space and tone"),
      pf("Reverb", h("select", { "aria-label": "Reverb", onchange: (e) => {
          P.reverb_wet_db = { off: null, slight: -17, more: -12, custom: customReverb(P.reverb_wet_db) }[e.target.value]; redraw(); } },
        ...["off", "slight", "more", "custom"].map((o) => h("option", { value: o, selected: o === rv }, o))),
        rv === "custom" ? [prefNum(P, "reverb_wet_db", 0.5, { cls: "narrow" }), unit("dB")] : null),
      pf("Air shelf", prefNum(P, "air_db", 0.5), unit("dB at 10 kHz")),
      pf("Width", prefNum(P, "widen_db", 0.5, { cls: "narrow" }), unit("dB, when L/R correlation is above"),
        prefNum(P, "widen_corr_above", 0.01, { cls: "narrow", label: "Correlation threshold" })),
      h("h3", {}, "Room noise"),
      pf("Room reduction", h("select", { "aria-label": "Room reduction", onchange: (e) => {
          P.denoise_default = e.target.value === "off" ? null : e.target.value; } },
        ...["off", "light", "stronger"].map((o) => h("option", { value: o, selected: o === (P.denoise_default ?? "off") }, o)))),
      pf("Quiet room", unit("leave alone below"), prefNum(P, "quiet_room_at_target_db", 1, { cls: "narrow" }), unit("dBFS at master level")),
      pf("Opening over", prefNum(P, "opening_over_db", 0.5, { cls: "narrow" }), unit("dB")),
      pf("Low cut suggested", unit("above"), prefNum(P, "low_cut_suggest_db", 1, { cls: "narrow", label: "Low cut suggested above" }),
        unit("dB of rumble below 40 Hz")),
      h("h3", {}, "Start and end"),
      pf("Room before music", prefNum(P, "head_room_s", 0.1, { cls: "narrow" }), unit("s")),
      pf("Applause duck", prefNum(P, "duck_db_ensemble", 1, { cls: "narrow" }), unit("dB")),
      pf("Applause fade", prefNum(P, "applause_fade_s", 0.5, { cls: "narrow" }), unit("s")),
      pf("Detected times", h("label", { class: "chk" }, h("input", { type: "checkbox", checked: !!P.auto_timing,
        onchange: (e) => { P.auto_timing = e.target.checked; } }), "apply to new projects")),
      h("h3", {}, "Noises"),
      pf("Noises listed", prefNum(P, "noise_list_first", 1, { cls: "narrow" }), unit("first, then Show more")),
      h("h3", {}, "Your repair presets"),
      Object.keys(S.repairSaved || {}).length ? h("ul", { class: "repair-presets" },
        ...Object.entries(S.repairSaved).sort(([a], [b]) => a.localeCompare(b)).map(([n, p]) => h("li", {},
          h("span", {}, n), h("span", { class: "muted" }, ` based on ${presetName(p.base)}${p.about ? ": " + p.about : ""} `),
          h("button", { type: "button", class: "quiet small", onclick: async () => {
            if (!confirm(`Delete the repair preset "${n}"? Repairs already made with it keep their values.`)) return;
            try {
              const r = await api("/api/repair-presets/delete", { path: n });
              S.repairSaved = r.repair_saved; redraw(); renderRepairs(); renderNoises();
              $("#prefs-status").textContent = `Deleted the repair preset "${n}".`;
            } catch (e) { $("#prefs-status").textContent = e.message; }
          } }, "Delete"))))
        : h("p", { class: "muted" }, "None yet. Adjust a repair, then click Save as repair preset… to keep its values for that kind of noise."),
      h("p", { class: "muted prefs-path" }, `Saved in ${info.path}`),
      saveAs ? h("div", { class: "save-as" },
        h("label", { for: "set-name" }, "Name of the new profile"),
        h("input", { id: "set-name", type: "text", maxlength: 40, placeholder: "e.g. Small church, dry room", value: saveAs.name,
          oninput: (e) => { saveAs.name = e.target.value; },
          onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); saveSet(); } } }),
        h("button", { type: "button", class: "primary small", onclick: saveSet }, "Save profile"),
        h("button", { type: "button", class: "small", onclick: () => { saveAs = null; redraw(); } }, "Cancel")) : null,
      h("div", { class: "prefs-foot" },
        h("button", { type: "button", class: "quiet small", onclick: () => {
          Object.assign(P, clone(info.defaults)); redraw();
          $("#prefs-status").textContent = "Filled in the Hallnotes defaults. Save to keep them.";
        } }, "Reset to defaults"),
        h("span", { id: "prefs-status", class: "muted", role: "status", "aria-live": "polite" }),
        h("button", { type: "button", onclick: () => dlg.close() }, "Cancel"),
        h("button", { type: "button", title: "Keep these values as a named profile, to choose for pieces or start from later",
          onclick: () => { const cur = info.presets[S.prefsPreset];   // editing one of your profiles: offer its name
            saveAs = { name: cur && !cur.builtin && !cur.defaults ? cur.label : "" }; redraw(); $("#set-name").focus(); } }, "Save as profile…"),
        h("button", { type: "button", class: "primary", title: "Use these values for new projects and the recommendations",
          onclick: savePrefs }, "Save as my defaults")),
    ];
  }
  let saveAs = null;
  async function saveSet() {
    const name = saveAs.name.trim().replace(/\s+/g, " ");
    if (!name) { $("#prefs-status").textContent = "Give the profile a name first."; $("#set-name").focus(); return; }
    if (info.presets["u:" + name] && !confirm(`Replace your profile "${name}" with these values?`)) return;
    try {
      const r = await api("/api/pref-sets", { name, values: P });
      info.presets = r.presets; S.prefsPreset = r.id; loaded = clone(P); saveAs = null; S.setCache = null; redraw();
      $("#prefs-status").textContent = `Saved the profile "${name}". It's in the menus here and in Settings.`;
      renderSettings();
    } catch (e) { $("#prefs-status").textContent = e.message; }
  }
  function redraw() { const keep = dlg.scrollTop; dlg.replaceChildren(...body().filter(Boolean)); dlg.scrollTop = keep; }
  async function savePrefs() {
    try {
      const r = await api("/api/prefs", { values: P }, "PUT");
      S.prefs.prefs = r.prefs; S.prefs.presets = r.presets; S.setCache = null;
      dlg.close(); renderSettings();
      if (S.path && S.a) {
        const rr = await api("/api/recommend", { path: S.path });
        S.recs = rr.recommendations; renderRecs();
        status("My defaults saved. New pieces and the recommendations use them; this piece's settings are unchanged.");
      } else status("My defaults saved.");
    } catch (e) { $("#prefs-status").textContent = e.message; }
  }
  redraw();
  dlg.showModal();
}

// ---------- repairs ----------
// A sniff lasts longer than the part the detector marks: on 51 sniffs mixed into five recordings
// (tools/sniff_eval.py), a repair from 0.05 s before its start to 0.4 s after it removed as much as one given the
// sniff's real length (0.29 / 0.28 dB left), while one ending 0.15 s after its start left nearly three times as much.
function repairSniff(c) { return addRepair(c.t0 - 0.05, Math.max(c.t1 + 0.05, c.t0 + 0.4), "sniff"); }
// The preset suggested for a listed noise (suggest.py), on its button. An analysis made before suggestions has none,
// so a sniff keeps its own button there.
const suggestionOf = (c) => c.suggest || (c.guess.startsWith("sniff") ? { preset: "sniff", why: "it sounds like a sniff" } : null);
function repairSuggested(c) {
  const p = suggestionOf(c).preset;
  return p === "sniff" ? repairSniff(c) : addRepair(c.t0 - 0.05, c.t1 + 0.05, p);
}
function addRepair(a, b, preset) {
  S.cfg.repairs = S.cfg.repairs || [];
  const r = { preset, events: [[r3(a), r3(b)]], enabled: true };
  if (preset.startsWith("u:")) useSavedPreset(r, preset.slice(2));
  S.cfg.repairs.push(r);
  S.cfg.repairs.sort((x, y) => x.events[0][0] - y.events[0][0]);
  refresh();
  return r;
}
// Repairs run one after another in the order of the list, which is kept in time order (by start) after any change,
// so their numbers on the cards and on the waveform go left to right. The sort keeps the order of repairs that start
// together, so a second pass stays after the repair it works on.
function sortRepairs() {
  const reps = S.cfg && S.cfg.repairs;
  if (!reps || reps.every((r, i) => i === 0 || reps[i - 1].events[0][0] <= r.events[0][0])) return;
  reps.sort((x, y) => x.events[0][0] - y.events[0][0]);
}
// After adding a repair: the Repairs tab, with the new card at the top of the panel (just under the tabs) and lit up,
// and its region on the waveform and spectrogram drawn stronger, so it's clear which one was added.
function showNewRepair(r) {
  const i = S.cfg.repairs.indexOf(r);
  showTab("repairs");
  if (i < 0) return;
  S.hiRepair = i; drawWave();
  const card = document.querySelector(`#tab-repairs .repair[data-i="${i}"]`);
  if (card) toPanelTop(card);
}
// Scroll the side panel so that el is at its top, just under the tabs, and light it up for a moment.
function toPanelTop(el) {
  const R = $(".right");
  if (getComputedStyle(R).position === "sticky") {   // the panel scrolls on its own: move it, not the page
    const tabs = R.querySelector(".tabs");
    R.scrollTop += el.getBoundingClientRect().top - R.getBoundingClientRect().top - (tabs ? tabs.offsetHeight : 0) - 8;
  } else el.scrollIntoView({ block: "start" });   // a narrow window: the panel is under the waveform
  el.classList.add("flash"); setTimeout(() => el.classList.remove("flash"), 1500);
}
// Show a repair's card in the Repairs tab, from a click on its number on the waveform, and light it up.
function focusRepair(i) {
  S.hiRepair = i;
  showTab("repairs");
  const card = document.querySelector(`#tab-repairs .repair[data-i="${i}"]`);
  if (card) { card.scrollIntoView({ block: "nearest", behavior: "smooth" }); card.classList.add("flash"); setTimeout(() => card.classList.remove("flash"), 1200); }
  drawWave();
}
// Repair again here: a second repair on the same span, run right after this one on what it left. Stacking two is
// sometimes better than one stronger repair: a broad one, then a narrow one at the noise's pitch (Adjust's Range),
// leaves the music elsewhere alone. It starts from the same preset, with nothing adjusted.
function repairAgain(i) {
  const r = S.cfg.repairs[i];
  S.cfg.repairs.splice(i + 1, 0, { preset: r.preset, events: r.events.map((e) => e.slice()), enabled: true });
  refresh();
}
// A repair's preset or aggressive changed: save, update its description, and if its After is playing,
// switch to the new version at the same place.
function repairChanged(i) {
  markDirty();
  if (isAB(i, "after") && !$("#player").paused) playAB(i, "after"); else renderRepairs();
}
// Names shown in the menus. Settings files keep the preset keys (cough_fill, low_thud…).
const presetName = (k) => ({ cough_fill: "cough" })[k] || k.replace(/_/g, " ");
// ---------- your repair presets ----------
// A preset of yours is a built-in preset plus the values you adjusted (preferences.save_repair_preset). Choosing one
// copies its values into the repair, which keeps its name in `saved`: the project then renders the same anywhere, and
// changing or deleting the preset later leaves repairs already made with it alone.
function repairOptions(selected) {
  const mine = Object.keys(S.repairSaved || {}).sort((a, b) => a.localeCompare(b));
  if (selected && selected.startsWith("u:") && !mine.includes(selected.slice(2))) mine.push(selected.slice(2));  // deleted since
  return [...Object.entries(S.presets).map(([k, lab]) => h("option", { value: k, selected: k === selected, title: lab }, presetName(k))),
    mine.length ? h("optgroup", { label: "Your presets" }, ...mine.map((n) => h("option", { value: "u:" + n, selected: "u:" + n === selected,
      title: (S.repairSaved[n] || {}).about || "" }, n))) : null];
}
function useSavedPreset(r, name) {
  const p = S.repairSaved[name];
  if (!p) return;
  r.preset = p.base; r.params = JSON.parse(JSON.stringify(p.params));
  if (p.below_hz != null) r.below_hz = p.below_hz; else delete r.below_hz;
  r.saved = name;
  delete r.aggressive; delete r.adjusted; delete r.before_adjust;
}
// The repair card's menu: a built-in preset (your other values are dropped) or one of your presets. A Range you set
// (from a box on the spectrogram, in Adjust or by dragging its edges) is kept: it says where the noise is, which
// doesn't change with the recipe.
function chooseRepairPreset(r, i, value) {
  const range = ownRange(r);
  if (r.adjusted) resetRepair(r);
  if (value.startsWith("u:")) useSavedPreset(r, value.slice(2));
  else {
    if (r.saved) { delete r.params; delete r.below_hz; delete r.saved; }
    r.preset = value;
  }
  if (range) adjustRepairTo(i, range);
  repairChanged(i);
}
// The Range of an adjusted repair, when it differs from its preset's: { lowcut, below_hz }, else null.
function ownRange(r) {
  if (!r.adjusted) return null;
  const v = repairValues(r), p = S.repairValues.presets[r.preset] || {};
  const range = { lowcut: v.lowcut, below_hz: v.below_hz ?? null };
  return range.lowcut !== p.lowcut || range.below_hz !== (p.below_hz ?? null) ? range : null;
}
// Save as repair preset…: the adjusted repair's values under a name, for every recording. The repair then uses it.
async function saveRepairPreset(r, name, about) {
  const v = repairValues(r), params = Object.assign({}, r.params);
  ADJ().forEach((k) => { params[k] = v[k]; });
  const res = await api("/api/repair-presets", { name, preset: { base: r.preset, params, below_hz: v.below_hz ?? null, about } });
  S.repairSaved = res.repair_saved;
  r.saved = res.name; r.params = params;
  if (v.below_hz != null) r.below_hz = v.below_hz; else delete r.below_hz;
  delete r.adjusted; delete r.before_adjust; S.savingPreset = null;
  markDirty(); refresh();
  return res.name;
}
// Propose to Hallnotes: a new issue on GitHub, filled in from the repair preset and what Verify measures for this
// repair. It opens in the web browser, where you read it and submit it yourself; nothing is sent from here.
function proposalUrl(name, p, rows) {
  const q = new URLSearchParams({ template: "repair-preset.yml", title: `Repair preset: ${name}`, name,
    noise: p.about || "", base: p.base, values: JSON.stringify({ params: p.params, below_hz: p.below_hz }, null, 1),
    verify: (rows || []).map((x) => `${x.band} Hz: ${x.orig_max} -> ${x.fixed_max} dB (surroundings ${x.sur_min} to ${x.sur_max}): ${x.state}`).join("\n"),
    version: S.version || "" });
  return "https://github.com/sstewart-architect/hallnotes/issues/new?" + q.toString();
}
async function proposeRepairPreset(r, out) {
  const p = S.repairSaved[r.saved];
  if (!p) { out.replaceChildren(h("p", { class: "bad" }, `"${r.saved}" is no longer one of your presets.`)); return; }
  await busy("Measuring the repair for the proposal…", async () => {
    const res = await api("/api/verify", { path: S.path, config: S.cfg, event: r.events[0] });
    await api("/api/open-url", { url: proposalUrl(r.saved, p, res.rows) });
    out.replaceChildren(h("p", { class: "muted" }, "A new issue opened in your web browser, filled in with this preset's " +
      "values and what Verify measured here. Read it, say what the noise is if you haven't, and click Submit there."));
  });
}
function renderRepairs() {
  const el = $("#tab-repairs"); el.innerHTML = "";
  if (!S.a) return;
  el.append(h("p", { class: "muted" }, "Repairs run on the RAW audio, in time order, before room reduction and reverb. Verify each one by measurement, then listen at its time."));
  (S.cfg.repairs || []).forEach((r, i) => {
    const out = h("div");
    const ev = r.events[0], prev = S.cfg.repairs[i - 1];
    const again = prev && prev.events[0][0] === ev[0] && prev.events[0][1] === ev[1];
    el.append(h("div", { class: "repair", "data-i": i,
        onmouseenter: () => { S.hiRepair = i; drawWave(); }, onmouseleave: () => { if (S.hiRepair === i) { S.hiRepair = null; drawWave(); } } },
      h("div", { class: "row" },
        h("b", { class: "rnum", title: "This repair's number, also shown on the waveform. Repairs run in this order." }, String(i + 1)),
        h("input", { type: "checkbox", checked: r.enabled !== false, onchange: (e) => { r.enabled = e.target.checked; drawWave(); markDirty(); } }),
        tnum(ev, 0, null), "–", tnum(ev, 1, null),
        h("select", { onchange: (e) => chooseRepairPreset(r, i, e.target.value) }, ...repairOptions(r.saved ? "u:" + r.saved : r.preset)),
        h("label", { class: "chk", title: "For a noise the preset leaves audible: reaches 0.2 s further each side and pulls the whole region down to the level around it, at every frequency. Only what sounds both before and after is kept, so a note that starts or stops under the noise can be lowered too." },
          h("input", { type: "checkbox", checked: !!r.aggressive, onchange: (e) => { r.aggressive = e.target.checked || undefined; repairChanged(i); } }), "aggressive")),
      h("div", { class: "muted", style: "margin:4px 0" }, ((r.saved ? `Your preset "${r.saved}"` +
          ((S.repairSaved[r.saved] || {}).about ? `: ${S.repairSaved[r.saved].about}` : "") + `, based on ${presetName(r.preset)}`
          : S.presets[r.preset] || "custom parameters") +
        (r.adjusted ? `, adjusted: ${adjustSummary(r)}.` : "") +
        (r.aggressive ? ". Aggressive: 0.2 s more each side, the whole region pulled down to the quieter side around it at every frequency." : "") +
        "").replace(/([^.])$/, "$1.") + (again ? ` Runs after repair ${i}, on what it left.` : "")),
      adjustPanel(r, i),
      h("div", { class: "row" },
        h("button", { class: `small ${isAB(i, "before") ? "on" : ""}`, title: "The recording as it is: 3 s around the noise, at master gain",
          onclick: () => playAB(i, "before") }, "Before"),
        h("button", { class: `small ${isAB(i, "after") ? "on" : ""}`, title: "The same 3 s with this repair (and any others in those seconds). Switch while playing to compare; your place is kept.",
          onclick: () => playAB(i, "after") }, "After"),
        rangeOnlyBox(r, i),
        h("button", { class: "small", onclick: () => verify(r, out) }, "Verify"),
        h("button", { class: "small", onclick: () => spectro(r, out) }, "Spectrogram before / after"),
        h("button", { class: "small", onclick: () => { S.view = [Math.max(0, ev[0] - 2), Math.min(S.a.duration, ev[1] + 2)]; S.sel = [Math.max(0, ev[0] - 1.5), Math.min(S.a.duration, ev[1] + 1.5)]; updateSel(); drawWave(); } }, "Zoom"),
        h("button", { class: "small", title: "Add a second repair on the same span, run after this one on what it left. For example: this one broad, then a second limited to the noise's pitch under Adjust.",
          onclick: () => repairAgain(i) }, "Repair again here"),
        h("button", { class: "small", title: "List other noises in the recording shaped like this one, to repair them the same way",
          onclick: () => findMore(i) }, "Find more like this"),
        h("button", { class: "small", onclick: () => { S.cfg.repairs.splice(i, 1); refresh(); } }, "Remove")),
      similarList(r),
      out));
  });
  if (!(S.cfg.repairs || []).length) el.append(h("p", { class: "muted" }, "No repairs. Add one from a selection, or from the Noises tab."));
}
// Range only: plays this repair's Before and After with only its Range left in (eq.js rangeSections), to hear whether
// the noise is there. Shown when the repair works on part of the range. Ticking it starts Before if this repair isn't
// playing yet.
function rangeOnlyBox(r, i) {
  const g = repairRange(r);
  if (!g) return null;
  const txt = g.lo && g.hi ? `${g.lo}–${g.hi} Hz` : g.lo ? `${g.lo} Hz and up` : `up to ${g.hi} Hz`;
  return h("label", { class: "chk", title: `Play Before and After with only ${txt} left in. If you hear the noise clearly, the range is right; if you hear only hiss or hum, it isn't.` },
    h("input", { type: "checkbox", "aria-label": "Range only", checked: S.rangeOnly === r, onchange: (e) => {
      S.rangeOnly = e.target.checked ? r : null;
      if (e.target.checked && !(S.ab && S.ab.i === i)) playAB(i, "before"); else { renderRepairs(); liveEq(true); }
    } }), `range only (${txt})`);
}
// ---------- adjusting a repair ----------
// A repair is a preset's values (repair.PRESETS), changed by Aggressive. Adjust shows the five that matter most to
// the ear, plus the top of the range, and changing one writes all of them into the repair, so it keeps sounding the
// same apart from that change: an aggressive repair becomes an adjusted one, with Aggressive's values and its wider
// times. Reset puts back the repair as it was before. The preset itself is never changed.
const ADJ = () => (S.repairValues && S.repairValues.adjustable) || [];
// What an adjusted repair does differently, in a few words, so stacked repairs on the same span can be told apart
// without opening Adjust: its range, and which side it compares with if that is the quieter one.
function adjustSummary(r) {
  if (!S.repairValues) return "see Adjust";
  const v = repairValues(r), parts = [];
  const lo = v.lowcut && v.lowcut > 20 ? Math.round(v.lowcut) : null, hi = v.below_hz ? Math.round(v.below_hz) : null;
  if (lo && hi) parts.push(`${lo}–${hi} Hz only`);
  else if (lo) parts.push(`${lo} Hz and up`);
  else if (hi) parts.push(`up to ${hi} Hz`);
  if (v.refmode === "min") parts.push("compares with the quieter side");
  if (v.mode === "fill") parts.push("fills with room sound");
  return parts.length ? parts.join(", ") : "see Adjust";
}
// A repair's Range as {lo, hi} in Hz (either may be null: no limit that side), or null if it works on every frequency.
function repairRange(r) {
  if (!S.repairValues) return null;
  const v = repairValues(r);
  const lo = v.lowcut && v.lowcut > 20 ? Math.round(v.lowcut) : null, hi = v.below_hz ? Math.round(v.below_hz) : null;
  return lo || hi ? { lo, hi } : null;
}
function repairValues(r) {
  const V = S.repairValues, p = V.presets[r.preset] || {}, own = r.params || {};
  const v = Object.assign({}, p);
  ADJ().forEach((k) => { if (own[k] !== undefined) v[k] = own[k]; });
  if (r.below_hz !== undefined) v.below_hz = r.below_hz;
  if (r.aggressive) ADJ().forEach((k) => { if (V.aggressive[k] !== undefined) v[k] = V.aggressive[k]; });
  return v;
}
function adjustRepair(i, key, value) { adjustRepairTo(i, { [key]: value }); }
function adjustRepairTo(i, values) {
  const r = S.cfg.repairs[i], V = S.repairValues, v = repairValues(r);
  if (!r.adjusted) r.before_adjust = JSON.parse(JSON.stringify({ events: r.events, aggressive: !!r.aggressive,
    params: r.params ?? null, below_hz: r.below_hz ?? null, saved: r.saved ?? null }));
  if (r.aggressive) {   // what Aggressive did, written out: its values (a click keeps its short window) and wider times
    const agg = Object.assign({}, V.aggressive);
    if ((V.presets[r.preset] || {}).n < 2048) { delete agg.n; delete agg.hop; delete agg.smooth; }
    r.params = Object.assign({}, r.params, agg);
    r.events = r.events.map(([a, b]) => [r3(Math.max(0, a - V.extend_s)), r3(Math.min(S.a.duration, b + V.extend_s))]);
    delete r.aggressive;
  }
  Object.assign(v, values);
  r.params = Object.assign({}, r.params);
  ADJ().forEach((k) => { r.params[k] = v[k]; });
  r.below_hz = v.below_hz;
  r.adjusted = true;
  refresh();
}
function resetRepair(r) {
  const b = r.before_adjust || {};
  if (b.events) r.events = b.events;
  if (b.aggressive) r.aggressive = true; else delete r.aggressive;
  if (b.params) r.params = b.params; else delete r.params;
  if (b.below_hz != null) r.below_hz = b.below_hz; else delete r.below_hz;
  if (b.saved) r.saved = b.saved; else delete r.saved;
  delete r.adjusted; delete r.before_adjust;
}
const REPAIR_HELP = {
  "Range": "The frequencies the repair works on, in Hz. Nothing outside them is touched. Narrow it to spare the music: " +
    "a low thud needs only the lows (e.g. 20 to 350), a hiss or breath only the highs (e.g. 900 and up). Leave To empty for no upper limit.\n" +
    "Set range to the noise finds it for you, from where the noise stands out between the repair's start and end; the " +
    "spectrogram outlines it. First set the start and end just around the noise: in a longer span something else can " +
    "stand out more, and then it says so and makes no guess. Add a narrow second pass adds a repair on the same span in that range only, comparing " +
    "with the quieter side: after a broad repair, it takes what is left of a beep or whistle and leaves the music. " +
    "Use it on the broad repair as it is; don't set its range first, or the broad pass becomes narrow too.\n" +
    "Range only, beside Before and After, plays them with only this range left in: if you hear the noise clearly, the " +
    "range is right; if you hear only hiss or hum, it isn't.",
  "Strength": "How far above its surroundings a sound must be to count as noise, in dB (it counts fully 6 dB higher). " +
    "Lower removes more: -60 pulls everything down to the level around it; 0 takes only what clearly stands out.",
  "Fade": "How long the repair fades in and out at each edge, in milliseconds. 30 to 50 avoids audible seams; " +
    "shorter keeps a repair from reaching into a note right beside it.",
  "Compare with": "The repair compares the noise with the sound just before and just after it. The louder side keeps " +
    "anything heard on either side, so a note that starts or stops under the noise survives. The quieter side removes more.",
  "Method": "Clamp turns each frequency down to its level around the noise. Fill replaces the noise with room sound " +
    "from beside it, which suits a cough in a quiet passage.",
};
function adjustPanel(r, i) {
  if (!S.repairValues) return null;
  const unit = (t) => h("span", { class: "muted" }, t);
  const v = repairValues(r), num = (key, step, scale, opts = {}) => h("input", { type: "number", step, class: "narrow",
    "aria-label": opts.label || key, value: v[key] == null ? "" : +(v[key] * scale).toFixed(3), placeholder: opts.placeholder || "",
    onchange: (e) => adjustRepair(i, key, e.target.value === "" ? (opts.empty ?? null) : parseFloat(e.target.value) / scale) });
  const sel = (key, label, opts) => h("select", { "aria-label": label, onchange: (e) => adjustRepair(i, key, e.target.value) },
    ...opts.map(([val, txt]) => h("option", { value: val, selected: v[key] === val }, txt)));
  const f = (label, ...kids) => infoField(label, REPAIR_HELP[label], null, kids);
  const open = !!(r.adjusted || (S.adjustOpen && S.adjustOpen.has(r)));
  return h("details", { class: "adjust", open, ontoggle: (e) => {
      S.adjustOpen = S.adjustOpen || new Set(); if (e.target.open) S.adjustOpen.add(r); else S.adjustOpen.delete(r); } },
    h("summary", {}, r.adjusted ? "Adjust (changed)" : "Adjust"),
    f("Range", unit("from"), num("lowcut", 10, 1, { label: "Range from", empty: 20 }), unit("to"),
      num("below_hz", 10, 1, { label: "Range to", placeholder: "top" }), unit("Hz")),
    h("div", { class: "row" },
      h("button", { class: "small", title: "Find where in pitch the noise between this repair's start and end stands out, and set Range there. Set the start and end just around the noise first.",
        onclick: () => setRangeToNoise(i) }, "Set range to the noise"),
      h("button", { class: "small", title: "Add a second repair on the same span, only in the noise's range, comparing with the quieter side. It runs on what this one left.",
        onclick: () => addNarrowPass(i) }, "Add a narrow second pass")),
    S.rangeFound && S.rangeFound.get(r) ? h("p", { class: "muted", role: "status" }, S.rangeFound.get(r)) : null,
    f("Strength", num("thr_db", 1, 1, { label: "Strength", empty: 0 }), unit("dB above the surroundings")),
    f("Fade", num("ramp", 5, 1000, { label: "Fade", empty: 0.03 }), unit("ms")),
    f("Compare with", sel("refmode", "Compare with", [["max", "the louder side (keeps notes)"], ["min", "the quieter side (removes more)"]])),
    f("Method", sel("mode", "Method", [["clamp", "clamp to the surroundings"], ["fill", "fill with room sound"]])),
    h("div", { class: "row" },
      r.adjusted ? h("button", { class: "small", onclick: () => { resetRepair(r); refresh(); } },
        `Reset to ${r.before_adjust && r.before_adjust.saved || presetName(r.preset)}${r.before_adjust && r.before_adjust.aggressive ? " (aggressive)" : ""}`) : null,
      r.adjusted && S.savingPreset !== r && !S.demo ? h("button", { class: "small", title: "Keep these values under a name, to use for this kind of noise on any recording",
        onclick: () => { S.savingPreset = r; renderRepairs(); const n = $("#tab-repairs input[aria-label='Preset name']"); if (n) n.focus(); } }, "Save as repair preset…") : null,
      r.saved && !r.adjusted && !S.demo ? h("button", { class: "small", title: "Suggest this preset for everyone: opens a new issue on GitHub, filled in, for you to check and submit",
        onclick: (e) => proposeRepairPreset(r, e.target.closest(".repair").querySelector(".adjust-out")) }, "Propose to Hallnotes") : null),
    S.savingPreset === r ? savePresetForm(r) : null,
    h("div", { class: "adjust-out" }));
}
// ---------- find more like this ----------
// Find more like this: the noises the detector found that are shaped most like the one this repair is on (similar.py:
// which bands jump out and by how much, how noisy, how long), listed under its card. Repair the same way copies this
// repair (preset, Range, adjustments) onto that noise, with the same margins around it. The list stays until the
// page is reloaded; a noise drops out of it once it has a repair.
async function findMore(i) {
  const r = S.cfg.repairs[i];
  await busy("Looking for noises like this one…", async () => {
    const res = await api("/api/similar", { path: S.path, event: r.events[0] });
    S.similar = S.similar || new WeakMap();
    S.similar.set(r, res);
    renderRepairs();
  });
}
const alike = (d) => d < 1 ? "very alike" : d < 1.8 ? "alike" : "somewhat alike";
function similarList(r) {
  const res = S.similar && S.similar.get(r);
  if (!res) return null;
  const found = res.found.filter((c) => !hasRepair(c));
  if (!found.length) return h("p", { class: "muted similar" }, res.found.length ? "Every noise found like this one has a repair now." :
    "No other noise shaped like this one. Only noises the detector found are compared: for one it missed, select it on the waveform and click Add repair here.");
  return h("div", { class: "similar" },
    h("p", { class: "muted" }, `${found.length} noise${found.length > 1 ? "s" : ""} shaped like this one, most alike first. Listen to each before repairing it.`),
    h("table", {}, ...found.map((c) => h("tr", {},
      h("td", { class: "num" }, fmt(c.t0)),
      h("td", { title: `Distance ${c.distance}: 0 is the same shape, 1 about one step of 6 dB in one band, a doubled length or a clear change in noisiness` }, alike(c.distance)),
      h("td", {}, c.guess),
      h("td", {}, h("div", { class: "row" },
        h("button", { class: "small", onclick: () => { const m = (c.t0 + c.t1) / 2; playClip(m - 1.5, m + 1.5, gainToMaster()); } }, "Play"),
        h("button", { class: "small", onclick: () => repairSameWay(r, res.ref, c) }, "Repair the same way")))))));
}
function repairSameWay(r, ref, c) {
  const [a, b] = r.events[0];
  let ev = [c.t0 - (ref[0] - a), c.t1 + (b - ref[1])];
  if (!(ev[1] > ev[0])) ev = [c.t0 - 0.05, c.t1 + 0.05];
  const copy = JSON.parse(JSON.stringify(r));
  copy.events = [[r3(Math.max(0, ev[0])), r3(Math.min(S.a.duration, ev[1]))]];
  copy.enabled = true;
  S.cfg.repairs.push(copy);
  S.cfg.repairs.sort((x, y) => x.events[0][0] - y.events[0][0]);
  refresh();
}
// ---------- the pitch range of a noise ----------
// Set range to the noise: asks where in pitch the noise between the repair's start and end stands out from the sound
// beside it (analysis.noise_range) and sets Range from/to there. Add a narrow second pass: a second repair on the same
// span with that range, comparing with the quieter side, run on what this one left. A broad repair then a narrow one
// removed more of a beep over fading strings than one stronger repair, and took no more of the strings.
async function noiseRange(r) {
  const res = await api("/api/noise-range", { path: S.path, event: r.events[0] });
  S.rangeFound = S.rangeFound || new WeakMap();
  return res.found ? res : null;
}
const rangeNote = (res, r) => {
  if (res) return `Found ${res.lo}–${res.hi} Hz, where the noise is ${res.over_db} dB above the sound beside it. ` +
    "Check it on the spectrogram: on a click right after a note it can pick the note.";
  const len = r.events[0][1] - r.events[0][0];
  return "No guess: nothing clearly stands out between this repair's start and end. This works only when they sit " +
    `close around the noise, and this repair is ${len.toFixed(2)} s long. Zoom in, drag its edges (or type the times) ` +
    "to just where you hear the noise, look for it on the spectrogram, and try again. If you can hear it but it still " +
    "isn't found, set Range from and to by hand.";
};
async function setRangeToNoise(i) {
  const r = S.cfg.repairs[i];
  await busy("Finding the noise's range…", async () => {
    const res = await noiseRange(r);
    if (res) adjustRepairTo(i, { lowcut: res.lo, below_hz: res.hi });
    const now = S.cfg.repairs[i];
    S.rangeFound.set(now, rangeNote(res, now));
    S.adjustOpen = S.adjustOpen || new Set(); S.adjustOpen.add(now);
    renderRepairs();
  });
}
async function addNarrowPass(i) {
  const r = S.cfg.repairs[i];
  await busy("Finding the noise's range…", async () => {
    const res = await noiseRange(r);
    if (!res) { S.rangeFound.set(r, rangeNote(res, r)); S.adjustOpen = S.adjustOpen || new Set(); S.adjustOpen.add(r); renderRepairs(); return; }
    repairAgain(i);
    adjustRepairTo(i + 1, { lowcut: res.lo, below_hz: res.hi, refmode: "min" });
    const added = S.cfg.repairs[i + 1];
    S.rangeFound.set(added, rangeNote(res, added) + " This pass compares with the quieter side, only in that range.");
    S.adjustOpen = S.adjustOpen || new Set(); S.adjustOpen.add(added);
    renderRepairs();
  });
}
// The name and "what it's for" of a new repair preset; the same name as one of yours replaces it.
function savePresetForm(r) {
  const name = h("input", { type: "text", maxlength: 40, "aria-label": "Preset name", placeholder: "e.g. Page turn", value: r.saved || "" });
  const about = h("input", { type: "text", maxlength: 200, "aria-label": "What it's for", placeholder: "what it's for (optional)",
    value: (S.repairSaved[r.saved] || {}).about || "" });
  const msg = h("span", { class: "muted", role: "status" });
  const save = async () => {
    const n = name.value.trim().replace(/\s+/g, " ");
    if (!n) { msg.textContent = "Give the preset a name first."; name.focus(); return; }
    if (S.repairSaved[n] && !confirm(`Replace your repair preset "${n}" with these values?`)) return;
    try { await saveRepairPreset(r, n, about.value); } catch (e) { msg.textContent = e.message; }
  };
  name.onkeydown = about.onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); save(); } };
  return h("div", { class: "save-preset" }, name, about,
    h("button", { class: "small primary", onclick: save }, "Save preset"),
    h("button", { class: "small", onclick: () => { S.savingPreset = null; renderRepairs(); } }, "Cancel"), msg);
}
// Before / after of a repair: the RAW around the event, and the same seconds with the repairs applied (only
// the repairs run, on a few seconds). Switching keeps the place, like the variants.
const isAB = (i, which) => !!(S.ab && S.ab.i === i && S.ab.which === which);
// Before / After only change what the player plays: no variant is made and nothing is written to disk.
// A click always plays. Switching keeps your place in the 3 s; changing the repair (preset, aggressive)
// and clicking After again plays the new version.
function playAB(i, which) {
  const r = S.cfg.repairs[i], ev = r.events[0], a = Math.max(0, ev[0] - 1.5), b = Math.min(S.a.duration, ev[1] + 1.5);
  const g = gainToMaster().toFixed(1), path = encodeURIComponent(S.path);
  const reps = (S.cfg.repairs || []).map((x, j) => (j === i ? Object.assign({}, x, { enabled: true }) : x));
  const url = which === "before" ? `/api/clip?path=${path}&a=${a}&b=${b}&gain_db=${g}`
    : `/api/repair-clip?path=${path}&a=${a}&b=${b}&gain_db=${g}&repairs=${encodeURIComponent(JSON.stringify(reps))}`;
  const pl = $("#player");
  if (S.ab && S.ab.url === url && pl.getAttribute("src")) {   // the same sound: play or pause it
    if (pl.paused) { if (pl.ended) pl.currentTime = 0; play(pl); } else pl.pause();
    renderRepairs(); return;
  }
  const same = S.ab && S.ab.i === i && S.clip && S.clip.a === a;
  const t = same && !pl.ended ? pl.currentTime : 0;
  S.active = -1; renderVariants();
  S.clip = { a, b }; S.ab = { i, which, url };
  pl.src = url;
  if (which === "after") status("Repairing those seconds…", false, $("#sel-status"));
  pl.addEventListener("loadedmetadata", () => {
    S.codeSeek = Date.now(); pl.currentTime = t < pl.duration - 0.05 ? t : 0; play(pl);
    status(which === "before" ? "Before: the recording as it is." : "After: with the repair. Switch to Before while it plays to compare.", false, $("#sel-status"));
  }, { once: true });
  renderRepairs();
}
// What the repairs and room reduction take out of the selection (the original minus the cleaned sound), turned up so
// it can be heard. Plays like a clip of the original, so the playhead shows where you are.
async function playRemoved() {
  if (!S.sel) return;
  const r = await busy("Working out what was removed…", () => api("/api/removed",
    { path: S.path, config: S.cfg, excerpt: listenSpan(S.sel).map(r3), job: S.job || "" }), { where: "#sel-status", button: "#btn-removed", progress: true });
  const where = $("#sel-status");
  if (!r) return;
  const pl = $("#player");
  S.ab = null; S.active = -1; renderVariants();
  S.clip = { a: r.a, b: r.b };
  pl.src = r.url;
  play(pl);
  status(r.silent ? `Nothing is removed from ${fmt(r.a)} – ${fmt(r.b)}: no repair reaches it and room reduction is off.`
    : `What the repairs and room reduction remove from ${fmt(r.a)} – ${fmt(r.b)}, turned up ${r.gain_db} dB so you can hear it ` +
      `(its loudest moment is ${r.peak_dbfs} dBFS before that). Coughs, clicks and hiss are right; if you hear the music, ` +
      "a repair or the room reduction takes too much.", false, where);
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
  const [a, b] = r.events[0], v = S.repairValues ? repairValues(r) : {};
  const ranged = (v.lowcut || 20) > 20 || v.below_hz;   // a repair working in part of the range: outline it
  const q = `path=${encodeURIComponent(S.path)}&a=${a - 0.6}&b=${b + 0.6}` +
    (ranged ? `&t0=${a}&t1=${b}&lo=${v.lowcut || 20}${v.below_hz ? `&hi=${v.below_hz}` : ""}` : "");
  out.innerHTML = "";
  out.append(h("div", { class: "spec" }, h("div", { class: "muted" }, "before"), h("img", { src: `/api/spectrogram?${q}&stage=raw` }),
    h("div", { class: "muted" }, "after repairs"), h("img", { src: `/api/spectrogram?${q}&stage=repaired&config=${encodeURIComponent(JSON.stringify(S.cfg))}` })));
}

// ---------- noise candidates ----------
const gainToMaster = () => (S.cfg.target_lufs ?? -19) - (S.a.lufs_music ?? S.a.lufs_file);
// Play a noise candidate: 3 s around it, at master gain, lit up in the Noises tab. From its triangle on the waveform
// (show), its row is also brought to the top of the panel; from the row's own Play button the list stays where it is.
function auditionCandidate(c, show = false) {
  S.hlCand = c; renderNoises(); showTab("noises");
  const row = show && document.querySelector("#tab-noises tr.hl");
  if (row) toPanelTop(row);
  const m = (c.t0 + c.t1) / 2;
  playClip(m - 1.5, m + 1.5, gainToMaster());
}
// A noise candidate has a repair if any repair (switched on) overlaps it.
const hasRepair = (c) => (S.cfg.repairs || []).some((r) => r.enabled !== false &&
  (r.events || []).some(([a, b]) => a <= c.t1 + 0.05 && b >= c.t0 - 0.05));
// Candidates marked "false positive" are kept by the time of their middle, so they stay marked when the
// analysis runs again and the list changes a little.
const candMid = (c) => Math.round((c.t0 + c.t1) / 2 * 100) / 100;
const isFalse = (c) => (S.notNoise || []).some((t) => Math.abs(t - candMid(c)) < 0.15);
function setFalse(c, on) {
  S.notNoise = (S.notNoise || []).filter((t) => Math.abs(t - candMid(c)) >= 0.15);
  if (on) S.notNoise.push(candMid(c));
  renderNoises(); drawWave(); markDirty();
}
// The detector's band names (analysis.noise_candidates) in words.
const BAND_NAMES = { low: "low", high: "high", high4k: "very high" };
function renderNoises() {
  const el = $("#tab-noises"); el.innerHTML = "";
  if (!S.a) return;
  const nc = S.a.noise_candidates || [], more = S.a.more_candidates || [];
  el.append(h("p", { class: "muted" }, `The ${nc.length} events most likely to be noises, most likely first, from the whole recording except the applause. ` +
    "Each plays 3 s at master gain with the event in the middle. Dim markers coincide with loud peaks (often bow accents). " +
    "Detectors also catch pizzicato, bright attacks and extended techniques, so listen first. " +
    "Tick false positive for an event that is part of the music: its marker turns red. " +
    "To repair a sound that isn't listed, select it on the waveform and click Add repair here."));
  const byRank = nc.slice().sort((a, b) => (a.rank ?? a.n) - (b.rank ?? b.n));
  const th = (x, title) => h("th", title ? { title } : {}, x);
  el.append(h("table", {}, h("tr", {}, th("#", "1 = most likely a noise"), th("time"),
      th("band", "Where the noise is loudest: low 30–150 Hz (thumps), high 1.5–12 kHz (coughs, breaths), very high above 4 kHz (clicks)"),
      th("jump", "How far that band rose above its level in the second around it, in dB"), th("guess"), th("false positive"), th("")),
    ...byRank.map((c) => h("tr", { class: `${c === S.hlCand ? "hl" : ""} ${isFalse(c) ? "false" : hasRepair(c) ? "fixed" : ""}` },
      h("td", { title: "1 = most likely a noise" }, c.rank ?? c.n), h("td", { class: "num" }, fmt(c.t0)), h("td", {}, BAND_NAMES[c.kind] || c.kind), h("td", { class: "num" }, `+${c.rise_db} dB`), h("td", {}, c.guess),
      h("td", { class: "fp" }, h("input", { type: "checkbox", checked: isFalse(c), title: "Not a noise: part of the music",
        onchange: (e) => setFalse(c, e.target.checked) })),
      h("td", {}, h("div", { class: "row" },
        h("button", { class: "small", onclick: () => auditionCandidate(c) }, "Play"),
        hasRepair(c) ? h("span", { class: "fixed-tag" }, "repair added") : null,
        !hasRepair(c) && suggestionOf(c)?.preset ? h("button", { class: "small suggest", onclick: () => showNewRepair(repairSuggested(c)),
          title: `Suggested: ${suggestionOf(c).why}. Listen, then Verify.` }, `Repair as ${presetName(suggestionOf(c).preset)}`) : null,
        !hasRepair(c) && c.suggest && !c.suggest.preset ? h("span", { class: "muted no-suggest", title: c.suggest.why }, "no suggestion") : null,
        h("select", { class: "small", onchange: (e) => { if (e.target.value) showNewRepair(addRepair(c.t0 - 0.05, c.t1 + 0.05, e.target.value)); } },
          h("option", { value: "" }, "repair as…"), ...repairOptions(null))))))));
  if (more.length) {
    const step = Math.max(1, Math.round((S.prefs && S.prefs.prefs && S.prefs.prefs.noise_list_first) || 15));
    el.append(h("div", { class: "row" }, h("button", { id: "btn-more-noises", class: "small", onclick: () => showMoreNoises(step) },
      `Show ${Math.min(step, more.length)} more`), h("span", { class: "muted" }, `${more.length} less likely events not listed yet`)));
  }
}
// The next n candidates the detector found (S.a.more_candidates, likeliest first) join the list and the waveform.
function showMoreNoises(n) {
  const more = S.a.more_candidates || [];
  S.a.noise_candidates = [...(S.a.noise_candidates || []), ...more.splice(0, n)].sort((a, b) => a.t0 - b.t0);
  renderNoises(); drawWave();
}

// ---------- analysis ----------
function renderAnalysis() {
  const el = $("#tab-analysis"); el.innerHTML = "";
  if (!S.a) return;
  const A = S.a;
  const rows = [["Duration", fmt(A.duration)], ["Format", `${A.sr} Hz, ${A.channels} ch, ${A.subtype}`],
    ["Music (detected)", `${fmt(A.music_start)} – ${fmt(A.music_end)}`], ["Loudness, detected music", `${A.lufs_music} LUFS, LRA ${A.lra_music} LU`],
    ["Loudness, whole file", `${A.lufs_file} LUFS`], ["Peak / true peak", `${A.peak_dbfs} dBFS / ${A.true_peak} dBTP`],
    ["L/R correlation", A.lr_correlation, "1 = the same on both sides (mono), 0 = unrelated"],
    ["Room sound", `${A.room_dbfs} dBFS`, "The level of the quietest moments, where only the room is heard, in the recording as it is"],
    ["Room sound in the master", `${A.room_at_target_dbfs} dBFS`, "The same, once the music is brought to the loudness target"],
    ["Noise, quietest second", `${A.noise_floor_lsb16} × 16-bit step`, "RMS of the quietest second, in steps of a 16-bit file. " +
      "1 or less: as quiet as 16-bit can be (digital silence, or a file made on a computer)"],
    ["Hiss above 8 kHz", `${A.highs_in_gaps_db} dBFS`, "How much of the quietest moments is above 8 kHz"], ["Digital silence", `${A.digital_silence_s} s`],
    ["Lowpass (decoded MP3?)", A.lowpass_hz ? `${A.lowpass_hz} Hz` : "none"], ["Clipped runs", A.clipping_runs],
    ["Entrance applause", (A.entrance_applause || []).map((s) => s.map(fmt).join("–")).join(", ") || "none"],
    ["End applause", (A.end_applause || []).map((s) => s.map(fmt).join("–")).join(", ") || "none"]];
  el.append(h("div", { class: "kv" }, ...rows.flatMap(([k, v, tip]) => [h("div", tip ? { title: tip, class: "tip" } : {}, k),
    h("div", tip ? { title: tip } : {}, String(v))])));
}

// ---------- previews / variants ----------
const nRepairs = (n) => (n === 1 ? "1 repair" : `${n} repairs`);
function summary(c) {
  const dn = c.denoise == null ? "no room reduction" : `room ${typeof c.denoise === "string" ? c.denoise : "custom"}${c.opening ? ` + opening ${c.opening.over_db} dB` : ""}`;
  // the hall by name (a project from before 0.8.0 has none: Concert hall), and its decay when the piece sets its own
  const hall = (S.halls[c.reverb_hall || "concert"] || {}).label || c.reverb_hall;
  const rv = c.reverb_wet_db == null ? "no reverb" : `reverb ${c.reverb_wet_db} ${hall}${c.reverb_rt60 ? ` ${c.reverb_rt60} s` : ""}`;
  const eqb = eqBands(c), eqs = eqb.map((b, i) => [b, bandName(eqb, i)]).filter(([b]) => b.gain_db)
    .map(([b, n]) => `${n.toLowerCase()} ${b.gain_db > 0 ? "+" : ""}${b.gain_db}`);
  return [dn, c.low_cut_hz ? `low cut ${c.low_cut_hz} Hz` : null, eqs.length ? `EQ ${eqs.join(" ")}` : null, rv,
    c.air_db ? `air +${c.air_db}` : "no air", c.widen_db ? `width +${c.widen_db}` : null,
    c.compress ? `comp ${c.compress.ratio}:1` : null, c.ride ? `ride ${c.ride.thr_db}/${c.ride.ratio}` : null,
    `${c.target_lufs} LUFS`, nRepairs((c.repairs || []).filter((r) => r.enabled !== false).length)].filter(Boolean).join(" · ");
}
// The selection, limited to the part in the master (a trimmed head or tail isn't rendered, and the original must
// match the variant). null (with a message) if too little of it is in the master. Changes nothing.
// A selection widened around its middle to at least LISTEN_MIN_S, kept inside [lo, hi], for listening to it: a box
// around a beep or a click is often shorter than the 0.2 s a render needs, and too short to hear well anyway.
const LISTEN_MIN_S = 1;
function listenSpan([a, b], lo = 0, hi = S.a.duration) {
  if (b - a >= LISTEN_MIN_S) return [a, b];
  const m = (a + b) / 2;
  a = m - LISTEN_MIN_S / 2; b = m + LISTEN_MIN_S / 2;
  if (a < lo) { b += lo - a; a = lo; }
  if (b > hi) { a = Math.max(lo, a - (b - hi)); b = hi; }
  return [a, b];
}
function previewRange() {
  const tr = effTrim(S.cfg) || [], t0 = tr[0] || 0, t1 = tr[1] || S.a.duration;
  const inside = [Math.max(S.sel[0], t0), Math.min(S.sel[1], t1)];
  const ex = (inside[1] > inside[0] ? listenSpan(inside, t0, t1) : inside).map(r2);
  if (ex[1] - ex[0] < 0.2) {
    status(`The selection is outside the master, which runs from ${fmt(t0)} to ${fmt(t1)} (it starts just before the music span). Select a passage inside it.`, false, $("#sel-status"));
    return null;
  }
  return ex;
}
// The same, selected and with its excerpt shown (added if it's new).
function previewExcerpt() {
  const ex = previewRange();
  if (!ex) return null;
  if (ex[0] !== r2(S.sel[0]) || ex[1] !== r2(S.sel[1])) { S.sel = ex.slice(); updateSel(); drawWave(); }
  let i = S.excerpts.findIndex((e) => e.excerpt[0] === ex[0] && e.excerpt[1] === ex[1]);
  if (i < 0) { S.excerpts.push({ excerpt: ex, items: [] }); i = S.excerpts.length - 1; }
  showExcerpt(i);
  return ex;
}
// Render one variant of the excerpt with cfg; name (a preference set) goes before its summary.
async function renderVariant(ex, cfg, name, setId, hallId) {
  const label = String.fromCharCode(65 + S.variants.filter((v) => !v.original).length);
  const r = await api("/api/preview", { path: S.path, config: cfg, excerpt: ex, label, job: S.job || "" });
  const t = new Date().toISOString();
  if (!S.variants.some((v) => v.original)) S.variants.unshift({ original: true, label: "O", url: r.original_url, file: r.original_file,
    sum: `Original recording, level-matched to ${r.label}`, rendered: t });
  const rp = r.report;
  S.variants.push({ label: r.label, url: r.url, file: r.file, cfg: clone(cfg), set: setId, hall: hallId, sum: (name ? `${name}: ` : "") + summary(cfg), report: rp, rendered: t,
    met: `this excerpt: ${rp.lufs} LUFS, peak ${rp.true_peak} dBTP, limiter ${rp.limiter_max_db} dB`,
    title: "Measured on this excerpt; the loudness gain comes from the whole piece." });
  selectVariant(S.variants.length - 1, true);
}
async function renderPreview() {
  const ex = previewExcerpt();
  if (!ex) return;
  const label = String.fromCharCode(65 + S.variants.filter((v) => !v.original).length);
  await busy(`Rendering variant ${label}…`, async () => {
    await renderVariant(ex, S.cfg);
    await saveProject(true);
  }, { where: "#sel-status", button: "#btn-preview", progress: true });
}
// The whole original, first in the list: what the player holds when a recording opens, and the way back to it. It has
// no letter: O is the excerpt's original, level-matched to the variants. This one plays at its own level.
const holdsWhole = () => S.active < 0 && $("#player").getAttribute("src") === recordingUrl();
function playWhole(fromStart) {
  const pl = $("#player");
  if (holdsWhole() && !fromStart) { pl.paused ? play(pl) : pl.pause(); return; }
  playFrom(fromStart || pl.ended ? 0 : rawPlayTime() || 0);   // from a variant, carry on at the same moment
}
function wholeRow() {
  const on = holdsWhole(), now = on && !$("#player").paused;
  return h("div", { class: `variant ${on ? "on" : ""} ${now ? "playing" : ""}`, onclick: (e) => playWhole(e.shiftKey),
      title: "The recording as it is. Shift-click: play from the start." },
    h("button", { class: "play", "aria-label": `${now ? "Pause" : "Play"} the whole original recording`,
      onclick: (e) => { e.stopPropagation(); playWhole(e.shiftKey); } }, now ? "Pause" : "Play"),
    h("div", { class: "tag" }), h("div", {}, `Whole original recording, 0:00 – ${fmt(S.a.duration).replace(/\.\d+$/, "")}`),
    h("div", { class: "met" }, S.variants.length ? "not level-matched" : ""), h("span"));
}
function renderVariants() {
  const el = $("#variants"); el.innerHTML = "";
  if (S.a) el.append(wholeRow());
  if (!S.variants.length) { el.append(h("p", { class: "muted" }, "Select a passage on the waveform and click Render preview of selection. The original, level-matched, is added so you can compare.")); return; }
  const pl = $("#player"), playing = !pl.paused && S.active >= 0;
  const cur = S.excerpts.findIndex((e) => e.items === S.variants);
  const label = (e) => `${fmt(e.excerpt[0])} – ${fmt(e.excerpt[1])} (${e.items.filter((v) => !v.original).length})`;
  el.append(h("div", { class: "excerpt-row" },
    S.excerpts.length > 1
      ? h("label", { class: "muted" }, "Excerpt ", h("select", { onchange: (e) => { showExcerpt(+e.target.value); selectExcerpt(); renderVariants(); } },
          ...S.excerpts.map((e, i) => h("option", { value: i, selected: i === cur }, label(e)))))
      : h("span", { class: "muted" }, `Excerpt ${fmt(S.excerpt[0])} – ${fmt(S.excerpt[1])}.`),
    h("span", { class: "variant-clear" },
      h("button", { class: "quiet small", title: "Delete this excerpt's variants and its level-matched original. The piece's settings don't change.",
        onclick: () => removeVariants([S.excerpts[cur]]) }, "Remove these"),
      S.excerpts.length > 1 ? h("button", { class: "quiet small", title: "Delete every excerpt's variants. The piece's settings don't change.",
        onclick: () => removeVariants(S.excerpts.slice()) }, "Remove all") : null)),
    h("p", { class: "muted variant-hint" }, "Play any row; switching keeps your place (keys 1–9, space to pause)."));
  S.variants.forEach((v, i) => {
    const on = i === S.active, now = on && playing;
    el.append(h("div", { class: `variant ${on ? "on" : ""} ${now ? "playing" : ""} ${v.missing ? "missing" : ""}`, onclick: (e) => playVariant(i, e.shiftKey), title: "Click: switch here at the same moment. Shift-click: play from the start." },
      h("button", { class: "play", disabled: v.missing, title: v.missing ? `The file ${v.file} is no longer in the hallnotes folder.` : "",
        "aria-label": `${now ? "Pause" : "Play"} ${v.original ? "the original" : `variant ${v.label}`}`,
        onclick: (e) => { e.stopPropagation(); playVariant(i, e.shiftKey); } }, v.missing ? "Missing" : now ? "Pause" : "Play"),
      h("div", { class: "tag" }, v.label),
      h("div", {}, h("div", {}, v.sum), v.cfg ? h("a", { href: "#", class: "sum", title: v.set ? "Use this variant's sound (the Sound box) for the piece; times, repairs and tags stay as they are now."
        : "Go back to every setting this variant was rendered with, repairs and times included.",
      onclick: (e) => { e.preventDefault(); e.stopPropagation(); useVariant(v); } }, v.hall ? "use this hall" : v.set ? "use this sound" : "use all its settings") : null),
      h("div", { class: "met", title: v.title || "" }, v.met || ""),
      v.original ? h("span") : h("button", { class: "quiet small variant-x", "aria-label": `Remove variant ${v.label}`, title: `Remove variant ${v.label}`,
        onclick: (e) => { e.stopPropagation(); removeVariants([S.excerpts[cur]], v); } }, "×")));
  });
}
// Remove variants: one (only), or every variant of the given excerpts. Their audio is deleted; the settings stay.
// An excerpt left with no variants goes, with its level-matched original.
async function removeVariants(excerpts, only = null) {
  excerpts = excerpts.filter(Boolean);
  const span = (e) => `${fmt(e.excerpt[0])} – ${fmt(e.excerpt[1])}`;
  const count = (e) => e.items.filter((v) => !v.original).length;
  const total = excerpts.reduce((n, e) => n + count(e), 0);
  const msg = only ? `Remove variant ${only.label}${only.sum ? ` (${only.sum.slice(0, 80)})` : ""}?`
    : excerpts.length === 1 ? `Remove the ${total} variant${total === 1 ? "" : "s"} of ${span(excerpts[0])}?`
    : `Remove all ${total} variants, in ${excerpts.length} excerpts?`;
  if (!confirm(msg + "\n\nTheir audio files are deleted. The piece's settings don't change.")) return;
  const files = [], drop = new Set();
  for (const e of excerpts) {
    const gone = only ? [only] : e.items.filter((v) => !v.original);
    const left = e.items.filter((v) => !v.original && !gone.includes(v));
    if (!left.length) { drop.add(e); files.push(...e.items.map((v) => v.file)); }
    else files.push(...gone.map((v) => v.file));
    if (left.length) e.items.splice(0, e.items.length, ...e.items.filter((v) => !gone.includes(v)));
  }
  const pl = $("#player");
  if (S.active >= 0) { pl.pause(); pl.removeAttribute("src"); }   // it may be playing a file about to go
  S.active = -1;
  try {
    const r = await api("/api/variants/delete", { path: S.path, files: files.filter(Boolean) });
    S.excerpts = S.excerpts.filter((e) => !drop.has(e));
    if (S.excerpts.length) { if (!S.excerpts.some((e) => e.items === S.variants)) showExcerpt(S.excerpts.length - 1); }
    else { S.variants = []; S.excerpt = null; }
    renderVariants(); await saveProject(true);
    status(`Removed ${only ? `variant ${only.label}` : `${total} variant${total === 1 ? "" : "s"}`} (${r.removed} audio file${r.removed === 1 ? "" : "s"} deleted).`);
  } catch (e) { status("Variants not removed: " + e.message); }
}
// A Compare profiles variant gives the piece only its sound settings (the profile box; the opening keeps its current
// times). Any other variant is a snapshot of the whole piece, so going back to it replaces everything, after asking.
function useVariant(v) {
  if (v.hall) {
    if (!S.halls[v.hall]) { status(`The hall variant ${v.label} used is no longer offered.`); return; }
    S.cfg.reverb_hall = v.hall; S.cfg.reverb_rt60 = null; markDirty(); refresh();
    status(`The piece now uses ${S.halls[v.hall].label}, at its own decay time.`);
    return;
  }
  if (v.set) {
    if (v.set === "custom" && S.sound.custom && !same(soundOf(v.cfg), S.sound.custom) &&
        !confirm(`Variant ${v.label} was rendered with Custom values you have changed since. Make those your Custom values again?`)) return;
    if (v.set === "custom") S.sound.custom = soundOf(v.cfg);
    else if (!S.prefs.presets[v.set]) { status(`The profile variant ${v.label} came from no longer exists.`); return; }
    useSound(v.set);
    return;
  }
  const keys = [...new Set([...Object.keys(S.cfg), ...Object.keys(v.cfg)])].filter((k) => !same(S.cfg[k] ?? null, v.cfg[k] ?? null));
  if (!keys.length) { status(`The settings already match variant ${v.label}.`); return; }
  if (!confirm(`Go back to all of variant ${v.label}'s settings?\n\nIt changes: ${keys.map((k) => NAMES[k] || SET_NAMES[k] || k).join(", ")}.\n\n` +
      "Anything you changed since it was rendered, repairs and times included, goes back to how it was then.")) return;
  keepOpening(); S.cfg = clone(v.cfg); keepOpening(); refresh(); status(`Went back to variant ${v.label}'s settings.`);
}
// Play row i from the current position. The row already playing pauses instead.
function showExcerpt(i) {
  const pl = $("#player");
  if (S.active >= 0) pl.pause();
  S.excerpt = S.excerpts[i].excerpt; S.variants = S.excerpts[i].items; S.active = -1;
}
// Highlight the shown excerpt on the waveform as the selection, scrolling (or zooming out) so it's in view.
function selectExcerpt() {
  if (!S.excerpt || !S.a) return;
  const [a, b] = S.excerpt, [v0, v1] = S.view, span = v1 - v0;
  S.sel = [a, b];
  if (a < v0 || b > v1) {
    if (b - a > span * 0.9) setView(a - (b - a) * 0.1, b + (b - a) * 0.1);   // too long for this zoom: fit it
    else { const mid = (a + b) / 2; setView(mid - span / 2, mid + span / 2); }   // keep the zoom, centre it
  }
  updateSel(); drawWave();
}
// Switching keeps your place, so A and B are heard at the same moment; fromStart (Shift) plays from the top.
function playVariant(i, fromStart = false) {
  const pl = $("#player");
  if (!S.variants[i] || S.variants[i].missing) return;
  if (fromStart && i === S.active && pl.src) { S.codeSeek = Date.now(); pl.currentTime = 0; play(pl); renderVariants(); return; }
  if (i === S.active && pl.src) { pl.paused ? play(pl) : pl.pause(); return; }
  selectVariant(i, fromStart, true);
}
function selectVariant(i, fromStart = false, forcePlay = false) {
  const pl = $("#player"), resume = forcePlay || fromStart || !pl.paused;
  // Keep the place only mid-excerpt: if the last one played to the end, start this one from the top
  // (otherwise it would play its last instant and stop).
  const finished = pl.ended || (pl.duration > 0 && pl.currentTime >= pl.duration - 0.15);
  const t = fromStart || finished ? 0 : pl.currentTime;
  S.active = i; S.ab = null; pl.src = S.variants[i].url;
  pl.addEventListener("loadedmetadata", () => {
    S.codeSeek = Date.now();   // keeping the place: not a seek by the user
    pl.currentTime = t < pl.duration - 0.15 ? t : 0;
    if (resume) play(pl);
  }, { once: true });
  renderVariants();
}
window.addEventListener("keydown", (e) => {
  if (document.querySelector("dialog[open]")) return;   // reading the guide: S, E and D must not move the markers
  if (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA" || e.target.tagName === "SELECT") return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "a" && S.a) { e.preventDefault(); selectAll(); return; }
  const n = /^Digit[1-9]$/.test(e.code) ? parseInt(e.code.slice(5), 10) : NaN;   // Shift+1 types "!", so use the key's code
  if (n >= 1 && n <= S.variants.length && !e.metaKey && !e.ctrlKey && !e.altKey) playVariant(n - 1, e.shiftKey);
  if (e.key === " " && $("#player").getAttribute("src")) { e.preventDefault(); const pl = $("#player"); pl.paused ? pl.play() : pl.pause(); }
  if (S.a && !e.metaKey && !e.ctrlKey && !e.altKey) {
    const k = { s: "start", e: "end", d: "duck" }[e.key.toLowerCase()];
    if (k) { e.preventDefault(); markAt(k); }
  }
});
// ---------- export ----------
// Which files to export (all four unless the project says otherwise); saved with the project.
const FORMATS = ["master", "cd", "mp3", "web"];
const fmtBoxes = () => [...document.querySelectorAll('input[name="fmt"]')];
function chosenFormats() { return fmtBoxes().filter((b) => b.checked).map((b) => b.value); }
function showFormats(list) {
  const on = new Set(Array.isArray(list) ? list : FORMATS);
  fmtBoxes().forEach((b) => b.checked = on.has(b.value));
  $("#fmt-master").textContent = S.a ? `24-bit master WAV (${S.a.sr / 1000} kHz)` : "24-bit master WAV";
  $("#fmt-master-float").textContent = S.a ? `32-bit float master WAV (${S.a.sr / 1000} kHz)` : "32-bit float master WAV";
  if (S.demo) fmtBoxes().forEach((b) => {   // the demo exports the MP3 only; the rest are in the app
    const ok = S.demo.formats.includes(b.value);
    b.checked = ok; b.disabled = !ok;
    b.closest("label").title = ok ? "" : "In the app: download Hallnotes to export this";
  });
  $("#btn-export").disabled = !chosenFormats().length;
}
async function exportFull() {
  if (!S.path) return;
  const formats = chosenFormats();
  if (!formats.length) return status("Choose at least one file to export.", false, $("#export-status"));
  const cfg = Object.assign(clone(S.cfg), { formats });
  await busy("Rendering the full piece and exporting…", async () => {
    const r = await api("/api/export", { path: S.path, config: cfg, job: S.job || "" });
    const report = {}; ["lufs", "true_peak", "lra", "limiter_max_db", "limiter_active_s", "duration", "checks"].forEach((k) => report[k] = r[k]);
    S.exports.push({ time: new Date().toISOString(), files: r.project_files, report, settings: clone(S.cfg) });
    renderExports();
    await saveProject(true);
    status("Exported to the hallnotes folder; nothing next to the recording was changed.", false, $("#export-status"));
  }, { where: "#export-status", button: "#btn-export", progress: true });
}

// ---------- the demo ----------
// The demo's recordings only (the first chosen for you; one alone can't be changed); projects of your own that the server
// keeps for S.demo.idle_minutes; nothing that would change Hallnotes for other visitors (defaults, profiles, repair
// presets). A bar under the header says so.
function setupDemo(sel) {
  document.body.classList.add("demo");
  const recs = S.demo.recordings, one = recs.length === 1;
  STEPS[0][1] = (one ? "The demo's recording is chosen for you: click Analyze to measure it."
    : `Choose one of the demo's ${recs.length} recordings at the top (the first is chosen for you), then click Analyze to measure it.`) +
    " Suggested settings are applied for you: read them, and turn off any you don't want.";
  STEPS[4][1] = "In the demo, the MP3: render the whole piece and download it. The app also writes WAV masters and a cleaned WAV for a DAW.";
  renderSteps();
  $("#fresh-row").hidden = true;   // Start over, in the demo bar, does this for the demo
  sel.options[0].textContent = one ? "— the demo's recording —" : `— the demo's ${recs.length} recordings —`;   // not the server's folder
  if (!sel.value) sel.value = recs[0];
  sel.disabled = one;
  sel.title = (one ? "The demo has one recording." : "The demo's recordings: each keeps its own project.") + " Download Hallnotes to use your own.";
  $("header").after(h("div", { id: "demo-bar", class: "demo-bar", role: "note" },
    h("span", {}, h("b", {}, "Demo. "), `Everything works on ${one ? "this recording" : `these ${recs.length} recordings`}. Your changes are yours alone, kept for ` +
      `${S.demo.idle_minutes} minutes after you stop; nothing you do here changes Hallnotes for anyone else. Exports: the MP3.`),
    h("button", { type: "button", class: "small", title: "Delete your project, previews and exports, and start from the suggested settings",
      onclick: async () => { await api("/api/demo/reset", {}); location.reload(); } }, "Start over"),
    h("a", { href: S.demo.download_url, target: "_blank", rel: "noopener" }, "Download Hallnotes"),
    h("a", { href: S.demo.feedback_url, target: "_blank", rel: "noopener" }, "Send feedback")));
}

// ---------- steps, first screen and guide ----------
// The steps are a reference: each goes to its part of the page. Nothing is ticked or tracked.
const STEPS = [
  ["Analyze", "Choose a recording at the top and measure it. Suggested settings are applied for you: read them, and turn off any you don't want.", () => (S.tab !== "recs" && showTab("recs"), point("#tab-recs"))],
  ["Check start and end", "Hallnotes has marked where the music seems to start and end, but uses them only once you apply them. Listen, then apply them or set your own.", () => {
    showTab("recs");
    // the detected times while any is waiting for a choice, else the buttons that set them by hand
    point(S.recs.some((r) => r.level === "option" && recState(r) === "off") ? ".rec-group.option" : ".mark-actions");
  }],
  ["Fix noises", "Optional. Hallnotes lists up to 15 sounds that may be coughs or clicks, and repairs none of them itself. Play them and repair what bothers you.", () => { showTab("noises"); point("#tab-noises"); }],
  ["Preview", "Select a passage and render it with the settings so far. The original plays at the same loudness, so you hear the difference, not the volume.", () => point("#btn-preview")],
  ["Export", "All four files are chosen for you; untick any you don't need. The whole piece is rendered into the hallnotes folder, and your recording isn't changed.", () => point(".formats")],
];
// Bring a part of the page into view and outline it for a moment.
function point(sel) {
  const el = $(sel);
  el.scrollIntoView({ block: "nearest" });
  el.classList.remove("pointed"); void el.offsetWidth; el.classList.add("pointed");   // restart the outline
  setTimeout(() => el.classList.remove("pointed"), 1600);
}
function goStep(go) {
  if (S.a) return go();
  point($("#file").value ? "#analyze" : "#file");
  $($("#file").value ? "#analyze" : "#file").focus();
  status($("#file").value ? "Click Analyze first." : "Choose a recording first, then click Analyze.");
}
function renderSteps() {
  const el = $("#steps");
  el.hidden = !!S.ui.hide_steps;
  el.replaceChildren(
    h("ol", {}, ...STEPS.map(([name, about, go], i) => h("li", {}, h("button", { type: "button", onclick: () => goStep(go) },
      h("span", { class: "step-name" }, `${i + 1}. ${name}`), h("span", { class: "step-about" }, about))))),
    h("button", { type: "button", class: "quiet small", title: "Hide the steps for every recording. Help can show them again.",
      onclick: () => setSteps(false) }, "Hide"));
}
async function setSteps(show) {
  S.ui.hide_steps = !show; renderSteps();
  try {
    S.ui = await api("/api/ui", { ...S.ui, hide_steps: !show }, "PUT");
    status(show ? "The steps are shown again." : "Steps hidden. To show them again, open Help.");
  } catch (e) { status("Couldn't remember that for next time: " + e.message); }
}
// Before a recording is open: a short welcome instead of empty panels.
function renderWelcome(count) {
  const el = $("#welcome");
  el.replaceChildren(
    h("h1", {}, "Clean up and master a live recording"),
    h("p", {}, "Hallnotes measures your recording and suggests settings for it. You listen, change what you like, and export finished files. " +
      "You don't need to have mastered anything before."),
    count ? h("p", {}, "To start, choose a recording at the top and click Analyze.")
      : h("p", {}, `There are no recordings in ${S.root} yet. Add a WAV, FLAC, AIFF, MP3 or OGG file there and reload, or use another folder: ` +
          "in the Mac app, choose Hallnotes > Choose Recordings Folder…; from the command line, start Hallnotes with --root."),
    h("p", { class: "muted" }, "Your recording is never changed or uploaded. Everything Hallnotes makes goes in a hallnotes folder next to it."),
    h("div", { class: "row" },
      count ? h("button", { class: "primary", onclick: () => {
        $("#file").focus();
        try { $("#file").showPicker(); } catch (e) { point("#file"); }   // older WebKit can't open a menu from a script
      } }, "Choose a recording") : null,
      h("button", { onclick: () => openHelp() }, "Read the guide")));
  el.hidden = !!S.a;
}
function showWork() { $("#welcome").hidden = true; $("main").hidden = false; }
// The guide (guide.html) in a dialog over the page. Also opened from the Mac app's Help menu (desktop.py).
async function openHelp() {
  const dlg = $("#help-dlg");
  if (dlg.open || document.querySelector("dialog[open]")) return;   // don't cover unsaved values in Defaults
  if (!dlg.childElementCount) {
    try {
      const r = await fetch("guide.html");
      if (!r.ok) throw new Error(r.statusText);
      dlg.innerHTML = await r.text();
      dlg.querySelector("#guide-version").textContent = `version ${S.version}`;
    } catch (e) { status("Couldn't open the guide: " + e.message); return; }
    dlg.querySelector(".dlg-close").onclick = () => dlg.close();
    // A click on the dimmed page around the guide closes it: the guide holds nothing to lose. (Only the guide:
    // the other dialogs hold unsaved values.) Clicks inside it land on its contents or its padding, both inside the box.
    dlg.addEventListener("click", (e) => {
      if (e.target !== dlg) return;
      const r = dlg.getBoundingClientRect();
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) dlg.close();
    });
    dlg.querySelector("#guide-steps").onclick = () => { dlg.close(); setSteps(!!S.ui.hide_steps); };
    dlg.querySelectorAll("a[href^='#']").forEach((a) => a.onclick = (e) => {
      e.preventDefault(); dlg.querySelector(a.getAttribute("href")).scrollIntoView();
    });
  }
  dlg.querySelector("#guide-steps").textContent = S.ui.hide_steps ? "Show the steps at the top" : "Hide the steps at the top";
  if (!dlg.open) dlg.showModal();
}

init().catch((e) => status("Could not start: " + e.message));
