// frontend/src/strategies/tma2/TMA2Panel.jsx
//
// ── TMA_V2 dashboard panel ── (TMAPanel conventions, 2026-08-19)
// Four-EMA STACK (13/55/89/144 @5m spot) credit spread: SHORT the
// trend-opposite side + far-OTM hedge. ONE position at a time in EITHER
// direction (E1 bearish stack / E2 bullish stack share a single slot).
// Live is SELL-spread only; the crossover exit is always ON at EMA13×EMA55. Open-group card shows the SELL leg's progress bars
// (premium falling toward TP = green; rising toward SL = red) plus the
// hedge line and combined live spread P&L from the shared ltpMap.
// "Today" numbers are EXIT-timestamp based and the open list ignores entry
// day entirely (positional carries must show) — the lifetime-totals-
// mislabeled-as-today bug family starts with entry-day filters; not here.
// Engine-health strip surfaces the signal engine's frozen flag and the
// manager's disabled flag — silent failure is the enemy.

import { useEffect, useState } from "react";
import { getApiBase } from "../../api/base";
import { colors, spacing, typography, pnlStyle } from "../../tokens";
import { useEntitlements } from "../../hooks/useEntitlements";   // ── UI_MASK ──
import { stratName } from "../displayNames";                      // ── UI_MASK ──
import BrokerChip from "../../components/BrokerChip"; // ACC2_W3
import ClosedRecent, { groupSpreadLegs } from "../../components/ClosedRecent";   // ── CLOSED_RECENT_20260921 ──

const ACCENT = "#c084fc";   // ── TMA_V2 ── purple-400 (TMA_V1 keeps violet-500)

function normalizeSymbol(sym) {
  if (!sym) return sym;
  return sym.replace(/\s+/g, "").toUpperCase();
}
function fmt(v, dec = 2) {
  if (v == null || isNaN(v)) return "—";
  return Number(v).toFixed(dec);
}
function fmtInr(v) {
  if (v == null) return "—";
  const a = Math.abs(Math.round(v));
  return `${v < 0 ? "−" : ""}₹${a.toLocaleString("en-IN")}`;
}
// TMA is positional-capable: a leg can enter Monday and exit Wednesday, so a
// bare "10:21" is ambiguous (2026-07-21). Same-day stamps stay time-only;
// anything from another day carries "20 Jul · 10:21".
function fmtTs(e) {
  if (!e) return "—";
  const d = new Date(e * 1000);
  const opts = { timeZone: "Asia/Kolkata" };
  const t = d.toLocaleTimeString("en-IN",
    { hour: "2-digit", minute: "2-digit", hour12: false, ...opts });
  const dayOf = (x) => x.toLocaleDateString("en-IN",
    { day: "2-digit", month: "short", ...opts });
  if (dayOf(d) === dayOf(new Date())) return t;
  return `${dayOf(d)} · ${t}`;
}
const clampPct = (p) => Math.max(0, Math.min(100, p));

/* Premium falling from entry toward TP (short — falling is good). */
function TargetBar({ from, to, cur }) {
  const has = cur != null && from != null && to != null && from !== to;
  const pct = has ? clampPct(((from - cur) / (from - to)) * 100) : 0;
  return (
    <div style={{ marginTop: 8 }}>
      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10, marginBottom: 3 }}>
        <span style={{ color: colors.text.muted }}>Sold premium (short — falling is good) · entry {fmt(from)}</span>
        <span style={{ color: colors.profit, fontWeight: 700 }}>TP {fmt(to)}</span>
      </div>
      <div style={{ height: 5, background: colors.bg.tertiary, borderRadius: 3, overflow: "hidden" }}>
        <div style={{ height: "100%", width: `${pct}%`, background: colors.profit, borderRadius: 3, transition: "width 0.5s ease" }} />
      </div>
      <div style={{ fontSize: 10, color: colors.text.tertiary, marginTop: 3 }}>
        {has ? `${Math.round(pct)}% toward TP` : "live LTP unavailable — levels only"}
      </div>
    </div>
  );
}

