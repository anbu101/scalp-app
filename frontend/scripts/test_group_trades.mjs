// frontend/scripts/test_group_trades.mjs — ── UI_SAY_IT_20261225 ── (TD-356) TC-UITRD-0001…0014, TC-EMF-0497…0499: legs → whole trades.
// One row of /paper_trades or /trades/history is one leg. components/trades/groupTrades.js turns them into the trades a person counts, by the
// Statement's rule; backend/app/api/test_trades_whole.py holds the two together on the real routes. Made-up trades only.
//   node frontend/scripts/test_group_trades.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const G = await import(`data:text/javascript;base64,${readFileSync(join(SRC, "components/trades/groupTrades.js")).toString("base64")}`);
let pass = 0, fail = 0;
const eq = (id, name, got, want) => {
  const a = JSON.stringify(got), b = JSON.stringify(want);
  if (a === b) { pass++; console.log(`  PASS  ${id} ${name}`); } else { fail++; console.log(`  FAIL  ${id} ${name}\n        got  ${a}\n        want ${b}`); }
};
const T = (d, h, m) => Math.floor(Date.parse(`2026-12-${String(d).padStart(2, "0")}T${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:00+05:30`) / 1000);
const D = (d) => ({ from: T(d, 0, 0), to: T(d, 0, 0) + 86400 });
let n = 0;
const live = (sid, sym, dir, ent, ext, tin, tout, o = {}) => ({ trade_id: `t${++n}`, strategy_id: sid, symbol: sym, trade_direction: dir, qty: 650, entry_price: ent, exit_price: ext, sl_price: 0, tp_price: 0,
  entry_time: tin, exit_time: tout, state: ext == null ? "PROTECTED" : "CLOSED", pnl_value: ext == null ? null : (dir === "SHORT" ? ent - ext : ext - ent) * 650, total_charges: ext == null ? null : 50, exit_reason: ext == null ? null : "NEXT_OPEN", ...o });
const condor = (gid, day, exits, o = {}) => [["26300CE", "SHORT", 142], ["25700PE", "SHORT", 128], ["26800CE", "LONG", 12], ["25200PE", "LONG", 11]].map(([k, d, e], i) =>
  live("IC_V2", `NIFTY26D29${k}`, d, e, exits[i]?.[0] ?? null, T(day, 9, 20), exits[i]?.[1] ?? null, { group_id: gid, trade_class: `L${i + 1}`, sl_price: i < 2 ? e * 1.5 : 0, exit_reason: exits[i]?.[2] ?? (exits[i] ? "NEXT_OPEN" : null), ...o }));

// 1 the finding's picture: one condor won, one lost
{ const rows = [...condor("A", 21, [[60, T(22, 9, 16)], [101, T(22, 9, 16)], [4, T(22, 9, 16)], [2, T(22, 9, 16)]]), ...condor("B", 22, [[213, T(22, 11, 0), "SL"], [140, T(22, 14, 30), "MTC_COST"], [9, T(22, 14, 31), "HEDGE_FLAT"], [8, T(22, 14, 31), "HEDGE_FLAT"]])];
  const t = G.groupTrades(rows, { book: "LIVE", ...D(22) }), s = G.tradeStats(t);
  eq("TC-UITRD-0001", "two condors = two trades", [t.length, s.closed, s.won, s.lost, s.winRate, s.legsWon, s.legsLost], [2, 2, 1, 1, 50, 2, 6]);
  eq("TC-UITRD-0001", "kind, lots, how it ended", t.map((x) => [x.kind, x.lots, G.endedWords(x.reason, true), G.endedWords(x.reason, false)]), [["Iron condor", 10, "Stop at the entry price", "Closed"], ["Iron condor", 10, "Closed at the open", "Closed"]]); }
// 2 a carried condor closed over two days: money on its own day, the trade once, on the last day
{ const rows = condor("C", 22, [[60, T(23, 11, 5)], [101, T(24, 10, 10)], [4, T(24, 10, 10)], [2, T(24, 10, 10)]]);
  const y = G.groupTrades(rows, { book: "LIVE", ...D(23) }), d = G.groupTrades(rows, { book: "LIVE", ...D(24) });
  eq("TC-UITRD-0002", "yesterday: money, no trade", [y[0].here.gross, y[0].here.legs, y[0].counts, G.tradeStats(y).closed], [53300, 1, false, 0]);
  eq("TC-UITRD-0002", "listed on both days", [y[0].listed, d[0].listed, G.groupTrades(rows, { book: "LIVE", ...D(21) })[0].listed], [true, true, false]);
  eq("TC-UITRD-0002", "today: the trade counts, the rest is away", [d[0].here.gross, d[0].away, d[0].counts, d[0].net], [(27 - 8 - 9) * 650, 53300 - 50, true, (82 + 27 - 17) * 650 - 200]); }
