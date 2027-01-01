// frontend/src/components/trades/groupTrades.js — ── UI_SAY_IT_20261225 ── (TD-356)
// One row of /paper_trades or /trades/history is one LEG. This turns the rows of one page into whole trades, as the Statement
// counts them (backend/app/api/statement_routes.py, _positions): the legs of one group; for Tigris and for old rows without a
// group, the legs entered within ten minutes; for every other strategy each row by itself.
// Plain JS without imports: frontend/scripts/test_group_trades.mjs runs it in node, and backend/app/api/test_trades_whole.py
// compares it with the Statement on the real routes. Change the rule in both places or in neither.

const ALIAS = { "1M_SCALP": "SCALP_V1", BB: "BB_V1", HA: "HA_V1" };
export const canonSid = (s) => { const k = String(s || "").trim().replace(/\s+/g, "_").toUpperCase(); return ALIAS[k] || k; };

// the same three lists as statement_routes.py: BY_GROUP, BASKET_STRATEGIES, BASKET_WINDOW_S
const BY_GROUP = new Set(["IC_V1", "IC_V2", "IC_V4", "TMA_V1", "TMA_V2", "VET_V1"]);
const BY_TIME = new Set(["IC_V1", "IC_V2", "IC_V4", "TMA_V1", "TMA_V2", "TSG_V1", "TSG_V2"]);
const WINDOW_S = 600;
const TIGRIS = new Set(["TSG_V1", "TSG_V2"]);   // one group id per run of the app, for days: only the time tells its trades apart
const INDEX_STOP = new Set(["ORB_V1"]);         // sl_price is a level of the index, not of the option
const BOUGHT = new Set(["SCALP_V3", "SCALP_V5"]);
const DONE = new Set(["CLOSED", "STALE", "EXITED", "CANCELLED", "CANCELED", "REJECTED", "DEAD", "FAILED", "SQUARED_OFF", "EXPIRED"]);
const LOT = { NIFTY: 65, BANKNIFTY: 30, SENSEX: 20 };
/** a Sensex contract is 20 units, and 25 from the one that expires on 7 Jan 2027 (a monthly name has no day: it ends its month) */
const lotOf = (c) => (c.root === "SENSEX" && `${c.expiry}-31` >= "2027-01-07" ? 25 : LOT[c.root]);   // ── SNX_V1_20261228 ──

const num = (v) => { const n = typeof v === "number" ? v : v == null || v === "" ? NaN : Number(v); return Number.isFinite(n) ? n : null; };
const priceKey = (s) => String(s || "").replace(/\s+/g, "").toUpperCase();

/* ── the contract, read from its name ── */
const MON = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
const MON_CODE = { O: 10, N: 11, D: 12 };
// ── SNX_V1_20261228 ── SENSEX: written like the others; its last weekly of a month has the monthly name (SENSEX26DEC85000CE)
const WEEKLY = /^(NIFTY|BANKNIFTY|FINNIFTY|MIDCPNIFTY|SENSEX)(\d{2})([1-9OND])(\d{2})(\d+(?:\.\d+)?)(CE|PE)$/;
const MONTHLY = new RegExp(`^(NIFTY|BANKNIFTY|FINNIFTY|MIDCPNIFTY|SENSEX)(\\d{2})(${MON.join("|")})(\\d+(?:\\.\\d+)?)(CE|PE)$`);
const seen = new Map();                         // a contract's name is read once
export function contract(symbol) {
  const s = priceKey(symbol);
  let c = seen.get(s);
  if (!c) { c = readContract(s); if (seen.size > 5000) seen.clear(); seen.set(s, c); }
  return c;
}
function readContract(s) {
  let m = WEEKLY.exec(s);
  if (m) { const mo = MON_CODE[m[3]] || Number(m[3]); return { root: m[1], strike: Number(m[5]), type: m[6], expiry: `20${m[2]}-${String(mo).padStart(2, "0")}-${m[4]}`, monthly: false }; }
  m = MONTHLY.exec(s);
  if (m) return { root: m[1], strike: Number(m[4]), type: m[5], expiry: `20${m[2]}-${String(MON.indexOf(m[3]) + 1).padStart(2, "0")}`, monthly: true };
  return { root: s.includes("BANKNIFTY") ? "BANKNIFTY" : s.includes("NIFTY") ? "NIFTY" : s.includes("SENSEX") ? "SENSEX" : "", strike: null, type: s.endsWith("CE") ? "CE" : s.endsWith("PE") ? "PE" : "", expiry: "", monthly: false };
}

