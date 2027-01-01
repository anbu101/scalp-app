// frontend/src/components/panel/modelsBought.js — ── UI_ONE_LOOK_20261225 ── (TD-360, finding 29)
// The strategies that hold one contract at a time (Outrider, Ember, Beacon, Sphinx, Breaker, Scenic, Scribe) or one on each side (Scala, which sells, and
// Harbor). Each takes its routes' own answers and gives the model of models.js.
import { num, pointsWords, priceKey, strikeWords } from "./words";
import { fmtDay, fmtMoney, fmtPrice, fmtTime, toMs } from "../kit/format";
import { NOT_RUNNING, NO_PRICE, OFF, bookNotes, changeBar, closedFact, count, counted, dayStart, entryOf, highFact, inOrder, kindOf, leg, modeOf, note, ownExits, premiumBar, rowOf, silent, sinceFact, sizeOf,
  stopFact, targetBar, tick, totalOf, unguarded, unwatched, wayTo } from "./parts";

const sideWord = (s) => (s === "CE" ? "call" : s === "PE" ? "put" : "option");
const rupees = (v) => `₹${Number(v).toLocaleString("en-IN")}`;
const words = (o, say) => Object.entries(o || {}).map(([k, v]) => `${v} ${say(k)}`).join(", ") || "none";
const ENDS = { TP: "target", SL: "stop", EOD: "end of day", KILL: "by you", MANUAL: "by you", BLOCK: "time limit", TIME: "time limit" };
const endWord = (k) => ENDS[k] || String(k).toLowerCase().replace(/_/g, " ");
/** big bar for a bought option: the way to its target (admin), else how its price has changed */
const boughtBar = (c, l, target) => (c.admin && num(target) > 0 && targetBar(l, target)) || changeBar(l);
const guardOf = (p) => ("gtt_id" in p ? !!p.gtt_id : "guarded" in p ? !!p.guarded : null);
/** today's closed rows of a route that sends its own rows */
const closedRows = (rows, pnl) => { const r = (rows || []).filter((t) => t.exit_price != null && t.state !== "OPEN"); return { n: r.length, v: r.reduce((s, t) => s + pnl(t), 0) }; };
const gross = (t) => ((t.exit_price ?? 0) - t.entry_price) * t.qty;
const planned = (why) => /^(DTE_SKIP|EXPIRY_SKIP)/.test(String(why || ""));

/** what Outrider, Beacon, Sphinx, Ember and Breaker have in common: one bought contract, a route that says whether the strategy is there */
function oneContract(id, d, c, { p, l, bars, mode, done, after, notes, waiting, details, since }) {
  // while it still reads its prices it has not looked yet whether it holds a trade; an open LIVE row of today without a trade in its memory: the same
  const open = !!p, stray = !open && (d.trades || []).some((t) => t.trade_mode === "LIVE" && t.state === "OPEN" && t.exit_price == null);
  const known = open || (!stray && (d.running ? d.ready !== false && d.phase !== "BOOTING" : mode === "OFF")), total = totalOf(open ? [l] : []), book = open ? modeOf(p.mode) : null, row = rowOf(c, id, book);
  return {
    mode, book, running: !!d.running, known, legs: open ? [l] : [], open, kind: open ? kindOf([l]) : "", lots: open ? num(p.lots) ?? l.lots : null, qty: open ? l.qty : null, done: false, bars,
    notes: [open && !d.running && unwatched(c.name, book), ...bookNotes(mode, book, open), d.running && silent(c, d.heartbeat_ts, c.name, open), ...notes(book)],
    pnl: open ? total.pnl : done.n ? done.v : null, pnlWord: open ? total.word : done.n ? `closed today, ${after ? "after" : "before"} charges` : "",
    facts: open ? [sinceFact(c, since), highFact(row, total.pnl), stopFact(c, [l]), closedFact(done.v, done.n, after)] : [],
    waiting: open ? null : mode === "OFF" ? OFF : !d.running ? NOT_RUNNING : waiting, details,
  };
}

/* ── Outrider ── GET /api/orb_v1/state. Its stop is a level of the index, not of the option. */
export function outrider(id, d, c) {
  const p = d.position, a = c.admin, cfg = d.cfg || {}, day = d.day || {}, lv = d.levels, mode = modeOf(d.running ? d.mode : c.mode), spot = tick(c, "NIFTY50") ?? num(d.spot?.ltp), done = closedRows(d.trades, gross);
  const room = a && p && spot !== null && num(p.sl_spot) ? (p.side === "CE" ? spot - p.sl_spot : p.sl_spot - spot) : null, used = (s) => (day.side_trades?.[s] ?? 0) >= (cfg.max_trades_per_side ?? 1);
  const l = p && leg(c, { symbol: p.symbol, cp: p.side, qty: p.qty, entry: p.entry, now: tick(c, p.symbol) ?? p.mark, stopText: num(p.sl_spot) ? `NIFTY ${fmtPrice(p.sl_spot)}` : "", way: null,
    wayNote: room === null ? "" : room > 0 ? `${pointsWords(room)} away` : "passed, waits for the minute's close", wayBad: room !== null && room < 3 });
  const ph = d.phase, skip = planned(d.refused), bad = (d.frozen || d.refused || ph === "PAUSED") && (a || !skip), from = cfg.entry_block_time || "12:00", late = cfg.eod_square_off || "13:00";
  const edges = lv ? [!used("CE") && `${fmtPrice(lv.high)} (buys a call)`, !used("PE") && `${fmtPrice(lv.low)} (buys a put)`].filter(Boolean) : [];
  const wait = bad ? (skip ? "No trade today: its rules leave this day out" : "No trades today") : !a ? "Waiting for the next entry" : day.pending_side ? `Going in: a ${sideWord(day.pending_side)}, waiting for the fill` : {
    PRE_OPEN: "Waiting for 09:30: until then NIFTY draws the day's opening range", WINDOW: "Watching the opening range until 09:30", NO_NEW_ENTRIES: `No new trades after ${from}`, DONE: "Done for today",
  }[ph] || (edges.length ? `Waiting for NIFTY to touch ${edges.join(" or ")}` : lv ? "Done for today: both sides were traded" : "No opening range today, so no trade");
  return oneContract(id, d, c, { p, l, mode, done, after: false, since: p?.entry_ts, waiting: wait, bars: p ? [boughtBar(c, l, p.tp)] : [],
    notes: (book) => [bad && !skip && note("amber", `${ph === "PAUSED" ? "Paused by a safety check" : "Paused: the day's price data did not pass the check"}: no new trades today.`, p ? "The open trade still closes by itself." : ""), p && book === "LIVE" && ownExits()],
    details: [
      ["Rule", `buys a weekly option when NIFTY touches either end of its first 15 minutes; target +${cfg.target_value ?? 50}%, stop ${cfg.sl_pct ?? 0.04}% of NIFTY at a minute's close; out by ${late}`],
      ["Limits", `no new trades from ${from}; price ${rupees(cfg.premium_min ?? 150)} to ${rupees(cfg.premium_max ?? 200)}; at most ${cfg.max_trades_per_day ?? 2} a day, ${cfg.max_trades_per_side ?? 1} on each side`],
      ["Opening range", lv ? `${fmtPrice(lv.low)} to ${fmtPrice(lv.high)} (${pointsWords(lv.range)})${spot === null ? "" : `; NIFTY ${fmtPrice(spot)}, ${spot > lv.high ? `${pointsWords(spot - lv.high)} above it` : spot < lv.low ? `${pointsWords(lv.low - spot)} below it` : `${pointsWords(lv.high - spot)} under the top, ${pointsWords(spot - lv.low)} over the bottom`}`}` : ph === "WINDOW" ? "being drawn" : "none yet"],
      ["Trades today", `${day.day_trades ?? 0} of ${cfg.max_trades_per_day ?? 2} (calls ${day.side_trades?.CE ?? 0}, puts ${day.side_trades?.PE ?? 0})`],
      ["Signals", `${day.signals ?? day.consumed_signals ?? 0}; left out: ${day.dropped_open ?? 0} while in a trade, ${day.dropped_budget ?? 0} over the day's limit, ${day.dropped_block ?? 0} too late`], ["Ended today", words(day.exits, endWord)],
      d.last_bar && ["Price bars", `${d.last_bar.bars} today, last ${fmtTime(d.last_bar.ts)}`], d.heartbeat_ts && ["Last check", fmtTime(d.heartbeat_ts, { seconds: true })], bad && ["Why no trades", d.refused || (typeof day.frozen === "string" && day.frozen) || "the price history changed afterwards"],
      ["Edition", `sealed 3 Sep 2026, config ${Number(cfg.target_value) === 60 ? "B (+60%)" : "A (+50%)"}, docs/ORB_V1_BIBLE.pdf`],
    ] });
}