// 3 partly closed condor: open, money counted, neither won nor lost; adjustment buy later = same trade
{ const rows = [...condor("E", 24, [[213, T(24, 11, 0), "SL"]]), live("IC_V2", "NIFTY26D2926300CE", "LONG", 210, null, T(24, 11, 1), null, { group_id: "E", trade_class: "L1A", qty: 650 })];
  const [t] = G.groupTrades(rows, { book: "LIVE", ...D(24) }), p = G.withPrices(t, { NIFTY26D2925700PE: 120, NIFTY26D2926800CE: 20, NIFTY26D2925200PE: 9, NIFTY26D2926300CE: 230 });
  eq("TC-UITRD-0003", "partly closed", [t.open, t.legs.length, t.kind, t.counts, t.here.gross, p.live, p.pnl], [true, 5, "Iron condor", false, -46150, (8 + 8 - 2 + 20) * 650, -46150 + 34 * 650]);
  eq("TC-UITRD-0003", "a missing price: no guess", G.withPrices(t, {}).pnl, null);
  const px = { NIFTY26D2925700PE: 120, NIFTY26D2926800CE: 20, NIFTY26D2925200PE: 9, NIFTY26D2926300CE: 230 }, f = G.figures(G.groupTrades(rows, { book: "LIVE", ...D(24) }), px);
  eq("TC-UITRD-0003", "figures: open legs before charges, the closed leg after charges, nothing twice", [f.open, f.closed, f.charges, f.openTrades, f.closedTrades], [34 * 650, -46150 - 50, 50, 1, 0]);
  eq("TC-UITRD-0003", "figures: one price missing = a dash", G.figures(G.groupTrades(rows, { book: "LIVE" }), {}).open, null); }
// 4 Tigris: one group id for days; the ten minutes decide. A later noon buy is its own trade
{ const L = (sym, dir, d, h, m) => live("TSG_V2", sym, dir, 60, 50, T(d, h, m), T(d, 15, 10), { group_id: "TSG_V2_20261221", exit_reason: "EOD" });
  const rows = [21, 22].flatMap((d) => [L("NIFTY26D2926300CE", "SHORT", d, 9, 16), L("NIFTY26D2925700PE", "SHORT", d, 9, 16), L("NIFTY26D2926800CE", "LONG", d, 9, 17), L("NIFTY26D2925200PE", "LONG", d, 9, 17)]).concat(L("NIFTY26D2926200CE", "LONG", 22, 12, 2));
  eq("TC-UITRD-0004", "Tigris by day", G.groupTrades(rows, { book: "LIVE" }).map((t) => [t.kind, t.legs.length]), [["Bought call", 1], ["Strangle with wings", 4], ["Strangle with wings", 4]]); }
// 5 single-leg strategies share a word in group_id: each row is a trade; live rows leave Trades
{ const r = (id, sid, mode, dir, ent, ext, sl, tp, h, o = {}) => ({ paper_trade_id: id, strategy_name: sid, trade_mode: mode, symbol: "NIFTY26D2926000CE", trade_direction: dir, qty: 130, lots: 2, lot_size: 65, entry_price: ent, exit_price: ext, sl_price: sl, tp_price: tp,
    entry_time: T(24, h, 1), exit_time: ext == null ? null : T(24, h, 40), state: ext == null ? "OPEN" : "CLOSED", pnl_value: ext == null ? null : (ext - ent) * 130, group_id: "ORB", exit_reason: ext == null ? null : "GTT_TP", ...o });
  const rows = [r("o1", "ORB_V1", "PAPER", "LONG", 100, 140, 26010, 140, 10), r("o2", "ORB_V1", "PAPER", "LONG", 100, null, 26010, 160, 11), r("o3", "ORB_V1", "LIVE", "LONG", 100, null, 26010, 160, 11), r("n", "TMA_V2", undefined, undefined, 100, null, null, null, 12, { group_id: undefined })];
  const t = G.groupTrades(rows, { book: "PAPER" });
  eq("TC-UITRD-0005", "Outrider: every row its own; live left out; no trade_mode = paper", t.map((x) => [x.id, x.kind, x.lots, x.open]), [["TMA_V2|t:" + T(24, 12, 1), "Bought call", 2, true], ["ORB_V1|r:o2", "Bought call", 2, true], ["ORB_V1|r:o1", "Bought call", 2, false]]);
  eq("TC-UITRD-0005", "Outrider: an index stop is named, never subtracted", [G.levels(t[1].legs[0]), G.distances(t[1].legs[0], 120)], [{ stop: "index 26,010", target: "160.00" }, { stop: "", target: "40 points away" }]); }
