// frontend/src/pages/Analytics.jsx — ── UI_TRADES_20261225 ── (TD-359) Analytics: the live trades of every strategy, in the look it shares with
// Trades (components/trades/TradesView.jsx), and what they add up to: equity curve, breakdown, months and the month's statement; for an admin
// also slippage, trust and the gap risk. Live only: the route sends no paper trade, and the page would drop one.
import React, { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { getApiBase } from "../api/base";
import { colors } from "../tokens";
import { useToast } from "../components/ToastNotifications";
import { exportToCSV, generateFilename } from "../utils/export";
import { useEntitlements } from "../hooks/useEntitlements";
import { useIsMobile } from "../hooks/useIsMobile";
import { useStrategyVisibility, splitOthers } from "../hooks/useStrategyVisibility";   // ── OFF_HIDDEN_20261117 ── (TD-009)
import { count } from "../components/kit/format";
import TradesView, { useNames } from "../components/trades/TradesView";
import { endedWords, groupTrades } from "../components/trades/groupTrades";
import { periodWords } from "../components/trades/period";
import { useChoice, usePrices, useTradeRows } from "../components/trades/useTradeData";
import { BreakdownTab, EquityTab, MonthlyTab } from "../components/analytics/Charts";
import StatementPanel from "../components/analytics/StatementPanel"; // ── STATEMENT_20261224 ──
import SlippagePanel from "../components/analytics/SlippagePanel";   // ── SLIP_VIEW_20261031 ──
import TrustPanel from "../components/analytics/TrustPanel";         // ── TRUST_VIEW_20261217 ──
import GapRiskPanel from "../components/analytics/GapRiskPanel";     // ── GAP_RISK_20261218 ──
import TradeReplay from "../components/replay/TradeReplay";          // ── TRADE_REPLAY_LIVE_20261017 ──

// every strategy that can trade live, also those without a trade in the chosen dates; a new one is added here
const STRATEGIES = ["SCALP_V1", "SCALP_V3", "SCALP_V5", "IC_V1", "IC_V2", "IC_V4", "BB_V1", "BB_V2", "HA_V1", "TMA_V1", "TMA_V2", "VET_V1", "ORB_V1", "EMC_V1", "BRK_V1", "TSG_V1", "TSG_V2", "SNX_V1" /* ── SNX_V1_20261228 ── */, "BB_V3" /* ── BB3_LIVE_20261229 ── */];

async function readLive(range, picked) {
  const parts = await Promise.all((picked.length ? picked : [null]).map(async (sid) => {
    const p = new URLSearchParams();
    if (range.from) p.set("from_ts", String(range.from));
    if (range.to) p.set("to_ts", String(range.to));
    if (sid) p.set("strategy_id", sid);
    p.set("include_open", "true");
    p.set("day_by", "exit");     // ── STATEMENT_20261224 ── (DEF-247) closed trades by the day they closed
    p.set("open_now", "true");   // and every trade that is open, whatever day it was entered
    const res = await fetch(`${getApiBase()}/trades/history?${p}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const d = await res.json();
    return Array.isArray(d) ? d : [];
  }));
  const seen = new Set();
  return parts.flat().filter((t) => !t.trade_id || (!seen.has(t.trade_id) && seen.add(t.trade_id)));
}

const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** "17 Nov 26 at 09:18" in India, whatever the computer or the browser: the form the app's own reader of this file expects (backend/app/trust/trust_core.py, read_export) */
const stamp = (ts) => { if (!ts) return ""; const [d, t] = new Date((ts + 19800) * 1000).toISOString().split("T"), [y, m, n] = d.split("-"); return `${n} ${MON[m - 1]} ${y.slice(2)} at ${t.slice(0, 5)}`; };
const lasted = (a, b) => { if (!a || !b) return ""; const s = Math.max(0, b - a); return s < 60 ? `${s}s` : s < 3600 ? `${Math.floor(s / 60)}m` : `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`; };
/** one line per leg closed in the chosen dates, in the order the app stores them: the file adds up to the figures on the page */
function csvRows(trades, admin, nameOf) {
  return trades.flatMap((t) => t.legs).filter((l) => !l.open && l.inRange && l.gross != null).sort((a, b) => a.n - b.n).map((l) => ({
    Symbol: l.row.tradingsymbol || l.symbol, Strategy: admin ? l.sid : nameOf(l.sid).name,
    ...(admin && { Group: l.row.group_id || "", Leg: l.row.trade_class || "" }),   // a standard user's file holds what the page shows: no ids, no reason of a rule
    Side: l.type || "OTHER", Direction: l.short ? "SHORT" : "LONG", Entry: l.entry ?? "", Exit: l.exit ?? "", Qty: l.row.qty ?? "",
    PnL: l.gross, Charges: l.row.total_charges ?? "", "Net PnL": l.row.net_pnl ?? "", "Charges Est": l.row.charges_est ? "Y" : "",   // booked charges, or worked out when Charges Est = Y
    Reason: admin ? l.row.exit_reason ?? "" : endedWords(l.reason, false), "Entry Time": stamp(l.entryTs), "Exit Time": stamp(l.exitTs), Duration: lasted(l.entryTs, l.exitTs),
  }));
}

export default function Analytics() {
  const { allowsStrategy, loaded: entLoaded, isAdminUi } = useEntitlements(), admin = entLoaded && isAdminUi, nameOf = useNames(admin);   // rules, ids and the replay only once the licence says admin
  const toast = useToast(), mob = useIsMobile(980), offVis = useStrategyVisibility();
  const choice = useChoice(), { period, range, picked } = choice, prices = usePrices(2_000);
  const data = useTradeRows(`${range.from}|${range.to}|${picked.join()}`, () => readLive(range, picked), period === "today" ? 10_000 : 60_000);
  const [activeTab, setActiveTab] = useState("trades"), [month, setMonth] = useState(""), [replay, setReplay] = useState(null);   // the statement's month is kept here: its tab may close and open again

  const trades = useMemo(() => data.rows && groupTrades(data.rows, { book: "LIVE" }).filter((t) => t.listed), [data.rows]);
  const [list, others] = useMemo(() => splitOthers(STRATEGIES.filter((sid) => allowsStrategy(sid)).map((sid) => ({ sid, ...nameOf(sid) })).sort((a, b) => a.name.localeCompare(b.name)), offVis.isHidden, (o) => o.sid),
    [allowsStrategy, nameOf, offVis.hidden]);   // isHidden reads hidden

  const saveCsv = (found) => {
    const rows = csvRows(found, admin, nameOf);
    if (!rows.length) { toast.warning("No Data", "No closed trades to export"); return; }
    exportToCSV(rows, generateFilename("analytics_export", "csv"));
    toast.success("Exported", `${count(rows.length, "leg")} downloaded`);
  };
  // ── TRADE_REPLAY_LIVE_20261017 ── a replay shows the whole trade, so earlier / later walk trade by trade, oldest first
  const openReplay = (t, found) => setReplay({ key: t.legs[0].id, keys: [...found].sort((a, b) => a.openedTs - b.openedTs).map((x) => x.legs[0].id) });
  const on = periodWords(period) ? ` ${periodWords(period)}` : "";
  // [id, label, own]: own = the tab has dates and a file of its own
  const tabs = [["trades", "Trades"], ["overview", "Equity curve"], ["breakdown", "Breakdown"], ["monthly", "Monthly"],
    ["statement", "Statement", true],   // ── STATEMENT_20261224 ── (TD-345) every licence: its own trades, code names only
    ...(entLoaded && isAdminUi ? [["slippage", "Slippage", true]] : []),   // ── SLIP_VIEW_20261031 ── ── SLIP_SOURCE_20261217 ── admin only
    ...(entLoaded && isAdminUi ? [["trust", "Trust", true]] : []),         // ── TRUST_VIEW_20261217 ── admin only, fail-closed
    ...(entLoaded && isAdminUi ? [["gaprisk", "Gap risk", true]] : [])];   // ── GAP_RISK_20261218 ── admin only, fail-closed
  return (
    <>
      <TradesView book="LIVE" title="Analytics" where={<>Live trades only. <Link to="/paper-trades" style={{ color: colors.primary, textDecoration: "none" }}>Paper trades are on Trades</Link></>}
        choice={choice} data={data} trades={trades} prices={prices} strategies={list} others={others} admin={admin} onCsv={saveCsv} onReplay={admin ? openReplay : null}
        tabs={tabs} tab={activeTab} onTab={setActiveTab}
        note="A closed trade counts on the day it closed, as on the Dashboard. Open trades stand first, whatever day they were opened.">
        {(found) => <>
          {activeTab === "overview" && <EquityTab trades={found} on={on} mob={mob} />}
          {activeTab === "breakdown" && <BreakdownTab trades={found} on={on} mob={mob} />}
          {activeTab === "monthly" && <MonthlyTab trades={found} on={on} mob={mob} />}
          {activeTab === "statement" && <StatementPanel book="LIVE" month={month} setMonth={setMonth} />}
          {/* ── SLIP_VIEW_20261031 ── live fills vs the LTP when each order was sent */}
          {activeTab === "slippage" && entLoaded && isAdminUi && <SlippagePanel />}
          {/* ── TRUST_VIEW_20261217 ── LIVE against the backtest: slippage and the gap (admin only) */}
          {activeTab === "trust" && entLoaded && isAdminUi && <TrustPanel />}
          {/* ── GAP_RISK_20261218 ── what the open positions lose on an overnight gap (admin only) */}
          {activeTab === "gaprisk" && entLoaded && isAdminUi && <GapRiskPanel />}
        </>}
      </TradesView>
      {admin && replay && (
        <TradeReplay runId="live:analytics" tradeId={replay.key} navKeys={replay.keys} sourceLabel="Analytics"
          fetchUrl={(k) => `${getApiBase()}/api/replay/trade?scope=analytics&key=${encodeURIComponent(k)}`} onClose={() => setReplay(null)} />
      )}
    </>
  );
}
