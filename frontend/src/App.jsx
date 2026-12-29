import { HashRouter, Routes, Route, Link, Navigate, useLocation, useNavigate } from "react-router-dom";   // ── UI_FIT_20261225 ── (TD-357) Navigate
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
import ReloadNotice     from "./components/ReloadNotice";    // ── UI_CHECK_20261228 ──
import SupportBanner    from "./components/SupportBanner";   // ── SUPPORT_DOOR_20261214 ──
import LicenseGate      from "./components/LicenseGate";
import BackendBootGuard from "./components/BackendBootGuard";
import StatusBar        from "./components/StatusBar";
import NotificationCenter from "./components/NotificationCenter";
import { useIsMobile, isPhone }  from "./hooks/useIsMobile";   // ── UI_FIT_20261225 ── isPhone
import { useFit } from "./hooks/useFit";   // ── UI_FIT_20261225 ──
import { useCarScreen, useCarPage } from "./hooks/useCarScreen";   // ── CAR_SCREEN_20261223 ──
import { useEntitlements } from "./hooks/useEntitlements";   // ── UI_MASK ──
import { usePageVisibility, CRYPTO_LAB_OPEN_TO_ALL, OPTIONAL_PAGES } from "./hooks/usePageVisibility";   // ── PAGE_VISIBILITY_20261117 ── ── UI_FIT_20261225 ── OPTIONAL_PAGES

import { MarketDataProvider, useMarketData } from "./context/MarketDataContext";
import { NotificationProvider } from "./context/NotificationProvider";
import { HealthContext, useHealth } from "./context/HealthContext";   // ── UI_SAY_IT_20261225 ── (TD-356)
import { useTradingSwitch } from "./hooks/useTradingSwitch";   // ── UI_SAY_IT_20261225 ──
import { ModeTag } from "./components/kit/ui";   // ── UI_CHECK_20261228 ──
import { atBroker, useComputer } from "./hooks/useComputer";   // ── UI_CHECK_20261228 ──
import { headWord, nextHealth } from "./components/kit/appState";   // ── UI_SAY_IT_20261225 ──
import { fmtMoney, fmtMoneyShort } from "./components/kit/format";  // ── UI_SAY_IT_20261225 ──
import { getStatus, getZerodhaStatus, getAccountBalance, getGuardStatus, poll } from "./api";   // ── ANGEL_SLOW_20261229 ── poll   // ── UI_SAY_IT_20261225 ── getGuardStatus
import { colors, alpha, pnlColor } from "./tokens";   // ── THEME_PHASE2A_20260831 ── alpha()
// ── CAS_2026 ── single source of truth for session boundaries
import { getMarketProgress, isMarketOpen, setTradingDay } from "./marketSession";   // ── UI_SAY_IT_20261225 ──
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
    const l = Math.abs(n) / 100000;
    return `${n < 0 ? "−" : ""}₹${l.toFixed(l >= 100 ? 0 : 2)}L`;
  }
  return fmtMoney(n, { sign: false });
}

/* ─────────────────────────────────────────────
   Compact P&L pill — shown in nav, reads context
───────────────────────────────────────────── */
/* ── UI_SAY_IT_20261225 ── (TD-356) today's live P&L, or a dash while the broker's positions cannot be read: "₹0" then was a wrong number */
const pnlOf = (positions, part = "total") => (positions?.known ? positions.totals[part] : null);