// 6 stops in words
{ const [t] = G.groupTrades(condor("Z", 24, []), { book: "LIVE" }), [s, , w] = t.legs;
  eq("TC-UITRD-0006", "a sold leg that is winning is far from its stop", [G.legName(s), G.expiryName(s), G.levels(s), G.distances(s, 68)], ["Sold 26,300 CE", "29 Dec", { stop: "213.00", target: "—" }, { stop: "145 points away", target: "" }]);
  eq("TC-UITRD-0006", "at or beyond it", [213, 220, 208.5].map((n) => G.distances(s, n).stop), ["reached", "reached", "4.5 points away"]);
  eq("TC-UITRD-0006", "a wing has none", [G.levels(w), G.distances(w, 5)], [{ stop: "—", target: "—" }, { stop: "", target: "" }]);
  eq("TC-UITRD-0006", "no price yet", G.distances(s, null), { stop: "", target: "" });
  const [half] = G.groupTrades(condor("Y", 24, [[213, T(24, 11, 0), "SL"]]), { book: "LIVE" }), other = half.legs.find((l) => l.short && l.open);
  eq("TC-UITRD-0006", "after one side stopped, the other's saved stop is the old one", [G.stopMoved(half, other), G.levels(other, true).stop, G.distances(other, 120, true).stop], [true, "192.00 at the start", ""]);
  // ── UI_CHECK_20261228 ── (DEF-355) the server put the stop of now into the row
  const nowRow = { ...other, sl: 150, row: { ...other.row, stop_now: true } };
  eq("TC-UITRD-0088", "the stop as the strategy has it now is shown as it is, with its distance", [G.stopMoved(half, nowRow), G.levels(nowRow, G.stopMoved(half, nowRow)).stop, G.distances(nowRow, 120, G.stopMoved(half, nowRow)).stop], [false, "150.00", "30 points away"]); }
{ const L = (id, sid, dir, ent, sl, tp) => G.groupTrades([{ paper_trade_id: id, strategy_name: sid, symbol: "NIFTY26DEC26000CE", trade_direction: dir, qty: 65, entry_price: ent, sl_price: sl, tp_price: tp, entry_time: T(24, 10, 0), state: "OPEN" }], { book: "PAPER" })[0].legs[0];
  eq("TC-UITRD-0007", "Tigris: 0.00 is no level", G.levels(L("a", "TSG_V1", "SHORT", 47.35, 0, 0)), { stop: "—", target: "—" });
  eq("TC-UITRD-0007", "Timberwolf: sold, stop above, target below", G.distances(L("b", "TMA_V2", "SHORT", 191.4, 287.1, 95.7), 142.1), { stop: "145 points away", target: "46 points away" });
  eq("TC-UITRD-0007", "Ember: bought, stop below, target above", G.distances(L("c", "EMC_V1", "LONG", 100, 80, 140), 112), { stop: "32 points away", target: "28 points away" });
  eq("TC-UITRD-0007", "an old sold row that says LONG", [L("d", "SCALP_V1", "LONG", 100, 130, 60).short, L("e", "SCALP_V1", null, 100, 130, 60).short, L("f", "HA_V1", "LONG", 100, 80, 140).short], [true, true, false]); }
// 7 Timberwolf spread without a group (backend not yet passing it), Velvet, retired, BankNifty
{ const p = (sid, sym, dir, h, m, qty, o = {}) => ({ paper_trade_id: `p${++n}`, strategy_name: sid, trade_mode: "PAPER", symbol: sym, trade_direction: dir, qty, entry_price: 90, exit_price: 40, pnl_value: (dir === "SHORT" ? 50 : -50) * qty, total_charges: 60, entry_time: T(23, h, m), exit_time: T(24, 9, 16), state: "CLOSED", exit_reason: "XOVER", ...o });
  const t = G.groupTrades([p("TMA_V2", "NIFTY26DEC25050CE", "SHORT", 10, 30, 65), p("TMA_V2", "NIFTY26DEC26100CE", "LONG", 10, 30, 65), p("VET_V1", "NIFTY26D2925000PE", "SHORT", 11, 0, 65, { group_id: "V1" }), p("VET_V1", "NIFTY26D2924600PE", "LONG", 11, 0, 65, { group_id: "V1" }), p("VET_V1", "NIFTY26D2925050PE", "SHORT", 11, 5, 65, { group_id: "V2" }),
    p("BB", "BANKNIFTY26DEC57000CE", "LONG", 12, 0, 60), p("PST_SELL", "NIFTY26D2925000CE", "SHORT", 13, 0, 65), p("SCALP V1", "NIFTY26D2925000CE", "SHORT", 14, 0, 100)], { book: "PAPER", ...D(24) });
  eq("TC-UITRD-0008", "kinds, lots", t.map((x) => [x.sid, x.kind, x.lots, x.qty]), [["SCALP_V1", "Sold call", null, 100], ["PST_SELL", "Sold call", 1, 65], ["BB_V1", "Bought call", 2, 60], ["VET_V1", "Sold put", 1, 65], ["VET_V1", "Put spread", 1, 65], ["TMA_V2", "Call spread", 1, 65]]); }
