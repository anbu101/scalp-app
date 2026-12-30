// frontend/src/components/ClosedRecent.jsx
//
// ── CLOSED_RECENT_20260921 ── "Closed positions · today and recent"
// The section VETPanel v2 introduced, as ONE shared component so IC_V1/IC_V2
// and TMA_V1/TMA_V2 render the identical table instead of four diverging
// copies (the paramFormat.js lesson).
//
// One row per POSITION, never per leg — a hedge/wing is not a trade; its P&L
// is folded into the position's net. Today's exits stand
// under a band of their own, the recent tail under the next. "Today" is by EXIT timestamp, IST calendar day:
// these are positional strategies, so an entry-day filter would hide exactly
// the rows that matter (the lifetime-totals-mislabelled-as-today bug family
// starts with entry-day filters).
//
// Normalised group shape (all optional except group_id / exit_ts / net):
//   { group_id, kind: "S"|"L"|"IC", label, sub, lots, qty, entry, exit,
//     entry_ts, exit_ts, reason, charges, net, today, approx, leg_rows }
//
// ── CLOSED_LIKE_TRADES_20261230 ── (TD-430) drawn as the lists of Trades and Analytics (trades/TradeList.jsx): Position, Lots, Opened,
// Closed, How it ended, Charges, P&L; a press unfolds the legs in words with "Replay this trade". leg_rows are those legs, in the
// words of the Trades page's rows; a group without them (an answer of an older server) stays one line with its prices.
//
// Exports:
//   default ClosedRecent      presentational card
//   useClosedGroups(url)      poller for routes that return {groups, today_net}
//   groupSpreadLegs(trades)   tma_trades / tma2_trades legs -> groups
//   isTodayIST(ts)            the one "today" rule, shared
//
// UI_MASK: `showParams=false` leaves "How it ended" out; the position has the name its legs give it, as on Trades.

import React, { useEffect, useMemo, useState } from "react";
import { colors, spacing, typography, alpha } from "../tokens";
import { ReplayLaunch, useReplayHost } from "./replay/ReplayHost";   // ── TRADE_REPLAY_STREAM_20261017 ──
import { useIsMobile } from "../hooks/useIsMobile";   // ── UI_FIT_20261225 ── (TD-357)
import { count, fmtDay, fmtMoney, fmtPrice, fmtWhen } from "./kit/format";   // ── UI_ONE_LOOK_20261225 ──
import { ModeTag, Money } from "./kit/ui";   // ── UI_ONE_LOOK_20261225 ──
import { Legs, whenOf } from "./trades/TradeList";   // ── CLOSED_LIKE_TRADES_20261230 ──
import { endedWords as howItEnded, positionName, tradeOf } from "./trades/groupTrades";
import { Arrow } from "./trades/StrategyPick";
import { contract, endedWords, expiryWords, lotsOf, strikeWords } from "./panel/words";   // ── UI_ONE_LOOK_20261225 ──

// ── UI_ONE_LOOK_20261225 ── (TD-360) money, days and times come from the kit (WAS: formatters of its own, with an Intl time zone in every row)
export const isTodayIST = (ts) => !!ts && fmtDay(ts, { weekday: false }) === fmtDay(Date.now(), { weekday: false });
const dayOf = (ts) => fmtDay(ts, { weekday: false });

/* tma_trades / tma2_trades rows (one per LEG: direction SELL = the short,
 * BUY = the hedge, linked by group_id) -> one group per spread. A spread is
 * closed only when every leg of it is; its exit time is the LAST leg's. */
