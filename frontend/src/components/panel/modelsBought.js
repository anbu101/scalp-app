// frontend/src/components/panel/modelsBought.js — ── UI_ONE_LOOK_20261225 ── (TD-360, finding 29)
// The strategies that hold one contract at a time (Outrider, Ember, Breaker, Scenic, Scribe) or one on each side (Scala, which sells, and
// Harbor). Each takes its routes' own answers and gives the model of models.js.
import { num, pointsWords, priceKey, strikeWords } from "./words";
import { fmtMoney, fmtPrice, fmtTime, toMs } from "../kit/format";
import { NOT_RUNNING, OFF, bookNotes, changeBar, closedFact, count, counted, dayStart, entryOf, highFact, inOrder, kindOf, leg, modeOf, note, ownExits, premiumBar, rowOf, silent, sinceFact, sizeOf,
  stopFact, targetBar, tick, totalOf, unguarded, unwatched } from "./parts";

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

/** what Outrider, Ember and Breaker have in common: one bought contract, a route that says whether the strategy is there */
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

/* ── Ember ── GET /api/emc_v1/state */
export function ember(id, d, c) {
  const p = d.position, s = d.setup, a = c.admin, cfg = d.cfg || {}, day = d.day || {}, mode = modeOf(d.running ? d.mode : c.mode), net = (t) => (t.net_pnl != null ? t.net_pnl : gross(t)), done = closedRows(d.trades, net), ph = d.phase;
  const l = p && leg(c, { symbol: p.symbol, cp: p.side, qty: p.qty, entry: p.entry, now: tick(c, p.symbol) ?? p.mark, stop: p.sl }), skip = planned(d.refused), bad = (d.frozen || (d.refused && ph === "REFUSED") || ph === "PAUSED") && (a || !skip), cap = num(cfg.max_losses_per_day) || 0;
  const pair = `${cfg.ema_fast ?? 7} and ${cfg.ema_slow ?? 20}`, until = cfg.entry_cutoff || "14:00", now = s && tick(c, s.symbol), e = d.ema || {}, at = (t) => (typeof t === "string" ? t : fmtTime(t));
  const watching = s ? `Watching ${strikeWords(s.symbol)}${now ? ` at ${fmtPrice(now)}` : ""}: buys it when its averages are the right way round, until ${until}` : "";
  const wait = bad ? (skip ? "No trade today: its rules leave this day out" : "No trades today") : d.ready === false && !a ? "Not ready yet: no new trades until its prices are loaded" : !a ? "Waiting for the next entry" : { PRE_OPEN: "Waiting for the market to open", BOOTING: "Reading the price history", NO_NEW_ENTRIES: `No new trades after ${until}`, DONE: "Done for today",
    HALTED: `Done for today: ${day.losses ?? cap} losing trades` }[ph] || watching || "Waiting for the averages of NIFTY to cross";
  return oneContract(id, d, c, { p, l, mode, done, after: true, since: p?.entry_ts, waiting: wait, bars: p ? [boughtBar(c, l, p.tp)] : [],
    notes: (book) => [bad && !skip && note("amber", "Paused by a safety check: no new trades today.", p ? "The open trade still closes by itself." : ""), p && book === "LIVE" && ownExits(), a && p && s && note("quiet", watching)],
    details: [
      ["Rule", `when the averages ${pair} of ${cfg.spot_tf ?? 5}-minute NIFTY cross, picks the dearest weekly option of ${rupees(cfg.sel_prem_min ?? 150)} to ${rupees(cfg.sel_prem_max ?? 200)} and buys it once its own ${cfg.opt_tf ?? 5}-minute averages agree; stop ${cfg.sl_pts ?? 31} points, target ${cfg.tp_pts ?? 100} points, looked at every 2 seconds; out by ${cfg.eod_square_off ?? "15:15"}`],
      ["Limits", `no new trades from ${until}; ${cap ? `stops after ${count(cap, "losing trade")}` : "no limit on losing trades"}; no search from ${cfg.arm_skip_from || "—"} to ${cfg.arm_skip_to || "—"}${num(cfg.arm_hyst_pct) > 0 ? `; waits until the averages are ${cfg.arm_hyst_pct}% apart` : ""}${cfg.rearm_after_tp ? "; searches again after a target" : ""}`],
      (num(cfg.expiry_sl_pts) > 0 || cfg.expiry_entry_cutoff) && ["Expiry day", `stop ${num(cfg.expiry_sl_pts) || cfg.sl_pts} points${cfg.expiry_entry_cutoff ? `, no new trades from ${cfg.expiry_entry_cutoff}` : ""}${d.expiry_rules ? "; these rules count today" : ""}`],
      s && ["Watched", `${strikeWords(s.symbol)} since ${at(s.armed_at)}, then at ${fmtPrice(s.sel_px)}${s.warming ? "; its own averages are not ready yet" : ""}; ends at ${until} or when NIFTY crosses back`],
      ["NIFTY", `${d.spot ? `${fmtPrice(d.spot.close)} at ${fmtTime(d.spot.ts)}` : "no price bar yet"}; averages ${e.fast != null ? `${fmtPrice(e.fast)} and ${fmtPrice(e.slow)}, ${e.fast > e.slow ? "rising" : e.fast < e.slow ? "falling" : "equal"}` : "not ready"}`],
      ["Last cross", d.last_cross ? `${String(d.last_cross.dir).toLowerCase()} at ${at(d.last_cross.at)}` : "none today"], d.gap_cross && ["Cross at the open", at(d.gap_cross)],
      ["Trades today", `${day.entries ?? 0}, ${day.losses ?? 0} at a loss${cap ? ` (stops after ${cap})` : ""}`], ["Ended today", words(day.exits, endWord)], d.dte_tag && d.dte_tag !== "base" && ["Days to expiry", `${d.dte ?? "?"} (${d.dte_tag})`],
      d.heartbeat_ts && ["Last check", fmtTime(d.heartbeat_ts, { seconds: true })], bad && ["Why no trades", d.refused || "a cross of NIFTY changed afterwards"],
      ["Edition", num(cfg.arm_hyst_pct) > 0 || cfg.rearm_after_tp ? "E (12 Dec 2026), EMC_V1_Ember_Bible_EdE_20261212.pdf" : "sealed 11 Oct 2026, EMC_V1_Strategy_Bible_20261011.pdf"],
    ] });
}

