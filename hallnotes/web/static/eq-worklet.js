// SPDX-License-Identifier: GPL-3.0-or-later
"use strict";

// The live EQ's filters, run in the browser's audio thread (an AudioWorklet). eq.js works out the filters and sends
// them here whenever the EQ changes, so moving a fader changes numbers in a running filter instead of rebuilding the
// Web Audio chain.
//
// In plain words: a fader dragged while music plays used to rebuild the chain dozens of times a second; each rebuild
// starved the sound for a moment, and the browser caught up by playing faster, heard as the pitch rising for a few
// seconds. Here the sound keeps flowing and only the filter's settings change.
// Technically: a cascade of second-order sections, each [b0, b1, b2, 1, a1, a2] as eq.js's shelfSection, bellSection,
// lowCutSection and highCutSection give them (the same as dsp/master.eq), run in transposed direct form II per
// channel. A section keeps its two state values when its settings change; one added starts from silence. The level
// matching stays in eq.js, as a GainNode after this one.
//
// Known limits: a large jump in a filter's settings mid-note can click faintly, as with any filter changed while it
// runs; a fader moves in small steps, so its changes stay inaudible.

class HallnotesEq extends AudioWorkletProcessor {
  constructor() {
    super();
    this.secs = [];
    this.state = [];          // per section, per channel: [z1, z2]
    this.port.onmessage = (e) => {
      this.secs = e.data;
      this.state = this.secs.map((_, i) => this.state[i] || []);
    };
  }

  process(inputs, outputs) {
    const inp = inputs[0], out = outputs[0];
    if (!inp || !inp.length) return true;
    for (let c = 0; c < out.length; c++) {
      const y = out[c];
      y.set(inp[Math.min(c, inp.length - 1)]);
      for (let k = 0; k < this.secs.length; k++) {
        const s = this.secs[k], b0 = s[0], b1 = s[1], b2 = s[2], a1 = s[4], a2 = s[5];
        const z = this.state[k][c] || (this.state[k][c] = [0, 0]);
        let z1 = z[0], z2 = z[1];
        for (let n = 0; n < y.length; n++) {
          const x = y[n], o = b0 * x + z1;
          z1 = b1 * x - a1 * o + z2;
          z2 = b2 * x - a2 * o;
          y[n] = o;
        }
        z[0] = z1; z[1] = z2;
      }
    }
    return true;
  }
}

registerProcessor("hallnotes-eq", HallnotesEq);
