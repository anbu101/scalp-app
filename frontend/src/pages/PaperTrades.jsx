// frontend/src/pages/PaperTrades.jsx — ── UI_TRADES_20261225 ── (TD-359) Trades: the paper trades of every strategy, in the look it shares with
// Analytics (components/trades/TradesView.jsx). Paper only: the paper table also holds the LIVE rows of Outrider, Ember and Breaker, the route
// marks them, and Analytics shows them. (The other readers of the route want them, so it still sends them.)
import React, { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { getApiBase } from "../api/base";
import { colors } from "../tokens";
import { useToast } from "../components/ToastNotifications";
import { exportToCSV, generateFilename } from "../utils/export";
import { useEntitlements } from "../hooks/useEntitlements";
import { useIsMobile } from "../hooks/useIsMobile";
import { useStrategyVisibility, splitOthers } from "../hooks/useStrategyVisibility";   // ── OFF_HIDDEN_20261117 ── (TD-009)
import { Button } from "../components/kit/ui";
import { count } from "../components/kit/format";
import TradesView, { useNames } from "../components/trades/TradesView";
import StrategyCompare from "../components/trades/StrategyCompare";
import { canonSid, endedWords, groupTrades } from "../components/trades/groupTrades";
import { useChoice, usePrices, useTradeRows } from "../components/trades/useTradeData";
import StatementPanel from "../components/analytics/StatementPanel";
import TradeReplay from "../components/replay/TradeReplay";   // ── TRADE_REPLAY_LIVE_20261017 ──
import LiveSizer from "../components/LiveSizer";              // ── LIVE_SIZER_20261024 ── suggest-only lot sizer
import MarginLog from "../components/MarginLog";              // ── MARGIN_LOG_20261016 ──

/* ─────────────────────────────────────────────
   NSE Index Options charges (Zerodha)
   LOCKED v4 — verified against https://zerodha.com/charges/ on 06-Jun-2026
   (F&O – Options, NSE column)

   MUST stay identical to backend zerodha_charges.py:
     - STT sell        0.0015      (0.15% of SELL-LEG premium, post 01-Apr-2026)
     - Exchange (txn)  0.0003553   (NSE options 0.03553% of premium turnover)
     - SEBI            0.000001    (₹10 / crore)
     - Stamp (buy)     0.00003     (0.003% of buy premium)
     - GST             0.18 × (brokerage + exchange + SEBI)
     - Brokerage       ₹40         (₹20 × 2)

   DIRECTION (v4): STT is on the SELL leg of the round trip.
     - LONG  (buyer:  BB, BB V2, HA)   -> sells to close -> STT on exit_price
     - SHORT (seller: SCALP V1/V2)     -> sold first     -> STT on entry_price
   Exchange / SEBI / GST are turnover-based and direction-neutral; stamp duty is on the BUY leg (SHORT: exit_price).
───────────────────────────────────────────── */
const ZCHARGES = {
  BROKERAGE: 40,        // ₹20 × 2
  STT_SELL:  0.0015,    // sell-leg premium
  EXCHANGE:  0.0003553, // turnover (buy + sell premium)
  EXCHANGE_BSE: 0.000325, // ── SNX_V1_20261228 ── the same for a Sensex option (BSE: 0.0325%)
  SEBI:      0.000001,  // turnover
  STAMP:     0.00003,   // buy premium
  GST:       0.18,      // on (brokerage + exchange + SEBI)
};

// direction: "SHORT" => STT on entry leg; anything else ("LONG"/undefined) => STT on exit leg.
function calcCharges(entryPrice, exitPrice, qty, direction = "LONG", bse = false) {   // ── SNX_V1_20261228 ── bse
  if (!entryPrice || !exitPrice || !qty) return 0;
  const buyVal   = entryPrice * qty;
  const sellVal  = exitPrice  * qty;
  const turnover = buyVal + sellVal;

  // STT on the sell leg: SHORT sold at entry, LONG sells at exit.
  const sttLegVal = (direction === "SHORT" ? entryPrice : exitPrice) * qty;

  const brokerage      = ZCHARGES.BROKERAGE;
  const stt            = ZCHARGES.STT_SELL * sttLegVal;
  const exchangeCharge = (bse ? ZCHARGES.EXCHANGE_BSE : ZCHARGES.EXCHANGE) * turnover;
  const sebi           = ZCHARGES.SEBI     * turnover;
  const stampDuty      = ZCHARGES.STAMP    * (direction === "SHORT" ? sellVal : buyVal);   // ── CHARGES_OPEN_LEGS_20261231 ── (DEF-418) on the purchase
  const gst            = ZCHARGES.GST * (brokerage + exchangeCharge + sebi);

  return Math.round(
    (brokerage + stt + exchangeCharge + sebi + stampDuty + gst) * 100
  ) / 100;
}

const chargesOf = (r, times) => calcCharges(r.entry_price, r.exit_price, (r.qty || 1) * times, "LONG", /^SENSEX/i.test(String(r.symbol || "").trim()));   // as this page always did: the formula of a bought option

async function readPaper() {
  const res = await fetch(`${getApiBase()}/paper_trades`);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const d = await res.json(), paper = (rows) => (Array.isArray(rows) ? rows.filter((r) => String(r?.trade_mode || "PAPER").toUpperCase() !== "LIVE") : []);
  return [...paper(d?.open), ...paper(d?.closed)];
}

const FILE_NAME = { BB_V1: "BB", HA_V1: "HA" };             // the file's own names since the first export
/** "17/11/2026, 09:16:00" in India, whatever the computer's zone */
const stamp = (ts) => { if (!ts) return ""; const [d, t] = new Date((ts + 19800) * 1000).toISOString().split("T"), [y, m, n] = d.split("-"); return `${n}/${m}/${y}, ${t.slice(0, 8)}`; };
/** one line per leg: the open ones and those closed in the chosen dates, so the file adds up to the figures on the page */
function csvRows(trades, admin, nameOf) {
  return trades.flatMap((t) => t.legs.filter((l) => l.open || l.inRange).map((l) => ({
    "Strategy": admin ? FILE_NAME[l.sid] || l.sid.replace(/_/g, " ") : nameOf(l.sid).name, "Symbol": l.symbol, "Side": l.row.side || l.type,
    "Entry Time": stamp(l.entryTs), "Entry Price": l.entry ?? "",
    ...(admin && { "SL": l.sl === null ? "" : l.indexStop ? `index ${l.sl}` : l.sl, "TP": l.tp ?? "" }),   // a standard user's file holds what the page shows
    "Exit Time": stamp(l.exitTs), "Exit Price": l.exit || "", "Exit Reason": !l.reason ? "" : admin ? l.row.exit_reason : endedWords(l.reason, false),
    "Actual Lots": l.lots ?? "", "Sim Multiplier": l.times, "Qty": l.row.qty ?? "",
    "Gross P/L": l.gross ?? "", "Charges": l.charges ? `-${l.charges.toFixed(2)}` : "", "Net P/L": l.gross == null ? "" : Number((l.gross - (l.charges || 0)).toFixed(2)), "State": l.open ? "OPEN" : "CLOSED",
  })));
}

export default function PaperTrades() {
  const { loaded, isAdminUi } = useEntitlements(), admin = loaded && isAdminUi, nameOf = useNames(admin);   // rules, ids and the replay only once the licence says admin
  const toast = useToast(), mob = useIsMobile(), offVis = useStrategyVisibility();
  const choice = useChoice(), { range, picked } = choice, data = useTradeRows("paper", readPaper, 10_000), prices = usePrices(3_000);
  const [tab, setTab] = useState("trades"), [month, setMonth] = useState(""), [lots, setLots] = useState(1), [replay, setReplay] = useState(null);

  useEffect(() => { if (data.failed) toast.error("Load Failed", "Could not load paper trades"); }, [data.failed, toast]);   // one message per outage, not one per try

  const all = useMemo(() => data.rows && groupTrades(data.rows, { book: "PAPER", from: range.from, to: range.to, chargesOf, times: (r) => (canonSid(r.strategy_name) === "SCALP_V1" ? lots : 1) }).filter((t) => t.listed),
    [data.rows, range, lots]);
  const trades = useMemo(() => (all && picked.length ? all.filter((t) => picked.includes(t.sid)) : all), [all, picked]);
  const sids = useMemo(() => [...new Set((data.rows || []).map((r) => canonSid(r.strategy_name)).filter(Boolean))], [data.rows]);
  const [list, others] = useMemo(() => {
    const n = {};
    for (const t of all || []) n[t.sid] = (n[t.sid] || 0) + 1;
    return splitOthers(sids.map((sid) => ({ sid, ...nameOf(sid), count: n[sid] || 0 })).sort((a, b) => a.name.localeCompare(b.name)), offVis.isHidden, (o) => o.sid);
  }, [sids, all, nameOf, offVis.hidden]);   // isHidden reads hidden

  const saveCsv = (found) => {
    const rows = csvRows(found, admin, nameOf);
    if (!rows.length) { toast.warning("No Data", "No trades to export"); return; }
    exportToCSV(rows, generateFilename("paper_trades", "csv"));
    toast.success("Export Complete", `${count(rows.length, "leg")} exported`);
  };
  // ── TRADE_REPLAY_LIVE_20261017 ── a replay shows the whole trade, so earlier / later walk trade by trade, oldest first
  const openReplay = (t, found) => setReplay({ key: t.legs[0].id, keys: [...found].sort((a, b) => a.openedTs - b.openedTs).map((x) => x.legs[0].id) });

  const simulate = sids.includes("SCALP_V1") && (!picked.length || picked.includes("SCALP_V1")) && (
    <div data-testid="lots-times" style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", fontSize: 13, color: colors.text.tertiary }}>
      Show {nameOf("SCALP_V1").name} with
      <Button big={mob} disabled={lots <= 1} aria-label="Fewer" onClick={() => setLots(lots - 1)} style={{ minHeight: mob ? 44 : 28, padding: "0 10px" }}>−</Button>
      <b style={{ color: colors.text.primary, minWidth: 14, textAlign: "center" }}>{lots}</b>
      <Button big={mob} disabled={lots >= 10} aria-label="More" onClick={() => setLots(lots + 1)} style={{ minHeight: mob ? 44 : 28, padding: "0 10px" }}>+</Button>
      times its lots
    </div>
  );
  return (
    <>
      <TradesView book="PAPER" title="Trades" where={<>Paper trades only. <Link to="/analytics" style={{ color: colors.primary, textDecoration: "none" }}>Live trades are in Analytics</Link></>}
        choice={choice} data={data} trades={trades} prices={prices} strategies={list} others={others} total={all?.length} admin={admin} onCsv={saveCsv} onReplay={admin ? openReplay : null}
        tabs={[["trades", "Trades"], ["statement", "Statement", true]]} tab={tab} onTab={setTab}
        note="A closed trade counts on the day it closed, as on the Dashboard. Open trades stand first, whatever day they were opened."
        above={(found) => <>{simulate}{picked.length > 1 && <StrategyCompare trades={found} picked={picked} nameOf={nameOf} mob={mob} />}</>}
        below={<><LiveSizer /><MarginLog /></>}>
        {() => <>
          <div style={{ fontSize: 12, lineHeight: "18px", color: colors.text.tertiary }}>Charges here are the ones the app booked, or its own model, and can differ slightly from the figures above.</div>
          <StatementPanel book="PAPER" month={month} setMonth={setMonth} />
        </>}
      </TradesView>
      {admin && replay && (
        <TradeReplay runId="live:trades" tradeId={replay.key} navKeys={replay.keys} sourceLabel="Trades"
          fetchUrl={(k) => `${getApiBase()}/api/replay/trade?scope=trades&key=${encodeURIComponent(k)}`} onClose={() => setReplay(null)} />
      )}
    </>
  );
}