export function groupSpreadLegs(trades) {
  const by = new Map();
  for (const t of trades || []) {
    if (!t || t.group_id == null) continue;
    if (!by.has(t.group_id)) by.set(t.group_id, []);
    by.get(t.group_id).push(t);
  }
  const out = [];
  for (const [gid, legs] of by) {
    if (legs.some((l) => l.status !== "CLOSED" || !l.exit_ts)) continue;
    const main = legs.find((l) => l.direction === "SELL") || legs[0];
    const hedge = legs.find((l) => l !== main);
    const lotSize = main.lot_size || null;
    const exitTs = Math.max(...legs.map((l) => l.exit_ts));
    out.push({
      group_id: gid,
      book: main.mode,   // ── UI_CHECK_20261228 ──
      kind: main.direction === "SELL" ? "S" : "L",
      label: main.tradingsymbol,
      sub: hedge ? `+ hedge ${hedge.tradingsymbol}` : null,
      lots: main.lots ?? (lotSize ? Math.round(main.qty / lotSize) : null),
      qty: main.qty,
      entry: main.entry_price, exit: main.exit_price,
      entry_ts: main.entry_ts, exit_ts: exitTs,
      reason: main.exit_reason,
      charges: legs.reduce((a, l) => a + (l.charges || 0), 0),
      net: legs.reduce((a, l) => a + (l.net_pnl ?? l.pnl ?? 0), 0),
      today: isTodayIST(exitTs),
      // ── CLOSED_TODAY_LEGS_20261030 ── legs that closed on an earlier day
      net_earlier: legs.filter((l) => !isTodayIST(l.exit_ts)).reduce((a, l) => a + (l.net_pnl ?? l.pnl ?? 0), 0),
      earlier_ts: Math.max(0, ...legs.filter((l) => !isTodayIST(l.exit_ts)).map((l) => l.exit_ts)) || null,
      leg_rows: legs.map((l) => ({ group_id: gid, symbol: l.tradingsymbol, trade_direction: l.direction === "SELL" ? "SHORT" : "LONG", qty: l.qty, lots: l.lots, entry_price: l.entry_price, exit_price: l.exit_price,   // ── CLOSED_LIKE_TRADES_20261230 ──
        entry_time: l.entry_ts, exit_time: l.exit_ts, exit_reason: l.exit_reason, sl_price: l.direction === "SELL" ? l.sl : null, tp_price: l.direction === "SELL" ? l.tp : null, pnl_value: l.pnl, charges: l.charges })),
    });
  }
  return out.sort((a, b) => b.exit_ts - a.exit_ts);
}

/* Poller for a route returning { groups, today_net }. Keeps the last good
 * payload when the backend blips; never throws into the panel. */
export function useClosedGroups(url, pollMs = 15000) {
  const [data, setData] = useState({ groups: [], today_net: 0, loaded: false });
  useEffect(() => {
    if (!url) return undefined;
    let alive = true;
    const pull = async () => {
      try {
        const r = await fetch(url);
        if (!r.ok) return;
        const d = await r.json();
        if (alive && d && Array.isArray(d.groups)) setData({ groups: d.groups, today_net: d.today_net ?? 0, loaded: true });
      } catch { /* keep last */ }
    };
    pull();
    const t = setInterval(pull, pollMs);
    return () => { alive = false; clearInterval(t); };
  }, [url, pollMs]);
  return data;
}

/* ── UI_ONE_LOOK_20261225 ── (TD-360) the words of the panel above it: "25,100 PE 17 Nov" for NIFTY26N1725100PE, "Target reached" for TP */
const contractWords = (text) => String(text || "").replace(/\b(?:(?:BANK|FIN|MIDCP)?NIFTY|SENSEX)\d{2}[A-Z0-9]+(?:CE|PE)\b/g, (sym) => {
  const c = contract(sym);
  return c.strike === null ? sym : `${strikeWords(sym)} ${expiryWords(c.expiry)}`;
}).replace(/\b(\d{4,6})(CE|PE)\b/g, (_, n, side) => `${Number(n).toLocaleString("en-IN")} ${side}`);   // a condor's "25300CE / 25400PE"
const besideWords = (sub, admin) => contractWords(admin ? sub : sub.replace("+ hedge ", "with "));
// ── UI_CHECK_20261228 ── (DEF-360) a condor names every way its legs ended, "NEXT_OPEN×4 · SL×1": "Closed at the open ×4, stop hit ×1"
const reasonWords = (r) => {
  const w = String(r || "").split(" · ").map((p) => { const [, code, times] = /^(.*?)(×\d+)?$/.exec(p); return `${endedWords(code, true) || code}${times ? ` ${times}` : ""}`; }).join(", ");
  return w ? w[0].toUpperCase() + w.slice(1) : null;
};
const lotsIn = (g) => g.lots ?? lotsOf(g.kind === "IC" ? "NIFTY" : g.label, g.qty);   // a live row keeps the quantity only
const bookTag = (g) => (g.book ? <ModeTag mode={g.book} style={{ marginLeft: 6 }} /> : null);

const PLAIN = { S: "Sold", L: "Bought", IC: "Iron condor" };   // a group without its legs
const right = { textAlign: "right", fontVariantNumeric: "tabular-nums" }, dim = { color: colors.text.tertiary };

