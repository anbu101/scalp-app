import { HashRouter, Routes, Route, Link, useLocation, useNavigate } from "react-router-dom";
import { useEffect, useState, useCallback, useLayoutEffect, useRef } from "react";   // ── NAV_CENTER_20261117 ── useLayoutEffect, useRef

import Dashboard    from "./pages/Dashboard";
import Settings     from "./pages/Settings";
import Connections from "./pages/Connections";
import Setup from "./pages/Setup";   // ── SETUP_SCREEN_20261215 ── (TD-232)
import SetupGate from "./components/SetupGate";   // ── SETUP_SCREEN_20261215 ──
import Analytics    from "./pages/Analytics";
import PaperTrades  from "./pages/PaperTrades";
import Backtest from "./pages/Backtest";
import CryptoLab from "./pages/CryptoLab";   // ── CRYPTO_LAB ──
import { FleetSoundsWatcher } from "./pages/FleetSounds";   // ── FLEET_SOUNDS_20261217 ── (TD-265) the Fleet Monitor's sounds, app-wide
import Fleet from "./pages/Fleet";   // ── FLEET_IN_APP_20261216 ── (TD-260) the Fleet Monitor dashboard, admin licences only


import { ToastProvider, ToastAnimations } from "./components/ToastNotifications";
import LicenseBanner    from "./components/LicenseBanner";
import UpdateBanner     from "./components/UpdateBanner";
import SupportBanner    from "./components/SupportBanner";   // ── SUPPORT_DOOR_20261214 ──
import LicenseGate      from "./components/LicenseGate";
import BackendBootGuard from "./components/BackendBootGuard";
import StatusBar        from "./components/StatusBar";
import NotificationCenter from "./components/NotificationCenter";
import { useIsMobile }  from "./hooks/useIsMobile";
import { useCarScreen, useCarPage } from "./hooks/useCarScreen";   // ── CAR_SCREEN_20261223 ──
import { useEntitlements } from "./hooks/useEntitlements";   // ── UI_MASK ──
import { usePageVisibility, CRYPTO_LAB_OPEN_TO_ALL } from "./hooks/usePageVisibility";   // ── PAGE_VISIBILITY_20261117 ──

import { MarketDataProvider, useMarketData } from "./context/MarketDataContext";
import { NotificationProvider } from "./context/NotificationProvider";
import { getStatus, getZerodhaStatus, getAccountBalance } from "./api";
import { getApiBase } from "./api/base"; // ACC2_D9
import { colors, alpha } from "./tokens";   // ── THEME_PHASE2A_20260831 ── alpha()
// ── CAS_2026 ── single source of truth for session boundaries
import { getMarketProgress, isMarketOpen } from "./marketSession";
import { useAppSettings } from "./context/NotificationProvider";




/* ─────────────────────────────────────────────
   Market hours helper  (09:15 – 15:40 IST)
   ── CAS_2026 ── boundaries now live in ONE place:
   src/marketSession.js. NFO closes 15:40 from
   2026-08-03; do not re-inline 930 here.
───────────────────────────────────────────── */

/* ─────────────────────────────────────────────
   ── ACC2_UI ── compact-nav support for small screens (13" MBA vs
   external monitor). COMPACT below 1560px: tighter paddings, shortcut
   badges hidden, P&L label dropped, balances in lakh short form with
   the exact figure preserved in the tooltip.
───────────────────────────────────────────── */
function useViewportWidth() {
  const [vw, setVw] = useState(() => window.innerWidth);
  useEffect(() => {
    const h = () => setVw(window.innerWidth);
    window.addEventListener("resize", h);
    return () => window.removeEventListener("resize", h);
  }, []);
  return vw;
}
const COMPACT_BP = 1560;
// 112753 -> "₹1.13L" in compact; full en-IN otherwise
function fmtINR(n, compact) {
  if (typeof n !== "number") return null;
  if (compact && Math.abs(n) >= 100000) {
    const l = n / 100000;
    return `₹${l.toFixed(Math.abs(l) >= 100 ? 0 : 2)}L`;
  }
  return `₹${Math.round(n).toLocaleString("en-IN")}`;
}

