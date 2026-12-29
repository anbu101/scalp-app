//frontend/src/api.js
// =====================================================
// API BASE RESOLUTION (SAFE & LAZY)
// SINGLE SOURCE OF TRUTH
// =====================================================

function resolveApiBase() {
  console.log("[API] === resolveApiBase called ===");
  console.log("[API] window.__SCALP_API_BASE__:", window.__SCALP_API_BASE__);
  console.log("[API] window.__TAURI__:", !!window.__TAURI__);

  // Desktop (Tauri injects this AFTER page load)
  if (
    typeof window !== "undefined" &&
    typeof window.__SCALP_API_BASE__ === "string"
  ) {
    console.log("[API] ✅ Using injected base:", window.__SCALP_API_BASE__);
    return window.__SCALP_API_BASE__;
  }

  // Tauri fallback
  if (typeof window !== "undefined" && window.__TAURI__) {
    console.log("[API] ✅ Tauri detected, using 47321");
    return "http://127.0.0.1:47321";
  }

  // Browser dev fallback - USE CURRENT HOSTNAME!
    if (typeof window !== "undefined") {
      const hostname = window.location.hostname;
      const base = `http://${hostname}:47321`;
      console.log("[API] ⚠️ Browser fallback:", base);
      return base;
    }

  console.error("[API] ❌ No valid API base resolved");
  return null;
}

// =====================================================
// CORE API HELPER
// =====================================================

async function api(path, options = {}) {
  const API_BASE = resolveApiBase();
  const url = `${API_BASE}${path}`;

  console.log("[API] →", options.method || "GET", url);

  if (!API_BASE) {
    throw new Error("API_BASE unresolved");
  }

  const res = await fetch(url, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
  });

  console.log("[API] ←", res.status, path);

  if (!res.ok) {
    const txt = await res.text();
    console.error("[API] ❌ Error:", txt);
    throw new Error(txt || `API error ${res.status}`);
  }

  const json = await res.json();
  console.log("[API] ✓ Response:", json);
  return json;
}

// ── ANGEL_SLOW_20261229 ── (TD-412, DEF-397) a read that is asked again every few seconds is given up after GIVE_UP_MS: a window
// has six connections to the app, and reads that hang took all six, so the Dashboard stayed on "loading".
export const GIVE_UP_MS = 8000;
export const poll = async (path) => {
  const stop = new AbortController(), t = setTimeout(() => stop.abort(), GIVE_UP_MS);
  try { return await api(path, { signal: stop.signal }); } finally { clearTimeout(t); }
};

// =====================================================
// SYSTEM STATUS
// =====================================================

export const getStatus = async () => {
  const s = await poll("/status");   // ── ANGEL_SLOW_20261229 ──
  return {
    backend: s.backend,
    engine:  s.engine,
    market:  s.market,
    mode:    s.mode,
    version: s.version,
    trading_day: s.trading_day,   // ── UI_SAY_IT_20261225 ── false on an NSE holiday and at the weekend
  };
};

// =====================================================
// ZERODHA — SINGLE SOURCE OF TRUTH
// =====================================================

// 🔒 Authoritative backend status
export const getZerodhaStatus = () =>
  poll("/zerodha/status");   // ── ANGEL_SLOW_20261229 ──

// 🔐 Login URL
export const getZerodhaLoginUrl = () =>
  api("/zerodha/login-url");

// 🔑 Save credentials
export const saveZerodhaCredentials = (api_key, api_secret) =>
  api("/zerodha/configure", {
    method: "POST",
    body: JSON.stringify({ api_key, api_secret }),
  });

// ▶ Enable / Disable trading
export const enableZerodhaTrading = () =>
  api("/zerodha/enable-trading", { method: "POST" });

export const disableZerodhaTrading = () =>
  api("/zerodha/disable-trading", { method: "POST" });

// 💰 Account balance (Zerodha funds). Degrades gracefully if no session.
export const getAccountBalance = async () => {
  try {
    return await poll("/zerodha/funds");   // ── ANGEL_SLOW_20261229 ──
  } catch {
    return { net: null, connected: false };
  }
};
// =====================================================
// STRATEGY CONFIG
//
// Both functions now accept strategyId as first argument.
// Callers: getStrategyConfig("SCALP_V1"), getStrategyConfig("BB_V1"), etc.
//
// MIGRATION NOTE for existing callers:
//   Old: getStrategyConfig()          → update to getStrategyConfig("SCALP_V1")
//   Old: saveStrategyConfig(config)   → update to saveStrategyConfig("SCALP_V1", config)
// =====================================================