function isShort(r, sid, entry, sl, tp) {
  const d = String(r.trade_direction || "").toUpperCase();
  if (d === "SHORT" || d === "SELL") return true;
  if (BOUGHT.has(sid) || INDEX_STOP.has(sid)) return false;
  if (d) return sl > entry && tp > 0 && tp < entry;   // /paper_trades writes LONG into old rows that stored no side
  return sl > 0 && entry > 0 ? sl > entry : /^SCALP/.test(sid);
}

function toLeg(r, range, n0) {
  const sid = canonSid(r.strategy_id || r.strategy_name), sym = r.symbol || r.tradingsymbol || "";
  const entry = num(r.entry_price), exit = num(r.exit_price), sl = num(r.sl_price), tp = num(r.tp_price), done = num(r.qty) || 0;
  const n = range.times ? range.times(r) || 1 : 1, qty = done * n;   // n: the lots simulated on the Trades page
  const c = contract(sym), size = num(r.lot_size) || lotOf(c) || 0, short = isShort(r, sid, entry || 0, sl || 0, tp || 0);
  const entryTs = num(r.entry_time) || 0, exitTs = num(r.exit_time), open = !exitTs && !DONE.has(String(r.state || "").toUpperCase());
  let gross = open ? null : num(r.pnl_value);
  if (gross !== null) gross *= n;
  if (!open && !gross && range.book !== "PAPER" && entry && exit && qty) gross = (short ? entry - exit : exit - entry) * qty;   // Analytics works a missing P&L out, the Trades page never did
  const at = exitTs || entryTs;
  return { row: r, n: n0, times: n, id: String(r.paper_trade_id ?? r.trade_id ?? `${r.entry_time}_${sym}`), sid, symbol: sym, key: priceKey(sym), ...c, short, qty,
    lots: done && size && done % size === 0 ? done / size : num(r.lots), entry, exit, sl: sl > 0 ? sl : null, tp: tp > 0 ? tp : null, indexStop: INDEX_STOP.has(sid),
    entryTs, exitTs, reason: String(r.exit_reason || "").toUpperCase(), open, gross,
    charges: open ? null : range.chargesOf ? range.chargesOf(r, n) : num(r.total_charges), est: !!range.chargesOf || !!r.charges_est,
    atBroker: !!r.sl_order_id, inRange: !open && (r.in_range !== undefined ? r.in_range !== false : (range.from == null || at >= range.from) && (range.to == null || at < range.to)) };
}

function kindOf(legs, sid) {
  const sold = legs.filter((l) => l.short), bought = legs.filter((l) => !l.short), has = (ls, t) => ls.some((l) => l.type === t);
  const word = (t) => (t === "CE" ? "call" : t === "PE" ? "put" : "option");
  if (has(sold, "CE") && has(sold, "PE")) return !bought.length ? "Strangle" : TIGRIS.has(sid) ? "Strangle with wings" : "Iron condor";
  const one = (sold[0] || bought[0]).type;
  if (sold.length) return bought.some((l) => l.type === one) ? (one === "CE" ? "Call spread" : "Put spread") : `Sold ${word(one)}`;
  return has(bought, "CE") && has(bought, "PE") ? "Bought call and put" : `Bought ${word(one)}`;
}
/** What the position is called. A standard user reads the name its legs alone give it, the same for every strategy. */
export const positionName = (t, admin) => (admin || !TIGRIS.has(t.sid) || !/wings/.test(t.kind) ? t.kind : "Iron condor");