/* ── Beacon ── GET /api/bb_v3/state: one BankNifty monthly option at a time (BB3_PAPER_20261226, TD-370; real orders: BB3_LIVE_20261229, TD-409) */
const BEACON_ENDS = { SL: "stop", XOVER: "SuperTrend", SLOW: "slow exit", EOD: "end of day", WEEKEND: "morning sale", KILL: "by you", MANUAL: "by you", STALE: "app closed", BROKER_FLAT: "closed at the broker" };
const LEG_WORD = { call: "call", put: "put", weekend: "weekend call" };
/** ── BB3_LIVE_20261229 ── (from Sphinx's panel: SNX_LIVE_SAFE_20261228) a real order nobody has confirmed, and a trade book that cannot be read: Beacon and Sphinx say the same */
const orderNotes = (u, p, lost, mode, name) => [
  lost && note("amber", "The app cannot read its own trades yet.", `It tries again every minute, and buys nothing until then.${mode === "LIVE" ? ` Look at Positions in Kite: an option of ${name} that is open there is not watched now.` : ""}`),
  u?.action === "BUY" && note("amber", p ? "A part of its buy order is not confirmed yet." : "Zerodha has not said how the buy order ended.", "The app asks again until it knows, and sells everything that was bought when its time comes. If this stays for minutes, look at Orders in Kite."),
  u && u.action !== "BUY" && note("amber", "Its sale is not confirmed yet.", "The app asks Zerodha again, and sells by itself what is left. Do not sell it in Kite meanwhile, or it may be sold twice.")];
const unsettledRow = (u) => ["Order without an answer", `${u.action === "BUY" ? "buy" : "sale"} of ${u.qty} units of ${strikeWords(u.symbol)}, sent at ${fmtTime(u.entry_ts, { seconds: true })}${u.order ? `, number ${u.order}` : ", not in Zerodha's list yet"}`];
export function beacon(id, d, c) {
  const p = d.position, a = c.admin, cfg = d.cfg || {}, day = d.day || {}, mode = modeOf(d.running ? d.mode : c.mode), net = (t) => (t.net_pnl != null ? t.net_pnl : gross(t)), done = closedRows(d.trades, net), ph = d.phase, lv = d.levels;
  const l = p && leg(c, { symbol: p.symbol, cp: p.side, qty: p.qty, entry: p.entry, now: tick(c, p.symbol) ?? p.mark, stop: p.sl }), money = (v) => fmtMoney(v, { sign: false });
  const bad = (!!d.refused && ph === "REFUSED") || ph === "PAUSED", eod = cfg.eod_square_off || "15:20", n = cfg.candle_min ?? 2, losing = day.losing || {};
  const u = d.unsettled, buying = u?.action === "BUY", lost = d.running && ph === "NO_BOOK";     // ── BB3_LIVE_20261229 ── a real order without a clear answer; its own trades cannot be read
  const wait = lost ? "The app cannot read its own trades yet" : buying ? `Waiting for Zerodha's answer to the order for ${strikeWords(u.symbol)}: nothing else is bought before that` : bad ? "No trades today" : d.ready === false && !a ? "Not ready yet: no new trades until its prices are loaded" : !a ? "Waiting for the next entry"
    : { PRE_OPEN: "Waiting for the market to open", BOOTING: "Reading the BankNifty price history", DONE: "Done for today" }[ph]
    || (lv ? `Waiting for a ${n}-minute BankNifty close over ${fmtPrice(lv.r1)} (a call) or under ${fmtPrice(lv.s1)} (a put), with its band and RSI` : "Waiting for the first BankNifty candles");
  const sigs = (d.signals || []).map((s) => `${LEG_WORD[s.leg] || s.leg} ${s.at}${s.watched ? " (watched only)" : ""}${s.exit ? `, out ${s.exit}` : ""}`).join("; ");
  const seen = (d.seen || []).slice(-3).map((s) => s.text).join("; ");
  return oneContract(id, d, c, { p, l, mode, done, after: true, since: p?.entry_ts, waiting: wait, bars: p ? [boughtBar(c, l, null)] : [],
    notes: (book) => [bad && note("amber", "Paused by a safety check: no new trades today.", p ? "The open trade still closes by itself." : ""),
      ...orderNotes(u, p, lost, mode, "Beacon"), p && book === "LIVE" && ownExits(),
      a && p?.leg === "weekend" && note("quiet", `The weekend call: held overnight, sold at ${cfg.weekend_sell || "09:20"} of the next session.`),
      a && p && day.armed && note("quiet", `Slow exit armed: it now leaves on a ${cfg.put_slow_min ?? 10}-minute SuperTrend, or at ${eod}.`)],
    details: [
      ["Rule", `calls: a ${n}-minute BankNifty candle closes over its upper band (${cfg.bb_len ?? 20}, ${cfg.call_bb_k ?? 1.5}) and over R1 with RSI ${cfg.rsi_len ?? 14} over ${cfg.call_rsi ?? 70}, ${cfg.call_from || "09:15"} to ${cfg.call_until || "15:10"}; out on SuperTrend (${cfg.call_st_len ?? 7}, ${cfg.call_st_mult ?? 2}). Puts: the mirror under the lower band (${cfg.bb_len ?? 20}, ${cfg.put_bb_k ?? 2}) and S1 with RSI under ${cfg.put_rsi ?? 25}, ${cfg.put_from || "09:15"} to ${cfg.put_until || "12:30"}${cfg.put_gap_filter === false ? "" : ", only on a day that opened at or under the last close"}; out on SuperTrend (${cfg.put_st_len ?? 10}, ${cfg.put_st_mult ?? 2}). Out by ${eod}`],
      ["Option", `the current monthly contract${d.expiry ? ` (${d.expiry})` : ""}, from ${cfg.itm_steps ?? 10} strikes in the money outward: the first at most ${money(cfg.call_cap ?? 800)} for a call, ${money(cfg.put_cap ?? 800)} for a put, that traded ${cfg.min_volume ?? 300} in the signal minute; stop ${cfg.call_stop_pct ?? 15}% for a call, ${cfg.put_stop_pct ?? 10}% for a put, looked at every 2 seconds`],
      num(cfg.put_slow_arm_pct) > 0 && ["Slow exit", `once a put closes ${cfg.put_slow_arm_pct}% over its buy, out on a ${cfg.put_slow_min ?? 10}-minute SuperTrend (${cfg.put_slow_st_len ?? 10}, ${cfg.put_slow_st_mult ?? 3}) instead`],
      cfg.guard_on !== false && ["Watch only", `signals from ${cfg.guard_from || "10:00"} to ${cfg.guard_until || "11:15"} are watched, not traded`],
      cfg.weekend_on !== false && ["Weekend call", `before a break of ${cfg.weekend_gap_days ?? 2} days or more, when BankNifty is up ${cfg.weekend_up ?? 0.4} day ranges since the open and rose no more than ${cfg.weekend_quiet ?? 0.2} of one in the last hour: a call of at most ${money(cfg.weekend_cap ?? 500)} at ${cfg.weekend_buy || "15:21"}, sold at ${cfg.weekend_sell || "09:20"} of the next session`],
      ["Limits", `one trade at a time; ${num(cfg.call_max_losing) ? `no more calls after ${count(cfg.call_max_losing, "losing call")}` : "no limit on losing calls"}${num(cfg.put_max_losing) ? `, no more puts after ${count(cfg.put_max_losing, "losing put")}` : ""}`],
      ["BankNifty", `${d.spot ? `${fmtPrice(d.spot.close)} at ${fmtTime(d.spot.ts)}` : "no candle yet"}${lv ? `; R1 ${fmtPrice(lv.r1)}, S1 ${fmtPrice(lv.s1)}, usual day range ${fmtPrice(lv.atr)}` : ""}`],
      u && unsettledRow(u),
      ["Signals today", sigs || "none"], seen && ["Last seen", seen],
      ["Trades today", `${day.entries ?? 0}; at a loss: ${count(losing.call ?? 0, "call")}, ${count(losing.put ?? 0, "put")}`], ["Ended today", words(day.exits, (k) => BEACON_ENDS[k] || endWord(k))],
      d.next_session && ["Next session", `${d.next_session.date}, a break of ${count(d.next_session.break_days, "day")}`],
      d.heartbeat_ts && ["Last check", fmtTime(d.heartbeat_ts, { seconds: true })], bad && ["Why no trades", d.refused || "a safety check"],
      ["Edition", "1 (26 Dec 2026): the BB3 study's candidate L; real orders since 29 Dec 2026. More: BB3_Beacon_Bible_Ed3_20261226.pdf"],
    ] });
}

