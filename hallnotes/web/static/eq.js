// Hallnotes - mastering live acoustic recordings
// Copyright (C) 2026 Scott Allen Stewart
// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";

// The EQ tab: a low cut and a list of bands for this piece, its response curve, and live listening.
//
// The EQ belongs to the piece, not to a sound profile: choosing a profile never changes it, and Reset to flat takes it
// back to no effect at all. It is rendered after room reduction and before the hall (pipeline._prelimit,
// dsp/master.eq). The settings hold it as low_cut_hz (null, 40, 60 or 80) and eq, a list of bands
// [{type: "low_shelf" | "bell" | "high_shelf", hz, gain_db}]; an empty list is flat.
//
// Live listening: while anything plays, the same filters run in the browser (Web Audio), so a change is heard at once.
// For a variant made with another EQ only the difference is played: a band at -g undoes the same band at +g exactly.
// Live, the EQ comes after the hall and the limiter, while a render puts it before them, so it is close but not exact
// until rendered. Its level is matched: the sound is turned down by what the EQ adds on average, so Bypass compares
// the tone, not the loudness. What was removed (a diagnostic) is never EQ'd.
//
// Technically: the formulas are those of dsp/master.py, the Audio EQ Cookbook's shelves (slope S) and bell (Q), and a
// 2nd-order Butterworth high-pass by the bilinear transform with the cutoff prewarped, as scipy's butter(). Each is one
// second-order section [b0, b1, b2, 1, a1, a2], played in eq-worklet.js (an IIRFilterNode until it has loaded) at the audio context's sample rate.

