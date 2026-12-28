/**
 * StatusBar
 * Path: src/components/StatusBar.jsx
 *
 * VS Code-style bottom strip, fixed to viewport bottom.
 * Receives `health` from App.jsx (polled every 5s — no duplicate fetch).
 * Self-manages: clock, market countdown, market open/close state.
 *
 * ADDED (redesign): a Today's P&L breakdown (Realised · Unrealised · Total)
 * read from MarketDataContext, so P&L is visible from ANY route. Everything
 * else below is unchanged from the original StatusBar.
 */

import { useEffect, useRef, useState } from "react";
import { useMarketData } from "../context/MarketDataContext";
import { useEntitlements } from "../hooks/useEntitlements";
import { useTradingSwitch } from "../hooks/useTradingSwitch";     // ── UI_SAY_IT_20261225 ── (TD-356)
import { useFit } from "../hooks/useFit";                         // ── UI_FIT_20261225 ── (TD-357)
import { brokerWord, tradingWord } from "./kit/appState";         // ── UI_SAY_IT_20261225 ──
import { ModeTag } from "./kit/ui";                              // ── UI_CHECK_20261228 ──
import { atBroker, useComputer } from "../hooks/useComputer";     // ── UI_CHECK_20261228 ──
import { fmtMoney } from "./kit/format";                          // ── UI_SAY_IT_20261225 ──
import { alpha } from "../tokens";
import { getVersion } from "@tauri-apps/api/app";
import { getSystemVersion } from "../api";                  // VPS_VERSION_LABEL_20261208
import { resolveAppVersion } from "../utils/appVersion";    // VPS_VERSION_LABEL_20261208
// ── CAS_2026 ── single source of truth for session boundaries
import { MARKET_START_MIN, FNO_END_MIN, isHoliday, isMarketOpen } from "../marketSession";

// ── CAS_2026 ── These were hardcoded as { h: 15, m: 30 }. That object-literal
// shape is why the original close-time sweep missed this file: it matches
// neither "15:30" nor 15*60+30 nor 930. Confirmed live on 2026-08-03 — the
// footer read "closes in 3m" at 15:27 and "Market Closed" from 15:31 while
// NFO options were still trading to 15:40. Now derived from the one source
// of truth. Do not re-inline.
const MARKET_START_MINS = MARKET_START_MIN;
const MARKET_END_MINS   = FNO_END_MIN;
const MARKET_START = { h: Math.floor(MARKET_START_MINS / 60), m: MARKET_START_MINS % 60 };
const MARKET_END   = { h: Math.floor(MARKET_END_MINS / 60),   m: MARKET_END_MINS % 60 };

function getNowMins() {
  const n = new Date();
  return n.getHours() * 60 + n.getMinutes() + n.getSeconds() / 60;
}

function isWeekend() {
  const d = new Date().getDay();
  return d === 0 || d === 6;
}

function getMarketState() {
  if (isWeekend()) return "WEEKEND";
  if (isHoliday()) return "HOLIDAY";   // ── UI_SAY_IT_20261225 ──
  const now = getNowMins();
  if (now < MARKET_START_MINS) return "PRE";
  if (now >= MARKET_END_MINS)  return "CLOSED";
  return "OPEN";
}