export const getStrategyConfig = async (strategyId) => {
  const res = await api(`/api/config?strategy_id=${strategyId}`);
  return res?.config;
};

// ── AUDIT_FIXES_20261224 ── (DEF-256) for a page that can SAVE these settings: throws unless they are the
// stored ones (or the defaults of a strategy never saved). `unreadable` = the stored file is there but damaged.
export const loadStrategySettings = async (strategyId) => {
  const res = await api(`/api/config?strategy_id=${strategyId}`);
  if (res?.unreadable || !res?.config || typeof res.config !== "object") {
    throw Object.assign(new Error("Settings could not be loaded"), { unreadable: !!res?.unreadable });
  }
  return res.config;
};

// ── ORB_V1 BEGIN ── panel state + square-off. Same api() helper as every
// other route; catch gives the offline fallback the dashboard needs while
// the backend boots (40–45 s).
export const getORBV1State = async () => {
  try {
    return await api("/api/orb_v1/state");
  } catch {
    return { ok: false, running: false, strategy: "ORB_V1", mode: "OFF",
             position: null, levels: null, day: {}, frozen: false };
  }
};
export const orbV1SquareOff = () =>
  api("/api/orb_v1/square_off", { method: "POST" });
// ── ORB_V1 END ──
// ── EMC_V1_LIVE_20261011 BEGIN ── panel state + square-off.
export const getEMCV1State = async () => {
  try {
    return await api("/api/emc_v1/state");
  } catch {
    return { ok: false, running: false, strategy: "EMC_V1", mode: "OFF", position: null, setup: null, day: {}, frozen: false };
  }
};
export const emcV1SquareOff = () =>
  api("/api/emc_v1/square_off", { method: "POST" });
// ── EMC_V1_LIVE_20261011 END ──

export const saveStrategyConfig = (strategyId, config) =>
  api("/api/save_config", {
    method: "POST",
    body: JSON.stringify({
      strategy_id: strategyId,
      config,
    }),
  });

// =====================================================
// TRADING / LOGS
// =====================================================

export const getActiveTrade = async () => {
  try {
    return await api("/trade/active");
  } catch {
    return null;
  }
};

export const getLogs = async () => {
  try {
    return await api("/logs");
  } catch {
    return [];
  }
};

// =====================================================
// SELECTION / POSITIONS
// =====================================================

export const getCurrentSelection = async (strategyId = "SCALP_V1") => {
  try {
    return await api(`/selection/current?strategy_id=${strategyId}`);
  } catch {
    return null;
  }
};

// getTradeState fetches all strategies in one call (backend returns everything).
// Pass strategyId to get back only that strategy's slots, with the
// "STRATEGY_ID:" prefix stripped so callers get clean slot keys.
//
// Raw backend key:  "SCALP_V1:CE_1"  →  returned key: "CE_1"
// Raw backend key:  "BB_V1:slot_1"   →  returned key: "slot_1"
//
// NOTE: /trade/state reflects the LIVE trade registry only. It does NOT see
// paper trades. SCALP_V1's panel uses getScalpV1State() below instead, which
// is paper-aware. BB still uses this (its panel reads the live registry).
export const getTradeState = async (strategyId) => {
  const all = await api("/trade/state");
  const prefix = `${strategyId}:`;
  const filtered = {};
  Object.entries(all).forEach(([key, value]) => {
    if (key.startsWith(prefix)) {
      filtered[key.slice(prefix.length)] = value;
    }
  });
  return filtered;
};

// getScalpV1State — paper-aware SCALP_V1 slot/trade state for its panel.
//
// Hits the dedicated /api/scalp_v1/state endpoint (live-first, paper-fallback)
// instead of the shared /trade/state, which is blind to paper trades. Returns
// the same prefix-stripped shape getTradeState produces, so ScalpPanel's
// existing symbol-keyed lookup works unchanged.
//
//   Raw backend key:  "SCALP_V1:CE_1"               → returned key: "CE_1"
//   Raw backend key:  "SCALP_V1:NIFTY2660923450CE"  → returned key: "NIFTY2660923450CE"
//
// (The panel matches trades to cards by the `symbol` field inside each entry,
//  so the stripped key string itself is not significant.)
export const getScalpV1State = async () => {
  const all = await api("/api/scalp_v1/state");
  const prefix = "SCALP_V1:";
  const filtered = {};
  Object.entries(all).forEach(([key, value]) => {
    if (key.startsWith(prefix)) {
      filtered[key.slice(prefix.length)] = value;
    }
  });
  return filtered;
};