// ---------- the filters ----------
// A band's name: by its place among the five a piece starts with, or by its kind in another list.
const EQ_NAMES = ["Low", "Low mid", "Middle", "High mid", "High"];
function bandName(bands, i) {
  if (bands.length === EQ_NAMES.length) return EQ_NAMES[i];
  return { low_shelf: "Low", high_shelf: "High" }[bands[i].type] || (bands.length === 3 ? "Middle" : `Band ${i + 1}`);
}
function shelfSection(sr, fc, g, high, S) {
  const A = 10 ** (g / 40), w = 2 * Math.PI * fc / sr, cw = Math.cos(w);
  const al = Math.sin(w) / 2 * Math.sqrt((A + 1 / A) * (1 / S - 1) + 2), sq = 2 * Math.sqrt(A) * al, sg = high ? 1 : -1;
  const b0 = A * ((A + 1) + sg * (A - 1) * cw + sq), b1 = -2 * sg * A * ((A - 1) + sg * (A + 1) * cw);
  const b2 = A * ((A + 1) + sg * (A - 1) * cw - sq), a0 = (A + 1) - sg * (A - 1) * cw + sq;
  const a1 = 2 * sg * ((A - 1) - sg * (A + 1) * cw), a2 = (A + 1) - sg * (A - 1) * cw - sq;
  return [b0 / a0, b1 / a0, b2 / a0, 1, a1 / a0, a2 / a0];
}
function bellSection(sr, fc, g, Q) {
  const A = 10 ** (g / 40), w = 2 * Math.PI * fc / sr, al = Math.sin(w) / (2 * Q), cw = Math.cos(w), a0 = 1 + al / A;
  return [(1 + al * A) / a0, -2 * cw / a0, (1 - al * A) / a0, 1, -2 * cw / a0, (1 - al / A) / a0];
}
function lowCutSection(sr, fc) {
  const K = Math.tan(Math.PI * fc / sr), n = 1 / (1 + Math.SQRT2 * K + K * K);
  return [n, -2 * n, n, 1, 2 * (K * K - 1) * n, (1 - Math.SQRT2 * K + K * K) * n];
}
function highCutSection(sr, fc) {
  const K = Math.tan(Math.PI * Math.min(fc, 0.45 * sr) / sr), n = 1 / (1 + Math.SQRT2 * K + K * K);
  return [K * K * n, 2 * K * K * n, K * K * n, 1, 2 * (K * K - 1) * n, (1 - Math.SQRT2 * K + K * K) * n];
}
const eqInfo = () => S.eqInfo || { bands: [], slope: 0.7, q: 0.7, low_cuts: [40, 60, 80] };
function bandSection(sr, b, sign = 1) {
  const fc = Math.min(b.hz, 0.45 * sr), g = sign * b.gain_db;
  return b.type === "bell" ? bellSection(sr, fc, g, b.q ?? eqInfo().q) : shelfSection(sr, fc, g, b.type === "high_shelf", b.slope ?? eqInfo().slope);
}
// The EQ of some settings, as the page shows it: the bands of the list, or the starting bands at 0 dB for a flat
// piece. Settings from 0.6.6 had three named gains instead (pipeline._old_tone).
function eqBands(c) {
  if (c && c.eq && c.eq.length) return fitBands(c.eq);
  const old = c ? [c.tone_low_db, c.tone_mid_db, c.tone_high_db] : [];
  if (old.some((g) => g)) return fitBands((eqInfo().tone_066 || []).map((b, i) => Object.assign({}, b, { gain_db: old[i] || 0 })));
  return eqInfo().bands.map((b) => Object.assign({}, b));
}
// A shorter list (0.6.6's three bands, or a list saved before there were five) shown on the five faders: each band
// takes the free fader of its kind nearest in pitch, keeping its own frequency and width, and the rest stay at 0 dB, so
// it sounds exactly the same. A list that doesn't fit (more bands of a kind than there are faders) is shown as it is.
function fitBands(list) {
  const start = eqInfo().bands;
  if (list.length === start.length && list.every((b, i) => b.type === start[i].type)) return list;
  const out = start.map((b) => Object.assign({}, b)), used = new Set();
  for (const b of list) {
    let best = -1;
    out.forEach((s, i) => {
      if (s.type !== b.type || used.has(i)) return;
      if (best < 0 || Math.abs(Math.log(s.hz / b.hz)) < Math.abs(Math.log(out[best].hz / b.hz))) best = i;
    });
    if (best < 0) return list;
    used.add(best);
    out[best] = Object.assign({}, b, b.type === "bell" && b.q == null ? { q: eqInfo().q } : {});
  }
  return out;
}
const isFlatEq = (c) => !c.low_cut_hz && eqBands(c).every((b) => !b.gain_db);
function eqSections(sr, c) {
  return [...(c.low_cut_hz ? [lowCutSection(sr, c.low_cut_hz)] : []),
    ...eqBands(c).filter((b) => b.gain_db).map((b) => bandSection(sr, b))];
}
// The gain in dB of sections at frequency f: |H(e^jw)| of each, multiplied.
function eqGainDb(sections, f, sr) {
  const w = 2 * Math.PI * f / sr, c1 = Math.cos(w), s1 = Math.sin(w), c2 = Math.cos(2 * w), s2 = Math.sin(2 * w);
  let db = 0;
  for (const [b0, b1, b2, , a1, a2] of sections) {
    const nr = b0 + b1 * c1 + b2 * c2, ni = -(b1 * s1 + b2 * s2), dr = 1 + a1 * c1 + a2 * c2, di = -(a1 * s1 + a2 * s2);
    db += 10 * Math.log10((nr * nr + ni * ni) / (dr * dr + di * di));
  }
  return db;
}
// What the EQ adds on average, in dB: the power gain averaged over 64 frequencies spaced evenly in octaves from 50 Hz to
// 12 kHz (like pink noise, roughly how music spreads its energy). Live listening turns the sound down by this much.
function eqLevelDb(sections, sr) {
  if (!sections.length) return 0;
  let sum = 0;
  for (let i = 0; i < 64; i++) sum += 10 ** (eqGainDb(sections, 50 * (12000 / 50) ** (i / 63), sr) / 10);
  return 10 * Math.log10(sum / 64);
}