function NavPnLPill({ compact }) {   // ── ACC2_UI ──   ── UI_FIT_20261225 ── compact comes from the header, so both change together
  const { positions } = useMarketData();
  const total = pnlOf(positions);
  const color = pnlColor(total);
  return (
    <div data-testid="nav-pnl" title={total == null ? "Not known until Zerodha can be read" : "Today's live profit or loss"} style={{
      display: "flex", alignItems: "center", gap: 7, padding: "5px 12px", borderRadius: 7,
      background: alpha(color, 10), border: `1px solid ${alpha(color, 20)}`,   /* ── UI_SAY_IT_20261225 ── was `${alpha(color, 20)}`: no frame since the themes */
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
        {fmtMoney(total)}
      </span>
    </div>
  );
}

/* ─────────────────────────────────────────────
   Bottom Tab Bar — mobile only
───────────────────────────────────────────── */
/* ── UI_SAY_IT_20261225 ── (TD-356) one colour per state, the same in the header and the phone's tab bar */
const STATE_COLOR = { good: colors.success, warn: colors.warning, bad: colors.danger, idle: colors.text.muted };

function BottomTabBar({ health, car = false }) {   // ── CAR_SCREEN_20261223 ── car: one slim bar, icons + today's total
  const location = useLocation();
  const { positions } = useMarketData();
  const { isVisible } = usePageVisibility();   // ── FLEET_IN_APP_20261216 ── the Fleet tab: admin licences, once "Show Fleet" is on
  const dotColor = STATE_COLOR[headWord(health, useTradingSwitch().on, isMarketOpen()).tone];   // ── UI_SAY_IT_20261225 ── amber while trading is paused, red while a broker is signed out
  const tabs = [
    { path: "/",             label: "Dashboard", icon: "📊" },
    { path: "/analytics",    label: "Analytics", icon: "📈" },
    { path: "/paper-trades", label: "Trades",    icon: "📋" },   /* ── UI_FIT_20261225 ── was "Paper": the same names as on the computer */
    { path: "/settings",     label: "Settings",  icon: "⚙️" },
    { path: "/connections",  label: "Connections", icon: "🔗" },   /* ── UI_FIT_20261225 ── was "Connect" */
    ...(isVisible("/fleet") ? [{ path: "/fleet", label: "Fleet", icon: "🛰️" }] : []),   // ── FLEET_IN_APP_20261216 ── admin-only + App Settings → Pages
  ];
  if (car) {
    const total = pnlOf(positions);   // ── UI_SAY_IT_20261225 ──
    return (
      <nav data-testid="car-bar" style={{ position: "fixed", bottom: 0, left: 0, right: 0, zIndex: 200, display: "flex", height: 42,
        background: colors.bg.secondary, borderTop: `1px solid ${colors.border.light}` }}>
        {tabs.map((tab) => {
          const isActive = location.pathname === tab.path;
          return (
            <Link key={tab.path} to={tab.path} title={tab.label} aria-label={tab.label} style={{ flex: 1, minWidth: 0, display: "flex", alignItems: "center",
              justifyContent: "center", textDecoration: "none", fontSize: 20, lineHeight: 1, background: isActive ? alpha(dotColor, 6) : "transparent",
              borderTop: `2px solid ${isActive ? dotColor : "transparent"}` }}>{tab.icon}</Link>
          );
        })}
        <span data-testid="car-total" title="Today's P&L" style={{ display: "flex", alignItems: "center", padding: "0 10px", borderLeft: `1px solid ${colors.border.dark}`,
          fontFamily: "monospace", fontWeight: 800, fontSize: 14, whiteSpace: "nowrap", color: pnlColor(total) }}>
          {fmtMoney(total)}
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
            background: isActive ? alpha(dotColor, 6) : "transparent",
            borderTop: isActive ? `2px solid ${dotColor}` : "2px solid transparent",
            transition: "all 0.2s ease", padding: "6px 0" }}>
            <span style={{ fontSize: 18, lineHeight: 1 }}>{tab.icon}</span>
            <span style={{ fontSize: 10, fontWeight: isActive ? 700 : 400, whiteSpace: "nowrap" }}>{tab.label}</span>   {/* ── UI_FIT_20261225 ── "Connections" fits a sixth of a 360 px screen */}
          </Link>
        );
      })}
    </nav>
  );
}

