/* frontend/src/pages/FleetSounds.jsx — ── FLEET_SOUNDS_20261217 ── (TD-265)
 *
 * FleetSoundsWatcher: mounted once for the whole app (App.jsx: admin licences, once "Show Fleet" is on), so the
 * sounds play on every page and while the window is in the background. Every POLL_MS it asks the app's backend for
 * what to sound since its cursor (/api/fleet-view/view/sounds → the portal's /api/v1/app/sounds; the backend drops
 * this machine's own events), plays each new kind once (pages/fleetSoundKit.js) and shows a short toast saying what
 * it was. The first answer sets the cursor only, so opening the app never replays the day. Not signed in to the
 * Fleet page, or a portal without the feed yet: it asks again every IDLE_MS, silently.
 *
 * FleetSoundsButton: the ♪ on the Fleet page's header (pages/fleetKit.jsx Frame): sounds on / off, each of the four
 * on / off, and a Test for each.
 */
import { useEffect, useRef, useState } from "react";
import { getApiBase } from "../api/base";
import { useToast } from "../components/ToastNotifications";
import { colors, spacing, typography } from "../tokens";
import { NAMES, POLL_MS, IDLE_MS, loadPrefs, savePrefs, pick, playSound, playKinds } from "./fleetSoundKit";

const TOAST = {
  entry: { type: "info", icon: "➕", duration: 6000 },
  win: { type: "success", icon: "▲", duration: 8000 },
  loss: { type: "danger", icon: "▼", duration: 8000 },
  critical: { type: "danger", icon: "🚨", duration: 15000 },
};
const PREFS_EVENT = "fleet-sounds-prefs";

async function ask(after, t) {
  const q = after === null ? "" : `?after=${encodeURIComponent(after)}&t=${encodeURIComponent(t)}`;
  const r = await fetch(`${getApiBase()}/api/fleet-view/view/sounds${q}`, { cache: "no-store" });
  let b = {};
  try { b = await r.json(); } catch { b = {}; }
  return { status: r.status, body: b && typeof b === "object" ? b : {} };
}

export function FleetSoundsWatcher() {
  const toast = useToast();
  const toastRef = useRef(toast);
  toastRef.current = toast;
  useEffect(() => {
    let stop = false;
    let timer = null;
    let after = null;
    let t = null;
    const seen = new Set();
    const tick = async () => {
      let wait = POLL_MS;
      try {
        const { status, body } = await ask(after, t);
        const d = body.data;
        if (status === 403 || body.signed_in === false || body.not_found) {
          after = null;               // signed out (or no feed yet): start afresh, without a replay, once it is back
          wait = IDLE_MS;
        } else if (body.ok && d && d.after !== undefined) {
          const first = after === null;
          after = d.after;
          t = d.t;
          if (!first) {
            const { shown, kinds } = pick(d.sounds, loadPrefs(), seen);
            shown.slice(-4).forEach((it) => {
              const o = TOAST[it.sound];
              toastRef.current?.custom?.({ ...o, title: `Fleet · ${NAMES[it.sound]} · ${it.machine || ""}`,
                message: String(it.text || "") });
            });
            playKinds(kinds);
          }
        }                             // anything else (the portal not reached): same cursor, next tick
      } catch { /* the app's backend did not answer: next tick */ }
      if (!stop) timer = setTimeout(tick, wait);
    };
    tick();
    return () => { stop = true; clearTimeout(timer); };
  }, []);
  return null;
}

export function FleetSoundsButton() {
  const [open, setOpen] = useState(false);
  const [side, setSide] = useState("right");   // the panel opens toward the room it has (a phone: the ♪ is on the left)
  const [prefs, setPrefs] = useState(loadPrefs);
  const wrap = useRef(null);
  useEffect(() => {
    const re = () => setPrefs(loadPrefs());
    window.addEventListener(PREFS_EVENT, re);
    window.addEventListener("storage", re);
    return () => { window.removeEventListener(PREFS_EVENT, re); window.removeEventListener("storage", re); };
  }, []);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (wrap.current && !wrap.current.contains(e.target)) setOpen(false); };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [open]);
  const set = (k, v) => {
    const p = { ...prefs, [k]: v };
    savePrefs(p);
    setPrefs(p);
    window.dispatchEvent(new Event(PREFS_EVENT));
  };
  const btn = {
    background: "transparent", border: `1px solid ${colors.border.medium}`, borderRadius: 6, padding: "4px 10px",
    fontSize: 13, fontWeight: 700, cursor: "pointer", color: prefs.on ? colors.text.secondary : colors.text.muted,
    textDecoration: prefs.on ? "none" : "line-through",
  };
  return (
    <div ref={wrap} style={{ position: "relative" }}>
      <button type="button" style={btn} aria-haspopup="true" aria-expanded={open} data-testid="fleet-sounds"
        title={prefs.on ? "Sounds on" : "Sounds off"} onClick={() => {
          const r = wrap.current?.getBoundingClientRect?.();
          setSide(r && r.right < 300 ? "left" : "right");
          setOpen((o) => !o);
        }}>♪ Sounds</button>
      {open && (
        <div data-testid="fleet-sounds-panel" style={{ position: "absolute", [side]: 0, top: "calc(100% + 6px)", zIndex: 50,
          width: "min(290px, calc(100vw - 24px))", boxSizing: "border-box", background: colors.bg.secondary, border: `1px solid ${colors.border.light}`, borderRadius: 10,
          padding: `${spacing.md}px ${spacing.lg}px`, boxShadow: "0 8px 24px rgba(0,0,0,.35)" }}>
          <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.sm }}>Fleet sounds on this device</div>
          <label style={{ display: "flex", alignItems: "center", gap: 8, padding: "5px 0 8px", fontWeight: 600, fontSize: 13,
            color: colors.text.primary, borderBottom: `1px solid ${colors.border.light}`, marginBottom: 4, cursor: "pointer" }}>
            <input type="checkbox" checked={prefs.on} onChange={(e) => set("on", e.target.checked)} data-testid="fleet-sounds-on" />
            Play sounds
          </label>
          {["entry", "win", "loss", "critical"].map((k) => (
            <div key={k} style={{ display: "flex", alignItems: "center", gap: 8, padding: "5px 0", fontSize: 13,
              color: prefs.on ? colors.text.primary : colors.text.muted }}>
              <label style={{ display: "flex", alignItems: "center", gap: 8, flex: 1, cursor: "pointer" }}>
                <input type="checkbox" checked={prefs[k]} disabled={!prefs.on} onChange={(e) => set(k, e.target.checked)}
                  data-testid={`fleet-sounds-${k}`} />
                {NAMES[k]}
              </label>
              <button type="button" onClick={() => playSound(k)} data-testid={`fleet-sounds-test-${k}`}
                style={{ background: "transparent", border: `1px solid ${colors.border.medium}`, borderRadius: 6,
                  color: colors.text.secondary, fontSize: 11, padding: "2px 8px", cursor: "pointer" }}>▶ Test</button>
            </div>
          ))}
          <div style={{ ...typography.bodySmall, color: colors.text.muted, marginTop: spacing.sm, lineHeight: 1.4 }}>
            Wings make no sound. LIVE trades of the fleet&apos;s other machines only: this machine beeps for its own
            already. Plays on every page while the app is open.
          </div>
        </div>
      )}
    </div>
  );
}