function formatCountdown(totalSeconds) {
  const h = Math.floor(totalSeconds / 3600);
  const m = Math.floor((totalSeconds % 3600) / 60);
  const s = Math.floor(totalSeconds % 60);
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

function getCountdownSeconds() {
  if (isWeekend() || isHoliday()) return null;
  const now = new Date();
  const nowSecs = now.getHours() * 3600 + now.getMinutes() * 60 + now.getSeconds();
  const startSecs = MARKET_START.h * 3600 + MARKET_START.m * 60;
  const endSecs   = MARKET_END.h   * 3600 + MARKET_END.m   * 60;
  if (nowSecs < startSecs) return { to: "open",  secs: startSecs - nowSecs };
  if (nowSecs < endSecs)   return { to: "close", secs: endSecs   - nowSecs };
  return null;
}

function formatTime(date) {
  return date.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
}

/* ─────────────────────────────────────────────
   Colours
───────────────────────────────────────────── */

// ── THEME_PHASE2A_20260831 ── theme-aware. Was a fixed dark palette, so the bar stayed
// dark under the light theme. Names kept; values now follow <html data-theme>.
const BG      = "var(--c-bg-secondary)";
const SUCCESS = "var(--c-success)";
const WARNING = "var(--c-warning)";
const DANGER  = "var(--c-danger)";
const PRIMARY = "var(--c-primary)";
const MUTED   = "var(--c-text-muted)";
const TEXT    = "var(--c-text-tertiary)";
const BORDER  = "var(--c-border-dark)";
const MONO    = "'JetBrains Mono','Fira Code','Courier New',monospace";
const TONE    = { good: SUCCESS, warn: WARNING, bad: DANGER, idle: MUTED };   // ── UI_SAY_IT_20261225 ──

/* ─────────────────────────────────────────────
   Segment — a single status item in the bar
───────────────────────────────────────────── */

function Seg({ dot, color, label, value, dimmed, border }) {
  return (
    <div style={{
      display:      "flex",
      alignItems:   "center",
      gap:          5,
      padding:      "0 12px",
      borderRight:  border !== false ? `1px solid ${BORDER}` : "none",
      height:       "100%",
      opacity:      dimmed ? 0.45 : 1,
      transition:   "opacity 0.3s ease",
      userSelect:   "none",
      whiteSpace:   "nowrap",   // ── UI_FIT_20261225 ── words broke over two lines below 1250 px
    }}>
      {dot && (
        <span style={{
          width:        5,
          height:       5,
          borderRadius: "50%",
          background:   color || MUTED,
          boxShadow:    color ? `0 0 6px ${alpha(color, 50)}` : "none",
          flexShrink:   0,
        }} />
      )}
      {label && (
        <span style={{ fontSize: 10, color: MUTED, textTransform: "uppercase", letterSpacing: "0.4px", fontWeight: 500 }}>
          {label}
        </span>
      )}
      {value && (
        <span style={{ fontSize: 11, color: color || TEXT, fontWeight: 600, letterSpacing: "0.2px" }}>
          {value}
        </span>
      )}
    </div>
  );
}

function Divider() {
  return <div style={{ width: 1, height: 14, background: BORDER, flexShrink: 0 }} />;
}

/* ── P&L segment — label + signed value in mono ── */
function PnLSeg({ label, value, strong }) {
  const color = value > 0 ? SUCCESS : value < 0 ? DANGER : TEXT;   // ── UI_SAY_IT_20261225 ── null = not known: a dash
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 5, padding: "0 12px", height: "100%", userSelect: "none", whiteSpace: "nowrap" }}>
      <span style={{ fontSize: 10, color: MUTED, textTransform: "uppercase", letterSpacing: "0.4px", fontWeight: 500 }}>
        {label}
      </span>
      <span style={{ fontSize: strong ? 12 : 11, color, fontWeight: strong ? 800 : 600, fontFamily: MONO, fontVariantNumeric: "tabular-nums" }}>
        {fmtMoney(value)}
      </span>
    </div>
  );
}

/* ─────────────────────────────────────────────
   StatusBar
───────────────────────────────────────────── */