// ---------- the tab ----------
const EQ_HELP = {
  "Low cut": "Takes away rumble below the music: ventilation, traffic, the stage. Below the frequency chosen the sound " +
    "falls away gently (12 dB per octave). 40 Hz takes 0.6 dB off a cello's low C and 2.8 dB off a double bass's low E; " +
    "60 and 80 Hz reach further into the bass. Suggested at 40 Hz when the analysis finds a lot of rumble.",
  "Bands": "Each fader lifts or lowers a range of pitch, from -6 to +6 dB; 0 changes nothing, and a double-click puts a " +
    "fader back to 0. The frequency under it moves the range.\n" +
    "Low (a shelf: everything below 100 Hz): weight, or less boom.\n" +
    "Low mid (around 300 Hz): warmth, or less mud in a boomy hall.\n" +
    "Middle (around 1 kHz): the body of most instruments and voices; lower it a little for a boxy room.\n" +
    "High mid (around 3 kHz): presence, the bow, breath and consonants; lower it for harshness.\n" +
    "High (a shelf: everything above 8 kHz): brightness, or less edge. Air in Settings, above 10 kHz, stays as it is.",
};
// A band changed: the whole list is written into the settings (an untouched, flat EQ is stored as an empty list).
function setBand(i, key, value, done = true) {
  const bands = eqBands(S.cfg).map((b) => Object.assign({}, b));
  bands[i][key] = value;
  const start = eqInfo().bands;
  S.cfg.eq = bands.length === start.length && bands.every((b, j) => !b.gain_db && b.hz === start[j].hz) ? [] : bands;
  delete S.cfg.tone_low_db; delete S.cfg.tone_mid_db; delete S.cfg.tone_high_db;
  if (done) eqChanged();
  else { drawEqCurve(); liveEq(true); }   // while a fader moves: hear and see it, keep the fader under the mouse
}
function eqChanged() { markDirty(); renderEq(); liveEq(true); }
function resetEq() { S.cfg.low_cut_hz = null; S.cfg.eq = []; eqChanged(); }
// One fader: its value on top, the upright slider (up is louder), its name, and its frequency.
function fader(bands, i) {
  const b = bands[i], name = bandName(bands, i), fmtDb = (v) => `${v > 0 ? "+" : ""}${v}`;
  const val = h("div", { class: "eq-val" }, fmtDb(b.gain_db));
  const slider = h("input", { type: "range", min: -6, max: 6, step: 0.5, value: b.gain_db, "aria-label": `${name} gain`,
    title: `${name}: ${b.type === "bell" ? "around" : b.type === "low_shelf" ? "below" : "above"} ${b.hz} Hz. Double-click for 0.`,
    oninput: (e) => { val.textContent = fmtDb(+e.target.value); setBand(i, "gain_db", +e.target.value, false); },
    onchange: (e) => setBand(i, "gain_db", +e.target.value),
    ondblclick: () => setBand(i, "gain_db", 0) });
  const hz = h("input", { type: "number", min: 20, max: 20000, step: 10, value: b.hz, "aria-label": `${name} frequency`,
    onchange: (e) => { const v = Math.max(20, Math.min(20000, Math.round(parseFloat(e.target.value) || b.hz))); e.target.value = v; setBand(i, "hz", v); } });
  return h("div", { class: "eq-fader" }, val, slider, h("div", { class: "eq-name" }, name), hz, h("div", { class: "muted eq-unit" }, "Hz"));
}
function renderEq() {
  const el = $("#tab-eq");
  if (!el) return;
  el.innerHTML = "";
  if (!S.a) return;
  const c = S.cfg, bands = eqBands(c);
  const f = (label, ...kids) => infoField(label, EQ_HELP[label], null, kids);
  el.append(h("p", { class: "muted" }, "Shapes the tone of this piece, after room reduction and before the hall. It is " +
      "separate from the sound profile: choosing a profile never changes it. While anything plays you hear it at once."),
    f("Low cut", h("select", { "aria-label": "Low cut", onchange: (e) => { c.low_cut_hz = e.target.value === "off" ? null : +e.target.value; eqChanged(); } },
      ...["off", ...eqInfo().low_cuts].map((v) => h("option", { value: v, selected: String(c.low_cut_hz ?? "off") === String(v) }, v === "off" ? "off" : `${v} Hz`)))),
    h("canvas", { id: "eq-curve", class: "eq-curve", width: 600, height: 160, "aria-label": "The EQ's response, from 20 Hz to 20 kHz" }),
    spectrumNote(),
    f("Bands"),
    h("div", { class: "eq-faders" }, ...bands.map((_, i) => fader(bands, i))),
    h("div", { class: "row" },
      h("button", { class: "small", disabled: isFlatEq(c), title: "No low cut and every band at 0 dB: no effect at all", onclick: resetEq }, "Reset to flat"),
      h("button", { id: "eq-bypass", class: `small ${S.eqBypass ? "on" : ""}`, "aria-pressed": String(!!S.eqBypass),
        title: "Listen without the EQ while it plays, at the same loudness. Renders and exports still use it.",
        onclick: () => { S.eqBypass = !S.eqBypass; renderEq(); liveEq(true); } }, S.eqBypass ? "Bypassed (listening)" : "Bypass")),
    h("p", { id: "eq-live", class: "muted", role: "status" }, liveText()));
  drawEqCurve();
}
// The curve: gain in dB against frequency on octaves, 20 Hz to 20 kHz, -12 to +12 dB, with the zero line.
// Under the curve: what the shaded shape behind it is.
function spectrumNote() {
  if (!(S.a && S.a.music_spectrum)) return null;
  return h("p", { class: "muted small-note" }, "Shaded behind the curve: where the music's sound is, averaged over the " +
    "music, from its loudest range (top) to 30 dB below. Its peaks are mostly the piece's own notes; a room's boom can " +
    "add one, so judge by ear.");
}
// The music's spectrum (analysis.music_spectrum), on its own scale: 0 dB (its loudest third of an octave) at the top,
// -30 dB at the bottom, as a faint filled shape.
function drawSpectrum(g, W, H, x, fill) {
  const sp = S.a && S.a.music_spectrum;
  if (!sp) return;
  const y = (db) => 6 + Math.min(30, -db) / 30 * (H - 20);
  g.save(); g.globalAlpha = 0.18; g.fillStyle = fill; g.beginPath(); g.moveTo(x(sp.hz[0]), H - 14);
  sp.hz.forEach((f, i) => g.lineTo(x(f), y(sp.db[i])));
  g.lineTo(x(sp.hz[sp.hz.length - 1]), H - 14); g.closePath(); g.fill();
  g.restore();
}
function drawEqCurve() {
  const cv = $("#eq-curve");
  if (!cv) return;
  const g = cv.getContext("2d"), W = cv.width, H = cv.height, sr = 48000, secs = eqSections(sr, S.cfg);
  const x = (f) => Math.log(f / 20) / Math.log(1000) * W, y = (db) => H / 2 - db / 12 * (H / 2 - 8);
  const css = getComputedStyle(document.body), line = css.getPropertyValue("--line") || "#444", accent = css.getPropertyValue("--wave") || "#c8b48c";
  g.clearRect(0, 0, W, H);
  g.strokeStyle = line; g.fillStyle = css.getPropertyValue("--muted") || "#999"; g.font = "11px sans-serif"; g.lineWidth = 1;
  for (const f of [50, 100, 200, 500, 1000, 2000, 5000, 10000]) {
    g.beginPath(); g.moveTo(x(f), 0); g.lineTo(x(f), H); g.stroke();
    g.fillText(f >= 1000 ? `${f / 1000}k` : String(f), x(f) + 2, H - 3);
  }
  drawSpectrum(g, W, H, x, accent);
  for (const db of [-6, 0, 6]) { g.beginPath(); g.moveTo(0, y(db)); g.lineTo(W, y(db)); g.stroke(); g.fillText(`${db > 0 ? "+" : ""}${db}`, 2, y(db) - 2); }
  g.strokeStyle = accent; g.lineWidth = 2; g.beginPath();
  for (let i = 0; i <= W; i++) { const f = 20 * 1000 ** (i / W), v = y(Math.max(-12, Math.min(12, eqGainDb(secs, f, sr)))); i ? g.lineTo(i, v) : g.moveTo(i, v); }
  g.stroke();
}

