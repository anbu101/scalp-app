// frontend/src/components/ClosedRecent.jsx
//
// ── CLOSED_RECENT_20260921 ── "Closed positions · today and recent"
// The section VETPanel v2 introduced, as ONE shared component so IC_V1/IC_V2
// and TMA_V1/TMA_V2 render the identical table instead of four diverging
// copies (the paramFormat.js lesson).
//
// One row per POSITION, never per leg — a hedge/wing is not a trade; its P&L
// is folded into the position's net. Today's exits render at full strength,
// the recent tail dimmed. "Today" is by EXIT timestamp, IST calendar day:
// these are positional strategies, so an entry-day filter would hide exactly
// the rows that matter (the lifetime-totals-mislabelled-as-today bug family
// starts with entry-day filters).
//
// Normalised group shape (all optional except group_id / exit_ts / net):
//   { group_id, kind: "S"|"L"|"IC", label, sub, lots, qty, entry, exit,
//     entry_ts, exit_ts, reason, charges, net, today, approx }
//
// Exports:
//   default ClosedRecent      presentational card
//   useClosedGroups(url)      poller for routes that return {groups, today_net}
//   groupSpreadLegs(trades)   tma_trades / tma2_trades legs -> groups
//   isTodayIST(ts)            the one "today" rule, shared
//
// UI_MASK: `showParams=false` leaves the reason column out and names no spread, hedge or condor.

import { useEffect, useState } from "react";
import { colors, spacing, typography, pnlStyle, alpha } from "../tokens";
import { ReplayLaunch } from "./replay/ReplayHost";   // ── TRADE_REPLAY_STREAM_20261017 ──
import { useIsMobile } from "../hooks/useIsMobile";   // ── UI_FIT_20261225 ── (TD-357)
import { count, fmtDay, fmtMoney, fmtPrice, fmtWhen } from "./kit/format";   // ── UI_ONE_LOOK_20261225 ──
import { ModeTag } from "./kit/ui";   // ── UI_ONE_LOOK_20261225 ──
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

/* ── UI_ONE_LOOK_20261225 ── red and green are for money only */
const KIND = {
  S:  ["Sold",   colors.text.secondary, "SHORT — option sold"],
  L:  ["Bought", colors.text.secondary, "LONG — option bought"],
  IC: ["Condor", colors.text.secondary, "Iron condor — all legs, one row"],
};

/* ── UI_ONE_LOOK_20261225 ── (TD-360) the words of the panel above it: "25,100 PE 17 Nov" for NIFTY26N1725100PE, "Target reached" for TP */
const contractWords = (text) => String(text || "").replace(/\b(?:(?:BANK|FIN|MIDCP)?NIFTY|SENSEX)\d{2}[A-Z0-9]+(?:CE|PE)\b/g, (sym) => {
  const c = contract(sym);
  return c.strike === null ? sym : `${strikeWords(sym)} ${expiryWords(c.expiry)}`;
});
const besideWords = (sub, admin) => contractWords(admin ? sub : sub.replace("+ hedge ", "with "));
// ── UI_CHECK_20261228 ── (DEF-360) a condor names every way its legs ended, "NEXT_OPEN×4 · SL×1": "Closed at the open ×4, stop hit ×1"
const reasonWords = (r) => {
  const w = String(r || "").split(" · ").map((p) => { const [, code, times] = /^(.*?)(×\d+)?$/.exec(p); return `${endedWords(code, true) || code}${times ? ` ${times}` : ""}`; }).join(", ");
  return w ? w[0].toUpperCase() + w.slice(1) : null;
};
const lotsIn = (g) => g.lots ?? lotsOf(g.kind === "IC" ? "NIFTY" : g.label, g.qty);   // a live row keeps the quantity only
const bookTag = (g) => (g.book ? <ModeTag mode={g.book} style={{ marginLeft: 6 }} /> : null);

