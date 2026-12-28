/**
 * STRATEGY HOST  (redesigned)
 *
 * Intended path: src/components/StrategyHost.jsx
 *
 * PHASE 3 CHANGE: the strategy list is now filtered by license
 * entitlements (useEntitlements). A user licensed for ["SCALP_V1","BB_V2"]
 * sees exactly those two panels — no idle/empty panels for strategies
 * their backend never launches. ADMIN (["*"]) sees everything, identical
 * to pre-license behavior. Until the first license fetch resolves, the
 * host renders nothing (avoids a flash of panels that then disappear).
 * Everything else is verbatim from the previous version.
 *
 * PERSIST_FOCUS: the focused strategy is now remembered across page
 * navigation and app restarts via localStorage. Previously focusId lived
 * only in component state, so leaving Dashboard (which unmounts this host)
 * and returning reset the focus to the first strategy (SCALP_V1). Now the
 * last user-picked strategy is restored on mount.
 *
 * Layout model (replaces the old expand/collapse row):
 *   - ONE expanded panel (the focus) on the left.
 *   - ALL strategies remain visible in the right RAIL of slim cards
 *     (including the currently-focused one, which is shown highlighted).
 *   - Clicking a rail card SWAPS it into the focus slot (smooth transition).
 *   - LIVE strategies are surfaced first; the default focus is a live strategy
 *     if any are live, else the first active strategy.
 *   - Mobile: master/detail — a horizontal chip rail (matching the Settings
 *     page) picks ONE strategy, and only that panel is rendered. This avoids
 *     the long stacked scroll AND the scroll-jump caused by off-screen panels
 *     changing height on their live-data polls.
 *
 * Mode source: the host fetches each strategy's config (slow 15s poll) to learn
 * trade_execution_mode for ordering + rail badges. Panels still fetch their own
 * detail; this is only for ordering/labels.
 *
 * ── KILL_SWITCH ── mounted ONCE here, above the focused panel (both the
 * mobile and desktop render sites). Deliberately NOT added to any strategy
 * panel file: only one panel renders at a time in this master/detail
 * layout, so a single host-level mount covers every strategy — including
 * BB, whose files stay untouched. The bar self-hides unless the focused
 * strategy is actually killable (LIVE mode, or IC's live group riding
 * under a flipped config).
 *
 * ── UI_ONE_LOOK_20261225 ── (TD-360, findings 10 and 29) one panel for every strategy
 * (components/panel/PanelHost) with its own buttons to close a trade, so neither the KILL
 * bar nor the strategy's old panel is drawn. The old way stays for one more version:
 * Settings, "Strategy panel: Old", per device (components/panel/choice.js).
 */

import { useEffect, useRef, useState, useMemo, useCallback } from "react";
import { getStrategyById } from "../strategies/registry";
import { stratColor, stratName, stratIdTag } from "../strategies/displayNames";   // ── UI_MASK ──
import { getStrategyConfig } from "../api";
import { useIsMobile } from "../hooks/useIsMobile";
import { useEntitlements } from "../hooks/useEntitlements";
import { useStrategyVisibility } from "../hooks/useStrategyVisibility";   // ── OFF_HIDDEN_20261117 ── (TD-009)
import { colors, spacing, alpha } from "../tokens";   // ── UI_SAY_IT_20261225 ── (TD-356, DEF-283) alpha(): two hex digits after a theme variable are no colour, the browser drops them
import ScalpV3Panel from "../strategies/scalp_v3/ScalpV3Panel.jsx";
import ScalpV5Panel from "../strategies/scalpv5/ScalpV5Panel.jsx";
import ICPanel      from "../strategies/ic/ICPanel.jsx";      // ── IC_SPLIT ── one panel, both instances
import TSGV1Panel   from "../strategies/tsg_v1/TSGV1Panel.jsx";   // ── TSG_V1 ──
import TSGV2Panel   from "../strategies/tsg_v1/TSGV2Panel.jsx";   // ── TSG_V2_20261216 ──

