#!/usr/bin/env python3
# apply_tsg_v2_ed11.py — fence TSG_V2_ED11_20261216 (parent TSG_V2_20261216)
# Anbu 16 Dec 2026: TSG is the cushion on non-trending days — it must not lose much in a day. TSG_V2
# Edition 1 loses too much on its bad days (63 days worse than TSG_V1's worst day of -Rs 37.4k; worst
# -Rs 92.6k; 11 weeks <= -Rs 1 L). Study (TD-247): 60 of those 63 days come from the call bought after the
# basket SL, which has no stop and rides to the exit time. "Ship cap Rs 110" -> TSG_V2 Edition 1.1:
#   * bank Rs 3,500/lot (Rs 35,000 at 10 lots; was 4,500 / 45,000);
#   * the CE adjustment buy cap Rs 110 (was 100);
#   * adj_sl_from "14:00": the buy after the basket SL only when it lands at or after 14:00 (was any time);
#     an earlier SL ends the day as TSG_V1's. The buy after an IV stop is not affected.
#   Study, native runner, 2020-01..2026-12-13, Rs 0 slippage: Net 80.29 L -> 77.88 L, DD 3.43 L -> 3.30 L,
#   losing months 11 -> 14 (TSG_V1 13 at 53.35 L), days <= -45k 44 -> 6, <= -60k 23 -> 0, worst day
#   -92.6k -> -56.8k, weeks <= -1 L 11 -> 4, worst week -1.70 L -> -1.37 L, worst month -1.87 L -> -1.54 L;
#   at Rs 0.25 / 0.50 per leg 57.26 L / 36.63 L; ahead of TSG_V1 every year; margin as Edition 1.
# Backtest: backtest_tsg_runner TSG_V2_BT_DEFAULTS + simulate_tsg_day(adj_sl_from_ts) + cfg key adj_sl_from.
# Live/paper: TsgV2DayCore.adj_sl_from (no SL buy queued before it), TsgV2Manager maps the cfg key;
#   strategy_loader default = Edition 1.1, and a TSG_V2.json saved on Edition 1 (no adj_sl_from) reads as
#   1.1 where it still holds 4,500 / 100 (read-time only, file untouched, typed values kept).
# Licence server: strategy_defaults.json regenerated (TSG_V2 template = Edition 1.1; check_strategy_sync passes).
# Frontend: Settings -> TSG V2 "Buy after the basket SL: from"; Backtest form field + Edition 1.1 defaults
#   (a TSG_V2 form saved on Edition 1 moves to 1.1 once, typed values kept); run chips; panel strip.
# Tests: test_tsg_v2_adj.py TC-TSG2-0010 (Ed 1.1 defaults), 0019..0021; test_tsg_v2_live.py 0022..0023;
#   config/test_tsg_v2_ed11_config.py 0024..0028.
# Run: python3 apply_tsg_v2_ed11.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, subprocess, sys, tempfile
FENCE, PARENT = "TSG_V2_ED11_20261216", "TSG_V2_20261216"
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
EXTRA_TESTS = ["backend/app/config/test_tsg_v2_ed11_config.py", "backend/app/config/test_ic4_icefield_config.py",
               "backend/app/config/test_ic_split_invariants.py", "backend/app/db/test_paper_trade_squareoff.py",
               "backend/app/backtest/replay/test_live_replay.py", "backend/app/engine/test_tigris_exit_restart.py",
               "backend/app/api/test_setup_routes.py", "backend/app/execution/test_kill_switch.py"]
