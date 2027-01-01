#!/usr/bin/env python3
"""── UI_ONE_LOOK_20261225 ── (TD-360, finding 22) TC-UISET-0067, 0068, 0070: what the admin's Settings forms can write, and how they say it.

FIELDS is every control of every form on the page as it was before the forms were put in order: its config path, its kind, its
limits (min/max/step) and its choices, read through scripts/gen_support_schema.py. Putting a field somewhere else or giving it other
words must not change one of them; a new field, or a new limit, is a line here.   Run: python3 scripts/run_suites.py scripts/test_settings_fields.py
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gen_support_schema as G   # noqa: E402

G.MODE_ONLY = set()   # here all 19 forms count
FIELDS = {
    "SCALP_V1": """
        atm_skew_filter.enabled bool
        atm_skew_filter.invert select true|false
        atm_skew_filter.min_diff_pts number 0//0.5
        ema_gate.enabled bool
        ema_gate.min_slope_pts number 0//0.1
        ema_gate.period number 10/300/
        ema_gate.slope_lookback number 1//
        max_loss number 0//
        max_profit number 0//
        max_sl_points number 0//
        min_sl_points number 0//
        option_premium.max number 0//
        option_premium.min number 0//
        quantity.lots number 1//
        risk_max_sl_points number 0//
        risk_reward_ratio number 0//0.1
        session.primary.end time
        session.primary.start time
        session.secondary.enabled bool
        session.secondary.end time
        session.secondary.start time
        tp_multiplier number 0.5//0.1
        trade_execution_mode mode
        vwap_filter.enabled bool
        vwap_filter.min_below_pts number //0.5""",
    "BB_V1": """
        auto_square_off_time time
        lots number 1/20/
        lots_leg1 number 1//
        lots_leg2 number
        max_loss number 0//
        max_premium number 1//
        max_profit number 0//
        max_trades_per_side number 1/10/
        multiple_targets bool
        session_end time
        session_start time
        sl_pct number 0/100/0.1
        st_exit_gap number 0/100/1
        tp1_pct number 1/500/0.1
        tp2_pct number 1/1000/0.1
        tp_pct number 0/500/0.1
        trade_execution_mode mode
        trailing_sl bool""",
    "BB_V2": """
        auto_square_off_time time
        ce_lots number 1//
        max_loss number 0//
        max_premium number 1//
        max_profit number 0//
        max_trades_per_side number 1/10/
        pe_lots number 1//
        session_end time
        session_start time
        sl_pct number 0/100/0.1
        tp_pct number 0/100/0.1
        trade_execution_mode mode""",
    "HA_V1": """
        entry_conditions multi COND1|COND2|COND3
        max_loss number 0//
        max_profit number 0//
        max_trades_per_side number 1/20/
        min_sl_points number 0//0.5
        option_premium.max number 0//
        option_premium.min number 0//
        quantity.lots number 1//
        risk_reward_ratio number 0.1//0.1
        session.primary.end time
        session.primary.start time
        session.secondary.enabled bool
        session.secondary.end time
        session.secondary.start time
        target_override.enabled bool
        target_override.points number 0//0.5
        trade_execution_mode mode
        trade_side_mode seg CE|BOTH|PE""",
    "TMA_V1": """
        c1.buy.lots number 1//
        c1.buy.premium_max number 0//0.5
        c1.max_trades_per_day number 0//
        c1.sell.lots number 1//
        c1.sell.premium_max number 0//0.5
        c1.sell.sl_pct number 0//
        c1.sell.sl_unit unit PCT|PTS|ABS
        c1.sell.tp_pct number 0//
        c1.sell.tp_unit unit PCT|PTS|ABS
        cut_neg_mtm_eod select false|true
        exit_time text
        margin_guard bool
        quantity.lot_size number 1//
        session_end time
        session_start time
        trade_execution_mode mode
        trade_mode select INTRADAY|POSITIONAL
        wing_mode select real_fallback|skip""",
    "BRK_V1": """
        dte_lot_mult json
        quantity.lots number 1/100/
        s2_enabled bool
        s2_only_if_flat bool
        s2_only_if_loss bool
        trade_execution_mode mode""",
    "ORB_V1": """
        dte_lot_mult json
        lots number 1//
        target_value select
        trade_execution_mode mode""",
    "EMC_V1": """
        dte_lot_mult json
        lot_size_n number 0//
        lot_size_s number 0//
        lots number 1//
        morning_on select false|true
        pause_on select false|true
        sensex_expiry_on select false|true
        trade_execution_mode mode
        trap_on select false|true
        trend_on select false|true
        turn_on select false|true""",   # ── EMBER_F_20270101 ── two lot sizes, Sensex's expiry day and the five ways in
    "BB_V3": """
        lots number 1//
        trade_execution_mode mode""",   # ── BB3_PAPER_20261226 ──
    "SNX_V1": """
        break_on select false|true
        evening_on select false|true
        lots number 1//
        morning_on select false|true
        trade_execution_mode mode
        weekend_on select false|true""",   # ── SNX_V1_20261228 ── ── SNX_WEEKEND_20261229 ── weekend_on
    "VET_V1": """
        atm_offset number
        atm_offset_by_dte json
        dte_lot_mult json
        entry_cutoff text
        eod_square select true|false
        exit_time text
        flip_guard_enabled select false|true
        flip_guard_end text
        flip_guard_start text
        hedge_max_premium number 0//0.5
        leg_action select BUY|SELL
        margin_guard bool
        max_trades_per_day number 0//
        premium_min number 0//
        quantity.lots number 1//
        sl_pct number 0//
        tp_pct number 0//
        trade_execution_mode mode
        trend_len number 10//""",
    "TMA_V2": """
        cut_neg_mtm_eod select false|true
        exit_time text
        expiry_gap.enabled select false|true
        expiry_gap.gap_pct number 0/3/0.05
        margin_guard bool
        max_extension_pct number 0//0.05
        quantity.lot_size number 1//
        s1.hedge.lots number 1//
        s1.hedge.premium_max number 0//0.5
        s1.main.lots number 1//
        s1.main.premium_max number 0//0.5
        s1.main.sl_pct number 0//
        s1.main.sl_unit unit PCT|PTS|ABS
        s1.main.tp_pct number 0//
        s1.main.tp_unit unit PCT|PTS|ABS
        s1.max_trades_per_day number 0//
        session_end time
        session_start time
        trade_execution_mode mode
        trade_mode select INTRADAY|POSITIONAL
        trend_rules.enabled select false|true
        trend_rules.expiry_strike_step number 0/3/1
        trend_rules.weak_open_pct number 0//0.05
        trend_rules.xover_hold_pct number 0//1
        weekend_kicker.enabled select false|true
        weekend_kicker.premium_max number 1//5
        wing_mode select real_fallback|skip""",
    "SCALP_V3": """
        hedge_sl_points number 1//
        max_loss number 0//
        max_profit number 0//
        max_sl_points number 0//
        min_sl_points number 0//
        option_premium.max number 0//
        option_premium.min number 0//
        quantity.lots number 1//
        risk_max_sl_points number 0//
        risk_reward_ratio number 0//0.1
        session.primary.end time
        session.primary.start time
        session.secondary.enabled bool
        session.secondary.end time
        session.secondary.start time
        trade_execution_mode mode
        trade_side_mode seg CE|BOTH|PE""",
    "TSG_V1": """
        entry_time text
        exit_time text
        expiry_lots number
        iv_sl_delta_pts number
        iv_sl_pct number
        legs.{i}.premium_max number
        lots number
        margin_guard bool
        min_entry_iv number //0.01
        mtm_sl_hard_mult number 0//0.01
        mtm_sl_per_lot number 0//100
        mtm_target number
        trade_execution_mode mode""",
    "TSG_V2": """
        adj_after_iv_sl bool
        adj_after_mtm_sl bool
        adj_buy_ce_max number 0//
        adj_buy_pe_max number 0//
        adj_sl_expiry_only bool
        adj_sl_from text
        adj_trail_arm_pct number 0//
        adj_trail_giveback_pct number 0//
        bank_reentry_cutoff text
        entry_time text
        exit_time text
        expiry_lots number
        iv_sl_delta_pts number
        iv_sl_pct number
        legs.{i}.premium_max number
        lots number
        margin_guard bool
        min_entry_iv number //0.01
        mtm_bank_per_lot number 0//250
        mtm_sl_hard_mult number 0//0.01
        mtm_sl_per_lot number 0//100
        mtm_target number
        noon_be_pct number 0//5
        noon_buy bool
        noon_cap number 0//5
        noon_check text
        noon_min_mtm_per_lot number 0//250
        noon_move_pct number 0//0.05
        noon_stop_pct number 0//5
        noon_time text
        trade_execution_mode mode
        wing_max_away number 0//0.5""",
    "IC_V1": """
        allow_strangle_degrade bool
        entry_late_grace_s number 0//
        entry_time text
        exit_time text
        freeze_qty number 1//
        gtt_limit_buffer_pct number 0//0.5
        legs.0.lots number 0//
        legs.0.premium_max number 0//0.5
        legs.0.sl_mode unit pct|pts
        legs.0.sl_val number 0//
        legs.0.tp_mode unit pct|pts
        legs.0.tp_val number 0//
        legs.1.lots number 0//
        legs.1.premium_max number 0//0.5
        legs.1.sl_mode unit pct|pts
        legs.1.sl_val number 0//
        legs.1.tp_mode unit pct|pts
        legs.1.tp_val number 0//
        legs.2.lots number 0//
        legs.2.premium_max number 0//0.5
        legs.2.sl_mode unit pct|pts
        legs.2.sl_val number 0//
        legs.2.tp_mode unit pct|pts
        legs.2.tp_val number 0//
        legs.3.lots number 0//
        legs.3.premium_max number 0//0.5
        legs.3.sl_mode unit pct|pts
        legs.3.sl_val number 0//
        legs.3.tp_mode unit pct|pts
        legs.3.tp_val number 0//
        margin_guard bool
        quantity.lot_size number 1//
        trade_execution_mode mode""",
    "IC_V2": """
        adjust.L1.enabled bool
        adjust.L1.lots number 0//
        adjust.L1.premium_max number 0//0.5
        adjust.L1.sl_mode unit pct|pts
        adjust.L1.sl_val number 0//
        adjust.L1.tp_mode unit pct|pts
        adjust.L1.tp_val number 0//
        adjust.L1.trail_arm number 0//
        adjust.L1.trail_pct number 0//
        adjust.L2.enabled bool
        adjust.L2.lots number 0//
        adjust.L2.premium_max number 0//0.5
        adjust.L2.sl_mode unit pct|pts
        adjust.L2.sl_val number 0//
        adjust.L2.tp_mode unit pct|pts
        adjust.L2.tp_val number 0//
        adjust.L2.trail_arm number 0//
        adjust.L2.trail_pct number 0//
        adjust_delay_s number 0//
        adjust_on_sl bool
        adjust_only bool
        allow_strangle_degrade bool
        entry_late_grace_s number 0//
        entry_time text
        exit_mode select NEXT_OPEN|EOD
        exit_time text
        expiry_exit_time text
        freeze_qty number 1//
        gtt_limit_buffer_pct number 0//0.5
        hedge_close_when_flat bool
        legs.0.lots number 0//
        legs.0.premium_max number 0//0.5
        legs.0.sl_mode unit pct|pts
        legs.0.sl_val number 0//
        legs.0.tp_mode unit pct|pts
        legs.0.tp_val number 0//
        legs.1.lots number 0//
        legs.1.premium_max number 0//0.5
        legs.1.sl_mode unit pct|pts
        legs.1.sl_val number 0//
        legs.1.tp_mode unit pct|pts
        legs.1.tp_val number 0//
        legs.2.lots number 0//
        legs.2.premium_max number 0//0.5
        legs.2.sl_mode unit pct|pts
        legs.2.sl_val number 0//
        legs.2.tp_mode unit pct|pts
        legs.2.tp_val number 0//
        legs.3.lots number 0//
        legs.3.premium_max number 0//0.5
        legs.3.sl_mode unit pct|pts
        legs.3.sl_val number 0//
        legs.3.tp_mode unit pct|pts
        legs.3.tp_val number 0//
        margin_guard bool
        next_open_time text
        quantity.lot_size number 1//
        trade_execution_mode mode""",
    "IC_V4": """
        adjust.L1.enabled bool
        adjust.L1.lots number 0//
        adjust.L1.premium_max number 0//0.5
        adjust.L1.sl_mode unit pct|pts
        adjust.L1.sl_val number 0//
        adjust.L1.tp_mode unit pct|pts
        adjust.L1.tp_val number 0//
        adjust.L1.trail_arm number 0//
        adjust.L1.trail_pct number 0//
        adjust.L2.enabled bool
        adjust.L2.lots number 0//
        adjust.L2.premium_max number 0//0.5
        adjust.L2.sl_mode unit pct|pts
        adjust.L2.sl_val number 0//
        adjust.L2.tp_mode unit pct|pts
        adjust.L2.tp_val number 0//
        adjust.L2.trail_arm number 0//
        adjust.L2.trail_pct number 0//
        adjust_delay_s number 0//
        adjust_on_sl bool
        adjust_only bool
        adjust_open_drop_pct number 0//0.05
        allow_strangle_degrade bool
        entry_late_grace_s number 0//
        entry_time text
        exit_mode select NEXT_OPEN|EOD
        exit_time text
        expiry_exit_time text
        freeze_qty number 1//
        gtt_limit_buffer_pct number 0//0.5
        hedge_close_when_flat bool
        legs.0.lots number 0//
        legs.0.premium_max number 0//0.5
        legs.0.sl_mode unit pct|pts
        legs.0.sl_val number 0//
        legs.0.tp_mode unit pct|pts
        legs.0.tp_val number 0//
        legs.1.lots number 0//
        legs.1.premium_max number 0//0.5
        legs.1.sl_mode unit pct|pts
        legs.1.sl_val number 0//
        legs.1.tp_mode unit pct|pts
        legs.1.tp_val number 0//
        legs.2.lots number 0//
        legs.2.premium_max number 0//0.5
        legs.2.sl_mode unit pct|pts
        legs.2.sl_val number 0//
        legs.2.tp_mode unit pct|pts
        legs.2.tp_val number 0//
        legs.3.lots number 0//
        legs.3.premium_max number 0//0.5
        legs.3.sl_mode unit pct|pts
        legs.3.sl_val number 0//
        legs.3.tp_mode unit pct|pts
        legs.3.tp_val number 0//
        margin_guard bool
        next_open_time text
        quantity.lot_size number 1//
        rsi_hold.backstop_pct number 1//
        rsi_hold.enabled bool
        rsi_hold.from_time text
        rsi_hold.restore bool
        rsi_hold.rsi_level number 50/95/
        second_condor.cutoff text
        second_condor.delay_min number 1//
        second_condor.enabled bool
        trade_execution_mode mode""",
    "SCALP_V5": """
        eod_squareoff_time text
        max_loss number 0//
        max_profit number 0//
        option_premium.max number 0//
        option_premium.min number 0//
        quantity.lots number 1//
        session.primary.end time
        session.primary.start time
        session.secondary.enabled bool
        session.secondary.end time
        session.secondary.start time
        sl_points number 0//
        tp_points number 0//
        trade_execution_mode mode
        trade_side_mode seg CE|BOTH|PE""",
}
NEVER = re.compile(r"\b(config|sealed|parity|fail(s|ed)? (closed|open)|ships off|naked|MTM|basket)\b|>", re.I)   # words of the workshop
WORDS = 18                                                                                                   # in one sentence at most
fails = []