import ScalpPanel   from "../strategies/scalp/ScalpPanel";
import BBPanel      from "../strategies/bb_v1/BBPanel";
import BBV2Panel    from "../strategies/bb_v2/BBV2Panel";
import HAPanel      from "../strategies/ha_v1/HAPanel";

// ── PST_REMOVAL_20260909 ── PSTPanel import removed (PST_SELL / PST_HEDGE retired).
import TMAPanel     from "../strategies/tma/TMAPanel.jsx";   // ── TMA_V1 ──
import TMA2Panel    from "../strategies/tma2/TMA2Panel.jsx";   // ── TMA_V2 ──
import VETPanel     from "../strategies/vet/VETPanel.jsx";     // ── VET_V1 ──
import ORBPanel     from "../strategies/orb/ORBPanel.jsx";     // ── ORB_V1 ──
import EMCPanel     from "../strategies/emc/EMCPanel.jsx";     // ── EMC_V1_LIVE_20261011 ──
import BRKPanel     from "../strategies/brk/BRKPanel.jsx";     // ── BRK_V1 ──
import KillSwitch   from "./KillSwitch.jsx";   // ── KILL_SWITCH ──
import PanelHost from "./panel/PanelHost";             // ── UI_ONE_LOOK_20261225 ──
import { panelChoice } from "./panel/choice";          // ── UI_ONE_LOOK_20261225 ──
import { hasModel } from "./panel/models";             // ── UI_ONE_LOOK_20261225 ──
import { modeOf } from "./panel/parts";                // ── UI_ONE_LOOK_20261225 ──
import { ModeTag } from "./kit/ui";                    // ── UI_ONE_LOOK_20261225 ──
import { LiveChartCard, MeterCard } from "./replay/ReplayHost";   // ── PHONE_METER_20261117 ── MeterCard   // ── TRADE_REPLAY_STREAM_20261017 ── ── TRADE_REPLAY_WATCH_20261021 ── inline live chart
import ClosedRecentFor, { SELF_RENDERING } from "./ClosedRecentFor.jsx";   // ── CLOSED_RECENT_FLEET_20260921 ── ── DASH_MODERN_20260925 ── SELF_RENDERING
// Fixed display order — MUST match the Settings page rail order so the two
// pages list strategies identically. (Was previously live-first sorted.)
const ACTIVE_STRATEGY_IDS = ["SCALP_V1", "SCALP_V3", "SCALP_V5", "IC_V1", "IC_V2", "IC_V4", "TSG_V1", "TSG_V2", "BB_V1", "BB_V2", "HA_V1", "TMA_V1", "TMA_V2", "VET_V1", "BRK_V1", "ORB_V1", "EMC_V1", "BB_V3", "SNX_V1"];   // ── SNX_V1_20261228 ── SNX_V1 appended   // ── BB3_PAPER_20261226 ── BB_V3 appended   // ── EMC_V1_LIVE_20261011 ── EMC_V1 appended
const MAX_PANELS = ACTIVE_STRATEGY_IDS.length;   // ── BRK_V1 hotfix 2026-09-02 ── DERIVED, never hardcoded again: a literal cap silently DROPPED the newest strategy twice (PST_HEDGE at cap 9, BRK_V1 at cap 14). The slice's input is built from this same list, so deriving makes a drop structurally impossible.

// PERSIST_FOCUS BEGIN — localStorage key for the last user-picked strategy.
const FOCUS_STORAGE_KEY = "scalp.strategyHost.focusId";
// PERSIST_FOCUS END