/* ─────────────────────────────────────────────
   Compact P&L pill — shown in nav, reads context
───────────────────────────────────────────── */
function NavPnLPill() {
  const { positions } = useMarketData();
  const vw = useViewportWidth();               // ── ACC2_UI ──
  const compact = vw < COMPACT_BP;             // ── ACC2_UI ──
  const total = positions?.totals?.total ?? 0;
  const up = total >= 0;
  const color = total === 0 ? colors.text.muted : up ? colors.success : colors.danger;
  const bg    = total === 0 ? "rgba(100,116,139,0.10)" : up ? "rgba(16,185,129,0.10)" : "rgba(239,68,68,0.10)";
  return (
    <div style={{
      display: "flex", alignItems: "center", gap: 7, padding: "5px 12px", borderRadius: 7,
      background: bg, border: `1px solid ${color}33`,
    }}>
      {!compact && ( /* ── ACC2_UI ── */
      <span style={{ fontSize: 9, color: colors.text.muted, textTransform: "uppercase", letterSpacing: "0.5px", fontWeight: 700 }}>
        Today P&L
      </span>
      )}
      {/* ── THEME_HEADER_FIX_20260831 ── reserved width (7ch fits "−₹12,345"); grows beyond
          that only for lakh-scale days. Right-aligned so the sign/₹ move,
          not the pill's edges. */}
      <span style={{ fontSize: 15, fontWeight: 800, fontFamily: "'JetBrains Mono','Fira Code',monospace", color,
        display: "inline-block", minWidth: "7ch", textAlign: "right", fontVariantNumeric: "tabular-nums" }}>
        {total >= 0 ? "+" : "−"}₹{Math.round(Math.abs(total)).toLocaleString("en-IN")}
      </span>
    </div>
  );
}

/* ─────────────────────────────────────────────
   Bottom Tab Bar — mobile only
───────────────────────────────────────────── */
function BottomTabBar({ health, car = false }) {   // ── CAR_SCREEN_20261223 ── car: one slim bar, icons + today's total
  const location = useLocation();
  const { positions } = useMarketData();
  const { isVisible } = usePageVisibility();   // ── FLEET_IN_APP_20261216 ── the Fleet tab: admin licences, once "Show Fleet" is on
  const dotColor = !health.backendUp ? colors.danger
    : !health.zerodhaConnected ? colors.warning
    : health.trading || health.engineRunning ? colors.success : colors.primary;
  const tabs = [
    { path: "/",             label: "Dashboard", icon: "📊" },
    { path: "/analytics",    label: "Analytics", icon: "📈" },
    { path: "/paper-trades", label: "Paper",     icon: "📋" },
    { path: "/settings",     label: "Settings",  icon: "⚙️" },
    { path: "/connections",  label: "Connect",   icon: "🔗" },
    ...(isVisible("/fleet") ? [{ path: "/fleet", label: "Fleet", icon: "🛰️" }] : []),   // ── FLEET_IN_APP_20261216 ── admin-only + App Settings → Pages
  ];
  if (car) {
    const total = positions?.totals?.total ?? 0;
    return (
      <nav data-testid="car-bar" style={{ position: "fixed", bottom: 0, left: 0, right: 0, zIndex: 200, display: "flex", height: 42,
        background: colors.bg.secondary, borderTop: `1px solid ${colors.border.light}` }}>
        {tabs.map((tab) => {
          const isActive = location.pathname === tab.path;
          return (
            <Link key={tab.path} to={tab.path} title={tab.label} aria-label={tab.label} style={{ flex: 1, minWidth: 0, display: "flex", alignItems: "center",
              justifyContent: "center", textDecoration: "none", fontSize: 20, lineHeight: 1, background: isActive ? `${dotColor}10` : "transparent",
              borderTop: `2px solid ${isActive ? dotColor : "transparent"}` }}>{tab.icon}</Link>
          );
        })}
        <span data-testid="car-total" title="Today's P&L" style={{ display: "flex", alignItems: "center", padding: "0 10px", borderLeft: `1px solid ${colors.border.dark}`,
          fontFamily: "monospace", fontWeight: 800, fontSize: 14, whiteSpace: "nowrap", color: total === 0 ? colors.text.muted : total > 0 ? colors.success : colors.danger }}>
          {total >= 0 ? "+" : "−"}₹{Math.round(Math.abs(total)).toLocaleString("en-IN")}
        </span>
      </nav>
    );
  }
  return (
    <nav style={{ position: "fixed", bottom: 0, left: 0, right: 0, zIndex: 200,
      background: colors.bg.secondary, borderTop: `1px solid ${colors.border.light}`,
      display: "flex", height: 58, paddingBottom: "env(safe-area-inset-bottom)" }}>
      {tabs.map((tab) => {
        const isActive = location.pathname === tab.path;
        return (
          <Link key={tab.path} to={tab.path} style={{
            flex: 1, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center",
            gap: 2, textDecoration: "none", color: isActive ? dotColor : colors.text.muted,
            background: isActive ? `${dotColor}10` : "transparent",
            borderTop: isActive ? `2px solid ${dotColor}` : "2px solid transparent",
            transition: "all 0.2s ease", padding: "6px 0" }}>
            <span style={{ fontSize: 18, lineHeight: 1 }}>{tab.icon}</span>
            <span style={{ fontSize: 10, fontWeight: isActive ? 700 : 400, letterSpacing: "0.2px" }}>{tab.label}</span>
          </Link>
        );
      })}
    </nav>
  );
}