export const getTodayTrades = () =>
  api("/trades/today");

export const getTodayPositions = () =>
  poll("/positions/today");   // ── ANGEL_SLOW_20261229 ──

export const getLastSignals = () =>
  api("/signals/last");

// =====================================================
// TRADE SIDE MODE
// =====================================================

export const getTradeSideMode = () =>
  api(`/api/trade_side_mode?strategy_id=SCALP_V1`);

export const setTradeSideMode = (mode) =>
  api("/api/trade_side_mode", {
    method: "POST",
    body: JSON.stringify({
      strategy_id: "SCALP_V1",
      mode,
    }),
  });

// =====================================================
// LICENSE
// =====================================================

export const getLicenseStatus = () =>
  api("/system/license");

// ── SETUP_SCREEN_20261215 ── (TD-232) the first-run Setup screen (pages/Setup.jsx; backend app/api/setup_routes.py)
export const getSetupStatus = () => api("/api/setup/status");
export const setupKiteApp = () => api("/api/setup/kite_app", { method: "POST", body: JSON.stringify({ done: true }) });
export const setupKiteKeys = (api_key, api_secret) =>
  api("/api/setup/kite_keys", { method: "POST", body: JSON.stringify({ api_key, api_secret }) });
export const setupKitePaste = (url) => api("/api/setup/kite_paste", { method: "POST", body: JSON.stringify({ url }) });
export const setupTelegram = (bot_token) => api("/api/setup/telegram", { method: "POST", body: JSON.stringify({ bot_token }) });
export const setupTelegramSkip = () => api("/api/setup/telegram_skip", { method: "POST", body: "{}" });
export const getSetupStrategies = () => api("/api/setup/strategies");
export const setupStrategy = (strategy_id, mode, lots, confirm_live) =>
  api("/api/setup/strategy", { method: "POST", body: JSON.stringify({ strategy_id, mode, lots, confirm_live }) });
export const setupComplete = () => api("/api/setup/complete", { method: "POST", body: "{}" });

export const getGlobalConfig = () =>
  api("/api/global_config");

export const setGlobalTradeSwitch = (trade_on) =>
  api("/api/global_config", {
    method: "POST",
    body: JSON.stringify({ trade_on }),
  });

export const activateLicense = (key) =>
  api("/system/license/activate", {
    method: "POST",
    body: JSON.stringify({ key }),
  });

// ═══════════════════════════════════════════════════════════
// TELEGRAM API HELPERS
//
// FIX: these three now use the local api() helper (single source of truth for
// base-URL resolution) instead of a separate `getApiBase` import. The previous
// `import { getApiBase } from "./api/base"` + direct fetch bypassed the Tauri
// __SCALP_API_BASE__ injection, so Telegram config silently failed on the
// packaged desktop app while working in browser dev. Now identical resolution
// to every other call.
//
// Multi-channel config shape (sent/received verbatim — api() passes through):
//   { bot_token, channels: [ { id,name,chat_id,enabled,strategy_filter[],
//     mode_filter, notifications{4}, schedule{enabled,start,end} }, ... ] }
// ═══════════════════════════════════════════════════════════

/**
 * Get saved Telegram configuration (normalized multi-channel shape).
 */
export const getTelegramConfig = () =>
  api("/api/telegram/config");

/**
 * Save Telegram configuration (multi-channel).
 */
export const saveTelegramConfig = (config) =>
  api("/api/telegram/config", {
    method: "POST",
    body: JSON.stringify(config),
  });

/**
 * Test Telegram connection by sending a test message to a specific chat.
 */
export const testTelegramConnection = (botToken, chatId) =>
  api("/api/telegram/test", {
    method: "POST",
    body: JSON.stringify({ bot_token: botToken, chat_id: chatId }),
  });

// ── TG_CHAT_NAMES_20261111 ── names for the saved bot and for chat ids, and
// the chats this install has used or the bot has recently seen.
export const getTelegramBotInfo = () => api("/api/telegram/bot-info");
export const getTelegramChatInfo = (chatId, refresh = false) =>
  api(`/api/telegram/chat-info?chat_id=${encodeURIComponent(chatId)}${refresh ? "&refresh=true" : ""}`);
export const getTelegramKnownChats = () => api("/api/telegram/known-chats");

// getScalpV3State — SCALP_V3 panel state (selection + the single two-instrument
// open trade). V3 has no slot model; it returns the open trade with BOTH the
// signal contract (tracked) and the hedge contract (bought), plus the
// under-surveillance selection. See /api/scalp_v3/state.
export const getScalpV3State = async () => {
  try {
    return await api("/api/scalp_v3/state");
  } catch {
    return { mode: "PAPER", selection: { CE: [], PE: [] }, open_trade: null };
  }
};

