// ── VET_FG_SWEEP_20261207 ── Sweep-builder axes for the VET opening flip
// guard (TD-164). Pure helpers, no React, so test_vet_fg_sweep.py can run them
// under node. The window rule mirrors the backend
// (vet_v1_engine.flip_guard_window_from_cfg): start < end, both inside
// 09:15–15:30, start inclusive, end exclusive.
export const FG_OPEN = 555;     // 09:15
export const FG_CLOSE = 930;    // 15:30
export const FG_START_DEFAULT = "09:25";   // ── VET_FG_LIVE_20261209 ── (was 09:30)
export const FG_END_DEFAULT = "11:00";     // ── VET_FG_LIVE_20261209 ── (was 10:00)

// "9:30" / "09:30" → 570; anything else → null
export function fgMinutes(t) {
  const m = String(t ?? "").trim().match(/^(\d{1,2}):(\d{2})$/);
  if (!m) return null;
  const h = Number(m[1]), mm = Number(m[2]);
  if (h > 23 || mm > 59) return null;
  return h * 60 + mm;
}

const _fmt = (min) => `${String(Math.floor(min / 60)).padStart(2, "0")}:${String(min % 60).padStart(2, "0")}`;

// "" when the window is one the engine accepts, else the reason
export function fgWindowError(start, end) {
  const s = fgMinutes(start), e = fgMinutes(end);
  if (s == null || e == null) return `flip guard window ${start}–${end} is not HH:MM`;
  if (!(FG_OPEN <= s && s < e && e <= FG_CLOSE)) return `flip guard window ${start}–${end} must have start before end, both inside 09:15–15:30`;
  return "";
}

// the error a config would get from the engine ("" when off or valid)
export function fgConfigError(c) {
  if (!c || !c.flip_guard_enabled) return "";
  return fgWindowError(c.flip_guard_start || FG_START_DEFAULT, c.flip_guard_end || FG_END_DEFAULT);
}

// one time token → { v: "HH:MM" } inside the session, or { err }
export function parseFgTime(tok) {
  const m = fgMinutes(tok);
  if (m == null) return { err: `"${tok}" must be HH:MM` };
  if (m < FG_OPEN || m > FG_CLOSE) return { err: `"${tok}" is outside 09:15–15:30` };
  return { v: _fmt(m) };
}

// one window token → { v: { on:false } } for OFF, { v: { on:true, start, end } } for HH:MM-HH:MM
export function parseFgWindow(tok) {
  const t = String(tok ?? "").trim();
  if (/^off$/i.test(t)) return { v: { on: false } };
  const m = t.match(/^(\d{1,2}:\d{2})\s*[-–]\s*(\d{1,2}:\d{2})$/);
  if (!m) return { err: `"${tok}" must be OFF or HH:MM-HH:MM (e.g. 09:30-10:00)` };
  const s = parseFgTime(m[1]), e = parseFgTime(m[2]);
  if (s.err) return s;
  if (e.err) return e;
  const why = fgWindowError(s.v, e.v);
  if (why) return { err: `"${tok}": start must be before end` };
  return { v: { on: true, start: s.v, end: e.v } };
}

// apply() for the three axes. start / end turn the guard on and keep the
// other end from the form (or its default).
export function applyFgWindow(c, v) {
  if (!v.on) { c.flip_guard_enabled = false; return; }
  c.flip_guard_enabled = true; c.flip_guard_start = v.start; c.flip_guard_end = v.end;
}
export function applyFgStart(c, v) {
  c.flip_guard_enabled = true; c.flip_guard_start = v;
  if (!c.flip_guard_end) c.flip_guard_end = FG_END_DEFAULT;
}
export function applyFgEnd(c, v) {
  c.flip_guard_enabled = true; c.flip_guard_end = v;
  if (!c.flip_guard_start) c.flip_guard_start = FG_START_DEFAULT;
}

// ── VET_FG_DISPLAY_20261207 ── the window a run used, for the Queue row and
// the Run page's parameter chips (TD-165): "09:15–09:45", or "" when the
// guard is off (or the config predates it).
export function fgWindowLabel(c) {
  if (!c || !c.flip_guard_enabled) return "";
  return `${c.flip_guard_start || FG_START_DEFAULT}–${c.flip_guard_end || FG_END_DEFAULT}`;
}

export const fmtFgWindow = (v) => (v.on ? `FG ${v.start}–${v.end}` : "FG off");
export const fmtFgStart = (v) => `FG from ${v}`;
export const fmtFgEnd = (v) => `FG to ${v}`;

// Drop sweep combos whose window the engine would refuse (a start×end grid
// always has some with start ≥ end). → { kept, skipped: [label…] }
export function dropBadFgCombos(base, combos, labelOf) {
  const kept = [], skipped = [];
  for (const overrides of combos) {
    const cfg = JSON.parse(JSON.stringify(base || {}));
    overrides.forEach(([a, v]) => a.apply(cfg, v));
    if (fgConfigError(cfg)) skipped.push(labelOf(overrides)); else kept.push(overrides);
  }
  return { kept, skipped };
}