/* ─────────────────────────────────────────────
   Mobile P&L strip — above bottom tab bar
───────────────────────────────────────────── */
function MobilePnLStrip() {
  const { positions } = useMarketData();
  const t = positions?.totals ?? { realised: 0, unrealised: 0, total: 0 };
  const up = t.total >= 0;
  const color = t.total === 0 ? colors.text.muted : up ? colors.success : colors.danger;
  return (
    <div style={{ position: "fixed", bottom: 58, left: 0, right: 0, zIndex: 199,
      background: colors.bg.secondary, borderTop: `1px solid ${colors.border.dark}`,
      display: "flex", alignItems: "center", gap: 14, padding: "5px 14px",
      paddingBottom: "calc(5px + env(safe-area-inset-bottom))", fontSize: 11 }}>
      <span style={{ fontSize: 9, color: colors.text.muted, textTransform: "uppercase", letterSpacing: "0.5px", fontWeight: 700 }}>Today</span>
      <span style={{ fontFamily: "monospace", color: colors.text.secondary }}>R <span style={{ color: t.realised >= 0 ? colors.success : colors.danger, fontWeight: 700 }}>{t.realised >= 0 ? "+" : "−"}₹{Math.round(Math.abs(t.realised)).toLocaleString("en-IN")}</span></span>
      <span style={{ fontFamily: "monospace", color: colors.text.secondary }}>U <span style={{ color: t.unrealised >= 0 ? colors.success : colors.danger, fontWeight: 700 }}>{t.unrealised >= 0 ? "+" : "−"}₹{Math.round(Math.abs(t.unrealised)).toLocaleString("en-IN")}</span></span>
      <span style={{ flex: 1 }} />
      <span style={{ fontFamily: "monospace", fontWeight: 800, fontSize: 13, color }}>
        {t.total >= 0 ? "+" : "−"}₹{Math.round(Math.abs(t.total)).toLocaleString("en-IN")}
      </span>
    </div>
  );
}

/* ─────────────────────────────────────────────
   Navigation — desktop top bar
───────────────────────────────────────────── */
// ── UI_MASK BEGIN ── Backtest page leaks every strategy's parameters and
// mechanics; only admin ui_level may open it (fail CLOSED while loading —
// same rationale as the Settings fork). Non-admin lands on the Dashboard.
function AdminOnlyBacktest() {
  const { loaded, isAdminUi } = useEntitlements();
  const pv = usePageVisibility();   // ── PAGE_VISIBILITY_20261117 ── off by default; App Settings → Pages
  if (!loaded || !pv.ready) return null;
  if (!isAdminUi || !pv.isVisible("/backtest")) return <Dashboard />;
  return <Backtest />;
}
// ── UI_MASK END ──