export default function StatusBar({ health = {} }) {
  const [now, setNow]           = useState(new Date());
  const [countdown, setCountdown] = useState(getCountdownSeconds);
  const [marketState, setMarketState] = useState(getMarketState);

  // Today's P&L from app-level context (visible on every route)
  const { positions } = useMarketData();
  const totals = positions?.known ? positions.totals : { realised: null, unrealised: null, total: null };   // ── UI_SAY_IT_20261225 ──

  // License expiry (from /system/license via the shared entitlements hook)
  const { license } = useEntitlements();
  const computer = useComputer();   // ── UI_CHECK_20261228 ── (DEF-364)
  const expiresAt = license?.license_expires_at || null;
  const expDays = expiresAt
    ? Math.floor((new Date(expiresAt + "T23:59:59") - Date.now()) / 86400000)   // ── UI_FIT_20261225 ── whole days left: 0 on its last day; was a day too many, and "0d" on the day after
    : null;
  const expColor =
    expDays == null ? MUTED : expDays < 0 ? DANGER : expDays <= 7 ? WARNING : MUTED;


  // App version: the desktop shell's (tauri.conf.json); in a browser (VPS) the
  // backend's. ── VPS_VERSION_LABEL_20261208 ── (DEF-144: hidden on a VPS before)
  const [appVersion, setAppVersion] = useState(null);
  useEffect(() => {
    resolveAppVersion(getVersion, getSystemVersion).then(setAppVersion);
  }, []);

  useEffect(() => {
    const tick = () => {
      setNow(new Date());
      setCountdown(getCountdownSeconds());
      setMarketState(getMarketState());
    };
    const t = setInterval(tick, 1000);
    window.addEventListener("resize", tick);   // ── UI_FIT_20261225 ──
    return () => { clearInterval(t); window.removeEventListener("resize", tick); };
  }, []);

  // ── UI_SAY_IT_20261225 ── (TD-356) three questions, one word each: is trading on, is the broker signed in, is the market open.
  // Were: "Connected", "Engine On / Idle" (both constants in the backend) and "Standby", whatever the Trading switch said.
  const { on: tradingOn } = useTradingSwitch();
  const parts = !health.loaded ? [{ word: "Starting …", tone: "idle" }]
    : !health.backendUp ? [{ word: "No connection", tone: "bad" }]
    : [tradingWord(health, tradingOn),
       brokerWord("Zerodha", health.zerodhaConfigured, health.zerodhaConnected, isMarketOpen()),
       ...(health.angelConfigured ? [brokerWord("Angel", true, health.angelConnected, isMarketOpen())] : [])];   // ACC2_D9: only when Account 2 is set up

  // Market state
  const mktColor = marketState === "OPEN" ? SUCCESS : MUTED;
  const mktLabel = marketState === "OPEN" ? "Market open" : marketState === "HOLIDAY" ? "Market holiday" : "Market closed";

  // Countdown urgency
  const countdownColor = !countdown
    ? MUTED
    : countdown.to === "close" && countdown.secs < 900
    ? countdown.secs < 300 ? DANGER : WARNING
    : countdown.to === "close"
    ? SUCCESS
    : PRIMARY;

  // ── UI_FIT_20261225 ── (TD-357) one line in every window. What goes when it is too narrow, in this order: 1 "IST" · 2 "at Zerodha", LIVE stays
  // (── UI_CHECK2_20261228 ── DEF-374: with two brokers it pushed the version out at 1100 px; there it now leaves only beside a computer's name) · 3 the app version (it is also under Settings) · 4 the time to
  // the close · 5 the clock · 6 a broker that is signed in · 7 Closed and Open, today's total stays.
  // The licence shows only when it ends within two weeks.
  const licence = expDays != null && expDays <= 14 ? (expDays < 0 ? "ended" : expDays === 0 ? "ends today" : `ends in ${expDays} day${expDays === 1 ? "" : "s"}`) : null;
  const bar = useRef(null);
  const step = useFit(bar, 0, 7, [window.innerWidth, ...parts.map((p) => p.word), licence, appVersion, computer, atBroker(health), mktLabel].join("|"));

  return (
    <div data-testid="status-bar" ref={bar} style={{
      position:    "fixed",
      bottom:      0,
      left:        0,
      right:       0,
      height:      28,
      background:  BG,
      borderTop:   `1px solid ${BORDER}`,
      display:     "flex",
      alignItems:  "center",
      zIndex:      9000,
      fontFamily:  "var(--c-font-ui)",   // ── THEME_KOLAM_P2_20260906 ──
      overflow:    "hidden",
    }}>

      {/* Left group — ── UI_SAY_IT_20261225 ── trading, then the brokers */}
      {parts.filter((p, i) => i === 0 || step < 6 || p.tone !== "good").map((p) => <Seg key={p.word} dot color={TONE[p.tone]} value={p.word} />)}

      {/* ── UI_CHECK_20261228 ── (DEF-364) which computer this is: two of them open side by side looked the same. "IST", the version, the countdown and the broker leave before it is cut */}
      {computer && <span data-testid="computer-name" title={computer} style={{ padding: "0 12px", maxWidth: 200, minWidth: step < 6 ? 0 : Math.min(76, 26 + computer.length * 7), flexShrink: step < 6 ? 0 : 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
        fontSize: 11, fontWeight: 600, color: TEXT, borderRight: `1px solid ${BORDER}` }}>{computer}</span>}

      {/* App version — desktop shell's, or the backend's in a browser (VPS) */}
      {appVersion && step < 3 && (   /* ── UI_FIT_20261225 ── */
        <div data-testid="bar-version" style={{
          display:      "flex",
          alignItems:   "center",
          padding:      "0 12px",
          borderRight:  `1px solid ${BORDER}`,
          height:       "100%",
          userSelect:   "none",
        }}>
          <span style={{
            fontSize:       10,
            color:          MUTED,
            fontFamily:     MONO,
            fontWeight:     500,
            letterSpacing:  "0.3px",
            fontVariantNumeric: "tabular-nums",
          }}>
            v{appVersion}
          </span>
        </div>
      )}

      {/* License expiry — amber within 7 days, red past due   ── UI_FIT_20261225 ── only in its last two weeks */}
      {licence && <Seg label="license" value={licence} color={expColor} />}

      {/* Spacer */}
      <div style={{ flex: 1 }} />

      {/* Centre — market state */}
      <Seg dot color={mktColor} value={mktLabel} border={false} />

      {/* Countdown */}
      {countdown && step < 4 && (
        <Seg
          label={countdown.to === "close" ? "closes in" : "opens in"}
          value={formatCountdown(countdown.secs)}
          color={countdownColor}
        />
      )}

      <Divider />

      {/* Today's P&L — visible from every route   ── UI_CHECK_20261228 ── (DEF-359) the broker account's own figures: they need not be the Dashboard's, which are the app's trades */}
      <span data-testid="bar-whose" style={{ display: "flex", alignItems: "center", gap: 6, paddingLeft: 12, fontSize: 11, color: MUTED, whiteSpace: "nowrap" }}>
        <ModeTag mode="LIVE" style={{ lineHeight: "15px", padding: "0 5px" }} />{step < 2 && atBroker(health)}
      </span>
      {step < 7 && <PnLSeg label="Closed" value={totals.realised} />}   {/* ── UI_FIT_20261225 ── the Dashboard's words; were Realised, Unrealised, Total */}
      {step < 7 && <PnLSeg label="Open"   value={totals.unrealised} />}
      <PnLSeg label="Today"  value={totals.total} strong />

      {step < 5 && <Divider />}

      {/* Right — IST clock */}
      {step < 5 && <div style={{
        whiteSpace: "nowrap",
        padding:   "0 14px",
        fontSize:  11,
        color:     TEXT,
        fontWeight: 500,
        fontVariantNumeric: "tabular-nums",
        letterSpacing: "0.3px",
      }}>
        {formatTime(now)}{step < 1 && " IST"}
      </div>}

    </div>
  );
}