/* ── how it ended, in plain words ── the first line that fits names the trade */
const ENDED = [
  [/^(MANUAL|MANUAL_EXIT|KILL|KILL_SWITCH|SQUARE_?OFF|USER)$/, "Closed by you"],
  [/^BROKER_/, "Closed at the broker"],
  [/^(UNWIND|ENTRY_\w+)$/, "Entry not completed"],
  [/^READING$/, "Signal gone"], [/^INDEX_SL$/, "Index went against it"], [/^INDEX_TP$/, "Index went far enough"],   // ── EMBER_F_20270101 ── before "Stop hit": these are marks of the index, not the option's stop and target
  [/^(MTC_COST|NOON_BE)$/, "Stop at the entry price"],
  [/^(MAX_LOSS|MTC_MARKET_OUT|IV_SL\w*|(\w+_)?SL(_HIT)?)$/, "Stop hit"],
  [/^(MAX_PROFIT|(\w+_)?TARGET|(\w+_)?TP(_HIT)?)$/, "Target reached"],
  [/^(MTM_)?BANK$/, "Profit booked"],
  [/TRAIL/, "Trailing stop"],
  [/^(FLIP|SIGNAL_EXIT|XOVER|EMA_EXIT|SUPERTREND|ST_FLIP\w*)$/, "Signal changed"],
  [/^NEXT_OPEN$/, "Closed at the open"],
  [/^NEXT_MORNING$/, "Sold the next morning"], [/^MAKE_ROOM$/, "Sold for the weekend or evening trade"],   // ── SNX_V1_20261228 ── ── SNX_WEEKEND_20261229 ──
  [/^EXPIR/, "Expiry"],
  [/^EOD/, "End of day"],
  [/^(MTM_CUT|\w*TIME)$/, "Time limit"],
  [/^HEDGE_FLAT$/, "Protection sold"],
  [/^STALE/, "Closed by the app's check"],
];
const OPENLY = 3;                                // the first three say nothing about a strategy's rules
export function endedWords(reason, admin) {
  const r = String(reason || "").toUpperCase(), i = r ? ENDED.findIndex(([re]) => re.test(r)) : -1;
  if (i < 0) return admin && r ? r.replace(/_/g, " ") : "Closed";   // an admin reads the app's own word where no words of ours fit
  return !admin && i >= OPENLY ? "Closed" : ENDED[i][1];
}
const rank = (r) => { const i = ENDED.findIndex(([re]) => re.test(r)); return i < 0 ? ENDED.length : i; };
function endedBy(legs) {                         // the wings only follow: HEDGE_FLAT counts when nothing else closed
  const real = legs.filter((l) => l.reason && l.reason !== "HEDGE_FLAT"), ls = real.length ? real : legs;
  const last = Math.max(...ls.map((l) => l.exitTs || 0));
  return ls.filter((l) => (l.exitTs || 0) >= last - 120).sort((a, b) => rank(a.reason) - rank(b.reason))[0].reason;
}

const add = (ls, k) => ls.reduce((s, l) => s + (l[k] || 0), 0);
function toTrade(key, legs) {
  const opened = Math.min(...legs.map((l) => l.entryTs));
  for (const l of legs) l.late = l.entryTs - opened > WINDOW_S;   // an adjustment or a re-entry
  legs.sort((a, b) => (a.late || b.late ? a.entryTs - b.entryTs : 0) || b.short - a.short || (a.type < b.type ? -1 : a.type > b.type ? 1 : 0));
  const openLegs = legs.filter((l) => l.open), closed = legs.filter((l) => !l.open), priced = closed.filter((l) => l.gross != null);
  const here = priced.filter((l) => l.inRange), away = priced.filter((l) => !l.inRange), base = legs.find((l) => l.short) || legs[0];
  const last = (priced.length ? priced : closed).reduce((a, l) => (!a || (l.exitTs || l.entryTs) >= (a.exitTs || a.entryTs) ? l : a), null);
  const open = openLegs.length > 0, gross = add(priced, "gross"), charges = add(priced, "charges");
  return { id: `${legs[0].sid}|${key}`, sid: legs[0].sid, legs, kind: kindOf(legs, legs[0].sid), root: legs[0].root, lots: base.lots, times: base.times, qty: base.qty,
    openedTs: opened, closedTs: open || !last ? null : last.exitTs || last.entryTs, reason: open ? "" : endedBy(closed), open,
    gross, charges, net: gross - charges, est: priced.some((l) => l.est || l.charges == null), unpriced: closed.length - priced.length,
    here: { gross: add(here, "gross"), charges: add(here, "charges"), legs: here.length }, away: away.length ? add(away, "gross") - add(away, "charges") : null,
    listed: open || closed.some((l) => l.inRange), counts: !open && !!priced.length && last.inRange };   // won or lost once its LAST leg closed inside the chosen days
}

/** rows of one page → its trades, newest first. book PAPER leaves LIVE rows out and LIVE leaves PAPER rows out; a row without trade_mode belongs to the book asked for.
 *  from / to: epoch seconds, `to` not included; a row's own in_range (Analytics) goes before them.
 *  chargesOf(row, n) and times(row): the Trades page works its charges out itself and can show a strategy with n times its lots. */
