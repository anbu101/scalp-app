/**
 * NotificationProvider — src/context/NotificationProvider.jsx
 *
 * Global, app-wide notifications (audio + toast) for ALL strategies in BOTH
 * paper and live modes.
 *
 * TWO classes of event ride the same /api/app/events feed:
 *
 *   1. TRADE events (ENTER / TP / SL / EXIT) — fire audio + a transient toast.
 *      NOT added to the notification center (high-frequency; own surfaces).
 *
 *   2. ALERT events (event_type === "ALERT") — operational "needs attention"
 *      cases (dead/rejected entries, partial fills, GTT failures, timeouts,
 *      and system-state alerts like relay down/up, max-loss, EOD). These fire
 *      a severity-aware tone, a toast (sticky for "error"), AND append to the
 *      persistent in-session notification list shown by <NotificationCenter/>.
 *      ── UI_SAY_IT_20261225 ── (TD-356) After a reload the list holds today's
 *      alerts again: the feed sends them as `earlier`, so they neither pop up
 *      nor sound a second time, and what was read stays read (alertRules.js).
 *
 * FRONTEND-DETECTED SYSTEM ALERT (broker disconnect):
 *   Broker connectivity is detected HERE (not the backend) by watching the
 *   `health` prop that App.jsx already polls every 5s. This means it fires even
 *   if the backend itself is unreachable. It is EDGE-TRIGGERED: one alert when
 *   connected flips true→false, one recovery alert when it flips back — never a
 *   repeat every poll. A synthetic ALERT is injected into the same list/toast/
 *   audio path so it looks identical to backend alerts.
 *
 * AUDIO (autoplay-policy + webview-suspend fix — PER-TONE SHORT-LIVED CONTEXT):
 *   Long-lived AudioContexts in a desktop webview are unreliable: WKWebView
 *   (macOS) and WebView2 (Windows) both SUSPEND the context after a period of
 *   audio inactivity or on window blur, and resume() is async — a tone created
 *   synchronously on a still-suspended context is silently dropped. Worse, a
 *   continuous keep-alive oscillator stream can drive some webview builds into
 *   a "running but wedged" state where state==="running" yet no audio is
 *   produced (this is the failure we hit: toasts fine, audio fully silent).
 *
 *   FIX (Option 1 — fresh context per tone):
 *     Each tone is played on its OWN short-lived AudioContext that is created,
 *     resumed, used, and then closed. A context that lives for ~half a second
 *     and is then torn down can neither idle-suspend nor wedge — there is no
 *     long-lived graph to go stale. No keep-alive heartbeat is needed or used.
 *
 *     Autoplay policy still requires a prior user gesture before a context may
 *     produce sound, so we keep a one-time first-gesture "unlock" that proves
 *     audio is permitted this session (installUnlock). The per-tone contexts
 *     created after that gesture start in "running" on both webviews.
 *
 *   This is plain Web Audio API — identical behaviour on macOS and Windows,
 *   no per-OS branches.
 *
 * Mount once, inside ToastProvider, and pass health:
 *   <ToastProvider>
 *     <NotificationProvider health={health}>
 *       ... app ...
 *     </NotificationProvider>
 *   </ToastProvider>
 *
 * Consumers:
 *   useAppSettings()    → settings + saveSettings (Settings page)
 *   useNotifications()  → { items, unreadCount, markAllRead, markRead, clearAll, loaded, cleared, note }
 */

import { createContext, useContext, useEffect, useRef, useState, useCallback } from "react";
import { useToast } from "../components/ToastNotifications";
import { getApiBase } from "../api/base";
import { applyTheme, normalizeTheme, currentTheme } from "../theme";   // ── THEME_PHASE1_20260831 ── ── THEME_THALAPATHY_20260906 ── currentTheme
import { STRATEGY_DISPLAY, stratName as maskedStratName } from "../strategies/displayNames";   // ── UI_MASK ──
import { useEntitlements } from "../hooks/useEntitlements";   // ── UI_MASK ──
import { REFUSED_EVENT } from "../utils/controlRefused";   // ── LOCAL_API_GUARD_20261224 ──
import { START, addAlerts, keepToday, mergeSeen, nextStep, readSeen, seenOf } from "./alertRules";   // ── UI_SAY_IT_20261225 ── (TD-356)

