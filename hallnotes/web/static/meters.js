// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";

// The meters under the player: short-term loudness against the piece's target, and true peak per channel against its
// ceiling, for whatever is playing (the original, a preview, a variant, a repair's Before/After), as you hear it: after
// the live EQ and its level match (eq.js), before your speakers' volume.
//
// The measuring runs in meter-worklet.js, in the audio thread, tapped off the end of eq.js's Web Audio chain. This file
// starts it, draws the two meters and keeps the highest true peak until you click it. There is no integrated
// loudness here: the rendered report's numbers, measured by ffmpeg on the file, are the exact ones.

const METER = { node: null, starting: false, held: [], last: null, heard: 0 };   // heard: when the audio thread last sent
const LUFS_RANGE = [-40, -6];     // what the loudness bar shows, in LUFS
const TP_RANGE = [-30, 3];        // what the peak bars show, in dBTP

// Called by liveEq once the Web Audio chain exists. Loading the worklet takes a moment; until then nothing is drawn.
async function startMeter(ctx, from) {
  if (METER.node || METER.starting || !ctx.audioWorklet) return;
  METER.starting = true;
  try {
    await ctx.audioWorklet.addModule("meter-worklet.js");
    if (ctx === LIVE.ctx) {
      METER.node = new AudioWorkletNode(ctx, "hallnotes-meter", { numberOfOutputs: 0 });
      METER.node.port.onmessage = (e) => { METER.heard = performance.now(); showMeter(e.data); };
      from.connect(METER.node);
    }
  } catch (e) { console.error(e); }
  METER.starting = false;
  // The chain was rebuilt while the worklet loaded (eq.js reconnectAudio): start the meter on the new one.
  if (ctx !== LIVE.ctx && LIVE.ctx) startMeter(LIVE.ctx, LIVE.level);
}
function resetMeter() {
  if (METER.node) METER.node.port.postMessage("reset");
  METER.last = null;
}
function clearHeld() { METER.held = []; drawMeter(); }

const pct = (v, [lo, hi]) => Math.max(0, Math.min(100, (v - lo) / (hi - lo) * 100));
const dbStr = (v) => Number.isFinite(v) ? v.toFixed(1).replace("-", "−") : "−∞";

function showMeter(m) {
  if ($("#player").paused) return;          // the audio thread may send one more after a pause
  METER.last = m;
  m.tp.forEach((v, i) => { if (!(METER.held[i] >= v)) METER.held[i] = v; });
  drawMeter();
}

// The strip: built once, then only widths and numbers change.
function drawMeter() {
  const el = $("#meters");
  if (!el) return;
  const m = METER.last, target = S.cfg ? S.cfg.target_lufs : null, ceil = S.cfg ? S.cfg.ceiling_db : null;
  if (!el.firstChild) {
    el.append(
      h("div", { class: "meter-row" },
        h("span", { class: "meter-name", title: "Short-term loudness: the last 3 seconds as you hear them, in LUFS (BS.1770). The line is the piece's target loudness." }, "Loudness"),
        h("div", { class: "meter-bar" }, h("div", { class: "meter-fill", id: "m-lufs" }), h("div", { class: "meter-mark", id: "m-target" })),
        h("span", { class: "meter-num", id: "m-lufs-n" })),
      h("div", { class: "meter-row", title: "True peak per channel, the highest point of the sound wave including between samples, in dBTP. The line is the piece's ceiling. The number is the highest so far: click to reset it.", onclick: clearHeld },
        h("span", { class: "meter-name" }, "True peak"),
        h("div", { class: "meter-pair" },
          h("div", { class: "meter-bar thin" }, h("div", { class: "meter-fill", id: "m-tp0" }), h("div", { class: "meter-mark", id: "m-ceil0" })),
          h("div", { class: "meter-bar thin" }, h("div", { class: "meter-fill", id: "m-tp1" }), h("div", { class: "meter-mark", id: "m-ceil1" }))),
        h("span", { class: "meter-num", id: "m-tp-n" })));
  }
  const lufs = m ? m.lufs : -Infinity, tp = m ? m.tp : [];
  $("#m-lufs").style.width = pct(lufs, LUFS_RANGE) + "%";
  $("#m-lufs").classList.toggle("over", target != null && lufs > target + 1);
  $("#m-lufs-n").textContent = `${dbStr(lufs)} LUFS` + (target != null ? ` · target ${dbStr(target)}` : "");
  const mk = $("#m-target");
  mk.hidden = target == null; if (target != null) mk.style.left = pct(target, LUFS_RANGE) + "%";
  for (const i of [0, 1]) {
    const v = tp.length ? tp[Math.min(i, tp.length - 1)] : -Infinity;
    const f = $(`#m-tp${i}`);
    f.style.width = pct(v, TP_RANGE) + "%";
    f.classList.toggle("over", ceil != null && v > ceil);
    const c = $(`#m-ceil${i}`); c.hidden = ceil == null; if (ceil != null) c.style.left = pct(ceil, TP_RANGE) + "%";
  }
  const held = METER.held.length ? Math.max(...METER.held) : null;
  const n = $("#m-tp-n");
  n.textContent = held == null ? "highest −∞ dBTP" : `highest ${dbStr(held)} dBTP`;
  n.classList.toggle("bad", held != null && ceil != null && held > ceil);
}

function setupMeters() {
  const pl = $("#player");
  const show = (on) => { const el = $("#meters"); el.hidden = false; el.classList.toggle("paused", !on); if (!on) { METER.last = null; drawMeter(); } };
  pl.addEventListener("playing", () => { resetMeter(); show(true); drawMeter(); });
  pl.addEventListener("seeked", resetMeter);
  pl.addEventListener("pause", () => show(false));
  pl.addEventListener("ended", () => show(false));
}