// ---------- live listening ----------
// The EQ already in what the player holds: a variant's own, none for the original, a clip or a repair's Before/After,
// and null for what was removed (never EQ'd).
function playingEq() {
  const src = $("#player").getAttribute("src") || "";
  if (/^\/api\/removed-clip\b/.test(src)) return null;
  const v = S.active >= 0 && S.variants ? S.variants[S.active] : null;
  return v && !v.original && v.cfg ? { low_cut_hz: v.cfg.low_cut_hz ?? null, eq: eqBands(v.cfg) } : { low_cut_hz: null, eq: [] };
}
// What to play live: the piece's EQ, minus what the playing sound already has. Returns {sections, note}.
function liveSections(sr) {
  const had = playingEq();
  if (!had || S.eqBypass) return { sections: [], note: !had ? "What was removed plays without the EQ." : "" };
  const now = S.cfg, key = (b) => `${b.type} ${b.hz} ${b.gain_db} ${b.q ?? ""} ${b.slope ?? ""}`;
  const mine = eqBands(now).filter((b) => b.gain_db), its = eqBands(had).filter((b) => b.gain_db);
  const both = new Set(mine.map(key).filter((k) => its.some((b) => key(b) === k)));   // already in the sound: skip
  const secs = [...mine.filter((b) => !both.has(key(b))).map((b) => bandSection(sr, b)),
    ...its.filter((b) => !both.has(key(b))).map((b) => bandSection(sr, b, -1))];   // undo the variant's other bands
  let note = "";
  if (now.low_cut_hz && now.low_cut_hz !== had.low_cut_hz) secs.unshift(lowCutSection(sr, now.low_cut_hz));
  if (had.low_cut_hz && had.low_cut_hz !== now.low_cut_hz)
    note = `This variant was made with a ${had.low_cut_hz} Hz low cut, which can't be taken out live: render it again to hear the change.`;
  return { sections: secs, note };
}
// Range only, on a repair card: its Before and After play with everything outside the repair's Range filtered out, so
// you can hear whether the noise is in it. In plain words: if the beep is loud and clear, the range is right; if you
// hear only hiss or hum, it isn't. Technically: two 2nd-order Butterworth high-passes at Range from and two low-passes
// at Range to (24 dB per octave each side), after the EQ, without the EQ's level matching (the range alone is quieter).
function rangeOnly() {
  const r = S.rangeOnly;
  if (!r || !S.ab || !S.cfg.repairs || S.cfg.repairs[S.ab.i] !== r) return null;
  return repairRange(r);
}
function rangeSections(sr) {
  const g = rangeOnly();
  if (!g) return [];
  const out = [];
  if (g.lo) out.push(lowCutSection(sr, g.lo), lowCutSection(sr, g.lo));
  if (g.hi) out.push(highCutSection(sr, g.hi), highCutSection(sr, g.hi));
  return out;
}
function liveText() {
  if (S.eqBypass) return "Bypassed: you hear the sound without the EQ, at the same loudness. Renders and exports still use it.";
  const { note } = liveSections(48000);
  return (note ? note + " " : "") + (isFlatEq(S.cfg) ? "" :
    "Live, the EQ comes after the hall and the limiter, so it is close to the render but not exact. Render a preview to check.");
}
// The Web Audio chain: player -> filters -> level -> speakers, with the meters (meters.js) tapped off the level. Made
// the first time something plays or the EQ changes, and only from something you did, because browsers start audio only
// after a click; Web Audio then carries the player's sound for good (with a flat EQ it passes it through unchanged).
// The filters run in eq-worklet.js, which takes new settings while it plays, so the chain is never rebuilt when the EQ
// changes: rebuilding while a sound plays starves the chain for a moment, and the browser can then play the buffered
// sound faster to catch up, which is heard as a rise in speed and pitch (a fader dragged rebuilt it dozens of times a
// second). Until the worklet has loaded, or in a browser without worklets, IIRFilterNodes do the same, rebuilt when the
// filters change, the new ones connected before the old are let go. The level is eased to its new value over about
// 20 ms. The engine runs at the recording's sample rate (the previews have the same), so the player's sound isn't
// resampled on its way in.
const LIVE = { ctx: null, src: null, nodes: [], eq: null, level: null, key: null, builtAt: 0, rebuilding: false };
function liveEq(mayStart = false) {
  const t = $("#eq-live");
  if (t) t.textContent = liveText();
  const pl = $("#player");
  if (!LIVE.ctx) {
    if (!mayStart || !window.AudioContext) return;
    try {
      const rate = S.a && S.a.sr;
      try { LIVE.ctx = rate ? new AudioContext({ sampleRate: rate }) : new AudioContext(); }
      catch (e) { LIVE.ctx = new AudioContext(); }   // a rate the browser doesn't offer: its own
      LIVE.src = LIVE.ctx.createMediaElementSource(pl); LIVE.level = LIVE.ctx.createGain();
      LIVE.level.connect(LIVE.ctx.destination);
    } catch (e) { console.error(e); LIVE.ctx = null; return; }
    const ctx = LIVE.ctx;
    ctx.onstatechange = () => { if (ctx === LIVE.ctx && ctx.state !== "running" && !$("#player").paused) wakeAudio(); };
    LIVE.builtAt = performance.now(); LIVE.key = null;
    const r = $("#audio-reconnect"); if (r) r.hidden = false;
    startMeter(LIVE.ctx, LIVE.level);
    startEqWorklet(ctx);
  }
  const sr = LIVE.ctx.sampleRate, { sections } = liveSections(sr);
  const all = [...sections, ...rangeSections(sr)], gain = 10 ** (-eqLevelDb(sections, sr) / 20);
  const key = JSON.stringify([all, gain]);
  if (key !== LIVE.key && LIVE.eq) {
    LIVE.eq.port.postMessage(all);
    LIVE.level.gain.setTargetAtTime(gain, LIVE.ctx.currentTime, 0.005);
    LIVE.key = key;
  } else if (key !== LIVE.key) {
    const old = LIVE.nodes;
    LIVE.nodes = all.map(([b0, b1, b2, , a1, a2]) => LIVE.ctx.createIIRFilter([b0, b1, b2], [1, a1, a2]));
    const chain = [...LIVE.nodes, LIVE.level];
    for (let i = 0; i + 1 < chain.length; i++) chain[i].connect(chain[i + 1]);
    LIVE.src.connect(chain[0]);                                     // the new path first...
    if (old.length) LIVE.src.disconnect(old[0]);
    else if (LIVE.key !== null && chain[0] !== LIVE.level) LIVE.src.disconnect(LIVE.level);
    old.forEach((n) => n.disconnect());                             // ...then let the old one go
    LIVE.level.gain.value = gain;
    LIVE.key = key;
  }
  if (!pl.paused) wakeAudio();
}
// Load eq-worklet.js and move the filters into it: once, the first time the chain is made.
async function startEqWorklet(ctx) {
  if (!ctx.audioWorklet || !window.AudioWorkletNode) return;
  try {
    await ctx.audioWorklet.addModule("eq-worklet.js");
    if (ctx !== LIVE.ctx) return;                          // rebuilt meanwhile (reconnectAudio): it loads its own
    const eq = new AudioWorkletNode(ctx, "hallnotes-eq");
    eq.connect(LIVE.level);
    LIVE.src.connect(eq);                                  // the new path first...
    try { LIVE.src.disconnect(LIVE.nodes.length ? LIVE.nodes[0] : LIVE.level); } catch (e) { /* not connected yet */ }
    LIVE.nodes.forEach((n) => n.disconnect());             // ...then let the old one go
    LIVE.nodes = []; LIVE.eq = eq; LIVE.key = null;
    liveEq();
  } catch (e) { console.error(e); }
}

