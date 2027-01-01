// frontend/src/components/panel/words.js — ── UI_ONE_LOOK_20261225 ── (TD-360, findings 10 and 29)
// The one panel in words: a contract, a leg, how a leg ended, a distance. Plain JS, no React: test_panel_models.mjs runs it in node.
// contract() and the table of endings are the ones of the Trades page (components/trades/groupTrades.js).
import { count, fmtPrice, fmtTime } from "../kit/format";

export const num = (v) => { if (v === null || v === undefined || v === "" || typeof v === "boolean") return null; const n = Number(v); return Number.isFinite(n) ? n : null; };
export const priceKey = (s) => String(s || "").replace(/\s+/g, "").toUpperCase();
export const KITE = "Kite (or Angel One)";
/** a stop order that stays there opens a new position when it fires; everybody reads this, so it does not name the kind of order */
export const BY_HAND = `close it in ${KITE}, and delete any order for it that still waits there`;
/** "TMA V2": the admin's id, read as a word */
export const idWords = (id) => String(id || "").replace(/_/g, " ");

/* ── the contract, read from its name ── */
const MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
const MON_CODE = { O: 10, N: 11, D: 12 };
// ── SNX_V1_20261228 ── SENSEX: written like the others; its last weekly of a month has the monthly name (SENSEX26DEC85000CE)
const WEEKLY = /^(NIFTY|BANKNIFTY|FINNIFTY|MIDCPNIFTY|SENSEX)(\d{2})([1-9OND])(\d{2})(\d+(?:\.\d+)?)(CE|PE)$/;
const MONTHLY = new RegExp(`^(NIFTY|BANKNIFTY|FINNIFTY|MIDCPNIFTY|SENSEX)(\\d{2})(${MON.join("|")})(\\d+(?:\\.\\d+)?)(CE|PE)$`);
const LOT = { NIFTY: 65, BANKNIFTY: 30, SENSEX: 20 };
/** a Sensex contract is 20 units, and 25 from the one that expires on 7 Jan 2027 (a monthly name has no day: it ends its month) */
const lotOf = (c) => (c.root === "SENSEX" && `${c.expiry}-31` >= "2027-01-07" ? 25 : LOT[c.root]);   // ── SNX_V1_20261228 ──
const p2 = (n) => String(n).padStart(2, "0");

export function contract(symbol) {
  const s = priceKey(symbol);
  let m = WEEKLY.exec(s);
  if (m) return { root: m[1], strike: Number(m[5]), type: m[6], expiry: `20${m[2]}-${p2(MON_CODE[m[3]] || Number(m[3]))}-${m[4]}` };
  m = MONTHLY.exec(s);
  if (m) return { root: m[1], strike: Number(m[4]), type: m[5], expiry: `20${m[2]}-${p2(MON.indexOf(m[3]) + 1)}` };
  return { root: s.includes("BANKNIFTY") ? "BANKNIFTY" : s.includes("NIFTY") ? "NIFTY" : s.includes("SENSEX") ? "SENSEX" : "", strike: null, type: s.endsWith("CE") ? "CE" : s.endsWith("PE") ? "PE" : "", expiry: "" };
}
/** "24 Nov"; a monthly contract's name holds no day: "Dec" */
export function expiryWords(iso) {
  const [, m, d] = String(iso || "").slice(0, 10).split("-");
  return m && MON[m - 1] ? `${d ? `${Number(d)} ` : ""}${MON[m - 1][0]}${MON[m - 1].slice(1).toLowerCase()}` : "";
}
/** "25,450 CE"; a name nobody can read stays as it is */
export function strikeWords(symbol, strike, cp) {
  const c = contract(symbol), k = num(strike) ?? c.strike;
  return k === null ? String(symbol || "?") : `${k.toLocaleString("en-IN")} ${cp || c.type}`.trim();
}
/** 3 for 195 NIFTY; null when the quantity is no whole number of lots */
export function lotsOf(symbol, qty) {
  const size = lotOf(contract(symbol)), q = num(qty);
  return size && q && q % size === 0 ? q / size : null;
}
/** "3 lots (195)" */
export const sizeWords = (lots, qty) => (lots ? `${count(lots, "lot")}${qty ? ` (${qty})` : ""}` : qty ? `quantity ${qty}` : "");

/** "145" · "6.6": whole points from ten on, one decimal below */
export function pointsWords(v) {
  const a = Math.abs(v), t = a >= 10 ? String(Math.round(a)) : a.toFixed(1).replace(/\.0$/, "");
  return `${Number(t).toLocaleString("en-IN")} ${t === "1" ? "point" : "points"}`;
}

/* ── how it ended ── the first line that fits names the end */
const ENDED = [
  [/^(MANUAL|MANUAL_EXIT|KILL|KILL_SWITCH|SQUARE_?OFF|USER)$/, "closed by you"],
  [/^BROKER_/, "closed at the broker"],
  [/^(UNWIND|ENTRY_\w+)$/, "entry not completed"],
  [/^READING$/, "signal gone"], [/^INDEX_SL$/, "index went against it"], [/^INDEX_TP$/, "index went far enough"],   // ── EMBER_F_20270101 ── before "stop hit": these are marks of the index, not the option's stop and target
  [/^(MTC_COST|NOON_BE)$/, "stop at the entry price"],
  [/^(MAX_LOSS|MTC_MARKET_OUT|IV_SL\w*|(\w+_)?SL(_HIT)?)$/, "stop hit"],
  [/^(MAX_PROFIT|(\w+_)?TARGET|(\w+_)?TP(_HIT)?)$/, "target reached"],
  [/^(MTM_)?BANK$/, "profit booked"],
  [/TRAIL/, "trailing stop"],
  [/^(FLIP|SIGNAL_EXIT|XOVER|EMA_EXIT|ST_FLIP\w*)$/, "signal changed"],
  [/^NEXT_OPEN$/, "closed at the open"],
  [/^NEXT_MORNING$/, "sold the next morning"], [/^MAKE_ROOM$/, "sold for the weekend or evening trade"],   // ── SNX_V1_20261228 ── ── SNX_WEEKEND_20261229 ──
  [/^EXPIR/, "expiry"],
  [/^EOD/, "end of day"],
  [/^(MTM_CUT|\w*TIME)$/, "time limit"],
  [/^HEDGE_FLAT$/, "protection sold"],
  [/^STALE/, "closed by the app's check"],
];
const OPENLY = 3;                                // the first three say nothing about a strategy's rules
/** "stop hit"; empty when there is nothing to say (always for a standard licence, but for the first three) */
export function endedWords(reason, admin) {
  const r = String(reason || "").toUpperCase(), i = r ? ENDED.findIndex(([re]) => re.test(r)) : -1;
  return i < 0 || (!admin && i >= OPENLY) ? "" : ENDED[i][1];
}
/** "closed 11:42 at 19.30, stop hit" */
export function closedWords({ at, px, reason, admin }) {
  const why = endedWords(reason, admin);
  return `closed${at ? ` ${fmtTime(at)}` : ""}${num(px) !== null ? ` at ${fmtPrice(px)}` : ""}${why ? `, ${why}` : ""}`;
}
/** "a, b and c" */
export const listWords = (a) => (a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} and ${a[a.length - 1]}`);
