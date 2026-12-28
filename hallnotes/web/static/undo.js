// Undo and redo for a piece's settings.
//
// What it does: every change to the piece (a setting, the EQ, a repair added, changed or deleted, an edge dragged,
// the music or duck times, the noise sample, a recommendation applied, a sound profile chosen, a noise marked as
// not a noise) becomes a step that ⌘Z / Ctrl+Z takes back and ⇧⌘Z / Ctrl+Y puts back, as do the Undo and Redo
// buttons in the top bar. Variants and exports are files, so they are not steps.
//
// How it fits: app.js calls undoNote() from markDirty(), which every change already goes through. undoNote()
// compares the piece with how it stood after the last step; if it differs, the old state becomes a step. So no
// change needs to say it is one, and a change that alters nothing (a redraw) adds no step. Quick changes of the
// same kind (a slider dragged, an edge moved) merge into one step. The history is for this session only: opening
// a recording, or Start fresh, clears it.

const UNDO_MAX = 100;        // steps kept; the oldest goes first
const UNDO_MERGE_MS = 800;   // changes of the same kind closer than this are one step (a slider being dragged)
const U = { past: [], future: [], cur: null, curKey: "", lastAt: 0, restoring: false };

// What a step brings back: everything about the piece that its settings and choices hold.
function undoState() {
  return { cfg: clone(S.cfg), sound: clone(S.sound), applied: [...(S.applied || [])].sort(),
    notNoise: clone(S.notNoise || []), openingKeep: clone(S.openingKeep), taken: clone(S.taken || {}) };
}
// Forget the history and start from the piece as it stands (after opening a recording).
function undoReset() {
  U.past = []; U.future = []; U.lastAt = 0;
  U.cur = S.cfg ? undoState() : null; U.curKey = U.cur ? JSON.stringify(U.cur) : "";
  renderUndo();
}
// Called after each change: if the piece now differs from the last step, the state before it becomes a step.
function undoNote() {
  if (U.restoring || !S.cfg) return;
  const now = undoState(), key = JSON.stringify(now);
  if (!U.cur) { U.cur = now; U.curKey = key; return; }
  if (key === U.curKey) return;
  const label = describeChange(U.cur, now), t = Date.now(), last = U.past[U.past.length - 1];
  // Merge into the last step (keeping the state before it) when it is the same kind of change, just after it.
  if (!(last && !U.future.length && last.label === label && t - U.lastAt < UNDO_MERGE_MS)) {
    U.past.push({ state: U.cur, label });
    if (U.past.length > UNDO_MAX) U.past.shift();
  }
  U.future = []; U.cur = now; U.curKey = key; U.lastAt = t;
  renderUndo();
}
function undo() { undoStep(U.past, U.future, "Undid"); }
function redo() { undoStep(U.future, U.past, "Redid"); }
function undoStep(from, to, verb) {
  const s = from.pop();
  if (!s) return;
  to.push({ state: U.cur, label: s.label });
  U.restoring = true;
  try {
    S.cfg = clone(s.state.cfg); S.sound = clone(s.state.sound); S.applied = new Set(s.state.applied);
    S.notNoise = clone(s.state.notNoise); S.openingKeep = clone(s.state.openingKeep); S.taken = clone(s.state.taken || {});
    S.hiRepair = null;   // its number may now be another repair's
    refresh();
  } finally { U.restoring = false; }
  U.cur = undoState(); U.curKey = JSON.stringify(U.cur); U.lastAt = 0;
  renderUndo();
  status(`${verb}: ${s.label}.`);
}
function renderUndo() {
  const u = $("#btn-undo"), r = $("#btn-redo");
  if (!u || !r) return;
  u.hidden = r.hidden = !S.a;
  const lu = U.past[U.past.length - 1], lr = U.future[U.future.length - 1];
  u.disabled = !lu; r.disabled = !lr;
  u.title = lu ? `Undo: ${lu.label} (⌘Z or Ctrl+Z)` : "Nothing to undo";
  r.title = lr ? `Redo: ${lr.label} (⇧⌘Z or Ctrl+Y)` : "Nothing to redo";
}

// A few words naming what changed between two states, for the buttons' tooltips and the status line.
function describeChange(a, b) {
  // A profile chosen names the profile; a setting changed by hand (which makes the piece Custom) names the setting.
  if ((a.sound && a.sound.set) !== (b.sound && b.sound.set) && b.sound && b.sound.set !== "custom") {
    const lab = b.sound.set === "custom" ? "Custom" : ((S.prefs && S.prefs.presets[b.sound.set]) || {}).label || b.sound.set;
    return `sound profile ${lab}`;
  }
  if (a.applied.length !== b.applied.length) return a.applied.length < b.applied.length ? "recommendation applied" : "recommendation taken back";
  const ra = a.cfg.repairs || [], rb = b.cfg.repairs || [];
  if (rb.length > ra.length) {
    const keys = new Set(ra.map((r) => JSON.stringify(r)));
    const r = rb.find((x) => !keys.has(JSON.stringify(x))) || rb[rb.length - 1];
    return `${presetName(r.preset)} repair added`;
  }
  if (rb.length < ra.length) return "repair deleted";
  if (JSON.stringify(ra) !== JSON.stringify(rb)) return "repair changed";
  if (JSON.stringify(a.notNoise) !== JSON.stringify(b.notNoise)) return "noise marked as not a noise";
  if (JSON.stringify(a.cfg.eq) !== JSON.stringify(b.cfg.eq)) return "EQ";
  const keys = [...new Set([...Object.keys(a.cfg), ...Object.keys(b.cfg)])]
    .filter((k) => JSON.stringify(a.cfg[k]) !== JSON.stringify(b.cfg[k]));
  if (keys.length === 1) return `${NAMES[keys[0]] || keys[0].replace(/_/g, " ")} changed`;
  return keys.length ? "settings changed" : "change";
}

function setupUndo() {
  $("#btn-undo").onclick = undo;
  $("#btn-redo").onclick = redo;
  window.addEventListener("keydown", (e) => {
    if (!(e.metaKey || e.ctrlKey) || e.altKey || !S.a || document.querySelector("dialog[open]")) return;
    const t = e.target.tagName;
    if (t === "INPUT" && !["checkbox", "radio", "range", "button"].includes(e.target.type) || t === "TEXTAREA") return;   // typing keeps its own undo
    const k = e.key.toLowerCase();
    if (k === "z" && !e.shiftKey) { e.preventDefault(); undo(); }
    else if ((k === "z" && e.shiftKey) || (k === "y" && !e.metaKey)) { e.preventDefault(); redo(); }
  });
  renderUndo();
}