export function groupTrades(rows, { book, from = null, to = null, chargesOf = null, times = null } = {}) {
  const range = { book, from, to, chargesOf, times }, sets = new Map(), loose = new Map(), other = { PAPER: "LIVE", LIVE: "PAPER" }[book];
  let n = 0;                                    // where the row stood: legs that closed in the same second keep that order in the curve
  const put = (m, k, v) => { const a = m.get(k); if (a) a.push(v); else m.set(k, [v]); };
  for (const r of rows || []) {
    if (other && String(r.trade_mode || "").toUpperCase() === other) continue;
    const l = toLeg(r, range, n++);
    if (r.group_id && BY_GROUP.has(l.sid)) put(sets, `${l.sid}|g:${r.group_id}`, l);
    else if (BY_TIME.has(l.sid)) put(loose, l.sid, l);
    else put(sets, `${l.sid}|r:${l.id}`, l);
  }
  for (const [sid, ls] of loose) {
    let first = -Infinity;
    for (const l of ls.sort((a, b) => a.entryTs - b.entryTs)) {
      const own = l.entryTs - first > WINDOW_S;
      if (own && (l.open || l.gross !== null)) first = l.entryTs;   // a leg closed without a price starts no trade, as on the Statement
      put(sets, `${sid}|t:${own ? l.entryTs : first}`, l);
    }
  }
  return [...sets].map(([k, ls]) => toTrade(k.slice(k.indexOf("|") + 1), ls)).sort((a, b) => b.openedTs - a.openedTs);
}

/** ── CLOSED_LIKE_TRADES_20261230 ── (TD-430) the legs of ONE closed position, as the Dashboard's list gets them, as a trade of this page: the server has grouped them already */
export function tradeOf(rows, sid, book, id) {
  const range = { book, from: null, to: null, chargesOf: (r) => num(r.charges), times: null };
  return toTrade(String(id), rows.map((r, i) => toLeg({ strategy_id: sid, ...r, trade_id: `${id}#${i}` }, range, i)));
}

/** An open trade with the prices of now, before charges. pnl = its closed legs + its open legs; null while a price is missing. */
export function withPrices(t, prices) {
  if (!t.open) return t;
  let live = 0, known = true;
  const legs = t.legs.map((l) => {
    if (!l.open) return l;
    const now = num(prices[l.key]), pnl = now && l.entry != null ? (l.short ? l.entry - now : now - l.entry) * l.qty : null;
    if (pnl === null) known = false; else live += pnl;
    return { ...l, now: now || null, gross: pnl };
  });
  return { ...t, legs, live: known ? live : null, pnl: known ? t.gross + live : null };
}

/* ── a leg in words ── */
const px = (v) => v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const MONTH = (n) => MON[n - 1][0] + MON[n - 1].slice(1).toLowerCase();
/** "Sold 25,050 CE" */
export const legName = (l) => `${l.short ? "Sold" : "Bought"} ${l.strike === null ? l.symbol || "?" : `${l.strike.toLocaleString("en-IN")} ${l.type}`}`;
/** "24 Nov"; a monthly contract's name holds no day: "Dec" */
export const expiryName = (l) => { const [, m, d] = l.expiry.split("-"); return m ? `${d ? `${Number(d)} ` : ""}${MONTH(Number(m))}` : ""; };
/** The saved stop is the one of the entry: the condors move the other sold leg's stop to its entry price, Bobbin trails its second half, and neither writes it back. ── UI_CHECK_20261228 ── stop_now: the server put the stop of now in (live_stops.py). */
export const stopMoved = (t, l) => !l.row.stop_now && (/^IC_/.test(t.sid) ? l.short && t.legs.some((x) => x.short && !x.open) : /^BB_/.test(t.sid));
/** Stop and target of a leg for an admin. Tigris, wings and hedges have none of their own (0 in the row): a dash. */
export function levels(l, moved = false) {
  return { stop: l.sl === null ? "—" : l.indexStop ? `index ${Math.round(l.sl).toLocaleString("en-IN")}` : `${px(l.sl)}${moved ? " at the start" : ""}`, target: l.tp === null ? "—" : px(l.tp) };
}
const points = (v) => (v >= 10 ? String(Math.round(v)) : v.toFixed(1).replace(/\.0$/, ""));
const left = (v) => (v > 0 ? `${points(v)} points away` : "reached");
/** "145 points away" from its stop, from its target: never a sign and never a colour. "" where there is nothing to measure */
export function distances(l, now, moved = false) {
  if (!l.open || now == null) return { stop: "", target: "" };
  return { stop: l.sl === null || l.indexStop || moved ? "" : left(l.short ? l.sl - now : now - l.sl), target: l.tp === null ? "" : left(l.short ? now - l.tp : l.tp - now) };
}