// ── CRYPTO_LAB BEGIN ── same admin-only, fail-closed rationale as Backtest:
// the lab exposes strategy mechanics and research tooling.
// ── CRYPTO_LAB_OPEN ── CRYPTO_LAB_OPEN_TO_ALL now lives in hooks/usePageVisibility.js
// (PAGE_VISIBILITY_20261117). Must still match api_server.py.
function AdminOnlyCryptoLab() {
  const { loaded, isAdminUi } = useEntitlements();
  const pv = usePageVisibility();   // ── PAGE_VISIBILITY_20261117 ──
  if (!loaded || !pv.ready) return null;
  if (!isAdminUi && !CRYPTO_LAB_OPEN_TO_ALL) return <Dashboard />;
  if (!pv.isVisible("/crypto-lab")) return <Dashboard />;
  return <CryptoLab />;
}
// ── CRYPTO_LAB END ──

// ── FLEET_IN_APP_20261216 ── (TD-260) the Fleet Monitor's dashboard inside the app: admin licences only, the same
// fail-closed rule as Backtest (a standard user, or a licence still loading, never sees it; the backend answers 403).
// Hidden until the admin ticks Settings → App Settings → Pages → "Show Fleet" (off by default, like Backtest).
function AdminOnlyFleet() {
  const { loaded, isAdminUi } = useEntitlements();
  const pv = usePageVisibility();
  if (!loaded || !pv.ready) return null;
  if (!isAdminUi || !pv.isVisible("/fleet")) return <Dashboard />;
  return <Fleet />;
}

// ── FLEET_SOUNDS_20261217 ── (TD-265) the Fleet Monitor's alert sounds on every page: the same rule as the Fleet page
// (admin licence, "Show Fleet" on); it stays quiet until the Fleet page is signed in.
function AdminFleetSounds() {
  const { loaded, isAdminUi } = useEntitlements();
  const pv = usePageVisibility();
  if (!loaded || !pv.ready || !isAdminUi || !pv.isVisible("/fleet")) return null;
  return <FleetSoundsWatcher />;
}