// 8 no exit price
{ const [t] = G.groupTrades([{ paper_trade_id: "s", strategy_name: "VET_V1", symbol: "NIFTY26D2925000PE", trade_direction: "SHORT", qty: 65, entry_price: 90, exit_price: null, pnl_value: null, entry_time: T(23, 11, 0), exit_time: null, state: "CLOSED", exit_reason: "STALE_EOD_SWEEP" }], { book: "PAPER" });
  eq("TC-UITRD-0009", "closed without a price: listed, not counted", [t.open, t.unpriced, t.counts, G.endedWords(t.reason, true)], [false, 1, false, "Closed by the app's check"]); }
// 9 words
eq("TC-UITRD-0010", "reasons", ["KILL", "SQUAREOFF", "BROKER_EXIT", "UNWIND", "ENTRY_TIMEOUT", "MTC_COST", "SL", "GTT_SL", "SL_HIT", "IV_SL_HEDGE", "MTM_SL", "MAX_LOSS", "TP", "GTT_TP", "TARGET", "MTM_TARGET", "ADJ_TP", "MTM_BANK", "BANK", "ADJ_TRAIL", "MTM_TRAIL", "FLIP", "XOVER", "ST_FLIP_BEAR", "NEXT_OPEN", "EXPIRY_EXIT", "EXPIRED", "EOD_SQUARE_OFF", "EOD_WATCHDOG_FORCECLOSE", "MTM_CUT", "NOON_TIME", "TIME", "HEDGE_FLAT", "STALE:x", "WHAT_IS_THIS", ""].map((r) => G.endedWords(r, true)),
  ["Closed by you", "Closed by you", "Closed at the broker", "Entry not completed", "Entry not completed", "Stop at the entry price", "Stop hit", "Stop hit", "Stop hit", "Stop hit", "Stop hit", "Stop hit", "Target reached", "Target reached", "Target reached", "Target reached", "Target reached", "Profit booked", "Profit booked", "Trailing stop", "Trailing stop", "Signal changed", "Signal changed", "Signal changed", "Closed at the open", "Expiry", "Expiry", "End of day", "End of day", "Time limit", "Time limit", "Time limit", "Protection sold", "Closed by the app's check", "WHAT IS THIS", "Closed"]);
// ── UI_TRADES_20261225 ── (TD-359, review T3) no trade of an admin reads only "Closed" while the app knows why
eq("TC-UITRD-0084", "a SuperTrend exit is a changed signal; a reason without words of its own is shown as the app wrote it, to an admin only",
  [true, false].map((admin) => ["SuperTrend", "SUPERTREND", "MANUAL_RECONCILE", "SL (OUTAGE CORRECTED)", ""].map((r) => G.endedWords(r, admin))),
  [["Signal changed", "Signal changed", "MANUAL RECONCILE", "SL (OUTAGE CORRECTED)", "Closed"], ["Closed", "Closed", "Closed", "Closed", "Closed"]]);
eq("TC-UITRD-0011", "contracts", ["NIFTY26D2925500PE", "NIFTY2611325750CE", "NIFTY26DEC25050CE", "BANKNIFTY26OCT57000PE", "NIFTY 26N17 25400 PE", "X"].map((s) => { const c = G.contract(s); return [c.root, c.strike, c.type, c.expiry]; }),
  [["NIFTY", 25500, "PE", "2026-12-29"], ["NIFTY", 25750, "CE", "2026-01-13"], ["NIFTY", 25050, "CE", "2026-12"], ["BANKNIFTY", 57000, "PE", "2026-10"], ["NIFTY", 25400, "PE", "2026-11-17"], ["", null, "", ""]]);