// ── UI_ONE_LOOK_20261225 ── (TD-360, finding 30) the admin names; the colours are those of displayNames.js, one per strategy on every page
export const META = Object.fromEntries(Object.entries({
  SCALP_V1: "Scalp V1", SCALP_V3: "Scalp V3", SCALP_V5: "Scalp V5", IC_V1: "Iron Condor V1",
  IC_V2: "Iron Condor V2", IC_V4: "Iron Condor V4", TSG_V1: "Time Strangle", TSG_V2: "Time Strangle V2",
  BB_V1: "BB V1", BB_V2: "BB V2", HA_V1: "Heikin Ashi", TMA_V1: "TMA V1",
  TMA_V2: "TMA V2", VET_V1: "VET V1", ORB_V1: "ORB V1", BRK_V1: "BRK V1",
  EMC_V1: "EMC V1", BB_V3: "BB V3",   // ── BB3_PAPER_20261226 ──
  SNX_V1: "SNX V1",   // ── SNX_V1_20261228 ──
}).map(([id, name]) => [id, { name, accent: stratColor(id) }]));

const C = {
  bg:        colors.bg?.primary    ?? "#0a0f1e",
  bgCard:    colors.bg?.secondary  ?? "#111827",
  bgSurf:    colors.bg?.tertiary   ?? "#1f2937",
  border:    colors.border?.light  ?? "#374151",
  borderDim: colors.border?.dark   ?? "#1f2937",
  text:      colors.text?.primary  ?? "#f9fafb",
  textSec:   colors.text?.secondary ?? "#d1d5db",
  textMuted: colors.text?.muted    ?? "#6b7280",
  green:     colors.success        ?? "#10b981",
  red:       colors.danger         ?? "#ef4444",
};

// ── HOST_PANEL_FIT_20260921 BEGIN ── desktop focus column sizing.
// The focus column is stretched to the RAIL's height (alignItems: stretch).
// Six panels root themselves at height:"100%" (Scalp V1/V3/V5, HA, BB V1/V2),
// so each claimed the WHOLE column and anything mounted under it — the
// closed-positions card — overflowed the host and drew over "Today's
// Performance". The column is now a flex column and the panel sits in a box:
//   * default — box is content-height. Inside an auto-height box a panel's
//     height:"100%" computes to auto, so Scalp/HA shrink to their slot cards
//     (the dead space under them is what gets trimmed) and the card follows.
//   * FILL_PANELS — BB's chart sizes itself from its container (ResizeObserver
//     on a flex:1 area), so it needs a DEFINITE height: it takes what is left
//     of the column after the card, never less than the floor. The inner box
//     is absolutely positioned because an absolute box's height is definite in
//     every engine (Tauri = WKWebView on macOS, WebView2 on Windows) — no
//     reliance on percentage-height resolution through nested flex items.
// No panel file is touched (BBPanel included). Mobile render site unchanged:
// its column is not stretched, so nothing overflowed there.
const FILL_PANELS = { BB_V1: 600, BB_V2: 600 };   // id -> minimum panel height (px)

function PanelBox({ id, children }) {
  const floor = FILL_PANELS[id];
  if (!floor) return <div style={{ flex: "0 0 auto", minWidth: 0 }}>{children}</div>;
  return (
    <div style={{ position: "relative", flex: "1 1 0", minHeight: floor, minWidth: 0 }}>
      <div style={{ position: "absolute", top: 0, right: 0, bottom: 0, left: 0 }}>{children}</div>
    </div>
  );
}
// ── HOST_PANEL_FIT_20260921 END ──