/* ── Sphinx ── GET /api/snx/state: one Sensex weekly option at a time, four kinds of trade (SNX_V1_20261228, TD-390)
   ── SNX_WEEKEND_20261229 ── (TD-406) weekend trade and yesterday rule; an older app sends neither: then nothing is said of them */
const SPHINX_LEG = { weekend: "Weekend trade", evening: "Evening trade", morning: "Morning breakout", break: "Range break" };
const SPHINX_ENDS = { SL: "stop", TP: "target", TIME: "time exit", NEXT_MORNING: "morning sale", MAKE_ROOM: "sold for the weekend or evening trade", EOD: "square-off", KILL: "by you", MANUAL: "by you", STALE: "app closed", BROKER_FLAT: "closed at the broker" };
const SPHINX_SIDE = { 0: "call", 1: "put", CE: "call", PE: "put", call: "call", put: "put" };
const lower = (t) => t.charAt(0).toLowerCase() + t.slice(1);
/** "range break, a call, at 10:35, 10:39; evening trade, a put, at 15:14": the signals of one kind and side stand together */
const signalWords = (list, names = SPHINX_LEG) => { const by = new Map(); for (const s of list) { const k = `${lower(names[s.leg] || String(s.leg))}${SPHINX_SIDE[s.side] && names[s.leg] !== "Morning put" ? `, a ${SPHINX_SIDE[s.side]},` : ""}`; by.set(k, [...(by.get(k) || []), s.at]); } return [...by].map(([k, at]) => `${k} at ${at.join(", ")}`).join("; "); };
/** "+0.42" · "−0.08": a share of the usual day range, or the gauge */
const signed = (v, dp = 2) => (num(v) === null ? "—" : `${num(v) > 0 ? "+" : ""}${fmtPrice(v, dp)}`);
const INDEX3 = [["S", "Sensex"], ["N", "NIFTY"], ["B", "BankNifty"]];
/** ── SNX_WEEKEND_20261229 ── the weekend reading of today: w = d.weekend, before and after 15:14 */
const weekendWords = (w, on, read) => {
  const away = num(w.days) === null ? "" : `the next session is ${count(w.days, "day")} away`, trend = w.trend ? `the last hourly candle is ${w.trend === "call" ? "above" : "below"} its average` : "";
  if (!on) return "the weekend trade is off";
  if (w.night == null) return "not known yet when the next session is";
  if (!w.night) return `none today${away ? `: ${away}` : ""}`;
  if (!w.said) return `${w.why ? "no trade today" : `taken at ${read}`}${away ? `; ${away}` : ""}${w.why ? `; ${w.why}` : ""}`;
  return [away, trend && `${trend}${w.said === "no" ? "" : `: a ${w.said}`}`, w.said === "no" ? `no trade${w.why ? `: ${w.why}` : ""}` : !trend && `it says ${w.said}`].filter(Boolean).join("; ");
};
const yesterdayWords = (y) => {
  const need = num(y.need) ?? 0, move = num(y.move), far = move === null ? "" : `Sensex closed ${fmtPrice(Math.abs(move))} usual day ranges ${move < 0 ? "lower" : "higher"}`;
  if (!need) return `${far ? `${far}; ` : ""}the rule is off`;
  if (!far) return "not known: no side is left out";
  return `${far}: ${y.blocks === "put" || y.blocks === "call" ? `no ${y.blocks}s today in the morning breakout and the range break` : "no side is left out"} (counts from more than ${need})`;
};
export function sphinx(id, d, c) {
  const p = d.position, a = c.admin, cfg = d.cfg || {}, day = d.day || {}, mode = modeOf(d.running ? d.mode : c.mode), net = (t) => (t.net_pnl != null ? t.net_pnl : gross(t)), done = closedRows(d.trades, net), ph = d.phase, lv = d.levels;
  const wk = d.weekend || null, yd = d.yesterday || null, on = d.switches || { weekend: (wk || cfg.weekend_on != null) ? cfg.weekend_on !== false : undefined, evening: cfg.evening_on !== false, morning: cfg.morning_on !== false, break: cfg.break_on !== false }, read = cfg.evening_read || "15:14", sold = cfg.evening_sell || "09:16", first = cfg.break_from || "09:35";
  const target = p ? num(p.tp) : null, l = p && leg(c, { symbol: p.symbol, cp: p.side, qty: p.qty, entry: p.entry, now: tick(c, p.symbol) ?? p.mark, stop: p.sl });
  const bad = (!!d.refused && ph === "REFUSED") || ph === "PAUSED", losing = day.losing || {}, most = num(cfg.max_losing) || 0, full = (k) => most > 0 && (losing[k] ?? 0) >= most, clock = fmtTime(c.now);
  const g = d.gauge || {}, need = num(g.need) ?? num(cfg.break_gauge) ?? 1.25, X = num(g.value), e = d.evening || {}, mv = e.moves, big = cfg.evening_move ?? 0.25;
  // ── SNX_WEEKEND_20261229 ── has: the app knows the weekend trade; night: tonight it stands in the evening trade's place; no puts / no calls today by the yesterday rule
  const has = on.weekend != null || !!wk, night = !!on.weekend && wk?.night === true, noPut = yd?.blocks === "put", noCall = yd?.blocks === "call", way = noPut ? "upward " : noCall ? "downward " : "";
  // what can still happen today, in the order of the clock
  const looks = [on.morning && !full("morning") && clock < (cfg.morning_until || "12:00") && (lv && num(lv.r1) !== null ? `a Sensex candle ${[!noCall && `over ${fmtPrice(lv.r1)}`, !noPut && `under ${fmtPrice(lv.s1)}`].filter(Boolean).join(" or ")}, with its band and RSI` : `a Sensex candle ${noPut ? "above" : noCall ? "below" : "outside"} its band`),
    on.break && !full("break") && clock < (cfg.break_until || "13:30") && (clock < first ? `the first ${way}break of the day's range, from ${first}` : `${noPut ? "an" : "a"} ${way}break of the range that the option market agrees with`)].filter(Boolean);
  const none = night ? !wk.said && wk.why && `No weekend trade today: ${wk.why}` : on.evening && !mv && e.why && `No evening trade today: ${e.why}`;
  const later = none || clock > read ? "" : night ? `the weekend reading at ${read}` : on.weekend && wk && wk.night == null ? `the reading at ${read}` : on.evening ? `the evening reading at ${read}` : "";
  const u = d.unsettled, buying = u?.action === "BUY";     // ── SNX_LIVE_SAFE_20261228 ── a real order without a clear answer: said to everybody
  const lost = d.running && ph === "NO_BOOK", mins = (t) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3, 5)), stale = !g.at || mins(clock) - mins(g.at) > 2;      // (a reading is of the minute that has closed)
  const wait = lost ? "The app cannot read its own trades yet" : buying ? `Waiting for Zerodha's answer to the order for ${strikeWords(u.symbol)}: nothing else is bought before that` : bad ? "No trades today" : d.ready === false && !a ? "Not ready yet: no new trades until its prices are loaded" : !a ? "Waiting for the next entry"
    : { PRE_OPEN: "Waiting for the market to open", BOOTING: "Reading the price history of Sensex, NIFTY and BankNifty", DONE: "Done for today" }[ph]
    || (!on.weekend && !on.evening && !on.morning && !on.break ? `All ${has ? "four" : "three"} trades are off in Settings` : looks.length ? `Waiting for ${looks.join(", or for ")}` : later ? `Waiting for ${later}` : none && clock <= read ? none : "Done for today");
  const took = signalWords((d.signals || []).filter((x) => x.taken !== false)), left = signalWords((d.signals || []).filter((x) => x.taken === false)), sigs = [took, left && `not bought: ${left}`].filter(Boolean).join("; ");
  const seen = (d.seen || []).slice(-3).map((s) => `${s.at ? `${s.at} ` : ""}${s.text}`).join("; "), hist = g.history ? INDEX3.map(([k, n]) => `${n} ${g.history[k] ?? 0}`).join(", ") : "";
  const share = (v) => `${signed(num(v) * 100, 2)}%`, said = e.said === "call" || e.said === "put" ? `it says ${e.said}` : e.said === "no" ? "it says no" : "";
  return oneContract(id, d, c, { p, l, mode, done, after: true, since: p?.entry_ts, waiting: wait, bars: p ? [boughtBar(c, l, target)] : [],
    notes: (book) => [bad && note("amber", "Paused by a safety check: no new trades today.", p ? "The open trade still closes by itself." : ""),
      ...orderNotes(u, p, lost, mode, "Sphinx"),
      p && book === "LIVE" && ownExits(),
      a && p?.leg === "weekend" && note("quiet", `Weekend trade: held over the break, sold at ${cfg.weekend_sell || "09:20"} of the next session. It has no stop.`),   // ── SNX_WEEKEND_20261229 ──
      a && p?.leg === "evening" && note("quiet", `Evening trade: held overnight, sold at ${sold} of the next session. It has no stop.`),
      a && p?.leg === "morning" && note("quiet", `Morning breakout: out at its stop, at its target, or at ${cfg.morning_out || "15:01"}.`),
      a && p?.leg === "break" && note("quiet", `Range break: out at its stop, or at ${cfg.break_out || "15:11"}.`),
      a && !p && d.running && !bad && g.note && on.break && !full("break") && clock >= first && clock < (cfg.break_until || "13:30") && note("quiet", `Range break has to wait: ${g.note}.`)],
    details: [
      ["Gauge", X === null ? `no reading yet${g.note ? `: ${g.note}` : ""}${on.break ? ` (the first break counts from ${first})` : ""}` : `${signed(X)}${g.at ? ` at ${g.at}` : ""}: a range break needs ${signed(need)} for a call, ${signed(-need)} for a put${num(g.missed) ? `; ${count(g.missed, "minute")} without prices today` : ""}${g.note ? `; ${stale ? "no newer reading" : "not used now"}: ${g.note}` : ""}`],
      wk && ["Weekend reading", weekendWords(wk, on.weekend, read)],   // ── SNX_WEEKEND_20261229 ──
      ["Evening reading", mv ? `${INDEX3.map(([k, n]) => `${n} ${signed(mv[k])}`).join(", ")} day ranges since the open, ${signed(e.mean)} on average (needs ${big} the same way)${num(e.now) !== null && num(e.usual) !== null ? `; options priced ${share(e.now)} from the index, ${share(e.usual)} usually` : ""}${night && e.why ? `; ${e.why}` : `${said ? `; ${said}` : ""}${e.why ? `: ${e.why}` : ""}`}` : `${on.evening || night ? `taken at ${read}` : "the evening trade is off"}${night ? ", only to check the weekend trade" : ""}${e.why ? `: ${e.why}` : ""}`],
      has && ["Weekend trade", `${on.weekend ? "" : "off in Settings. "}At ${read}, when the next session is ${cfg.weekend_gap_days ?? 2} or more days away (a weekend or a holiday): a call when the last finished 60-minute Sensex candle closed above the average of the last ${cfg.weekend_ema ?? 50}, a put when below, sold at ${cfg.weekend_sell || "09:20"} of the next session. Not when the evening rule asks for the other side, and only when that session still has the same weekly contract`],
      ["Evening trade", `${on.evening ? "" : "off in Settings. "}At ${read}, when Sensex, NIFTY and BankNifty all moved the same way since the open, ${big} usual day ranges or more on average, and the options are not already priced for more of it than usual: a call or a put, sold at ${sold} of the next session. Only when that session still has the same weekly contract${on.weekend ? ", and not before a weekend or a holiday: there the weekend trade takes its place" : ""}`],
      ["Morning breakout", `${on.morning ? "" : "off in Settings. "}Until ${cfg.morning_until || "12:00"}, when a 3, 4, 5 or 6-minute Sensex candle closes outside its band (${cfg.bb_len ?? 20}, ${cfg.bb_mult ?? 2}) and beyond R1 or S1, with RSI ${cfg.rsi_len ?? 14} over ${cfg.rsi_high ?? 70} or under ${cfg.rsi_low ?? 30}, the first time in ${cfg.morning_quiet ?? 30} minutes, and that level is within ${cfg.morning_near ?? 0.45} day ranges of the last close; stop ${cfg.morning_stop_pct ?? 12}%, target ${cfg.morning_target_pct ?? 100}%, out by ${cfg.morning_out || "15:01"}`],
      ["Range break", `${on.break ? "" : "off in Settings. "}From ${first} to ${cfg.break_until || "13:30"}, when Sensex leaves the range of its first 20 minutes or of its last ${cfg.break_lookback ?? 40}, and the gauge agrees; stop ${cfg.break_stop_pct ?? 25}%, out by ${cfg.break_out || "15:11"}`],
      yd && ["Yesterday", yesterdayWords(yd)],   // ── SNX_WEEKEND_20261229 ──
      ["Option", `the weekly Sensex contract${d.expiry ? ` of ${fmtDay(d.expiry, { now: c.now })}` : ""}, from ${cfg.itm_steps ?? 10} strikes in the money outward: the first that traded ${cfg.min_units ?? 200} units in the signal minute and costs at most ${has ? `${cfg.weekend_cap_pct ?? 0.6}% of Sensex in the weekend trade, ${cfg.evening_cap_pct ?? 0.5}%` : `${cfg.evening_cap_pct ?? 0.5}% of Sensex`} in the evening, ${cfg.morning_cap_pct ?? 0.875}% during the day; stop and target looked at every 2 seconds`],
      ["Limits", `one trade at a time; an option still held is sold first when the ${has ? "weekend or the evening" : "evening"} trade comes${most ? `; no more morning breakouts after ${count(most, "losing one", "losing ones")} of a day, and the same for range breaks` : ""}`],
      ["Sensex", `${d.spot ? `${fmtPrice(d.spot.close)} at ${fmtTime(d.spot.ts)}` : "no candle yet"}${lv && num(lv.r1) !== null ? `; R1 ${fmtPrice(lv.r1)}, S1 ${fmtPrice(lv.s1)}${num(lv.atr) === null ? "" : `, usual day range ${fmtPrice(lv.atr)}`}` : ""}`],
      u && unsettledRow(u),
      ["Signals today", sigs || "none"], seen && ["Last seen", seen],
      ["Trades today", `${day.entries ?? 0}; at a loss: ${count(losing.morning ?? 0, "morning breakout")}, ${count(losing.break ?? 0, "range break")}`], ["Ended today", words(day.exits, (k) => SPHINX_ENDS[k] || endWord(k))],
      hist && ["Gauge history", `sessions it is read against: ${hist}`],
      d.next_session && ["Next session", `${fmtDay(d.next_session.date, { now: c.now })}${d.next_session.break_days > 1 ? `, a break of ${count(d.next_session.break_days, "day")}` : ""}`],
      d.heartbeat_ts && ["Last check", fmtTime(d.heartbeat_ts, { seconds: true })], bad && ["Why no trades", d.refused || "a safety check"],
      has && ["Edition", "1 (29 Dec 2026): four kinds of trade and the yesterday rule, from the Sensex study; on PAPER first. More: SNX_V1_Sphinx_Bible_Ed1.2_20270101.pdf"],
    ] });
}

