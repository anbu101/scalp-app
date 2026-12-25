// frontend/src/components/panel/modelsSold.js — ── UI_ONE_LOOK_20261225 ── (TD-360, finding 29)
// The strategies that sell premium: the condors, the Tigris family, Tomahawk and Timberwolf, Velvet. Each takes its state route's own
// answer (the admin's or the one of a standard licence, backend/app/api/standard_view.py) and gives the model of models.js.
import { contract, listWords, num, pointsWords, strikeWords } from "./words";
import { fmtDay, fmtMoney, fmtPrice, fmtTime, fmtWhen, toMs } from "../kit/format";
import { NOT_RUNNING, OFF, bookNotes, brokenOff, changeBar, count, counted, dayBar, dayStart, entryOf, highFact, inOrder, kindOf, leg, modeOf, moneyFact, note, ownExits, premiumBar, rowOf, sinceFact, splitFacts,
  closedFact, stopBar, stopFact, targetBar, tick, today, totalOf, unguarded, unwatched, sizeOf } from "./parts";

const isOpen = (l) => l.state === "OPEN";
const rupees = (v) => fmtMoney(v, { sign: false });

/* ── Icarus, Icefield, Indica ── GET /api/ic/{id}/state */
export function condor(id, d, c) {
  const g = d.group, raw = g?.legs || [], a = c.admin, close = d.next_open_time || "09:16";
  const of = (lid) => raw.find((l) => l.leg_id === lid);
  // the engine marks the legs as carried in the evening of the day they were opened: overnight they are from the next day on
  const early = (l) => isOpen(l) && l.carried && l.entry_date !== today(c.now);
  const legs = inOrder(raw.filter((l) => a || !l.phantom).map((l) => {
    const live = (l.ltp_age_s ?? 0) <= 60 ? tick(c, l.symbol) : null, now = live ?? l.ltp, root = a && l.is_adjust ? of(l.adjust_of) : null, wing = l.action === "BUY" && !l.is_adjust;
    return leg(c, {
      key: l.leg_id, symbol: l.symbol, sold: l.action === "SELL", cp: l.opt_type, expiry: l.expiry, qty: l.qty, entry: l.entry_price, now, age: live === null ? l.ltp_age_s : 0, state: l.state, exit: l.exit_price,
      reason: l.exit_reason, pnl: isOpen(l) ? undefined : l.pnl, stop: l.sl, sim: !!l.phantom, protection: a && wing, wayNote: a && wing ? "protection leg" : "", trail: a ? trailOf(l, num(now)) : null,
      tags: [a && l.is_adjust && `repair leg${root ? ` for the ${strikeWords(root.symbol, root.strike, root.opt_type)}` : ""}`, a && !l.is_adjust && /^L[1-4]N$/.test(l.leg_id || "") && "second condor",
        early(l) && l.entry_date && `since ${fmtDay(l.entry_date, { now: c.now })}`, l.phantom && "not booked, for reference", a && l.wing_fallback && "cheapest strike there was",
        a && l.mtc_repinned && "stop moved to the entry price"],
    });
  }));
  const real = legs.filter((l) => !l.sim), openLegs = real.filter((l) => l.open), closed = real.filter((l) => l.done && l.exit !== null);
  const open = openLegs.length > 0, busy = !!g && ["ENTERING", "CLOSING"].includes(g.state), book = g ? (g.paper ? "PAPER" : "LIVE") : null, mode = modeOf(d.mode), row = rowOf(c, id, book);
  const booked = g?.realized_pnl ?? closed.reduce((s, l) => s + (l.pnl || 0), 0);
  // the engine's own total while no price ticks: null as long as one open leg has none
  const total = totalOf(openLegs.map((l) => ({ ...l, protection: false })), booked);
  const carried = raw.filter(early), from = carried[0]?.entry_date, stays = open && !carried.length && (!!g?.carry_committed || raw.some((l) => isOpen(l) && l.carried));
  const days = openLegs.length ? raw.filter((l) => isOpen(l) && !l.phantom).map((l) => l.entry_date).filter(Boolean).sort() : [], t0 = closed.length ? null : entryOf(row);   // after a stop the last entry is a repair leg's
  const since = open ? sinceFact(c, t0 && (!days.length || today(toMs(t0)) === days[0]) ? t0 : null, days[0]) : null;
  const nightly = (d.exit_mode || "NEXT_OPEN") === "NEXT_OPEN", unarmed = a && book === "LIVE" ? carried.filter((l) => !(l.gtt_ids || []).length).length : 0;
  // whether the market opens today nobody here knows (a holiday); two minutes for the close itself
  const due = toMs(`${today(c.now)} ${close}`), late = due !== null && c.now > due + 120000, weekend = ["Sat", "Sun"].includes(fmtDay(c.now, { now: c.now, weekday: true }).slice(0, 3));
  const notes = [
    open && !d.engine_up && unwatched(c.name, book),
    ...bookNotes(mode, book, open || busy),
    g?.state === "ENTERING" && note("amber", "Going in: waiting for the fills."), g?.state === "CLOSING" && note("amber", "Closing: waiting for the fills."),
    g?.state === "ABORTED" && brokenOff(openLegs.length, book, !!d.engine_up),
    carried.length > 0 && note("amber", `Carried overnight: ${count(carried.length, "leg")} from ${from ? fmtDay(from, { now: c.now }) : "the day before"}.`,
      !a ? "The strategy closes them by itself at the next open." : weekend ? `The strategy closes them at ${close} on the next trading day.` : late ? `The strategy closes them at ${close} on the next trading day. If today is one, look at it: they should be closed by now.`
        : `The strategy closes them at ${close} if the market opens today.${unarmed ? " Nothing closes them before: their orders at the broker were taken out for the open." : ""}`),
    stays && note("amber", "Stays open overnight.", a ? `The strategy closes it at ${close} on the next trading day.${book === "LIVE" ? " The stop orders at the broker stay in place overnight." : ""}` : "The strategy closes it by itself on the next trading day."),
    a && g?.adjust_only && note("quiet", "Only the repair legs are booked.", "The condor itself is shown for reference, and its figures are not counted."),
  ];
  return {
    mode, book: open || busy ? book : null, running: !!d.engine_up, legs, open: open || busy, kind: kindOf(legs), ...sizeOf(legs), notes,
    pnl: open ? total.pnl : closed.length ? booked : null, pnlWord: open ? total.word : !closed.length ? "" : d.latched_today ? "closed today, before charges" : "the last trade, before charges",
    facts: open ? [since, highFact(row, total.pnl), stopFact(c, legs, booked), ...(closed.length ? splitFacts(booked, total.pnl === null ? null : total.pnl - booked) : [])] : [],
    bars: a ? [] : [premiumBar(real)],
    waiting: open || busy ? null : mode === "OFF" ? OFF : !d.engine_up ? NOT_RUNNING : d.latched_today ? (closed.length ? "Traded today, done" : "No trade today, and no new one will be opened") : `Waiting for the next entry${a && d.entry_time ? ` at ${d.entry_time}` : ""}`,
    done: !!d.latched_today,
    details: [
      d.entry_time && ["Times", `goes in at ${d.entry_time}, closes at ${nightly ? `${close} on the next trading day; on expiry day at ${d.expiry_exit_time || "15:28"}` : d.exit_time}`],
      ["Plan", "sells a call and a put, buys protection further out; after one stop it moves the other stop to its entry price and buys a repair leg. The prices and stops are in Settings"],
      g?.mtc_fired && ["Today", "one stop was hit, the other one was moved to its entry price"], g?.double_sl_minute && ["Today", "both stops were hit in the same minute"],
      unarmed > 0 && ["Orders at the broker", `none for ${count(unarmed, "carried leg")}: they were taken out before the open`],
    ],
  };
}
/** The trailing stop of a repair leg, as TrailRow.jsx draws it: from the stop in force to the best price (or to where it starts). */
function trailOf(l, now) {
  const t = l.trail;
  if (!t || !isOpen(l)) return null;
  const lo = num(t.armed ? t.sl : l.sl || l.entry_price), hi = num(t.armed ? t.high : t.arm_at), gap = now === null ? null : t.armed ? now - t.sl : t.arm_at - now;
  return {
    on: !!t.armed, pos: now === null || !(hi > lo) ? null : Math.max(0, Math.min(1, (now - lo) / (hi - lo))), title: t.armed ? "Trailing stop" : "Trailing stop, not started", high: `best price ${fmtPrice(t.high)}`,
    level: t.armed ? `stop now ${fmtPrice(t.sl)}` : `starts at ${fmtPrice(t.arm_at)}`, gap: gap === null ? "" : t.armed ? (gap > 0 ? `${pointsWords(gap)} above the stop` : "at the stop or below it") : gap > 0 ? `${pointsWords(gap)} to go` : "starts if this minute closes here",
    rule: t.armed ? `sells when a minute closes at the stop or below it, ${t.give_pct}% under the best price` : `starts at +${t.arm_pct}%, then follows ${t.give_pct}% under the best price`,
  };
}