EDITS = {
 "backend/app/api/tsg_v2_state_routes.py": [
  [
   "                  \"after_sl\": bool(cfg.get(\"adj_after_mtm_sl\", True)),\n                  \"trail_arm_pct\": cfg.get(\"adj_trail_arm_pct\", 75),\n",
   "                  \"after_sl\": bool(cfg.get(\"adj_after_mtm_sl\", True)),\n                  \"sl_from\": str(cfg.get(\"adj_sl_from\", \"\") or \"\"),   # ── TSG_V2_ED11_20261216 ──\n                  \"trail_arm_pct\": cfg.get(\"adj_trail_arm_pct\", 75),\n"
  ]
 ],
 "backend/app/backtest/tsg/backtest_tsg_runner.py": [
  [
   "#   No buy lands on the EOD minute or after adj_cutoff (\"HH:MM\", blank = none).\n#   Rows: id \"<root>ADJ<n>\", direction BUY, entry at the landing minute.\n",
   "#   No buy lands on the EOD minute or after adj_cutoff (\"HH:MM\", blank = none).\n#   ── TSG_V2_ED11_20261216 ── adj_sl_from (\"HH:MM\", blank = any time): the buy after the\n#   basket MTM SL is placed only when its landing minute is at or after this\n#   time (Edition 1.1: 14:00). An earlier SL ends the day like TSG_V1's.\n#   The IV-stop buy is not affected.\n#   Rows: id \"<root>ADJ<n>\", direction BUY, entry at the landing minute.\n"
  ],
  [
   "# caller sends wins. strategy_loader holds the live/paper twin.\nTSG_V2_BT_DEFAULTS = {\n",
   "# caller sends wins. strategy_loader holds the live/paper twin.\n# ── TSG_V2_ED11_20261216 ── Edition 1.1 (TD-247, 16 Dec): bank 35,000 (was 45,000), CE buy\n# cap 110 (was 100), the buy after the basket SL only from 14:00 (was any\n# time). Study: Net 80.29 L -> 77.88 L, DD 3.43 L -> 3.30 L, worst day\n# -92.6k -> -56.8k, days <= -45k 44 -> 6, weeks <= -1 L 11 -> 4.\nTSG_V2_BT_DEFAULTS = {\n"
  ],
  [
   "    \"min_entry_iv\": 0.10, \"mtm_trail_arm\": 0, \"mtm_trail_giveback\": 0,\n    \"mtm_bank_target\": 45000, \"bank_mode\": \"RESTRIKE\", \"bank_max_per_day\": 0,\n    \"bank_reentry_cutoff\": \"14:30\",\n    \"adj_buy_ce_max\": 100, \"adj_buy_pe_max\": 0,\n    \"adj_after_iv_sl\": True, \"adj_after_mtm_sl\": True,\n    \"adj_sl_pct\": 0, \"adj_tp_pct\": 0,\n",
   "    \"min_entry_iv\": 0.10, \"mtm_trail_arm\": 0, \"mtm_trail_giveback\": 0,\n    \"mtm_bank_target\": 35000, \"bank_mode\": \"RESTRIKE\", \"bank_max_per_day\": 0,   # ── TSG_V2_ED11_20261216 ── was 45000\n    \"bank_reentry_cutoff\": \"14:30\",\n    \"adj_buy_ce_max\": 110, \"adj_buy_pe_max\": 0,   # ── TSG_V2_ED11_20261216 ── was 100\n    \"adj_after_iv_sl\": True, \"adj_after_mtm_sl\": True,\n    \"adj_sl_from\": \"14:00\",                       # ── TSG_V2_ED11_20261216 ── post-SL buy from 14:00\n    \"adj_sl_pct\": 0, \"adj_tp_pct\": 0,\n"
  ],
  [
   "    adj_cutoff_ts: Optional[int] = None,             # same unit as `minutes`\n) -> dict:\n",
   "    adj_cutoff_ts: Optional[int] = None,             # same unit as `minutes`\n    adj_sl_from_ts: Optional[int] = None,            # ── TSG_V2_ED11_20261216 ── post-SL buy not before this (same unit)\n) -> dict:\n"
  ],
  [
   "            w = max(ls, key=lambda x: exits[x][\"price\"] - spec[x][\"entry_price\"])\n            _adj_sched(mi, w, \"SL\")\n",
   "            w = max(ls, key=lambda x: exits[x][\"price\"] - spec[x][\"entry_price\"])\n            # ── TSG_V2_ED11_20261216 ── no post-SL buy landing before adj_sl_from\n            mn = mi + adj_delay\n            if (adj_sl_from_ts is not None and mn < len(minutes)\n                    and minutes[mn] < adj_sl_from_ts):\n                return\n            _adj_sched(mi, w, \"SL\")\n"
  ],
  [
   "    adj_cutoff_min = None if adj_cutoff_min < 0 else adj_cutoff_min\n    from app.backtest.engine.dte_lots import parse_dte_lot_mult   # ── DTE_LOT_MULT_20260911 ──\n",
   "    adj_cutoff_min = None if adj_cutoff_min < 0 else adj_cutoff_min\n    _adj_from = str(cfg.get(\"adj_sl_from\", \"\") or \"\").strip()   # ── TSG_V2_ED11_20261216 ──\n    adj_sl_from_min = _hm_to_min(_adj_from, -1) if _adj_from else -1\n    adj_sl_from_min = None if adj_sl_from_min < 0 else adj_sl_from_min\n    from app.backtest.engine.dte_lots import parse_dte_lot_mult   # ── DTE_LOT_MULT_20260911 ──\n"
  ],
  [
   "                               adj_cutoff_ts=(None if adj_cutoff_min is None\n                                              else day_start + adj_cutoff_min * 60))\n\n",
   "                               adj_cutoff_ts=(None if adj_cutoff_min is None\n                                              else day_start + adj_cutoff_min * 60),\n                               adj_sl_from_ts=(None if adj_sl_from_min is None   # ── TSG_V2_ED11_20261216 ──\n                                               else day_start + adj_sl_from_min * 60))\n\n"
  ]
 ],
 "backend/app/backtest/tsg/test_tsg_v2_adj.py": [
  [
   "# when the rule is off. No DB. TC-TSG2-0001 … TC-TSG2-0010.\n#\n",
   "# when the rule is off. No DB. TC-TSG2-0001 … TC-TSG2-0010.\n# ── TSG_V2_ED11_20261216 ── TC-TSG2-0019 … 0021: the buy after the basket SL only from adj_sl_from.\n#\n"
  ],
  [
   "def test_tc_tsg2_0010_edition_defaults():\n    \"\"\"TC-TSG2-0010: the TSG_V2 backtest defaults are the study pick (wings ₹5, IV Δ4.5, bank ₹45k RESTRIKE ≤14:30, CE buy ₹100 after IV + SL, trail 75/25).\"\"\"\n    d = TSG_V2_BT_DEFAULTS\n    assert [l[\"premium_max\"] for l in d[\"legs\"]] == [120, 120, 5, 5]\n    assert all(l[\"lots\"] == 10 for l in d[\"legs\"])\n    assert (d[\"iv_sl_delta_pts\"], d[\"mtm_bank_target\"], d[\"bank_mode\"], d[\"bank_reentry_cutoff\"]) == (4.5, 45000, \"RESTRIKE\", \"14:30\")\n    assert (d[\"adj_buy_ce_max\"], d[\"adj_buy_pe_max\"], d[\"adj_after_iv_sl\"], d[\"adj_after_mtm_sl\"]) == (100, 0, True, True)\n    assert (d[\"adj_trail_arm_pct\"], d[\"adj_trail_giveback_pct\"], d[\"adj_sl_pct\"], d[\"mtm_sl_per_lot\"]) == (75, 25, 0, 3500)\n\n\n",
   "def test_tc_tsg2_0010_edition_defaults():\n    \"\"\"TC-TSG2-0010: the TSG_V2 backtest defaults are the study pick, Edition 1.1 (wings ₹5, IV Δ4.5, bank ₹35k RESTRIKE ≤14:30, CE buy ₹110 after IV + SL, the SL buy from 14:00, trail 75/25).\"\"\"\n    d = TSG_V2_BT_DEFAULTS\n    assert [l[\"premium_max\"] for l in d[\"legs\"]] == [120, 120, 5, 5]\n    assert all(l[\"lots\"] == 10 for l in d[\"legs\"])\n    # ── TSG_V2_ED11_20261216 ── Edition 1.1: bank 45,000 → 35,000, cap 100 → 110, adj_sl_from 14:00\n    assert (d[\"iv_sl_delta_pts\"], d[\"mtm_bank_target\"], d[\"bank_mode\"], d[\"bank_reentry_cutoff\"]) == (4.5, 35000, \"RESTRIKE\", \"14:30\")\n    assert (d[\"adj_buy_ce_max\"], d[\"adj_buy_pe_max\"], d[\"adj_after_iv_sl\"], d[\"adj_after_mtm_sl\"]) == (110, 0, True, True)\n    assert d[\"adj_sl_from\"] == \"14:00\"\n    assert (d[\"adj_trail_arm_pct\"], d[\"adj_trail_giveback_pct\"], d[\"adj_sl_pct\"], d[\"mtm_sl_per_lot\"]) == (75, 25, 0, 3500)\n\n\n# ── TSG_V2_ED11_20261216 BEGIN ── Edition 1.1: the buy after the basket SL only from adj_sl_from\ndef _sl_day(**kw):\n    minutes = list(range(0, 600, 60))\n    mk = _marks(minutes, {120: {\"L1\": 170.0, \"L3\": 9.0}})       # CE short −70 → SL 35k hit at 120\n    rs = Restrike({m: 90.0 for m in minutes})\n    res = simulate_tsg_day(_legs(), minutes, mk, 0.0, mtm_sl=35000.0, restrike_fn=rs, **ADJ, **kw)\n    return res, rs\n\n\ndef test_tc_tsg2_0019_sl_buy_before_from_skipped():\n    \"\"\"TC-TSG2-0019: a basket SL whose buy would land before adj_sl_from buys nothing — the day ends as TSG_V1's.\"\"\"\n    res, rs = _sl_day(adj_sl_from_ts=181)                           # buy would land at 180 < 181\n    assert res[\"day_exit_reason\"] == \"MTM_SL\"\n    assert all(res[\"exits\"][i][\"reason\"] == \"MTM_SL\" for i in (\"L1\", \"L2\", \"L3\", \"L4\"))\n    assert not [k for k, v in res[\"reentries\"].items() if v.get(\"action\") == \"BUY\"]\n    assert not rs.calls                                             # no ladder search at all\n\n\ndef test_tc_tsg2_0020_sl_buy_at_from_placed():\n    \"\"\"TC-TSG2-0020: a basket SL whose buy lands at or after adj_sl_from buys the CE as before (the boundary minute counts).\"\"\"\n    for frm in (180, 0, None):\n        res, _ = _sl_day(adj_sl_from_ts=frm)\n        adj = [k for k, v in res[\"reentries\"].items() if v.get(\"action\") == \"BUY\"]\n        assert len(adj) == 1 and res[\"reentries\"][adj[0]][\"ts\"] == 180, frm\n        assert res[\"exits\"][adj[0]][\"reason\"] == \"EOD\"\n\n\ndef test_tc_tsg2_0021_iv_buy_ignores_sl_from():\n    \"\"\"TC-TSG2-0021: adj_sl_from never holds back the buy after an IV stop.\"\"\"\n    minutes = list(range(0, 600, 60))\n    rs = Restrike({m: 60.0 for m in minutes})\n    res = simulate_tsg_day(_legs(), minutes, _marks(minutes, {120: {\"L1\": 140.0}}), 0.0,\n                           iv_by_minute=_iv(minutes, {120: 0.20}), hedge_map=dict(HEDGES),\n                           iv_thresholds={\"L1\": 0.14, \"L2\": 0.14}, restrike_fn=rs,\n                           adj_sl_from_ts=10 ** 9, **ADJ)\n    assert res[\"exits\"][\"L1\"][\"reason\"] == \"IV_SL\"\n    adj = [k for k, v in res[\"reentries\"].items() if v.get(\"action\") == \"BUY\"]\n    assert len(adj) == 1 and res[\"reentries\"][adj[0]][\"ts\"] == 180\n# ── TSG_V2_ED11_20261216 END ──\n\n"
  ]
 ],
 "backend/app/config/strategy_loader.py": [
  [
   "        \"min_entry_iv\": 0.10,\n        \"mtm_bank_per_lot\": 4500,          # ₹ per lot; bank = this × the day's lots (0 = off)\n        \"bank_reentry_cutoff\": \"14:30\",\n        \"bank_max_per_day\": 0,\n        \"adj_buy_ce_max\": 100,             # CE adjustment buy: highest premium ≤ this (0 = off)\n        \"adj_buy_pe_max\": 0,               # PE adjustment buy off (study: puts did not pay)\n",
   "        \"min_entry_iv\": 0.10,\n        \"mtm_bank_per_lot\": 3500,          # ₹ per lot; bank = this × the day's lots (0 = off)  ── TSG_V2_ED11_20261216 ── was 4500\n        \"bank_reentry_cutoff\": \"14:30\",\n        \"bank_max_per_day\": 0,\n        \"adj_buy_ce_max\": 110,             # CE adjustment buy: highest premium ≤ this (0 = off)  ── TSG_V2_ED11_20261216 ── was 100\n        \"adj_buy_pe_max\": 0,               # PE adjustment buy off (study: puts did not pay)\n"
  ],
  [
   "        \"adj_cutoff\": \"\",\n        \"legs\": [\n",
   "        \"adj_cutoff\": \"\",\n        \"adj_sl_from\": \"14:00\",            # ── TSG_V2_ED11_20261216 ── the buy after the basket SL only from this time (blank = any time)\n        \"legs\": [\n"
  ],
  [
   "\n    # BACKTEST override (no-op when unset) — LAST step so it wins over disk.\n",
   "\n    # --------------------------------------------------\n    # ── TSG_V2_ED11_20261216 ── TSG_V2 Edition 1.1 (TD-247). A file saved before it has no\n    # `adj_sl_from`: it gets 14:00 (the default) and, where it still holds the\n    # Edition 1 value, bank 4,500 → 3,500 /lot and CE buy cap 100 → 110.\n    # Read-time only (file untouched); a value the user changed is kept. The\n    # first Settings save writes `adj_sl_from`, so this never runs again.\n    # --------------------------------------------------\n    if strategy_id == \"TSG_V2\" and isinstance(cfg, dict) and \"adj_sl_from\" not in cfg:\n        try:\n            if float(cfg.get(\"mtm_bank_per_lot\", 3500) or 0) == 4500:\n                merged[\"mtm_bank_per_lot\"] = 3500\n            if float(cfg.get(\"adj_buy_ce_max\", 110) or 0) == 100:\n                merged[\"adj_buy_ce_max\"] = 110\n        except Exception as e:\n            write_audit_log(f\"[CONFIG][TSG_V2_ED11] migration skipped: {e!r}\")\n\n    # BACKTEST override (no-op when unset) — LAST step so it wins over disk.\n"
  ]
 ],
 "backend/app/engine/tsg/test_tsg_v2_live.py": [
  [
   "# a restart keeps what was queued; PAPER places nothing at the broker.\n# Run standalone:  python3 test_tsg_v2_live.py\n",
   "# a restart keeps what was queued; PAPER places nothing at the broker.\n# ── TSG_V2_ED11_20261216 ── Edition 1.1: with adj_sl_from 14:00 a basket SL before 14:00 buys\n# nothing and the day ends (TC-TSG2-0022); one after 14:00 buys (TC-TSG2-0023).\n# Run standalone:  python3 test_tsg_v2_live.py\n"
  ],
  [
   "\nALL = [t_state_routes, t_bank_restrike, t_iv_stop_buy_and_trail, t_sl_buy_runs_alone, t_kill_drops_queued,\n       t_restart_keeps_queue, t_bank_cutoff, t_paper]\n\n",
   "\n\n# ── TSG_V2_ED11_20261216 BEGIN ──\ndef t_sl_before_from_ends_day():\n    \"\"\"TC-TSG2-0022: adj_sl_from 14:00 — a basket SL at 11:00 queues no buy; the day ends flat.\"\"\"\n    m, kite, _ = entered(adj_sl_from=\"14:00\")\n    check(\"ED11: the core carries adj_sl_from\", m._core.adj_sl_from == \"14:00\")\n    kite.set_px(CE2, 134.0)                              # −₹3,250 ≤ −₹3,000\n    minute(m, 11, 0)\n    check(\"ED11: SL before 14:00 — four legs closed, nothing queued\",\n          all(m._core.legs[i].state == L_CLOSED for i in (\"L1\", \"L2\", \"L3\", \"L4\"))\n          and m._core.post_sl and not m._core.pending, str(m._core.pending))\n    minute(m, 11, 1)\n    check(\"ED11: no buy lands, the day is over and flat\",\n          not [i for i in m._core.legs if \"ADJ\" in i] and not m.has_open_day() and kite.flat())\n\n\ndef t_sl_after_from_buys():\n    \"\"\"TC-TSG2-0023: adj_sl_from 14:00 — a basket SL at 14:10 buys the CE at 14:11, as Edition 1 did.\"\"\"\n    m, kite, _ = entered(adj_sl_from=\"14:00\")\n    kite.set_px(CE2, 134.0)\n    minute(m, 14, 10)\n    check(\"ED11: SL after 14:00 — the CE buy is queued\", [p[\"kind\"] for p in m._core.pending] == [\"SL\"])\n    minute(m, 14, 11)\n    adj = [i for i in m._core.legs if \"ADJ\" in i]\n    check(\"ED11: the buy lands at 14:11 and runs on\", len(adj) == 1\n          and m._core.legs[adj[0]].opt_type == \"CE\" and m._core.legs[adj[0]].state == L_OPEN)\n    from app.api import tsg_v1_state_routes as R1, tsg_v2_state_routes as R2\n    cfg = TM.load_strategy_config(\"TSG_V2\")\n    R1.load_strategy_config = lambda sid: dict(cfg, trade_execution_mode=\"LIVE\")\n    R2._getters = lambda: (m, object())\n    st = R2.tsg_v2_state()\n    check(\"ED11: the V2 route shows the start time\", st[\"adj\"].get(\"sl_from\") == \"14:00\", str(st.get(\"adj\")))\n    m.square_off_all(\"EOD\")\n    check(\"ED11: EOD closes the buy, flat\", kite.flat() and not m.has_open_day())\n# ── TSG_V2_ED11_20261216 END ──\n\nALL = [t_state_routes, t_bank_restrike, t_iv_stop_buy_and_trail, t_sl_buy_runs_alone, t_kill_drops_queued,\n       t_restart_keeps_queue, t_bank_cutoff, t_paper,\n       t_sl_before_from_ends_day, t_sl_after_from_buys]   # ── TSG_V2_ED11_20261216 ──\n\n"
  ]
 ],
 "backend/app/engine/tsg/tsg_v2_core.py": [
  [
   "#     basket SL, hard stop, bank or IV any more.\n#\n",
   "#     basket SL, hard stop, bank or IV any more.\n#   ── TSG_V2_ED11_20261216 ── adj_sl_from (\"HH:MM\", blank = any time): the buy after the\n#     basket SL is queued only when its landing minute is at or after this\n#     time (Edition 1.1: 14:00); an earlier SL ends the day. IV-stop buys are\n#     not affected.\n#\n"
  ],
  [
   "    adj_cutoff: str = \"\"\n    adj_fail: int = 0\n",
   "    adj_cutoff: str = \"\"\n    adj_sl_from: str = \"\"     # ── TSG_V2_ED11_20261216 ── post-SL buy only from this HH:MM\n    adj_fail: int = 0\n"
  ],
  [
   "            w = max(shorts, key=lambda i: eff[i] - (self.legs[i].entry_price or 0))\n            self._queue_adj(w, \"SL\", next_hhmm(now_hhmm), exit_hhmm)\n        self.post_sl = True\n",
   "            w = max(shorts, key=lambda i: eff[i] - (self.legs[i].entry_price or 0))\n            land = next_hhmm(now_hhmm)\n            if not (self.adj_sl_from and land < self.adj_sl_from):   # ── TSG_V2_ED11_20261216 ──\n                self._queue_adj(w, \"SL\", land, exit_hhmm)\n        self.post_sl = True\n"
  ]
 ],
 "backend/app/engine/tsg/tsg_v2_manager.py": [
  [
   "        core.adj_cutoff = str(cfg.get(\"adj_cutoff\", \"\") or \"\")\n        write_audit_log(\n            f\"[TSG2][RULES] bank ₹{core.bank_target:,.0f} (≤{core.bank_cutoff}) · \"\n            f\"buy CE≤{core.adj_ce_max:g} PE≤{core.adj_pe_max:g} after \"\n            f\"{'IV ' if core.adj_after_iv else ''}{'SL' if core.adj_after_sl else ''} · \"\n            f\"trail {core.adj_trail_arm_pct:g}/{core.adj_trail_pct:g}\")\n",
   "        core.adj_cutoff = str(cfg.get(\"adj_cutoff\", \"\") or \"\")\n        core.adj_sl_from = str(cfg.get(\"adj_sl_from\", \"\") or \"\").strip()   # ── TSG_V2_ED11_20261216 ──\n        write_audit_log(\n            f\"[TSG2][RULES] bank ₹{core.bank_target:,.0f} (≤{core.bank_cutoff}) · \"\n            f\"buy CE≤{core.adj_ce_max:g} PE≤{core.adj_pe_max:g} after \"\n            f\"{'IV ' if core.adj_after_iv else ''}{'SL' if core.adj_after_sl else ''}\"\n            f\"{(' from ' + core.adj_sl_from) if (core.adj_after_sl and core.adj_sl_from) else ''} · \"\n            f\"trail {core.adj_trail_arm_pct:g}/{core.adj_trail_pct:g}\")\n"
  ]
 ],
 "frontend/src/pages/Backtest.jsx": [
  [
   "  if (cfg.iv_keep_hedge) add(\"IV12\", \"keep hedge\");   // ── TSG_IV12 ──\n  if (Number(cfg.adj_buy_ce_max) > 0 || Number(cfg.adj_buy_pe_max) > 0) add(\"Buy after stop\", `CE≤${cfg.adj_buy_ce_max || 0} PE≤${cfg.adj_buy_pe_max || 0}${cfg.adj_after_iv_sl !== false ? \" ·IV\" : \"\"}${cfg.adj_after_mtm_sl ? \" ·SL\" : \"\"} · trail ${cfg.adj_trail_arm_pct || 0}/${cfg.adj_trail_giveback_pct || 0}`);   // ── TSG_V2_20261216 ──\n  if (Number(cfg.mtm_trail_arm) > 0 && Number(cfg.mtm_trail_giveback) > 0) add(\"Trail\", `arm ₹${cfg.mtm_trail_arm} / gb ₹${cfg.mtm_trail_giveback}`);   // ── TSG_TRAIL ──\n",
   "  if (cfg.iv_keep_hedge) add(\"IV12\", \"keep hedge\");   // ── TSG_IV12 ──\n  if (Number(cfg.adj_buy_ce_max) > 0 || Number(cfg.adj_buy_pe_max) > 0) add(\"Buy after stop\", `CE≤${cfg.adj_buy_ce_max || 0} PE≤${cfg.adj_buy_pe_max || 0}${cfg.adj_after_iv_sl !== false ? \" ·IV\" : \"\"}${cfg.adj_after_mtm_sl ? ` ·SL${cfg.adj_sl_from ? `≥${cfg.adj_sl_from}` : \"\"}` : \"\"} · trail ${cfg.adj_trail_arm_pct || 0}/${cfg.adj_trail_giveback_pct || 0}`);   // ── TSG_V2_20261216 ── ── TSG_V2_ED11_20261216 ──\n  if (Number(cfg.mtm_trail_arm) > 0 && Number(cfg.mtm_trail_giveback) > 0) add(\"Trail\", `arm ₹${cfg.mtm_trail_arm} / gb ₹${cfg.mtm_trail_giveback}`);   // ── TSG_TRAIL ──\n"
  ],
  [
   "// TSG_V2_BT_DEFAULTS); TSG_V1's fallbacks are the form's long-standing ones.\nconst TSG2_LS_KEY = \"scalp_backtest_tsg_v2\";\n",
   "// TSG_V2_BT_DEFAULTS); TSG_V1's fallbacks are the form's long-standing ones.\n// ── TSG_V2_ED11_20261216 ── Edition 1.1 (TD-247): bank 35,000, CE buy cap 110, buy after the basket SL from 14:00.\nconst TSG2_LS_KEY = \"scalp_backtest_tsg_v2\";\n"
  ],
  [
   "    bankMode: \"SAME\", bankMax: 0, bankCutoff: \"14:30\", dteMult: \"\",\n    adjCe: 0, adjPe: 0, adjAfterIv: true, adjAfterSl: false, adjTrailArm: 0, adjTrailGb: 25 },\n  TSG_V2: { entryTime: \"09:16\", exitTime: \"15:29\", mtmTarget: 0, mtmSlPerLot: 3500, mtmSlBasis: \"DAILY\",\n    mtmCheck: \"intrabar\", hardMult: 1.05, ivSlPct: 0, ivSlDelta: 4.5, ivKeepHedge: false, minEntryIv: 0.10,\n    trailArm: 0, trailGb: 0, skewMult: 1.0, shortSkewMult: 1.0, bankTarget: 45000,\n    bankMode: \"RESTRIKE\", bankMax: 0, bankCutoff: \"14:30\", dteMult: \"\",\n",
   "    bankMode: \"SAME\", bankMax: 0, bankCutoff: \"14:30\", dteMult: \"\",\n    adjCe: 0, adjPe: 0, adjAfterIv: true, adjAfterSl: false, adjTrailArm: 0, adjTrailGb: 25, adjSlFrom: \"\" },\n  TSG_V2: { entryTime: \"09:16\", exitTime: \"15:29\", mtmTarget: 0, mtmSlPerLot: 3500, mtmSlBasis: \"DAILY\",\n    mtmCheck: \"intrabar\", hardMult: 1.05, ivSlPct: 0, ivSlDelta: 4.5, ivKeepHedge: false, minEntryIv: 0.10,\n    trailArm: 0, trailGb: 0, skewMult: 1.0, shortSkewMult: 1.0, bankTarget: 35000,\n    bankMode: \"RESTRIKE\", bankMax: 0, bankCutoff: \"14:30\", dteMult: \"\",\n"
  ],
  [
   "    ],\n    adjCe: 100, adjPe: 0, adjAfterIv: true, adjAfterSl: true, adjTrailArm: 75, adjTrailGb: 25 },\n};\n",
   "    ],\n    adjCe: 110, adjPe: 0, adjAfterIv: true, adjAfterSl: true, adjTrailArm: 75, adjTrailGb: 25, adjSlFrom: \"14:00\" },\n};\n"
  ],
  [
   "  const [tsgAdjTrailGb, setTsgAdjTrailGb] = useState(tsgSaved.adjTrailGb ?? 25);\n  // Which id's values the form holds now; the save effect writes to that id's key.\n  const tsgFormFor = useRef(\"TSG_V1\");\n  useEffect(() => {\n    try { localStorage.setItem(tsgLsKey(tsgFormFor.current), JSON.stringify({ adjCe: tsgAdjCe, adjPe: tsgAdjPe, adjAfterIv: tsgAdjAfterIv, adjAfterSl: tsgAdjAfterSl, adjTrailArm: tsgAdjTrailArm, adjTrailGb: tsgAdjTrailGb, entryTime: tsgEntryTime, exitTime: tsgExitTime, mtmTarget: tsgMtmTarget, mtmSlPerLot: tsgMtmSlLot, mtmSlBasis: tsgMtmSlBasis, mtmCheck: tsgMtmCheck, hardMult: tsgHardMult, ivSlPct: tsgIvSlPct, ivSlDelta: tsgIvSlDelta, ivKeepHedge: tsgIvKeepHedge, minEntryIv: tsgMinEntryIv, trailArm: tsgTrailArm, trailGb: tsgTrailGb, workers: tsgWorkers, legs: tsgLegs, skewMult: tsgSkewMult, shortSkewMult: tsgShortSkewMult, bankTarget: tsgBankTarget, bankMode: tsgBankMode, bankMax: tsgBankMax, bankCutoff: tsgBankCutoff, dteMult: tsgDteMult })); } catch { /* ignore */ }   // ── TSG_BANK_20260911 / DTE_LOT_MULT_20260911 ──\n  }, [tsgEntryTime, tsgExitTime, tsgMtmTarget, tsgMtmSlLot, tsgMtmSlBasis, tsgMtmCheck, tsgHardMult, tsgIvSlPct, tsgIvSlDelta, tsgIvKeepHedge, tsgMinEntryIv, tsgTrailArm, tsgTrailGb, tsgWorkers, tsgLegs, tsgSkewMult, tsgShortSkewMult, tsgBankTarget, tsgBankMode, tsgBankMax, tsgBankCutoff, tsgDteMult, tsgAdjCe, tsgAdjPe, tsgAdjAfterIv, tsgAdjAfterSl, tsgAdjTrailArm, tsgAdjTrailGb]);   // ── TSG_MTM_BASIS_20260821 ── ── TSG_V2_20261216 ──\n  // Declared AFTER the save effect: on a first paint as TSG_V2 the save effect\n",
   "  const [tsgAdjTrailGb, setTsgAdjTrailGb] = useState(tsgSaved.adjTrailGb ?? 25);\n  const [tsgAdjSlFrom, setTsgAdjSlFrom] = useState(tsgSaved.adjSlFrom ?? \"\");   // ── TSG_V2_ED11_20261216 ── post-SL buy from HH:MM\n  // Which id's values the form holds now; the save effect writes to that id's key.\n  const tsgFormFor = useRef(\"TSG_V1\");\n  useEffect(() => {\n    try { localStorage.setItem(tsgLsKey(tsgFormFor.current), JSON.stringify({ adjCe: tsgAdjCe, adjPe: tsgAdjPe, adjAfterIv: tsgAdjAfterIv, adjAfterSl: tsgAdjAfterSl, adjTrailArm: tsgAdjTrailArm, adjTrailGb: tsgAdjTrailGb, adjSlFrom: tsgAdjSlFrom, entryTime: tsgEntryTime, exitTime: tsgExitTime, mtmTarget: tsgMtmTarget, mtmSlPerLot: tsgMtmSlLot, mtmSlBasis: tsgMtmSlBasis, mtmCheck: tsgMtmCheck, hardMult: tsgHardMult, ivSlPct: tsgIvSlPct, ivSlDelta: tsgIvSlDelta, ivKeepHedge: tsgIvKeepHedge, minEntryIv: tsgMinEntryIv, trailArm: tsgTrailArm, trailGb: tsgTrailGb, workers: tsgWorkers, legs: tsgLegs, skewMult: tsgSkewMult, shortSkewMult: tsgShortSkewMult, bankTarget: tsgBankTarget, bankMode: tsgBankMode, bankMax: tsgBankMax, bankCutoff: tsgBankCutoff, dteMult: tsgDteMult })); } catch { /* ignore */ }   // ── TSG_BANK_20260911 / DTE_LOT_MULT_20260911 ──\n  }, [tsgEntryTime, tsgExitTime, tsgMtmTarget, tsgMtmSlLot, tsgMtmSlBasis, tsgMtmCheck, tsgHardMult, tsgIvSlPct, tsgIvSlDelta, tsgIvKeepHedge, tsgMinEntryIv, tsgTrailArm, tsgTrailGb, tsgWorkers, tsgLegs, tsgSkewMult, tsgShortSkewMult, tsgBankTarget, tsgBankMode, tsgBankMax, tsgBankCutoff, tsgDteMult, tsgAdjCe, tsgAdjPe, tsgAdjAfterIv, tsgAdjAfterSl, tsgAdjTrailArm, tsgAdjTrailGb, tsgAdjSlFrom]);   // ── TSG_MTM_BASIS_20260821 ── ── TSG_V2_20261216 ── ── TSG_V2_ED11_20261216 ──\n  // Declared AFTER the save effect: on a first paint as TSG_V2 the save effect\n"
  ],
  [
   "    const d = TSG_FORM_DEFAULTS[strategyId];\n    const p = { ...d, ...loadTsgParams(tsgLsKey(strategyId)) };\n    tsgFormFor.current = strategyId;\n",
   "    const d = TSG_FORM_DEFAULTS[strategyId];\n    const raw = loadTsgParams(tsgLsKey(strategyId));\n    const p = { ...d, ...raw };\n    // ── TSG_V2_ED11_20261216 ── a TSG_V2 form saved on Edition 1 (no adjSlFrom) moves to 1.1 once;\n    // a bank or cap the user typed is kept.\n    if (strategyId === \"TSG_V2\" && raw.adjSlFrom === undefined) {\n      if (Number(p.bankTarget) === 45000) p.bankTarget = 35000;\n      if (Number(p.adjCe) === 100) p.adjCe = 110;\n    }\n    tsgFormFor.current = strategyId;\n"
  ],
  [
   "    setTsgAdjCe(p.adjCe); setTsgAdjPe(p.adjPe); setTsgAdjAfterIv(p.adjAfterIv !== false); setTsgAdjAfterSl(!!p.adjAfterSl);\n    setTsgAdjTrailArm(p.adjTrailArm); setTsgAdjTrailGb(p.adjTrailGb);\n  }, [strategyId]);\n",
   "    setTsgAdjCe(p.adjCe); setTsgAdjPe(p.adjPe); setTsgAdjAfterIv(p.adjAfterIv !== false); setTsgAdjAfterSl(!!p.adjAfterSl);\n    setTsgAdjTrailArm(p.adjTrailArm); setTsgAdjTrailGb(p.adjTrailGb); setTsgAdjSlFrom(p.adjSlFrom ?? \"\");\n  }, [strategyId]);\n"
  ],
  [
   "          adj_trail_giveback_pct: Math.abs(Number(tsgAdjTrailGb)) || 0,\n        } : {}),\n",
   "          adj_trail_giveback_pct: Math.abs(Number(tsgAdjTrailGb)) || 0,\n          adj_sl_from: String(tsgAdjSlFrom || \"\").trim(),   // ── TSG_V2_ED11_20261216 ──\n        } : {}),\n"
  ],
  [
   "      icWorkers, icMinEntryIv, icShortTpSkipExp, icAdjFill, icExpiryContract, icHedgeFlat, icOpenDrop, icSecond, icRsi,   // ── IC4_ICEFIELD_20261211 ──  ── IC2_HEDGE_FLAT_20261117 ── ── IC2_EXPIRY_NEXT_20261103 ── ── IC_PARALLEL / IC_MIN_ENTRY_IV / IC2_SHORT_TP_SKIP_EXP_20261015 / IC_ADJ_FILL_OPEN_20261101 ── stale-closure rule: buildConfig reads them, so they land here\n      tsgAdjCe, tsgAdjPe, tsgAdjAfterIv, tsgAdjAfterSl, tsgAdjTrailArm, tsgAdjTrailGb,   // ── TSG_V2_20261216 ── stale-closure rule\n      tsgBankTarget, tsgBankMode, tsgBankMax, tsgBankCutoff, tsgDteMult,   // ── TSG_BANK_20260911 / DTE_LOT_MULT_20260911 ── stale-closure rule\n",
   "      icWorkers, icMinEntryIv, icShortTpSkipExp, icAdjFill, icExpiryContract, icHedgeFlat, icOpenDrop, icSecond, icRsi,   // ── IC4_ICEFIELD_20261211 ──  ── IC2_HEDGE_FLAT_20261117 ── ── IC2_EXPIRY_NEXT_20261103 ── ── IC_PARALLEL / IC_MIN_ENTRY_IV / IC2_SHORT_TP_SKIP_EXP_20261015 / IC_ADJ_FILL_OPEN_20261101 ── stale-closure rule: buildConfig reads them, so they land here\n      tsgAdjCe, tsgAdjPe, tsgAdjAfterIv, tsgAdjAfterSl, tsgAdjTrailArm, tsgAdjTrailGb, tsgAdjSlFrom,   // ── TSG_V2_20261216 ── stale-closure rule ── TSG_V2_ED11_20261216 ──\n      tsgBankTarget, tsgBankMode, tsgBankMax, tsgBankCutoff, tsgDteMult,   // ── TSG_BANK_20260911 / DTE_LOT_MULT_20260911 ── stale-closure rule\n"
  ],
  [
   "            : isTSG\n            ? `${strategyId} · NIFTY · TIME STRANGLE + HEDGES${isTSG2 ? ` · bank ₹${tsgBankTarget} ${tsgBankMode.toLowerCase()} ≤${tsgBankCutoff} · buy CE≤${tsgAdjCe} PE≤${tsgAdjPe} after ${[tsgAdjAfterIv ? \"IV stop\" : \"\", tsgAdjAfterSl ? \"basket SL\" : \"\"].filter(Boolean).join(\" + \") || \"—\"}` : \"\"} (SELL body + BUY wings, premium-capped) · entry ${tsgEntryTime} (prev-candle close) · no per-leg SL/TP · exit when combined MTM ≥ ₹${tsgMtmTarget}${Number(tsgMtmSlLot) > 0 ? ` or ≤ -₹${Math.abs(tsgMtmSlLot)}/lot × lots${tsgMtmSlBasis === \"POSITION\" ? \" (open-legs)\" : \"\"}` : \"\"} else EOD ${tsgExitTime}`\n            : isICV2\n",
   "            : isTSG\n            ? `${strategyId} · NIFTY · TIME STRANGLE + HEDGES${isTSG2 ? ` · bank ₹${tsgBankTarget} ${tsgBankMode.toLowerCase()} ≤${tsgBankCutoff} · buy CE≤${tsgAdjCe} PE≤${tsgAdjPe} after ${[tsgAdjAfterIv ? \"IV stop\" : \"\", tsgAdjAfterSl ? `basket SL${tsgAdjSlFrom ? ` from ${tsgAdjSlFrom}` : \"\"}` : \"\"].filter(Boolean).join(\" + \") || \"—\"}` : \"\"} (SELL body + BUY wings, premium-capped) · entry ${tsgEntryTime} (prev-candle close) · no per-leg SL/TP · exit when combined MTM ≥ ₹${tsgMtmTarget}${Number(tsgMtmSlLot) > 0 ? ` or ≤ -₹${Math.abs(tsgMtmSlLot)}/lot × lots${tsgMtmSlBasis === \"POSITION\" ? \" (open-legs)\" : \"\"}` : \"\"} else EOD ${tsgExitTime}`\n            : isICV2\n"
  ],
  [
   "                  <Field label=\"Buy after basket SL\"><label style={{ display: \"flex\", alignItems: \"center\", gap: 8, fontSize: 12, cursor: \"pointer\" }}><input type=\"checkbox\" checked={!!tsgAdjAfterSl} onChange={(e) => setTsgAdjAfterSl(e.target.checked)} /> the worst short's type; the buy runs on alone</label></Field>\n                  <Field label=\"Buy trail arms at + %\"><input type=\"number\" min=\"0\" style={inputStyle} value={tsgAdjTrailArm} onChange={(e) => setTsgAdjTrailArm(Number(e.target.value))} title=\"Arms once a 1m close is this % above the buy's entry (0 = no trail)\" /></Field>\n",
   "                  <Field label=\"Buy after basket SL\"><label style={{ display: \"flex\", alignItems: \"center\", gap: 8, fontSize: 12, cursor: \"pointer\" }}><input type=\"checkbox\" checked={!!tsgAdjAfterSl} onChange={(e) => setTsgAdjAfterSl(e.target.checked)} /> the worst short's type; the buy runs on alone</label></Field>\n                  {/* ── TSG_V2_ED11_20261216 ── */}\n                  <Field label=\"Buy after basket SL from (HH:MM)\"><input style={inputStyle} value={tsgAdjSlFrom} placeholder=\"any time\" onChange={(e) => setTsgAdjSlFrom(e.target.value.trim())} title=\"The buy after the basket SL is placed only when its minute is at or after this time; an earlier SL ends the day. Blank = any time. Edition 1.1: 14:00.\" /></Field>\n                  <Field label=\"Buy trail arms at + %\"><input type=\"number\" min=\"0\" style={inputStyle} value={tsgAdjTrailArm} onChange={(e) => setTsgAdjTrailArm(Number(e.target.value))} title=\"Arms once a 1m close is this % above the buy's entry (0 = no trail)\" /></Field>\n"
  ]
 ],
 "frontend/src/pages/Settings.jsx": [
  [
   "// ── TSG_V2_20261216 ── TSG_V2 \"Tigris 2\" — mirrors strategy_loader (Bible TSG_V2 Edition 1)\nconst DEFAULT_TSG2_CONFIG = {\n",
   "// ── TSG_V2_20261216 ── TSG_V2 \"Tigris 2\" — mirrors strategy_loader (Bible TSG_V2 Edition 1)\n// ── TSG_V2_ED11_20261216 ── Edition 1.1 (TD-247): bank 3,500/lot, CE buy cap 110, the buy after the basket SL from 14:00\nconst DEFAULT_TSG2_CONFIG = {\n"
  ],
  [
   "  iv_sl_delta_pts: 4.5,\n  mtm_bank_per_lot: 4500,\n  bank_reentry_cutoff: \"14:30\",\n  bank_max_per_day: 0,\n  adj_buy_ce_max: 100,\n  adj_buy_pe_max: 0,\n",
   "  iv_sl_delta_pts: 4.5,\n  mtm_bank_per_lot: 3500,\n  bank_reentry_cutoff: \"14:30\",\n  bank_max_per_day: 0,\n  adj_buy_ce_max: 110,\n  adj_buy_pe_max: 0,\n"
  ],
  [
   "  adj_trail_giveback_pct: 25,\n  legs: [\n",
   "  adj_trail_giveback_pct: 25,\n  adj_sl_from: \"14:00\",\n  legs: [\n"
  ],
  [
   "              <Group title=\"TSG V2 rules — profit bank + adjustment buy\">\n                <Field label=\"Profit bank ₹ per lot\" helper=\"When day MTM rises this × the day's lots above the last bank (₹4,500 × 10 lots = ₹45,000), the open shorts are bought back — their wings stay — and re-sold the next minute at the highest premium ≤ their cap. A re-sold short has no IV stop. Unlimited banks a day. 0 = off.\">\n                  <Input type=\"number\" min=\"0\" step=\"250\" value={tsg2Config.mtm_bank_per_lot ?? 0}\n",
   "              <Group title=\"TSG V2 rules — profit bank + adjustment buy\">\n                <Field label=\"Profit bank ₹ per lot\" helper=\"When day MTM rises this × the day's lots above the last bank (₹3,500 × 10 lots = ₹35,000), the open shorts are bought back — their wings stay — and re-sold the next minute at the highest premium ≤ their cap. A re-sold short has no IV stop. Unlimited banks a day. 0 = off.\">\n                  <Input type=\"number\" min=\"0\" step=\"250\" value={tsg2Config.mtm_bank_per_lot ?? 0}\n"
  ],
  [
   "                </Field>\n                <Field label=\"Buy trail: arms at + %\" helper=\"The buy's trailing exit arms once a 1m close is this % above its entry (75 → ₹100 buy arms at ₹175). 0 = no trail (exits with the basket / at the exit time).\">\n                  <Input type=\"number\" min=\"0\" value={tsg2Config.adj_trail_arm_pct ?? 75}\n",
   "                </Field>\n                {/* ── TSG_V2_ED11_20261216 ── */}\n                <Field label=\"Buy after the basket SL: from\" helper=\"The buy after the basket SL is placed only when its minute is at or after this time (IST). An earlier SL ends the day as in TSG V1: a call bought late has little time left to lose its premium. Blank = any time. Edition 1.1: 14:00.\">\n                  <Input value={tsg2Config.adj_sl_from ?? \"\"} placeholder=\"any time\"\n                    onChange={(e) => updateTSG2([\"adj_sl_from\"], e.target.value.trim())}\n                    style={{ maxWidth: 90 }} />\n                </Field>\n                <Field label=\"Buy trail: arms at + %\" helper=\"The buy's trailing exit arms once a 1m close is this % above its entry (75 → ₹110 buy arms at ₹192.50). 0 = no trail (exits with the basket / at the exit time).\">\n                  <Input type=\"number\" min=\"0\" value={tsg2Config.adj_trail_arm_pct ?? 75}\n"
  ]
 ],
 "frontend/src/strategies/tsg_v1/TSGV2Panel.jsx": [
  [
   " * adjustment buy.\n */\n",
   " * adjustment buy.\n * ── TSG_V2_ED11_20261216 ── Edition 1.1: the strip names the start time of the post-SL buy.\n */\n"
  ],
  [
   "    : \"bank off\";\n  const when = [a.after_iv ? \"IV stop\" : null, a.after_sl ? \"basket SL\" : null].filter(Boolean).join(\" + \");\n  const buy = (Number(a.ce_max) > 0 || Number(a.pe_max) > 0)\n",
   "    : \"bank off\";\n  const when = [a.after_iv ? \"IV stop\" : null, a.after_sl ? (a.sl_from ? `basket SL (from ${a.sl_from})` : \"basket SL\") : null].filter(Boolean).join(\" + \");\n  const buy = (Number(a.ce_max) > 0 || Number(a.pe_max) > 0)\n"
  ]
 ],
 "license_server/strategy_defaults.json": [
  [
   "    \"adj_after_mtm_sl\": true,\n    \"adj_buy_ce_max\": 100,\n    \"adj_buy_pe_max\": 0,\n    \"adj_cutoff\": \"\",\n    \"adj_sl_pct\": 0,\n",
   "    \"adj_after_mtm_sl\": true,\n    \"adj_buy_ce_max\": 110,\n    \"adj_buy_pe_max\": 0,\n    \"adj_cutoff\": \"\",\n    \"adj_sl_from\": \"14:00\",\n    \"adj_sl_pct\": 0,\n"
  ],
  [
   "    \"min_entry_iv\": 0.1,\n    \"mtm_bank_per_lot\": 4500,\n    \"mtm_sl\": 35000,\n",
   "    \"min_entry_iv\": 0.1,\n    \"mtm_bank_per_lot\": 3500,\n    \"mtm_sl\": 35000,\n"
  ]
 ]
}
NEW = {
 "backend/app/config/test_tsg_v2_ed11_config.py": "# backend/app/config/test_tsg_v2_ed11_config.py — fence TSG_V2_ED11_20261216\n#\n# TSG_V2 \"Tigris 2\" Edition 1.1 (TD-247): the live/paper default and the\n# read-time move of a file saved on Edition 1.\n#   TC-TSG2-0024  built-in default = Edition 1.1: bank ₹3,500/lot, CE buy cap\n#                 ₹110, the buy after the basket SL from 14:00\n#   TC-TSG2-0025  a file saved on Edition 1 (4,500 / 100, no adj_sl_from) reads\n#                 as Edition 1.1; its lots and mode are kept; the file is untouched\n#   TC-TSG2-0026  a bank or cap the user typed is kept; only adj_sl_from comes in\n#   TC-TSG2-0027  a file that has adj_sl_from (even blank = any time) is read as is\n#   TC-TSG2-0028  the backtest defaults and the live default agree (bank = per-lot × 10)\n# Run: cd backend && HOME=$(mktemp -d) python3 -m pytest -q app/config/test_tsg_v2_ed11_config.py\nimport json\n\nimport pytest\n\nimport app.config.strategy_loader as L\n\n\n@pytest.fixture\ndef sdir(tmp_path, monkeypatch):\n    monkeypatch.setattr(L, \"STRATEGY_DIR\", tmp_path)\n    return tmp_path\n\n\ndef _load(sid):\n    cfg = L._load_strategy_config_ex_uncached(sid)\n    return cfg[0] if isinstance(cfg, tuple) else cfg\n\n\ndef _ed1_file(sdir, **over):\n    c = json.loads(json.dumps(L.DEFAULT_STRATEGY_CONFIGS[\"TSG_V2\"]))\n    c.pop(\"adj_sl_from\", None)\n    c.update({\"mtm_bank_per_lot\": 4500, \"adj_buy_ce_max\": 100, \"lots\": 7,\n              \"trade_execution_mode\": \"LIVE\"})\n    c.update(over)\n    (sdir / \"TSG_V2.json\").write_text(json.dumps(c))\n    return (sdir / \"TSG_V2.json\").read_text()\n\n\ndef test_tc_tsg2_0024_default_is_ed11():\n    d = L.DEFAULT_STRATEGY_CONFIGS[\"TSG_V2\"]\n    assert (d[\"mtm_bank_per_lot\"], d[\"adj_buy_ce_max\"], d[\"adj_sl_from\"]) == (3500, 110, \"14:00\")\n    assert d[\"adj_after_mtm_sl\"] is True and d[\"adj_after_iv_sl\"] is True and d[\"adj_buy_pe_max\"] == 0\n\n\ndef test_tc_tsg2_0025_ed1_file_moves(sdir):\n    before = _ed1_file(sdir)\n    c = _load(\"TSG_V2\")\n    assert (c[\"mtm_bank_per_lot\"], c[\"adj_buy_ce_max\"], c[\"adj_sl_from\"]) == (3500, 110, \"14:00\")\n    assert c[\"lots\"] == 7 and c[\"trade_execution_mode\"] == \"LIVE\"\n    assert (sdir / \"TSG_V2.json\").read_text() == before\n\n\ndef test_tc_tsg2_0026_user_values_kept(sdir):\n    _ed1_file(sdir, mtm_bank_per_lot=5000, adj_buy_ce_max=90)\n    c = _load(\"TSG_V2\")\n    assert (c[\"mtm_bank_per_lot\"], c[\"adj_buy_ce_max\"], c[\"adj_sl_from\"]) == (5000, 90, \"14:00\")\n\n\ndef test_tc_tsg2_0027_saved_after_ed11_read_as_is(sdir):\n    _ed1_file(sdir, adj_sl_from=\"\")\n    c = _load(\"TSG_V2\")\n    assert (c[\"mtm_bank_per_lot\"], c[\"adj_buy_ce_max\"], c[\"adj_sl_from\"]) == (4500, 100, \"\")\n\n\ndef test_tc_tsg2_0028_backtest_and_live_agree():\n    from app.backtest.tsg.backtest_tsg_runner import TSG_V2_BT_DEFAULTS as B\n    d = L.DEFAULT_STRATEGY_CONFIGS[\"TSG_V2\"]\n    assert B[\"mtm_bank_target\"] == d[\"mtm_bank_per_lot\"] * 10\n    assert (B[\"adj_buy_ce_max\"], B[\"adj_sl_from\"]) == (d[\"adj_buy_ce_max\"], d[\"adj_sl_from\"])\n"
}
TESTS = ["backend/app/engine/tsg", "backend/app/backtest/tsg"] + EXTRA_TESTS
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def repo_map():
    g = os.path.join(repo, "scripts", "gen_repo_map.py")
    if os.path.exists(g): subprocess.run([sys.executable, g], cwd=repo, capture_output=True, text=True)
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if os.path.exists(p + ".bak-" + FENCE): shutil.copy2(p + ".bak-" + FENCE, p); os.remove(p + ".bak-" + FENCE); n += 1
            elif os.path.exists(p) and FENCE in open(p, encoding="utf-8").read(): print("  no backup, left as is:", os.path.relpath(p, repo))
    for rel in NEW:
        for p in copies(rel):
            if os.path.exists(p) and FENCE in open(p, encoding="utf-8").read(): os.remove(p); n += 1
    repo_map(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf in ("frontend/src/pages/Backtest.jsx", "backend/app/backtest/tsg/backtest_tsg_runner.py", "backend/app/engine/tsg/tsg_v2_core.py"):
    if PARENT not in open(os.path.join(repo, _pf), encoding="utf-8").read(): die(f"parent fence {PARENT} missing in {_pf}")
plan = []
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{os.path.relpath(p, repo)} missing")
        cur = open(p, encoding="utf-8").read()
        if FENCE in cur: print("  already applied:", os.path.relpath(p, repo)); continue
        if rel.endswith(".json") and all(cur.count(nw) == 1 and (old in nw or old not in cur) for old, nw in EDITS[rel]):
            print("  already applied:", os.path.relpath(p, repo)); continue
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old) != 1: die(f"{os.path.relpath(p, repo)}: expected 1 match, found {new.count(old)}: {old[:80]!r}")
            new = new.replace(old, nw)
        plan.append((p, cur, new))