/* Premium rising from entry toward SL — fills red as danger approaches. */
function RiskBar({ from, to, cur }) {
  const has = cur != null && from != null && to != null && from !== to;
  const pct = has ? clampPct(((cur - from) / (to - from)) * 100) : 0;
  return (
    <div style={{ marginTop: 8 }}>
      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10, marginBottom: 3 }}>
        <span style={{ color: colors.text.muted }}>Sold premium vs stop · entry {fmt(from)}</span>
        <span style={{ color: colors.loss, fontWeight: 700 }}>SL {fmt(to)}</span>
      </div>
      <div style={{ height: 5, background: colors.bg.tertiary, borderRadius: 3, overflow: "hidden" }}>
        <div style={{ height: "100%", width: `${pct}%`, background: colors.loss, borderRadius: 3, transition: "width 0.5s ease" }} />
      </div>
      <div style={{ fontSize: 10, color: colors.text.tertiary, marginTop: 3 }}>
        {has ? `${Math.round(pct)}% of the way to the stop (GTT-guarded when LIVE)` : "live LTP unavailable — levels only"}
      </div>
    </div>
  );
}

function LiveStat({ label, children, big }) {
  return (
    <div>
      <div style={{ fontSize: 9, color: colors.text.muted, textTransform: "uppercase", letterSpacing: "0.5px" }}>{label}</div>
      <div style={{ fontSize: big ? 20 : 14, fontWeight: 700, ...typography.mono }}>{children}</div>
    </div>
  );
}

function OpenGroupCard({ group, ltpMap, showParams = true }) {   // ── UI_MASK ──
  const sell = group.sell || {};
  const hedge = group.hedge || {};
  const sellLtp = ltpMap?.[normalizeSymbol(sell.symbol)] ?? null;
  const hedgeLtp = ltpMap?.[normalizeSymbol(hedge.symbol)] ?? null;
  const sellPnl = sellLtp != null ? (sell.entry - sellLtp) * (sell.qty || 0) : null;
  const hedgePnl = hedgeLtp != null ? (hedgeLtp - hedge.entry) * (hedge.qty || 0) : null;
  const spreadPnl = sellPnl != null ? sellPnl + (hedgePnl || 0) : null;
  const card = { background: colors.bg.secondary, border: `1px solid ${colors.border.light}`, borderLeft: `3px solid ${ACCENT}`, borderRadius: 8, padding: spacing.lg };
  return (
    <div style={card}>
      <div style={{ ...typography.label, color: colors.text.muted, fontSize: 11, marginBottom: 10 }}>
        OPEN SPREAD — LIVE PROGRESS
        <span style={{ marginLeft: 8, color: colors.text.tertiary, textTransform: "none", letterSpacing: 0 }}>
          {/* ── UI_MASK ── trend side reveals the signal — admin only */}
          {/* ── UI_SAY_IT_20261225 ── (TD-356) the holding rule and the stop order are the admin's; a missing order is said to everybody */}
          {showParams ? `trend ${group.trend_side} · ${group.trade_mode} · ` : ""}expiry {group.expiry || "—"}
          {group.mode === "LIVE" && "gtt_id" in sell && showParams && (sell.gtt_id
            ? ` · SL GTT #${sell.gtt_id}`
            : " · ⚠ NO SL GTT — app-monitored SL only")}
          {group.mode === "LIVE" && !showParams && !(sell.gtt_id || sell.guarded) && " · ⚠ No order at the broker guards this position, only the app"}
        </span>
      </div>
      <div style={{ display: "flex", gap: spacing.xl, alignItems: "baseline", flexWrap: "wrap" }}>
        <b style={{ ...typography.mono, fontSize: 14 }}>{sell.symbol}</b>
        <span style={{ fontSize: 10, fontWeight: 700, padding: "1px 6px", borderRadius: 4, background: colors.lossBg, color: colors.loss }}>
          SHORT · qty {sell.qty}
        </span>
        <LiveStat label="Entry">{fmt(sell.entry)}</LiveStat>
        <LiveStat label="Live LTP" big>{fmt(sellLtp)}</LiveStat>
        <LiveStat label="Spread P&L" big>
          <span style={pnlStyle(spreadPnl ?? 0)}>{spreadPnl != null ? fmtInr(spreadPnl) : "—"}</span>
        </LiveStat>
      </div>
      {/* ── UI_MASK ── TP/SL bars expose the sizing — admin only */}
      {showParams && sell.tp != null && <TargetBar from={sell.entry} to={sell.tp} cur={sellLtp} />}
      {showParams && sell.sl != null && <RiskBar from={sell.entry} to={sell.sl} cur={sellLtp} />}
      <div style={{ marginTop: 10, paddingTop: 8, borderTop: `1px solid ${colors.border.dark}`, display: "flex", gap: spacing.xl, alignItems: "baseline", flexWrap: "wrap" }}>
        <b style={{ ...typography.mono, fontSize: 13 }}>{hedge.symbol}</b>
        <span style={{ fontSize: 10, fontWeight: 700, padding: "1px 6px", borderRadius: 4, background: colors.successBg, color: colors.success }}>
          {showParams ? "HEDGE LONG" : "LONG"} · qty {hedge.qty}{showParams && hedge.fallback ? " · cheapest-real FB" : ""}
        </span>
        <LiveStat label="Entry">{fmt(hedge.entry)}</LiveStat>
        <LiveStat label="Live LTP">{fmt(hedgeLtp)}</LiveStat>
        <LiveStat label={showParams ? "Hedge P&L" : "P&L"}>
          <span style={pnlStyle(hedgePnl ?? 0)}>{hedgePnl != null ? fmtInr(hedgePnl) : "—"}</span>
        </LiveStat>
      </div>
    </div>
  );
}

