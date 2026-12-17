/* frontend/src/pages/fleetSoundKit.js — ── FLEET_SOUNDS_20261217 ── (TD-265)
 *
 * The Fleet Monitor's alert sounds in the app (the website plays the same: monitor_server/sounds.py, WEB_JS):
 *   entry     an entry (a basket is one entry)
 *   win       an exit whose P&L is above zero
 *   loss      an exit whose P&L is zero, below zero or not known
 *   critical  a critical alert, an order rejected, a machine offline in market hours
 * The portal decides which sound an event gets (no sound for an Iron Condor's wing legs); this file only plays it.
 * TONES is the portal's sounds.TONES, character for character between the markers (a test compares them).
 * Each sound gets its own short-lived AudioContext, closed after it ends, as the app's own trade sounds do
 * (context/NotificationProvider.jsx: a long-lived context goes silent in the desktop webviews).
 * The choice (on / off, and per sound) is kept on this device (localStorage "fleetSounds").
 */

// [frequency Hz, length s, wave, start ms, loudness]
export const TONES = /*TONES*/{"entry":[[587.33,0.11,"triangle",0,0.32],[880,0.18,"triangle",120,0.32]],"win":[[523.25,0.09,"sine",0,0.3],[659.25,0.09,"sine",90,0.3],[783.99,0.09,"sine",180,0.3],[1046.5,0.32,"sine",270,0.32]],"loss":[[392,0.2,"triangle",0,0.34],[329.63,0.2,"triangle",210,0.34],[261.63,0.42,"triangle",420,0.34]],"critical":[[880,0.15,"square",0,0.16],[660,0.15,"square",170,0.16],[880,0.15,"square",340,0.16],[660,0.15,"square",510,0.16],[880,0.15,"square",680,0.16],[660,0.22,"square",850,0.16]]}/*END*/;
export const ORDER = ["critical", "loss", "win", "entry"];   // several kinds at once: played in this order
export const NAMES = { entry: "Entries", win: "Positive exits", loss: "Negative exits", critical: "Critical alerts" };
export const GAP_MS = 1600;     // between two sounds of one batch
export const POLL_MS = 5000;    // as the website
export const IDLE_MS = 60000;   // not signed in, or the portal without the sounds feed yet
const KEY = "fleetSounds";

export function loadPrefs(storage = globalThis.localStorage) {
  let j = {};
  try { j = JSON.parse(storage?.getItem(KEY) || "{}") || {}; } catch { j = {}; }
  const o = { on: j.on !== false };
  for (const k of ORDER) o[k] = j[k] !== false;
  return o;
}

export function savePrefs(p, storage = globalThis.localStorage) {
  try { storage?.setItem(KEY, JSON.stringify(p)); } catch { /* private mode: the choice lasts this session */ }
}

/* Which items to show and which sounds to play, in ORDER, each kind once; `seen` is a Set of ids already handled. */
export function pick(items, prefs, seen) {
  const shown = [];
  const kinds = new Set();
  for (const it of Array.isArray(items) ? items : []) {
    if (!it || !it.id || !TONES[it.sound] || seen.has(it.id)) continue;
    seen.add(it.id);
    if (!prefs.on || !prefs[it.sound]) continue;
    shown.push(it);
    kinds.add(it.sound);
  }
  if (seen.size > 500) {         // keep the set small: the ids only ever go up
    const keep = [...seen].slice(-200);
    seen.clear();
    keep.forEach((x) => seen.add(x));
  }
  return { shown, kinds: ORDER.filter((k) => kinds.has(k)) };
}

export function playSound(kind) {
  const tones = TONES[kind];
  const Ctx = typeof window !== "undefined" ? (window.AudioContext || window.webkitAudioContext) : null;
  if (!tones || !Ctx) return;
  try {
    const c = new Ctx();
    const go = () => {
      let end = 0;
      for (const [freq, dur, wave, at, vol] of tones) {
        try {
          const s = c.currentTime + at / 1000;
          const o = c.createOscillator();
          const g = c.createGain();
          o.type = wave;
          o.frequency.value = freq;
          g.gain.setValueAtTime(0.0001, s);
          g.gain.exponentialRampToValueAtTime(vol, s + 0.012);
          g.gain.exponentialRampToValueAtTime(0.0001, s + dur);
          o.connect(g);
          g.connect(c.destination);
          o.start(s);
          o.stop(s + dur + 0.02);
        } catch { /* skip this tone */ }
        end = Math.max(end, at / 1000 + dur);
      }
      setTimeout(() => { try { c.close(); } catch { /* already closed */ } }, (end + 0.2) * 1000);
    };
    if (c.state === "suspended") c.resume().then(go).catch(() => { try { c.close(); } catch { /* */ } });
    else go();
  } catch { /* never throw from a sound */ }
}

export function playKinds(kinds, play = playSound) {
  kinds.forEach((k, i) => setTimeout(() => play(k), i * GAP_MS));
}
