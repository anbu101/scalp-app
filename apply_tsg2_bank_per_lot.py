#!/usr/bin/env python3
# apply_tsg2_bank_per_lot.py — fence TSG2_BANK_PER_LOT_20261219 (DEF-225, TD-304)
# 19 Dec 2026: the Tigris 2 (TSG_V2) backtest took its profit bank as one rupee figure for the whole run
# (mtm_bank_target, default 35,000, tuned at 10 lots) whatever lots the run used, while live banks at
# mtm_bank_per_lot x the day's lots (3,500 a lot). A 2-lot backtest banked at 17,500 a lot, 5x later than live.
#
# Backtest only (ships with the next release); live, Settings and the licence / portal servers are not touched.
#   edit backend/app/backtest/tsg/backtest_tsg_runner.py   reads mtm_bank_per_lot (live's key): the bank target is
#                                                          that x each day's SELL lots; the Tigris 2 default is 3,500
#                                                          a lot (was a 35,000 run total). A config that carries only
#                                                          the old run total (every saved run) still means that total.
#   edit frontend/src/pages/Backtest.jsx                   "Bank target per lot" (shows the total at the legs' lots);
#                                                          sends mtm_bank_per_lot; a saved form is converted once
#   edit frontend/src/pages/backtest/RunComparison.jsx     the Bank row reads "3500/lot", or an older run's total
#   new  frontend/src/pages/backtest/tsgBankPerLot.js      the form's conversion and the chip text (pure)
# Also fixed by it: the evening parity / trust replay of Tigris 2 hands the runner live's own settings, whose
# mtm_bank_per_lot the runner ignored (it banked at 35,000 whatever lots live ran).
# Tests: TC-TSG2-0066..0073 (backend/app/backtest/tsg/test_tsg_v2_bank_per_lot.py, the runner on a synthetic day),
# TC-TSG2-0074..0080 (frontend/scripts/test_tsg_bank_per_lot.mjs); TC-TSG2-0010, 0028 and 0029 now read the per-lot default.
# Run: python3 apply_tsg2_bank_per_lot.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'TSG2_BANK_PER_LOT_20261219'
PARENTS = {'backend/app/backtest/tsg/backtest_tsg_runner.py': 'TSG_V2_HELD_20261217',
 'backend/app/backtest/tsg/test_tsg_v2_adj.py': 'TSG_V2_ED11_20261216',
 'backend/app/backtest/tsg/test_tsg_v2_ed2.py': 'TSG_V2_ED2_20261217',
 'backend/app/config/test_tsg_v2_ed11_config.py': 'TSG_V2_ED11_20261216',
 'backend/app/engine/tsg/tsg_v2_manager.py': 'TSG_V2_ED2_20261217',
 'backend/app/parity/parity_core.py': 'TRUST_TSG2_20261218',
 'frontend/src/pages/Backtest.jsx': 'TSG_V2_ED2_20261217',
 'frontend/src/pages/backtest/RunComparison.jsx': 'TSG_V2_20261216'}