// ── SNX_V1_20261228 ── Sphinx (TD-390): the first Sensex options
eq("TC-SPHUI-0040", "a Sensex contract is read from its name, also the last weekly of a month", ["SENSEX26D3185000PE", "SENSEX26N1984300CE", "SENSEX26DEC85000CE", "SENSEX2710785000CE", "BSE SENSEX"].map((s) => { const c = G.contract(s); return [c.root, c.strike, c.type, c.expiry]; }),
  [["SENSEX", 85000, "PE", "2026-12-31"], ["SENSEX", 84300, "CE", "2026-11-19"], ["SENSEX", 85000, "CE", "2026-12"], ["SENSEX", 85000, "CE", "2027-01-07"], ["SENSEX", null, "", ""]]);
{ const S = (id, sym, qty, o = {}) => ({ paper_trade_id: id, strategy_name: "SNX_V1", symbol: sym, trade_direction: "LONG", qty, entry_price: 400, exit_price: 450, pnl_value: 50 * qty, entry_time: T(22, 15, 15), exit_time: T(23, 9, 16), state: "CLOSED", exit_reason: "NEXT_MORNING", group_id: "SNX", trade_class: "evening", ...o });
  const t = G.groupTrades([S("a", "SENSEX26DEC85000CE", 200), S("b", "SENSEX26DEC84000PE", 40, { entry_time: T(22, 10, 0), exit_time: T(22, 11, 0), exit_reason: "SL", trade_class: "break" }), S("c", "SENSEX2710785000CE", 250), S("d", "SENSEX2710785000CE", 200, { lot_size: 20 })], { book: "PAPER" });
  eq("TC-SPHUI-0041", "Sphinx: every row is a trade of its own although they share one group; lots of 20, and of 25 from the contract of 7 Jan 2027; the row's own lot size goes first",
    t.map((x) => [x.kind, x.lots, x.qty, x.gross, G.endedWords(x.reason, true), G.endedWords(x.reason, false)]).sort((a, b) => a[1] - b[1] || a[2] - b[2]),
    [["Bought put", 2, 40, 2000, "Stop hit", "Closed"], ["Bought call", 10, 200, 10000, "Sold the next morning", "Closed"], ["Bought call", 10, 200, 10000, "Sold the next morning", "Closed"], ["Bought call", 10, 250, 12500, "Sold the next morning", "Closed"]]); }
eq("TC-SPHUI-0042", "the two new ways a trade ends, for an admin and for everybody else", ["NEXT_MORNING", "MAKE_ROOM"].map((r) => [G.endedWords(r, true), G.endedWords(r, false)]), [["Sold the next morning", "Closed"], ["Sold for the weekend or evening trade", "Closed"]]);
{ const page = readFileSync(join(SRC, "pages/PaperTrades.jsx"), "utf8"), f = new Function(`${/const ZCHARGES = \{[\s\S]*?\n\};/.exec(page)[0]}\n${/function calcCharges[\s\S]*?\n\}/.exec(page)[0]}\n${/^const chargesOf = .*$/m.exec(page)[0]}\nreturn chargesOf;`)();
  const row = (symbol) => ({ symbol, qty: 200, entry_price: 400, exit_price: 450 }), by = (rate) => Math.round((40 + 0.0015 * 90000 + rate * 170000 + 0.000001 * 170000 + 0.00003 * 80000 + 0.18 * (40 + rate * 170000 + 0.000001 * 170000)) * 100) / 100;
  eq("TC-SPHUI-0043", "charges the Trades page works out: a Sensex option pays BSE's 0.0325% on its premium, NIFTY and BankNifty as before", [f(row("SENSEX26DEC85000CE"), 1), f(row("NIFTY26DEC25000CE"), 1), f(row("BANKNIFTY26DEC57000CE"), 1)], [by(0.000325), by(0.0003553), by(0.0003553)]); }
// ── EMBER_F_20270101 ── Ember (TD-438): NIFTY options, and Sensex options on the day Sensex's own contract ends
{ const E = (id, sym, qty, o = {}) => ({ trade_id: id, strategy_id: "EMC_V1", symbol: sym, trade_direction: "LONG", qty, entry_price: 100, exit_price: 90, sl_price: 70, tp_price: 0, pnl_value: -10 * qty, total_charges: 60, entry_time: T(22, 10, 15), exit_time: T(22, 11, 0), state: "CLOSED", exit_reason: "SL", group_id: "EMC", trade_class: "trend", ...o });
  const t = G.groupTrades([E("a", "NIFTY26D2926000CE", 650), E("b", "NIFTY26D2925900PE", 650, { exit_reason: "TIME", trade_class: "trap", entry_time: T(22, 11, 5), exit_time: T(22, 12, 36) }), E("c", "SENSEX26D2485000CE", 200, { exit_reason: "XOVER", entry_time: T(24, 10, 0), exit_time: T(24, 10, 40) }), E("d", "SENSEX2710785000PE", 250, { exit_reason: "READING", trade_class: "pause", entry_time: T(24, 11, 0), exit_time: T(24, 12, 0) })], { book: "LIVE" });
  eq("TC-EMF-0497", "Ember: every row is a trade of its own although they share one group; NIFTY lots of 65, Sensex lots of 20, and of 25 from the contract of 7 Jan 2027",
    t.map((x) => [x.kind, x.lots, x.qty, x.net, G.endedWords(x.reason, true)]).sort((a, b) => a[2] - b[2] || (a[0] < b[0] ? -1 : 1)),
    [["Bought call", 10, 200, -2060, "Signal changed"], ["Bought put", 10, 250, -2560, "Signal gone"], ["Bought call", 10, 650, -6560, "Stop hit"], ["Bought put", 10, 650, -6560, "Time limit"]]); }
