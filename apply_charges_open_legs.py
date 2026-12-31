#!/usr/bin/env python3
# apply_charges_open_legs.py — fence CHARGES_OPEN_LEGS_20261231 (TD-433, DEF-418)
# 31 Dec 2026, from comparing Dhivakar's VPS with Zerodha's own P&L file. 1) The Fleet Monitor's Day summary (website and app) says what the
# entries of the legs still open have already cost: Zerodha bills them at once, "Charges" counts a leg when it closes. 2) Stamp duty is on the
# purchase: for a sold option that is the exit, not the entry (paise per trade; stored trades keep their figure). No entry, exit, order or
# setting is changed. The website needs its own deploy. Run: python3 apply_charges_open_legs.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'CHARGES_OPEN_LEGS_20261231'
PARENTS = {'backend/app/trading/zerodha_charges_calc.py': 'SNX_V1_20261228', 'backend/app/backtest/charges/charges_model.py': 'SNX_V1_20261228', 'backend/app/db/paper_trades_repo.py': 'LIVE_TRADES_TABLE_20261229', 'frontend/src/pages/PaperTrades.jsx': 'SNX_V1_20261228', 'backend/app/backtest/charges/test_charges_model.py': 'SNX_V1_20261228', 'backend/app/db/test_paper_charges_direction.py': 'PAPER_STT_SIDE_20261121', 'backend/app/backtest/fib/test_fib_runner.py': 'FIB_RULES_20261225', 'backend/app/backtest/tsg/test_tsg_v2_bank_per_lot.py': 'TSG2_BANK_PER_LOT_20261219', 'monitor_server/store.py': 'SENSEX_TICKER_20261230', 'monitor_server/day_analytics.py': 'UI_CHECK_20261228', 'monitor_server/server.py': 'UI_FLEET_20261225', 'monitor_server/pages.py': 'SENSEX_TICKER_20261230', 'monitor_server/app_fleet.py': 'UI_FLEET_20261225', 'frontend/src/pages/FleetDay.jsx': 'UI_FLEET_20261225', 'monitor_server/test_app_fleet.py': 'BB3_LIVE_20261229'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_charges_open_legs.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/backtest/charges/test_charges_model.py', 'backend/app/backtest/fib/test_fib_runner.py', 'backend/app/backtest/tsg/test_tsg_v2_bank_per_lot.py', 'backend/app/db/test_paper_charges_direction.py', 'monitor_server/test_app_fleet.py', 'monitor_server/test_monitor_server.py', 'monitor_server/test_ui_fleet.py', 'frontend/scripts/test_group_trades.mjs']
EDITS = {
    'backend/app/trading/zerodha_charges_calc.py': [
        ('    stamp_duty       = STAMP_RATE    * buy_value\n',
         '    stamp_duty       = STAMP_RATE    * (sell_value if direction == SHORT else buy_value)   # ── CHARGES_OPEN_LEGS_20261231 ── (DEF-418) on the purchase: a seller buys at the exit\n'),
        ('  Exchange / SEBI / stamp / GST are turnover-based and unaffected by direction.\n',
         '  Exchange / SEBI / GST are turnover-based and unaffected by direction; stamp duty is on the BUY leg (SHORT: exit_price).\n'),
    ],
    'backend/app/backtest/charges/charges_model.py': [
        ('    stamp_duty     = STAMP    * buy_val\n',
         '    stamp_duty     = STAMP    * (sell_val if direction == SHORT else buy_val)   # ── CHARGES_OPEN_LEGS_20261231 ── (DEF-418) on the purchase: a seller buys at the exit\n'),
        ('# Exchange / SEBI / stamp / GST are turnover-based and direction-neutral.\n',
         '# Exchange / SEBI / GST are turnover-based and direction-neutral; stamp duty is on the BUY leg (SHORT: EXIT price).\n'),
    ],
    'backend/app/db/paper_trades_repo.py': [
        ("        # paper row since at least 22 Sep 2026). Stamp duty stays on the entry\n        # leg, the backtest charges_model's convention, so paper and backtest\n        # charges still agree to the paisa.\n",
         "        # paper row since at least 22 Sep 2026). Stamp duty is on the purchase\n        # (CHARGES_OPEN_LEGS_20261231, DEF-418), here and in the backtest's\n        # charges_model, so paper and backtest charges agree to the paisa.\n"),
    ],
    'backend/app/db/paper_trades_reconcile.py': [
        ('        stamp_duty       = 0.00003  * buy_value\n',
         '        stamp_duty       = 0.00003  * (sell_value if trade_direction == "SHORT" else buy_value)   # ── CHARGES_OPEN_LEGS_20261231 ── (DEF-418)\n'),
    ],
    'frontend/src/pages/PaperTrades.jsx': [
        ('  const stampDuty      = ZCHARGES.STAMP    * buyVal;\n',
         '  const stampDuty      = ZCHARGES.STAMP    * (direction === "SHORT" ? sellVal : buyVal);   // ── CHARGES_OPEN_LEGS_20261231 ── (DEF-418) on the purchase\n'),
        ('   Exchange / SEBI / stamp / GST are turnover-based and direction-neutral.\n',
         '   Exchange / SEBI / GST are turnover-based and direction-neutral; stamp duty is on the BUY leg (SHORT: exit_price).\n'),
    ],
    'backend/app/backtest/charges/test_charges_model.py': [
        ('row(short) == (40.0, 153.71, 81.89, 0.23, 3.07, 21.98, 300.88)',
         'row(short) == (40.0, 153.71, 81.89, 0.23, 3.84, 21.98, 301.65)'),
    ],
    'backend/app/db/test_paper_charges_direction.py': [
        ('def test_tc_pchg_0006_27oct_tsg_case():\n',
         'def test_tc_pchg_0007_stamp_duty_on_the_purchase():   # ── CHARGES_OPEN_LEGS_20261231 ── (DEF-418)\n    _open("g", 118.40, "SHORT")\n    assert _close("g", 253.50)["stamp_duty"] == pytest.approx(0.00003 * 253.50 * QTY, abs=0.01)   # sold first: bought back at the exit\n    _open("h", 118.40, "LONG")\n    assert _close("h", 253.50)["stamp_duty"] == pytest.approx(0.00003 * 118.40 * QTY, abs=0.01)\n\n\ndef test_tc_pchg_0006_27oct_tsg_case():\n'),
    ],
    'backend/app/backtest/fib/test_fib_runner.py': [
        ('Its stamp duty is on the first price, sold or bought.',
         'Stamp duty is on the purchase: the second price when it was sold first (CHARGES_OPEN_LEGS_20261231).'),
        ('+ .00003 * first * q, 2)',
         '+ .00003 * (last if sold_first else first) * q, 2)'),
    ],
    'backend/app/backtest/tsg/test_tsg_v2_bank_per_lot.py': [
        ('# (tag, contract, lots, in, entry, out, exit, reason, gross, charges, net), v12.0.101\'s runner\nOLD_10_LOTS = [\n    ("L1", "24100CE", 10, "09:16", 115.0, "12:01", 88.0, "MTM_BANK", 17550.0, 217.04, 17332.96),\n    ("L1#1", "24150CE", 10, "12:02", 100.0, "15:29", 100.0, "EOD", 0.0, 201.31, -201.31),\n    ("L2", "23850PE", 10, "09:16", 115.0, "12:01", 88.0, "MTM_BANK", 17550.0, 217.04, 17332.96),\n    ("L2#1", "23800PE", 10, "12:02", 100.0, "15:29", 100.0, "EOD", 0.0, 201.31, -201.31),\n    ("L3", "24750CE", 10, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 51.82, -51.82),\n    ("L4", "23200PE", 10, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 51.82, -51.82),\n]\nOLD_2_LOTS_35000 = [          # the defect: 2 lots under the ₹35,000 run total never bank (₹17,500 a lot)\n    ("L1", "24100CE", 2, "09:16", 115.0, "15:29", 88.0, "EOD", 3510.0, 81.17, 3428.83),\n    ("L2", "23850PE", 2, "09:16", 115.0, "15:29", 88.0, "EOD", 3510.0, 81.17, 3428.83),\n    ("L3", "24750CE", 2, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 48.12, -48.12),\n    ("L4", "23200PE", 2, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 48.12, -48.12),\n]\nBANKED_2_LOTS = [             # 2 lots banking once the basket is up ₹7,020 (v12.0.101 with a ₹7,020 run total)\n    ("L1", "24100CE", 2, "09:16", 115.0, "12:01", 88.0, "MTM_BANK", 3510.0, 81.17, 3428.83),\n    ("L1#1", "24150CE", 2, "12:02", 100.0, "15:29", 100.0, "EOD", 0.0, 78.02, -78.02),\n    ("L2", "23850PE", 2, "09:16", 115.0, "12:01", 88.0, "MTM_BANK", 3510.0, 81.17, 3428.83),\n    ("L2#1", "23800PE", 2, "12:02", 100.0, "15:29", 100.0, "EOD", 0.0, 78.02, -78.02),\n    ("L3", "24750CE", 2, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 48.12, -48.12),\n    ("L4", "23200PE", 2, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 48.12, -48.12),\n]\n# a run as v12.0.101 stored it: the Edition 2 rules with the bank as a run total, no per-lot key\nOLD_SAVED = {k: v for k, v in TSG_V2_BT_DEFAULTS.items() if k != "mtm_bank_per_lot"}\nOLD_SAVED.update(QUIET, mtm_bank_target=35000)\n\n\ndef bank_times(day, r):\n    return sorted({day.hm(t.exit_ts) for t in r["trades"] if t.exit_reason == "MTM_BANK"})\n\n\ndef test_tc_tsg2_0066_two_lots_bank_at_7000():\n    """TC-TSG2-0066: a Tigris 2 run at 2 lots with nothing typed for the bank banks at ₹7,000 (₹3,500 × 2):\n    not at 11:01 with the basket up ₹6,890, at 12:01 with it up ₹7,020; the shorts are re-sold at 12:02.\n    Net ₹6,605.38 (it was ₹6,761.42 with no bank at all, the target standing at ₹35,000)."""\n    with Day() as day:\n        r = day.run({**QUIET, "legs": legs(2)})\n        assert bank_times(day, r) == ["12:01"], rows(day, r)\n        assert rows(day, r) == BANKED_2_LOTS, rows(day, r)\n        s = r["summary"]\n        assert (s["net_pnl"], s["gross_pnl"], s["total_charges"]) == (6605.38, 7020.0, 414.62), s\n        dg = s["diag_tsg"]\n        assert (dg["mtm_bank_per_lot"], dg["mtm_bank_target"], dg["bank_events"]) == (3500.0, 7000.0, 1), dg\n        assert r["config"]["mtm_bank_per_lot"] == 3500 and "mtm_bank_target" not in r["config"], r["config"]\n\n\ndef test_tc_tsg2_0067_ten_lot_edition_run_unchanged():\n    """TC-TSG2-0067: the 10-lot Edition 2 run is the same to the paisa as before the change: every leg\'s\n    contract, minute, price, charges and net, and the run\'s net ₹34,159.66. The bank stands at ₹35,000."""\n    with Day() as day:\n        r = day.run(dict(QUIET))\n        assert rows(day, r) == OLD_10_LOTS, rows(day, r)\n        s = r["summary"]\n        assert (s["net_pnl"], s["gross_pnl"], s["total_charges"]) == (34159.66, 35100.0, 940.34), s\n        assert s["diag_tsg"]["mtm_bank_target"] == 35000.0, s["diag_tsg"]\n        full = day.run({**TSG_V2_BT_DEFAULTS, **QUIET})        # the form sending every Edition value\n        assert rows(day, full) == OLD_10_LOTS and full["summary"]["net_pnl"] == 34159.66\n\n\ndef test_tc_tsg2_0068_old_saved_run_replays_the_same():\n    """TC-TSG2-0068: a config saved before the change (bank ₹35,000 as a run total, no per-lot key) replays\n    to the same rows: at 2 lots it still never banks (net ₹6,761.42), at 10 lots it banks at 12:01\n    (net ₹34,159.66). The run total it carries wins over the new default per lot."""\n    with Day() as day:\n        r2 = day.run({**OLD_SAVED, "legs": legs(2)})\n        assert rows(day, r2) == OLD_2_LOTS_35000 and r2["summary"]["net_pnl"] == 6761.42, rows(day, r2)\n        assert "mtm_bank_per_lot" not in r2["config"] and "mtm_bank_per_lot" not in r2["summary"]["diag_tsg"]\n        r10 = day.run(dict(OLD_SAVED))\n        assert rows(day, r10) == OLD_10_LOTS and r10["summary"]["net_pnl"] == 34159.66, rows(day, r10)\n        again = day.run(dict(r2["config"]))                    # the stored config of that replay, run again\n        assert rows(day, again) == OLD_2_LOTS_35000\n\n\ndef test_tc_tsg2_0069_old_run_total_other_figures():\n    """TC-TSG2-0069: a run total someone typed still means the whole run: ₹6,890 at 2 lots banks at 11:01\n    (net ₹6,475.32), ₹7,020 at 12:01 (net ₹6,605.38), and 0 turns the bank off (no MTM_BANK exit)."""\n    with Day() as day:\n        a = day.run({**QUIET, "legs": legs(2), "mtm_bank_target": 6890})\n        assert bank_times(day, a) == ["11:01"] and a["summary"]["net_pnl"] == 6475.32, rows(day, a)\n        b = day.run({**QUIET, "legs": legs(2), "mtm_bank_target": 7020})\n        assert rows(day, b) == BANKED_2_LOTS and b["summary"]["net_pnl"] == 6605.38, rows(day, b)\n',
         '# (tag, contract, lots, in, entry, out, exit, reason, gross, charges, net), v12.0.101\'s runner; charges with the stamp duty on the purchase (CHARGES_OPEN_LEGS_20261231)\nOLD_10_LOTS = [\n    ("L1", "24100CE", 10, "09:16", 115.0, "12:01", 88.0, "MTM_BANK", 17550.0, 216.52, 17333.48),\n    ("L1#1", "24150CE", 10, "12:02", 100.0, "15:29", 100.0, "EOD", 0.0, 201.31, -201.31),\n    ("L2", "23850PE", 10, "09:16", 115.0, "12:01", 88.0, "MTM_BANK", 17550.0, 216.52, 17333.48),\n    ("L2#1", "23800PE", 10, "12:02", 100.0, "15:29", 100.0, "EOD", 0.0, 201.31, -201.31),\n    ("L3", "24750CE", 10, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 51.82, -51.82),\n    ("L4", "23200PE", 10, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 51.82, -51.82),\n]\nOLD_2_LOTS_35000 = [          # the defect: 2 lots under the ₹35,000 run total never bank (₹17,500 a lot)\n    ("L1", "24100CE", 2, "09:16", 115.0, "15:29", 88.0, "EOD", 3510.0, 81.06, 3428.94),\n    ("L2", "23850PE", 2, "09:16", 115.0, "15:29", 88.0, "EOD", 3510.0, 81.06, 3428.94),\n    ("L3", "24750CE", 2, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 48.12, -48.12),\n    ("L4", "23200PE", 2, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 48.12, -48.12),\n]\nBANKED_2_LOTS = [             # 2 lots banking once the basket is up ₹7,020 (v12.0.101 with a ₹7,020 run total)\n    ("L1", "24100CE", 2, "09:16", 115.0, "12:01", 88.0, "MTM_BANK", 3510.0, 81.06, 3428.94),\n    ("L1#1", "24150CE", 2, "12:02", 100.0, "15:29", 100.0, "EOD", 0.0, 78.02, -78.02),\n    ("L2", "23850PE", 2, "09:16", 115.0, "12:01", 88.0, "MTM_BANK", 3510.0, 81.06, 3428.94),\n    ("L2#1", "23800PE", 2, "12:02", 100.0, "15:29", 100.0, "EOD", 0.0, 78.02, -78.02),\n    ("L3", "24750CE", 2, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 48.12, -48.12),\n    ("L4", "23200PE", 2, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 48.12, -48.12),\n]\n# a run as v12.0.101 stored it: the Edition 2 rules with the bank as a run total, no per-lot key\nOLD_SAVED = {k: v for k, v in TSG_V2_BT_DEFAULTS.items() if k != "mtm_bank_per_lot"}\nOLD_SAVED.update(QUIET, mtm_bank_target=35000)\n\n\ndef bank_times(day, r):\n    return sorted({day.hm(t.exit_ts) for t in r["trades"] if t.exit_reason == "MTM_BANK"})\n\n\ndef test_tc_tsg2_0066_two_lots_bank_at_7000():\n    """TC-TSG2-0066: a Tigris 2 run at 2 lots with nothing typed for the bank banks at ₹7,000 (₹3,500 × 2):\n    not at 11:01 with the basket up ₹6,890, at 12:01 with it up ₹7,020; the shorts are re-sold at 12:02.\n    Net ₹6,605.60 (it was ₹6,761.64 with no bank at all, the target standing at ₹35,000)."""\n    with Day() as day:\n        r = day.run({**QUIET, "legs": legs(2)})\n        assert bank_times(day, r) == ["12:01"], rows(day, r)\n        assert rows(day, r) == BANKED_2_LOTS, rows(day, r)\n        s = r["summary"]\n        assert (s["net_pnl"], s["gross_pnl"], s["total_charges"]) == (6605.6, 7020.0, 414.4), s\n        dg = s["diag_tsg"]\n        assert (dg["mtm_bank_per_lot"], dg["mtm_bank_target"], dg["bank_events"]) == (3500.0, 7000.0, 1), dg\n        assert r["config"]["mtm_bank_per_lot"] == 3500 and "mtm_bank_target" not in r["config"], r["config"]\n\n\ndef test_tc_tsg2_0067_ten_lot_edition_run_unchanged():\n    """TC-TSG2-0067: the 10-lot Edition 2 run is the same to the paisa as before the change: every leg\'s\n    contract, minute, price, charges and net, and the run\'s net ₹34,160.70. The bank stands at ₹35,000."""\n    with Day() as day:\n        r = day.run(dict(QUIET))\n        assert rows(day, r) == OLD_10_LOTS, rows(day, r)\n        s = r["summary"]\n        assert (s["net_pnl"], s["gross_pnl"], s["total_charges"]) == (34160.7, 35100.0, 939.3), s\n        assert s["diag_tsg"]["mtm_bank_target"] == 35000.0, s["diag_tsg"]\n        full = day.run({**TSG_V2_BT_DEFAULTS, **QUIET})        # the form sending every Edition value\n        assert rows(day, full) == OLD_10_LOTS and full["summary"]["net_pnl"] == 34160.7\n\n\ndef test_tc_tsg2_0068_old_saved_run_replays_the_same():\n    """TC-TSG2-0068: a config saved before the change (bank ₹35,000 as a run total, no per-lot key) replays\n    to the same rows: at 2 lots it still never banks (net ₹6,761.64), at 10 lots it banks at 12:01\n    (net ₹34,160.70). The run total it carries wins over the new default per lot."""\n    with Day() as day:\n        r2 = day.run({**OLD_SAVED, "legs": legs(2)})\n        assert rows(day, r2) == OLD_2_LOTS_35000 and r2["summary"]["net_pnl"] == 6761.64, rows(day, r2)\n        assert "mtm_bank_per_lot" not in r2["config"] and "mtm_bank_per_lot" not in r2["summary"]["diag_tsg"]\n        r10 = day.run(dict(OLD_SAVED))\n        assert rows(day, r10) == OLD_10_LOTS and r10["summary"]["net_pnl"] == 34160.7, rows(day, r10)\n        again = day.run(dict(r2["config"]))                    # the stored config of that replay, run again\n        assert rows(day, again) == OLD_2_LOTS_35000\n\n\ndef test_tc_tsg2_0069_old_run_total_other_figures():\n    """TC-TSG2-0069: a run total someone typed still means the whole run: ₹6,890 at 2 lots banks at 11:01\n    (net ₹6,475.54), ₹7,020 at 12:01 (net ₹6,605.60), and 0 turns the bank off (no MTM_BANK exit)."""\n    with Day() as day:\n        a = day.run({**QUIET, "legs": legs(2), "mtm_bank_target": 6890})\n        assert bank_times(day, a) == ["11:01"] and a["summary"]["net_pnl"] == 6475.54, rows(day, a)\n        b = day.run({**QUIET, "legs": legs(2), "mtm_bank_target": 7020})\n        assert rows(day, b) == BANKED_2_LOTS and b["summary"]["net_pnl"] == 6605.6, rows(day, b)\n'),
    ],
    'monitor_server/store.py': [
        ('def open_legs(device_key: str) -> List[Dict[str, Any]]:\n',
         'def legs_open_at(day: str, device_keys: Iterable[str] = ()) -> Dict[str, List[Dict[str, Any]]]:\n    """── CHARGES_OPEN_LEGS_20261231 ── (TD-433) the legs open at the end of an India day (of today: open now), by machine: still\n    open, or closed on a later day. An open row the app stopped sending (as in open_legs) counts only up to its last report."""\n    end = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=IST).timestamp() + 86400\n    keys = [str(k) for k in device_keys if k]\n    out: Dict[str, List[Dict[str, Any]]] = {}\n    for r in _rows("SELECT device_key, data FROM legs AS l WHERE entry_ts < ? AND ((is_open=1 AND (updated_at >= ? OR updated_at >="\n                   " (SELECT MAX(updated_at) FROM legs WHERE device_key=l.device_key) - 180)) OR (is_open=0 AND exit_ts >= ?))"\n                   f" AND {IN_FLEET} ORDER BY entry_ts, leg_id", (end, end, end)):\n        if keys and r["device_key"] not in keys:\n            continue\n        try:\n            lg = json.loads(r["data"])\n        except Exception:\n            lg = {}\n        out.setdefault(r["device_key"], []).append(lg if isinstance(lg, dict) else {})\n    return out\n\n\ndef open_legs(device_key: str) -> List[Dict[str, Any]]:\n'),
    ],
    'monitor_server/day_analytics.py': [
        ('# ── the numbers ────────────────────────────────────────────────────────\n',
         '# ── CHARGES_OPEN_LEGS_20261231 ── (TD-433) what Zerodha has already billed for the entry of a leg that is still open. "Charges" counts\n# a leg when it closes, both orders at once, so Zerodha\'s own figure is higher by this while legs are open. The droplet has no copy of\n# the backend: the rates follow backend/app/backtest/charges/charges_model.py (TC-MONSRV-0204 compares them).\nORDER_FEE, GST, SEBI, STT_SELL, STAMP_BUY = 20.0, 0.18, 0.000001, 0.0015, 0.00003\nEXCHANGE = {"NSE": 0.0003553, "BSE": 0.000325}\n\n\ndef entry_charges(x: Dict[str, Any]) -> Optional[float]:\n    """One leg\'s entry order: brokerage, exchange, SEBI, GST, and STT when it was sold or stamp duty when it was bought."""\n    value = _f(x.get("entry")) * _f(x.get("qty"))\n    if value <= 0:\n        return None\n    ex = EXCHANGE["BSE" if str(x.get("symbol") or "").upper().startswith(("SENSEX", "BANKEX")) else "NSE"]\n    return (ORDER_FEE + (ex + SEBI) * value) * (1 + GST) + (STT_SELL if x.get("short") else STAMP_BUY) * value\n\n\ndef open_entry(legs_by_machine: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Dict[str, Any]]:\n    """{machine: {legs, charges}} of store.legs_open_at; charges None when a leg came without its price (never a figure too low)."""\n    out = {}\n    for key, legs in legs_by_machine.items():\n        ch = [entry_charges(x) for x in legs]\n        out[key] = {"legs": len(legs), "charges": None if None in ch else round(sum(ch), 2)}\n    return out\n\n\n# ── the numbers ────────────────────────────────────────────────────────\n'),
    ],
    'monitor_server/server.py': [
        ('           "old": pages.fleet_scope(devs, store.snapshots(), time.time())["old"] if d_to == today else {}}\n    if d_from != d_to:\n',
         '           "old": pages.fleet_scope(devs, store.snapshots(), time.time())["old"] if d_to == today else {},\n           # ── CHARGES_OPEN_LEGS_20261231 ── (TD-433) the entry charges of the legs open at the end of the day or period\n           "open_entry": day_analytics.open_entry(store.legs_open_at(d_to, pick))}\n    if d_from != d_to:\n'),
        ('                                    legs=x["legs"], view=x["view"], an=x["an"], old=x["old"])   # ── UI_FLEET_20261225 ──\n',
         '                                    legs=x["legs"], view=x["view"], an=x["an"], old=x["old"],   # ── UI_FLEET_20261225 ──\n                                    open_entry=x["open_entry"])   # ── CHARGES_OPEN_LEGS_20261231 ──\n'),
        ('live=x["from"] == x["today"], picked=x["pick"], old=x["old"])\n',
         'live=x["from"] == x["today"], picked=x["pick"], old=x["old"],\n                          open_entry=x["open_entry"])   # ── CHARGES_OPEN_LEGS_20261231 ──\n'),
        ('x["pick"], x["view"], x["legs"], x["an"], badge=_badge(now), old=x["old"])   # ── UI_FLEET_20261225 ──\n',
         'x["pick"], x["view"], x["legs"], x["an"], badge=_badge(now), old=x["old"],   # ── UI_FLEET_20261225 ──\n                                   open_entry=x["open_entry"])   # ── CHARGES_OPEN_LEGS_20261231 ──\n'),
        ('                         old=x["old"])\n\n\n@app.get("/api/v1/app/health")\n',
         '                         old=x["old"], open_entry=x["open_entry"])   # ── CHARGES_OPEN_LEGS_20261231 ──\n\n\n@app.get("/api/v1/app/health")\n'),
    ],
    'monitor_server/pages.py': [
        ('def day_page(user, devs, sums, counts, day, badge: int = 0,',
         '# ── CHARGES_OPEN_LEGS_20261231 ── (TD-433) one line under a machine\'s figures, only while it has open legs\ndef _open_entry_line(o: Optional[Dict[str, Any]]) -> str:\n    if not o or not o["legs"]:\n        return ""\n    return (f\'<p class="meta">Entry charges on {o["legs"]} open leg{"" if o["legs"] == 1 else "s"}: \'\n            f\'<b>{"—" if o["charges"] is None else money(-o["charges"])}</b> · not in Charges yet</p>\')\n\n\nOPEN_ENTRY_FOOT = (\' Charges count a leg when it closes. Zerodha bills the entry on the day of the trade, so its own figure also has \'\n                   \'the entry charges of the legs still open.\')\n\n\ndef day_page(user, devs, sums, counts, day, badge: int = 0,'),
        ('             old: Optional[Dict[str, float]] = None) -> str:   # ── UI_FLEET_20261225 ──\n    """── FLEET_MTM',
         '             old: Optional[Dict[str, float]] = None, open_entry=None) -> str:   # ── UI_FLEET_20261225 ── ── CHARGES_OPEN_LEGS_20261231 ──\n    """── FLEET_MTM'),
        ('{money(t.get("unrealised")) if t.get("open_legs") else "—"}</div></div>\'\n            + (f\'<div class="tbl"><table><tr><th>Strategy</th>',
         '{money(t.get("unrealised")) if t.get("open_legs") else "—"}</div></div>\'\n            + _open_entry_line((open_entry or {}).get(s["device_key"]))   # ── CHARGES_OPEN_LEGS_20261231 ──\n            + (f\'<div class="tbl"><table><tr><th>Strategy</th>'),
        ("              'charges (the app\\'s Daily Summary). Open legs are not counted in it.</p>')\n",
         "              'charges (the app\\'s Daily Summary). Open legs are not counted in it.' + OPEN_ENTRY_FOOT + '</p>')\n"),
        ('                   old: Optional[Dict[str, float]] = None) -> str:   # ── UI_FLEET_20261225 ── a period that ends today\n',
         "                   old: Optional[Dict[str, float]] = None,   # ── UI_FLEET_20261225 ── a period that ends today\n                   open_entry=None) -> str:   # ── CHARGES_OPEN_LEGS_20261231 ── the legs open at the period's end\n"),
        ('{money((m["r"] - m["ch"]) / m["days"]) if m["days"] else "—"}</div></div>\'\n',
         '{money((m["r"] - m["ch"]) / m["days"]) if m["days"] else "—"}</div></div>\'\n            + _open_entry_line((open_entry or {}).get(key))   # ── CHARGES_OPEN_LEGS_20261231 ──\n'),
        ("              'single day to see them.</p>')\n",
         "              'single day to see them.' + OPEN_ENTRY_FOOT + '</p>')\n"),
    ],
    'monitor_server/app_fleet.py': [
        ('        badge: int = 0, old=None) -> Dict[str, Any]:   # ── UI_FLEET_20261225 ── old = {machine: the time its figures of today are from}\n',
         '        badge: int = 0, old=None,   # ── UI_FLEET_20261225 ── old = {machine: the time its figures of today are from}\n        open_entry=None) -> Dict[str, Any]:   # ── CHARGES_OPEN_LEGS_20261231 ── {machine: {legs, charges}}: entry charges of open legs\n'),
        ('            "as_of": (old or {}).get(s["device_key"]),   # ── UI_FLEET_20261225 ──\n            "events": _ev3(counts.get(s["device_key"], {})),\n',
         '            "as_of": (old or {}).get(s["device_key"]),   # ── UI_FLEET_20261225 ──\n            "open_entry": (open_entry or {}).get(s["device_key"]),   # ── CHARGES_OPEN_LEGS_20261231 ──\n            "events": _ev3(counts.get(s["device_key"], {})),\n'),
        ('              view: str = "summary", legs=None, an=None, badge: int = 0,\n              old=None) -> Dict[str, Any]:   # ── UI_FLEET_20261225 ──\n',
         '              view: str = "summary", legs=None, an=None, badge: int = 0,\n              old=None, open_entry=None) -> Dict[str, Any]:   # ── UI_FLEET_20261225 ── ── CHARGES_OPEN_LEGS_20261231 ──\n'),
        ('        cards.append({"key": key, "label": labels.get(key, key[:8]), "days": m["days"], "last_ts": m["ts"],\n',
         '        cards.append({"key": key, "label": labels.get(key, key[:8]), "days": m["days"], "last_ts": m["ts"],\n                      "open_entry": (open_entry or {}).get(key),   # ── CHARGES_OPEN_LEGS_20261231 ──\n'),
    ],
    'frontend/src/pages/FleetDay.jsx': [
        ('function MachineName({ ctx, k, label }) {\n',
         '/* ── CHARGES_OPEN_LEGS_20261231 ── (TD-433) pages._open_entry_line; an older portal sends no open_entry and nothing is shown */\nfunction OpenEntry({ o, old }) {\n  if (!o || !o.legs) return null;\n  return (\n    <div style={{ ...small, marginBottom: spacing.sm }} data-testid="open-entry">\n      Entry charges on {count(o.legs, "open leg")}: {o.charges === null ? "—" : <M v={-o.charges} old={old} />} · not in Charges yet\n    </div>\n  );\n}\nconst OPEN_ENTRY_FOOT = "Charges count a leg when it closes. Zerodha bills the entry on the day of the trade, so its own figure also has the entry charges of the legs still open.";\n\nfunction MachineName({ ctx, k, label }) {\n'),
        ('<M key="k4" v={c.unrealised} old={c.as_of} /> : "—"]]} />\n',
         '<M key="k4" v={c.unrealised} old={c.as_of} /> : "—"]]} />\n              <OpenEntry o={c.open_entry} old={c.as_of} />\n'),
        ('c.days ? <M key="k8" v={c.net_per_day} /> : "—"]]} />\n',
         'c.days ? <M key="k8" v={c.net_per_day} /> : "—"]]} />\n              <OpenEntry o={c.open_entry} />\n'),
        ('        counted in it.</Foot>\n',
         '        counted in it. {OPEN_ENTRY_FOOT}</Foot>\n'),
        ('Open legs are not counted; open a single day to see them.</Foot>\n',
         'Open legs are not counted; open a single day to see them. {OPEN_ENTRY_FOOT}</Foot>\n'),
    ],
    'monitor_server/test_app_fleet.py': [
        ('uv.should_exit = True\nprint(',
         '# ── CHARGES_OPEN_LEGS_20261231 ── (TD-433) the entry charges of legs still open, beside Zerodha\'s own figure\nimport importlib.util as _ilu   # noqa: E402\n_cs = _ilu.spec_from_file_location("charges_model", Path(__file__).resolve().parents[1] / "backend/app/backtest/charges/charges_model.py")\n_cm = _ilu.module_from_spec(_cs)\nsys.modules["charges_model"] = _cm\n_cs.loader.exec_module(_cm)\n_real = [("NIFTY2710525300PE", False, 130, 84.7), ("NIFTY2710525500CE", True, 130, 97.225), ("NIFTY2710526200CE", False, 130, 3.5),\n         ("NIFTY2710524450PE", False, 130, 3.85), ("NIFTY2710525200CE", True, 65, 178.0), ("NIFTY2710526300CE", False, 65, 2.8)]\n_oe = DA.open_entry({"A": [{"symbol": s_, "short": sh_, "qty": q_, "entry": p_} for s_, sh_, q_, p_ in _real],\n                     "B": [{"symbol": "NIFTYX", "short": False, "qty": 65, "entry": None}, {"symbol": "NIFTYY", "short": True, "qty": 65, "entry": 10}]})\n_full = _cm._calc(entry_price=100.0, exit_price=80.0, qty=650, direction="SHORT")\n_two = DA.entry_charges({"symbol": "NIFTYZ", "short": True, "qty": 650, "entry": 100.0}) + DA.entry_charges({"symbol": "NIFTYZ", "short": False, "qty": 650, "entry": 80.0})\ncheck("TC-MONSRV-0204 the entry charges of open legs: the six legs open on 31 Dec 2026 cost ₹193.56, what Zerodha showed above the "\n      "app\'s figure; the rates are the app\'s own (a sale and a purchase together = its charges for the round trip), BSE\'s for a "\n      "Sensex option; a leg without a price makes the sum unknown, never too low",\n      _oe["A"] == {"legs": 6, "charges": 193.56} and _oe["B"] == {"legs": 2, "charges": None} and abs(_two - _full.total_charges) < 0.01\n      and DA.EXCHANGE == _cm.EXCHANGE_RATES and DA.entry_charges({"symbol": "SENSEX26DEC82200PE", "qty": 20, "entry": 400})\n      < DA.entry_charges({"symbol": "NIFTY26DEC25000PE", "qty": 20, "entry": 400}), (_oe, _two, _full.total_charges))\n_t0, _dy = time.time(), [(_dtm.strptime(today, "%Y-%m-%d") - _td(days=n_)).strftime("%Y-%m-%d") for n_ in range(6)]\nwith store.conn() as c:\n    c.execute("INSERT OR REPLACE INTO devices (key, label, tier, first_seen, last_seen, epoch, relay, membership) "\n              "SELECT \'KEY-OPN\', \'Open legs\', tier, first_seen, last_seen, epoch, relay, \'in\' FROM devices WHERE key=\'KEY-RAVI\'")\n    for d_ in (_dy[0], _dy[3]):\n        c.execute("INSERT OR REPLACE INTO day_summary (device_key, day, ts, totals, rows) VALUES (?,?,?,?,?)",\n                  ("KEY-OPN", d_, _t0, _json.dumps({"realised": 100, "charges": 50, "closed_trades": 1, "open_legs": 1, "unrealised": 5}), "[]"))\n    for id_, en_, ex_, up_ in (("held", 4, None, _t0), ("later", 4, 1, _t0 - 86400), ("before", 5, 4, _t0 - 4 * 86400),\n                               ("lost", 4, None, _t0 - 2 * 86400), ("new", 0, None, _t0)):\n        xo = {"id": id_, "symbol": "NIFTYTEST", "short": True, "qty": 65, "entry": 100.0, "open": ex_ is None}\n        c.execute("INSERT OR REPLACE INTO legs (device_key, leg_id, strategy_id, day, entry_ts, exit_ts, is_open, data, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",\n                  ("KEY-OPN", id_, "IC_V4", _dy[en_ if ex_ is None else ex_], int(_ts(_dy[en_], 10, 0)), int(_ts(_dy[ex_], 10, 0)) if ex_ is not None else None,\n                   int(ex_ is None), _json.dumps(xo), up_))\n_ids = [sorted(x["id"] for x in store.legs_open_at(d_, ["KEY-OPN"]).get("KEY-OPN", [])) for d_ in (_dy[0], _dy[3], _dy[5])]\n_P = {"day": {"day": today, "device": "KEY-OPN"}, "range": {"from": _dy[5], "to": today, "device": "KEY-OPN"}, "past": {"from": _dy[5], "to": _dy[3], "device": "KEY-OPN"}}\n_jo = {k: api.get("/api/v1/app/day", params=v, headers=HA).json()["cards"][0] for k, v in _P.items()}\n_one = DA.entry_charges({"symbol": "NIFTYTEST", "short": True, "qty": 65, "entry": 100.0})\n_x3 = [store.day_summaries_between(_dy[5], today), store.day_summaries(today)]\n_dv = store.devices()\n_hr = pages.day_range_page(user, _dv, _x3[0], {}, _dy[5], today, open_entry={"KEY-OPN": {"legs": 1, "charges": 23.6}, "KEY-RAVI": {"legs": 2, "charges": None}})\n_hd = pages.day_page(user, _dv, _x3[1], {}, today, open_entry={"KEY-OPN": {"legs": 3, "charges": 193.57}})\ncheck("TC-MONSRV-0205 the Day summary\'s line \'Entry charges on N open legs\', for one day and for a period: the legs open at its end "\n      "(now, for today), with one closed later, without one closed before or one the machine stopped reporting; Charges and Net stay "\n      "as they were; a machine without open legs has no line, an unknown sum is a dash",\n      _ids == [["held", "new"], ["held", "later", "lost"], ["before"]]\n      and _jo["day"]["open_entry"] == _jo["range"]["open_entry"] == {"legs": 2, "charges": round(2 * _one, 2)}\n      and _jo["past"]["open_entry"] == {"legs": 3, "charges": round(3 * _one, 2)}\n      and (_jo["range"]["charges"], _jo["range"]["net"], _jo["day"]["net"]) == (100, 100, 50)\n      and "Entry charges on 1 open leg: <b>" + pages.money(-23.6) in _hr and "Entry charges on 2 open legs: <b>—</b>" in _hr\n      and _hr.count("Entry charges on ") == 2 and "Entry charges on 3 open legs: <b>" + pages.money(-193.57) in _hd\n      and _hd.count("Entry charges on ") == 1, (_ids, {k: v.get("open_entry") for k, v in _jo.items()}, _one))\n\nuv.should_exit = True\nprint('),
    ],
}
NEW = {}
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s): open(p, "w", encoding="utf-8").write(s)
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
            d = os.path.dirname(p)
            if os.path.isdir(os.path.join(d, "__pycache__")) and not [x for x in os.listdir(d) if x != "__pycache__"]:
                shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
            if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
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
done, made = [], []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    for d in reversed(made):
        shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
        if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map()
try:
    for p, cur, new in plan:
        d = os.path.dirname(p)
        if not os.path.isdir(d): os.makedirs(d); made.append(d)
        if cur is not None: wr(p + ".bak-" + FENCE, cur)
        done.append((p, cur)); wr(p, new)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="apply_home_")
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
print(f"ok {FENCE} applied: entry charges of open legs on the Day summary, stamp duty on the purchase. Commit the changed files and this script.")