EDITS = {'backend/app/backtest/tsg/backtest_tsg_runner.py': [('    "mtm_bank_target": 35000, "bank_mode": "RESTRIKE", '
                                                      '"bank_max_per_day": 0,   # ── TSG_V2_ED11_20261216 ── was '
                                                      '45000\n',
                                                      '    # ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) the bank is '
                                                      "₹3,500 PER LOT × the day's SELL lots, live's own\n"
                                                      '    # key and rule (strategy_loader mtm_bank_per_lot, '
                                                      'tsg_v2_manager). It was "mtm_bank_target": 35000, one\n'
                                                      '    # figure for the run whatever its lots: right at the '
                                                      "Edition's 10 lots (3,500 × 10), 5× too far at 2 lots.\n"
                                                      '    "mtm_bank_per_lot": 3500, "bank_mode": "RESTRIKE", '
                                                      '"bank_max_per_day": 0,   # ── TSG_V2_ED11_20261216 ── was 4,500 '
                                                      'a lot\n'),
                                                     ('def norm_tsg_leg(raw: dict) -> dict:\n',
                                                      'def _blank(v) -> bool:\n'
                                                      '    """── TSG2_BANK_PER_LOT_20261219 ── a per-lot key that is '
                                                      'absent or empty (0 is a value: off)."""\n'
                                                      '    return v is None or str(v).strip() == ""\n'
                                                      '\n'
                                                      '\n'
                                                      'def norm_tsg_leg(raw: dict) -> dict:\n'),
                                                     ('                       day MTM − bank_base ≥ target closes the '
                                                      'open SELL\n'
                                                      '                       legs (MTM_BANK); they re-enter next '
                                                      'minute\n',
                                                      '                       day MTM − bank_base ≥ target closes the '
                                                      'open SELL\n'
                                                      '                       legs (MTM_BANK); they re-enter next '
                                                      'minute\n'
                                                      '      mtm_bank_per_lot float ₹ PER LOT (── '
                                                      'TSG2_BANK_PER_LOT_20261219 ──, DEF-225).\n'
                                                      '                       Present (any number, 0 = off) → the bank '
                                                      'target is\n'
                                                      "                       this × the day's SELL-leg lots (after "
                                                      'DTE × lots and\n'
                                                      '                       compounding), as live sets it, and '
                                                      'mtm_bank_target is\n'
                                                      '                       not read. Absent / blank → '
                                                      'mtm_bank_target, one figure\n'
                                                      '                       for the run (a run saved before this '
                                                      'replays the same).\n'),
                                                     ('    if strategy_id == "TSG_V2":   # ── TSG_V2_20261216 ── the '
                                                      "edition's rules fill any key a caller left out\n"
                                                      '        cfg = {**TSG_V2_BT_DEFAULTS, **cfg}\n',
                                                      '    if strategy_id == "TSG_V2":   # ── TSG_V2_20261216 ── the '
                                                      "edition's rules fill any key a caller left out\n"
                                                      '        _v2d = dict(TSG_V2_BT_DEFAULTS)\n'
                                                      '        # ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) a config '
                                                      'that names the bank as a run total and no\n'
                                                      '        # per-lot figure (every run saved before this change) '
                                                      'keeps its total: the default per lot stays out.\n'
                                                      '        if "mtm_bank_target" in cfg and '
                                                      '_blank(cfg.get("mtm_bank_per_lot")):\n'
                                                      '            _v2d.pop("mtm_bank_per_lot", None)\n'
                                                      '        cfg = {**_v2d, **cfg}\n'),
                                                     ('    mtm_bank_target = abs(float(cfg.get("mtm_bank_target", 0) '
                                                      'or 0))\n',
                                                      '    mtm_bank_target = abs(float(cfg.get("mtm_bank_target", 0) '
                                                      'or 0))\n'
                                                      '    # ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) per lot wins '
                                                      "over the run total, as the SL's per lot does\n"
                                                      '    bank_per_lot = (None if '
                                                      '_blank(cfg.get("mtm_bank_per_lot"))\n'
                                                      '                    else abs(float(cfg.get("mtm_bank_per_lot") '
                                                      'or 0)))\n'),
                                                     ('    if sl_per_lot is not None:   # ── TSG_SL_PER_LOT_20261015 '
                                                      '── base-day total (reporting)\n'
                                                      '        mtm_sl = sl_per_lot * _tsg_sell_lots(legs_cfg)\n',
                                                      '    if sl_per_lot is not None:   # ── TSG_SL_PER_LOT_20261015 '
                                                      '── base-day total (reporting)\n'
                                                      '        mtm_sl = sl_per_lot * _tsg_sell_lots(legs_cfg)\n'
                                                      '    if bank_per_lot is not None:   # ── '
                                                      'TSG2_BANK_PER_LOT_20261219 ── base-day total (reporting)\n'
                                                      '        mtm_bank_target = bank_per_lot * '
                                                      '_tsg_sell_lots(legs_cfg)\n'
                                                      '        bank_diag_level = mtm_bank_target if mtm_bank_target > '
                                                      '0 else 1000.0\n'),
                                                     ('        if sl_per_lot is not None:   # ── '
                                                      'TSG_SL_PER_LOT_20261015 ──\n'
                                                      '            base_diag["mtm_sl_per_lot"] = sl_per_lot\n',
                                                      '        if sl_per_lot is not None:   # ── '
                                                      'TSG_SL_PER_LOT_20261015 ──\n'
                                                      '            base_diag["mtm_sl_per_lot"] = sl_per_lot\n'
                                                      '        if bank_per_lot is not None:   # ── '
                                                      'TSG2_BANK_PER_LOT_20261219 ──\n'
                                                      '            base_diag["mtm_bank_per_lot"] = bank_per_lot\n'),
                                                     ('        "mtm_bank_target": mtm_bank_target, "bank_mode": '
                                                      'bank_mode,\n',
                                                      '        "mtm_bank_target": mtm_bank_target, "bank_mode": '
                                                      'bank_mode,\n'
                                                      '        **({"mtm_bank_per_lot": bank_per_lot} if bank_per_lot '
                                                      'is not None else {}),   # ── TSG2_BANK_PER_LOT_20261219 ── then '
                                                      'mtm_bank_target = the base-day total\n'),
                                                     ('        if sl_per_lot is not None:\n'
                                                      '            mtm_sl = sl_per_lot * _tsg_sell_lots(_legs_day)\n',
                                                      '        if sl_per_lot is not None:\n'
                                                      '            mtm_sl = sl_per_lot * _tsg_sell_lots(_legs_day)\n'
                                                      '        # ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) so does '
                                                      "the bank: per lot × this day's SELL lots,\n"
                                                      "        # live's rule (tsg_v2_manager: mtm_bank_per_lot × the "
                                                      "day's lots).\n"
                                                      '        if bank_per_lot is not None:\n'
                                                      '            mtm_bank_target = bank_per_lot * '
                                                      '_tsg_sell_lots(_legs_day)\n')],
 'backend/app/config/test_tsg_v2_ed11_config.py': [('    assert B["mtm_bank_target"] == d["mtm_bank_per_lot"] * 10\n',
                                                    '    # ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) the same key and '
                                                    'figure on both sides; it was a ₹35,000 run total\n'
                                                    '    assert B["mtm_bank_per_lot"] == d["mtm_bank_per_lot"] == 3500 '
                                                    'and "mtm_bank_target" not in B\n')],
 'backend/app/backtest/tsg/test_tsg_v2_ed2.py': [('    assert (d["mtm_bank_target"], d["adj_buy_ce_max"], '
                                                  'd["adj_sl_from"]) == (35000, 110, "14:00")\n',
                                                  '    # ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) the bank is ₹3,500 '
                                                  "a lot (₹35,000 at the Edition's 10 lots)\n"
                                                  '    assert (d["mtm_bank_per_lot"], d["adj_buy_ce_max"], '
                                                  'd["adj_sl_from"]) == (3500, 110, "14:00")\n'
                                                  '    assert "mtm_bank_target" not in d and d["legs"][0]["lots"] == '
                                                  '10\n')],
 'backend/app/backtest/tsg/test_tsg_v2_adj.py': [('    assert (d["iv_sl_delta_pts"], d["mtm_bank_target"], '
                                                  'd["bank_mode"], d["bank_reentry_cutoff"]) == (4.5, 35000, '
                                                  '"RESTRIKE", "14:30")\n',
                                                  '    # ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) ₹3,500 a lot, was '
                                                  'a ₹35,000 run total\n'
                                                  '    assert (d["iv_sl_delta_pts"], d["mtm_bank_per_lot"], '
                                                  'd["bank_mode"], d["bank_reentry_cutoff"]) == (4.5, 3500, '
                                                  '"RESTRIKE", "14:30")\n')],
 'frontend/src/pages/Backtest.jsx': [('import { fmtIcSl } from "./backtest/paramFormat";\n',
                                      'import { fmtIcSl } from "./backtest/paramFormat";\n'
                                      'import { tsgBankLotFromSaved, tsgBankText, tsgBankFieldLabel } from '
                                      '"./backtest/tsgBankPerLot";   // ── TSG2_BANK_PER_LOT_20261219 ──\n'),
                                     ('  if (Number(cfg.mtm_bank_target) > 0) add("Bank", `₹${cfg.mtm_bank_target} · '
                                      '${cfg.bank_mode === "RESTRIKE" ? "restrike" : "same"}',
                                      '  if (tsgBankText(cfg)) add("Bank", `${tsgBankText(cfg)} · ${cfg.bank_mode === '
                                      '"RESTRIKE" ? "restrike" : "same"}'),
                                     ('` : ""}${cfg.bank_reentry_cutoff ? ` ≤${cfg.bank_reentry_cutoff}` : ""}`);   // '
                                      '── TSG_BANK_20260911 ──\n',
                                      '` : ""}${cfg.bank_reentry_cutoff ? ` ≤${cfg.bank_reentry_cutoff}` : ""}`);   // '
                                      '── TSG_BANK_20260911 ── ── TSG2_BANK_PER_LOT_20261219 ── per lot, or an older '
                                      "run's total\n"),
                                     ('// ── TSG_V2_ED11_20261216 ── Edition 1.1 (TD-247): bank 35,000, CE buy cap '
                                      '110, buy after the basket SL from 14:00.\n',
                                      '// ── TSG_V2_ED11_20261216 ── Edition 1.1 (TD-247): bank 35,000, CE buy cap '
                                      '110, buy after the basket SL from 14:00.\n'
                                      '// ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) the bank is entered PER LOT '
                                      '(bankPerLot: ₹3,500 = that 35,000 at\n'
                                      "// the Edition's 10 lots), as live's Settings field is; the runner multiplies "
                                      "by each day's SELL lots.\n"),
                                     ('trailArm: 0, trailGb: 8000, legs: DEFAULT_TSG_LEGS, skewMult: 1.0, '
                                      'shortSkewMult: 1.0, bankTarget: 0,\n',
                                      'trailArm: 0, trailGb: 8000, legs: DEFAULT_TSG_LEGS, skewMult: 1.0, '
                                      'shortSkewMult: 1.0, bankPerLot: 0,\n'),
                                     ('trailArm: 0, trailGb: 0, skewMult: 1.0, shortSkewMult: 1.0, bankTarget: '
                                      '35000,\n',
                                      'trailArm: 0, trailGb: 0, skewMult: 1.0, shortSkewMult: 1.0, bankPerLot: '
                                      '3500,\n'),
                                     ('  const [tsgBankTarget, setTsgBankTarget] = useState(tsgSaved.bankTarget ?? '
                                      '0);\n',
                                      '  // ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) PER LOT; a form saved with a '
                                      'run total is converted once (tsgBankLotFromSaved)\n'
                                      '  const [tsgBankLot, setTsgBankLot] = useState(() => '
                                      'tsgBankLotFromSaved(tsgSaved, "TSG_V1", DEFAULT_TSG_LEGS, 0));\n'),
                                     ('bankTarget: tsgBankTarget, bankMode: tsgBankMode',
                                      'bankPerLot: tsgBankLot, bankMode: tsgBankMode'),
                                     ('tsgShortSkewMult, tsgBankTarget, tsgBankMode, tsgBankMax, tsgBankCutoff, '
                                      'tsgDteMult, tsgAdjCe',
                                      'tsgShortSkewMult, tsgBankLot, tsgBankMode, tsgBankMax, tsgBankCutoff, '
                                      'tsgDteMult, tsgAdjCe'),
                                     ('    setTsgBankTarget(p.bankTarget); setTsgBankMode(p.bankMode === "RESTRIKE" ? '
                                      '"RESTRIKE" : "SAME");\n',
                                      '    // ── TSG2_BANK_PER_LOT_20261219 ── from what was SAVED (raw), after the '
                                      'Edition 1 → 1.1 move above; d fills only when nothing was\n'
                                      '    setTsgBankLot(tsgBankLotFromSaved({ bankPerLot: raw.bankPerLot, bankTarget: '
                                      'p.bankTarget, legs: raw.legs }, strategyId, d.legs, d.bankPerLot));\n'
                                      '    setTsgBankMode(p.bankMode === "RESTRIKE" ? "RESTRIKE" : "SAME");\n'),
                                     ('        mtm_bank_target: Math.abs(Number(tsgBankTarget)) || 0,   // ── '
                                      'TSG_BANK_20260911 ──\n',
                                      '        mtm_bank_per_lot: Math.abs(Number(tsgBankLot)) || 0,   // ── '
                                      "TSG_BANK_20260911 ── ── TSG2_BANK_PER_LOT_20261219 ── × each day's SELL lots, "
                                      'as live; no run-total key\n'),
                                     ('      tsgBankTarget, tsgBankMode, tsgBankMax, tsgBankCutoff, tsgDteMult,   // '
                                      '── TSG_BANK_20260911 / DTE_LOT_MULT_20260911 ── stale-closure rule\n',
                                      '      tsgBankLot, tsgBankMode, tsgBankMax, tsgBankCutoff, tsgDteMult,   // ── '
                                      'TSG_BANK_20260911 / DTE_LOT_MULT_20260911 ── stale-closure rule\n'),
                                     ('${isTSG2 ? ` · bank ₹${tsgBankTarget} ${tsgBankMode.toLowerCase()}',
                                      '${isTSG2 ? ` · bank ₹${tsgBankLot}/lot ${tsgBankMode.toLowerCase()}'),
                                     ('<Field label="Bank target ₹ (0 = off)"><input type="number" step="250" '
                                      'style={inputStyle} value={tsgBankTarget} onChange={(e) => '
                                      'setTsgBankTarget(Number(e.target.value))} title="PROFIT BANK: when day MTM − '
                                      'bank base ≥ this, the open SELL legs exit',
                                      '<Field label={tsgBankFieldLabel(tsgBankLot, tsgLegs)}><input type="number" '
                                      'min="0" step="250" style={inputStyle} value={tsgBankLot} onChange={(e) => '
                                      'setTsgBankLot(Math.abs(Number(e.target.value) || 0))} title="PER LOT, as in '
                                      "Settings → Tigris 2 (live: this × the day's lots), e.g. 3500. Each day the bank "
                                      "target = this × that day's SELL-leg lots (L1/L2), after DTE × lots and lot "
                                      'compounding, so a run at any lots banks where live would at those lots. PROFIT '
                                      'BANK: when day MTM − bank base ≥ that target, the open SELL legs exit')],
 'frontend/src/pages/backtest/RunComparison.jsx': [('import { lotCompOf, lotCompChip, scaleLots, lotSizeOf, '
                                                    'perBaseLotOf } from "./lotCompounding";',
                                                    'import { tsgBankText } from "./tsgBankPerLot";   // ── '
                                                    'TSG2_BANK_PER_LOT_20261219 ──\n'
                                                    'import { lotCompOf, lotCompChip, scaleLots, lotSizeOf, '
                                                    'perBaseLotOf } from "./lotCompounding";'),
                                                   ('  { key: "tsg2_bank",        label: "Bank ₹",       get: (r) => '
                                                    'Number(r.config?.mtm_bank_target) > 0 ? '
                                                    '`${r.config.mtm_bank_target} ${r.config.bank_mode === "RESTRIKE" '
                                                    '? "restrike" : "same"}` : null },   // ── TSG_V2_20261216 ──',
                                                    '  { key: "tsg2_bank",        label: "Bank ₹",       get: (r) => '
                                                    'tsgBankText(r.config) ? `${tsgBankText(r.config).slice(1)} '
                                                    '${r.config.bank_mode === "RESTRIKE" ? "restrike" : "same"}` : '
                                                    'null },   // ── TSG_V2_20261216 ── ── TSG2_BANK_PER_LOT_20261219 '
                                                    '── "3500/lot", or an older run\'s total')]}