const POLL_MS = 3000;
const SETTINGS_POLL_MS = 30000;
const MAX_NOTIFICATIONS = 100;

/* ── UI_SAY_IT_20261225 ── (TD-356) what was read or cleared, kept in this browser over a reload */
const SEEN_KEY = "scalp.alerts.seen";
const loadSeen = (start) => { try { return readSeen(localStorage.getItem(SEEN_KEY), start); } catch { return readSeen(null, start); } };
const saveSeen = (seen) => { try { localStorage.setItem(SEEN_KEY, JSON.stringify(mergeSeen(seen, loadSeen(seen.start)))); } catch { /* then a reload shows them as new again */ } };

/* ── App Settings context (shared with Settings page) ─────────── */
const AppSettingsContext = createContext(null);

export function useAppSettings() {
  const ctx = useContext(AppSettingsContext);
  if (!ctx) {
    return {
      settings: {
        notify_audio: true,
        notify_toast: true,
        show_account_balance: true,
        audio_rules: {},
      },
      loading: true,
      saveSettings: async () => {},
      refresh: async () => {},
    };
  }
  return ctx;
}

/* ── Notification center context (bell + list) ────────────────── */
const NotificationsContext = createContext(null);

export function useNotifications() {
  const ctx = useContext(NotificationsContext);
  if (!ctx) {
    return {
      items: [],
      unreadCount: 0,
      markAllRead: () => {},
      markRead: () => {},
      clearAll: () => {},
      loaded: false, cleared: false, note: "",   // ── UI_SAY_IT_20261225 ──
    };
  }
  return ctx;
}

/* ── Audio engine — PER-TONE SHORT-LIVED CONTEXT ──────────────────
   See the header block for the full rationale. Invariants:
     - A one-time first-gesture unlock proves audio is permitted (autoplay).
     - Every tone gets a FRESH AudioContext that is created, played, and closed
       — nothing long-lived to idle-suspend or wedge.
     - No keep-alive heartbeat (it was the cause of the "running but silent"
       wedge). focus handler is kept only to flag re-permission cheaply. */