/* ── Beacon ── GET /api/bb_v3/state: one BankNifty monthly option at a time, PAPER only for now (BB3_PAPER_20261226, TD-370) */
const BEACON_ENDS = { SL: "stop", XOVER: "SuperTrend", SLOW: "slow exit", EOD: "end of day", WEEKEND: "morning sale", KILL: "by you", MANUAL: "by you", STALE: "app closed" };
const LEG_WORD = { call: "call", put: "put", weekend: "weekend call" };
export function beacon(id, d, c) {
  const p = d.position, a = c.admin, cfg = d.cfg || {}, day = d.day || {}, mode = modeOf(d.running ? d.mode : c.mode), net = (t) => (t.net_pnl != null ? t.net_pnl : gross(t)), done = closedRows(d.trades, net), ph = d.phase, lv = d.levels;
  const l = p && leg(c, { symbol: p.symbol, cp: p.side, qty: p.qty, entry: p.entry, now: tick(c, p.symbol) ?? p.mark, stop: p.sl }), money = (v) => fmtMoney(v, { sign: false });
  const bad = (!!d.refused && ph === "REFUSED") || ph === "PAUSED", eod = cfg.eod_square_off || "15:20", n = cfg.candle_min ?? 2, losing = day.losing || {};
  const wait = bad ? "No trades today" : d.ready === false && !a ? "Not ready yet: no new trades until its prices are loaded" : !a ? "Waiting for the next entry"
    : { PRE_OPEN: "Waiting for the market to open", BOOTING: "Reading the BankNifty price history", DONE: "Done for today" }[ph]
    || (lv ? `Waiting for a ${n}-minute BankNifty close over ${fmtPrice(lv.r1)} (a call) or under ${fmtPrice(lv.s1)} (a put), with its band and RSI` : "Waiting for the first BankNifty candles");
  const sigs = (d.signals || []).map((s) => `${LEG_WORD[s.leg] || s.leg} ${s.at}${s.watched ? " (watched only)" : ""}${s.exit ? `, out ${s.exit}` : ""}`).join("; ");
  const seen = (d.seen || []).slice(-3).map((s) => s.text).join("; ");
  return oneContract(id, d, c, { p, l, mode, done, after: true, since: p?.entry_ts, waiting: wait, bars: p ? [boughtBar(c, l, null)] : [],
    notes: () => [bad && note("amber", "Paused by a safety check: no new trades today.", p ? "The open trade still closes by itself." : ""),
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
      ["Signals today", sigs || "none"], seen && ["Last seen", seen],
      ["Trades today", `${day.entries ?? 0}; at a loss: ${count(losing.call ?? 0, "call")}, ${count(losing.put ?? 0, "put")}`], ["Ended today", words(day.exits, (k) => BEACON_ENDS[k] || endWord(k))],
      d.next_session && ["Next session", `${d.next_session.date}, a break of ${count(d.next_session.break_days, "day")}`],
      d.heartbeat_ts && ["Last check", fmtTime(d.heartbeat_ts, { seconds: true })], bad && ["Why no trades", d.refused || "a safety check"],
      ["Edition", "1 (26 Dec 2026): the BB3 study's candidate L; PAPER until its paper weeks are done. More: BB3_Beacon_Bible_Ed3_20261226.pdf"],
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