/* ── Ember ── GET /api/emc_v1/state: one weekly option at a time, five ways in; NIFTY, and Sensex on the day its own weekly contract ends
   ── EMBER_F_20270101 ── (TD-438) Edition F. An answer without edition "F" comes from an older app: its trade is shown, its rules are not told */
const EMBER_WAY = { pause: "Pause", trend: "Trend", turn: "Turn", trap: "Trap", morning: "Morning put" };
const EMBER_ENDS = { SL: "stop", TP: "target", READING: "signal gone", XOVER: "averages crossed back", INDEX_SL: "index went against it", INDEX_TP: "index went far enough", TIME: "90 minutes over", EOD: "end of day", KILL: "by you", MANUAL: "by you", STALE: "app closed", BROKER_FLAT: "closed at the broker" };
const orWords = (a) => (a.length < 2 ? a.join("") : `${a.slice(0, -1).join(", ")} or ${a[a.length - 1]}`);
const big = (t) => (t ? t[0].toUpperCase() + t.slice(1) : "");
const share = (v) => `${Math.round(v)}% of the way`;
/** The index of an open trade: how far it has come to the mark at which the option is sold. A Trap has a second mark, at which the index has gone far enough with it. */
function indexBar(p, name, now) {
  const from = num(p.index_in), stop = num(p.index_stop), goal = num(p.index_target);
  if (from === null || stop === null || stop === from) return null;
  const call = stop < from, back = wayTo(from, now, stop, !call), on = wayTo(from, now, goal, call), here = now === null ? "" : `${name} ${fmtPrice(now)}`, gap = now === null ? 0 : call ? now - stop : stop - now;
  if (goal === null) return { key: "index", tone: "risk", pct: back, left: !here ? `${name} on its way to its mark` : gap > 0 ? `${here}, ${pointsWords(gap)} to its mark` : `${here}, at its mark`, end: `Sold at ${fmtPrice(stop)}`, note: here ? `${share(back)} against the trade` : NO_PRICE };
  const zero = (Math.abs(from - stop) / Math.abs(goal - stop)) * 100, against = back > 0, pct = !here ? null : against ? (zero * back) / 100 : ((100 - zero) * on) / 100;
  return { key: "index", tone: against ? "risk" : "good", zero, from: against ? zero - pct : zero, pct, start: `Against it at ${fmtPrice(stop)}`, left: "", end: `Far enough at ${fmtPrice(goal)}`, note: here ? `${here}, ${share(against ? back : on)} ${against ? "against" : "with"} the trade` : NO_PRICE };
}
export function ember(id, d, c) {
  const p = d.position, a = c.admin, cfg = d.cfg || {}, day = d.day || {}, mode = modeOf(d.running ? d.mode : c.mode), net = (t) => (t.net_pnl != null ? t.net_pnl : gross(t)), done = closedRows(d.trades, net), ph = d.phase, old = a && !!d.running && d.edition !== "F";
  const l = p && leg(c, { symbol: p.symbol, cp: p.side, qty: p.qty, entry: p.entry, now: tick(c, p.symbol) ?? p.mark, stop: p.sl }), u = d.unsettled, buying = u?.action === "BUY", lost = d.running && ph === "NO_BOOK";
  const ix = d.index || {}, name = ix.name || (p?.index === "S" ? "Sensex" : "NIFTY"), held = (p?.index || ix.key) === "S", sensex = ix.key === "S", left = num(ix.left), size = d.size || {}, skip = size.tag === "skip" || planned(d.refused), bad = !skip && (!!d.refused || !!d.frozen || ph === "PAUSED");
  // why the day is stopped, without the log's code in front; what happens to an open trade the panel says itself. few = not stopped, it only waits for its history
  const told = a ? String(d.refused || "").replace(/^[A-Z_]+: *|, its open trade .*$|\.$/g, "") : "", few = a && /^EMC_NO_HISTORY/.test(d.refused || "");
  const most = num(cfg.max_losing) ?? 2, losing = num(day.losing) ?? 0, last = cfg.last_signal || "13:00", out = p?.out_by || cfg.out || "15:01", clock = fmtTime(c.now), puts = left === null || left <= (num(cfg.put_left) ?? 2);
  // what can still happen today, in the order of the clock: on in Settings, there on today's index, not used up, not over
  const way = (k) => (d.ways || []).find((w) => w.key === k) || {}, on = (k) => way(k).on !== false, there = (k) => way(k).today !== false, had = (k, s) => (num(way(k).taken?.[s]) ?? 0) > 0, can = (k) => on(k) && there(k) && !way(k).full;
  const cheap = [!had("pause", "CE") && "calls", puts && !had("pause", "PE") && "puts"].filter(Boolean);
  const looks = [can("morning") && left === 0 && !had("morning", "PE") && clock < "09:36" && "the morning put", can("pause") && cheap.length > 0 && `unusually cheap ${orWords(cheap)}`, can("trend") && `a ${puts ? "trend" : "rise"} the crowd bets against`,
    can("turn") && clock < "12:47" && "a morning that turns", can("trap") && puts && "a rise that does not hold"].filter(Boolean);
  // the two readings: + = calls are the cheap side, + = the crowd leans to puts
  const r = d.readings || {}, need = { ...cfg, ...r.need }, Q = num(r.quiet), C = num(r.loud), M = num(r.puts), why = r.note ? String(r.note).replace(/\.$/, "") : "", dp2 = (v) => fmtPrice(Math.abs(v)), enter = need.quiet_in ?? 2, leave = need.quiet_out ?? 0.6, loud = need.loud_in ?? 0.3;
  const side = Q === null ? "" : Math.abs(Q) < 0.005 ? "calls and puts cost as usual" : `${Q > 0 ? "calls" : "puts"} are the cheap side, ${dp2(Q)}`, crowd = C === null ? "" : Math.abs(C) < 0.005 ? "the crowd leans to neither side" : `the crowd leans to ${C > 0 ? "puts" : "calls"}, ${dp2(C)}`;
  const reads = [side && `${side}${can("pause") ? ` (Pause needs more than ${enter})` : ""}`, crowd && `${crowd}${can("trend") ? ` (Trend needs ${loud})` : ""}`].filter(Boolean), waits = why ? [can("pause") && Q === null && "Pause", can("trend") && (Q === null || C === null) && "Trend"].filter(Boolean) : [];
  const ends = !ix.key ? "" : left === 0 ? "its contract ends today" : left === null ? "" : `${count(left, "session")} to its expiry on ${fmtDay(ix.expiry, { now: c.now })}`, units = `${count(size.lots, "lot")} of ${size.lot} units`, plain = num(cfg.lots);
  const sized = skip ? "the lots of such a day are 0 in Settings" : num(size.lots) === null || num(size.lot) === null ? "" : `${units}${size.tag === "scaled" && plain !== null ? ` (${plain} on other days)` : ""}`;
  const today = !ix.key ? "" : sensex ? [`Today Sensex instead of NIFTY: ${ix.why || "its weekly contract ends today"}.`, sized && `${big(sized)}.`].filter(Boolean).join(" ") : `Today NIFTY${ends || sized ? `: ${[ends, sized].filter(Boolean).join(", ")}` : ""}.${ix.why ? ` ${ix.why}.` : ""}`;
  const theirs = (d.ways || []).filter((w) => w.today !== false), none = theirs.length > 0 && theirs.every((w) => w.on === false);
  const wait = lost ? "The app cannot read its own trades yet" : buying ? `Waiting for Zerodha's answer to the order for ${strikeWords(u.symbol)}: nothing else is bought before that` : few ? "Not ready yet: too few earlier sessions are stored" : bad ? (done.n ? "No new trades today" : "No trades today") : d.ready === false && !a ? "Not ready yet: no new trades until its prices are loaded" : !a ? "Waiting for the next entry"
    : skip ? "No trade today: Settings leave this day out" : { PRE_OPEN: "Waiting for the market to open", BOOTING: "Reading the price history of NIFTY and Sensex", DONE: "Done for today", HALTED: "Done for today" }[ph]
    || (old ? "Waiting for the next entry" : losing >= most && most > 0 ? `Done for today: ${count(losing, "losing trade")}` : ph === "NO_NEW_ENTRIES" ? `No new trades after ${last}` : none ? (sensex ? "All ways in that trade Sensex are off in Settings" : "All five ways in are off in Settings")
      : looks.length ? `Waiting${ix.key ? ` on ${name}` : ""} for ${orWords(looks)}` : "Done for today");
  // an open trade: which way in, and everything that ends it
  const g = p?.side === "PE" ? -1 : 1, mark = p ? num(p.index_stop) : null, goal = p ? num(p.index_target) : null, down = g > 0 ? "lower" : "higher", up = g > 0 ? "higher" : "lower", stopped = mark !== null && `when ${name} closes at ${fmtPrice(mark)} or ${down}`;
  const sold = { pause: [`when ${g > 0 ? "calls" : "puts"} are no longer the cheap side by ${leave}${Q === null ? "" : ` (now ${fmtPrice(Q * g)})`}`, stopped], trend: ["when the averages cross back", stopped], turn: ["at its target"], morning: ["at its target"],
    trap: [goal !== null && `when ${name} closes at ${fmtPrice(goal)} or ${up} (far enough)${mark === null ? "" : ` or at ${fmtPrice(mark)} or ${down} (against it)`}`] }[p?.leg];
  // the stop of a real trade is an order at Zerodha too (snx_v1/sphinx_stop.py); an answer that does not say whether it stands there claims nothing
  const order = p && (guardOf(p) === false ? unguarded() : old ? ownExits() : a && guardOf(p) ? note("quiet", "Its stop is an order at Zerodha.", "The other ways out need the app, so keep it running.") : null);
  const spot = p && (tick(c, held ? "SENSEX" : "NIFTY50") ?? tick(c, held ? "BSE SENSEX" : "NIFTY") ?? num(p.index_now) ?? num(d.spot?.close));
  const took = signalWords((d.signals || []).filter((x) => x.taken !== false), EMBER_WAY), missed = signalWords((d.signals || []).filter((x) => x.taken === false), EMBER_WAY), sigs = [took, missed && `not bought: ${missed}`].filter(Boolean).join("; "), seen = (d.seen || []).slice(-3).map((s) => `${s.at ? `${s.at} ` : ""}${s.text}`).join("; ");
  const per = Object.keys(EMBER_WAY).map((k) => [EMBER_WAY[k], (num(way(k).taken?.CE) ?? 0) + (num(way(k).taken?.PE) ?? 0)]).filter(([, n]) => n > 0).map(([k, n]) => `${k} ${n}`).join(", "), idx = num(cfg.index_stop) ?? 0.3, end = cfg.out || "15:01", pct = (v, or) => num(v) ?? or;
  const rule = (k, t) => [EMBER_WAY[k], `${on(k) ? "" : "Off in Settings. "}${there(k) ? "" : `Not on ${name}. `}${t}`];
  return oneContract(id, d, c, { p, l, mode, done, after: true, since: p?.entry_ts, waiting: wait, bars: p ? [boughtBar(c, l, num(p.tp)), a && !p.carried && indexBar(p, name, spot)].filter(Boolean) : [],
    notes: (book) => [bad && note(few && /being read/.test(told) ? "quiet" : "amber", few ? "No new trades yet." : "Paused by a safety check: no new trades today.", [told && `${big(told)}.`, few && "It starts by itself when they are there.", p && "The open trade still closes by itself."].filter(Boolean).join(" ")),
      ...orderNotes(u, p, lost, mode, "Ember"), book === "LIVE" && order, old && note("quiet", "This is an older version of the app: it trades Ember's rules of before Edition F."),
      ...(!a || old || !d.running ? [] : p?.carried ? [note("amber", "It could not be sold on the day it was bought.", `The app sells it at ${out}.`)] : p ? [sold && note("quiet", `${EMBER_WAY[p.leg]}${p.signal ? `, signal at ${p.signal}` : ""}. Sold ${[...sold.filter(Boolean), "at its stop"].join(", ")}, or at ${out}.`), losing > 0 && losing < most && note("quiet", `${count(losing, "losing trade")} today: if this one loses too, nothing more is bought today.`)]
        : mode === "OFF" || bad || lost || (losing >= most && most > 0) || ph === "DONE" || ph === "NO_NEW_ENTRIES" ? [] : [today && note("quiet", today), !skip && reads.length > 0 && note("quiet", `${r.at ? `At ${r.at} ` : ""}${reads.join(", and ")}.`),
          !skip && waits.length > 0 && note("quiet", `${waits.join(" and ")} ${waits.length > 1 ? "have" : "has"} to wait: ${why}.`), !skip && losing > 0 && note("quiet", `${count(losing, "losing trade")} today: one more ends the day.`)])],
    details: old ? [["Trades today", String(day.entries ?? 0)], ["Ended today", words(day.exits, (k) => EMBER_ENDS[k] || endWord(k))], d.heartbeat_ts && ["Last check", fmtTime(d.heartbeat_ts, { seconds: true })], bad && ["Why no trades", told || "a safety check"], ["Edition", "an older one, of before F"]].filter(Boolean) : [
      ["Index today", !ix.key ? "not known yet" : `${sensex ? `Sensex instead of NIFTY: ${ix.why || "its weekly contract ends today"}` : `NIFTY${left === null ? "" : left === 0 ? ": its weekly contract ends today" : `: its weekly contract ends on ${fmtDay(ix.expiry, { now: c.now })}, ${count(left, "session")} left`}${ix.why ? `; ${ix.why}` : ""}`}${d.switches?.sensex === false ? "; Sensex on its expiry day is off in Settings" : ""}`],
      ["Size today", skip ? "no trades: DTE × lots is 0 for this day" : num(size.lots) === null || num(size.lot) === null ? "not known yet" : size.tag === "scaled" ? `${units} by DTE × lots${plain === null ? "" : `, ${plain} on other days`}` : units],
      ["Cheap side", Q === null ? `no reading yet${why ? `: ${why}` : ""}` : `${side.replace(" are the cheap side", "")}${r.at ? ` at ${r.at}` : ""} (Pause needs more than ${enter} and sells under ${leave})`],
      ["Crowd", C === null ? "no reading yet" : `${crowd.replace("the crowd ", "")} (Trend needs ${loud})`],
      there("turn") && M !== null && ["Last half hour", `${Math.round(Math.max(M, 1 - M) * 100)}% of the money went into ${M >= 0.5 ? "puts" : "calls"} (Turn needs 68% on one side)`],
      rule("pause", `09:55 to ${last}: calls are the cheap side by more than ${enter} and the index stands under 60% of its last 40 minutes: a call; the other way round a put. Once a day each. Sold when the reading falls under ${leave}, when the index closes ${idx} usual day ranges against it, or at ${end}`),
      rule("trend", `09:49 to ${last}, each time a 5-minute candle closes: its average (EMA) 7 is over the 20, the cross is at most 15 minutes old and the index at most 0.3 usual day ranges over yesterday's close, or the index is not over it, the crowd leans to puts by ${loud} and calls are not dear: a call; the other way round a put. At most 3 a day. Sold when the averages cross back, when the index closes ${idx} usual day ranges against it, or at ${end}`),
      rule("turn", `10:00 to 12:45, the first time on each side: a deep fall of the morning turns up, or 68% of the money of half an hour went into puts and the index makes a new 20-minute high: a call; the other way round a put. Target ${pct(cfg.target_pct, 100)}%, sold by ${end}`),
      rule("trap", `Puts only: a gap down is bought back (09:20 to 11:30), a level does not hold (to ${last}) or a high at R1 is sold (to 12:30). At most 2 a day. Sold when the index closes 0.4 usual day ranges with it or 0.2 against it, or after 90 minutes`),
      rule("morning", `Expiry day only, at 09:19, 09:24, 09:29 or 09:34, after a calm day and while calls are not much the cheap side: a put. Target ${pct(cfg.target_pct, 100)}%, sold by ${end}`),
      ["Option", `the weekly contract, from ${cfg.itm_steps ?? 10} strikes in the money outward: the first that costs at most ${pct(cfg.cap_pct, 0.9)}% of the index, loses at most ${rupees(pct(cfg.risk_per_lot, 3000))} a lot at its stop and traded ${cfg.min_units_n ?? 650} units (Sensex ${cfg.min_units_s ?? 200}) in the signal minute. Stop ${pct(cfg.stop_pct, 30)}% under the price paid`],
      ["Limits", `One trade at a time; puts only with at most ${count(pct(cfg.put_left, 2), "session")} left to the expiry; the last signal at ${last}${most ? `; ${count(most, "losing trade")} end the day` : ""}`],
      [name, `${d.spot ? `${fmtPrice(d.spot.close)} at ${fmtTime(d.spot.ts)}` : "no candle yet"}${num(d.usual) === null ? "" : `, usual day range ${fmtPrice(d.usual)}`}`],
      u && unsettledRow(u),
      ["Signals today", sigs || "none"], seen && ["Last seen", seen],
      ["Trades today", `${day.entries ?? 0}${per ? `: ${per}` : ""}; ${losing} at a loss${most ? `, ${most} end the day` : ""}`], ["Ended today", words(day.exits, (k) => EMBER_ENDS[k] || endWord(k))],
      r.history && ["History", `compared with the last ${count(r.history.N ?? 0, "session")} of NIFTY and ${r.history.S ?? 0} of Sensex${num(r.missed) ? `; ${count(r.missed, "minute")} without prices today` : ""}`],
      d.heartbeat_ts && ["Last check", fmtTime(d.heartbeat_ts, { seconds: true })], bad && ["Why no trades", told || "a safety check"],
      ["Edition", "F (1 Jan 2027): buys against what the crowd is paying for, five ways in; NIFTY, and Sensex on the day its weekly contract ends"],
    ] });
}