// ── DASH_MODERN_20260925 BEGIN ── the closed-recent card either as today
// (recent="open") or folded under a drawer (recent="collapsed", the Modern
// dashboard) so the screen shows TODAY by default. Panels that render their
// own closed table (IC/TMA/VET — ClosedRecentFor.SELF_RENDERING) get no drawer.
const RECENT_OPEN_KEY = "scalp.strategyHost.recentOpen";
function RecentSlot({ mode, strategyId }) {
  const [open, setOpen] = useState(() => { try { return localStorage.getItem(RECENT_OPEN_KEY) === "1"; } catch { return false; } });
  if (mode !== "collapsed") return <ClosedRecentFor strategyId={strategyId} />;
  if (!strategyId || SELF_RENDERING.has(strategyId)) return null;
  const toggle = () => setOpen((o) => { try { localStorage.setItem(RECENT_OPEN_KEY, o ? "0" : "1"); } catch {} return !o; });
  return (
    <div style={{ marginTop: spacing.md }}>
      <button type="button" onClick={toggle} aria-expanded={open}
        style={{ display: "inline-flex", alignItems: "center", gap: 8, font: "inherit", fontSize: 12, fontWeight: 600,
          color: C.textSec, background: "transparent", border: `1px solid ${C.borderDim}`, borderRadius: 6, padding: "5px 10px", cursor: "pointer" }}>
        <span style={{ display: "inline-block", transform: open ? "rotate(90deg)" : "none", transition: "transform .15s ease" }}>▸</span>
        Closed positions, today and recent
      </button>
      {open && <ClosedRecentFor strategyId={strategyId} />}
    </div>
  );
}
// ── DASH_MODERN_20260925 END ──

function renderPanel(strategyId, ltpMap) {
  const common = { key: strategyId, ltpMap, isPrimary: true, onBecomePrimary: () => {} };
  switch (strategyId) {
    case "SCALP_V1": return <ScalpPanel   {...common} />;
    case "SCALP_V3": return <ScalpV3Panel {...common} />;
    case "SCALP_V5": return <ScalpV5Panel {...common} />;
    case "IC_V1":    return <ICPanel      {...common} strategyId="IC_V1" />;
    case "IC_V2":    return <ICPanel      {...common} strategyId="IC_V2" />;
    case "IC_V4":    return <ICPanel      {...common} strategyId="IC_V4" />;   // ── IC4_ICEFIELD_20261211 ──
    case "TSG_V1":   return <TSGV1Panel   {...common} />;   // ── TSG_V1 ──
    case "TSG_V2":   return <TSGV2Panel   {...common} />;   // ── TSG_V2_20261216 ──
    case "BB_V1":    return <BBPanel      {...common} strategyId="BB_V1" />;
    case "BB_V2":    return <BBV2Panel    {...common} />;
    case "HA_V1":    return <HAPanel      {...common} />;
    case "TMA_V1":    return <TMAPanel     {...common} />;   // ── TMA_V1 ──
    case "TMA_V2":    return <TMA2Panel    {...common} />;   // ── TMA_V2 ──
    case "VET_V1":    return <VETPanel     {...common} />;   // ── VET_V1 ──
    case "ORB_V1":    return <ORBPanel     {...common} />;   // ── ORB_V1 ──
    case "EMC_V1":    return <EMCPanel     {...common} />;   // ── EMC_V1_LIVE_20261011 ──
    case "BRK_V1":    return <BRKPanel     {...common} />;   // ── BRK_V1 ──
    default:
      return (
        <div style={{ padding: 16, border: `1px dashed ${C.border}`, borderRadius: 8,
          color: C.textMuted, fontSize: 13, display: "flex", alignItems: "center", justifyContent: "center" }}>
          Unknown strategy: {strategyId}
        </div>
      );
  }
}

// ── UI_ONE_LOOK_20261225 ── (TD-360, finding 30) LIVE solid, PAPER outlined, OFF grey; nothing while the mode is not known. "Paper" stood here for a strategy that is off.
const RailMode = ({ mode }) => (mode === "OFF" ? <span data-mode="OFF" style={{ fontSize: 11, fontWeight: 700, letterSpacing: "0.06em", color: C.textMuted }}>OFF</span> : <ModeTag mode={mode} />);

