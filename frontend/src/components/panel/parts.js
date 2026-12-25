// frontend/src/components/panel/parts.js — ── UI_ONE_LOOK_20261225 ── (TD-360, findings 10, 29 and 34)
// The pieces every strategy's model is built from (models.js): a leg, the progress bars, the facts and the notes. Plain JS, no React.
// c = { admin, ltp, now, mode, rows }. What tells a rule (a stop, a target, a distance, a reason, a time) is made for an admin only:
// c.admin is asked here, at the one place where such a figure enters a leg or a bar.
import { count, fmtDay, fmtMoney, fmtPct, fmtPrice, fmtTime, fmtWhen, toMs } from "../kit/format";
import { closedWords, contract, expiryWords, listWords, lotsOf, num, pointsWords, priceKey, strikeWords } from "./words";

const IST_MS = 330 * 60000, DAY_MS = 86400000, OLD_PRICE_S = 60;
export const dayStart = (now) => Math.floor((now + IST_MS) / DAY_MS) * DAY_MS - IST_MS;
export const today = (now) => new Date(now + IST_MS).toISOString().slice(0, 10);
export const clamp = (v) => Math.max(0, Math.min(100, v));
/** the price that ticks between two reads */
export const tick = (c, symbol) => { const v = c.ltp?.[priceKey(symbol)]; return typeof v === "number" && v > 0 ? v : null; };
const above0 = (v) => { const n = num(v); return n !== null && n > 0 ? n : null; };

export function modeOf(m) { const x = String(m || "").toUpperCase(); return x === "PAPER_LIVE" ? "LIVE" : x === "LIVE" || x === "PAPER" || x === "OFF" ? x : null; }

/** How far a price has come from the entry to a level, 0 to 100; null when nobody can say. up: the level lies above the entry. */
export function wayTo(entry, now, level, up) {
  if (entry === null || now === null || level === null) return null;
  const span = up ? level - entry : entry - level;
  return span > 0 ? clamp(((up ? now - entry : entry - now) / span) * 100) : null;
}

/** One leg. o: symbol, sold, qty, entry, now, state OPEN | CLOSED | DEAD | anything else = on its way, exit, exitTs, reason, stop, stopText,
 *  way, wayNote, strike, cp, expiry, age (seconds of an old price), tags, sim (shown for reference, nothing was traded), paper (it stands beside a
 *  LIVE trade: shown, but neither counted nor closed with it), protection, trail. */
export function leg(c, o) {
  const k = contract(o.symbol), sold = !!o.sold, state = o.state || "OPEN", open = state === "OPEN", done = state === "CLOSED" || state === "DEAD";
  const entry = num(o.entry), qty = num(o.qty) || 0, now = open ? num(o.now) : null, exit = done ? num(o.exit) : null, px = open ? now : exit;
  const pnl = o.pnl !== undefined ? num(o.pnl) : px === null || entry === null ? null : (sold ? entry - px : px - entry) * qty;
  const stop = c.admin && open ? above0(o.stop) : null, what = strikeWords(o.symbol, o.strike, o.cp);
  const way = !c.admin || !open ? null : o.way !== undefined ? o.way : wayTo(entry, now, stop, sold);
  const gap = stop !== null && now !== null ? (sold ? stop - now : now - stop) : null;
  return {
    key: String(o.key ?? o.symbol), sold, what, name: `${sold ? "Sold" : "Bought"} ${what}`, cp: o.cp || k.type, expiry: expiryWords(o.expiry || k.expiry),
    lots: lotsOf(o.symbol, qty), qty, entry, now, old: open && now !== null && num(o.age) > OLD_PRICE_S ? fmtTime(c.now - o.age * 1000) : "", open, done, waits: !open && !done,
    stop, stopText: !c.admin || !open ? "" : o.stopText || (stop === null ? "" : fmtPrice(stop)), way,
    wayNote: !c.admin || !open ? "" : o.wayNote || (way === null && gap !== null ? (gap > 0 ? `${pointsWords(gap)} away` : "at the stop") : ""), wayBad: c.admin && !!o.wayBad,
    pnl, tags: [...(o.tags || []), o.paper && "on paper, not counted"].filter(Boolean), exit, exitTs: num(o.exitTs), sim: !!o.sim, paper: !!o.paper, protection: !!o.protection, trail: c.admin && open ? o.trail || null : null,
    ended: state === "DEAD" ? "not filled" : done ? closedWords({ at: o.exitTs, px: exit, reason: o.reason, admin: c.admin }) : state === "OPEN" ? "" : "waiting for the fill",
  };
}
/** the legs of the trade itself */
export const counted = (legs) => legs.filter((l) => !l.sim && !l.paper);
/** open legs first, sold before bought, the leg that only protects after the others; then the closed ones as they closed */
export function inOrder(legs) {
  const rank = (l) => (l.done ? 10 : 0) + (l.sim ? 4 : 0) + (l.sold ? 0 : l.protection ? 1 : 2);
  return legs.map((l, i) => [l, i]).sort(([a, i], [b, j]) => rank(a) - rank(b) || (a.done ? (a.exitTs || 0) - (b.exitTs || 0) : 0) || i - j).map(([l]) => l);
}