/** ── CLOSED_LIKE_TRADES_20261230 ── one group as the row shows it; the money stays the group's own, as in the total above */
function rowOf(g, sid, admin) {
  const book = g.book === "LIVE" ? "LIVE" : "PAPER", est = !!g.approx || book === "LIVE";
  const t = g.leg_rows?.length ? { ...tradeOf(g.leg_rows, sid, book, g.group_id), net: g.net, charges: g.charges || 0, est } : null;
  if (t) t.gross = t.net + t.charges;
  const lots = lotsIn(g), ended = !admin ? null : t ? howItEnded(t.reason, true) : reasonWords(g.reason);
  return { g, t, est, name: t ? positionName(t, admin) : PLAIN[g.kind === "IC" && !admin ? "S" : g.kind] || "", ended,
    what: [contractWords(g.label), !t && g.sub ? besideWords(g.sub, admin) : null, t ? null : `${fmtPrice(g.entry)} → ${fmtPrice(g.exit)}`].filter(Boolean).join(" · "),
    lots, size: lots != null ? String(lots) : g.qty ? `${g.qty} qty` : "—",
    // ── CLOSED_TODAY_LEGS_20261030 ── part of it closed on an earlier day: that part is in THAT day's P&L, not in today's total
    part: g.today && g.earlier_ts && Math.abs(g.net_earlier || 0) >= 1 ? `${fmtMoney(g.net_earlier)} of it closed ${dayOf(g.earlier_ts)}` : "",
    q: { strategy: sid, symbol: t ? t.legs[0].symbol : g.label, entry_ts: t ? t.legs[0].entryTs : g.entry_ts, book: g.book } };
}