/** the money of the page: closed = every leg closed in the chosen days, after charges; open = the open legs, before charges (null while a price is missing) */
export function figures(trades, prices) {
  const now = trades.filter((t) => t.open).map((t) => withPrices(t, prices)), sum = (k) => trades.reduce((s, t) => s + t.here[k], 0);
  return { open: now.some((t) => t.live === null) ? null : now.reduce((s, t) => s + t.live, 0), closed: sum("gross") - sum("charges"), gross: sum("gross"), charges: sum("charges"),
    est: trades.some((t) => t.here.legs && t.est), openTrades: now.length, closedTrades: trades.filter((t) => !t.open && t.listed).length };
}

/** win rate and the rest over whole trades (after charges), in the order they closed */
export function tradeStats(trades) {
  const done = trades.filter((t) => t.counts).sort((a, b) => a.closedTs - b.closedTs), nets = done.map((t) => t.net);
  const won = nets.filter((v) => v > 0), lost = nets.filter((v) => v < 0), sum = (a) => a.reduce((x, y) => x + y, 0);
  let w = 0, l = 0, bestW = 0, bestL = 0;
  for (const v of nets) { w = v > 0 ? w + 1 : 0; l = v < 0 ? l + 1 : 0; bestW = Math.max(bestW, w); bestL = Math.max(bestL, l); }
  const avgWin = won.length ? sum(won) / won.length : 0, avgLoss = lost.length ? sum(lost) / lost.length : 0, up = sum(won), down = -sum(lost);
  const legs = trades.flatMap((t) => t.legs).filter((x) => !x.open && x.inRange && x.gross != null);
  return { closed: done.length, won: won.length, lost: lost.length, winRate: done.length ? (won.length / done.length) * 100 : null, avgWin, avgLoss,
    best: won.length ? Math.max(...won) : 0, worst: lost.length ? Math.min(...lost) : 0, bestWinStreak: bestW, bestLossStreak: bestL,
    profitFactor: down > 0 ? up / down : up > 0 ? Infinity : 0, riskPerTrade: avgWin > 0 ? (Math.abs(avgLoss) / avgWin) * 100 : 0,
    legsWon: legs.filter((x) => x.gross > 0).length, legsLost: legs.filter((x) => x.gross < 0).length, legs: legs.length };
}

/* ── UI_TRADES_20261225 ── (TD-359) the money of the period leg by leg, before charges, in the order the legs closed */
const done = (l) => !l.open && l.inRange && l.gross != null, endOf = (l) => l.exitTs || l.entryTs;
/** the curve, its last value, its largest fall from a high and the most days it took to get back above one; net: after the charges of each leg */
export function moneyCurve(trades, net = false) {
  const legs = trades.flatMap((t) => t.legs).filter(done).sort((a, b) => endOf(a) - endOf(b) || a.n - b.n);
  let value = 0, high = 0, fall = 0, days = 0, since = null;
  const points = legs.map((l) => {
    const ts = endOf(l);
    value += l.gross - (net ? l.charges || 0 : 0);
    if (value > high) { if (since) days = Math.max(days, Math.round((ts - since) / 86400)); high = value; since = null; }
    else { fall = Math.max(fall, high - value); since = since || ts; }
    return { ts, value };
  });
  return { points, value, fall, days };
}
/** per month the money of its legs (pnl: before charges) and its whole trades; monthOf(ts) → "2026-11" */
export function monthsOf(trades, monthOf) {
  const m = new Map(), of = (ts) => { const k = monthOf(ts); if (!m.has(k)) m.set(k, { month: k, pnl: 0, charges: 0, trades: 0, won: 0 }); return m.get(k); };
  for (const t of trades) {
    for (const l of t.legs) if (done(l)) { const x = of(endOf(l)); x.pnl += l.gross; x.charges += l.charges || 0; }
    if (t.counts) { const x = of(t.closedTs); x.trades++; if (t.net > 0) x.won++; }
  }
  return [...m.values()].sort((a, b) => (a.month < b.month ? -1 : 1));
}
/** calls against puts, leg by leg, before charges, in the shape of breakdownBy */
export function bySide(trades) {
  const m = new Map();
  for (const l of trades.flatMap((t) => t.legs)) if (done(l)) {
    const k = l.type === "CE" ? "Calls" : l.type === "PE" ? "Puts" : "Other", e = m.get(k) || { name: k, trades: 0, hits: 0, misses: 0, profit: 0, loss: 0 };
    m.set(k, e); e.trades++;
    if (l.gross > 0) { e.hits++; e.profit += l.gross; } else { e.misses++; e.loss += l.gross; }
  }
  return ["Calls", "Puts", "Other"].filter((k) => m.has(k)).map((k) => m.get(k));
}
/** the chosen strategies side by side, best first, and all of them together: money after charges, the fall too. days = the end of each day of the line */
export function sideBySide(trades, sids, dayOf) {
  const of = (ts, sid) => { const s = tradeStats(ts), f = figures(ts, {}), c = moneyCurve(ts, true);
    return { sid, open: f.openTrades, closed: s.closed, won: s.won, lost: s.lost, winRate: s.winRate, legs: s.legs, gross: f.gross, charges: f.charges, net: f.closed, fall: c.fall, points: c.points }; };
  const total = of(trades, ""), days = new Map(total.points.map((p) => [dayOf(p.ts), p.value]));
  return { rows: sids.map((sid) => of(trades.filter((t) => t.sid === sid), sid)).sort((a, b) => b.net - a.net), total, days: [...days].map(([day, value]) => ({ day, value })) };
}
/** "17 min", "1 h 17 min", "3 days 5 h" */
export function heldFor(from, to) {
  const min = Math.max(0, Math.floor((to - from) / 60)), h = Math.floor(min / 60), d = Math.floor(h / 24);
  return d ? `${d} day${d === 1 ? "" : "s"}${h % 24 ? ` ${h % 24} h` : ""}` : h ? `${h} h${min % 60 ? ` ${min % 60} min` : ""}` : `${min} min`;
}