/** What a position is called, by the legs that were really traded. */
export function kindOf(legs, tigris = false) {
  const real = counted(legs), ls = real.length ? real : legs, sold = ls.filter((l) => l.sold), bought = ls.filter((l) => !l.sold), has = (a, t) => a.some((l) => l.cp === t);
  const word = (t) => (t === "CE" ? "call" : t === "PE" ? "put" : "option");
  if (!ls.length) return "";
  if (has(sold, "CE") && has(sold, "PE")) return !bought.length ? "Strangle" : tigris ? "Strangle with wings" : "Iron condor";
  const one = (sold[0] || bought[0]).cp;
  if (sold.length) return bought.some((l) => l.cp === one) ? (one === "CE" ? "Call spread" : "Put spread") : `Sold ${word(one)}`;
  return has(bought, "CE") && has(bought, "PE") ? "Bought call and put" : `Bought ${word(one)}`;
}
/** the size of the trade: its first sold leg, else its first leg */
export function sizeOf(legs) {
  const real = counted(legs), l = real.find((x) => x.sold && !x.done) || real.find((x) => x.sold) || real.find((x) => !x.done) || real[0];
  return l ? { lots: l.lots, qty: l.qty } : { lots: null, qty: null };
}

/* ── the progress bars ── { key, left, end, pct 0..100 | null (no price yet), from (where the fill starts), zero (a mark), tone good | risk, note } */
export const NO_PRICE = "Waiting for a price";
const of100 = (v) => `${Math.round(v)}%`;