function RailCard({ id, name, idTag, accent, mode, active, onClick }) {
  return (
    <button
      onClick={onClick}
      aria-current={active ? "true" : undefined}
      style={{
        width: "100%", textAlign: "left",
        cursor: active ? "default" : "pointer",
        // Every card carries its accent: a 4px full-opacity left bar plus a
        // faint accent-tinted surface. Active is simply a STRONGER tint + a
        // tinted outer border. This guarantees the colour code is always
        // visible on every card, focused or not.
        background: active ? `${alpha(accent, 15)}` : `${alpha(accent, 5)}`,
        borderTopWidth: 1, borderRightWidth: 1, borderBottomWidth: 1,
        borderTopStyle: "solid", borderRightStyle: "solid", borderBottomStyle: "solid",
        borderTopColor:    active ? `${alpha(accent, 40)}` : C.borderDim,
        borderRightColor:  active ? `${alpha(accent, 40)}` : C.borderDim,
        borderBottomColor: active ? `${alpha(accent, 40)}` : C.borderDim,
        borderLeftWidth: 4,
        borderLeftStyle: "solid",
        borderLeftColor: accent,
        borderRadius: 8,
        padding: "9px 11px",
        transition: "background 0.15s ease, border-color 0.15s ease, transform 0.12s ease",
      }}
      onMouseEnter={(e) => {
        if (active) return;
        e.currentTarget.style.background = `${alpha(accent, 10)}`;
        e.currentTarget.style.transform = "translateX(2px)";
      }}
      onMouseLeave={(e) => {
        if (active) return;
        e.currentTarget.style.background = `${alpha(accent, 5)}`;
        e.currentTarget.style.transform = "translateX(0)";
      }}
    >
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
        <span style={{ fontSize: 12, fontWeight: 700, color: active ? C.text : C.textSec, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
          {name}
        </span>
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: 7, minHeight: 19, fontSize: 11, color: C.textMuted, marginTop: 3 }}>   {/* ── UI_ONE_LOOK_20261225 ── */}
        {/* ── UI_MASK ── raw strategy id only for admin ui_level */}
        {idTag && <span>{idTag}</span>}<RailMode mode={mode} />
      </div>
    </button>
  );
}

/* Mobile master/detail chip — mirrors the Settings page horizontal rail so the
   two screens pick strategies identically. Accent left-bar + mode (── UI_ONE_LOOK_20261225 ── WAS: a green or blue dot). */
function RailChip({ id, name, accent, mode, active, onClick }) {
  return (
    <button
      onClick={onClick}
      aria-current={active ? "true" : undefined}
      style={{
        flexShrink: 0,
        display: "flex", alignItems: "center", gap: 6,
        padding: "8px 14px", borderRadius: 8,
        borderTopWidth: 1, borderRightWidth: 1, borderBottomWidth: 1,
        borderTopStyle: "solid", borderRightStyle: "solid", borderBottomStyle: "solid",
        borderTopColor:    active ? `${alpha(accent, 40)}` : C.border,
        borderRightColor:  active ? `${alpha(accent, 40)}` : C.border,
        borderBottomColor: active ? `${alpha(accent, 40)}` : C.border,
        borderLeftWidth: 3, borderLeftStyle: "solid", borderLeftColor: accent,
        background: active ? `${alpha(accent, 12)}` : C.bgSurf,
        color: active ? C.text : C.textMuted,
        fontSize: 12, fontWeight: 600, cursor: "pointer",
        whiteSpace: "nowrap",
      }}
    >
      {name}
      <RailMode mode={mode} />
    </button>
  );
}