eq("TC-EMF-0498", "how Ember's trades end, for an admin; everybody else reads Closed", ["SL", "TP", "READING", "XOVER", "INDEX_SL", "INDEX_TP", "TIME", "EOD"].map((r) => [G.endedWords(r, true), G.endedWords(r, false)]),
  [["Stop hit", "Closed"], ["Target reached", "Closed"], ["Signal gone", "Closed"], ["Signal changed", "Closed"], ["Index went against it", "Closed"], ["Index went far enough", "Closed"], ["Time limit", "Closed"], ["End of day", "Closed"]]);
{ const page = readFileSync(join(SRC, "pages/PaperTrades.jsx"), "utf8"), f = new Function(`${/const ZCHARGES = \{[\s\S]*?\n\};/.exec(page)[0]}\n${/function calcCharges[\s\S]*?\n\}/.exec(page)[0]}\n${/^const chargesOf = .*$/m.exec(page)[0]}\nreturn chargesOf;`)();
  const row = (strategy_name, symbol) => f({ strategy_name, symbol, qty: 650, entry_price: 100, exit_price: 110 }, 1);
  eq("TC-EMF-0499", "charges follow the contract, not the strategy: Ember's Sensex trade pays what Sphinx's pays, its NIFTY trade what Velvet's pays", [row("EMC_V1", "SENSEX2710785000PE") === row("SNX_V1", "SENSEX2710785000PE"), row("EMC_V1", "NIFTY26D2926000CE") === row("VET_V1", "NIFTY26D2926000CE"), row("EMC_V1", "SENSEX2710785000PE") < row("EMC_V1", "NIFTY26D2926000CE")], [true, true, true]); }
// 10 speed: 10,000 rows
{ const rows = []; for (let i = 0; i < 2500; i++) rows.push(...condor(`G${i}`, 1 + (i % 24), [[60, T(24, 9, 16)], [101, T(24, 9, 16)], [4, T(24, 9, 16)], [2, T(24, 9, 16)]]));
  const ms = [], n = []; for (let i = 0; i < 5; i++) { const a = process.cpuUsage(), t = G.groupTrades(rows, { book: "LIVE", ...D(24) }); n.push(G.tradeStats(t).closed); ms.push(process.cpuUsage(a).user / 1000); }   // the processor's own time: a busy Mac must not fail this
  eq("TC-UITRD-0012", `10,000 legs become 2,500 trades in a moment (${Math.min(...ms).toFixed(0)} ms)`, [n[0], n[4], Math.min(...ms) < 1000], [2500, 2500, true]); }
// 13 breakdowns
{ const rows = [...condor("A", 21, [[60, T(22, 9, 16)], [101, T(22, 9, 16)], [4, T(22, 9, 16)], [2, T(22, 9, 16)]]), ...condor("B", 22, [[213, T(22, 11, 0), "SL"], [140, T(22, 14, 30), "MTC_COST"], [9, T(22, 14, 31), "HEDGE_FLAT"], [8, T(22, 14, 31), "HEDGE_FLAT"]]), ...condor("F", 24, [[60, T(25, 9, 16)], [101, T(25, 9, 16)], [4, T(25, 9, 16)], [2, T(25, 9, 16)]])];
  const d = (t) => ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"][new Date((t.closedTs + 19800) * 1000).getUTCDay()];
  const b = G.breakdownBy(G.groupTrades(rows, { book: "LIVE" }), d, ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]);
  eq("TC-UITRD-0013", "weekdays in order, whole trades", b.map((x) => [x.name, x.trades, x.hits, x.misses]), [["Tuesday", 2, 1, 1], ["Friday", 1, 1, 0]]); }
// 14 the Trades page works its charges out itself and can show SCALP V1 with more lots
{ const r = (id, sid, h, o = {}) => ({ paper_trade_id: id, strategy_name: sid, trade_mode: "PAPER", symbol: "NIFTY26D2926000CE", trade_direction: "LONG", qty: 65, lots: 1, lot_size: 65, entry_price: 100, exit_price: 110, pnl_value: 650, total_charges: 51.5,
    entry_time: T(24, h, 1), exit_time: T(24, h, 40), state: "CLOSED", exit_reason: "TP", ...o });
  const rows = [r("a", "SCALP_V1", 10), r("b", "ORB_V1", 11), r("c", "ORB_V1", 12, { pnl_value: null })];
  const t = G.groupTrades(rows, { book: "PAPER", times: (x) => (x.strategy_name === "SCALP_V1" ? 3 : 1), chargesOf: (x, n) => 40 * n }), by = (id) => t.find((x) => x.id.endsWith(id));
  eq("TC-UITRD-0014", "three times the lots: money, charges and quantity follow, the lots traded stay", [by("a").gross, by("a").charges, by("a").qty, by("a").lots, by("b").gross, by("b").charges], [1950, 120, 195, 1, 650, 40]);
  eq("TC-UITRD-0014", "charges the page works out are marked as worked out; the row's own are not", [by("b").est, G.groupTrades(rows, { book: "PAPER" }).find((x) => x.id.endsWith("b")).est], [true, false]);
  eq("TC-UITRD-0014", "a paper row without a P&L is never given one; Analytics works a missing one out, as before", [by("c").gross, by("c").unpriced, G.groupTrades([r("c", "ORB_V1", 12, { pnl_value: null, trade_mode: "LIVE" })], { book: "LIVE" })[0].gross], [0, 1, 650]); }