export function targetBar(l, target) {
  const t = num(target);
  if (!l || t === null || l.entry === null) return null;
  const pct = wayTo(l.entry, l.now, t, !l.sold), word = l.sold ? "Sold" : "Bought";
  return { key: "target", tone: "good", pct, end: `Target ${fmtPrice(t)}`, left: `${word} at ${fmtPrice(l.entry)}${l.now === null ? "" : `, now ${fmtPrice(l.now)}`}`,
    note: l.now === null ? NO_PRICE : pct === null ? "" : `${of100(pct)} of the way to the target` };
}
export function stopBar(l) {
  if (!l || l.stop === null || l.entry === null) return null;
  const gap = l.now === null ? null : l.sold ? l.stop - l.now : l.now - l.stop;
  return { key: "stop", tone: "risk", pct: l.way, end: `Stop ${fmtPrice(l.stop)}`, left: gap === null ? "Distance to the stop" : gap > 0 ? `${pointsWords(gap)} to the stop` : gap === 0 ? "At the stop" : `${pointsWords(gap)} past the stop`,
    note: l.now === null ? NO_PRICE : l.way === null ? "" : `${of100(l.way)} of the way to the stop` };
}
/** For everybody: what the sold legs brought against what they cost now. Both prices stand in the table under it, so it tells no rule. */
export function premiumBar(legs) {
  const s = counted(legs).filter((l) => l.open && l.sold && l.entry > 0);
  if (!s.length) return null;
  const even = s.every((l) => l.qty === s[0].qty), sum = (k) => s.reduce((a, l) => a + l[k] * (even ? 1 : l.qty), 0), say = (v) => (even ? fmtPrice(v) : fmtMoney(v, { sign: false }));
  const got = sum("entry"), cost = s.some((l) => l.now === null) ? null : sum("now"), won = cost === null ? 0 : ((got - cost) / got) * 100;
  return { key: "premium", tone: won < 0 ? "risk" : "good", pct: cost === null ? null : clamp(Math.abs(won)), end: "All of it at 0",
    left: `Sold ${even ? "at" : "for"} ${say(got)}${s.length > 1 ? " together" : ""}${cost === null ? "" : `, now ${say(cost)}. A falling price is profit.`}`,
    note: cost === null ? NO_PRICE : `${of100(Math.abs(won))} of the sold premium ${won < 0 ? "lost" : "earned"}` };
}
/** A bought option without a target to show: the change of its price, and no end that would give a rule away. */
export function changeBar(l) {
  if (!l || !(l.entry > 0)) return null;
  const ch = l.now === null ? null : ((l.now - l.entry) / l.entry) * 100;
  return { key: "change", tone: ch < 0 ? "risk" : "good", pct: ch === null ? null : clamp(Math.abs(ch)), end: ch === null ? "" : fmtPct(ch, { sign: true }),
    left: `Bought at ${fmtPrice(l.entry)}${l.now === null ? "" : `, now ${fmtPrice(l.now)}`}`, note: ch === null ? NO_PRICE : ch < 0 ? "below the price paid" : "above the price paid" };
}
/** The day of a basket: its P&L between the day's stop and the amount at which it takes the profit. */
export function dayBar(pnl, stop, target, takes) {
  const s = above0(stop), t = above0(target);
  if (s === null && t === null) return null;
  if (s === null) return { key: "day", tone: "good", pct: pnl === null ? null : clamp((pnl / t) * 100), left: pnl === null ? "The day's profit" : `${fmtMoney(pnl)} today`, end: `${takes} ${fmtMoney(t)}`, note: pnl === null ? NO_PRICE : `${of100(clamp((pnl / t) * 100))} of the way` };
  const left = pnl === null ? "Distance to the day's stop" : pnl > -s ? `${fmtMoney(pnl + s, { sign: false })} to the day's stop` : "At the day's stop";
  if (t === null) { const pct = pnl === null ? null : clamp((-pnl / s) * 100); return { key: "day", tone: "risk", pct, left, end: `Day's stop ${fmtMoney(-s)}`, note: pnl === null ? NO_PRICE : `${of100(pct)} of the way to the day's stop` }; }
  const zero = (s / (s + t)) * 100, at = pnl === null ? null : clamp(((pnl + s) / (s + t)) * 100);
  return { key: "day", tone: pnl < 0 ? "risk" : "good", zero, from: at === null ? zero : Math.min(zero, at), pct: at === null ? null : Math.abs(at - zero), start: `Day's stop ${fmtMoney(-s)}`, left: "", end: `${takes} ${fmtMoney(t)}`,
    note: pnl === null ? NO_PRICE : pnl < 0 ? `${left}, ${of100(clamp((-pnl / s) * 100))} of the way` : `${of100(clamp((pnl / t) * 100))} of the way to the profit` };
}

/* ── facts: [label, text, tone good | bad | nothing] ── */
export const moneyFact = (label, v) => (num(v) === null ? null : [label, fmtMoney(v), v > 0 ? "good" : v < 0 ? "bad" : undefined]);
/** the Dashboard's row of this strategy for one book: its highest today and when it went in */
export const rowOf = (c, id, book) => (c.rows || []).find((r) => r.id === id && r.book === book && !r.error) || null;
/** When the open trade began, off the Dashboard's row: sure only while it is the day's first one, or while its entry is the last thing that happened. */
export function entryOf(row) {
  if (!row) return null;
  if (!row.closed_trades && row.first_entry_ts) return row.first_entry_ts;
  return row.last_event?.kind === "entry" ? row.last_event.ts : null;
}
export function sinceFact(c, ts, day) {
  if (toMs(ts) !== null) return ["In a trade since", fmtWhen(ts, { now: c.now })];
  return day ? ["In a trade since", day === today(c.now) ? "today" : fmtDay(day, { now: c.now })] : null;
}
/** The Dashboard's row counts the strategy's whole day. After an earlier trade of today that is not the open trade's own highest: it says so, and is
 *  not compared with the open trade's P&L. Without one the P&L that ticks may be newer than the row. */