const AudioAlerts = {
  unlocked: false,
  _unlockInstalled: false,

  // First-gesture unlock: create a throwaway context from a real user gesture,
  // resume + prime it, then close it. This satisfies the autoplay policy for
  // the session so later per-tone contexts start "running". Idempotent.
  unlock() {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      const c = new Ctx();
      const finish = () => {
        try {
          const buf = c.createBuffer(1, 1, 22050);
          const src = c.createBufferSource();
          src.buffer = buf;
          src.connect(c.destination);
          src.start(0);
        } catch { /* priming best-effort */ }
        this.unlocked = true;
        // Close shortly after; we only needed the gesture-blessed resume.
        setTimeout(() => { try { c.close(); } catch {} }, 300);
      };
      if (c.state === "suspended") {
        c.resume().then(finish).catch(() => { try { c.close(); } catch {} });
      } else {
        finish();
      }
    } catch { /* never throw from audio */ }
  },

  // Register one-shot first-gesture listeners. They self-detach once unlocked.
  installUnlock() {
    if (this._unlockInstalled || typeof window === "undefined") return;
    this._unlockInstalled = true;

    const gestureHandler = () => {
      this.unlock();
      if (this.unlocked) {
        for (const evt of ["pointerdown", "keydown", "touchstart", "click"]) {
          window.removeEventListener(evt, gestureHandler, true);
        }
      }
    };
    for (const evt of ["pointerdown", "keydown", "touchstart", "click"]) {
      window.addEventListener(evt, gestureHandler, true);
    }
  },

  // Play a sequence of tones, each as [frequency, duration, type?, delayMs?].
  // ALL tones in one call share ONE fresh context that is closed after the
  // last tone finishes — so a multi-beep alert is still one short-lived ctx.
  _playSequence(tones) {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      const c = new Ctx();

      const schedule = () => {
        let maxEnd = 0;
        for (const [freq, dur, type = "sine", delayMs = 0] of tones) {
          const start = c.currentTime + delayMs / 1000;
          try {
            const osc = c.createOscillator();
            const gain = c.createGain();
            osc.connect(gain); gain.connect(c.destination);
            osc.frequency.value = freq; osc.type = type;
            gain.gain.setValueAtTime(0.3, start);
            gain.gain.exponentialRampToValueAtTime(0.01, start + dur);
            osc.start(start);
            osc.stop(start + dur);
          } catch { /* skip this tone */ }
          maxEnd = Math.max(maxEnd, delayMs / 1000 + dur);
        }
        // Close the context a beat after the last tone ends.
        setTimeout(() => { try { c.close(); } catch {} }, (maxEnd + 0.15) * 1000);
      };

      if (c.state === "suspended") {
        // No prior gesture, or webview suspended a brand-new ctx: resume first.
        c.resume().then(schedule).catch(() => { try { c.close(); } catch {} });
      } else {
        schedule();
      }
    } catch { /* never throw from audio */ }
  },

  positionEntered() { this._playSequence([[800, 0.15, "sine", 0], [1000, 0.15, "sine", 150]]); },
  stopLossHit()     { this._playSequence([[400, 0.2, "sine", 0], [350, 0.2, "sine", 200], [300, 0.3, "sine", 400]]); },
  takeProfitHit()   { this._playSequence([[600, 0.1, "sine", 0], [800, 0.1, "sine", 100], [1000, 0.15, "sine", 200]]); },

  // ── THEME_THALAPATHY_20260906 ── target-hit dispatcher + synthesised whistle. Whistle fires only
  // when the Thalapathy theme is active; every other theme keeps the stock TP tone.
  // Same discipline as _playSequence: one fresh AudioContext, closed after use.
  targetHit() {
    if (currentTheme() === "thalapathy") this._playWhistle();
    else this.takeProfitHit();
  },
  // Two rising sweeps ("wheet-wheet"), sine carrier with a light vibrato, quick
  // attack, exponential decay. No audio file — nothing to bundle or license.
  _playWhistle() {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      const c = new Ctx();
      const schedule = () => {
        const sweeps = [[0.00, 1750, 2650, 0.24], [0.32, 1750, 2750, 0.30]];
        let end = 0;
        for (const [at, f0, f1, dur] of sweeps) {
          const t = c.currentTime + at;
          try {
            const osc = c.createOscillator();
            const vib = c.createOscillator();
            const vibGain = c.createGain();
            const gain = c.createGain();
            osc.type = "sine";
            osc.frequency.setValueAtTime(f0, t);
            osc.frequency.exponentialRampToValueAtTime(f1, t + dur * 0.7);
            osc.frequency.exponentialRampToValueAtTime(f1 * 0.92, t + dur);
            vib.type = "sine"; vib.frequency.value = 28; vibGain.gain.value = 40;
            vib.connect(vibGain); vibGain.connect(osc.frequency);
            gain.gain.setValueAtTime(0.0001, t);
            gain.gain.exponentialRampToValueAtTime(0.28, t + 0.02);
            gain.gain.setValueAtTime(0.28, t + dur * 0.6);
            gain.gain.exponentialRampToValueAtTime(0.0001, t + dur);
            osc.connect(gain); gain.connect(c.destination);
            osc.start(t); vib.start(t);
            osc.stop(t + dur + 0.02); vib.stop(t + dur + 0.02);
          } catch { /* skip this sweep */ }
          end = Math.max(end, at + dur);
        }
        setTimeout(() => { try { c.close(); } catch {} }, (end + 0.15) * 1000);
      };
      if (c.state === "suspended") {
        c.resume().then(schedule).catch(() => { try { c.close(); } catch {} });
      } else {
        schedule();
      }
    } catch { /* never throw from audio */ }
  },
  positionClosed()  { this._playSequence([[520, 0.12, "sine", 0], [440, 0.16, "sine", 120]]); },
  alertError()      { this._playSequence([[300, 0.18, "square", 0], [300, 0.18, "square", 230], [260, 0.28, "square", 480]]); },
  alertWarning()    { this._playSequence([[500, 0.14, "triangle", 0], [560, 0.18, "triangle", 160]]); },
  alertInfo()       { this._playSequence([[660, 0.16, "sine", 0]]); },
};