// ── UI_TRADES_20261225 ── (TD-359) the owner's rule, on both sides
{ const r = (id, mode) => ({ trade_id: id, strategy_id: "ORB_V1", trade_mode: mode, symbol: "NIFTY26D2926000CE", trade_direction: "LONG", qty: 65, entry_price: 100, exit_price: 110, pnl_value: 650, entry_time: T(24, 10, 0), exit_time: T(24, 11, 0), state: "CLOSED" });
  const ids = (book) => G.groupTrades([r("p", "PAPER"), r("l", "LIVE"), r("n", undefined)], { book }).map((t) => t.legs[0].id).sort().join();
  eq("TC-UITRD-0058", "the paper book never holds a live row, the live book never a paper row", [ids("PAPER"), ids("LIVE")], ["n,p", "l,n"]); }
// 15 what a standard user may read
{ const [t] = G.groupTrades([["26300CE", "SHORT"], ["25700PE", "SHORT"], ["26800CE", "LONG"], ["25200PE", "LONG"]].map(([k, d]) => live("TSG_V1", `NIFTY26D29${k}`, d, 60, 50, T(24, 9, 16), T(24, 15, 10), { exit_reason: "IV_SL" })), { book: "LIVE" });
  const text = (admin) => G.findText(t, "Tigris", admin);
  eq("TC-UITRD-0015", "the position is named by its legs alone, also in the search", [G.positionName(t, true), G.positionName(t, false), G.finds(text(true), "wings"), G.finds(text(false), "wings"), G.finds(text(false), "condor")], ["Strangle with wings", "Iron condor", true, false, true]);
  eq("TC-UITRD-0015", "no reason in the search: it must not answer what the page hides", ["iv", "sl", "stop"].map((w) => G.finds(text(false), w)), [false, false, false]);
  const codes = ["KILL", "BROKER_EXIT", "UNWIND", "SL", "IV_SL", "MTC_COST", "TP", "BANK", "ADJ_TRAIL", "FLIP", "NEXT_OPEN", "EXPIRED", "EOD", "TIME", "HEDGE_FLAT", "STALE", "SOMETHING_NEW", "", null];
  eq("TC-UITRD-0015", "of all reasons only four texts are left", [...new Set(codes.map((r) => G.endedWords(r, false)))], ["Closed by you", "Closed at the broker", "Entry not completed", "Closed"]); }

