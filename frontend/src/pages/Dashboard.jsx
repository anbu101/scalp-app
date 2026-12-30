/**
 * DASHBOARD  (redesigned — consumes app-level MarketDataContext)
 *
 * Intended path: src/pages/Dashboard.jsx
 *
 * The market-data + P&L pipeline (ltpMap, indices, positions) now lives in
 * MarketDataProvider (src/context/MarketDataContext.jsx) so it can be shown
 * app-wide (nav P&L pill + status bar). Dashboard is now a CONSUMER of that
 * shared state, not the owner.
 *
 * Dashboard still owns its own light concerns:
 *   - Zerodha connection status (3s)
 *   - Backend/engine health (3s)
 *   - trade_on global flag (15s)
 *
 * The Today's Performance section remains here in full detail; the nav/status
 * bar show condensed versions of the same numbers.
 */

import { useEffect, useState } from "react";
import { useIsMobile } from "../hooks/useIsMobile";
import { useEntitlements } from "../hooks/useEntitlements";   // ── ACCOUNT_GUARD_20261224 ──
import { getZerodhaStatus, getStatus } from "../api";
import { useTradingSwitch } from "../hooks/useTradingSwitch";                    // ── UI_SAY_IT_20261225 ──
import { brokerWord, tradingWord } from "../components/kit/appState";           // ── UI_SAY_IT_20261225 ──
import { useHealth } from "../context/HealthContext";                          // ── UI_SAY_IT_20261225 ──
import {
  LoadingAnimations, FullPageLoader, EmptyState, CardSkeleton,
} from "../components/LoadingStates";
import StrategyHost from "../components/StrategyHost";
import StopTrading from "../components/StopTrading";   // ── ACCOUNT_GUARD_20261224 ── (TD-339)
import OffNotices from "../components/OffNotices";   // ── UI_SAY_IT_20261225 ── (TD-356)
import { fmtMoney } from "../components/kit/format";   // ── UI_SAY_IT_20261225 ── the minus sign was missing on this page's losses
import ModernDashboard from "./ModernDashboard";   // ── DASH_MODERN_20260925 ──
import { useAppSettings } from "../context/NotificationProvider";   // ── DASH_MODERN_20260925 ──
import { normalizeLayout } from "../components/fleet/dashboardLayout";   // ── DASH_MODERN_20260925 ──
import CalmDashboard from "./CalmDashboard";   // ── DASH_CALM_20261117 ──
import { ReplayHostProvider } from "../components/replay/ReplayHost";   // ── TRADE_REPLAY_STREAM_20261017 ── admin ▶ replay launchers
import { useMarketData } from "../context/MarketDataContext";
import MarketBadge from "../components/MarketBadge"; // ── INDEX_BADGES_20260827 ──
import { colors, spacing, typography, pnlStyle as _pnlStyle, alpha } from "../tokens";   // ── THEME_PHASE1_20260831 ── alpha()
// ── CAS_2026 ── single source of truth for session boundaries
import { MARKET_START_MIN, CAS_START_MIN, FNO_END_MIN, isHoliday, isMarketOpen } from "../marketSession";

const safeNum = (v) => (typeof v === "number" && !isNaN(v) ? v : 0);
const pnlStyle = _pnlStyle;

/* ── UI atoms ── */
function Card({ children, style, elevated }) {
  return (
    <div style={{
      background: elevated ? colors.bg.tertiary : colors.bg.secondary,
      border: `1px solid ${colors.border.light}`,
      borderRadius: 8,
      boxShadow: elevated ? "0 4px 6px -1px var(--c-shadow), 0 2px 4px -1px var(--c-shadow)" : "0 1px 3px var(--c-shadow)",
      ...style,
    }}>{children}</div>
  );
}