/* ── Breaker ── GET /api/brk/state: no mode, lots or entry time in it */
const BREAK = 180;
export function breaker(id, d, c) {
  const p = d.position, a = c.admin, mode = modeOf(c.mode), done = closedRows(d.trades, gross), own = p && (d.trades || []).find((t) => t.state !== "CLOSED" && t.exit_price == null && t.symbol === p.symbol);
  const l = p && leg(c, { symbol: p.symbol, cp: p.side, qty: p.qty, entry: p.entry, now: tick(c, p.symbol), stop: p.sl }), ses = d.sessions || [], busy = ses.filter((s) => !s.done && !s.entered);
  const each = (s) => [["CE", s.ce_sym], ["PE", s.pe_sym]].filter(([, x]) => x).map(([k, x]) => { const v = tick(c, x), pick = s.sel_prints?.[k]; return `${strikeWords(x)} ${v ? fmtPrice(v) : "no price yet"}${pick ? ` (picked at ${fmtPrice(pick)})` : ""}`; });
  const wait = d.frozen ? "No trades today" : !a ? "Waiting for the next entry" : !ses.length ? "Waiting for the day to start" : busy.length ? `Waiting for a minute that closes at ${BREAK} or more: ${busy.flatMap((s) => [s.ce_sym, s.pe_sym]).filter(Boolean).map((x) => { const v = tick(c, x); return `${strikeWords(x)}${v ? ` is at ${fmtPrice(v)}` : ""}`; }).join(", ")}` : "Done for today";
  return oneContract(id, d, c, { p, l, mode, done, after: false, since: own?.entry_time, waiting: wait, bars: p ? [boughtBar(c, l, p.tp)] : [],
    notes: (book) => [d.frozen && note("amber", "Paused by a safety check: no new trades today.", p ? "The open trade still closes by itself." : ""), p && book === "LIVE" && guardOf(p) === false && unguarded()],
    details: [
      ["Rule", `buys the option whose price closes a minute at ${BREAK} or more${p && p.tp == null ? "; this trade has no target" : ""}`],
      ...ses.map((s) => [`Search ${s.tag}`, `${s.entered ? "traded" : s.done ? "ended without a trade" : "watching"}: ${each(s).join(", ") || "nothing picked"}`]),
      p && p.mode === "LIVE" && ["Order at the broker", p.gtt_id ? `number ${p.gtt_id}, stop and target in one` : "none"], p?.tag && ["This trade", `from search ${p.tag}`],
    ] });
}