NEW = {'backend/app/backtest/tsg/test_tsg_v2_bank_per_lot.py': '# backend/app/backtest/tsg/test_tsg_v2_bank_per_lot.py\n'
                                                         '#\n'
                                                         '# ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225, TD-304) the '
                                                         "Tigris 2 backtest's profit bank follows the\n"
                                                         "# run's lots, as live does (tsg_v2_manager: mtm_bank_per_lot "
                                                         "× the day's lots). The app's runner end\n"
                                                         '# to end on a synthetic day (a temp DB, never backtest.db): '
                                                         'the two shorts decay by ₹53 a unit at\n'
                                                         '# 11:00 and by ₹54 at 12:00, so the basket is up ₹3,445 a '
                                                         'lot, then ₹3,510 a lot, on either side of\n'
                                                         '# the ₹3,500-a-lot bank. The rupee figures below are what '
                                                         'the runner gave BEFORE this change (v12.0.101)\n'
                                                         '# for the 10-lot Edition run and for configs that carry the '
                                                         'old run total. TC-TSG2-0066 … TC-TSG2-0073.\n'
                                                         '#\n'
                                                         '# Run: python3 '
                                                         'backend/app/backtest/tsg/test_tsg_v2_bank_per_lot.py\n'
                                                         '\n'
                                                         'import os\n'
                                                         'import shutil\n'
                                                         'import sqlite3\n'
                                                         'import sys\n'
                                                         'import tempfile\n'
                                                         'from datetime import date, datetime, timedelta\n'
                                                         'from pathlib import Path\n'
                                                         '\n'
                                                         'BACKEND = str(Path(__file__).resolve().parents[3])\n'
                                                         'if BACKEND not in sys.path:\n'
                                                         '    sys.path.insert(0, BACKEND)\n'
                                                         'os.environ.setdefault("SCALP_LOT_SIZE_OFFLINE", "1")\n'
                                                         '\n'
                                                         'from app.backtest.tsg.backtest_tsg_runner import '
                                                         'TSG_V2_BT_DEFAULTS, run_tsg_backtest  # noqa: E402\n'
                                                         '\n'
                                                         'IST = 19800\n'
                                                         'LOT = 65\n'
                                                         'DDL = """CREATE TABLE backtest_candles_1m(instrument_token '
                                                         'INTEGER,ts INTEGER,underlying TEXT,\n'
                                                         'tradingsymbol TEXT,instrument_type TEXT,strike REAL,expiry '
                                                         'TEXT,open REAL,high REAL,low REAL,\n'
                                                         'close REAL,volume INTEGER,oi INTEGER);\n'
                                                         'CREATE INDEX i1 ON backtest_candles_1m(tradingsymbol,ts);\n'
                                                         'CREATE INDEX i2 ON '
                                                         'backtest_candles_1m(underlying,expiry,ts);\n'
                                                         'CREATE INDEX i3 ON '
                                                         'backtest_candles_1m(underlying,instrument_type,ts);"""\n'
                                                         'PE = {23850: 115, 23800: 100, 23750: 90, 23700: 80, 23650: '
                                                         '70, 23600: 60, 23550: 50, 23500: 40, 23450: 30,\n'
                                                         '      23400: 20, 23350: 12, 23300: 7, 23250: 4.5, 23200: '
                                                         '3.0, 23150: 2.0, 23100: 1.5, 23050: 1.0, 23000: 0.8}\n'
                                                         'CE = {24100: 115, 24150: 100, 24200: 90, 24250: 80, 24300: '
                                                         '70, 24350: 60, 24400: 50, 24450: 40, 24500: 30,\n'
                                                         '      24550: 20, 24600: 12, 24650: 7, 24700: 4.5, 24750: '
                                                         '3.0, 24800: 2.0, 24850: 1.5, 24900: 1.0, 24950: 0.8,\n'
                                                         '      25000: 0.6}\n'
                                                         'SHORTS = {(24100, "CE"), (23850, "PE")}          # the ₹115 '
                                                         'shorts the basket sells (cap ₹120)\n'
                                                         '\n'
                                                         '\n'
                                                         'def _px(k, side, m):\n'
                                                         '    """Flat chain, but the two sold strikes: ₹115, ₹88.5 '
                                                         'from 11:00 (−26.5), ₹88 from 12:00 (−27)."""\n'
                                                         '    if (k, side) in SHORTS:\n'
                                                         '        return 88.0 if m >= 12 * 60 else (88.5 if m >= 11 * '
                                                         '60 else 115.0)\n'
                                                         '    t = CE if side == "CE" else PE\n'
                                                         '    if k in t:\n'
                                                         '        return float(t[k])\n'
                                                         '    return 130.0 + ((24050 - k) if side == "CE" else (k - '
                                                         '23900)) / 50 * 20\n'
                                                         '\n'
                                                         '\n'
                                                         'def build_day(path, d):\n'
                                                         '    """09:15–15:29, NIFTY flat at 24,000 (no noon buy). '
                                                         'Returns the expiry, YYYYMMDD."""\n'
                                                         '    from app.backtest.engine.expiry_calendar import '
                                                         'expected_expiry_for_day\n'
                                                         '    exp = expected_expiry_for_day(d).isoformat()\n'
                                                         '    ds = int((datetime(d.year, d.month, d.day) - '
                                                         'datetime(1970, 1, 1)).total_seconds()) - IST\n'
                                                         '    conn = sqlite3.connect(path)\n'
                                                         '    conn.executescript(DDL)\n'
                                                         '    rows = []\n'
                                                         '    for m in range(9 * 60 + 15, 15 * 60 + 30):\n'
                                                         '        ts = ds + m * 60\n'
                                                         '        rows.append((1, ts, "NIFTY", "NIFTY", "SPOT", None, '
                                                         'None, 24000.0, 24000.0, 24000.0, 24000.0, 0, 0))\n'
                                                         '        for k in range(23000, 25001, 50):\n'
                                                         '            for side in ("CE", "PE"):\n'
                                                         '                px = _px(k, side, m)\n'
                                                         '                rows.append((2, ts, "NIFTY", '
                                                         'f"NIFTY{exp.replace(\'-\', \'\')}{k}{side}", side, float(k), '
                                                         'exp,\n'
                                                         '                             px, px, px, px, 100, 100))\n'
                                                         '    conn.executemany("INSERT INTO backtest_candles_1m '
                                                         'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)\n'
                                                         '    conn.commit()\n'
                                                         '    conn.close()\n'
                                                         '    return exp.replace("-", "")\n'
                                                         '\n'
                                                         '\n'
                                                         'def legs(n):\n'
                                                         '    return [{"id": "L1", "action": "SELL", "opt_type": "CE", '
                                                         '"lots": n, "premium_max": 120},\n'
                                                         '            {"id": "L2", "action": "SELL", "opt_type": "PE", '
                                                         '"lots": n, "premium_max": 120},\n'
                                                         '            {"id": "L3", "action": "BUY", "opt_type": "CE", '
                                                         '"lots": n, "premium_max": 5},\n'
                                                         '            {"id": "L4", "action": "BUY", "opt_type": "PE", '
                                                         '"lots": n, "premium_max": 5}]\n'
                                                         '\n'
                                                         '\n'
                                                         'QUIET = {"iv_sl_delta_pts": 0, "iv_sl_pct": 0, '
                                                         '"min_entry_iv": 0, "mtm_check": "close"}   # the bank alone '
                                                         'decides\n'
                                                         '\n'
                                                         '\n'
                                                         'class Day:\n'
                                                         '    """One synthetic day in a temp DB; run(cfg) = the app\'s '
                                                         'runner on it."""\n'
                                                         '\n'
                                                         '    def __enter__(self):\n'
                                                         '        import app.backtest.data.candle_source as cs\n'
                                                         '        from app.backtest.engine.expiry_calendar import '
                                                         'expected_expiry_for_day\n'
                                                         '        d = date(2026, 1, 21)\n'
                                                         '        while expected_expiry_for_day(d) == '
                                                         'd:                # a day away from expiry\n'
                                                         '            d += timedelta(days=1)\n'
                                                         '        self.d, self.cs, self.saved = d, cs, '
                                                         'cs._backtest_db_path\n'
                                                         '        self.td = tempfile.mkdtemp(prefix="tsg_bankpl_")\n'
                                                         '        self.db = os.path.join(self.td, "bt.db")\n'
                                                         '        self.exp = build_day(self.db, d)\n'
                                                         '        cs._backtest_db_path = lambda: Path(self.db)\n'
                                                         '        return self\n'
                                                         '\n'
                                                         '    def __exit__(self, *a):\n'
                                                         '        self.cs._backtest_db_path = self.saved\n'
                                                         '        shutil.rmtree(self.td, ignore_errors=True)\n'
                                                         '\n'
                                                         '    def run(self, cfg, sid="TSG_V2"):\n'
                                                         '        r = run_tsg_backtest(db_path=self.db, '
                                                         'strategy_id=sid, underlying="NIFTY", date_from=self.d,\n'
                                                         '                             date_to=self.d, '
                                                         'config_override=dict(cfg))\n'
                                                         '        assert not r.get("aborted"), r.get("reason")\n'
                                                         '        return r\n'
                                                         '\n'
                                                         '    def hm(self, ts):\n'
                                                         '        return datetime.utcfromtimestamp(ts + '
                                                         'IST).strftime("%H:%M") if ts else None\n'
                                                         '\n'
                                                         '\n'
                                                         'def rows(day, r):\n'
                                                         '    """Each leg as (tag, contract, lots, entry time, entry, '
                                                         'exit time, exit, reason, gross, charges, net)."""\n'
                                                         '    return sorted((t.condition, '
                                                         't.tradingsymbol.replace("NIFTY" + day.exp, ""), t.qty // '
                                                         'LOT, day.hm(t.entry_ts),\n'
                                                         '                   t.entry_price, day.hm(t.exit_ts), '
                                                         't.exit_price, t.exit_reason, round(t.pnl, 2),\n'
                                                         '                   round(t.charges, 2), round(t.net_pnl, 2)) '
                                                         'for t in r["trades"])\n'
                                                         '\n'
                                                         '# (tag, contract, lots, in, entry, out, exit, reason, gross, '
                                                         "charges, net), v12.0.101's runner\n"
                                                         'OLD_10_LOTS = [\n'
                                                         '    ("L1", "24100CE", 10, "09:16", 115.0, "12:01", 88.0, '
                                                         '"MTM_BANK", 17550.0, 217.04, 17332.96),\n'
                                                         '    ("L1#1", "24150CE", 10, "12:02", 100.0, "15:29", 100.0, '
                                                         '"EOD", 0.0, 201.31, -201.31),\n'
                                                         '    ("L2", "23850PE", 10, "09:16", 115.0, "12:01", 88.0, '
                                                         '"MTM_BANK", 17550.0, 217.04, 17332.96),\n'
                                                         '    ("L2#1", "23800PE", 10, "12:02", 100.0, "15:29", 100.0, '
                                                         '"EOD", 0.0, 201.31, -201.31),\n'
                                                         '    ("L3", "24750CE", 10, "09:16", 3.0, "15:29", 3.0, "EOD", '
                                                         '0.0, 51.82, -51.82),\n'
                                                         '    ("L4", "23200PE", 10, "09:16", 3.0, "15:29", 3.0, "EOD", '
                                                         '0.0, 51.82, -51.82),\n'
                                                         ']\n'
                                                         'OLD_2_LOTS_35000 = [          # the defect: 2 lots under the '
                                                         '₹35,000 run total never bank (₹17,500 a lot)\n'
                                                         '    ("L1", "24100CE", 2, "09:16", 115.0, "15:29", 88.0, '
                                                         '"EOD", 3510.0, 81.17, 3428.83),\n'
                                                         '    ("L2", "23850PE", 2, "09:16", 115.0, "15:29", 88.0, '
                                                         '"EOD", 3510.0, 81.17, 3428.83),\n'
                                                         '    ("L3", "24750CE", 2, "09:16", 3.0, "15:29", 3.0, "EOD", '
                                                         '0.0, 48.12, -48.12),\n'
                                                         '    ("L4", "23200PE", 2, "09:16", 3.0, "15:29", 3.0, "EOD", '
                                                         '0.0, 48.12, -48.12),\n'
                                                         ']\n'
                                                         'BANKED_2_LOTS = [             # 2 lots banking once the '
                                                         'basket is up ₹7,020 (v12.0.101 with a ₹7,020 run total)\n'
                                                         '    ("L1", "24100CE", 2, "09:16", 115.0, "12:01", 88.0, '
                                                         '"MTM_BANK", 3510.0, 81.17, 3428.83),\n'
                                                         '    ("L1#1", "24150CE", 2, "12:02", 100.0, "15:29", 100.0, '
                                                         '"EOD", 0.0, 78.02, -78.02),\n'
                                                         '    ("L2", "23850PE", 2, "09:16", 115.0, "12:01", 88.0, '
                                                         '"MTM_BANK", 3510.0, 81.17, 3428.83),\n'
                                                         '    ("L2#1", "23800PE", 2, "12:02", 100.0, "15:29", 100.0, '
                                                         '"EOD", 0.0, 78.02, -78.02),\n'
                                                         '    ("L3", "24750CE", 2, "09:16", 3.0, "15:29", 3.0, "EOD", '
                                                         '0.0, 48.12, -48.12),\n'
                                                         '    ("L4", "23200PE", 2, "09:16", 3.0, "15:29", 3.0, "EOD", '
                                                         '0.0, 48.12, -48.12),\n'
                                                         ']\n'
                                                         '# a run as v12.0.101 stored it: the Edition 2 rules with the '
                                                         'bank as a run total, no per-lot key\n'
                                                         'OLD_SAVED = {k: v for k, v in TSG_V2_BT_DEFAULTS.items() if '
                                                         'k != "mtm_bank_per_lot"}\n'
                                                         'OLD_SAVED.update(QUIET, mtm_bank_target=35000)\n'
                                                         '\n'
                                                         '\n'
                                                         'def bank_times(day, r):\n'
                                                         '    return sorted({day.hm(t.exit_ts) for t in r["trades"] if '
                                                         't.exit_reason == "MTM_BANK"})\n'
                                                         '\n'
                                                         '\n'
                                                         'def test_tc_tsg2_0066_two_lots_bank_at_7000():\n'
                                                         '    """TC-TSG2-0066: a Tigris 2 run at 2 lots with nothing '
                                                         'typed for the bank banks at ₹7,000 (₹3,500 × 2):\n'
                                                         '    not at 11:01 with the basket up ₹6,890, at 12:01 with it '
                                                         'up ₹7,020; the shorts are re-sold at 12:02.\n'
                                                         '    Net ₹6,605.38 (it was ₹6,761.42 with no bank at all, the '
                                                         'target standing at ₹35,000)."""\n'
                                                         '    with Day() as day:\n'
                                                         '        r = day.run({**QUIET, "legs": legs(2)})\n'
                                                         '        assert bank_times(day, r) == ["12:01"], rows(day, '
                                                         'r)\n'
                                                         '        assert rows(day, r) == BANKED_2_LOTS, rows(day, r)\n'
                                                         '        s = r["summary"]\n'
                                                         '        assert (s["net_pnl"], s["gross_pnl"], '
                                                         's["total_charges"]) == (6605.38, 7020.0, 414.62), s\n'
                                                         '        dg = s["diag_tsg"]\n'
                                                         '        assert (dg["mtm_bank_per_lot"], '
                                                         'dg["mtm_bank_target"], dg["bank_events"]) == (3500.0, '
                                                         '7000.0, 1), dg\n'
                                                         '        assert r["config"]["mtm_bank_per_lot"] == 3500 and '
                                                         '"mtm_bank_target" not in r["config"], r["config"]\n'
                                                         '\n'
                                                         '\n'
                                                         'def test_tc_tsg2_0067_ten_lot_edition_run_unchanged():\n'
                                                         '    """TC-TSG2-0067: the 10-lot Edition 2 run is the same to '
                                                         "the paisa as before the change: every leg's\n"
                                                         "    contract, minute, price, charges and net, and the run's "
                                                         'net ₹34,159.66. The bank stands at ₹35,000."""\n'
                                                         '    with Day() as day:\n'
                                                         '        r = day.run(dict(QUIET))\n'
                                                         '        assert rows(day, r) == OLD_10_LOTS, rows(day, r)\n'
                                                         '        s = r["summary"]\n'
                                                         '        assert (s["net_pnl"], s["gross_pnl"], '
                                                         's["total_charges"]) == (34159.66, 35100.0, 940.34), s\n'
                                                         '        assert s["diag_tsg"]["mtm_bank_target"] == 35000.0, '
                                                         's["diag_tsg"]\n'
                                                         '        full = day.run({**TSG_V2_BT_DEFAULTS, '
                                                         '**QUIET})        # the form sending every Edition value\n'
                                                         '        assert rows(day, full) == OLD_10_LOTS and '
                                                         'full["summary"]["net_pnl"] == 34159.66\n'
                                                         '\n'
                                                         '\n'
                                                         'def test_tc_tsg2_0068_old_saved_run_replays_the_same():\n'
                                                         '    """TC-TSG2-0068: a config saved before the change (bank '
                                                         '₹35,000 as a run total, no per-lot key) replays\n'
                                                         '    to the same rows: at 2 lots it still never banks (net '
                                                         '₹6,761.42), at 10 lots it banks at 12:01\n'
                                                         '    (net ₹34,159.66). The run total it carries wins over the '
                                                         'new default per lot."""\n'
                                                         '    with Day() as day:\n'
                                                         '        r2 = day.run({**OLD_SAVED, "legs": legs(2)})\n'
                                                         '        assert rows(day, r2) == OLD_2_LOTS_35000 and '
                                                         'r2["summary"]["net_pnl"] == 6761.42, rows(day, r2)\n'
                                                         '        assert "mtm_bank_per_lot" not in r2["config"] and '
                                                         '"mtm_bank_per_lot" not in r2["summary"]["diag_tsg"]\n'
                                                         '        r10 = day.run(dict(OLD_SAVED))\n'
                                                         '        assert rows(day, r10) == OLD_10_LOTS and '
                                                         'r10["summary"]["net_pnl"] == 34159.66, rows(day, r10)\n'
                                                         '        again = '
                                                         'day.run(dict(r2["config"]))                    # the stored '
                                                         'config of that replay, run again\n'
                                                         '        assert rows(day, again) == OLD_2_LOTS_35000\n'
                                                         '\n'
                                                         '\n'
                                                         'def test_tc_tsg2_0069_old_run_total_other_figures():\n'
                                                         '    """TC-TSG2-0069: a run total someone typed still means '
                                                         'the whole run: ₹6,890 at 2 lots banks at 11:01\n'
                                                         '    (net ₹6,475.32), ₹7,020 at 12:01 (net ₹6,605.38), and 0 '
                                                         'turns the bank off (no MTM_BANK exit)."""\n'
                                                         '    with Day() as day:\n'
                                                         '        a = day.run({**QUIET, "legs": legs(2), '
                                                         '"mtm_bank_target": 6890})\n'
                                                         '        assert bank_times(day, a) == ["11:01"] and '
                                                         'a["summary"]["net_pnl"] == 6475.32, rows(day, a)\n'
                                                         '        b = day.run({**QUIET, "legs": legs(2), '
                                                         '"mtm_bank_target": 7020})\n'
                                                         '        assert rows(day, b) == BANKED_2_LOTS and '
                                                         'b["summary"]["net_pnl"] == 6605.38, rows(day, b)\n'
                                                         '        off = day.run({**QUIET, "legs": legs(2), '
                                                         '"mtm_bank_target": 0})\n'
                                                         '        assert bank_times(day, off) == [] and rows(day, off) '
                                                         '== OLD_2_LOTS_35000, rows(day, off)\n'
                                                         '\n'
                                                         '\n'
                                                         'def test_tc_tsg2_0070_same_trades_at_any_lots():\n'
                                                         '    """TC-TSG2-0070: with the bank per lot, runs at 1, 2, 3, '
                                                         '5 and 10 lots take the same trades: same\n'
                                                         '    contracts, minutes, prices and exit reasons, and a gross '
                                                         'that is the 10-lot gross × lots ÷ 10."""\n'
                                                         '    with Day() as day:\n'
                                                         '        shape = lambda r: [x[:2] + x[3:8] for x in rows(day, '
                                                         'r)]            # noqa: E731  lots and money left out\n'
                                                         '        base = day.run(dict(QUIET))\n'
                                                         '        for n in (1, 2, 3, 5, 10):\n'
                                                         '            r = day.run({**QUIET, "legs": legs(n)})\n'
                                                         '            assert shape(r) == shape(base), (n, rows(day, '
                                                         'r))\n'
                                                         '            assert r["summary"]["gross_pnl"] == '
                                                         'round(35100.0 * n / 10, 2), (n, r["summary"]["gross_pnl"])\n'
                                                         '            assert '
                                                         'r["summary"]["diag_tsg"]["mtm_bank_target"] == 3500.0 * n\n'
                                                         '\n'
                                                         '\n'
                                                         'def test_tc_tsg2_0071_per_lot_wins_and_zero_is_off():\n'
                                                         '    """TC-TSG2-0071: a per-lot figure wins over a run total '
                                                         'sent with it (₹3,445 a lot at 2 lots banks at\n'
                                                         '    11:01 although the total says ₹35,000); per lot 0 is off '
                                                         'even with a total; a blank per lot counts as\n'
                                                         '    absent (the total decides); TSG_V1 takes the per-lot key '
                                                         'too and is off by default."""\n'
                                                         '    with Day() as day:\n'
                                                         '        a = day.run({**QUIET, "legs": legs(2), '
                                                         '"mtm_bank_per_lot": 3445, "mtm_bank_target": 35000})\n'
                                                         '        assert bank_times(day, a) == ["11:01"] and '
                                                         'a["summary"]["diag_tsg"]["mtm_bank_target"] == 6890.0\n'
                                                         '        off = day.run({**QUIET, "legs": legs(2), '
                                                         '"mtm_bank_per_lot": 0, "mtm_bank_target": 7020})\n'
                                                         '        assert bank_times(day, off) == [], rows(day, off)\n'
                                                         '        blank = day.run({**QUIET, "legs": legs(2), '
                                                         '"mtm_bank_per_lot": "", "mtm_bank_target": 7020})\n'
                                                         '        assert rows(day, blank) == BANKED_2_LOTS, rows(day, '
                                                         'blank)\n'
                                                         '        v1 = {**OLD_SAVED, "legs": legs(2)}\n'
                                                         '        v1.pop("mtm_bank_target")\n'
                                                         '        assert bank_times(day, day.run(v1, "TSG_V1")) == []\n'
                                                         '        assert bank_times(day, day.run({**v1, '
                                                         '"mtm_bank_per_lot": 3500}, "TSG_V1")) == ["12:01"]\n'
                                                         '\n'
                                                         '\n'
                                                         'def test_tc_tsg2_0072_bank_follows_the_days_lots():\n'
                                                         '    """TC-TSG2-0072: the bank follows the lots the day '
                                                         'really trades. With every day doubled (DTE × lots)\n'
                                                         '    a 1-lot run trades 2 lots and banks at ₹7,000, row for '
                                                         'row the 2-lot run; the old run total (₹3,500\n'
                                                         '    for the run) does not follow and banks the doubled day '
                                                         'at 11:01."""\n'
                                                         '    with Day() as day:\n'
                                                         '        all2 = ",".join(f"{i}:2" for i in range(0, 8))\n'
                                                         '        r = day.run({**QUIET, "legs": legs(1), '
                                                         '"dte_lot_mult": all2})\n'
                                                         '        assert r["summary"]["diag_tsg"]["dte_scaled_days"] '
                                                         '== 1, r["summary"]["diag_tsg"]\n'
                                                         '        assert rows(day, r) == BANKED_2_LOTS, rows(day, r)\n'
                                                         '        old = day.run({**QUIET, "legs": legs(1), '
                                                         '"dte_lot_mult": all2, "mtm_bank_target": 3500})\n'
                                                         '        assert bank_times(day, old) == ["11:01"], rows(day, '
                                                         'old)\n'
                                                         '\n'
                                                         '\n'
                                                         'def '
                                                         'test_tc_tsg2_0073_live_settings_replay_with_live_bank():\n'
                                                         '    """TC-TSG2-0073: live\'s own settings '
                                                         "(strategy_loader's TSG_V2 defaults, ₹3,500 a lot) at 2 lots, "
                                                         'taken\n'
                                                         '    through the parity translation the evening replay uses, '
                                                         'bank at ₹7,000 as live does, and at 4,000 a\n'
                                                         "    lot (₹8,000) not at all on this day. The runner's "
                                                         'default and live\'s default are the same figure."""\n'
                                                         '    import json\n'
                                                         '    from app.config.strategy_loader import '
                                                         'DEFAULT_STRATEGY_CONFIGS\n'
                                                         '    from app.parity.parity_core import to_runner_config\n'
                                                         '    live = '
                                                         'json.loads(json.dumps(DEFAULT_STRATEGY_CONFIGS["TSG_V2"]))\n'
                                                         '    assert TSG_V2_BT_DEFAULTS["mtm_bank_per_lot"] == '
                                                         'live["mtm_bank_per_lot"] == 3500\n'
                                                         '    with Day() as day:\n'
                                                         '        cfg, _notes = to_runner_config("TSG_V2", {**live, '
                                                         '"lots": 2, **QUIET}, day.d)\n'
                                                         '        assert "mtm_bank_target" not in cfg and '
                                                         'cfg["mtm_bank_per_lot"] == 3500\n'
                                                         '        r = day.run(cfg)\n'
                                                         '        assert rows(day, r) == BANKED_2_LOTS, rows(day, r)\n'
                                                         '        cfg4, _ = to_runner_config("TSG_V2", {**live, '
                                                         '"lots": 2, "mtm_bank_per_lot": 4000, **QUIET}, day.d)\n'
                                                         '        assert bank_times(day, day.run(cfg4)) == []\n'
                                                         '\n'
                                                         '\n'
                                                         'if __name__ == "__main__":\n'
                                                         '    fails = 0\n'
                                                         '    for name, fn in sorted(globals().items()):\n'
                                                         '        if name.startswith("test_") and callable(fn):\n'
                                                         '            try:\n'
                                                         '                fn()\n'
                                                         '                print("  PASS ", name)\n'
                                                         '            except Exception as e:\n'
                                                         '                fails += 1\n'
                                                         '                print("  FAIL ", name, type(e).__name__, '
                                                         'str(e)[:600])\n'
                                                         '    print(f"\\n{\'ALL PASS\' if not fails else f\'{fails} '
                                                         'FAILED\'}")\n'
                                                         '    sys.exit(1 if fails else 0)\n',
 'frontend/src/pages/backtest/tsgBankPerLot.js': '// frontend/src/pages/backtest/tsgBankPerLot.js\n'
                                                 '// ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225, TD-304) Tigris / '
                                                 'Tigris 2 backtest: the profit bank is entered\n'
                                                 "// PER LOT, as live's Settings field is (mtm_bank_per_lot × the "
                                                 "day's lots). It was one rupee figure for the\n"
                                                 "// whole run: ₹35,000 was right at the Edition's 10 lots and 5× too "
                                                 'far at 2 lots. Pure helpers, no React:\n'
                                                 '// the Backtest form and the run chips use them, and node tests them '
                                                 '(frontend/scripts/test_tsg_bank_per_lot.mjs).\n'
                                                 '\n'
                                                 'export const TSG2_BANK_PER_LOT = 3500;      // Tigris 2 Edition: '
                                                 "₹3,500 a lot (= live's default)\n"
                                                 'const TSG2_EDITION_TOTALS = [35000];        // the run total the old '
                                                 'form filled in for Tigris 2, whatever the lots\n'
                                                 '\n'
                                                 '/** The lots the per-lot figures multiply by: the largest SELL leg '
                                                 "(the runner's _tsg_sell_lots). */\n"
                                                 'export function tsgSellLots(legs) {\n'
                                                 '  return Math.max(0, ...(Array.isArray(legs) ? legs : [])\n'
                                                 '    .filter((l) => l && l.action === "SELL").map((l) => '
                                                 'Number(l.lots) || 0));\n'
                                                 '}\n'
                                                 '\n'
                                                 '/**\n'
                                                 ' * The form\'s "Bank target ₹ per lot" from what the browser saved.\n'
                                                 ' *   saved.bankPerLot present → that.\n'
                                                 ' *   saved.bankTarget (a form saved before this change, a run '
                                                 'total):\n'
                                                 " *     Tigris 2's untouched Edition figure (₹35,000) → ₹3,500 a lot "
                                                 'at ANY saved lots: the user never chose\n'
                                                 " *       ₹17,500 a lot for a 2-lot run, the form's default simply "
                                                 'did not follow the lots (DEF-225);\n'
                                                 ' *     any other figure → total ÷ the saved SELL lots (₹7,000 typed '
                                                 'for 2 lots → ₹3,500), whole rupees.\n'
                                                 " *   neither → `fallback` (the strategy's form default).\n"
                                                 ' */\n'
                                                 'export function tsgBankLotFromSaved(saved, sid, fallbackLegs, '
                                                 'fallback = 0) {\n'
                                                 '  const s = saved && typeof saved === "object" && '
                                                 '!Array.isArray(saved) ? saved : {};\n'
                                                 '  if (s.bankPerLot != null && s.bankPerLot !== "") return '
                                                 'Math.abs(Number(s.bankPerLot)) || 0;\n'
                                                 '  if (s.bankTarget == null || s.bankTarget === "") return fallback;\n'
                                                 '  const total = Math.abs(Number(s.bankTarget)) || 0;\n'
                                                 '  if (total === 0) return 0;\n'
                                                 '  if (sid === "TSG_V2" && TSG2_EDITION_TOTALS.includes(total)) '
                                                 'return TSG2_BANK_PER_LOT;\n'
                                                 '  const n = tsgSellLots(Array.isArray(s.legs) && s.legs.length === 4 '
                                                 '? s.legs : fallbackLegs);\n'
                                                 '  return n > 0 ? Math.round(total / n) : 0;\n'
                                                 '}\n'
                                                 '\n'
                                                 '/** "₹3500/lot" for a run that carries the bank per lot, "₹35000" '
                                                 "for an older run's total, null when off. */\n"
                                                 'export function tsgBankText(cfg) {\n'
                                                 '  const c = cfg || {};\n'
                                                 '  const pl = c.mtm_bank_per_lot;\n'
                                                 '  if (pl != null && pl !== "") return Number(pl) > 0 ? `₹${pl}/lot` '
                                                 ": null;   // per lot wins, 0 = off (the runner's rule)\n"
                                                 '  return Number(c.mtm_bank_target) > 0 ? `₹${c.mtm_bank_target}` : '
                                                 'null;\n'
                                                 '}\n'
                                                 '\n'
                                                 "/** The form's field label: the total the per-lot figure comes to at "
                                                 "the legs' SELL lots. */\n"
                                                 'export function tsgBankFieldLabel(perLot, legs) {\n'
                                                 '  const pl = Math.abs(Number(perLot) || 0);\n'
                                                 '  const n = tsgSellLots(legs);\n'
                                                 '  return `Bank target ₹ per lot (0 = off)${pl > 0 && n > 0 ? ` → '
                                                 '₹${(pl * n).toLocaleString("en-IN")} @ ${n}L` : ""}`;\n'
                                                 '}\n',
 'frontend/scripts/test_tsg_bank_per_lot.mjs': '// frontend/scripts/test_tsg_bank_per_lot.mjs — ── '
                                               'TSG2_BANK_PER_LOT_20261219 ── TC-TSG2-0074…0080 (DEF-225, TD-304)\n'
                                               '// The Backtest form takes the Tigris / Tigris 2 profit bank PER LOT, '
                                               "as live's Settings field does, and sends\n"
                                               '// the runner mtm_bank_per_lot. A form the browser saved with a run '
                                               'total is converted once.\n'
                                               '//   node frontend/scripts/test_tsg_bank_per_lot.mjs\n'
                                               '// The helpers need nothing installed; the last case compiles the two '
                                               'edited pages and is skipped with a note\n'
                                               '// where frontend/node_modules (esbuild) is absent.\n'
                                               'import { readFileSync, writeFileSync, mkdtempSync, rmSync } from '
                                               '"node:fs";\n'
                                               'import { createRequire } from "node:module";\n'
                                               'import { tmpdir } from "node:os";\n'
                                               'import { join, dirname } from "node:path";\n'
                                               'import { fileURLToPath, pathToFileURL } from "node:url";\n'
                                               '\n'
                                               'const HERE = dirname(fileURLToPath(import.meta.url));\n'
                                               'const SRC = join(HERE, "..", "src", "pages");\n'
                                               'const tmp = mkdtempSync(join(tmpdir(), "tsgbank_"));\n'
                                               'writeFileSync(join(tmp, "m.mjs"), readFileSync(join(SRC, "backtest", '
                                               '"tsgBankPerLot.js"), "utf8"));\n'
                                               'const { tsgBankLotFromSaved: F, tsgBankText: T, tsgBankFieldLabel: L, '
                                               'tsgSellLots: N, TSG2_BANK_PER_LOT } =\n'
                                               '  await import(pathToFileURL(join(tmp, "m.mjs")).href);\n'
                                               'rmSync(tmp, { recursive: true, force: true });\n'
                                               '\n'
                                               'let fails = 0, ok = 0;\n'
                                               'const check = (name, got, want) => {\n'
                                               '  const g = JSON.stringify(got), w = JSON.stringify(want);\n'
                                               '  if (g === w) { ok++; console.log("  PASS  " + name); }\n'
                                               '  else { fails++; console.log("  FAIL  " + name + "  [got " + g + ", '
                                               'want " + w + "]"); }\n'
                                               '};\n'
                                               'const legs = (n, wing = n) => [\n'
                                               '  { id: "L1", action: "SELL", opt_type: "CE", lots: n, premium_max: '
                                               '120 },\n'
                                               '  { id: "L2", action: "SELL", opt_type: "PE", lots: n, premium_max: '
                                               '120 },\n'
                                               '  { id: "L3", action: "BUY", opt_type: "CE", lots: wing, premium_max: '
                                               '5 },\n'
                                               '  { id: "L4", action: "BUY", opt_type: "PE", lots: wing, premium_max: '
                                               '5 },\n'
                                               '];\n'
                                               'const V2 = (saved) => F(saved, "TSG_V2", legs(10), '
                                               'TSG2_BANK_PER_LOT);\n'
                                               'const V1 = (saved) => F(saved, "TSG_V1", legs(1), 0);\n'
                                               '\n'
                                               'check("TC-TSG2-0074 nothing saved → Tigris 2 starts at ₹3,500 a lot, '
                                               'Tigris at 0 (off); junk in storage the same",\n'
                                               '  [V2({}), V2(null), V2([1, 2]), V2("x"), V1({}), V1(null), '
                                               'TSG2_BANK_PER_LOT], [3500, 3500, 3500, 3500, 0, 0, 3500]);\n'
                                               '\n'
                                               'check("TC-TSG2-0075 a Tigris 2 form saved with the old Edition total '
                                               '₹35,000 becomes ₹3,500 a lot at 2, 3, 5 and 10 saved lots (never '
                                               '₹17,500 a lot)",\n'
                                               '  [2, 3, 5, 10].map((n) => V2({ bankTarget: 35000, legs: legs(n) })), '
                                               '[3500, 3500, 3500, 3500]);\n'
                                               '\n'
                                               'check("TC-TSG2-0076 any other saved total is divided by the saved SELL '
                                               'lots, whole rupees: ₹7,000 at 2 lots → 3,500; ₹45,000 at 10 → 4,500; '
                                               '₹10,000 at 3 → 3,333; ₹20,000 with 5 SELL and 10 wing lots → 4,000; no '
                                               "saved legs → the form's 10 lots; Tigris ₹35,000 at 5 lots → 7,000; 0 "
                                               'stays off",\n'
                                               '  [V2({ bankTarget: 7000, legs: legs(2) }), V2({ bankTarget: 45000, '
                                               'legs: legs(10) }), V2({ bankTarget: 10000, legs: legs(3) }),\n'
                                               '   V2({ bankTarget: 20000, legs: legs(5, 10) }), V2({ bankTarget: '
                                               '30000 }), V1({ bankTarget: 35000, legs: legs(5) }),\n'
                                               '   V2({ bankTarget: 0, legs: legs(2) }), V2({ bankTarget: -7000, legs: '
                                               'legs(2) }), V2({ bankTarget: 7000, legs: legs(0) })],\n'
                                               '  [3500, 4500, 3333, 4000, 3000, 7000, 0, 3500, 0]);\n'
                                               '\n'
                                               'check("TC-TSG2-0077 a per-lot figure already saved is kept as it is, '
                                               'also 0 and beside an old total; a blank one counts as not saved",\n'
                                               '  [V2({ bankPerLot: 4000, bankTarget: 35000, legs: legs(2) }), V2({ '
                                               'bankPerLot: 0, bankTarget: 35000 }), V2({ bankPerLot: 2750 }),\n'
                                               '   V2({ bankPerLot: "", bankTarget: 7000, legs: legs(2) }), V1({ '
                                               'bankPerLot: 1200 })],\n'
                                               '  [4000, 0, 2750, 3500, 1200]);\n'
                                               '\n'
                                               'check("TC-TSG2-0078 the run chips: a run with the bank per lot reads '
                                               '₹3500/lot, an older run its total ₹35000, off reads nothing; per lot 0 '
                                               'is off even beside a total",\n'
                                               '  [T({ mtm_bank_per_lot: 3500 }), T({ mtm_bank_target: 35000 }), T({ '
                                               'mtm_bank_per_lot: 3500, mtm_bank_target: 35000 }),\n'
                                               '   T({ mtm_bank_per_lot: 0, mtm_bank_target: 35000 }), T({ '
                                               'mtm_bank_target: 0 }), T({}), T(null), T({ mtm_bank_per_lot: "", '
                                               'mtm_bank_target: 7000 })],\n'
                                               '  ["₹3500/lot", "₹35000", "₹3500/lot", null, null, null, null, '
                                               '"₹7000"]);\n'
                                               '\n'
                                               'check("TC-TSG2-0079 the field\'s label shows what the per-lot figure '
                                               "comes to at the legs' SELL lots (₹3,500 → ₹7,000 @ 2L, ₹35,000 @ 10L), "
                                               'and no total when off",\n'
                                               '  [L(3500, legs(2)), L(3500, legs(10)), L(3500, legs(5, 10)), L(0, '
                                               'legs(2)), L(3500, legs(0)), N(legs(3)), N(null)],\n'
                                               '  ["Bank target ₹ per lot (0 = off) → ₹7,000 @ 2L", "Bank target ₹ per '
                                               'lot (0 = off) → ₹35,000 @ 10L",\n'
                                               '   "Bank target ₹ per lot (0 = off) → ₹17,500 @ 5L", "Bank target ₹ '
                                               'per lot (0 = off)", "Bank target ₹ per lot (0 = off)", 3, 0]);\n'
                                               '\n'
                                               '// TC-TSG2-0080: the pages themselves\n'
                                               'const bt = readFileSync(join(SRC, "Backtest.jsx"), "utf8");\n'
                                               'const rc = readFileSync(join(SRC, "backtest", "RunComparison.jsx"), '
                                               '"utf8");\n'
                                               'const v2def = bt.slice(bt.indexOf("  TSG_V2: { entryTime"), '
                                               'bt.indexOf("const tsgLsKey"));\n'
                                               'let built = "esbuild not installed here: compile not checked";\n'
                                               'try {\n'
                                               '  const esbuild = createRequire(join(HERE, "..", '
                                               '"package.json"))("esbuild");\n'
                                               '  for (const src of [bt, rc]) esbuild.transformSync(src, { loader: '
                                               '"jsx" });\n'
                                               '  built = "compiled";\n'
                                               '} catch (e) {\n'
                                               '  if (e && e.code !== "MODULE_NOT_FOUND") built = "COMPILE ERROR " + '
                                               'String(e.message || e).slice(0, 300);\n'
                                               '}\n'
                                               'console.log("        (" + built + ")");\n'
                                               'check("TC-TSG2-0080 the Backtest form sends the runner '
                                               'mtm_bank_per_lot and no run-total key, saves bankPerLot, starts Tigris '
                                               '2 at 3,500 a lot, converts a saved total when the form loads and when '
                                               'the strategy changes, and both pages still compile",\n'
                                               '  [bt.includes("mtm_bank_per_lot: Math.abs(Number(tsgBankLot)) || '
                                               '0,"), /mtm_bank_target\\s*:/.test(bt), bt.includes("bankPerLot: '
                                               'tsgBankLot,"),\n'
                                               '   v2def.includes("bankPerLot: 3500,") && '
                                               '!v2def.includes("bankTarget"), (bt.match(/tsgBankLotFromSaved\\(/g) || '
                                               '[]).length,\n'
                                               '   bt.includes("tsgBankTarget"), rc.includes("tsgBankText(r.config)"), '
                                               '!built.startsWith("COMPILE ERROR")],\n'
                                               '  [true, false, true, true, 2, false, true, true]);\n'
                                               '\n'
                                               'console.log(`\\n${ok} passed, ${fails} failed`);\n'
                                               'process.exit(fails ? 1 : 0);\n'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_tsg2_bank_per_lot.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["backend/app/backtest/tsg", "backend/app/config/test_tsg_v2_ed11_config.py", "backend/app/config/test_tsg_v2_ed2_config.py",
         "backend/app/engine/tsg/test_tsg_sl_per_lot.py", "backend/app/backtest/engine/test_lot_comp_runners.py",
         "backend/app/trust/test_trust_tsg2.py", "backend/app/trust/test_trust_edition.py", "backend/app/parity/test_parity.py",
         "frontend/scripts/test_tsg_bank_per_lot.mjs"]
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w", encoding="utf-8").write(s)
def repo_map():
    for gen, a_ in (("scripts/gen_repo_map.py", []), ("scripts/regression/master_suite.py", ["refresh"])):
        g = os.path.join(repo, gen)
        if os.path.exists(g):
            r = subprocess.run([sys.executable, g] + a_, cwd=repo, capture_output=True, text=True)
            if r.returncode: print(f"  !! {gen} {' '.join(a_)} failed - pre-commit will refresh it")
def applied(cur, rel): return all(nw in cur for _, nw in EDITS[rel])
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if not os.path.exists(p): continue
            cur, bak = rd(p), p + ".bak-" + FENCE
            if not applied(cur, rel):
                if os.path.exists(bak): print("  not applied here, backup left:", os.path.relpath(bak, repo))
                continue
            back = cur                     # take out exactly what was put in: a later edit elsewhere in the file stays
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw, old)
            wr(p, back); n += 1
            if os.path.exists(bak): os.remove(bak)
    for rel, body in NEW.items():
        for p in copies(rel):
            if not os.path.exists(p): continue
            if rd(p) != body: print("  changed since apply, left as is:", os.path.relpath(p, repo)); continue
            os.remove(p); n += 1
    repo_map(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
plan = []
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{os.path.relpath(p, repo)} missing")
        cur = rd(p)
        if applied(cur, rel): print("  already applied:", os.path.relpath(p, repo)); continue
        if FENCE in cur: die(f"{os.path.relpath(p, repo)} carries {FENCE} but not this change: half applied or edited; --rollback first")
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old) != 1: die(f"{os.path.relpath(p, repo)}: expected 1 match, found {new.count(old)}: {old[:80]!r}")
            new = new.replace(old, nw)
        plan.append((p, cur, new))