function StatusBadge({ ok, text, warn, danger, icon }) {
  let bg = colors.dangerBg, color = colors.danger, borderColor = colors.danger;
  if (ok)        { bg = colors.successBg; color = colors.success; borderColor = colors.success; }
  else if (warn) { bg = colors.warningBg; color = colors.warning; borderColor = colors.warning; }
  else if (danger){ bg = colors.dangerBg; color = colors.danger;  borderColor = colors.danger; }
  return (
    <span style={{
      padding: "4px 10px", borderRadius: 6, ...typography.bodySmall, fontWeight: 600,
      background: bg, color, border: `1px solid ${alpha(borderColor, 25)}`,
      display: "inline-flex", alignItems: "center", gap: 4, minWidth: "90px",
      justifyContent: "center", textTransform: "uppercase", letterSpacing: "0.3px",
    }}>
      {icon && <span style={{ fontSize: 10 }}>{icon}</span>}{text}
    </span>
  );
}

/* ── INDEX_BADGES_20260827 ── MarketBadge extracted to components/MarketBadge.jsx ── */

function PnLRow({ label, value, large }) {
  return (
    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
      <span style={{ ...(large ? typography.bodyLarge : typography.bodyMedium), color: colors.text.secondary, fontWeight: large ? 600 : 400 }}>{label}</span>
      <span style={{ ...(large ? typography.headingMedium : typography.bodyMedium), ...typography.mono, ...pnlStyle(value) }}>
        {fmtMoney(value)}
      </span>
    </div>
  );
}

// ACC2_D9: `account` tag + `showAccount` — badge renders ONLY when rows from
// more than one account are present, so today's single-account view is
// pixel-identical.
function AccountBadge({ account }) {
  const a = account === "ANGELONE";
  return (
    <span style={{ fontSize: 9, fontWeight: 800, borderRadius: 4, padding: "1px 5px",
      marginRight: 6, flexShrink: 0, letterSpacing: "0.5px",
      color: a ? "#f59e0b" : "#3b82f6",
      background: a ? "rgba(245,158,11,0.12)" : "rgba(59,130,246,0.12)",
      border: `1px solid ${a ? "#f59e0b55" : "#3b82f655"}` }}>
      {a ? "A" : "Z"}
    </span>
  );
}

function PositionRow({ symbol, qty, pnl, account, showAccount }) {
  const v = safeNum(pnl);
  const accent = v > 0 ? colors.profit : v < 0 ? colors.loss : colors.border.light;
  return (
    <div style={{ ...typography.bodySmall, ...typography.mono, marginBottom: spacing.xs,
      padding: `${spacing.xs}px ${spacing.sm}px`, background: colors.bg.secondary, borderRadius: 4,
      borderLeft: `3px solid ${accent}`, display: "flex", justifyContent: "space-between", alignItems: "center" }}>
      <span style={{ color: colors.text.secondary }}>{showAccount && <AccountBadge account={account} />}{symbol} × {qty}</span>
      <span style={pnlStyle(v)}>{fmtMoney(v)}</span>
    </div>
  );
}

const DAY_NAMES = ["Sunday","Monday","Tuesday","Wednesday","Thursday","Friday","Saturday"];
const MON_NAMES = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];

function getSessionLabel() {
  const now = new Date(); const dow = now.getDay();
  if (dow === 0 || dow === 6) return { label: "Weekend", color: colors.text.muted, bg: "rgba(100,116,139,0.12)" };
  if (isHoliday()) return { label: "Market holiday", color: colors.text.muted, bg: "rgba(100,116,139,0.12)" };   // ── UI_SAY_IT_20261225 ──
  const mins = now.getHours() * 60 + now.getMinutes();
  // ── CAS_2026 ── NFO closes 15:40 from 2026-08-03. The auction window is
  // surfaced as its own label: cash trading in F&O-underlying stocks has
  // stopped and the index is indicative, but options still trade to 15:40.
  if (mins < MARKET_START_MIN) return { label: "Pre-Market",  color: colors.warning,     bg: colors.warningBg };
  if (mins < CAS_START_MIN)    return { label: "Market Open", color: colors.success,     bg: colors.successBg };
  if (mins < FNO_END_MIN)      return { label: "Closing Auction", color: colors.warning, bg: colors.warningBg };
  return { label: "Market Closed", color: colors.text.muted, bg: "rgba(100,116,139,0.12)" };
}