for rel, body in NEW.items():
    for p in copies(rel):
        if os.path.exists(p) and open(p, encoding="utf-8").read() == body: print("  already applied:", os.path.relpath(p, repo)); continue
        if os.path.exists(p): die(f"{os.path.relpath(p, repo)} exists with other content")
        plan.append((p, None, body))
if not plan: print("ok already applied"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [os.path.relpath(p, repo) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
done = []
def undo():
    for p, cur in done:
        if cur is None: os.remove(p)
        else: open(p, "w", encoding="utf-8").write(cur); os.remove(p + ".bak-" + FENCE)
    repo_map()
try:
    for p, cur, new in plan:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if cur is not None: open(p + ".bak-" + FENCE, "w", encoding="utf-8").write(cur)
        open(p, "w", encoding="utf-8").write(new); done.append((p, cur)); print("  wrote", os.path.relpath(p, repo))
except Exception as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    bad = []
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094)
    home = tempfile.mkdtemp(prefix="tsgv2ed11_")
    env = dict(os.environ, HOME=home, TMPDIR=home)
    r = subprocess.run([sys.executable, rs] + TESTS, cwd=repo, env=env, capture_output=True, text=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode: bad.append("suites"); print(r.stdout[-3000:])
    shutil.rmtree(home, ignore_errors=True)
    esb = os.path.join(repo, "frontend", "node_modules", ".bin", "esbuild")
    if os.path.exists(esb):
        for rel in [f for f in list(EDITS) + list(NEW) if f.startswith("frontend/src/")]:
            r = subprocess.run([esb, os.path.join(repo, rel), "--loader:.jsx=jsx", "--loader:.js=jsx", "--log-level=error"], capture_output=True, text=True)
            if r.returncode: bad.append(rel); print(r.stderr[-400:])
        print("  esbuild parse: " + ("ok" if not [b for b in bad if b != "suites"] else "FAILED"))
    else: print("  esbuild not found - JSX parse check skipped")
    if bad:
        undo(); die("failed: " + ", ".join(bad) + " - restored")
print(f"ok {FENCE} applied. TSG V2 Edition 1.1 is the default; a TSG_V2.json saved on Edition 1 reads as 1.1 (file untouched). Next: ./desktop/build-scalp.sh both, restart the app.")