export default function ClosedRecent({
  groups = [],
  todayNet,                       // omit -> summed from groups flagged today
  showParams = true,              // UI_MASK: false -> no reason column, plain words for the other legs
  limit = 12,
  entryLabel = "Entry",
  exitLabel = "Exit px",
  sizeLabel = "Lots",
  emptyText = "No closed positions yet.",
  style,
  strategyId = null,              // ── TRADE_REPLAY_STREAM_20261017 ── narrows the replay lookup (optional)
}) {
  const rows = groups.slice(0, limit);
  const isMobile = useIsMobile();   // ── UI_FIT_20261225 ──
  // ── CLOSED_TODAY_LEGS_20261030 ── fallback sums each group's today-legs part, not its whole net
  const net = todayNet ?? groups.reduce((a, g) => a + (g.net_today ?? (g.today ? (g.net || 0) - (g.net_earlier || 0) : 0)), 0);
  const num = { fontVariantNumeric: "tabular-nums" };   // ── UI_ONE_LOOK_20261225 ── the page's own letters, as in the panel
  const heads = [["Exit", "left"], ["", "left"], ["Position", "left"], [sizeLabel, "right"], [entryLabel, "right"],
                 [exitLabel, "right"], showParams && ["Reason", "left"], ["Charges", "right"], ["Net P&L", "right"]]
    .filter(Boolean);   // ── UI_SAY_IT_20261225 ── (TD-356) no column for what a standard licence does not get
  const td = (align = "left") => ({ padding: "5px 6px", textAlign: align, verticalAlign: "top" });

  return (
    <div style={{ background: colors.bg.secondary, borderRadius: 10, padding: spacing.lg,
                  border: `1px solid ${colors.border.light}`, ...style }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", marginBottom: 8 }}>
        <div style={{ ...typography.label, fontSize: 10.5, color: colors.text.muted }}>Closed positions · today and recent</div>
        <div style={{ fontSize: 12, ...num }}>
          <span style={{ color: colors.text.muted }}>today </span><b style={pnlStyle(net)}>{fmtMoney(net)}</b>
        </div>
      </div>
      {rows.length === 0 && <div style={{ fontSize: 12, color: colors.text.muted }}>{emptyText}</div>}
      {/* ── UI_FIT_20261225 ── (TD-357) on a phone one card per position: the table hid the reason, the charges and the net behind the edge */}
      {isMobile && rows.map((g) => {
        const [kText, kTone] = (showParams || g.kind !== "IC" ? KIND[g.kind] : null) || KIND.S;   // ── UI_SAY_IT_20261225 ── as in the table
        const small = { fontSize: 12, lineHeight: "18px", color: colors.text.muted };
        const reason = showParams ? reasonWords(g.reason) : null;
        return (
          <div key={g.group_id} data-testid="closed-card" style={{ padding: "10px 0", borderTop: `1px solid ${colors.border.dark}`, opacity: g.today ? 1 : 0.7 }}>
            <div style={{ display: "flex", alignItems: "flex-start", gap: 10 }}>
              <div style={{ flex: 1, minWidth: 0, overflowWrap: "anywhere" }}>
                <b style={{ fontSize: 13, color: colors.text.primary }}>{contractWords(g.label) || "—"}</b>
                <span style={{ marginLeft: 6, fontSize: 11, fontWeight: 700, color: kTone }}>{kText}</span>
                {bookTag(g)}
                {g.sub && <div style={small}>{besideWords(g.sub, showParams)}</div>}
              </div>
              <b style={{ fontSize: 15, whiteSpace: "nowrap", fontVariantNumeric: "tabular-nums", ...pnlStyle(g.net) }}>{g.approx ? "≈ " : ""}{fmtMoney(g.net)}</b>
            </div>
            <div style={small}>{[fmtWhen(g.exit_ts), reason, lotsIn(g) != null ? count(lotsIn(g), "lot") : g.qty != null ? `${g.qty} qty` : null].filter(Boolean).join(" · ")}</div>
            <div style={small}>{fmtPrice(g.entry)} → {fmtPrice(g.exit)}{g.charges ? ` · charges ${fmtMoney(g.charges, { sign: false })}` : ""}
              {g.today && g.earlier_ts && Math.abs(g.net_earlier || 0) >= 1 ? ` · ${fmtMoney(g.net_earlier)} of it closed ${dayOf(g.earlier_ts)}` : ""}</div>
          </div>
        );
      })}
      {!isMobile && rows.length > 0 && (
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12, ...num }}>
            <thead>
              <tr style={{ color: colors.text.muted }}>
                {heads.map(([h, align], i) => (
                  <th key={i} style={{ fontWeight: 600, fontSize: 10.5, letterSpacing: 0.4, textTransform: "uppercase",
                                       padding: "4px 6px", textAlign: align, whiteSpace: "nowrap",
                                       borderBottom: `1px solid ${colors.border.light}` }}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((g) => {
                const [kText, tone, kTitle] = (showParams || g.kind !== "IC" ? KIND[g.kind] : null) || KIND.S;
                return (
                  <tr key={g.group_id} style={{ borderBottom: `1px solid ${colors.border.dark}`, opacity: g.today ? 1 : 0.62 }}>
                    <td style={{ ...td(), whiteSpace: "nowrap" }}>{fmtWhen(g.exit_ts)}</td>
                    <td style={td()}>
                      <span title={kTitle} style={{ background: alpha(tone, 16), color: tone, border: `1px solid ${alpha(tone, 35)}`,
                                                    borderRadius: 6, padding: "1px 7px", fontSize: 10.5, fontWeight: 700 }}>{kText}</span>
                    </td>
                    <td style={td()}>
                      {/* ── TRADE_REPLAY_STREAM_20261017 ── this position (by entry time + contract); admin, Dashboard */}
                      <ReplayLaunch q={{ strategy: strategyId, symbol: g.label, entry_ts: g.entry_ts, book: g.book }}
                        style={{ marginRight: 8 }} />
                      <b>{contractWords(g.label) || "—"}</b>
                      {bookTag(g)}
                      {g.sub && <div style={{ fontSize: 10.5, color: colors.text.muted, fontWeight: 400 }}>{besideWords(g.sub, showParams)}</div>}
                    </td>
                    <td style={{ ...td("right"), whiteSpace: "nowrap" }}>{lotsIn(g) ?? (g.qty ? `${g.qty} qty` : "—")}</td>
                    <td style={td("right")}>{fmtPrice(g.entry)}</td>
                    <td style={td("right")}>{fmtPrice(g.exit)}</td>
                    {showParams && <td style={{ ...td(), color: colors.text.secondary }}>{reasonWords(g.reason) || "—"}</td>}
                    <td style={{ ...td("right"), color: colors.text.muted }}>{g.charges ? fmtMoney(g.charges, { sign: false }) : "—"}</td>
                    <td style={{ ...td("right"), fontWeight: 700, ...pnlStyle(g.net) }}
                        title={g.approx ? "approximate — a leg closed without an exit price, or charges could not be modelled" : undefined}>
                      {g.approx ? "≈ " : ""}{fmtMoney(g.net)}
                      {/* ── CLOSED_TODAY_LEGS_20261030 ── part of this position closed on an earlier
                          day: that part is in THAT day's P&L, not today's header total */}
                      {g.today && g.earlier_ts && Math.abs(g.net_earlier || 0) >= 1 && (
                        <div style={{ fontSize: 10.5, fontWeight: 400, color: colors.text.muted, whiteSpace: "nowrap" }}
                             title="these legs closed on an earlier day — counted in that day's P&L, not in today's total">
                          incl. {fmtMoney(g.net_earlier)} closed {dayOf(g.earlier_ts)}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