function DashboardHeader({ indices }) {
  const [, look] = useState(0);
  useEffect(() => { const t = setInterval(() => look((n) => n + 1), 30000); return () => clearInterval(t); }, []);
  const session = getSessionLabel();   // ── UI_SAY_IT_20261225 ── worked out at every drawing: a holiday is known a moment after the page opens
  const now = new Date();
  const dateStr = `${DAY_NAMES[now.getDay()]}, ${now.getDate()} ${MON_NAMES[now.getMonth()]} ${now.getFullYear()}`;
  return (
    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: spacing.lg, flexWrap: "wrap", gap: spacing.sm }}>
      <div>
        <div style={{ ...typography.label, color: colors.text.muted, marginBottom: 3 }}>Dashboard</div>
        <h1 style={{ margin: 0, fontSize: 22, fontWeight: 700, color: colors.text.primary, lineHeight: 1.2 }}>{dateStr}</h1>
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: spacing.sm, flexWrap: "wrap" }}>
        <MarketBadge name="NIFTY"     data={indices.NIFTY}     />
        <MarketBadge name="BANKNIFTY" data={indices.BANKNIFTY} />
        <MarketBadge name="SENSEX"    data={indices.SENSEX}    />{/* ── SENSEX_TICKER_20261230 ── */}
        <span style={{ fontSize: 12, fontWeight: 600, padding: "5px 14px", borderRadius: 20,
          background: session.bg, color: session.color, border: `1px solid ${alpha(session.color, 25)}`, letterSpacing: "0.3px" }}>
          {session.label}
        </span>
      </div>
    </div>
  );
}

