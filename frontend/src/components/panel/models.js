// frontend/src/components/panel/models.js — ── UI_ONE_LOOK_20261225 ── (TD-360, finding 29) one model for every strategy.
// StrategyPanel.jsx draws a model and knows no strategy; the adapters (modelsSold.js, modelsBought.js) know a strategy's answer and no drawing.
//   { id, mode, book (LIVE | PAPER of the open trade), open, kind, lots, qty, pnl, pnlWord, notes [{ tone, title, text }], facts [[label, text, tone]],
//     known (false = the strategy has not said whether it holds a trade), bars [{ key, left, end, pct, tone, note, zero, from }], legs [parts.js leg()], watching [{ name, now }], waiting, done, details [[label, text]], close }
// The admin's view is asked for with c.admin; without it a model holds no stop, target, distance, reason or time rule, whatever the answer carried.
import { beacon, breaker, ember, harbor, outrider, scala, scenic, scribe, sphinx } from "./modelsBought";
import { condor, spread, strangle, velvet } from "./modelsSold";
import { OFF, bookNotes, entryOf, modeOf, note, rowOf } from "./parts";
import { fmtTime, fmtWhen } from "../kit/format";
import { BY_HAND } from "./words";

const ADAPTER = { IC_V1: condor, IC_V2: condor, IC_V4: condor, TSG_V1: strangle, TSG_V2: strangle, TMA_V1: spread, TMA_V2: spread, VET_V1: velvet, ORB_V1: outrider, EMC_V1: ember, BRK_V1: breaker,
  SCALP_V1: scala, SCALP_V3: scenic, SCALP_V5: scribe, HA_V1: harbor, BB_V3: beacon /* ── BB3_PAPER_20261226 ── */, SNX_V1: sphinx /* ── SNX_V1_20261228 ── */ };
/** Bobbin and Baobab keep their own panel: it is a chart. */
export const hasModel = (id) => !!ADAPTER[id];
/** where a route closes one trade and leaves the strategy on */
export const HAS_CLOSE = new Set(["IC_V1", "IC_V2", "IC_V4", "TSG_V1", "TSG_V2", "ORB_V1", "EMC_V1", "BRK_V1", "BB_V3", "SNX_V1"]);   // ── BB3_PAPER_20261226 ── BB_V3   // ── SNX_V1_20261228 ── SNX_V1

const ORDER = { red: 0, amber: 1, quiet: 2 };
/** A LIVE trade of a strategy that is on PAPER or off: without a close route of its own the app has no button for it, and says what to do instead. */
const handNote = (id, n) => (n && n.byHand && !HAS_CLOSE.has(id) ? { ...n, text: `${n.text} There is no button for it here: to close it now, ${BY_HAND}.` } : n);
/** The head above the chart of Bobbin and Baobab: what the Dashboard's rows of today say. rows null: they are not known, so nobody can say whether a trade is open. */
export function rowModel(id, { rows, mode: hostMode, now = Date.now() }) {
  if (!rows) return null;
  const mine = rows.filter((r) => r.id === id && !r.error), r = mine.find((x) => x.state === "OPEN" && x.book === "LIVE") || mine.find((x) => x.state === "OPEN") || mine[0], open = r?.state === "OPEN", at = open ? entryOf(r) : null, mode = modeOf(hostMode), done = !open && r?.closed_trades > 0;
  return { id, mode, book: open ? r.book : null, running: true, open, known: true, stamp: r ? [r.key ?? r.book, r.open_legs, r.first_entry_ts, r.last_event?.ts].join() : "", kind: open ? `In a trade${at ? ` since ${fmtWhen(at, { now })}` : ""}` : "", lots: null, qty: null, legs: [], count: open ? r.open_legs : 0, bars: [], facts: [], details: [], watching: [], done: false,
    pnl: open ? (r.ltp_missing ? null : r.unrealised ?? null) : done ? r.realised ?? null : null, pnlWord: open ? (r.ltp_missing ? "waiting for prices" : "") : done ? "closed today, before charges" : "", notes: bookNotes(mode, open ? r.book : null, open).map((n) => handNote(id, n)),
    waiting: open ? null : mode === "OFF" ? OFF : "No trade right now", close: { trade: false } };
}
/** ctx: { admin, name, ltp, now (ms), mode (the host's), rows (the Dashboard's day rows), readAt (ms), failed } — null while nothing has been read. */
export function modelOf(id, data, ctx = {}) {
  const make = ADAPTER[id], c = { admin: false, name: id, ltp: {}, mode: null, rows: [], ...ctx, now: ctx.now ?? Date.now() };
  if (!make || !data) return null;
  const m = make(id, data, c), old = c.failed && note("amber", `Not updated since ${fmtTime(c.readAt)}.`, "The app did not answer. It tries again every few seconds.");
  // the day's rows come from the book of trades, the strategy's answer from its memory: while they do not agree, nobody can say what is open
  const booked = rowOf(c, id, "LIVE")?.state === "OPEN", clash = booked && (m.open ? m.book === "PAPER" : true);
  const known = !clash && (m.open || (m.known ?? (m.running || m.mode === "OFF")));
  return { id, watching: [], done: false, ...m, known, waiting: m.waiting && clash ? "Not clear right now: today's list still has an open LIVE trade" : m.waiting, notes: [old, ...m.notes].filter(Boolean).map((n) => handNote(id, n)).sort((a, b) => ORDER[a.tone] - ORDER[b.tone]), facts: m.facts.filter(Boolean), bars: m.bars.filter(Boolean),
    details: c.admin ? m.details.filter(Boolean) : [], close: { trade: m.open && HAS_CLOSE.has(id) && m.legs.some((l) => l.open) } };
}