// ── DASH_MODERN_20260925 ── focus/onFocus: controlled focus from the Modern
// dashboard's blotter; rail=false hides the 14-card sidebar; recent="collapsed"
// folds the closed-recent card. Defaults reproduce the legacy host exactly.
export default function StrategyHost({ ltpMap, focus = null, onFocus = null, rail = true, recent = "open", meter = true, rows = null }) {   // ── DASH_CALM_20261117 ── meter=false: the page shows meters itself   // ── UI_ONE_LOOK_20261225 ── rows: today's rows of /api/fleet/today, null while the page has none
  const isMobile = useIsMobile();
  const { loaded: licenseLoaded, allowsStrategy, isAdminUi } = useEntitlements();   // ── UI_MASK ──
  const [modes, setModes] = useState({});
  const [one] = useState(() => panelChoice() === "new");   // ── UI_ONE_LOOK_20261225 ── the one panel, or this device's choice of the old ones
  const { hidden: offHidden } = useStrategyVisibility();   // ── OFF_HIDDEN_20261117 ──

  // PERSIST_FOCUS BEGIN — initialise focus from localStorage so the last
  // strategy the user was viewing is restored after leaving and returning to
  // the Dashboard (which unmounts this host) or after an app restart.
  const [focusId, setFocusId] = useState(() => {
    try { return localStorage.getItem(FOCUS_STORAGE_KEY) || null; } catch { return null; }
  });
  const [userPicked, setUserPicked] = useState(() => {
    try { return !!localStorage.getItem(FOCUS_STORAGE_KEY); } catch { return false; }
  });
  // PERSIST_FOCUS END

  // PHASE 3: registry-resolved AND license-allowed. ADMIN (["*"]) passes
  // everything -> identical list to pre-license builds.
  const active = useMemo(
    () => ACTIVE_STRATEGY_IDS.filter((id) => {
      const found = getStrategyById(id);
      if (!found) console.warn(`[StrategyHost] Unknown strategy id "${id}" — skipping.`);
      return !!found && allowsStrategy(id) && !offHidden.has(id);   // ── OFF_HIDDEN_20261117 ── OFF + flat + no trade today
    }).slice(0, MAX_PANELS),
    [allowsStrategy, offHidden]
  );

  const loadModes = useCallback(async () => {
    // ── UI_ONE_LOOK_20261225 ── OFF is OFF (WAS: "PAPER"), PAPER_LIVE counts as LIVE (FLEET_MODES_20260923), and a failed read keeps the last answer (WAS: "PAPER")
    const got = await Promise.all(active.map((id) => getStrategyConfig(id).then((cfg) => [id, modeOf(cfg?.trade_execution_mode)], () => [id, null])));
    setModes((was) => Object.fromEntries(got.map(([id, mode]) => [id, mode ?? was[id] ?? null])));
  }, [active]);

  useEffect(() => {
    loadModes();
    const t = setInterval(loadModes, 15000);
    return () => clearInterval(t);
  }, [loadModes]);

  // Fixed Settings-page order; no live-first reordering. Just the active
  // (registry-resolved) ids in their declared sequence.
  const ordered = useMemo(() => active, [active]);

  useEffect(() => {
    if (ordered.length === 0) return;
    if (!userPicked) {
      setFocusId(ordered[0]);
    } else if (focusId && !ordered.includes(focusId)) {
      // PERSIST_FOCUS BEGIN — a persisted/picked id is no longer available
      // (e.g. license change). Fall back to the first strategy AND clear the
      // stale persisted value so we don't keep trying to restore it.
      setFocusId(ordered[0]);
      setUserPicked(false);
      try { localStorage.removeItem(FOCUS_STORAGE_KEY); } catch {}
      // PERSIST_FOCUS END
    }
  }, [ordered, userPicked, focusId]);

  // ── UI_SAY_IT_20261225 ── (TD-356) "Open …" in the bell: the same as a press on that strategy's card, on every Dashboard layout
  const pickRef = useRef(null);
  useEffect(() => {
    const open = (e) => { if (pickRef.current) { e.preventDefault(); pickRef.current(e.detail); } };
    window.addEventListener("scalp:open-strategy", open);
    return () => window.removeEventListener("scalp:open-strategy", open);
  }, []);

  // PHASE 3: wait for the first license read so panels don't flash in and
  // then vanish for non-admin users. (Resolves in well under a second.)
  if (!licenseLoaded) return null;

  if (active.length === 0) return null;

  const effectiveFocus = (focus && ordered.includes(focus)) ? focus   // ── DASH_MODERN_20260925 ── controlled
    : focusId && ordered.includes(focusId) ? focusId : ordered[0];
  // ── TRADE_REPLAY_LVB_20261030 ── a strategy picked in the blotter that has NO Dashboard
  // panel (LVB_V1 lives on its own Levels page) used to fall back silently to the previous
  // strategy's panel AND live chart (LVB showed EMC). Show its own live chart + closed
  // positions and say it has no panel here, instead of someone else's.
  const outsider = focus && !ordered.includes(focus) && !offHidden.has(focus) ? focus : null;   // ── OFF_HIDDEN_20261117 ── a hidden pick falls back, no note
  const outsiderNote = outsider ? (
    <div style={{ margin: `0 0 ${spacing.sm}px`, padding: "10px 14px", border: `1px solid ${C.border}`, borderRadius: 8,
                  fontSize: 12.5, color: C.textMuted }}>
      {stratName(outsider, isAdminUi)} has no panel on the Dashboard — manage it from its own page.
    </div>
  ) : null;

  // PERSIST_FOCUS BEGIN — write the user's pick through to localStorage so it
  // survives unmount (page navigation) and app restarts.
  const pick = (id) => {
    setUserPicked(true);
    setFocusId(id);
    try { localStorage.setItem(FOCUS_STORAGE_KEY, id); } catch {}
    if (onFocus) onFocus(id);   // ── DASH_MODERN_20260925 ──
  };
  pickRef.current = pick;   // ── UI_SAY_IT_20261225 ──
  // PERSIST_FOCUS END

  // ── UI_ONE_LOOK_20261225 ── Bobbin and Baobab keep their chart, under the same head and buttons
  const onePanel = (box) => (
    <PanelHost strategyId={effectiveFocus} accent={META[effectiveFocus]?.accent} ltpMap={ltpMap} mode={modes[effectiveFocus] ?? null} rows={rows} onClosed={loadModes}>
      {hasModel(effectiveFocus) ? null : box(renderPanel(effectiveFocus, ltpMap))}
    </PanelHost>
  );
  const oneHere = one || effectiveFocus === "BB_V3" || effectiveFocus === "SNX_V1";   // ── BB3_PAPER_20261226 ── ── SNX_V1_20261228 ── Beacon and Sphinx have no old panel: the one panel on every device

  if (isMobile) {
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: spacing.md }}>
        {/* Horizontal chip rail — master picker (matches Settings page). Only
            the focused strategy's panel is rendered below, so off-screen
            panels can't shift the scroll position when their live data polls. */}
        {rail && (   /* ── DASH_MODERN_MOBILE_20261007 ── rail off under the Modern dashboard on phones too */
        <div style={{
          display: "flex", gap: spacing.sm, overflowX: "auto",
          paddingBottom: spacing.xs,
        }}>
          {ordered.map((id) => (
            <RailChip
              key={id}
              id={id}
              name={stratName(id, isAdminUi, META[id]?.name)}
              accent={META[id]?.accent || C.border}
              mode={modes[id]}
              active={id === effectiveFocus}
              onClick={() => pick(id)}
            />
          ))}
        </div>
        )}

        <div
          key={outsider || effectiveFocus}
          style={{ width: "100%", animation: "hostFocusIn 0.32s cubic-bezier(0.22,1,0.36,1)" }}
        >
          {outsider ? (<>{meter && <MeterCard strategyId={outsider} />}{outsiderNote}<RecentSlot mode={recent} strategyId={outsider} /></>) : (<>   {/* ── TRADE_REPLAY_LVB_20261030 ── ── PHONE_METER_20261117 ── */}
          {!oneHere && <KillSwitch strategyId={effectiveFocus} />}
          {/* ── PHONE_METER_20261117 ── phones get the Entry/Exit meter alone (admin, Dashboard only; the Live chart stays desktop) */}
          {meter && <MeterCard strategyId={effectiveFocus} />}
          {oneHere ? onePanel((chart) => chart) : renderPanel(effectiveFocus, ltpMap)}   {/* ── UI_ONE_LOOK_20261225 ── */}
          <RecentSlot mode={recent} strategyId={effectiveFocus} />   {/* ── CLOSED_RECENT_FLEET_20260921 ── ── DASH_MODERN_20260925 ── */}
          </>)}
        </div>

        <style>{`
          @keyframes hostFocusIn {
            0%   { opacity: 0; transform: translateY(6px) scale(0.995); }
            100% { opacity: 1; transform: translateY(0) scale(1); }
          }
        `}</style>
      </div>
    );
  }

  return (
    <div style={{ display: "flex", gap: spacing.md, alignItems: "stretch", width: "100%" }}>
      {rail && ordered.length > 0 && (   /* ── DASH_MODERN_20260925 ── rail off under the Modern dashboard */
        <div style={{ flex: "0 0 184px", display: "flex", flexDirection: "column", gap: spacing.sm }}>
          <div style={{ fontSize: 9, color: C.textMuted, textTransform: "uppercase", letterSpacing: "1px", fontWeight: 700, padding: "0 2px 2px" }}>
            Strategies
          </div>
          {ordered.map((id) => (
            <div key={id} style={{ animation: "hostRailIn 0.3s ease" }}>
              <RailCard
                id={id}
                name={stratName(id, isAdminUi, META[id]?.name)}
                idTag={stratIdTag(id, isAdminUi)}
                accent={META[id]?.accent || C.border}
                mode={modes[id]}
                active={id === effectiveFocus}
                onClick={() => pick(id)}
              />
            </div>
          ))}
          <div style={{ fontSize: 9, color: C.textMuted, opacity: 0.6, textAlign: "center", padding: 4 }}>
            click to focus
          </div>
        </div>
      )}

      <div
        key={outsider || effectiveFocus}
        style={{ flex: 1, minWidth: 0, display: "flex", flexDirection: "column", animation: "hostFocusIn 0.32s cubic-bezier(0.22,1,0.36,1)" }}   /* ── HOST_PANEL_FIT_20260921 ── flex column */
      >
        {outsider ? (<>   {/* ── TRADE_REPLAY_LVB_20261030 ── its own live chart, not the previous strategy's */}
          {outsiderNote}
          <RecentSlot mode={recent} strategyId={outsider} />   {/* ── RECENT_ABOVE_CHART_20261118 ── */}
          <LiveChartCard strategyId={outsider} />
        </>) : (<>
        {oneHere ? onePanel((chart) => <PanelBox id={effectiveFocus}>{chart}</PanelBox>) : (<>   {/* ── UI_ONE_LOOK_20261225 ── */}
        <KillSwitch strategyId={effectiveFocus} />
        <PanelBox id={effectiveFocus}>{renderPanel(effectiveFocus, ltpMap)}</PanelBox>   {/* ── HOST_PANEL_FIT_20260921 ── */}
        </>)}
        {/* ── TRADE_REPLAY_WATCH_20261021 ── the focused strategy's live chart inline: its open position
            live, else spot + its indicators (watching for the next entry); "Full screen" opens the modal.
            Renders nothing for non-admin, on a phone, or outside a Dashboard ReplayHostProvider.
            ── CHART_BELOW_PANEL_20261117 ── below the strategy's panel (its legs), not above it */}
        {/* ── RECENT_ABOVE_CHART_20261118 ── Closed positions (today and recent) before the chart, as IC/TMA/VET already show it in their panel */}
        <RecentSlot mode={recent} strategyId={effectiveFocus} />   {/* ── CLOSED_RECENT_FLEET_20260921 ── ── DASH_MODERN_20260925 ── */}
        <LiveChartCard strategyId={effectiveFocus} />
        </>)}
      </div>

      <style>{`
        @keyframes hostFocusIn {
          0%   { opacity: 0; transform: translateY(6px) scale(0.995); }
          100% { opacity: 1; transform: translateY(0) scale(1); }
        }
        @keyframes hostRailIn {
          0%   { opacity: 0; transform: translateX(-8px); }
          100% { opacity: 1; transform: translateX(0); }
        }
      `}</style>
    </div>
  );
}