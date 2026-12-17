# backend/app/config/test_tsg_v2_ed2_config.py — fence TSG_V2_ED2_20261217
#
# TSG_V2 "Tigris 2" Edition 2 (TD-264): the live/paper default, and a file saved
# before Edition 2 reading the new rules from the default.
#   TC-TSG2-0041  built-in default = Edition 2: wings ≤ ₹3.5 away from expiry, the
#                 buy after the basket SL on expiry day only, the noon buy 12:00
#                 ±0.25 % ≤ ₹120, stop 40 %, break-even +50 %, check 13:30, skip
#                 below −₹2,000/lot; Edition 1.1's bank, cap and 14:00 kept
#   TC-TSG2-0042  a file saved on Edition 1.1 (none of the new keys) reads as
#                 Edition 2; its lots, mode and bank are kept; the file is untouched
#   TC-TSG2-0043  a new rule the user switched off or changed in the file is kept
#   TC-TSG2-0044  the backtest defaults and the live default agree on every Edition 2 rule
# Run: cd backend && HOME=$(mktemp -d) python3 -m pytest -q app/config/test_tsg_v2_ed2_config.py
import json

import pytest

import app.config.strategy_loader as L

ED2 = {"wing_max_away": 3.5, "adj_sl_expiry_only": True, "noon_buy": True, "noon_time": "12:00",
       "noon_move_pct": 0.25, "noon_cap": 120, "noon_stop_pct": 40, "noon_be_pct": 50,
       "noon_check": "13:30", "noon_min_mtm_per_lot": 2000}


@pytest.fixture
def sdir(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "STRATEGY_DIR", tmp_path)
    return tmp_path


def _load(sid):
    cfg = L._load_strategy_config_ex_uncached(sid)
    return cfg[0] if isinstance(cfg, tuple) else cfg


def _ed11_file(sdir, **over):
    c = json.loads(json.dumps(L.DEFAULT_STRATEGY_CONFIGS["TSG_V2"]))
    for k in ED2:
        c.pop(k, None)
    c.update({"lots": 7, "trade_execution_mode": "PAPER", "mtm_bank_per_lot": 3000})
    c.update(over)
    (sdir / "TSG_V2.json").write_text(json.dumps(c))
    return (sdir / "TSG_V2.json").read_text()


def test_tc_tsg2_0041_default_is_ed2():
    d = L.DEFAULT_STRATEGY_CONFIGS["TSG_V2"]
    assert {k: d[k] for k in ED2} == ED2
    assert (d["mtm_bank_per_lot"], d["adj_buy_ce_max"], d["adj_sl_from"]) == (3500, 110, "14:00")


def test_tc_tsg2_0042_ed11_file_reads_as_ed2(sdir):
    raw = _ed11_file(sdir)
    c = _load("TSG_V2")
    assert {k: c[k] for k in ED2} == ED2
    assert (c["lots"], c["trade_execution_mode"], c["mtm_bank_per_lot"]) == (7, "PAPER", 3000)
    assert (sdir / "TSG_V2.json").read_text() == raw


def test_tc_tsg2_0043_user_choice_kept(sdir):
    _ed11_file(sdir, noon_buy=False, wing_max_away=0, noon_cap=100, adj_sl_expiry_only=False)
    c = _load("TSG_V2")
    assert (c["noon_buy"], c["wing_max_away"], c["noon_cap"], c["adj_sl_expiry_only"]) == (False, 0, 100, False)
    assert c["noon_move_pct"] == 0.25


def test_tc_tsg2_0044_backtest_and_live_agree():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backtest" / "ic"))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backtest" / "tsg"))
    from backtest_tsg_runner import TSG_V2_BT_DEFAULTS as B
    d = L.DEFAULT_STRATEGY_CONFIGS["TSG_V2"]
    assert {k: B[k] for k in ED2} == {k: d[k] for k in ED2} == ED2