/* ── the contracts a strategy keeps an eye on ── "25,450 CE at 96.20" */
const watched = (c, sel, per, open) => ["CE", "PE"].flatMap((k) => (sel?.[k] || []).slice(0, per).map((o) => o?.tradingsymbol || o?.symbol)).filter((s) => s && !open.includes(priceKey(s)))
  .map((s) => ({ name: strikeWords(s), now: tick(c, s) }));
const aim = (cfg) => (cfg.risk_reward_ratio == null ? "—" : cfg.risk_reward_ratio > 0 ? `${cfg.risk_reward_ratio} times the stop` : "none");
const premium = (cfg) => (cfg?.option_premium ? `${rupees(cfg.option_premium.min ?? 0)} to ${rupees(cfg.option_premium.max ?? 0)}` : "—");

/* ── Scala ── GET /api/scalp_v1/state (slots), its own selection, its config. It SELLS; each contract is a trade of its own. */
const HOLDS = ["BUY_PLACED", "PROTECTED", "BUY_FILLED", "IN_TRADE"];
export function scala(id, d, c) {
  const cfg = d.config || {}, a = c.admin, mode = modeOf(cfg.trade_execution_mode) || modeOf(c.mode);
  const slots = Object.entries(d.slots || {}).filter(([, s]) => s && typeof s === "object" && s.symbol && HOLDS.includes(s.state)).map(([k, s]) => [k.replace(/^SCALP_V1:/, ""), s]);
  // a paper trade stands under its contract's name, a live one under its slot (backend/app/api/scalp_v1_state.py)
  const books = [...new Set(slots.map(([k, s]) => (priceKey(k) === priceKey(s.symbol) ? "PAPER" : "LIVE")))], book = books.length > 1 ? "LIVE" : books[0] || null;
  const legs = inOrder(slots.map(([k, s]) => { const short = !(num(s.sl_price) !== null && num(s.buy_price) !== null && s.sl_price < s.buy_price);
    return leg(c, { key: k, symbol: s.symbol, sold: short, qty: s.qty, entry: s.buy_price, now: tick(c, s.symbol), stop: s.sl_price, paper: books.length > 1 && priceKey(k) === priceKey(s.symbol), tags: [s.state === "BUY_PLACED" && "order on its way"] }); }));
  const open = legs.length > 0, own = counted(legs), total = totalOf(legs), row = rowOf(c, id, book), targets = a ? slots.filter(([, s]) => num(s.tp_price) > 0) : [], side = d.side || "BOTH", per = cfg.quantity?.lots;
  const aimed = own.length === 1 && targets.find(([k]) => k === own[0].key);
  const see = watched(c, { CE: side === "PE" ? [] : d.selection?.CE, PE: side === "CE" ? [] : d.selection?.PE }, 2, legs.map((l) => priceKey(l.key)).concat(slots.map(([, s]) => priceKey(s.symbol))));
  return {
    mode, book, running: true, legs, open, kind: own.length > 1 ? `${own.length} trades` : kindOf(legs), ...(own.length === 1 ? sizeOf(legs) : { lots: null, qty: null }), done: false, watching: see,
    notes: bookNotes(mode, book, open), pnl: open ? total.pnl : null, pnlWord: open ? total.word : "", facts: open ? [sinceFact(c, own.length > 1 && row?.closed_trades ? null : entryOf(row)), highFact(row, total.pnl), stopFact(c, legs)] : [],
    bars: aimed ? [targetBar(own[0], aimed[1].tp_price)] : [premiumBar(legs) || (own.length === 1 ? changeBar(own[0]) : null)],
    waiting: open ? null : mode === "OFF" ? OFF : see.length ? "Waiting for the next entry" : "Waiting: no contract is picked yet",
    details: [["Rule", "sells a call or a put on 1-minute prices; ends at the stop or on its signal"], ["Price", premium(cfg)], ["Target", aim(cfg)], ["Lots", per ?? "—"],
      ...targets.map(([, s]) => ["Target of the trade", `${strikeWords(s.symbol)} at ${fmtPrice(s.tp_price)}`]), ["Contracts watched", String(see.length + legs.length)]],
  };
}