/* ── Tigris, Tigris 2 ── GET /api/tsg_v1/state, /api/tsg_v2/state */
export function strangle(id, d, c) {
  const day = d.day, a = c.admin, skipped = !!day?.skip_reason, raw = skipped ? [] : day?.legs || [], v2 = id === "TSG_V2";
  const rootOf = (lid) => raw.find((l) => l.leg_id === String(lid).replace(/(#|ADJ).*$/, ""));
  const legs = inOrder(raw.map((l) => {
    const lid = String(l.leg_id || ""), root = rootOf(lid), again = lid.includes("#"), repair = lid.includes("ADJ"), noon = lid === "NOON", wing = l.action === "BUY" && !again && !repair && !noon;
    const iv = num(l.last_iv), end = num(l.iv_threshold), start = num(l.entry_iv), pc = (v) => `${(v * 100).toFixed(1)}%`;
    return leg(c, {
      key: lid, symbol: l.symbol, sold: l.action === "SELL", strike: l.strike, cp: l.opt_type, expiry: l.expiry, qty: l.qty, entry: l.entry_price, now: l.last_mark, state: l.state, exit: l.exit_price, exitTs: l.exit_ts, reason: l.exit_reason, pnl: l.pnl ?? undefined,
      protection: a && wing, wayNote: a && wing ? "protection leg" : a && end !== null && iv === null ? "no reading yet" : "", stopText: a && end !== null ? `volatility ${pc(end)}` : "",
      way: a && end !== null && iv !== null ? (start !== null && end > start ? Math.max(0, Math.min(100, ((iv - start) / (end - start)) * 100)) : iv >= end ? 100 : null) : null, wayBad: end !== null && iv !== null && iv >= end - 0.02,
      tags: a ? [again && "sold again after taking the profit", repair && `repair leg${root ? ` for the ${strikeWords(root.symbol, root.strike, root.opt_type)}` : ""}`, noon && "noon trade", iv !== null && end !== null && isOpen(l) && `volatility now ${pc(iv)}`] : [],
    });
  }));
  const openLegs = legs.filter((l) => l.open), closed = legs.filter((l) => l.done && l.exit !== null), open = openLegs.length > 0, going = !!day && !skipped && ["ENTERING", "CLOSING"].includes(day.state);
  const book = day && !skipped ? (day.paper ? "PAPER" : "LIVE") : null, mode = modeOf(d.mode), row = rowOf(c, id, book), booked = num(day?.realized) ?? 0, blind = openLegs.some((l) => l.now === null);
  const total = (open && !blind) || (!open && closed.length) ? num(day.day_mtm) : null;
  const stop = Math.abs(num(day?.mtm_sl_effective) ?? num(d.mtm_sl) ?? 0), base = legs.find((l) => l.sold), lots = base?.lots || num(d.lots) || 0, noon = legs.find((l) => l.key === "NOON" && l.pnl !== null);
  // where the day's bar ends: a fixed target, or (Tigris 2) the amount at which it takes the profit of the basket. After the first time the
  // route does not say from where it counts on, and past its last entry time it takes none: then there is no such end
  const bank = num(d.bank?.per_lot) > 0 ? num(d.bank.per_lot) * lots : 0, banked = num(d.bank?.banks) || 0, closesAt = num(day?.mtm_target_effective) ?? num(d.mtm_target) ?? 0;
  const takes = v2 && bank > 0 && !banked && fmtTime(c.now) < (d.bank.cutoff || "14:30") ? bank + (noon?.pnl || 0) : 0, goal = takes > 0 && !(closesAt > 0 && closesAt < takes) ? [takes, "Takes the profit at"] : [closesAt, "Closes at"];
  const adj = d.adj || {}, next = a ? (adj.pending || []).map((p) => `${p.kind === "BANK" ? "sells" : "buys"} a ${p.opt_type === "CE" ? "call" : "put"} for at most ${rupees(p.cap)}`) : [];
  return {
    mode, book: open || going ? book : null, running: !!d.engine_up, legs, open: open || going, kind: kindOf(legs, a), ...sizeOf(legs), done: !!d.latched_today,
    notes: [
      open && !d.engine_up && unwatched(c.name, book), ...bookNotes(mode, book, open || going),
      day?.state === "ENTERING" && note("amber", "Going in: waiting for the fills."), day?.state === "CLOSING" && note("amber", "Closing: waiting for the fills."),
      skipped && note("amber", "No trade today: the entry was rejected.", a ? String(day.skip_reason) : ""), day?.state === "ABORTED" && brokenOff(openLegs.length, book, !!d.engine_up),
      a && adj.post_sl && open && note("quiet", "The day's stop was hit.", "The bought leg runs on."), next.length > 0 && note("quiet", `In the next minute it ${listWords(next)}.`),
    ],
    pnl: total, pnlWord: open ? (blind ? "waiting for prices" : "") : !closed.length ? "" : d.latched_today ? "closed today, before charges" : "the last trade, before charges",
    facts: open ? [sinceFact(c, row?.first_entry_ts), moneyFact("Highest today", num(day.peak_mtm)), a && banked > 0 && ["Profit taken today", banked === 1 ? "once" : `${banked} times`], ...(closed.length ? splitFacts(booked, total === null ? null : total - booked) : [])] : [],
    bars: open ? [(a && !adj.post_sl && dayBar(total, stop, ...goal)) || premiumBar(legs) || (openLegs.length === 1 ? changeBar(openLegs[0]) : null)] : [],
    waiting: open || going ? null : mode === "OFF" ? OFF : skipped ? "No trade today" : !d.engine_up ? NOT_RUNNING : d.latched_today ? (closed.length ? "Traded today, done" : "Done for today, no new trade") : `Waiting for the next entry${a && d.entry_time ? ` at ${d.entry_time}` : ""}`,
    details: [
      d.entry_time && ["Times", `goes in at ${d.entry_time}, closes at ${d.exit_time}`], ["Lots", `${d.lots}${num(d.expiry_lots) > 0 ? `, on expiry day ${d.expiry_lots}` : ""}`],
      stop > 0 && ["Day's stop", `${fmtMoney(-stop)}${stop !== Math.abs(num(d.mtm_sl) ?? 0) ? ", worked out for today's lots" : ""}${num(d.mtm_sl_per_lot) > 0 ? `, ${rupees(d.mtm_sl_per_lot)} per lot` : ""}`],
      day?.iv_armed_used && ["Today", "the volatility stop has closed a sold leg"], ...(v2 ? tigris2(d, lots) : []),
    ],
  };
}
/** the rules line of the old Tigris 2 panel */
function tigris2(d, lots) {
  const b = d.bank || {}, j = d.adj || {}, n = d.noon || {}, per = num(b.per_lot) || 0, ce = num(j.ce_max) || 0, pe = num(j.pe_max) || 0;
  const when = [j.after_iv && "a volatility stop", j.after_sl && `the day's stop${[j.sl_from && ` from ${j.sl_from}`, j.sl_expiry_only && " on expiry day only"].filter(Boolean).join(",")}`].filter(Boolean);
  return [
    ["Taking the profit", per > 0 ? `at ${rupees(per)} per lot (${rupees(per * lots)}), then sells again until ${b.cutoff}${b.banks != null ? `; ${b.banks} today` : ""}` : "off"],
    ["Repair buy", ce > 0 || pe > 0 ? `${[ce > 0 && `a call for at most ${rupees(ce)}`, pe > 0 && `a put for at most ${rupees(pe)}`].filter(Boolean).join(", ")} after ${when.join(" or ") || "nothing"}; its stop follows from +${j.trail_arm_pct}%, ${j.trail_giveback_pct}% under the best price` : "off"],
    ["Noon trade", n.on ? `buys at ${n.time} when NIFTY has moved ${n.move_pct}%, for at most ${rupees(n.cap)}; stop ${n.stop_pct}% under the entry, moved to the entry at +${n.be_pct}%; looked at again at ${n.check || "—"}${n.status ? `; today: ${n.status}` : ""}` : "off"],
    num(d.wing_max_away) > 0 && ["Protection", `at most ${rupees(d.wing_max_away)} away from expiry day${d.is_expiry ? "; today is expiry day" : ""}`],
  ];
}

/* ── Tomahawk, Timberwolf ── { trades, status } of GET /api/tma/… and /api/tma2/… */
export function spread(id, d, c) {
  const st = d.status || {}, rows = d.trades || [], g = st.group, k = st.kicker || st.second_leg, a = c.admin, two = id === "TMA_V2", eng = st.signal_engine || {}, mode = modeOf(c.mode);
  const onBook = rows.filter((t) => t.status === "OPEN"), held = [g, k].filter(Boolean).map((p) => p.group_id), start = dayStart(c.now);
  // open rows nobody holds. A standard licence's rows carry no condition: match them by position instead
  const lost = !two ? (g ? [] : onBook) : onBook.filter((t) => ("condition" in t ? (t.condition === "WK" ? !st.kicker : !g) : !held.includes(t.group_id)));
  const rowFor = (gid, sym) => onBook.find((t) => t.group_id === gid && t.tradingsymbol === sym) || onBook.find((t) => t.tradingsymbol === sym) || {};
  const carried = (ts) => ts && ts * 1000 < start && `since ${fmtDay(ts, { now: c.now })}`;
  // two positions at a time can stand in two books: then the LIVE one is the trade
  const books = [g?.mode, k?.mode, ...lost.map((t) => t.mode)].map(modeOf).filter(Boolean), book = books.includes("LIVE") ? "LIVE" : books[0] || null, paper = (m) => book === "LIVE" && modeOf(m) === "PAPER";
  const legs = [], sell = g?.sell || {}, hedge = g?.hedge || {};
  if (g) {
    const r = rowFor(g.group_id, sell.symbol), h = rowFor(g.group_id, hedge.symbol);
    legs.push(leg(c, { key: "sell", symbol: sell.symbol, sold: true, strike: r.strike, cp: r.instrument_type, expiry: g.expiry || r.expiry, qty: sell.qty, entry: sell.entry, now: tick(c, sell.symbol), stop: sell.sl, paper: paper(g.mode) }));
    if (hedge.symbol) legs.push(leg(c, { key: "hedge", symbol: hedge.symbol, strike: h.strike, cp: h.instrument_type, expiry: g.expiry || h.expiry, qty: hedge.qty, entry: hedge.entry, now: tick(c, hedge.symbol), protection: true, paper: paper(g.mode), tags: [a && hedge.fallback && "cheapest strike there was"] }));
  }
  if (k) legs.push(leg(c, { key: "second", symbol: k.symbol, qty: k.qty, entry: k.entry, now: tick(c, k.symbol), paper: paper(k.mode), tags: [a ? "weekend position, sold at 09:20 on the next trading day, no stop" : "second position", carried(k.entry_ts)] }));
  for (const t of lost) legs.push(leg(c, { key: `book-${t.id ?? t.tradingsymbol}`, symbol: t.tradingsymbol, sold: t.direction === "SELL", strike: t.strike, cp: t.instrument_type, expiry: t.expiry, qty: t.qty, entry: t.entry_price, now: tick(c, t.tradingsymbol), stop: t.direction === "SELL" ? t.sl : null, paper: paper(t.mode), tags: ["nobody watches it", carried(t.entry_ts)] }));
  const open = legs.length > 0, all = inOrder(legs), total = totalOf(all), row = rowOf(c, id, book), main = counted(legs).find((l) => l.key === "sell");
  const gone = rows.filter((t) => t.status === "CLOSED" && t.exit_ts && t.exit_ts * 1000 >= start), net = gone.reduce((s, t) => s + (t.net_pnl || 0), 0), n = new Set(gone.map((t) => t.group_id)).size;
  const t0 = Math.min(...[...(g ? [rowFor(g.group_id, sell.symbol).entry_ts] : []), k?.entry_ts, ...lost.map((t) => t.entry_ts)].filter(Boolean)), guard = "gtt_id" in sell ? !!sell.gtt_id : "guarded" in sell ? !!sell.guarded : null;
  const p = st.pending, kp = st.kicker_pending;
  return {
    mode, book: open ? book : null, running: !st.disabled, legs: all, open, kind: kindOf(all), ...sizeOf(all), done: false,
    notes: [
      lost.length > 0 && note("red", `Nothing is watching ${count(lost.length, "open leg")}: ${listWords(lost.map((t) => `${t.direction === "SELL" ? "sold" : "bought"} ${strikeWords(t.tradingsymbol, t.strike, t.instrument_type)} at ${fmtPrice(t.entry_price)}`))}.`,
        "The app is still starting, waits for the broker login, or the strategy is stopped. Nothing closes them until it runs."),
      st.disabled && note("red", "The strategy is stopped after a check at the start.", "What the app has on its book and what the broker holds do not match. Check your positions at the broker, then restart the app."),
      ...bookNotes(mode, book, open), eng.frozen && note("amber", "Paused by a safety check: no new trades today.", open && !lost.length ? "The open trade still closes by itself." : ""),
      g && modeOf(g.mode) === "LIVE" && guard === false && unguarded(),
      a && p && note("quiet", `Going in at ${fmtTime(toMs(p.fill_ts) + 60000)}: sells ${strikeWords(p.sell)}, buys ${strikeWords(p.hedge)}.`), a && kp && note("quiet", `Weekend position: buys ${strikeWords(kp.symbol)} at ${fmtTime(toMs(kp.fill_ts) + 60000)}.`),
    ],
    pnl: open ? total.pnl : n ? net : null, pnlWord: open ? total.word : n ? "closed today, after charges" : "",
    facts: open ? [sinceFact(c, Number.isFinite(t0) ? t0 : null), highFact(row, total.pnl), stopFact(c, all), closedFact(net, n, true)] : [],
    bars: a && main && (num(sell.tp) !== null || main.stop !== null) ? [num(sell.tp) !== null && targetBar(main, sell.tp), stopBar(main)] : [premiumBar(all)],
    waiting: open ? null : mode === "OFF" ? OFF : st.disabled ? "Stopped" : `Waiting for the next entry${a ? ", looked for every 5 minutes" : ""}`,
    details: [
      ["Rule", `${two ? "four averages (13, 55, 89, 144)" : "three averages (5, 13, 89)"} on 5-minute NIFTY; sells the side against the trend and buys protection far out; ends at the target, at the stop or when ${two ? "13 and 55 cross" : "the averages cross"}${two ? "; one trade at a time" : ""}`],
      g && ["Trend", `${String(g.trend_side || "—").toLowerCase()}, ${g.trade_mode === "INTRADAY" ? "closed the same day" : g.trade_mode === "POSITIONAL" ? "may stay overnight" : String(g.trade_mode || "").toLowerCase()}`],
      g && modeOf(g.mode) === "LIVE" && ["Stop order at the broker", sell.gtt_id ? `number ${sell.gtt_id}` : "none"], eng.candles != null && ["Engine", `${eng.candles} price bars read, ${eng.signals_emitted || 0} signals`],
      eng.frozen && ["Safety check", eng.freeze_reason || "the price history changed afterwards"],
    ],
  };
}

/* ── Velvet ── GET /api/vet/state */
export function velvet(id, d, c) {
  const p = d.position, w = p?.wing || p?.second_leg, a = c.admin, cfg = d.cfg || {}, eng = d.engine, sig = d.signal, mode = modeOf(d.mode);
  const price = (l) => (l.mark_src === "LTP" ? tick(c, l.symbol) ?? l.mark : l.mark), tag = (l) => (l.mark == null || l.mark_src === "LTP" ? "" : l.mark_src === "LTP_STALE" ? "an old price" : "price of the last full minute");
  const mk = (l, o) => leg(c, { key: l.symbol, symbol: l.symbol, sold: l.direction === "SHORT", strike: l.strike, cp: l.side, expiry: l.expiry, qty: l.qty, entry: l.entry, now: price(l), ...o });
  const legs = p ? [mk(p, { stop: p.sl, tags: [p.carried && `since ${fmtDay(p.entry_ts, { now: c.now })}`, tag(p)] }), ...(w ? [mk(w, { sold: false, protection: true, tags: [tag(w)] })] : [])] : [];
  const open = !!p, main = legs[0], total = totalOf(legs), book = open ? modeOf(p.mode) : null, row = rowOf(c, id, book), lost = open && (d.position_source === "DB" || !d.running), short = !d.frozen && (d.ready === false || eng?.warmup_ok === false);
  const cap = num(cfg.max_trades_per_day) || 0, made = num(d.day?.entries) || 0, n = num(d.day?.closed_today) || 0, net = num(d.today_net) || 0, last = String(cfg.exit_time || "15:15") <= "15:20" ? cfg.exit_time || "15:15" : "15:20";
  const age = eng?.last_bar_ts ? c.now / 1000 - (eng.last_bar_ts + 300) : null, dull = d.running && age !== null && age > 480 && age < 6 * 3600, spot = tick(c, "NIFTY50") ?? num(d.spot?.ltp) ?? num(sig?.spot);
  const ends = open && a ? ["Ends on", `${p.tp != null ? "the target, " : ""}${p.sl != null ? "the stop, " : ""}a change of signal, or ${d.positional === false ? `at ${cfg.exit_time || "15:15"}` : `expiry day ${last}`}`] : null;
  const view = sig ? (sig.in_range ? "in the channel" : sig.condition > 0 ? "rising" : sig.condition < 0 ? "falling" : "neutral") : "", trend = sig ? (sig.dir_trend > 0 || sig.dir_trend === "UP" ? "up" : sig.dir_trend < 0 || sig.dir_trend === "DOWN" ? "down" : "flat") : "";
  const pcts = [num(cfg.tp_pct) > 0 && `target at ${cfg.tp_pct}%`, num(cfg.sl_pct) > 0 && `stop at ${cfg.sl_pct}%`].filter(Boolean), away = open && spot !== null && num(p.strike) !== null ? spot - p.strike : null;
  return {
    mode, book, running: !!d.running, legs, open, kind: kindOf(legs), lots: open ? num(p.lots) ?? main.lots : null, qty: main?.qty ?? null, done: false,
    notes: [
      lost && unwatched(c.name, book), ...bookNotes(mode, book, open),
      d.frozen && note("amber", "Paused by a safety check: no new trades for now.", open && !lost ? "The open trade still closes by itself." : ""),
      short && (a && eng ? note("amber", `Not ready yet: ${eng.warmup_sessions} of ${eng.warmup_required} days of prices are loaded.`, "It decides nothing until they are.") : note("amber", "Not ready yet.", "No new trades until its prices are loaded.")),
      dull && note("amber", `No new price bar since ${fmtTime(eng.last_bar_ts)}.`, "The strategy decides when the next one is there."), open && book === "LIVE" && ownExits(),
    ],
    pnl: open ? total.pnl : n ? net : null, pnlWord: open ? total.word : n ? "closed today, after charges" : "",
    facts: open ? [sinceFact(c, p.entry_ts), highFact(row, total.pnl), ends, stopFact(c, legs), closedFact(net, n, true)] : [],
    bars: open ? [main.sold ? premiumBar(legs) : changeBar(main), a && p.tp != null && targetBar(main, p.tp), a && stopBar(main)] : [],
    waiting: open ? null : mode === "OFF" ? OFF : !d.running ? NOT_RUNNING : a && cap > 0 && made >= cap ? `Done for today: ${made} of ${cap} trades made` : `Waiting for the next entry${a ? `, looked for every 5 minutes until ${cfg.entry_cutoff || "15:00"}` : ""}`,
    details: [
      ["Rule", `${d.leg_action === "SELL" ? "sells options" : "buys options"}, one trade at a time, ${d.positional ? "may stay overnight" : `closed by ${cfg.exit_time || "15:15"}`}; ${pcts.length ? `${pcts.join(" and ")} of the premium at a 5-minute close, else ends on a change of signal` : "no target or stop, ends on a change of signal"}`],
      sig && ["Market", `${view}, trend ${trend} (5-minute bar of ${fmtTime(sig.bar_ts)})`], spot !== null && ["NIFTY", `${fmtPrice(spot)}${away === null ? "" : `, ${pointsWords(away)} ${(p.side === "PE") === (away > 0) ? "out of" : "in"} the money`}`],
      open && main.sold && main.now !== null && ["Still to earn", `${rupees(main.now * main.qty)} if the price falls to 0`], ["Trades today", cap > 0 ? `${made} of ${cap}` : `${made}, no limit`],
      ["Size and limits", `${cfg.lots ?? "—"} ${cfg.lots === 1 ? "lot" : "lots"} of ${cfg.lot_size ?? "—"}; no new trade from ${cfg.entry_cutoff || "15:00"}${cfg.hedge_enabled ? `; protection for at most ${rupees(cfg.hedge_max_premium)}` : ""}${num(cfg.premium_min) > 0 ? `; sells at ${rupees(cfg.premium_min)} or more` : ""}`],
      eng && ["Price bars", `${eng.bars_today ?? 0} one-minute bars today, last 5-minute bar ${eng.last_bar_ts ? fmtWhen(eng.last_bar_ts, { now: c.now }) : "not there yet"}`], d.frozen && ["Safety check", d.freeze_reason || "the price history changed afterwards"],
      open && contract(p.symbol).expiry && ["Expiry", `${fmtDay(p.expiry || contract(p.symbol).expiry, { now: c.now })}, closes itself at ${last} that day`],
    ],
  };
}