def check(tc, bad, msg):
    print(("  ok   " if not bad else "  FAIL ") + f"{tc}  {msg}" + ("" if not bad else f"  {bad}"))
    if bad:
        fails.append(tc)


def controls(groups):
    out = set()
    def add(c):
        if "path" not in c:
            return
        limits = [str(c.get(k, "")) for k in ("min", "max", "step")]
        out.add(c["path"] + " " + c["ctl"] + (" " + "/".join(limits) if any(limits) else "")
                + (" " + "|".join(str(o[0]) for o in c["options"]) if c.get("options") and c["ctl"] != "mode" else ""))
        if c.get("unit"):
            out.add(c["unit"]["path"] + " unit " + "|".join(o[0] for o in c["unit"]["options"]))
    for g in groups:
        for it in g["items"]:
            cells = it.get("ctls") or [c for r in it.get("rows", []) for c in r["cells"]] or [it.get("ctl") or {}]
            for c in cells:
                add(c)
    return out


schema = G.extract(G.SRC.read_text(encoding="utf-8"))
want = {sid: {x.strip() for x in t.strip().splitlines()} for sid, t in FIELDS.items()}
got = {sid: controls(g) for sid, g in schema.items()}
diff = {sid: {"gone": sorted(want.get(sid, set()) - got.get(sid, set())), "new": sorted(got.get(sid, set()) - want.get(sid, set()))}
        for sid in {*want, *got} if want.get(sid) != got.get(sid)}
