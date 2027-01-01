/**
 * STRATEGY DISPLAY NAMES — UI_MASK
 *
 * Intended path: src/strategies/displayNames.js
 *
 * SINGLE SOURCE OF TRUTH for strategy naming at both ui levels. Every
 * component that renders a strategy name (host rail, settings rail,
 * analytics, connections, notifications) resolves it through stratName()
 * instead of a local META map, so admin sees real names and standard
 * (non-admin) licenses see CODENAMES only.
 *
 * Codename decode rule (admin eyes only — do not document in-app):
 *   The codename embeds the strategy id's letters, in order, starting
 *   with the same letter. For the three SCALP variants the FINAL letter
 *   encodes the version by alphabet position: a=1, c=3, e=5.
 *
 *     SCALP_V1  → Scala      (S-C…, ends 'a' = V1)
 *     SCALP_V3  → Scenic     (S-C…, ends 'c' = V3)
 *     SCALP_V5  → Scribe     (S-C…, ends 'e' = V5)
 *     IC_V1     → Indica     (I…C…, ends 'a' = V1, SCALP rule)
 *     IC_V2     → Icarus     (I-C…, the incumbent name stays with the
 *                             incumbent BEHAVIOUR — every "Icarus" trade
 *                             in history was V2 semantics)
 *     IC_V3     → Ionic      (I…C, ends 'c' = V3, SCALP rule)
 *     TSG_V1    → Tigris     (T…S, G in the tail)
 *     TSG_V2    → Tigris 2   (TSG_V1 + bank re-strike + CE adjustment buys)
 *     BB_V1     → Bobbin     (B-o-B…, ends short = V1)
 *     BB_V2     → Baobab     (B…B, the "other" B word = V2)
 *     HA_V1     → Harbor     (H-A…)
 *     TMA_V1    → Tomahawk   (T-o-M-A…)
 *
 * Fail direction: these helpers are pure formatting — the caller passes
 * its own isAdminUi. Panels follow the Phase 3 fail-OPEN convention
 * (curtain, not wall); the backend masking remains the actual wall.
 */

// ── UI_SAY_IT_20261225 ── (TD-356) `sub` is what every licence reads: the instrument, never the method. A line that
// tells the method goes into `adminSub`, which only the admin sees.
export const STRATEGY_DISPLAY = {
  SCALP_V1:  { real: "Scalp V1",      code: "Scala",    sub: "NIFTY options" },
  // Removed strategies — appear only in historical trade rows (same decode
  // rule: final letter b=V2, d=V4).
  SCALP_V2:  { real: "Scalp V2",      code: "Scarab",   sub: "NIFTY options" },
  SCALP_V4:  { real: "Scalp V4",      code: "Scaffold", sub: "NIFTY options" },
  SCALP_V3:  { real: "Scalp V3",      code: "Scenic",   sub: "NIFTY options" },
  SCALP_V5:  { real: "Scalp V5",      code: "Scribe",   sub: "NIFTY options" },
  IC_V1:     { real: "Iron Condor V1", code: "Indica",   sub: "NIFTY weekly" },
  IC_V2:     { real: "Iron Condor V2", code: "Icarus",   sub: "NIFTY weekly" },
  IC_V3:     { real: "Iron Condor V3", code: "Ionic",    sub: "NIFTY weekly" },
  IC_V4:     { real: "Iron Condor V4", code: "Icefield", sub: "NIFTY weekly" },   // ── IC4_ICEFIELD_20261211 ── Icarus + second condor + RSI hold   // ── IC3_BACKTEST_20261205 ── backtest only
  // ── EXS_REMOVE_20261208 ── EXS_V1 "Exodus" removed from the app (TD-169)
  TSG_V1:    { real: "Time Strangle", code: "Tigris",   sub: "NIFTY weekly" },
  TSG_V2:    { real: "Time Strangle V2", code: "Tigris 2", sub: "NIFTY weekly" },   // ── TSG_V2_20261216 ──
  BB_V1:     { real: "BB V1",         code: "Bobbin",   sub: "BANKNIFTY options" },
  BB_V2:     { real: "BB V2",         code: "Baobab",   sub: "BANKNIFTY options" },
  HA_V1:     { real: "Heikin Ashi",   code: "Harbor",   sub: "NIFTY options" },
  // ── PST_REMOVAL_20260909 ── PST_SELL (Pistol) / PST_HEDGE (Pastel) retired.
  TMA_V1:    { real: "TMA V1",        code: "Tomahawk", sub: "NIFTY weekly" },
  TMA_V2:    { real: "TMA V2",        code: "Timberwolf", sub: "NIFTY weekly" },
  VET_V1:    { real: "VET V1",        code: "Velvet",     sub: "NIFTY weekly", adminSub: "NIFTY 5m trend" },
  ORB_V1:    { real: "ORB V1",        code: "Outrider",   sub: "NIFTY options", adminSub: "15m ORB breakout" },   // ── ORB_V1 ──
  STFC_V1:   { real: "STFC V1",       code: "Sabre",      sub: "NIFTY options", adminSub: "SuperTrend flip-confirm" },   // ── STFC_OPT_20260913 ──
  EMC_V1:    { real: "EMC V1",        code: "Ember",      sub: "NIFTY and SENSEX options", adminSub: "NIFTY + Sensex expiry, against the crowd" },   // ── EMBER_F_20270101 ── Sensex on the day its weekly contract ends
  FIB_V1:    { real: "FIB V1",        code: "Firebird",   sub: "NIFTY options", adminSub: "Fibonacci breakout" },   // ── FIB_V1_20261224 ── backtest only
  BB_V3:     { real: "BB V3",         code: "Beacon",     sub: "BANKNIFTY options", adminSub: "BankNifty Bollinger + RSI" },   // ── BB3_BACKTEST_20261226 ──
  SNX_V1:    { real: "SNX V1",        code: "Sphinx",     sub: "SENSEX options", adminSub: "Sensex weekend, evening, morning, break" },   // ── SNX_V1_20261228 ── the first one on Sensex
  // ── STRAT_PRUNE_20261216 ── GC_V1 "Glacier", FVG_V1 "Fissure", LVB_V1 "Tripwire" removed from the app
  BRK_V1:    { real: "BRK V1",        code: "Breaker",    sub: "NIFTY options", adminSub: "09:25 \u20B9180 breakout" },   // ── BRK_V1 ──
};