/** whole trades by weekday, instrument or month, in the shape BreakdownPanel draws */
export function breakdownBy(trades, keyOf, order) {
  const m = new Map();
  for (const t of trades) if (t.counts) {
    const k = keyOf(t), e = m.get(k) || { name: k, trades: 0, hits: 0, misses: 0, profit: 0, loss: 0 };
    m.set(k, e); e.trades++;
    if (t.net > 0) { e.hits++; e.profit += t.net; } else if (t.net < 0) { e.misses++; e.loss += t.net; }
  }
  return order ? order.filter((k) => m.has(k)).map((k) => m.get(k)) : [...m.values()].sort((x, y) => y.trades - x.trades);
}

/* ── find a trade: code name, position, strike, expiry, the day it opened or closed ── */
const MONTHS_RE = MON.join("|").toLowerCase();
const DAY_MON = new RegExp(`\\b0?(\\d{1,2})[ -]?(${MONTHS_RE})[a-z]*`, "g"), MON_DAY = new RegExp(`\\b(${MONTHS_RE})[a-z]* 0?(\\d{1,2})\\b`, "g");
const words = (s) => String(s || "").toLowerCase().replace(/,/g, "").replace(DAY_MON, "$1$2").replace(MON_DAY, "$2$1").split(/\s+/).filter(Boolean);
const istDay = (ts) => { const d = new Date((ts + 19800) * 1000), y = d.getUTCFullYear(), m = d.getUTCMonth(), n = d.getUTCDate(), p = (v) => String(v).padStart(2, "0");
  return `${n}${MON[m]} ${y} ${["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][d.getUTCDay()]} ${n}/${m + 1}/${y} ${p(n)}/${p(m + 1)}/${y} ${y}-${p(m + 1)}-${p(n)}`; };
/** extra: the names this user may see. A standard user's text holds no ids and no reasons: a search must not answer what the page hides. */
export function findText(t, extra = "", admin = false) {
  const legs = t.legs.map((l) => { const [y, m, d] = l.expiry.split("-"); return `${l.strike ?? ""} ${l.strike ?? ""}${l.type} ${l.type} ${l.type === "CE" ? "call" : l.type === "PE" ? "put" : ""} ${d ? Number(d) : ""}${m ? MON[m - 1] : ""} ${y || ""} ${l.key}`; });
  return ` ${words(`${extra} ${positionName(t, admin)} ${t.root} ${legs.join(" ")} ${istDay(t.openedTs)} ${t.closedTs ? istDay(t.closedTs) : ""}`).join(" ")} `;
}
export const finds = (text, query) => words(query).every((w) => text.includes(` ${w}`));