// ── DASH_MODERN_20260925 ── the pre-redesign page, kept byte-for-byte below;
// picked by Settings → App Settings → Dashboard layout = Legacy (and always on
// mobile). The default export at the bottom of this file is the switch.
function LegacyDashboard() {
  const isMobile = useIsMobile();
  const { isAdminUi } = useEntitlements();   // ── ACCOUNT_GUARD_20261224 ── strategy names in the Stop dialog
  const { ltpMap, indices, positions, positionsLoading } = useMarketData();
  // ACC2_D9: badge only when both accounts contribute rows; banner only when
  // the backend reports a configured account it could not read (fail-visible).
  const multiAccount = new Set(
    [...(positions.open || []), ...(positions.closed || [])].map((r) => r.account || "ZERODHA")
  ).size > 1;
  const positionsPartial = positions.partial === true;

  const [zerodha, setZerodha] = useState(null);
  const [backendHealth, setBackendHealth] = useState("BOOTING");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    async function loadFast() {
      try {
        const s = await getStatus();
        setBackendHealth(s?.backend === "UP" ? "UP" : "DOWN");
      } catch { setBackendHealth((prev) => (prev === "UP" ? "DOWN" : prev)); }
      try { setZerodha(await getZerodhaStatus()); } catch {}
    }
    loadFast(); setLoading(false);
    const t = setInterval(loadFast, 3000);
    return () => clearInterval(t);
  }, []);

  const trading = tradingWord(useHealth(), useTradingSwitch().on);   // ── UI_SAY_IT_20261225 ── the words of the header: this page said "Connected", "Engine Running" and "Trading"
  const broker = brokerWord("Zerodha", zerodha?.configured, zerodha?.connected, isMarketOpen());

  if (loading) {
    return (<><LoadingAnimations /><FullPageLoader message="Loading dashboard..." /></>);
  }

  return (
    <div style={{ padding: isMobile ? spacing.md : spacing.xxl, background: colors.bg.page,   // ── THEME_KOLAM_P2_20260906 ──
      color: colors.text.primary, minHeight: "100vh",
      fontFamily: "var(--c-font-ui)" }}>

      <div style={{ marginBottom: spacing.xxl }}>
        <DashboardHeader indices={indices} />
        <OffNotices compact={isMobile} style={{ marginBottom: spacing.md }} />   {/* ── UI_SAY_IT_20261225 ── */}
        <Card elevated style={{ padding: spacing.md }}>
          <div style={{ display: "flex", alignItems: "center", gap: isMobile ? spacing.sm : spacing.md, flexWrap: "wrap" }}>   {/* ── UI_SAY_IT_20261225 ── sm, short: one line on a phone */}
            <StatusBadge
              ok={zerodha !== null && broker.tone === "good"} warn={zerodha === null || broker.tone === "warn"} danger={zerodha !== null && broker.tone === "bad"}
              text={zerodha === null ? "Zerodha …" : broker.word}
              icon={zerodha === null ? "◐" : zerodha?.connected ? "●" : "○"} />
            {backendHealth !== "UP" && <StatusBadge warn={backendHealth === "BOOTING"} danger={backendHealth === "DOWN"}
              text={backendHealth === "BOOTING" ? "Starting …" : "No connection"} icon="⚡" />}
            {backendHealth === "UP" && <StatusBadge ok={trading.tone === "good"} warn={trading.tone !== "good"}
              text={trading.word} icon={trading.tone === "good" ? "▶" : "⏸"} />}   {/* not known without the app's backend */}
            <StopTrading isAdminUi={isAdminUi} short={isMobile} />   {/* ── ACCOUNT_GUARD_20261224 ── */}
          </div>
        </Card>
      </div>

      <div style={{ marginBottom: spacing.xxl }}>
        <StrategyHost ltpMap={ltpMap} />
      </div>

      <div>
        <h2 style={{ ...typography.headingLarge, color: colors.text.primary, marginBottom: spacing.md }}>
          Today's Performance
        </h2>
        <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr" : "repeat(auto-fit, minmax(300px, 1fr))", gap: spacing.md }}>
          {(() => {
            const { realised, unrealised, total } = positions.known ? positions.totals : { realised: null, unrealised: null, total: null };   // ── UI_SAY_IT_20261225 ── not read: a dash, not ₹0
            const isProfit = total > 0, isLoss = total < 0;
            const accent = isProfit ? colors.profit : isLoss ? colors.loss : colors.border.light;
            return (
              <div style={{ background: colors.bg.secondary, border: `1px solid ${colors.border.light}`,
                borderLeft: `3px solid ${accent}`, borderRadius: 8, boxShadow: "0 4px 6px -1px var(--c-shadow)", padding: spacing.lg }}>
                <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.md }}>Summary</div>
                {positionsLoading ? <CardSkeleton rows={3} /> : (
                  <div style={{ display: "flex", flexDirection: "column", gap: spacing.sm }}>
                    <PnLRow label="Realised" value={realised} />
                    <PnLRow label="Unrealised" value={unrealised} />
                    <div style={{ marginTop: spacing.sm, paddingTop: spacing.md, borderTop: `1px solid ${colors.border.dark}` }}>
                      <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.xs }}>Total P&L</div>
                      <div style={{ ...typography.mono, fontSize: 30, fontWeight: 700, ...pnlStyle(total), lineHeight: 1.1 }}>
                        {fmtMoney(total)}
                      </div>
                      {!!total && (
                        <div style={{ marginTop: spacing.sm, display: "inline-block", padding: "2px 10px", borderRadius: 12,
                          fontSize: 11, fontWeight: 600, background: isProfit ? colors.successBg : colors.dangerBg,
                          color: isProfit ? colors.profit : colors.loss, border: `1px solid ${alpha(accent, 19)}` }}>
                          {isProfit ? "▲ Profit" : "▼ Loss"} today
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>
            );
          })()}

          {positionsPartial && ( /* ACC2_D9 */
            <div style={{ padding: spacing.md, marginBottom: spacing.md, borderRadius: 8,
              background: colors.warningBg, border: `1px solid ${alpha(colors.warning, 33)}`,
              color: colors.warning, fontSize: 12, fontWeight: 600 }}>
              ⚠ Account 2 (Angel One) data unavailable — totals below cover Zerodha only.
            </div>
          )}
          <Card elevated style={{ padding: spacing.lg }}>
            <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.md }}>
              Open Positions
              {positions.open.length > 0 && (
                <span style={{ marginLeft: 8, fontSize: 10, padding: "1px 6px", borderRadius: 10, background: colors.warningBg, color: colors.warning }}>
                  {positions.open.length}
                </span>
              )}
            </div>
            {positionsLoading ? <CardSkeleton rows={3} /> : (
              <div style={{ maxHeight: 200, overflowY: "auto" }}>
                {positions.open.length === 0 ? <EmptyState icon="🔭" title={positions.known ? "No open positions" : "Not known until Zerodha can be read"} description="" />
                  : positions.open.map((p, i) => <PositionRow key={i} symbol={p.tradingsymbol} qty={p.quantity} pnl={p.pnl} account={p.account} showAccount={multiAccount} />)}
              </div>
            )}
          </Card>

          <Card elevated style={{ padding: spacing.lg }}>
            <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.md }}>
              Closed Positions
              {positions.closed.length > 0 && (
                <span style={{ marginLeft: 8, fontSize: 10, padding: "1px 6px", borderRadius: 10, background: colors.bg.tertiary, color: colors.text.muted }}>
                  {positions.closed.length}
                </span>
              )}
            </div>
            {positionsLoading ? <CardSkeleton rows={3} /> : (
              <div style={{ maxHeight: 200, overflowY: "auto" }}>
                {positions.closed.length === 0 ? <EmptyState icon="🔭" title={positions.known ? "No closed positions" : "Not known until Zerodha can be read"} description="" />
                  : positions.closed.map((p, i) => <PositionRow key={i} symbol={p.tradingsymbol} qty={p.day_buy_quantity} pnl={p.pnl} account={p.account} showAccount={multiAccount} />)}
              </div>
            )}
          </Card>
        </div>
      </div>

      {/* ── DASH_TIDY_20261126 ── the Debug tools live on Settings (admin) now */}
    </div>
  );
}
// ── THEME_PHASE2B_20260831 ── boxShadow rgba(0,0,0,x) → var(--c-shadow) (4)