export function highFact(row, open) {
  const n = num(row?.peak);
  return n === null ? null : row.closed_trades > 0 ? moneyFact("Highest of the day, all trades", n) : moneyFact("Highest today", open === null ? n : Math.max(n, open));
}
/** What the trade ends with if each stop is hit now: what is booked, and every open leg with a stop at its stop. Protection is not counted. */
export function stopFact(c, legs, booked = 0) {
  const s = c.admin ? counted(legs).filter((l) => l.open && !l.protection && l.stop !== null && l.entry !== null) : [];
  return s.length ? moneyFact(s.length > 1 ? "If every stop is hit" : "If the stop is hit", booked + s.reduce((a, l) => a + (l.sold ? l.entry - l.stop : l.stop - l.entry) * l.qty, 0)) : null;
}
export const splitFacts = (booked, open) => [moneyFact("Closed legs", booked), open === null ? null : moneyFact("Still open", open)];
export const closedFact = (v, n, after) => (n ? moneyFact(`Closed today, ${after ? "after" : "before"} charges`, v) : null);

/* ── notes: { tone red | amber | quiet, title, text } ── */
export const note = (tone, title, text = "") => ({ tone, title, text });
export const LOOK = "Look at it in Kite (or Angel One).";
export function bookNotes(mode, book, open) {
  if (!open || !book || !mode || mode === book) return [];
  if (book === "LIVE") return [{ byHand: true, ...note("amber", `This trade is LIVE, although the strategy is ${mode === "OFF" ? "off" : "on PAPER"} now.`, "The app keeps watching it and closes it with real orders. The setting counts from the next trade.") }];
  return [note("quiet", "This trade is on PAPER.", mode === "OFF" ? "The strategy is off: the app still closes this trade, and opens no new one." : "The strategy trades LIVE from its next trade.")];
}
/** Nobody is there to close it: said first and in red. */
export const unwatched = (name, book) => note("red", "Nothing is watching this open trade.", [`${name} is not running, so it does not close by itself.`, book === "PAPER" ? "" : LOOK].filter(Boolean).join(" "));
export const unguarded = () => note("amber", "No order at the broker guards this trade.", "Only the app closes it, so keep the app running.");
/** the same for a strategy that never has one: not a fault, so it is said quietly */
export const ownExits = () => ({ ...unguarded(), tone: "quiet" });
/** An entry that ended half way. open: how many of its legs are still open */
export const brokenOff = (open, book, running) => (open
  ? note("red", `Today's entry was broken off, and ${count(open, "leg")} ${open === 1 ? "is" : "are"} still open.`, [running && `The app keeps trying to close ${open === 1 ? "it" : "them"}.`, book !== "PAPER" && LOOK].filter(Boolean).join(" "))
  : note("amber", "Today's entry was broken off.", `Not every leg was filled. The app closes what was already filled${book === "PAPER" ? "." : "; check the positions at your broker."}`));
export const NOT_RUNNING = "Not running: the app is still starting, waits for the broker login, or the strategy is off";
export const OFF = "Off: no new trades until you turn it on in Settings";
/** A strategy that holds a trade looks at it every few seconds. */
export const silent = (c, heartbeat, name, open) => {
  const at = toMs(heartbeat);
  if (at === null || c.now - at <= 20000) return null;
  return open ? note("amber", `This trade was last checked at ${fmtTime(at)}.`, c.now - at > 120000 ? LOOK : "") : note("quiet", `${name} last answered at ${fmtTime(at)}.`);
};

/** The P&L of legs whose prices are known. A missing price of a leg that only protects leaves the rest standing, and says so. */
export function totalOf(legs, booked = 0) {
  const open = counted(legs).filter((l) => l.open), gone = open.filter((l) => l.pnl === null);
  if (gone.some((l) => !l.protection)) return { pnl: null, word: "waiting for prices" };
  return { pnl: booked + open.reduce((a, l) => a + (l.pnl || 0), 0), word: gone.length ? `without ${listWords(gone.map((l) => l.what))}: no price yet` : "" };
}
export { count };