/* ── Scenic ── GET /api/scalp_v3/state: buys one contract, and another one it never trades decides when it is sold */
export function scenic(id, d, c) {
  const st = d.state || {}, cfg = d.config || {}, a = c.admin, t = st.open_trade, h = t?.hedge, s = t?.signal, mode = modeOf(st.mode) || modeOf(cfg.trade_execution_mode), open = !!h, book = open ? (t.paper ? "PAPER" : "LIVE") : null;
  const l = open && leg(c, { symbol: h.symbol, cp: h.side, qty: h.qty, entry: h.entry, now: tick(c, h.symbol), stop: h.sl }), total = totalOf(open ? [l] : []), row = rowOf(c, id, book), see = watched(c, st.selection, 2, []);
  const at = s && tick(c, s.symbol), span = s ? Math.abs(s.sl - s.tp) : 0, gone = at && span ? Math.max(0, Math.min(100, ((s.sl - at) / span) * 100)) : null;
  return {
    mode, book, running: true, legs: open ? [l] : [], open, kind: open ? kindOf([l]) : "", lots: open ? l.lots : null, qty: open ? l.qty : null, done: false, watching: see,
    notes: [...bookNotes(mode, book, open), open && book === "LIVE" && guardOf(h) === false && unguarded()], pnl: open ? total.pnl : null, pnlWord: open ? total.word : "",
    facts: open ? [sinceFact(c, entryOf(row)), highFact(row, total.pnl), stopFact(c, [l])] : [], bars: open ? [changeBar(l)] : [],
    waiting: open ? null : mode === "OFF" ? OFF : see.length ? "Waiting for the next entry" : "Waiting: no contract is picked yet",
    details: [["Rule", "watches one contract and buys another one; sells it when the watched one reaches its own stop or target, or at the stop of the bought one; one trade at a time"],
      a && s && ["Watched, never traded", `${strikeWords(s.symbol)}${at ? ` at ${fmtPrice(at)}` : ", no price yet"}; the trade ends when it reaches ${fmtPrice(s.sl)} or ${fmtPrice(s.tp)}${gone === null ? "" : ` (${Math.round(gone)}% of the way to the second)`}`],
      open && ["Order at the broker", h.gtt_id ? `number ${h.gtt_id}` : t.paper ? "none, it is a paper trade" : "none"], ["Price", premium(cfg)], ["Largest stop", `${cfg.max_sl_points ?? "—"} points`], ["Target", aim(cfg)], ["Lots", cfg.quantity?.lots ?? "—"]],
  };
}