// ── DASH_MODERN_20260925 BEGIN ── layout switch. Backend app settings are the
// source of truth (dashboard_layout: modern | legacy, default modern; see
// components/fleet/dashboardLayout.js).
// ── DASH_MODERN_MOBILE_20261007 ── the setting now applies on phones too
// (Modern has a compact layout: book cards, swipeable chart legend, a card
// list instead of the blotter table); Legacy stays one tap away in Settings.
export default function Dashboard() {
  const { settings, loading } = useAppSettings();
  if (loading) {
    return (<><LoadingAnimations /><FullPageLoader message="Loading dashboard..." /></>);
  }
  // ── TRADE_REPLAY_STREAM_20261017 ── both layouts get the (admin, desktop) replay launchers
  // ── DASH_CALM_20261117 ── modern = the redesigned page; classic = the previous Modern page
  const layout = normalizeLayout(settings?.dashboard_layout);
  if (layout === "modern") return <ReplayHostProvider><CalmDashboard /></ReplayHostProvider>;
  if (layout === "classic") return <ReplayHostProvider><ModernDashboard /></ReplayHostProvider>;   // ── DASH_MODERN_MOBILE_20261007 ── phones included
  return <ReplayHostProvider><LegacyDashboard /></ReplayHostProvider>;
}
// ── DASH_MODERN_20260925 END ──