/**
 * Display name for a strategy id at the given ui level.
 * `adminFallback` lets callers keep their historical admin-facing label
 * (e.g. the host's META names) without duplicating the map.
 */
export function stratName(id, isAdminUi, adminFallback) {
  const d = STRATEGY_DISPLAY[id];
  if (!d) return adminFallback || id;
  return isAdminUi ? (adminFallback || d.real) : d.code;
}

// ── UI_CHECK_20261228 ── (DEF-361) one name beside every trade, figure and position: the code name. An admin also reads the
// strategy's own id ("Icefield IC V4"), so it is found again in Settings, which keeps the real names. `tagOf` is that id alone.
export const tagOf = (id, isAdminUi) => (isAdminUi && STRATEGY_DISPLAY[id] ? id.replace(/_/g, " ") : "");
export const tradeName = (id, isAdminUi) => [stratName(id, false), tagOf(id, isAdminUi)].filter(Boolean).join(" ");

/**
 * The small id tag rendered under rail cards ("IC_V1 · PAPER").
 * Non-admin never sees a raw strategy id — returns "" so callers can
 * render just the mode.
 */
export function stratIdTag(id, isAdminUi) {
  return isAdminUi ? id : "";
}

/**
 * Sub-header text. Admin keeps its (possibly mechanism-describing)
 * sub; non-admin gets only the instrument class.
 */
export function stratSub(id, isAdminUi, adminSub) {
  const d = STRATEGY_DISPLAY[id];
  if (isAdminUi) return adminSub || d?.adminSub || d?.sub || "";
  return d?.sub || "";
}

// ── UI_TRADES_20261225 ── (TD-359) one colour per strategy, the same on every page: for dots, left borders and light tag
// backgrounds only, never for a figure (green and red are money) and never for LIVE or PAPER. Any other id is grey.
export const STRATEGY_COLOR = {
  IC_V2: "#6366f1", IC_V4: "#0ea5e9", TSG_V1: "#d946ef", TSG_V2: "#a855f7", TMA_V2: "#c084fc", VET_V1: "#f651a8", ORB_V1: "#22b8cf",
  BRK_V1: "#8b9bb4", EMC_V1: "#b08158", TMA_V1: "#7c3aed", BB_V1: "#2563eb", BB_V2: "#60a5fa", SCALP_V1: "#3a73a6", SCALP_V3: "#e58acf",
  SCALP_V5: "#0e7490", IC_V1: "#7b5f9e", HA_V1: "#64748b", IC_V3: "#8f96e8", FIB_V1: "#b49da6", STFC_V1: "#ad47ac", BB_V3: "#9c8f3b" /* ── BB3_BACKTEST_20261226 ── */,
  SNX_V1: "#c4b087",   // ── SNX_V1_20261228 ── sand
};
export const stratColor = (id) => STRATEGY_COLOR[id] || "#94a3b8";