// ---------- when the speakers or earphones change ----------
// In plain words: the chain above is tied to the output that was in use when it was made. When macOS moves the sound
// elsewhere (AirPods going to a phone and back, earphones in or out, headset mode during a call) the browser may
// pause the chain or leave it on an output that has gone, and nothing is heard until the page is reloaded. So
// Hallnotes first asks the chain to carry on, and if it doesn't, builds a new one on whatever macOS uses now.
// Technically: wakeAudio resumes an AudioContext that isn't "running" (Safari and the Mac app's WebKit also have
// "interrupted"). reconnectAudio closes the context and builds a new one; a media element can feed only one context
// for good (createMediaElementSource), so the player is replaced by a copy holding the same sound and position, and
// the player's listeners are set up again on it. It runs on the browser's devicechange event, when the meter's audio
// thread has sent nothing for AUDIO_STALL_MS while something plays (the context has stopped rendering), and from the
// "No sound? Reconnect" button under the player, for a lost output the browser doesn't report.
const AUDIO_STALL_MS = 2500;
function wakeAudio() {
  const c = LIVE.ctx;
  if (c && c.state !== "running" && c.state !== "closed") c.resume().catch(() => {});
}
function reconnectAudio() {
  if (!LIVE.ctx || LIVE.rebuilding) return;
  LIVE.rebuilding = true;
  const old = $("#player"), src = old.getAttribute("src"), t = old.currentTime, playing = !old.paused;
  old.pause();
  LIVE.ctx.close().catch(() => {});
  Object.assign(LIVE, { ctx: null, src: null, nodes: [], eq: null, level: null, key: null });
  METER.node = null; METER.last = null;
  const pl = old.cloneNode(false);              // the same id, controls and sound
  pl.volume = old.volume; pl.muted = old.muted;
  old.replaceWith(pl); old.removeAttribute("src"); old.load();
  setupPlayer(); setupEq(); setupMeters();
  const done = () => { LIVE.rebuilding = false; };
  if (!src) { liveEq(true); done(); return; }
  pl.addEventListener("loadedmetadata", () => {
    S.codeSeek = Date.now();                    // keeping the place: not a seek by the user
    pl.currentTime = Math.min(t, Math.max(0, pl.duration - 0.05));
    liveEq(true);
    if (playing) play(pl);
    done();
  }, { once: true });
  pl.addEventListener("error", done, { once: true });
}
// ---------- WebKit's leftover sound after a jump ----------
// In plain words: in Safari and the Mac app (both WebKit), after the player jumps to another place, the live chain
// first plays up to 1.5 s of what was playing before the jump, while the playhead already moves at the new place.
// Unplugging and plugging the player back in doesn't clear it; a fresh player does. So, in WebKit only, a jump
// replaces the player with a copy at the new place, plugged into the same chain.
// Technically: measured with an AnalyserNode after the level, on Playwright's WebKit: a seek, paused or playing, gave
// 0.7-1.5 s of the previous position's sound; Chrome gave the new position's at once. A media element can feed only
// one source node, so freshPlayer makes a new element (cloneNode, same src), a new MediaElementSource in the same
// AudioContext connected to the chain's first node, and sets the player's listeners up again (setupPlayer, setupEq,
// setupMeters), as reconnectAudio does but without a new context. It runs just after the seek, so the code that seeked
// has also called play() by then, and the copy plays if the old one was.
const WEBKIT_STALE = /AppleWebKit/.test(navigator.userAgent) && !/Chrome|Chromium|CriOS|Edg/.test(navigator.userAgent);
function freshPlayer() {
  if (!LIVE.ctx || LIVE.rebuilding || LIVE.ctx.state === "closed") return;
  const old = $("#player"), src = old.getAttribute("src");
  if (!src) return;
  LIVE.rebuilding = true;
  const t = old.currentTime, playing = !old.paused;
  old.pause();
  const pl = old.cloneNode(false);
  pl.volume = old.volume; pl.muted = old.muted;
  old.replaceWith(pl); old.removeAttribute("src"); old.load();
  try { LIVE.src.disconnect(); } catch (e) { /* already */ }
  LIVE.src = LIVE.ctx.createMediaElementSource(pl);
  LIVE.src.connect(LIVE.eq || LIVE.nodes[0] || LIVE.level);
  setupPlayer(); setupEq(); setupMeters();
  const done = () => { LIVE.rebuilding = false; };
  pl.addEventListener("loadedmetadata", () => {
    S.codeSeek = Date.now();                    // keeping the place: not a seek by the user
    pl.currentTime = Math.min(t, Math.max(0, pl.duration - 0.05));
    if (playing) play(pl);
    pl.addEventListener("seeked", done, { once: true });
  }, { once: true });
  pl.addEventListener("error", done, { once: true });
}
function setupEq() {
  const pl = $("#player");
  // A new sound in the player (a variant, a clip) may have its own EQ; and the browser starts audio only after a click.
  pl.addEventListener("loadstart", () => liveEq());
  pl.addEventListener("play", () => { wakeAudio(); liveEq(true); });
  if (WEBKIT_STALE) pl.addEventListener("seeking", () => { if (!LIVE.rebuilding) setTimeout(freshPlayer, 0); });
}
function setupAudioOutput() {
  let timer = 0;
  // devicechange often comes several times for one change: act once, after they stop.
  if (navigator.mediaDevices && navigator.mediaDevices.addEventListener)
    navigator.mediaDevices.addEventListener("devicechange", () => { clearTimeout(timer); timer = setTimeout(reconnectAudio, 500); });
  setInterval(() => {
    const pl = $("#player"), now = performance.now();
    if (!LIVE.ctx || LIVE.rebuilding || !METER.node || pl.paused || pl.readyState < 3) return;
    if (now - LIVE.builtAt < AUDIO_STALL_MS || now - (METER.heard || 0) < AUDIO_STALL_MS) return;
    if (LIVE.ctx.state !== "running") { wakeAudio(); if (now - (LIVE.wokeAt || 0) > AUDIO_STALL_MS) { LIVE.wokeAt = now; return; } }
    reconnectAudio();
  }, 1000);
  const b = $("#audio-reconnect");
  if (b) b.addEventListener("click", () => { reconnectAudio(); status("Sound reconnected to the current speakers or earphones.", false, $("#sel-status")); });
}