// ── UI_TRADES_20261225 ── (TD-359) 16 the curve, its largest fall, the months and calls against puts stay leg by leg, before charges: the arithmetic the
// Analytics page used until v12.0.120, copied here as the yardstick, on 400 random closed and open legs over five months
{ const old = (rows) => {
    const pnl = (r) => (r.trade_direction === "SHORT" ? r.entry_price - r.exit_price : r.exit_price - r.entry_price) * r.qty;
    const legs = rows.filter((r) => r.state === "CLOSED" && r.exit_price != null).sort((a, b) => a.exit_time - b.exit_time);
    let eq = 0, peak = 0, dd = 0, inDD = false, start = null, days = 0; const curve = [], months = {}, side = {};
    for (const r of legs) {
      const p = pnl(r), ts = r.exit_time; eq += p;
      if (eq > peak) { if (inDD && start) days = Math.max(days, Math.round((ts - start) / 86400)); peak = eq; inDD = false; start = null; } else { dd = Math.max(dd, peak - eq); if (!inDD) { inDD = true; start = ts; } }
      curve.push([ts, Math.round(eq * 100)]);
      const k = new Date((ts + 19800) * 1000).toISOString().slice(0, 7), s = /CE$/.test(r.symbol) ? "Calls" : "Puts";
      months[k] = (months[k] || 0) + p; side[s] = (side[s] || 0) + p;
    }
    return { curve, dd: Math.round(dd * 100), days, months: Object.entries(months).sort().map(([k, v]) => [k, Math.round(v * 100)]), side: ["Calls", "Puts"].map((k) => [k, Math.round(side[k] * 100)]) };
  };
  let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const rows = Array.from({ length: 400 }, (_, i) => {
    const inn = T(1, 9, 20) - Math.floor(rnd() * 150) * 86400 + Math.floor(rnd() * 300) * 60, out = i % 40 === 0 ? null : inn + 600 + Math.floor(rnd() * 5) * 43200, e = 60 + Math.round(rnd() * 200);
    return live(["ORB_V1", "BB_V1", "IC_V2", "VET_V1"][i % 4], `NIFTY26D29${25000 + (i % 30) * 50}${rnd() < 0.5 ? "CE" : "PE"}`, rnd() < 0.5 ? "SHORT" : "LONG", e, out ? Math.max(1, e + Math.round((rnd() - 0.5) * 90)) : null, inn, out, { group_id: i % 4 > 1 ? `g${Math.floor(i / 8)}` : null, pnl_value: null });
  });
  const t = G.groupTrades(rows, { book: "LIVE" }), c = G.moneyCurve(t), o = old(rows), mo = (ts) => new Date((ts + 19800) * 1000).toISOString().slice(0, 7);
  eq("TC-UITRD-0032", "the curve point by point", c.points.map((x) => [x.ts, Math.round(x.value * 100)]), o.curve);
  eq("TC-UITRD-0032", "the largest fall and the days below a high", [Math.round(c.fall * 100), c.days], [o.dd, o.days]);
  eq("TC-UITRD-0032", "the same money as the figures at the top", Math.round(c.value * 100), Math.round(G.figures(t, {}).gross * 100));
  eq("TC-UITRD-0033", "months: the money of the legs that closed in them", G.monthsOf(t, mo).map((m) => [m.month, Math.round(m.pnl * 100)]), o.months);
  eq("TC-UITRD-0033", "months: every whole trade once, in the month of its last leg", G.monthsOf(t, mo).reduce((a, m) => [a[0] + m.trades, a[1] + m.won], [0, 0]), [G.tradeStats(t).closed, G.tradeStats(t).won]);
  eq("TC-UITRD-0033", "calls and puts: the same money, every leg once", [G.bySide(t).map((x) => [x.name, Math.round((x.profit + x.loss) * 100)]), G.bySide(t).reduce((a, x) => a + x.trades, 0)], [o.side, o.curve.length]);
  eq("TC-UITRD-0032", "nothing closed yet: no points, no fall", [G.moneyCurve([]), G.monthsOf([], mo), G.bySide([])], [{ points: [], value: 0, fall: 0, days: 0 }, [], []]); }
eq("TC-UITRD-0034", "how long a trade was held", [[0, 40], [0, 17 * 60], [0, 3600], [0, 77 * 60], [0, 86400], [0, 3 * 86400 + 5 * 3600 + 600]].map(([a, b]) => G.heldFor(a, b)), ["0 min", "17 min", "1 h", "1 h 17 min", "1 day", "3 days 5 h"]);

// 17 several strategies side by side: money after charges, the fall too, each point of the line one day
{ const o = (id, sid, d, h, g, c = 50) => live(sid, "NIFTY26D2926000CE", "LONG", 100, 100 + g / 650, T(d, h, 0), T(d, h, 30), { trade_id: id, total_charges: c });
  const t = G.groupTrades([o("a", "ORB_V1", 22, 10, 1300), o("b", "ORB_V1", 22, 11, -650), o("c", "ORB_V1", 23, 10, 650), o("d", "EMC_V1", 23, 11, -1950), live("EMC_V1", "NIFTY26D2926000CE", "LONG", 100, null, T(23, 12, 0), null)], { book: "LIVE" });
  const s = G.sideBySide(t, ["EMC_V1", "ORB_V1", "BRK_V1"], (ts) => new Date((ts + 19800) * 1000).toISOString().slice(0, 10)), pick = (r) => [r.sid, r.open, r.closed, r.won, r.lost, Math.round(r.gross), r.charges, Math.round(r.net), Math.round(r.fall)];
  eq("TC-UITRD-0035", "best first, also one without a trade in these dates", s.rows.map(pick), [["ORB_V1", 0, 3, 2, 1, 1300, 150, 1150, 700], ["BRK_V1", 0, 0, 0, 0, 0, 0, 0, 0], ["EMC_V1", 1, 1, 0, 1, -1950, 50, -2000, 2000]]);
  eq("TC-UITRD-0035", "together: the fall of the whole book, not the sum of the falls", pick(s.total), ["", 1, 4, 2, 2, -650, 200, -850, 2100]);   // 1,250 on the first day down to -850; one by one they fell 700 and 2,000
  eq("TC-UITRD-0035", "the line: after charges, by the day the legs closed", s.days.map((d) => [d.day, Math.round(d.value)]), [["2026-12-22", 550], ["2026-12-23", -850]]); }
eq("TC-UITRD-0014", "a trade says how many times its lots it is shown with", G.groupTrades([live("SCALP_V1", "NIFTY26D2926000CE", "LONG", 100, 110, T(24, 10, 0), T(24, 11, 0))], { book: "PAPER", times: () => 3 }).map((x) => [x.lots, x.times, x.qty]), [[10, 3, 1950]]);

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