export const getScalpV5State = async () => {
  try {
    return await api("/api/scalp_v5/state");
  } catch {
    return { mode: "PAPER", selection: { CE: [], PE: [] }, open_trade: null };
  }
};

// ── IC BEGIN (IC_SPLIT: shared V1/V2) ──
// IC: time-entry NIFTY weekly iron condor. TWO instances share one panel
// and one route family: sid ∈ {IC_V1 (legacy EOD), IC_V2 (NEXT_OPEN+ADJ)}.
// Group + legs state for the dashboard panel. See /api/ic/{sid}/state.
export const getICState = async (sid) => {
  try {
    return await api(`/api/ic/${sid}/state`);
  } catch {
    return { mode: "OFF", engine_up: false, group: null,
             entry_time: "09:18", exit_time: "15:28", latched_today: false };
  }
};

// Manual square-off (reason=MANUAL) — same close path as EOD; safe no-op
// when nothing is open. NO window.confirm (blocked in Tauri webview): the
// panel uses a two-tap arm/confirm button + inline status banner instead.
export const squareOffIC = (sid) =>
  api(`/api/ic/${sid}/square_off`, { method: "POST" });
// ── IC END ──

// ── TSG_V1 BEGIN ── 09:16 time-entry weekly strangle (Phase 1, LD9).
export const getTSGV1State = async () => {
  try {
    return await api("/api/tsg_v1/state");
  } catch {
    return { mode: "OFF", engine_up: false, day: null,
             entry_time: "09:16", exit_time: "15:26", lots: 1,
             expiry_lots: 0, mtm_sl: 35000, latched_today: false };
  }
};
export const squareOffTSGV1 = () =>
  api("/api/tsg_v1/square_off", { method: "POST" });
// ── TSG_V1 END ──
// ── TSG_V2_20261216 ── TSG_V2 "Tigris 2" (same shape + bank / adj blocks)
export const getTSGV2State = async () => {
  try {
    return await api("/api/tsg_v2/state");
  } catch {
    return { mode: "OFF", engine_up: false, day: null,
             entry_time: "09:16", exit_time: "15:29", lots: 10,
             expiry_lots: 0, mtm_sl: 35000, latched_today: false };
  }
};
export const squareOffTSGV2 = () =>
  api("/api/tsg_v2/square_off", { method: "POST" });

// ── KILL_SWITCH BEGIN ── per-strategy emergency stop. Eligibility is one
// call for ALL strategies (KillSwitch polls it); the POST returns the full
// report {ok, closed, remaining, mode_flipped, detail[]} — the backend only
// flips mode → PAPER after verifying flat.
export const getKillEligibility = async () => {
  try {
    return await api("/api/kill/eligibility");
  } catch {
    return {};
  }
};

export const killStrategy = (strategyId) =>
  api(`/api/kill/${strategyId}`, { method: "POST" });
// ── KILL_SWITCH END ──

// ── ACCOUNT_GUARD_20261224 ── (TD-338, TD-339) the Dashboard's Stop button and the account loss limit
// (backend app/api/account_guard_routes.py). A refused call throws; guardError() is its plain sentence.
const guardPost = (path, body = {}) => api(`/api/guard/${path}`, { method: "POST", body: JSON.stringify(body) });
export const getGuardStatus = () => poll("/api/guard/status");   // ── ANGEL_SLOW_20261229 ──
export const getGuardOpen = () => api("/api/guard/open");
export const stopNewTrades = () => guardPost("stop");
export const allowNewTrades = () => guardPost("allow");
export const closeEverything = () => guardPost("close_all", { confirm: true });
export const saveLossLimits = (limits) => guardPost("limits", limits);
export const guardError = (e) => {
  if (e?.controlRefused) return e.message;   // this device may only look: utils/controlRefused.js has already made it the sentence
  try {
    const d = JSON.parse(e.message).detail;
    if (typeof d === "string") return d;
  } catch { /* not the backend's answer: a network error */ }
  return "The app did not answer. Try again.";
};

export const getSystemVersion = () =>
  api("/system/version");

// ── VPS_UPDATER_20261208 ── update an app that runs on a Linux VPS (systemd)
export const getVpsUpdate = () => api("/api/vps/update");
export const installVpsUpdate = (version) =>
  api("/api/vps/update/install", {
    method: "POST",
    body: JSON.stringify({ confirm: "UPDATE", version: version || null }),
  });