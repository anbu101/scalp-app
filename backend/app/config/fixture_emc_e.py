# backend/app/config/fixture_emc_e.py
#
# ── EMBER_F_20270101 ── (TD-438) Ember's settings as they stood before its new rules (Edition E, the default of 12 Dec 2026 to 1 Jan 2027),
# for the tests that repeat an old run or read an old settings file. Tests only.
EDITION_E = {
    "trade_execution_mode": "PAPER", "underlying": "NIFTY", "lots": 1, "lot_size": 0, "dte_lot_mult": {}, "skip_expiry_day": False,
    "spot_tf": 5, "opt_tf": 5, "ema_fast": 7, "ema_slow": 20, "warmup_sessions": 5, "opt_warmup_sessions": 3, "opt_min_bars": 0,
    "opt_check": "intrabar", "direction": "BOTH", "first_candle_cross": True, "sel_prem_min": 150, "sel_prem_max": 200, "sel_pick": "highest",
    "fill_mode": "next_open", "sl_pts": 31, "tp_pts": 100, "trail_on": False, "trail_trigger_pts": 20, "trail_gap_pts": 15, "xover_exit": True,
    "arm_skip_from": "09:30", "arm_skip_to": "11:00", "entry_cutoff": "14:00", "eod_square_off": "15:15", "max_trades_per_day": 0,
    "max_losses_per_day": 4, "arm_hyst_pct": 0.0075, "rearm_after_tp": True, "blackout_no_entry": True, "expiry_sl_pts": 18,
    "expiry_entry_cutoff": "13:15"}