export default function TMA2Panel({ ltpMap = {} }) {
  // ── UI_MASK ── UI_SAY_IT_20261225 (TD-356): the plain view until the licence is read, so no rule flashes up
  const { isAdminUi: showParams } = useEntitlements();
  const [mode, setMode] = useState(null);
  const [trades, setTrades] = useState([]);
  const [status, setStatus] = useState({});
  const [err, setErr] = useState(null);

  useEffect(() => {
    let stop = false;
    async function tick() {
      try {
        const [tr, st] = await Promise.all([
          fetch(`${getApiBase()}/api/tma2/trades?limit=100`).then((r) => r.json()),
          fetch(`${getApiBase()}/api/tma2/status`).then((r) => r.json()),
        ]);
        if (!stop) { setTrades(tr.trades || []); setStatus(st || {}); setErr(tr.error || null); }
      } catch (e) { if (!stop) setErr(String(e.message || e)); }
    }
    async function cfg() {
      try {
        const r = await fetch(`${getApiBase()}/api/strategy-config/TMA_V2`);
        const d = await r.json();
        if (!stop) setMode((d.trade_execution_mode || "PAPER").toUpperCase());
      } catch { /* ignore */ }
    }
    // mode badge tracks Settings live (dynamic mode) — polls with the trades
    cfg(); tick();
    const t = setInterval(() => { tick(); cfg(); }, 5000);
    return () => { stop = true; clearInterval(t); };
  }, []);

  // OPEN ignores entry day (positional carries must show); "today" is by
  // EXIT day — that's what "Net today" honestly means. Compared as IST
  // calendar dates: the old epoch-minus-6h window silently swept in
  // yesterday's late exits (2026-07-21).
  const istDate = (ms) => new Date(ms).toLocaleDateString("en-IN",
    { day: "2-digit", month: "2-digit", year: "numeric", timeZone: "Asia/Kolkata" });
  const todayIst = istDate(Date.now());
  const open = trades.filter((t) => t.status === "OPEN");
  // ── TMA2_WEEKEND_KICKER_20261214 ── open rows nobody holds: a spread leg with no group, a kicker row with no kicker
  // ── UI_SAY_IT_20261225 ── (TD-356) a standard licence's rows carry no condition: match them by position instead
  const held = [status.group, status.second_leg].filter(Boolean).map((p) => p.group_id);
  const orphan = open.filter((t) => ("condition" in t ? (t.condition === "WK" ? !status.kicker : !status.group) : !held.includes(t.group_id)));
  const closedToday = trades.filter((t) => t.status === "CLOSED"
    && t.exit_ts && istDate(t.exit_ts * 1000) === todayIst);
  const netToday = closedToday.reduce((a, t) => a + (t.net_pnl || 0), 0);
  // ── CLOSED_RECENT_20260921 ── one entry per SPREAD (closed only when every
  // leg is); replaces the per-leg "open + closed-today" list. netToday stays
  // the exact per-leg sum above.
  const closedGroups = groupSpreadLegs(trades);
  const closedTodayN = closedGroups.filter((g) => g.today).length;
  const sigEng = status.signal_engine || {};

  const card = { background: colors.bg.secondary, border: `1px solid ${colors.border.light}`, borderRadius: 8, padding: spacing.lg };
  const label = { ...typography.label, color: colors.text.muted, fontSize: 11 };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: spacing.lg }}>
      <div style={{ ...card, borderLeft: `3px solid ${ACCENT}`, display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
        <div>
          <div style={{ fontSize: 16, fontWeight: 700, color: colors.text.primary }}>
            {showParams ? "TMA V2" : stratName("TMA_V2", false)}   {/* ── UI_MASK ── */}
            <span style={{ marginLeft: 10, fontSize: 10, fontWeight: 700, padding: "2px 8px", borderRadius: 4,
              background: mode === "LIVE" ? colors.lossBg : colors.successBg,
              color: mode === "LIVE" ? colors.loss : colors.success }}>
              {mode || "…"}
            </span>
            <span style={{ marginLeft: 8, verticalAlign: "middle" }}>
              <BrokerChip strategyId="TMA_V2" /> {/* ACC2_W3 */}
            </span>
          </div>
          <div style={{ fontSize: 11, color: colors.text.muted, marginTop: 3 }}>
            {/* ── UI_MASK ── the admin subtitle is the full recipe */}
            {showParams
              ? "EMA 13/55/89/144 STACK @5m spot · credit spread — SELLS opposite the trend + far-OTM hedge · SL/TP/XOVER(13×55) on the sold premium · one position at a time"
              : "NIFTY weekly options"}
          </div>
        </div>
        <div style={{ display: "flex", gap: spacing.xl }}>
          <div><div style={label}>Open legs</div><div style={{ fontSize: 20, fontWeight: 700 }}>{open.length}</div></div>
          <div><div style={label}>Closed today</div><div style={{ fontSize: 20, fontWeight: 700 }}>{closedTodayN}</div></div>
          <div><div style={label}>Closed today · net{/* ── FLEET_TODAY_STRIP_20261015 ── */}</div><div style={{ fontSize: 20, fontWeight: 700, ...typography.mono, ...pnlStyle(netToday) }}>{fmtInr(netToday)}</div></div>
        </div>
      </div>

      {err && <div style={{ ...card, color: colors.loss, fontSize: 12 }}>API error: {err}</div>}
      {status.disabled && (
        <div style={{ ...card, color: colors.loss, fontSize: 12, fontWeight: 700 }}>
          {showParams
            ? "⚠ TMA2 manager DISABLED (boot reconciliation mismatch) — resolve manually and restart the app."
            : "⚠ This strategy is switched off: what the app has on its book and what the broker holds do not match. Check your positions at the broker, then restart the app."}
        </div>
      )}
      {sigEng.frozen && (
        <div style={{ ...card, color: colors.loss, fontSize: 12, fontWeight: 700 }}>
          {showParams
            ? <>⚠ Signal engine FROZEN ({sigEng.freeze_reason || "prefix instability"}) — no new TMA2 entries today.</>
            : "⚠ No new entries today — strategy paused by a safety check."}   {/* ── UI_MASK ── */}
        </div>
      )}

      {status.group && <OpenGroupCard group={status.group} ltpMap={ltpMap} showParams={showParams} />}
      {/* ── TMA2_WEEKEND_KICKER_20261214 ── the weekend kicker's long (TD-216) */}
      {(status.kicker || status.second_leg) && (() => {
        const k = status.kicker || status.second_leg;   // ── UI_SAY_IT_20261225 ── the plain name in a standard licence's answer
        const kLtp = ltpMap?.[normalizeSymbol(k.symbol)] ?? null;
        const kPnl = kLtp != null ? (kLtp - k.entry) * (k.qty || 0) : null;
        return (
          <div style={{ ...card, fontSize: 12, display: "flex", gap: spacing.xl, alignItems: "baseline", flexWrap: "wrap" }}>
            <span style={label}>{showParams ? "Weekend kicker" : "Second position"}</span>
            <b style={{ ...typography.mono, fontSize: 13 }}>{k.symbol}</b>
            <span style={{ fontSize: 10, fontWeight: 700, padding: "1px 6px", borderRadius: 4, background: colors.successBg, color: colors.success }}>
              LONG · qty {k.qty} · {k.mode}
            </span>
            <span style={{ color: colors.text.secondary }}>entry {k.entry != null ? Number(k.entry).toFixed(2) : "—"} · {fmtTs(k.entry_ts)}</span>
            <span style={{ color: colors.text.secondary }}>LTP {kLtp != null ? Number(kLtp).toFixed(2) : "—"}</span>
            <span style={pnlStyle(kPnl ?? 0)}>{kPnl != null ? fmtInr(kPnl) : "—"}</span>
            {showParams && <span style={{ color: colors.text.tertiary }}>no stop · sold at 09:20 on the next trading day</span>}
          </div>
        );
      })()}
      {showParams && status.kicker_pending && (
        <div style={{ ...card, fontSize: 12, color: colors.text.tertiary }}>
          Weekend kicker pending fill at {fmtTs(status.kicker_pending.fill_ts + 60)}: BUY {status.kicker_pending.symbol}
        </div>
      )}
      {showParams && status.pending && (
        <div style={{ ...card, fontSize: 12, color: colors.text.tertiary }}>
          Entry pending fill at {fmtTs(status.pending.fill_ts + 60)}: SELL {status.pending.sell} + BUY {status.pending.hedge}
        </div>
      )}

      {/* ── CLOSED_RECENT_20260921 ── open legs the manager does not hold: the
          spread card above is drawn from the MANAGER's group, so an OPEN row
          in the book with no group (loop not up / still booting / disabled)
          used to be visible only in the old mixed table. Say it loudly. */}
      {orphan.length > 0 && (
        <div style={{ ...card, fontSize: 12, borderColor: colors.loss }}>
          <b style={{ color: colors.loss }}>⚠ {orphan.length} open leg{orphan.length === 1 ? "" : "s"} on the book, but the manager holds no position</b>
          <span style={{ color: colors.text.secondary }}> — the loop is not up (booting, waiting for the broker session, or disabled). Nothing is managing these until it starts.</span>
          <div style={{ marginTop: 6, ...typography.mono, color: colors.text.tertiary }}>
            {orphan.map((t) => `${t.condition === "WK" && showParams ? "KICKER" : t.direction === "SELL" ? "SHORT" : showParams ? "HEDGE" : "LONG"} ${t.tradingsymbol} @ ${t.entry_price?.toFixed(2)} · ${fmtTs(t.entry_ts)}`).join("   ·   ")}
          </div>
        </div>
      )}

      {/* ── CLOSED_RECENT_20260921 ── one row per SPREAD (hedge folded into net),
          today's exits + the recent tail — VET panel v2 parity. */}
      <ClosedRecent
        groups={closedGroups}
        todayNet={netToday}
        showParams={showParams}
        sizeLabel="Qty"
        entryLabel="Sold @"
        exitLabel="Covered @"
        emptyText={showParams
          ? `No closed spreads yet — signals fire at 5m boundaries inside the entry window${sigEng.candles != null ? ` · engine fed ${sigEng.candles} candles, ${sigEng.signals_emitted || 0} signals` : ""}.`
          : "No closed positions yet."}
      />
    </div>
  );
}