/* ── Helpers ──────────────────────────────────────────────────── */
function fmtPnL(v) {
  if (v == null || isNaN(v)) return "";
  const r = Math.round(v);
  return ` ${r >= 0 ? "+" : "−"}₹${Math.abs(r).toLocaleString("en-IN")}`;
}

// ── UI_MASK ── toasts/notifications must not leak real names to non-admin.
// This module-scope flag is set by the provider from useEntitlements below;
// notifications only fire after the app (and license) is up, so the tiny
// pre-load window is acceptable (fail-open, Phase 3 convention).
let __uiMaskAdmin = true;
export function setNotificationUiAdmin(v) { __uiMaskAdmin = !!v; }
function stratLabel(id) { return maskedStratName(id, __uiMaskAdmin) || "Strategy"; }   // ── UI_SAY_IT_20261225 ── (TD-356) was "TMA_V2 · Entry" for an admin
function modeTag(mode) { return (mode || "live").toLowerCase() === "live" ? "LIVE" : "PAPER"; }

/* ── UI_SAY_IT_20261225 ── (TD-356) one entry of the bell's list, from the feed. Its title, sentence, button and an admin's
   raw second line are made in the app by the licence (backend/app/event_bus/alert_words.py), not here. */
const alertItem = (evt, start) => ({
  id: `${start}-${evt.id}`, start, ids: [evt.id],
  ts: evt.ts ? evt.ts * 1000 : Date.now(),
  severity: (evt.severity || "warning").toLowerCase(),
  kind: evt.kind || "",
  title: evt.title || "Alert", message: evt.text ?? evt.message ?? "", raw: evt.raw || "", action: evt.action || null,
  mode: evt.mode ? modeTag(evt.mode) : "",
  read: false,
});
/* a standard licence gets a strategy's code name instead of its id */
export const strategyOf = (name) => Object.keys(STRATEGY_DISPLAY).find((id) => STRATEGY_DISPLAY[id].code === name);
const pageAlert = (n, kind, severity, title, message, action) => ({
  id: `sys${n}`, start: null, ids: [], ts: Date.now(), severity, kind, title, message, action, mode: "", read: false,
});