for rel, body in NEW.items():
    for p in copies(rel):
        if os.path.exists(p) and rd(p) == body: print("  already applied:", os.path.relpath(p, repo)); continue
        if os.path.exists(p): die(f"{os.path.relpath(p, repo)} exists with other content")
        plan.append((p, None, body))
if not plan: print("ok already applied"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [os.path.relpath(p, repo) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
def _term(*_): raise KeyboardInterrupt   # a kill (SIGTERM) restores like Ctrl-C
signal.signal(signal.SIGTERM, _term)
done = []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    repo_map()
try:
    for p, cur, new in plan:
        if cur is not None: wr(p + ".bak-" + FENCE, cur)
        done.append((p, cur)); wr(p, new)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
    for p, cur, new in plan:               # the runner and the new suite still compile
        if p.endswith(".py"): compile(new, p, "exec")
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="tsg2_bank_per_lot_")
    env = dict(os.environ, HOME=home, TMPDIR=home)
    try:
        r = subprocess.run([sys.executable, rs] + TESTS, cwd=repo, env=env, capture_output=True, text=True)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode or "No such file" in r.stdout:
        print(r.stdout[-3000:])
        undo(); die("suites failed - restored")
print(f"ok {FENCE} applied. Commit the files listed above and this script. Backtest only: it ships with the next release; "
      "nothing to deploy. A Tigris 2 run made before this keeps its own numbers; run it again to get the per-lot bank.")