check("TC-UISET-0067", diff, f"every control of the 19 forms still writes the same setting with the same limits and choices ({sum(map(len, want.values()))})")

bad = []
for sid, groups in schema.items():
    for g in groups:
        for it in g["items"]:
            helps = it.get("helper") if isinstance(it.get("helper"), dict) else {"": it.get("helper") or it.get("text") or ""}
            for text in helps.values():
                if NEVER.search(text):
                    bad.append((sid, it.get("label"), NEVER.search(text).group(0)))
                bad += [(sid, it.get("label"), len(s.split()), s) for s in re.split(r"(?<=[.:;?])\s", text) if len(s.split()) > WORDS]
check("TC-UISET-0068", bad, f"no help text has a sentence of more than {WORDS} words or a word of the workshop")
# a number means nothing without its unit: 0.20 typed for 20 % made a stop of 0.2 % (iv_sl_pct is divided by 100 in the engine, min_entry_iv is not)
SAYS = {"iv_sl_pct": "20 for 20 %", "min_entry_iv": "0.10 for 10 %", "iv_sl_delta_pts": "points", "freeze_qty": "in units", "mtm_sl_hard_mult": "like 1.05", "max_extension_pct": "% of NIFTY"}
bad, seen = [], set()
for sid, groups in schema.items():
    for g in groups:
        for it in g["items"]:
            if it["kind"] != "field":
                continue                                                 # a table says the unit beside the number
            words = json.dumps([it.get("label"), it.get("helper"), it["ctls"]], ensure_ascii=False)
            for c in it["ctls"]:
                key = c.get("path", "").split(".")[-1]
                need = SAYS.get(key) or ("%" if key.endswith("_pct") and c["ctl"] == "number" else None)
                if need:
                    seen.add(key)
                    if need not in words.replace('"path": "' + c["path"], "") and not (need == "%" and "percent" in words):
                        bad.append((sid, c["path"], need))
check("TC-UISET-0070", bad or sorted(set(SAYS) - seen), "every number that is a percentage, a fraction, points or units says so, the way the engine reads it")
print(f"\n{3 - len(fails)}/3 checks passed" + (f"; FAILED: {', '.join(fails)}" if fails else ""))
sys.exit(1 if fails else 0)