/* ── Scribe ── GET /api/scalp_v5/state */
export function scribe(id, d, c) {
  const st = d.state || {}, cfg = d.config || {}, t = st.open_trade, mode = modeOf(st.mode) || modeOf(cfg.trade_execution_mode), open = !!t, book = open ? (t.paper ? "PAPER" : "LIVE") : null;
  const l = open && leg(c, { symbol: t.symbol, cp: t.side, qty: t.qty, entry: t.entry, now: tick(c, t.symbol), stop: t.sl }), total = totalOf(open ? [l] : []), row = rowOf(c, id, book), see = watched(c, st.selection, 2, []), levels = open && (num(t.sl) > 0 || num(t.tp) > 0);
  return {
    mode, book, running: true, legs: open ? [l] : [], open, kind: open ? kindOf([l]) : "", lots: open ? l.lots : null, qty: open ? l.qty : null, done: !!st.day_blocked, watching: see,
    notes: [...bookNotes(mode, book, open), st.day_blocked && note("amber", "No new trades today: the day is blocked."), open && book === "LIVE" && guardOf(t) === false && unguarded()],
    pnl: open ? total.pnl : null, pnlWord: open ? total.word : "", facts: open ? [sinceFact(c, entryOf(row) || t.entry_candle_ts), highFact(row, total.pnl), stopFact(c, [l])] : [], bars: open ? [boughtBar(c, l, t.tp)] : [],
    waiting: open ? null : mode === "OFF" ? OFF : st.day_blocked ? "Done for today" : see.length ? "Waiting for the next entry" : "Waiting: no contract is picked yet",
    details: [["Rule", `buys on 3-minute prices when the 8-bar average rises over the 20-bar average of the highs; ends ${levels ? "at the stop, at the target or " : ""}when a bar closes under that average`], open && ["This trade", `stop ${num(t.sl) > 0 ? fmtPrice(t.sl) : "off"}, target ${num(t.tp) > 0 ? fmtPrice(t.tp) : "off"}`],
      open && ["Order at the broker", t.gtt_id ? `number ${t.gtt_id}` : t.paper ? "none, it is a paper trade" : "none"], ["Price", premium(cfg)], ["Stop and target", `${cfg.sl_points ? `${cfg.sl_points} points` : "off"}, ${cfg.tp_points ? `${cfg.tp_points} points` : "off"}`], ["Lots", cfg.quantity?.lots ?? "—"]],
  };
}

/* ── Harbor ── its open trades come from two places: paper from /paper_trades, live from /api/ha/state */
export function harbor(id, d, c) {
  const cfg = d.config || {}, a = c.admin, mode = modeOf(cfg.trade_execution_mode) || modeOf(c.mode), start = dayStart(c.now), mine = (t) => t.strategy_name === "HA_V1" || t.strategy_name === "HA";
  const live = (d.live?.open || []).map((t) => ({ ...t, live: true })), paper = (d.paper?.open || []).filter(mine), rows = [...paper, ...live], twin = (t) => String(t.paper_trade_id ?? "").startsWith("SHD:");   // LIVE + PAPER: the paper copy of a LIVE trade
  const legs = inOrder(rows.map((t, i) => leg(c, { key: `${t.live ? "L" : "P"}${t.trade_id ?? t.paper_trade_id ?? i}`, symbol: t.symbol, qty: t.qty, entry: t.entry_price, now: tick(c, t.symbol), stop: t.sl_price, paper: live.length > 0 && !t.live })));
  const open = legs.length > 0, own = counted(legs), total = totalOf(legs), book = open ? (live.length ? "LIVE" : "PAPER") : null, row = rowOf(c, id, book), t0 = (live.length ? live : rows).map((t) => toMs(t.entry_time)).filter((v) => v !== null);
  const gone = d.live && d.paper ? [...(d.paper.closed || []).filter((t) => mine(t) && !twin(t) && toMs(t.exit_time) >= start), ...(d.live.closed_today || [])] : null, n = gone ? gone.length : 0, net = gone ? gone.reduce((s, t) => s + (t.pnl_value ?? 0), 0) : 0, one = own.length === 1 ? (live.length ? live : rows)[0] : null;
  const see = watched(c, d.selection, 1, rows.map((t) => priceKey(t.symbol))), bare = live.filter((t) => ("sl_order_id" in t ? !t.sl_order_id : t.guarded === false)), alone = unguarded(), hours = cfg.session?.primary;
  const candle = (k, w) => w && [`Last bar, ${sideWord(k)}`, `${w.is_green ? "green" : "red"}, close ${fmtPrice(w.ha_close)}, average of the lows ${w.ema20_low != null ? fmtPrice(w.ema20_low) : "not ready"}${w.signal_action ? `; ${String(w.signal_action).toLowerCase()}${w.signal_reason ? ` (${w.signal_reason})` : ""}` : ""}`];
  return {
    mode, book, running: true, legs, open, kind: own.length > 1 ? `${own.length} trades` : kindOf(legs), ...(own.length === 1 ? sizeOf(legs) : { lots: null, qty: null }), done: false, watching: see,
    notes: [...bookNotes(mode, book, open), bare.length > 0 && (a ? { ...alone, text: `${alone.text} Its target order is missing.` } : alone)],
    pnl: open ? total.pnl : n ? net : null, pnlWord: open ? total.word : n ? "closed today, before charges" : "", facts: open ? [sinceFact(c, t0.length ? Math.min(...t0) : null), highFact(row, total.pnl), stopFact(c, legs), closedFact(net, n, false)] : [],
    bars: one ? [boughtBar(c, own[0], one.tp_price)] : [], waiting: open ? null : mode === "OFF" ? OFF : see.length ? "Waiting for the next entry" : "Waiting: no contract is picked yet",
    details: [["Rule", "buys on smoothed 1-minute bars: a green bar after a red one that touched the 20-bar average of the lows; the stop counts at a bar's close only"], hours && ["Times", `${hours.start ?? "09:15"} to ${hours.end ?? "15:20"}`],
      ["Closed today", gone ? `${count(gone.filter((t) => String(t.symbol).endsWith("CE")).length, "call")}, ${count(gone.filter((t) => String(t.symbol).endsWith("PE")).length, "put")}` : "not read yet"],
      ...live.map((t) => ["Target order at the broker", t.sl_order_id ? `number ${t.sl_order_id} for ${strikeWords(t.symbol)}` : `none for ${strikeWords(t.symbol)}`]),
      ...rows.filter((t) => num(t.tp_price) > 0 && legs.length > 1).map((t) => ["Target", `${strikeWords(t.symbol)} at ${fmtPrice(t.tp_price)}`]), ["Price", premium(cfg)], ["Target", aim(cfg)], ["Lots", cfg.quantity?.lots ?? "—"], candle("CE", d.candles?.CE), candle("PE", d.candles?.PE)],
  };
}