function Navigation({ health }) {
  const location  = useLocation();
  const isMobile  = useIsMobile();
  const [progress, setProgress] = useState(getMarketProgress);
  const vw = useViewportWidth();               // ── ACC2_UI ──
  const compact = vw < COMPACT_BP;             // ── ACC2_UI ──
  const { settings } = useAppSettings();
  const showBalance = settings?.show_account_balance === true;
  const balance = health.accountBalance;
  const hasBalance = showBalance && typeof balance === "number";
  const balanceText = hasBalance
    ? `₹${balance.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`
    : null;
    
  const { isAdminUi } = useEntitlements();   // ── UI_MASK ──
  const { isVisible } = usePageVisibility();   // ── PAGE_VISIBILITY_20261117 ──
  // ── NAV_CENTER_20261117 ── measured centring. EXACT: the menu's centre is the window's centre
  // (brand | menu | right on 1fr auto 1fr) — used whenever both side clusters fit in their half.
  // Otherwise BALANCED: the menu is centred in the free space between brand and right cluster
  // (brand | 1fr | menu | 1fr | right), so it never jams against either side or overlaps them.
  const barRef = useRef(null), brandRef = useRef(null), menuRef = useRef(null), rightRef = useRef(null);
  const [navExact, setNavExact] = useState(true);
  useLayoutEffect(() => {
    const bar = barRef.current;
    if (!bar || !brandRef.current || !menuRef.current || !rightRef.current) return undefined;
    const measure = () => {
      try {
        const cs = getComputedStyle(bar);
        const inner = bar.clientWidth - parseFloat(cs.paddingLeft || 0) - parseFloat(cs.paddingRight || 0);
        const gap = Math.max(parseFloat(cs.columnGap || 0) || 0, compact ? 24 : 32);   // a comfortable gap, not just a non-overlap
        const side = Math.max(brandRef.current.offsetWidth, rightRef.current.offsetWidth);
        const need = menuRef.current.offsetWidth + 2 * side + 2 * gap;
        // hysteresis: enter EXACT only with 48 px to spare, leave it only when it truly no longer
        // fits — a P&L figure growing a digit near the threshold must not make the menu jump
        setNavExact((was) => (was ? need <= inner : need + 48 <= inner));
      } catch { /* keep the current layout */ }
    };
    measure();
    let ro = null;
    try { ro = new ResizeObserver(measure); [bar, brandRef.current, menuRef.current, rightRef.current].forEach((e) => ro.observe(e)); } catch {}
    window.addEventListener("resize", measure);
    return () => { if (ro) ro.disconnect(); window.removeEventListener("resize", measure); };
  }, [isMobile, compact]);
  useEffect(() => { const t = setInterval(() => setProgress(getMarketProgress()), 30000); return () => clearInterval(t); }, []);
  if (isMobile) return null;

const navItems = [
    { path: "/",             label: "Dashboard",    icon: "📊", shortcut: "D" },
    { path: "/analytics",    label: "Analytics",    icon: "📈", shortcut: "A" },
    { path: "/paper-trades", label: "Trades", icon: "📋", shortcut: "P" },   /* renamed 2026-08-07; route unchanged */
    { path: "/backtest",     label: "Backtest",     icon: "🧪", shortcut: "B" },
    { path: "/crypto-lab",   label: "Crypto Lab",   icon: "🪙", shortcut: "Y" },   /* ── CRYPTO_LAB ── */
    { path: "/settings",     label: "Settings",     icon: "⚙️", shortcut: "S" },
    { path: "/connections",  label: "Connections",  icon: "🔗", shortcut: "C" },
    { path: "/fleet",        label: "Fleet",        icon: "🛰️", shortcut: "F" },   /* ── FLEET_IN_APP_20261216 ── admin licences, once "Show Fleet" is on */
  // ── UI_MASK ── Backtest + Crypto Lab expose full strategy params/recipes;
  // admin-only. ── CRYPTO_LAB ── (lab added to the same admin filter)
  // ── CRYPTO_LAB_OPEN ── nav honours the temporary open flag for the lab.
  ].filter((it) => isAdminUi
    || (it.path !== "/backtest" && it.path !== "/fleet"   /* ── FLEET_IN_APP_20261216 ── */
        && (it.path !== "/crypto-lab" || CRYPTO_LAB_OPEN_TO_ALL)))
    .filter((it) => isVisible(it.path));   // ── PAGE_VISIBILITY_20261117 ── Backtest / Crypto Lab off unless switched on   ── STRAT_PRUNE_20261216 ── TV Alerts + Levels gone

  const inMarketHours = isMarketOpen();   // ── CAS_2026 ── was inline 555..930

  const dotColor = !health.backendUp ? colors.danger
    : !health.zerodhaConnected ? colors.warning
    : health.trading || health.engineRunning ? colors.success : colors.primary;
  const dotGlow = !health.backendUp ? "rgba(239,68,68,0.5)"
    : !health.zerodhaConnected ? "rgba(245,158,11,0.5)"
    : health.trading || health.engineRunning ? "rgba(16,185,129,0.5)" : "rgba(59,130,246,0.5)";
  const dotLabel = !health.backendUp ? "Offline"
    : !health.zerodhaConnected ? "No Broker"
    : health.trading ? "Trading"
    : !health.engineRunning ? "Engine Off"
    : inMarketHours ? "Engine On" : "Engine Idle";

  const barColor = progress > 90 ? colors.danger : progress > 75 ? colors.warning : colors.success;

  return (
    <nav style={{ background: colors.bg.secondary, borderBottom: `1px solid ${colors.border.light}`,
      boxShadow: "0 1px 3px var(--c-shadow)", position: "sticky", top: 0, zIndex: 100 }}>
      {/* ── THEME_HEADER_FIX_20260831 ── (SUPERSEDED by NAV_CENTER_20261117 below) LEFT-ANCHORED header. The nav sits right after the
          brand at a fixed gap; the right cluster is pushed to the edge with
          marginLeft:auto. The nav's x therefore depends on the brand width
          ONLY — P&L digits, balance digits, chip count or bell badge can
          never move it. (Centring was tried twice and cannot work at this
          width: 7 nav items + two account chips leave no equal half-share,
          so any centring scheme degrades to "nav follows the right cluster".) */}
      {/* ── NAV_CENTER_20261117 ── CENTRED menu (Anbu 17 Nov): a 3-column grid — brand | menu | right
          cluster — whose two side columns are equal 1fr tracks, so the menu sits at the exact centre of
          the window and P&L digits / chips / bell badge cannot move it. When a side cluster is wider than
          its half (both account chips, every optional page on), the measured switch above centres the menu
          in the free space between the clusters instead — no overlap, no jamming (the case that sank the
          earlier centring attempts). */}
      <div data-testid="nav-bar" data-centring={navExact ? "exact" : "balanced"} ref={barRef} style={{ padding: compact ? "0 14px" : "0 24px",
        display: "grid", gridTemplateColumns: navExact ? "1fr auto 1fr" : "max-content minmax(0, 1fr) auto minmax(0, 1fr) max-content",
        alignItems: "center", height: 54, columnGap: navExact ? (compact ? 8 : 16) : 0 }}>
        <div ref={brandRef} style={{ gridColumn: 1, gridRow: 1, marginRight: navExact ? 0 : (compact ? 8 : 16), fontSize: 17, fontWeight: 700, color: colors.text.primary, display: "flex", alignItems: "center", gap: 8, flexShrink: 0, justifySelf: "start" }}>
          <span style={{ fontSize: 22 }}>⚡</span> Scalp Terminal
        </div>


        <div data-testid="nav-menu" ref={menuRef} style={{ gridColumn: navExact ? 2 : 3, gridRow: 1, display: "flex", gap: 2, flexShrink: 0, justifySelf: "center" }}>   {/* ── THEME_HEADER_FIX_20260831 ── ── NAV_CENTER_20261117 ── centred column */}
          {navItems.map((item) => {
            const isActive = location.pathname === item.path;
            return (
              <Link key={item.path} to={item.path} title={item.label} style={{   /* ── TVX_V1_20261007 ── title */
                padding: compact ? "7px 9px" : "7px 14px", borderRadius: 6, textDecoration: "none", fontSize: 13, fontWeight: 600,
                display: "flex", alignItems: "center", gap: 5, transition: "all 0.2s ease",
                background: isActive ? colors.primary : "transparent",
                color: isActive ? colors.text.primary : colors.text.secondary,
                border: isActive ? "none" : "1px solid transparent" }}
                onMouseEnter={(e) => { if (!isActive) { e.currentTarget.style.background = alpha(colors.text.primary, 6); e.currentTarget.style.color = colors.text.primary; } }}
                onMouseLeave={(e) => { if (!isActive) { e.currentTarget.style.background = "transparent"; e.currentTarget.style.color = colors.text.secondary; } }}>
                <span style={{ fontSize: 13 }}>{item.icon}</span>
                {!(compact && item.iconOnlyCompact) && item.label}   {/* ── TVX_V1_20261007 ── icon-only in compact nav */}
                {!isActive && !compact && ( /* ── ACC2_UI ── */
                  <span style={{ fontSize: 9, fontWeight: 700, color: colors.text.muted,
                    background: alpha(colors.text.primary, 6), border: `1px solid ${alpha(colors.text.primary, 10)}`,
                    borderRadius: 3, padding: "1px 4px", letterSpacing: "0.3px", lineHeight: 1.4, marginLeft: 2 }}>
                    {item.shortcut}
                  </span>
                )}
              </Link>
            );
          })}
        </div>

        {/* Right cluster: P&L pill + notification bell + status dot */}
        <div data-testid="nav-right" ref={rightRef} style={{ gridColumn: navExact ? 3 : 5, gridRow: 1, marginLeft: navExact ? 0 : (compact ? 8 : 16), display: "flex", alignItems: "center", gap: compact ? 8 : 14, flexShrink: 0, justifySelf: "end" }}>   {/* ── NAV_CENTER_20261117 ── */}
          <NavPnLPill />
          <NotificationCenter />
          {/* ── ACC2_D9/W3 ── Account chips, rendered only when Account 2 is
              configured so single-account users see zero change. Both accounts
              use the SAME chip format (identity colour + connection dot +
              balance) — Z blue, A amber, matching the panel BrokerChips. */}
          {health.angelConfigured && (() => {
            const chip = (letter, idColor, connected, amount, title) => (
              <div key={letter}
                title={typeof amount === "number" ? `${title} · ₹${amount.toLocaleString("en-IN")}` : title}
                style={{ display: "flex", alignItems: "center", gap: 4, fontSize: 10,
                  fontWeight: 700, color: idColor,
                  border: `1px solid ${idColor}55`, background: `${idColor}14`,
                  borderRadius: 5, padding: "2px 7px", letterSpacing: "0.5px", flexShrink: 0 }}>
                <span style={{ width: 6, height: 6, borderRadius: "50%",
                  background: connected ? colors.success : colors.warning }} />
                {letter}{typeof amount === "number" &&
                  ` ${fmtINR(amount, compact)}`} {/* ── ACC2_UI ── */}
              </div>
            );
            return (
              <>
                {chip("Z", "#3b82f6", health.zerodhaConnected,
                      hasBalance ? balance : undefined,
                      health.zerodhaConnected ? "Zerodha connected" : "Zerodha not connected")}
                {chip("A", "#f59e0b", health.angelConnected,
                      typeof health.angelBalance === "number" ? health.angelBalance : undefined,
                      health.angelConnected ? "Angel One connected" : "Angel One not connected")}
              </>
            );
          })()}
          <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11, color: hasBalance ? colors.text.primary : dotColor, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.5px" }}>
            <span style={{ width: 7, height: 7, borderRadius: "50%", background: dotColor, boxShadow: `0 0 8px ${dotGlow}`,
              animation: health.engineRunning && health.backendUp ? "navPulse 2s ease-in-out infinite" : "none", flexShrink: 0 }} />
            {health.angelConfigured ? dotLabel : (balanceText ?? dotLabel)} {/* ── ACC2_W3 ── */}
          </div>
        </div>
      </div>

      <div style={{ height: 2, background: colors.bg.primary, position: "relative" }}>
        <div style={{ position: "absolute", left: 0, top: 0, height: "100%", width: `${progress}%`,
          background: barColor, boxShadow: `0 0 6px ${barColor}80`, transition: "width 1s linear, background 0.5s ease", borderRadius: "0 1px 1px 0" }} />
        {[25, 50, 75].map((pct) => (
          <div key={pct} style={{ position: "absolute", left: `${pct}%`, top: 0, width: 1, height: "100%", background: alpha(colors.text.primary, 8) }} />
        ))}
      </div>

      <style>{`@keyframes navPulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.45; } }`}</style>
    </nav>
  );
}

