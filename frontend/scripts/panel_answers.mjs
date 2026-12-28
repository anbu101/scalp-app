// frontend/scripts/panel_answers.mjs — ── UI_ONE_LOOK_20261225 ── (TD-360, finding 29) made-up answers of the strategies' state routes, in the shape
// the routes really send. Shared by the tests of the one panel (test_panel_models.mjs, test_panel_view.mjs, test_panel_close.mjs, uitest/test_ui_panel.py).
// The copy for a standard licence is made by the app's own backend/app/api/standard_view.py.
import { spawnSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const FRONT = join(dirname(fileURLToPath(import.meta.url)), "..");
export const clone = (o) => JSON.parse(JSON.stringify(o));

/* ── the answers ── Tuesday 17 November 2026, 13:05 in India */
export const ts = (d, h, m, s = 0) => Date.UTC(2026, 10, d, h, m, s) / 1000 - 19800, NOW = ts(17, 13, 5) * 1000;
export const icLeg = (leg_id, action, opt_type, symbol, entry_price, ltp, o = {}) => {
  const qty = o.qty ?? 195, sign = action === "SELL" ? -1 : 1, state = o.state || "OPEN", at = (px) => Math.round((px - entry_price) * qty * sign * 100) / 100;
  return { leg_id, action, opt_type, symbol, qty, entry_price, sl: null, tp: null, trail: null, state, exit_price: null, exit_reason: null, mtc_repinned: false, wing_fallback: false, carried: false, is_adjust: false, adjust_of: null,
    entry_date: "2026-11-17", expiry: "2026-11-24", phantom: false, gtt_ids: ["41230011"], pnl: state === "CLOSED" ? at(o.exit_price) : null, ltp: state === "OPEN" ? ltp : null, ltp_age_s: state === "OPEN" ? 3 : null, open_pnl: state === "OPEN" && ltp !== null ? at(ltp) : null, ...o };
};
export const icState = (legs, o = {}, group = {}) => {
  const real = legs.filter((l) => !l.phantom), open = real.filter((l) => l.state === "OPEN"), priced = open.filter((l) => l.open_pnl !== null), sum = (a, k) => a.reduce((s, l) => s + (l[k] || 0), 0);
  const booked = sum(real.filter((l) => l.state === "CLOSED"), "pnl"), all = priced.length === open.length;
  return { mode: "LIVE", engine_up: true, group: legs.length ? { realized_pnl: booked, unrealized_pnl: all ? sum(priced, "open_pnl") : null, mtm: all ? booked + sum(priced, "open_pnl") : null, open_legs_priced: priced.length, open_legs_total: open.length, state: "OPEN", paper: false,
    mtc_fired: false, double_sl_minute: false, adjust_only: false, carry_committed: false, pending: {}, legs, ...group } : null, entry_time: "09:18", exit_time: "15:28", exit_mode: "NEXT_OPEN", next_open_time: "09:16", expiry_exit_time: "15:28", latched_today: legs.length > 0, ...o };
};
export const CONDOR = [icLeg("L1", "SELL", "CE", "NIFTY26N2425450CE", 96, 78.35, { sl: 136.3 }), icLeg("L2", "SELL", "PE", "NIFTY26N2424800PE", 88, 91.2, { sl: 124.95 }), icLeg("L3", "BUY", "CE", "NIFTY26N2426300CE", 9.5, 6.05), icLeg("L4", "BUY", "PE", "NIFTY26N2423900PE", 11, 17.25)];
export const REPAIR = icLeg("L2A", "BUY", "PE", "NIFTY26N2424950PE", 96.9, null, { sl: 67.83, state: "CLOSED", exit_price: 174.5, exit_reason: "ADJ_TRAIL", is_adjust: true, adjust_of: "L2" });
export const tsgLeg = (leg_id, action, opt_type, strike, entry_price, last_mark, entry_iv, o = {}) => {
  const state = o.state || "OPEN", px = state === "CLOSED" ? o.exit_price : last_mark;
  return { leg_id, action, opt_type, symbol: `NIFTY26N24${strike}${opt_type}`, strike, expiry: "2026-11-24", qty: 650, state, entry_price, entry_iv, iv_threshold: action === "SELL" ? entry_iv + 0.04 : null, exit_price: null, exit_reason: null, exit_ts: null, last_mark, last_iv: entry_iv + 0.01, pnl: px === null ? null : (action === "SELL" ? entry_price - px : px - entry_price) * 650, ...o };
};
export const STRANGLE = [tsgLeg("L1", "SELL", "CE", 25700, 60, 53.4, 0.132), tsgLeg("L2", "SELL", "PE", 24600, 62, 61.8, 0.141), tsgLeg("L3", "BUY", "CE", 26800, 4, 3.1, 0.16), tsgLeg("L4", "BUY", "PE", 23500, 4.2, 4.4, 0.2)];
export const tsgState = (legs, o = {}, day = {}) => {
  const sum = (a) => a.reduce((s, l) => s + (l.pnl || 0), 0), booked = sum(legs.filter((l) => l.state === "CLOSED"));
  legs = [...legs].sort((a, b) => (a.leg_id < b.leg_id ? -1 : 1));                     // as the route sends them
  return { mode: "PAPER", engine_up: true, entry_time: "09:16", exit_time: "15:26", lots: 10, expiry_lots: 5, mtm_sl: 35000, mtm_sl_per_lot: 3500, mtm_target: 0, iv_sl_delta_pts: 4, iv_sl_pct: 0, latched_today: true,
    day: { state: "OPEN", paper: true, mtm_sl_effective: 35000, mtm_target_effective: 0, expiry: "2026-11-24", day_mtm: sum(legs), realized: booked, peak_mtm: 6065, iv_armed_used: false, skip_reason: null, legs, ...day }, ...o };
};
export const tsg2 = (legs, o = {}, day = {}) => ({ ...tsgState(legs, o, day), exit_time: "15:29", bank: { per_lot: 3500, cutoff: "14:30", banks: 0 }, adj: { ce_max: 150, pe_max: 150, after_iv: true, after_sl: true, sl_from: "", sl_expiry_only: true, trail_arm_pct: 75, trail_giveback_pct: 25, pending: [], post_sl: false },
  wing_max_away: 1200, noon: { on: true, time: "12:00", move_pct: 0.25, cap: 120, stop_pct: 40, be_pct: 50, check: "13:30", min_per_lot: 2000, status: "", spot_ref: 25480.2 }, is_expiry: false, ...o });
export const TMA2 = { status: { open_legs: 2, diag: {}, disabled: false, signal_engine: { frozen: false, freeze_reason: null, candles: 812, signals_emitted: 3 }, pending: null, kicker: null, kicker_pending: null,
    group: { group_id: "TMA-T1", mode: "LIVE", trade_mode: "POSITIONAL", trend_side: "BEARISH", expiry: "2026-11-24", sell: { symbol: "NIFTY26N2425050CE", qty: 130, entry: 191.4, sl: 287.1, tp: 38.3, gtt_id: "41230019" }, hedge: { symbol: "NIFTY26N2426100CE", qty: 130, entry: 12.6, fallback: false }, last_close: 142.1, last_ts: ts(17, 13, 4) } },
  trades: [[1, "OPEN", "TMA-T1", "SELL", "NIFTY26N2425050CE", 191.4, null, ts(16, 10, 30), null, null, null], [2, "OPEN", "TMA-T1", "BUY", "NIFTY26N2426100CE", 12.6, null, ts(16, 10, 30), null, null, null], [3, "CLOSED", "TMA-T2", "SELL", "NIFTY26N2424700PE", 80, 70, ts(17, 9, 25), ts(17, 10, 5), "XOVER", 1238], [4, "CLOSED", "TMA-T2", "BUY", "NIFTY26N2424000PE", 9, 8, ts(17, 9, 25), ts(17, 10, 5), "XOVER", -192],
    [5, "CLOSED", "TMA-T0", "SELL", "NIFTY26N1725100PE", 168.3, 252.4, ts(12, 10, 5), ts(12, 14, 40), "SL", -10995]].map(([id, status, group_id, direction, tradingsymbol, entry_price, exit_price, entry_ts, exit_ts, exit_reason, net_pnl]) =>
    ({ id, mode: "LIVE", status, group_id, direction, tradingsymbol, instrument_type: tradingsymbol.slice(-2), strike: Number(tradingsymbol.slice(-7, -2)), expiry: "2026-11-24", qty: 130, entry_ts, entry_price, exit_ts, exit_price, exit_reason, pnl: net_pnl === null ? null : net_pnl + 62, charges: net_pnl === null ? null : 62, net_pnl, sl: 287.1, tp: 38.3, trend_side: "BEARISH", condition: "E1", sell_gtt_id: "41230019" })) };
export const VET = { ok: true, strategy: "VET_V1", running: true, mode: "PAPER", leg_action: "SELL", positional: true, hedged: true, frozen: false, freeze_reason: null, position_source: "MANAGER", cfg: { lots: 3, lot_size: 65, entry_cutoff: "14:30", exit_time: "15:15", max_trades_per_day: 2, hedge_enabled: true, hedge_max_premium: 4, premium_min: 30, sl_pct: 40, tp_pct: 80 },
  engine: { warmup_sessions: 30, warmup_required: 20, warmup_ok: true, bars_today: 230, last_bar_ts: ts(17, 12, 55) }, signal: { bar_ts: ts(17, 12, 55), condition: 1, in_range: false, dir_trend: 1, spot: 25490 }, spot: { ltp: 25492.7, src: "1M_CLOSE" }, day: { entries: 1, closed_today: 1 }, closed: [], today_net: -2276, server_ts: ts(17, 13, 5), error: null,
  position: { symbol: "NIFTY26N2424700PE", direction: "SHORT", side: "PE", strike: 24700, expiry: "2026-11-24", entry: 71.2, entry_ts: ts(16, 13, 0), qty: 195, lots: 3, lot_size: 65, mark: 60, mark_src: "LTP", sl: 99.7, tp: 14.25, group_id: "VET-1", mode: "PAPER", carried: true, signal_bar_ts: ts(16, 12, 55), condition: 1,
    wing: { symbol: "NIFTY26N2424300PE", direction: "LONG", side: "PE", strike: 24300, expiry: "2026-11-24", entry: 3.9, entry_ts: ts(16, 13, 0), qty: 195, lots: 3, lot_size: 65, mark: 3.4, mark_src: "QUOTE_1M", sl: null, tp: null } } };
export const row = (paper_trade_id, symbol, qty, entry_price, exit_price, exit_reason, a, b, o = {}) => ({ paper_trade_id, group_id: `G${paper_trade_id}`, symbol, side: symbol.slice(-2), qty, entry_price, exit_price, exit_reason, entry_time: a, exit_time: b, trade_mode: "PAPER", state: exit_price === null ? "OPEN" : "CLOSED", sl_price: 0, tp_price: 0, ...o });
export const ORB = { ok: true, running: true, mode: "PAPER", phase: "IN_POSITION", heartbeat_ts: ts(17, 13, 4, 57), frozen: false, refused: null, spot: { ltp: 25492.7, ts: ts(17, 13, 5) }, last_bar: { ts: ts(17, 13, 4), close: 25490, bars: 229 }, levels: { high: 25461.2, low: 25388.6, range: 72.6 },
  cfg: { target_value: 50, sl_pct: 0.04, eod_square_off: "13:30", entry_block_time: "12:00", lots: 1, max_trades_per_day: 2, max_trades_per_side: 1, premium_min: 100, premium_max: 200 }, day: { day_trades: 2, side_trades: { CE: 1, PE: 1 }, signals: 2, dropped_open: 0, dropped_budget: 1, dropped_block: 0, exits: { TP: 1 }, pending_side: null },
  position: { symbol: "NIFTY26N2425400CE", side: "CE", qty: 65, lots: 1, mode: "PAPER", entry: 142, entry_ts: ts(17, 11, 31), mark: 168.4, tp: 213, sl_spot: 25439, row_id: 2 }, trades: [row(1, "NIFTY26N2425300PE", 65, 120, 144, "TP", ts(17, 9, 47), ts(17, 10, 22)), row(2, "NIFTY26N2425400CE", 65, 142, null, null, ts(17, 11, 31), null)] };
export const EMC = { ok: true, running: true, mode: "LIVE", phase: "IN_POSITION", heartbeat_ts: ts(17, 13, 4, 58), frozen: false, refused: null, spot: { close: 25492.7, ts: ts(17, 13, 0) }, ema: { fast: 25488.4, slow: 25492.6 }, dte: 7, dte_tag: "far", last_cross: { at: "11:20", dir: "DOWN" }, gap_cross: null, expiry_rules: false,
  setup: null, position: { symbol: "NIFTY26N2425500PE", side: "PE", qty: 130, lots: 2, mode: "LIVE", entry: 118, entry_ts: ts(17, 11, 21), mark: 133, sl: 87, tp: 218, row_id: 4 }, cfg: { ema_fast: 7, ema_slow: 20, spot_tf: 5, opt_tf: 5, tp_pts: 100, sl_pts: 31, entry_cutoff: "14:00", eod_square_off: "15:15", max_losses_per_day: 2, arm_hyst_pct: 0.02, arm_skip_from: "09:15", arm_skip_to: "09:30", sel_prem_min: 150, sel_prem_max: 200, rearm_after_tp: true, expiry_entry_cutoff: "13:00", expiry_sl_pts: 20, lots: 2 },
  day: { entries: 2, losses: 1, exits: { SL: 1 }, halted: false }, trades: [row(3, "NIFTY26N2425450CE", 130, 100, 90, "SL", ts(17, 10, 1), ts(17, 10, 30), { net_pnl: -1396, pnl_value: -1300 })] };
export const BRK = { ok: true, running: true, status: "RUNNING", frozen: false, position: { symbol: "NIFTY26N2425350CE", side: "CE", tag: "S1", entry: 181, sl: 150, tp: 243, qty: 65, mode: "LIVE", gtt_id: null }, sessions: [{ tag: "S1", ce_sym: "NIFTY26N2425350CE", pe_sym: "NIFTY26N2425550PE", sel_prints: { CE: 176.2, PE: 171.6 }, entered: true, done: false }], day_results: {}, trades: [row(5, "NIFTY26N2425350CE", 65, 181, null, null, ts(17, 9, 52), null, { trade_mode: "LIVE" })] };
export const S1 = { config: { trade_execution_mode: "PAPER", option_premium: { min: 100, max: 200 }, risk_reward_ratio: 0, quantity: { lots: 1 } }, side: "BOTH", selection: { CE: [{ tradingsymbol: "NIFTY26N2425450CE" }, { tradingsymbol: "NIFTY26N2425500CE" }], PE: [{ tradingsymbol: "NIFTY26N2424800PE" }] },
  slots: { "SCALP_V1:NIFTY26N2425450CE": { state: "BUY_FILLED", symbol: "NIFTY26N2425450CE", buy_price: 100, sl_price: 130, tp_price: 0, qty: 65, tp_hit: false }, "SCALP_V1:PE_1": { state: "ARMED", symbol: "NIFTY26N2424800PE", buy_price: null, sl_price: null, tp_price: null, qty: 65 } } };
export const S3 = { config: { trade_execution_mode: "LIVE", option_premium: { min: 100, max: 200 }, max_sl_points: 20, risk_reward_ratio: 2, quantity: { lots: 1 } }, state: { mode: "LIVE", selection: { CE: [{ symbol: "NIFTY26N2425450CE" }], PE: [{ symbol: "NIFTY26N2424800PE" }] },
  open_trade: { v3_trade_id: "V3-1", paper: false, state: "OPEN", signal: { symbol: "NIFTY26N2424800PE", side: "PE", entry: 90, sl: 100, tp: 70 }, hedge: { symbol: "NIFTY26N2425450CE", side: "CE", entry: 80, sl: 64, qty: 65, gtt_id: null } } } };
export const S5 = { config: { trade_execution_mode: "PAPER", sl_points: 10, tp_points: 25, quantity: { lots: 1 } }, state: { mode: "PAPER", day_blocked: false, selection: { CE: [{ symbol: "NIFTY26N2425450CE" }], PE: [] }, open_trade: { v5_trade_id: "V5-1", paper: true, symbol: "NIFTY26N2425450CE", side: "CE", entry: 75, sl: 65, tp: 100, qty: 65, gtt_id: null, entry_candle_ts: ts(17, 12, 57), state: "OPEN" } } };
// ── BB3_PAPER_20261226 ── Beacon: a call bought at 11:43 on PAPER, a call stopped out this morning; the shape /api/bb_v3/state sends
export const BB3 = { ok: true, running: true, strategy: "BB_V3", mode: "PAPER", phase: "IN_POSITION", ready: true, heartbeat_ts: ts(17, 13, 4, 58), refused: null,
  spot: { close: 58412.35, ts: ts(17, 13, 5) }, expiry: "2026-11-24", next_session: { date: "2026-11-18", break_days: 1 }, levels: { r1: 58290.4, s1: 57810.15, atr: 612.5, gap: -0.12 },
  signals: [{ leg: "call", at: "10:20", exit: "10:48", watched: true }, { leg: "call", at: "11:42", exit: null, watched: false }], seen: [{ at: "10:20", text: "call 10:20: signal in the watch-only window - watched, not traded" }],
  picks: [{ at: "11:42", leg: "call", strike: 57900, asked: 2 }],
  position: { symbol: "BANKNIFTY26NOV57900CE", side: "CE", mode: "PAPER", entry: 742.5, qty: 300, lots: 10, sl: 631.13, entry_ts: ts(17, 11, 43, 3), mark: 801.2, row_id: "r-bb3-2", leg: "call", carried: false },
  cfg: { candle_min: 2, bb_len: 20, rsi_len: 14, max_signals: 10, call_on: true, call_bb_k: 1.5, call_rsi: 70, call_st_len: 7, call_st_mult: 2, call_from: "09:15", call_until: "15:10", call_cap: 800, call_stop_pct: 15, call_max_losing: 2,
    put_max_losing: 0, put_on: true, put_bb_k: 2, put_rsi: 25, put_st_len: 10, put_st_mult: 2, put_from: "09:15", put_until: "12:30", put_cap: 800, put_stop_pct: 10, put_gap_filter: true, put_gap_max: 0,
    put_slow_arm_pct: 20, put_slow_min: 10, put_slow_st_len: 10, put_slow_st_mult: 3, guard_on: true, guard_from: "10:00", guard_until: "11:15", weekend_on: true, weekend_up: 0.4, weekend_quiet: 0.2,
    weekend_cap: 500, weekend_gap_days: 2, weekend_buy: "15:21", weekend_sell: "09:20", itm_steps: 10, min_volume: 300, eod_square_off: "15:20", lots: 10 },
  day: { entries: 2, exits: { SL: 1 }, refused: null, diag: {}, losing: { call: 1, put: 0, weekend: 0 }, armed: false },
  trades: [row("r-bb3-2", "BANKNIFTY26NOV57900CE", 300, 742.5, null, null, ts(17, 11, 43, 3), null, { trade_class: "call", sl_price: 631.13 }),
    row("r-bb3-1", "BANKNIFTY26NOV58100CE", 300, 690, 586.5, "SL", ts(17, 9, 31, 3), ts(17, 9, 52, 9), { trade_class: "call", sl_price: 586.5, net_pnl: -31262, pnl_value: -31050 })] };
// ── SNX_V1_20261228 ── Sphinx: a range break's call bought at 11:43 on PAPER, a morning breakout stopped out before; the shape /api/snx/state sends
export const SNX = { ok: true, running: true, strategy: "SNX_V1", mode: "PAPER", phase: "IN_POSITION", ready: true, heartbeat_ts: ts(17, 13, 4, 58), refused: null,
  spot: { close: 84912.35, ts: ts(17, 13, 5) }, expiry: "2026-11-19", next_session: { date: "2026-11-18", break_days: 1 }, levels: { r1: 84790.4, s1: 83980.15, atr: 702.5, gap: null },
  signals: [{ leg: "morning", side: "CE", at: "09:31", exit: null, watched: false, taken: true }, { leg: "break", side: "CE", at: "11:42", exit: null, watched: false, taken: true }],
  seen: [{ at: "10:07", text: "Range break up: the gauge is at +0.62, the options do not agree" }, { at: "11:42", text: "Range break, call: signal" }], picks: [{ at: "11:42", leg: "break", strike: 84300, asked: 1 }],
  position: { symbol: "SENSEX26N1984300CE", side: "CE", mode: "PAPER", entry: 712.4, qty: 200, lots: 10, sl: 534.3, tp: null, entry_ts: ts(17, 11, 43, 3), mark: 768.9, row_id: "r-snx-2", leg: "break", carried: false },
  gauge: { value: 1.48, at: "13:04", need: 1.25, minutes: 230, missed: 2, history: { S: 20, N: 20, B: 19 }, note: null }, evening: { moves: null, mean: null, now: null, usual: null, said: null, why: null }, switches: { evening: true, morning: true, break: true },
  cfg: { evening_on: true, morning_on: true, break_on: true, lots: 10, lot_size: 0, itm_steps: 10, min_units: 200, max_losing: 2, evening_read: "15:14", evening_move: 0.25, evening_price_check: true, evening_cap_pct: 0.5, evening_sell: "09:16",
    morning_until: "13:30", morning_near: 0.45, morning_quiet: 30, bb_len: 20, bb_mult: 2, rsi_len: 14, rsi_high: 70, rsi_low: 30, morning_stop_pct: 12, morning_target_pct: 75, morning_out: "15:01", morning_cap_pct: 0.875,
    break_from: "09:35", break_lookback: 40, break_gauge: 1.25, break_until: "13:30", break_stop_pct: 25, break_out: "15:11", break_cap_pct: 0.875 },
  day: { entries: 2, exits: { SL: 1 }, refused: null, diag: {}, losing: { evening: 0, morning: 1, break: 0 } },
  trades: [row("r-snx-2", "SENSEX26N1984300CE", 200, 712.4, null, null, ts(17, 11, 43, 3), null, { trade_class: "break", sl_price: 534.3 }),
    row("r-snx-1", "SENSEX26N1984100CE", 200, 700, 616, "SL", ts(17, 9, 32, 3), ts(17, 9, 52, 9), { trade_class: "morning", sl_price: 616, net_pnl: -17094, pnl_value: -16800 })] };
export const HA = { config: { trade_execution_mode: "LIVE", option_premium: { min: 100, max: 200 }, risk_reward_ratio: 1.5, quantity: { lots: 1 }, session: { primary: { start: "09:20", end: "15:10" } } }, selection: { CE: [{ tradingsymbol: "NIFTY26N2425450CE" }], PE: [{ tradingsymbol: "NIFTY26N2424800PE" }] },
  live: { open: [{ trade_id: 9, strategy_id: "HA_V1", slot: "PE", symbol: "NIFTY26N2424800PE", entry_price: 80, qty: 65, sl_price: 70, tp_price: 100, state: "OPEN", sl_order_id: null, guarded: false, entry_time: ts(17, 12, 40) }], closed_today: [{ symbol: "NIFTY26N2425450CE", entry_price: 90, exit_price: 84, qty: 65, exit_reason: "SL", exit_time: ts(17, 11, 0), trade_direction: "LONG", pnl_value: -390 }] },
  paper: { open: [{ strategy_name: "SCALP_V1", symbol: "NIFTY26N2425450CE", qty: 65, entry_price: 90 }], closed: [{ strategy_name: "HA_V1", symbol: "NIFTY26N2425450CE", pnl_value: 650, exit_time: ts(16, 11, 0) }] }, candles: { CE: { is_green: true, ha_close: 101.2, ema20_low: 97.4, signal_action: "WAIT", signal_reason: "NO_RED" }, PE: null } };
export const LTP = { NIFTY50: 25492.7, NIFTY26N2425450CE: 78.35, NIFTY26N2424800PE: 91.2, NIFTY26N2426300CE: 6.05, NIFTY26N2423900PE: 17.25, NIFTY26N2425050CE: 142.1, NIFTY26N2426100CE: 11.3, NIFTY26N2424700PE: 52.4, NIFTY26N2425400CE: 168.4, NIFTY26N2425500PE: 133, NIFTY26N2425350CE: 201 };
export const ROWS = [{ id: "IC_V2", book: "LIVE", state: "OPEN", closed_trades: 0, first_entry_ts: ts(17, 9, 19), last_event: { ts: ts(17, 9, 19), kind: "entry" }, peak: 5210, realised: 0 }, { id: "TMA_V2", book: "LIVE", state: "OPEN", closed_trades: 1, first_entry_ts: ts(16, 10, 30), last_event: { ts: ts(17, 10, 5), kind: "exit" }, peak: 8640 }];
export const ALL = { IC_V2: icState(CONDOR), TSG_V1: tsgState(STRANGLE), TSG_V2: tsg2(STRANGLE), TMA_V2: TMA2, VET_V1: VET, ORB_V1: ORB, EMC_V1: EMC, BRK_V1: BRK, SCALP_V1: S1, SCALP_V3: S3, SCALP_V5: S5, HA_V1: HA };

/* what the routes give a standard licence: the app's own copy, but for the settings (config_routes.py: lots and mode) and the paper trades (sent whole) */
export function plain(o) {
  const code = "import importlib.util, json, sys\ns = importlib.util.spec_from_file_location('sv', sys.argv[1]); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\nprint(json.dumps(m.plain(json.load(sys.stdin))))";
  const run = spawnSync("python3", ["-c", code, join(FRONT, "../backend/app/api/standard_view.py")], { input: JSON.stringify(o), encoding: "utf8" });
  if (run.status !== 0) throw new Error(run.stderr);
  return JSON.parse(run.stdout);
}
export const setting = (c) => ({ trade_execution_mode: c.trade_execution_mode, quantity: c.quantity });
export const std = (id, a) => (id === "SCALP_V1" ? { config: setting(a.config), side: a.side, selection: plain(a.selection), slots: Object.fromEntries(Object.entries(a.slots).map(([k, v]) => [k, plain(v)])) } : id === "HA_V1" ? { config: setting(a.config), selection: plain(a.selection), live: plain(a.live), paper: a.paper, candles: {} }
  : a.config ? { config: setting(a.config), state: plain(a.state) } : a.trades && a.status && !("running" in a) ? { trades: plain({ trades: a.trades }).trades, status: plain(a.status) } : plain(a));