/* ── Provider ─────────────────────────────────────────────────── */
export function NotificationProvider({ children, health }) {
  // ── UI_MASK ── keep the module-scope masking flag in sync with the license
  const { loaded: __entLoaded, isAdminUi: __isAdminUi } = useEntitlements();
  useEffect(() => { setNotificationUiAdmin(!__entLoaded || __isAdminUi); },
    [__entLoaded, __isAdminUi]);
  const toast = useToast();

  const [settings, setSettings] = useState({
    notify_audio: true,
    notify_toast: true,
    show_account_balance: true,
    audio_rules: {},
    theme: "dark",   // ── THEME_PHASE1_20260831 ──
  });
  const [loading, setLoading] = useState(true);
  // ── AUDIT_FIXES_20261224 ── (DEF-256) true once read; false = the settings above are the built-in defaults, so the page must not save them
  const [loadedOnce, setLoadedOnce] = useState(false);
  const [items, setItems] = useState([]);

  const settingsRef = useRef(settings);
  useEffect(() => { settingsRef.current = settings; }, [settings]);

  // ── UI_SAY_IT_20261225 ── (TD-356) the feed's cursor, which run of the app it belongs to, and the list as it stands now
  const feedRef = useRef(START);
  const listRef = useRef([]);
  const clearedRef = useRef(0);
  const [feed, setFeed] = useState({ loaded: false, cleared: false, note: "", started: 0 });

  // Local id seed for synthetic (frontend-generated) alerts so their keys never
  // collide with backend event ids.
  const synthSeqRef = useRef(0);

  /* ── Install the audio unlock once, on mount ──
     Registers one-shot first-gesture listeners so audio is blessed by a real
     user interaction (autoplay policy). Per-tone contexts created afterwards
     start "running". Toasts/bell work regardless (pure DOM). */
  useEffect(() => {
    AudioAlerts.installUnlock();
  }, []);

  /* ── Notification center mutators ── */
  // ── UI_SAY_IT_20261225 ── (TD-356) every change goes through here, so what was read is kept with it
  const putList = useCallback((next) => {
    listRef.current = next;
    setItems(next);
    const { start } = feedRef.current;
    if (start) saveSeen(seenOf(next, start, clearedRef.current));
  }, []);
  const markAllRead = useCallback(() => {
    putList(listRef.current.map((n) => (n.read ? n : { ...n, read: true })));
  }, [putList]);
  const markRead = useCallback((id) => {
    putList(listRef.current.map((n) => (n.id === id ? { ...n, read: true } : n)));
  }, [putList]);
  const clearAll = useCallback(() => {
    const { start } = feedRef.current;
    clearedRef.current = Math.max(clearedRef.current, ...listRef.current.filter((n) => n.start === start).flatMap((n) => n.ids));
    setFeed((f) => ({ ...f, cleared: true }));
    putList([]);
  }, [putList]);

  /* ── Shared alert renderer (used by feed + synthetic) ── */
  const fireAlert = useCallback((n) => {
    // n: one entry of the list, see alertItem / alertRules.js
    const s = settingsRef.current;
    // ── UI_SAY_IT_20261225 ── (TD-356) one that is already in the list, or says what another said seconds ago, does not pop up again
    const here = (list) => list.some((x) => x.id === n.id);
    const known = here(listRef.current);
    const next = addAlerts(listRef.current, [n], MAX_NOTIFICATIONS);
    putList(next);
    if (known || !here(next)) return;
    const { severity, title, message: body } = n;

    if (s.notify_audio) {
      if (severity === "error") AudioAlerts.alertError();
      else if (severity === "warning") AudioAlerts.alertWarning();
      else AudioAlerts.alertInfo();
    }
    if (s.notify_toast) {
      const opts = { duration: severity === "error" ? 0 : 8000, inBell: true };   // ── UI_SAY_IT_20261225 ── inBell
      if (severity === "error") toast.error(title, body, opts);
      else if (severity === "warning") toast.warning(title, body, opts);
      else toast.info(title, body, opts);
    }
  }, [toast, putList]);

  // ── LOCAL_API_GUARD_20261224 ── (DEF-252) a change the app refused from this device: say so, whatever the pop-up setting
  // is (it answers a tap). Once per 5 s, so a page that saves several things at once shows one.
  const refusedAt = useRef(0);
  useEffect(() => {
    const onRefused = (e) => {
      if (Date.now() - refusedAt.current < 5000) return;
      refusedAt.current = Date.now();
      toast.error("Nothing was changed", e.detail, { duration: 12000 });
    };
    window.addEventListener(REFUSED_EVENT, onRefused);
    return () => window.removeEventListener(REFUSED_EVENT, onRefused);
  }, [toast]);

  /* ── Load + persist app settings ── */
  const refresh = useCallback(async () => {
    try {
      const res = await fetch(`${getApiBase()}/api/app/settings`);
      if (res.ok) {
        const data = await res.json();
        if (data && typeof data === "object") {
          setSettings({
            ...data,
            notify_audio: data.notify_audio !== false,
            notify_toast: data.notify_toast !== false,
            show_account_balance: data.show_account_balance !== false,
            audio_rules: (data.audio_rules && typeof data.audio_rules === "object") ? data.audio_rules : {},
            theme: normalizeTheme(data.theme),   // ── THEME_PHASE1_20260831 ──
          });
          // Backend is the source of truth (D4): re-apply on every load so a
          // theme changed on another machine sharing the settings file wins.
          applyTheme(data.theme);   // ── THEME_PHASE1_20260831 ── idempotent
          setLoadedOnce(true);   // ── AUDIT_FIXES_20261224 ──
        }
      }
    } catch { /* keep current */ }
    finally { setLoading(false); }
  }, []);

  const saveSettings = useCallback(async (next) => {
    setSettings(next);
    if (next && next.theme) applyTheme(next.theme);   // ── THEME_PHASE1_20260831 ──
    // A settings save is a user gesture — a good moment to (re)unlock audio so
    // toggling sound on in Settings takes effect immediately this session.
    AudioAlerts.unlock();
    try {
      await fetch(`${getApiBase()}/api/app/settings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(next),
      });
    } catch { /* best-effort */ }
  }, []);

  useEffect(() => {
    refresh();
    const t = setInterval(refresh, SETTINGS_POLL_MS);
    return () => clearInterval(t);
  }, [refresh]);

  /* ── Fire a single feed event ── */
  const fireEvent = useCallback((evt, start) => {
    const s = settingsRef.current;
    const type = (evt.event_type || "").toUpperCase();
    const label = evt.name || stratLabel(evt.strategy_id);   // ── UI_SAY_IT_20261225 ── name: a standard licence gets the code name, never the id
    const sym = evt.symbol || "";
    const tag = modeTag(evt.mode);

    if (type === "ALERT") {
      fireAlert(alertItem(evt, start));
      return;
    }

    // ── TRADE events (unchanged behaviour) ──
    const modeKey = (evt.mode || "live").toLowerCase() === "live" ? "LIVE" : "PAPER";
    const rule = s.audio_rules?.[evt.strategy_id || strategyOf(evt.name)];
    const perRuleAllows = rule ? rule[modeKey] !== false : true;
    if (s.notify_audio && perRuleAllows) {
      if (type === "ENTER") AudioAlerts.positionEntered();
      else if (type === "TP") AudioAlerts.targetHit();   // ── THEME_THALAPATHY_20260906 ── whistle in Thalapathy, stock tone elsewhere
      else if (type === "SL") AudioAlerts.stopLossHit();
      else {
        if (evt.pnl == null || isNaN(evt.pnl)) AudioAlerts.positionClosed();
        else if (evt.pnl >= 0 && evt.name) AudioAlerts.targetHit();   // ── UI_SAY_IT_20261225 ── "closed" is all a standard licence is told: a win keeps the theme's own sound
        else if (evt.pnl >= 0) AudioAlerts.takeProfitHit();
        else AudioAlerts.stopLossHit();
      }
    }
    if (s.notify_toast) {
      if (type === "ENTER") {
        toast.info(`${label} · Entry`, `${sym}${evt.entry_price != null ? ` @ ₹${evt.entry_price}` : ""} · ${tag}`, { duration: 4000 });
      } else if (type === "TP") {
        toast.success(`${label} · Target Hit`, `${sym}${fmtPnL(evt.pnl)} · ${tag}`, { duration: 6000, icon: "🎯" });
      } else if (type === "SL") {
        toast.error(`${label} · Stop Loss`, `${sym}${fmtPnL(evt.pnl)} · ${tag}`, { duration: 6000 });
      } else {
        const win = (evt.pnl ?? 0) >= 0;
        const fn = win ? toast.success : toast.warning;
        fn(`${label} · Closed`, `${sym}${fmtPnL(evt.pnl)} · ${tag}`, { duration: 5000 });
      }
    }
  }, [toast, fireAlert]);

  /* ── Poll the event feed ── */
  useEffect(() => {
    let alive = true;
    // ── UI_SAY_IT_20261225 ── (TD-356) today's earlier alerts: into the bell only
    const takeQuiet = ({ state: { start }, quiet, rebuild }) => {
      if (!rebuild && !quiet.length) return;
      const { read } = loadSeen(start);
      const earlier = quiet.filter((e) => e.id > clearedRef.current).map((e) => ({ ...alertItem(e, start), read: read.includes(e.id) }));
      const kept = rebuild ? listRef.current.filter((n) => !n.ids.length) : listRef.current;   // the page's own ones stay
      putList(addAlerts(kept, earlier, MAX_NOTIFICATIONS));
    };
    async function poll() {
      let asked = false;   // at once: never twice in a row
      while (alive) {
        let again = false;
        try {
          const res = await fetch(`${getApiBase()}/api/app/events?after=${feedRef.current.cursor}`);
          if (res.ok) {
            const data = await res.json();
            const step = nextStep(feedRef.current, data);
            if (step.state.start !== feedRef.current.start) clearedRef.current = loadSeen(step.state.start).cleared;
            feedRef.current = step.state;
            again = step.again;
            if (data?.level) setNotificationUiAdmin(data.level === "admin");   // the feed knows the licence before the page does
            if (!again) {
              takeQuiet(step);
              for (const evt of step.pop) { try { fireEvent(evt, step.state.start); } catch { /* the others still come */ } }
              // ── TRADES_RETRY_20261223 ── the Trades page reloads its list on a trade event
              if (step.pop.some((e) => (e.event_type || "").toUpperCase() !== "ALERT")) window.dispatchEvent(new Event("scalp:trade"));
              const today = keepToday(listRef.current, Date.now());
              if (today.length !== listRef.current.length) putList(today);
              setFeed((f) => {
                const now = { loaded: true, cleared: f.cleared || clearedRef.current > 0, note: data.note || "", started: (data.started_at || 0) * 1000 };
                return Object.keys(now).every((k) => f[k] === now[k]) ? f : now;
              });
            }
          }
        } catch { /* network hiccup — retry next tick */ }
        if (again && !asked) { asked = true; continue; }
        asked = false;
        await new Promise((r) => setTimeout(r, POLL_MS));
      }
    }
    poll();
    return () => { alive = false; };
  }, [fireEvent, putList]);

  /* ── FRONTEND broker-connectivity watch (edge-triggered) ──────
     Watches the health prop App.jsx already polls. Fires ONE alert on the
     true→false transition and ONE recovery alert on false→true. Never repeats
     while the state is unchanged, so the per-poll churn never floods the bell.

     We only start watching after the FIRST definitive reading, so a cold start
     (health defaults to disconnected before the first poll resolves) doesn't
     fire a spurious "disconnected" alert. */
  const brokerPrevRef = useRef(undefined);   // undefined = no reading yet
  useEffect(() => {
    if (!health) return;
    // Only treat as a real reading once the backend is up; if the backend is
    // down we can't trust the broker flag, and the (separate) backend-down
    // surface — BackendBootGuard — handles that case.
    const backendUp = health.backendUp === true;
    const connected = health.zerodhaConnected === true;

    if (!backendUp) {
      // Don't churn broker state while backend is down/unknown.
      return;
    }

    const prev = brokerPrevRef.current;

    if (prev === undefined) {
      // First definitive reading — seed without alerting.
      brokerPrevRef.current = connected;
      return;
    }

    if (prev === true && connected === false) {
      synthSeqRef.current -= 1;   // negative ids => synthetic, never collide with feed
      // ── UI_SAY_IT_20261225 ── (TD-356) the same words as the app's own alert about it (alert_words.py): the later of the two folds into the first
      fireAlert(pageAlert(synthSeqRef.current, "signed_out", "error", "Zerodha signed out", "Live orders cannot be placed or closed until you log in.", { do: "login", label: "Log in to Zerodha" }));
    } else if (prev === false && connected === true) {
      synthSeqRef.current -= 1;
      fireAlert(pageAlert(synthSeqRef.current, "signed_in", "info", "Zerodha connected again", "Live orders can be placed again."));
    }

    brokerPrevRef.current = connected;
  }, [health, fireAlert]);

  const unreadCount = items.reduce((n, it) => (it.read ? n : n + 1), 0);

  const settingsValue = { settings, loading, saveSettings, refresh, loadFailed: !loading && !loadedOnce };   // ── AUDIT_FIXES_20261224 ── loadFailed
  // ── UI_SAY_IT_20261225 ── (TD-356) loaded: the first answer is there; note: since when the list is complete (nothing to say while older alerts stand in it)
  const notificationsValue = { items, unreadCount, markAllRead, markRead, clearAll, loaded: feed.loaded, cleared: feed.cleared,
    note: items.some((n) => n.ts < feed.started) ? "" : feed.note };

  return (
    <AppSettingsContext.Provider value={settingsValue}>
      <NotificationsContext.Provider value={notificationsValue}>
        {children}
      </NotificationsContext.Provider>
    </AppSettingsContext.Provider>
  );
}