/* ─────────────────────────────────────────────
   Mobile notification bell — floating, top-right
   (the desktop bell lives in the nav; mobile has no desktop nav,
    so surface the same bell as a small fixed control)
───────────────────────────────────────────── */
function MobileNotificationBell() {
  const car = useCarScreen();   // ── CAR_SCREEN_20261223 ── car: up in the corner
  return (
    <div style={{
      position: "absolute",   // ── PHONE_FIT_20261215 ── scrolls away with the page header instead of covering cards
      top: car ? 0 : "calc(8px + env(safe-area-inset-top))",
      right: car ? 4 : 10,
      zIndex: 201,
    }}>
      <NotificationCenter />
    </div>
  );
}

/* ─────────────────────────────────────────────
   Keyboard Shortcuts
───────────────────────────────────────────── */
const SHORTCUT_MAP = { d: "/", a: "/analytics", p: "/paper-trades", s: "/settings", c: "/connections", b: "/backtest", f: "/fleet" };   // ── FLEET_IN_APP_20261216 ── f   // ── STRAT_PRUNE_20261216 ── t (TV Alerts), l (Levels) gone

function KeyboardShortcuts() {
  const navigate = useNavigate();
  useEffect(() => {
    function handleKey(e) {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const tag = document.activeElement?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select" || tag === "button" || document.activeElement?.isContentEditable) return;
      const path = SHORTCUT_MAP[e.key.toLowerCase()];
      if (path) { e.preventDefault(); navigate(path); }
    }
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [navigate]);
  return null;
}

/* ─────────────────────────────────────────────
   App
───────────────────────────────────────────── */
const DEFAULT_HEALTH = { backendUp: false, engineRunning: false, trading: false, zerodhaConnected: false, accountBalance: null,
  angelConfigured: false, angelConnected: false, angelBalance: null }; // ACC2_D9/W3

export default function App() {
  const [health, setHealth] = useState(DEFAULT_HEALTH);
  const isMobile = useIsMobile();
  const car = useCarScreen();   // ── CAR_SCREEN_20261223 ──
  useCarPage(car);

  const pollHealth = useCallback(async () => {
      try {
        const [s, z, b, a, af] = await Promise.allSettled([
          getStatus(),
          getZerodhaStatus(),
          getAccountBalance(),
          fetch(`${getApiBase()}/api/acc2/status`).then((r) => (r.ok ? r.json() : null)), // ACC2_D9
          fetch(`${getApiBase()}/api/acc2/funds`).then((r) => (r.ok ? r.json() : null)),  // ACC2_W3
        ]);
        const status  = s.status === "fulfilled" ? s.value : null;
        const zerodha = z.status === "fulfilled" ? z.value : null;
        const balance = b.status === "fulfilled" ? b.value : null;
        const acc2    = a.status === "fulfilled" ? a.value : null; // ACC2_D9
        const acc2f   = af.status === "fulfilled" ? af.value : null; // ACC2_W3
        setHealth({
          backendUp: status?.backend === "UP",
          engineRunning: status?.engine === "RUNNING",
          trading: status?.trading === true,
          zerodhaConnected: zerodha?.connected === true && zerodha?.session_expired !== true,
          accountBalance: (balance && typeof balance.net === "number") ? balance.net : null,
          angelConfigured: acc2?.configured === true,   // ACC2_D9
          angelConnected: acc2?.connected === true,     // ACC2_D9
          angelBalance: (typeof acc2f?.available === "number") ? acc2f.available : null, // ACC2_W3
        });
      } catch {}
    }, []);

  useEffect(() => { pollHealth(); const t = setInterval(pollHealth, 5000); return () => clearInterval(t); }, [pollHealth]);

  return (
    <>
      <LicenseBanner />
      <UpdateBanner />
      <SupportBanner />   {/* ── SUPPORT_DOOR_20261214 ── "changed by support" notices */}
      <HashRouter>
        <ToastProvider>
          <ToastAnimations />
          <MarketDataProvider>
            <NotificationProvider health={health}>
            <BackendBootGuard>
              <LicenseGate>
                <SetupGate>   {/* ── SETUP_SCREEN_20261215 ── first-run Setup until it is finished */}
                <KeyboardShortcuts />
                <AdminFleetSounds />   {/* ── FLEET_SOUNDS_20261217 ── */}
                <Navigation health={health} />
                {isMobile && <MobileNotificationBell />}
                <Routes>
                  <Route path="/"             element={<Dashboard />}   />
                  <Route path="/analytics"    element={<Analytics />}   />
                  <Route path="/paper-trades" element={<PaperTrades />} />
                  <Route path="/settings"     element={<Settings />}    />
                  <Route path="/backtest" element={<AdminOnlyBacktest />} />   {/* ── UI_MASK ── */}
                  <Route path="/crypto-lab" element={<AdminOnlyCryptoLab />} />   {/* ── CRYPTO_LAB ── */}
                  <Route path="/fleet" element={<AdminOnlyFleet />} />   {/* ── FLEET_IN_APP_20261216 ── */}
                  <Route path="/connections"  element={<Connections />} />
                  <Route path="/setup"        element={<Setup />} />   {/* ── SETUP_SCREEN_20261215 ── */}
                </Routes>
                {isMobile && !car && <MobilePnLStrip />}   {/* ── CAR_SCREEN_20261223 ── */}
                {isMobile && <BottomTabBar health={health} car={car} />}
                </SetupGate>
              </LicenseGate>
            </BackendBootGuard>
            {!isMobile && <StatusBar health={health} />}
            </NotificationProvider>
          </MarketDataProvider>

          <style>{`
            @keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.5; } }
            * { box-sizing: border-box; }
            body {
              margin: 0;
              padding-bottom: ${car ? "50px" : isMobile ? "104px" : "30px"};
              font-family: var(--c-font-ui);   /* ── THEME_KOLAM_P2_20260906 ── */
              -webkit-font-smoothing: antialiased;
            }
          `}</style>
        </ToastProvider>
      </HashRouter>
    </>
  );
}