/* ─────────────────────────────────────────────
   Mobile P&L strip — above bottom tab bar
───────────────────────────────────────────── */
export function MobilePnLStrip() {   // ── UI_CHECK_20261228 ── exported
  const { positions } = useMarketData();
  const computer = useComputer(), health = useHealth();   // ── UI_CHECK_20261228 ── (DEF-359, DEF-364) whose money, on which computer
  // ── UI_FIT_20261225 ── (TD-357) words instead of "R" and "U"; "+₹1.24L" for the first two when three long figures do not fit
  const row = useRef(null);
  const short = useFit(row, 0, 1, useViewportWidth()) > 0;
  const part = (label, key, strong) => {
    const v = pnlOf(positions, key);
    return (
      <span style={{ whiteSpace: "nowrap", color: colors.text.muted }}>{label}{" "}
        <b style={{ color: pnlColor(v), fontWeight: strong ? 800 : 700, fontSize: strong ? 14 : 12, fontVariantNumeric: "tabular-nums" }}>{short && !strong ? fmtMoneyShort(v) : fmtMoney(v)}</b>
      </span>
    );
  };
  return (
    <div style={{ position: "fixed", bottom: 58, left: 0, right: 0, zIndex: 199,
      background: colors.bg.secondary, borderTop: `1px solid ${colors.border.dark}`,
      padding: "4px 10px", paddingBottom: "calc(4px + env(safe-area-inset-bottom))", fontSize: 11 }}>
      <div data-testid="phone-whose" style={{ display: "flex", alignItems: "center", gap: 6, height: 18, whiteSpace: "nowrap", color: colors.text.tertiary }}>
        <ModeTag mode="LIVE" style={{ lineHeight: "14px", padding: "0 5px" }} />{atBroker(health)}
        <b data-testid="computer-name" style={{ marginLeft: "auto", minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", fontWeight: 600, color: colors.text.secondary }}>{computer}</b>
      </div>
      <div data-testid="phone-pnl" ref={row} style={{ display: "flex", alignItems: "baseline", gap: 9 }}>
        {part("Closed", "realised")}
        {part("Open", "unrealised")}
        <span style={{ flex: 1 }} />
        {part("Today", "total", true)}
      </div>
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
  // ── UI_FIT_20261225 ── (TD-357) not a page for the phone: its address leads to the Dashboard there. Decided when the page is opened,
  // so making a computer's window narrow, or turning a tablet, never throws a half-filled form away.
  const [phone] = useState(isPhone);
  if (phone) return <Navigate to="/" replace />;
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

/* ── UI_FIT_20261225 ── (TD-357) the pages a small window has no room for. The button carries the open page's name when it is one of them. */
const OPTIONAL_PATHS = OPTIONAL_PAGES.map((p) => p.path);

function NavMore({ items, path, look }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => { setOpen(false); }, [path]);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (!ref.current?.contains(e.target)) setOpen(false); };
    const esc = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  const here = items.find((it) => it.path === path);
  return (
    <div ref={ref} style={{ position: "relative" }}>
      <button type="button" data-testid="nav-more" onClick={() => setOpen((o) => !o)} style={{ ...look(!!here), fontFamily: "inherit", cursor: "pointer" }}>{here ? here.label : "More"} ▾</button>
      {open && (
        <div data-testid="nav-more-list" style={{ position: "absolute", top: "calc(100% + 8px)", right: 0, minWidth: 160, padding: 6, borderRadius: 10, zIndex: 300,
          background: colors.bg.secondary, border: `1px solid ${colors.border.light}`, boxShadow: "0 12px 40px var(--c-shadow)" }}>
          {items.map((it) => (
            <Link key={it.path} to={it.path} onClick={() => setOpen(false)} style={{ display: "block", padding: "9px 12px", borderRadius: 7, textDecoration: "none", fontSize: 13, fontWeight: 600,
              background: it.path === path ? alpha(colors.primary, 14) : "transparent", color: it.path === path ? colors.primary : colors.text.primary }}>{it.label}</Link>
          ))}
        </div>
      )}
    </div>
  );
}

function Navigation({ health }) {
  const location  = useLocation();
  const isMobile  = useIsMobile();
  const [progress, setProgress] = useState(getMarketProgress);
  const vw = useViewportWidth();               // ── ACC2_UI ──
  const { settings } = useAppSettings();
  const showBalance = settings?.show_account_balance === true;
  const balance = health.accountBalance;
  const hasBalance = showBalance && typeof balance === "number";
  const balanceText = hasBalance
    ? `₹${balance.toLocaleString("en-IN", { maximumFractionDigits: 0 })}`
    : null;
    
  const { isAdminUi } = useEntitlements();   // ── UI_MASK ──
  const { isVisible } = usePageVisibility();   // ── PAGE_VISIBILITY_20261117 ──
  const state = headWord(health, useTradingSwitch().on, isMarketOpen());   // ── UI_SAY_IT_20261225 ──
  // ── NAV_CENTER_20261117 ── measured centring. EXACT: the menu's centre is the window's centre
  // (brand | menu | right on 1fr auto 1fr) — used whenever both side clusters fit in their half.
  // Otherwise BALANCED: the menu is centred in the free space between brand and right cluster
  // (brand | 1fr | menu | 1fr | right), so it never jams against either side or overlaps them.
  const barRef = useRef(null), brandRef = useRef(null), menuRef = useRef(null), rightRef = useRef(null);
  // ── UI_FIT_20261225 ── (TD-357) the app opens 1100 wide, where an admin's header was 215 px wider than the window. What goes, in this order:
  // 1 key letters and long figures (as since ACC2_UI) · 2 icons and the amounts in the broker chips · 3 the optional pages, under "More"
  // 4 the name beside the ⚡ · 5 Settings and Connections, under "More" too · 6 the broker chips (the word beside them says who is signed out)
  const optional = OPTIONAL_PATHS.filter((p) => isVisible(p)).length;
  const step = useFit(barRef, vw >= COMPACT_BP ? 0 : vw >= 1400 ? 1 : optional > 1 ? 3 : 2, 6,
    [vw, isMobile, optional, health.angelConfigured, hasBalance, state.word].join("|"));
  const compact = step >= 1, tight = step >= 2;
  const under = (path) => (step >= 5 && ["/settings", "/connections"].includes(path)) || (step >= 3 && (optional > 1 || step >= 5) && OPTIONAL_PATHS.includes(path));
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
  }, [isMobile, step]);   // ── UI_FIT_20261225 ── step
  useEffect(() => { const t = setInterval(() => setProgress(getMarketProgress()), 30000); return () => clearInterval(t); }, []);
  if (isMobile) return null;

const allItems = [   /* ── UI_FIT_20261225 ── was navItems */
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
    .filter((it) => isVisible(it.path))   // ── PAGE_VISIBILITY_20261117 ── Backtest / Crypto Lab off unless switched on   ── STRAT_PRUNE_20261216 ── TV Alerts + Levels gone
    .filter((it) => it.path !== "/backtest" || !isPhone());   // ── UI_FIT_20261225 ── a phone held sideways gets this header
  // ── UI_FIT_20261225 ──
  const navItems = allItems.filter((it) => !under(it.path)), more = allItems.filter((it) => under(it.path));
  const look = (isActive) => ({ whiteSpace: "nowrap", padding: compact ? "7px 9px" : "7px 14px", borderRadius: 6, textDecoration: "none", fontSize: 13, fontWeight: 600,
    display: "flex", alignItems: "center", gap: 5, transition: "all 0.2s ease", background: isActive ? colors.primary : "transparent",
    color: isActive ? colors.onPrimary : colors.text.secondary, border: isActive ? "none" : "1px solid transparent" });   // onPrimary: was the theme's text colour, dark on blue in the light theme

  // ── UI_SAY_IT_20261225 ── (TD-356) the header says what matters most: no connection, a broker signed out, trading paused, else "Trading on"
  const dotColor = STATE_COLOR[state.tone];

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
          <span style={{ fontSize: 22 }}>⚡</span>{step < 4 && " Scalp Terminal"}   {/* ── UI_FIT_20261225 ── */}
        </div>


        <div data-testid="nav-menu" ref={menuRef} style={{ gridColumn: navExact ? 2 : 3, gridRow: 1, display: "flex", gap: 2, flexShrink: 0, justifySelf: "center" }}>   {/* ── THEME_HEADER_FIX_20260831 ── ── NAV_CENTER_20261117 ── centred column */}
          {navItems.map((item) => {
            const isActive = location.pathname === item.path;
            return (
              <Link key={item.path} to={item.path} title={item.label} style={look(isActive)}   /* ── TVX_V1_20261007 ── title   ── UI_FIT_20261225 ── look */
                onMouseEnter={(e) => { if (!isActive) { e.currentTarget.style.background = alpha(colors.text.primary, 6); e.currentTarget.style.color = colors.text.primary; } }}
                onMouseLeave={(e) => { if (!isActive) { e.currentTarget.style.background = "transparent"; e.currentTarget.style.color = colors.text.secondary; } }}>
                {!tight && <span style={{ fontSize: 13 }}>{item.icon}</span>}   {/* ── UI_FIT_20261225 ── */}
                {item.label}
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
          {more.length > 0 && <NavMore items={more} path={location.pathname} look={look} />}   {/* ── UI_FIT_20261225 ── */}
        </div>

        {/* Right cluster: P&L pill + notification bell + status dot */}
        <div data-testid="nav-right" ref={rightRef} style={{ gridColumn: navExact ? 3 : 5, gridRow: 1, marginLeft: navExact ? 0 : (compact ? 8 : 16), display: "flex", alignItems: "center", gap: compact ? 8 : 14, flexShrink: 0, justifySelf: "end" }}>   {/* ── NAV_CENTER_20261117 ── */}
          <NavPnLPill compact={compact} />
          <NotificationCenter />
          {/* ── ACC2_D9/W3 ── Account chips, rendered only when Account 2 is
              configured so single-account users see zero change. Both accounts
              use the SAME chip format (identity colour + connection dot +
              balance) — Z blue, A amber, matching the panel BrokerChips. */}
          {health.angelConfigured && step < 6 && (() => {   // ── UI_FIT_20261225 ── step
            const chip = (letter, idColor, connected, amount, title) => (
              <div key={letter}
                title={typeof amount === "number" ? `${title} · ₹${amount.toLocaleString("en-IN")}` : title}
                style={{ display: "flex", alignItems: "center", gap: 4, fontSize: 10,
                  fontWeight: 700, color: idColor,
                  border: `1px solid ${alpha(idColor, 33)}`, background: alpha(idColor, 8),
                  borderRadius: 5, padding: "2px 7px", letterSpacing: "0.5px", flexShrink: 0 }}>
                <span style={{ width: 6, height: 6, borderRadius: "50%",
                  background: connected ? colors.success : isMarketOpen() ? colors.danger : colors.warning }} />
                {letter}{!tight && typeof amount === "number" &&   /* ── UI_FIT_20261225 ── the amount stays in the tooltip */
                  ` ${fmtINR(amount, compact)}`} {/* ── ACC2_UI ── */}
              </div>
            );
            return (
              <>
                {chip("Z", "#3b82f6", health.zerodhaConnected,
                      hasBalance ? balance : undefined,
                      health.zerodhaConnected ? "Zerodha signed in" : "Zerodha signed out")}
                {chip("A", "#f59e0b", health.angelConnected,
                      typeof health.angelBalance === "number" ? health.angelBalance : undefined,
                      health.angelConnected ? "Angel One signed in" : "Angel One signed out")}
              </>
            );
          })()}
          <div data-testid="nav-state" data-tone={state.tone} style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11, color: hasBalance ? colors.text.primary : dotColor, fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.5px", whiteSpace: "nowrap" }}>
            <span style={{ width: 7, height: 7, borderRadius: "50%", background: dotColor, boxShadow: `0 0 8px ${alpha(dotColor, 50)}`,
              animation: health.backendUp ? "navPulse 2s ease-in-out infinite" : "none", flexShrink: 0 }} />
            {health.angelConfigured ? null : balanceText} {/* ── ACC2_W3 ── */}
            {health.angelConfigured || !balanceText || state.tone !== "good" ? <span style={{ color: hasBalance && state.tone !== "good" ? dotColor : undefined }}>{state.word}</span> : null}   {/* ── UI_SAY_IT_20261225 ── beside a balance only when something is off */}
          </div>
        </div>
      </div>

      <div style={{ height: 2, background: colors.bg.primary, position: "relative" }}>
        <div style={{ position: "absolute", left: 0, top: 0, height: "100%", width: `${progress}%`,
          background: barColor, boxShadow: `0 0 6px ${alpha(barColor, 50)}`, transition: "width 1s linear, background 0.5s ease", borderRadius: "0 1px 1px 0" }} />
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
    <div data-testid="phone-bell" style={{ position: "relative", height: 0 }}>   {/* ── UI_FIT_20261225 ── (TD-357) below the update, licence and support lines: it lay on the ✕ of the update line */}
    <div style={{
      position: "absolute",   // ── PHONE_FIT_20261215 ── scrolls away with the page header instead of covering cards
      top: car ? 0 : "calc(8px + env(safe-area-inset-top))",
      right: car ? 4 : 10,
      zIndex: 201,
    }}>
      <NotificationCenter />
    </div>
    </div>
  );
}

/* ─────────────────────────────────────────────
   Keyboard Shortcuts
───────────────────────────────────────────── */
const SHORTCUT_MAP = { d: "/", a: "/analytics", p: "/paper-trades", s: "/settings", c: "/connections", b: "/backtest", y: "/crypto-lab", f: "/fleet" };   // ── UI_FIT_20261225 ── y: the header showed it, no key did it   // ── FLEET_IN_APP_20261216 ── f   // ── STRAT_PRUNE_20261216 ── t (TV Alerts), l (Levels) gone

function KeyboardShortcuts() {
  const navigate = useNavigate();
  const { isVisible } = usePageVisibility();   // ── UI_FIT_20261225 ── a key opens only what the menu shows
  const shown = useRef(isVisible);
  shown.current = isVisible;
  useEffect(() => {
    function handleKey(e) {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const tag = document.activeElement?.tagName?.toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select" || tag === "button" || document.activeElement?.isContentEditable) return;
      const path = SHORTCUT_MAP[e.key.toLowerCase()];
      if (path && shown.current(path)) { e.preventDefault(); navigate(path); }   // ── UI_FIT_20261225 ── shown
    }
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [navigate]);
  return null;
}

/* ─────────────────────────────────────────────
   App
───────────────────────────────────────────── */
const DEFAULT_HEALTH = { loaded: false, backendUp: false, engineRunning: false, zerodhaConfigured: undefined, zerodhaConnected: false, accountBalance: null,
  angelConfigured: false, angelConnected: false, angelBalance: null, stoppedToday: false }; // ACC2_D9/W3   ── UI_SAY_IT_20261225 ──

export default function App() {
  const [health, setHealth] = useState(DEFAULT_HEALTH);
  const isMobile = useIsMobile();
  const car = useCarScreen();   // ── CAR_SCREEN_20261223 ──
  useCarPage(car);

  const asking = useRef(false);   // ── ANGEL_SLOW_20261229 ── one round at a time: a slow broker must not pile up reads
  const pollHealth = useCallback(async () => {
      if (asking.current) return;
      asking.current = true;
      try {
        const [s, z, b, a, af, g] = await Promise.allSettled([
          getStatus(),
          getZerodhaStatus(),
          getAccountBalance(),
          poll("/api/acc2/status"),   // ACC2_D9
          poll("/api/acc2/funds"),    // ACC2_W3
          getGuardStatus(),   // ── UI_SAY_IT_20261225 ── "No new trades today" (memory only in the backend)
        ]);
        const got = (r) => (r.status === "fulfilled" ? r.value : null);
        if (got(s)) setTradingDay(got(s).trading_day);
        // ── UI_SAY_IT_20261225 ── (TD-356) was: every read that failed once counted as "signed out"; now it keeps the last answer
        setHealth((prev) => nextHealth(prev, { status: got(s), zerodha: got(z), balance: got(b), angel: got(a), angelFunds: got(af), guard: got(g) }));
      } catch {} finally { asking.current = false; }
    }, []);

  useEffect(() => { pollHealth(); const t = setInterval(pollHealth, 5000); return () => clearInterval(t); }, [pollHealth]);

  return (
    <>
      <LicenseBanner />
      <UpdateBanner />
      <ReloadNotice />   {/* ── UI_CHECK_20261228 ── (DEF-356) an open browser page after an update */}
      <SupportBanner />   {/* ── SUPPORT_DOOR_20261214 ── "changed by support" notices */}
      <HashRouter>
        <ToastProvider>
          <ToastAnimations />
          <MarketDataProvider>
            <NotificationProvider health={health}>
            <HealthContext.Provider value={health}>   {/* ── UI_SAY_IT_20261225 ── (TD-356) one reading for every page */}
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
            </HealthContext.Provider>
            </NotificationProvider>
          </MarketDataProvider>

          <style>{`
            @keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.5; } }
            * { box-sizing: border-box; }
            body {
              margin: 0;
              padding-bottom: ${car ? "50px" : isMobile ? "120px" : "30px"};
              font-family: var(--c-font-ui);   /* ── THEME_KOLAM_P2_20260906 ── */
              -webkit-font-smoothing: antialiased;
            }
          `}</style>
        </ToastProvider>
      </HashRouter>
    </>
  );
}