export default function ClosedRecent({
  groups = [],
  todayNet,                       // omit -> summed from groups flagged today
  showParams = true,              // UI_MASK: false -> no "How it ended"
  limit = 12,
  emptyText = "No closed positions yet.",
  style,
  strategyId = null,              // ── TRADE_REPLAY_STREAM_20261017 ── narrows the replay lookup; CLOSED_LIKE_TRADES_20261230 and names the position
}) {
  const isMobile = useIsMobile(), host = useReplayHost();   // ── UI_FIT_20261225 ──
  const [unfolded, setUnfolded] = useState(() => new Set());
  const flip = (id) => setUnfolded((p) => { const n = new Set(p); if (!n.delete(id)) n.add(id); return n; });
  const rows = useMemo(() => groups.slice(0, limit).map((g) => rowOf(g, strategyId, showParams)), [groups, limit, strategyId, showParams]);
  const bands = [["Today", rows.filter((r) => r.g.today)], ["Earlier", rows.filter((r) => !r.g.today)]].filter(([, l]) => l.length);
  // ── CLOSED_TODAY_LEGS_20261030 ── fallback sums each group's today-legs part, not its whole net
  const net = todayNet ?? groups.reduce((a, g) => a + (g.net_today ?? (g.today ? (g.net || 0) - (g.net_earlier || 0) : 0)), 0);
  const heads = [["Position"], ["Lots", true], ["Opened"], ["Closed"], showParams && ["How it ended"], ["Charges", true], ["P&L", true]]
    .filter(Boolean);   // ── UI_SAY_IT_20261225 ── (TD-356) no column for what a standard licence does not get
  const legsOf = (r) => <Legs t={r.t} admin={showParams} live={r.est} narrow={isMobile} words="" onReplay={host ? () => host.launch(r.q) : null} />;
  const money = (r, size) => <><Money v={r.g.net} style={{ fontSize: size, ...(isMobile ? { fontWeight: 700 } : null) }} />{r.g.approx && <span style={dim}> ≈</span>}</>;
  const press = (r) => (r.t ? { "aria-expanded": unfolded.has(r.g.group_id), onClick: () => flip(r.g.group_id) } : {});

  return (
    <div style={{ background: colors.bg.secondary, borderRadius: 10, border: `1px solid ${colors.border.light}`, overflow: "hidden", ...style }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", gap: 12, padding: isMobile ? "12px 14px" : "12px 14px 10px" }}>
        <div style={{ ...typography.label, fontSize: 11, color: colors.text.muted }}>Closed positions · today and recent</div>
        <div style={{ fontSize: 13, whiteSpace: "nowrap" }}><span style={dim}>today </span><Money v={net} style={{ fontWeight: 700 }} /></div>
      </div>
      {rows.length === 0 && <div style={{ fontSize: 13, color: colors.text.tertiary, padding: "0 14px 14px" }}>{emptyText}</div>}
      {/* ── UI_FIT_20261225 ── (TD-357) on a phone one card per position: the table hid the reason, the charges and the net behind the edge */}
      {isMobile && bands.map(([band, list]) => (
        <React.Fragment key={band}>
          <div data-band={band} style={{ padding: "7px 14px", fontSize: 12, fontWeight: 600, background: colors.bg.tertiary, color: colors.text.secondary }}>{band} · {list.length}</div>
          {list.map((r, i) => (
            <div key={r.g.group_id} data-testid="closed-card" {...press(r)} style={{ padding: "11px 14px", borderTop: i ? `1px solid ${colors.border.dark}` : 0, cursor: r.t ? "pointer" : undefined }}>
              <div style={{ display: "flex", alignItems: "flex-start", gap: 10 }}>
                <div style={{ flex: 1, minWidth: 0, overflowWrap: "anywhere", fontSize: 14, color: colors.text.primary }}>
                  <b style={{ fontWeight: 600 }}>{r.name}</b>{bookTag(r.g)}
                  <div style={{ fontSize: 13, lineHeight: "19px", ...dim }}>{r.what || "—"}</div>
                </div>
                <span style={{ whiteSpace: "nowrap" }}>{money(r, 16)}</span>
              </div>
              <div style={{ fontSize: 13, lineHeight: "19px", ...dim }}>{[r.t ? whenOf(r.t) : fmtWhen(r.g.exit_ts), r.lots != null ? count(r.lots, "lot") : r.size, r.ended, r.g.charges ? `charges ${r.est ? "≈" : ""}${fmtMoney(r.g.charges, { sign: false })}` : null, r.part].filter(Boolean).join(" · ")}</div>
              {r.t && unfolded.has(r.g.group_id) && <div style={{ marginTop: 9 }}>{legsOf(r)}</div>}
            </div>
          ))}
        </React.Fragment>
      ))}
      {!isMobile && rows.length > 0 && (
        <div style={{ overflowX: "auto", overflowY: "hidden" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", color: colors.text.primary }}>
            <thead><tr>{heads.map(([h, num]) => (
              <th key={h} style={{ padding: "6px 14px 8px", fontSize: 12, fontWeight: 600, whiteSpace: "nowrap", color: colors.text.tertiary, textAlign: num ? "right" : "left" }}>{h}</th>))}</tr></thead>
            <tbody>
              {bands.map(([band, list]) => (
                <React.Fragment key={band}>
                  <tr data-band={band}><td colSpan={heads.length} style={{ padding: "7px 14px", fontSize: 12, fontWeight: 600, background: colors.bg.tertiary, color: colors.text.secondary }}>{band} · {list.length}</td></tr>
                  {list.map((r) => {
                    const open = !!r.t && unfolded.has(r.g.group_id), bg = open ? alpha(colors.primary, 4) : undefined;
                    const td = { padding: "10px 14px", fontSize: 13, lineHeight: "18px", whiteSpace: "nowrap", verticalAlign: "top", borderTop: `1px solid ${colors.border.dark}` };
                    return (
                      <React.Fragment key={r.g.group_id}>
                        <tr data-closed={r.g.group_id} {...press(r)} style={{ cursor: r.t ? "pointer" : undefined, background: bg }}>
                          <td style={td}><span style={{ display: "flex", alignItems: "flex-start", gap: 8 }}>
                            {r.t ? <span style={{ paddingTop: 1 }}><Arrow to={open ? "down" : "right"} /></span> : <ReplayLaunch q={r.q} />}
                            <span><span style={{ fontWeight: 600 }}>{r.name}</span>{bookTag(r.g)}<span style={{ display: "block", fontSize: 12, whiteSpace: "normal", ...dim }}>{r.what || "—"}</span></span></span></td>
                          <td style={{ ...td, ...right }}>{r.size}</td>
                          <td style={{ ...td, fontVariantNumeric: "tabular-nums" }}>{r.g.entry_ts ? fmtWhen(r.g.entry_ts) : "—"}</td>
                          <td style={{ ...td, fontVariantNumeric: "tabular-nums" }}>{fmtWhen(r.g.exit_ts)}</td>
                          {showParams && <td style={{ ...td, whiteSpace: "normal", color: colors.text.secondary }}>{r.ended || "—"}</td>}
                          <td style={{ ...td, ...right, ...dim }}>{r.g.charges ? `${r.est ? "≈" : ""}${fmtMoney(r.g.charges, { sign: false })}` : "—"}</td>
                          <td style={{ ...td, ...right }} title={r.g.approx ? "approximate: a leg closed without an exit price, or its charges could not be worked out" : undefined}>
                            {money(r, 14)}{r.part && <span style={{ display: "block", fontSize: 12, whiteSpace: "normal", ...dim }}>{r.part}</span>}</td>
                        </tr>
                        {open && <tr style={{ background: bg }}><td colSpan={heads.length} style={{ padding: "0 14px 10px 34px" }}>{legsOf(r)}</td></tr>}
                      </React.Fragment>
                    );
                  })}
                </React.Fragment>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
