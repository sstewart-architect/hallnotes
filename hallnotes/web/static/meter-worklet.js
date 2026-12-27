// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";

// The live meter's measuring part. It runs in the browser's audio thread (an AudioWorklet), so it sees every sample
// you hear, and sends the page short-term loudness and true peak about ten times a second. meters.js draws them.
//
// Known limits: it is a meter for listening, not for delivery. Its true peak comes from a simple 4x interpolator, not
// ffmpeg's: on the synthetic test recording it read 0.3 dB below ffmpeg's (2.1 against 2.4 dBTP), while its loudest
// short-term loudness matched (-12.1 LUFS). The numbers in the rendered report, measured by ffmpeg ebur128 on the
// file, are the ones to trust.

// ---------- K-weighting (ITU-R BS.1770) ----------
// In plain words: loudness meters don't count every pitch the same. Deep bass counts for less and the upper range for a
// little more, roughly as our ears do, so a number in LUFS matches how loud music sounds.
// Technically: two biquads, a high shelf (+4 dB above about 1.7 kHz) and a high-pass at about 38 Hz, with the
// coefficients worked out for the audio context's sample rate the way pyloudnorm does (bilinear transform of the
// BS.1770 filters; at 48 kHz they give the standard's published coefficients). Each is [b0, b1, b2, a1, a2], a0 = 1.
function kWeighting(fs) {
  let K = Math.tan(Math.PI * 1681.974450955533 / fs), Q = 0.7071752369554196;
  const Vh = 10 ** (3.999843853973347 / 20), Vb = Vh ** 0.4996667741545416;
  let a0 = 1 + K / Q + K * K;
  const shelf = [(Vh + Vb * K / Q + K * K) / a0, 2 * (K * K - Vh) / a0, (Vh - Vb * K / Q + K * K) / a0,
    2 * (K * K - 1) / a0, (1 - K / Q + K * K) / a0];
  K = Math.tan(Math.PI * 38.13547087602444 / fs); Q = 0.5003270373238773; a0 = 1 + K / Q + K * K;
  const hp = [1, -2, 1, 2 * (K * K - 1) / a0, (1 - K / Q + K * K) / a0];
  return [shelf, hp];
}

// ---------- true peak ----------
// In plain words: between two samples the real sound wave can rise higher than either sample, and a converter or an
// MP3 can clip there. True peak looks between the samples to find that highest point.
// Technically: 4x oversampling with a windowed-sinc low-pass (64 taps, Hann window, cutoff at the original Nyquist),
// split into 4 phases of 16 taps; the largest absolute value of the 4 phases is the true peak, in dBTP.
const TP_TAPS = 16, TP_PHASES = 4;
function tpPhases() {
  const n = TP_TAPS * TP_PHASES, c = (n - 1) / 2, h = [];
  for (let p = 0; p < TP_PHASES; p++) h.push(new Float32Array(TP_TAPS));
  for (let i = 0; i < n; i++) {
    const x = (i - c) / TP_PHASES;
    const v = (x === 0 ? 1 : Math.sin(Math.PI * x) / (Math.PI * x)) * (0.5 - 0.5 * Math.cos(2 * Math.PI * (i + 0.5) / n));
    h[i % TP_PHASES][Math.floor(i / TP_PHASES)] = v;
  }
  // each phase sums to 1, so a steady level stays the same
  for (const ph of h) { const s = ph.reduce((a, b) => a + b, 0); for (let k = 0; k < TP_TAPS; k++) ph[k] /= s; }
  return h;
}

class Meter extends AudioWorkletProcessor {
  constructor() {
    super();
    this.k = kWeighting(sampleRate);
    this.tp = tpPhases();
    this.ch = [];                                  // per channel: filter states and the last TP_TAPS samples
    this.blockN = Math.round(sampleRate / 10);     // one 100 ms block, the BS.1770 step for short-term loudness
    this.blocks = new Float64Array(30);            // the last 3 s of blocks' K-weighted energy (sum over channels)
    this.bi = 0; this.filled = 0; this.n = 0; this.acc = 0;
    this.peaks = [];
    // the page says "reset" when another sound starts or playback jumps, so the 3 s don't mix two places
    this.port.onmessage = () => { this.blocks.fill(0); this.filled = 0; this.n = 0; this.acc = 0; };
  }
  chan(i) {
    if (!this.ch[i]) this.ch[i] = { s: [0, 0, 0, 0], t: [0, 0, 0, 0], hist: new Float32Array(TP_TAPS), hi: 0 };
    if (this.peaks[i] == null) this.peaks[i] = 0;
    return this.ch[i];
  }
  process(inputs) {
    const inp = inputs[0];
    if (!inp || !inp.length) return true;
    const [sh, hp] = this.k, len = inp[0].length;
    for (let i = 0; i < len; i++) {
      let e = 0;
      for (let c = 0; c < inp.length; c++) {
        const st = this.chan(c), x = inp[c][i];
        // K-weighting, direct form I: shelf (state s) then high-pass (state t)
        const y1 = sh[0] * x + sh[1] * st.s[0] + sh[2] * st.s[1] - sh[3] * st.s[2] - sh[4] * st.s[3];
        st.s[1] = st.s[0]; st.s[0] = x; st.s[3] = st.s[2]; st.s[2] = y1;
        const y2 = hp[0] * y1 + hp[1] * st.t[0] + hp[2] * st.t[1] - hp[3] * st.t[2] - hp[4] * st.t[3];
        st.t[1] = st.t[0]; st.t[0] = y1; st.t[3] = st.t[2]; st.t[2] = y2;
        e += y2 * y2;
        // true peak: push the sample, then the 4 interpolated values around it
        st.hist[st.hi] = x; st.hi = (st.hi + 1) % TP_TAPS;
        let pk = this.peaks[c];
        for (const ph of this.tp) {
          let v = 0;
          for (let k = 0; k < TP_TAPS; k++) v += ph[k] * st.hist[(st.hi - 1 - k + 2 * TP_TAPS) % TP_TAPS];
          if (v < 0) v = -v;
          if (v > pk) pk = v;
        }
        if (Math.abs(x) > pk) pk = Math.abs(x);
        this.peaks[c] = pk;
      }
      this.acc += e;
      if (++this.n === this.blockN) {
        this.blocks[this.bi] = this.acc / this.blockN; this.bi = (this.bi + 1) % this.blocks.length;
        this.filled = Math.min(this.filled + 1, this.blocks.length);
        this.acc = 0; this.n = 0;
        this.report();
      }
    }
    return true;
  }
  // Short-term loudness: -0.691 + 10 log10 of the mean K-weighted energy of the last 3 s, summed over the channels
  // (BS.1770's channel weights are 1 for left and right). Until 3 s have played it uses what there is.
  report() {
    let m = 0;
    for (let i = 0; i < this.filled; i++) m += this.blocks[i];
    m /= this.filled || 1;
    this.port.postMessage({ lufs: m > 0 ? -0.691 + 10 * Math.log10(m) : -Infinity, tp: this.peaks.map((p) => p > 0 ? 20 * Math.log10(p) : -Infinity) });
    this.peaks = this.peaks.map(() => 0);
  }
}
registerProcessor("hallnotes-meter", Meter);
