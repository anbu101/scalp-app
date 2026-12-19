# backend/app/config/test_tsg_v2_ed11_config.py — fence TSG_V2_ED11_20261216
#
# TSG_V2 "Tigris 2" Edition 1.1 (TD-247): the live/paper default and the
# read-time move of a file saved on Edition 1.
#   TC-TSG2-0024  built-in default = Edition 1.1: bank ₹3,500/lot, CE buy cap
#                 ₹110, the buy after the basket SL from 14:00
#   TC-TSG2-0025  a file saved on Edition 1 (4,500 / 100, no adj_sl_from) reads
#                 as Edition 1.1; its lots and mode are kept; the file is untouched
#   TC-TSG2-0026  a bank or cap the user typed is kept; only adj_sl_from comes in
#   TC-TSG2-0027  a file that has adj_sl_from (even blank = any time) is read as is
#   TC-TSG2-0028  the backtest defaults and the live default agree (bank = per-lot × 10)
# Run: cd backend && HOME=$(mktemp -d) python3 -m pytest -q app/config/test_tsg_v2_ed11_config.py
import json

import pytest

import app.config.strategy_loader as L


@pytest.fixture
def sdir(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "STRATEGY_DIR", tmp_path)
    return tmp_path


def _load(sid):
    cfg = L._load_strategy_config_ex_uncached(sid)
    return cfg[0] if isinstance(cfg, tuple) else cfg


def _ed1_file(sdir, **over):
    c = json.loads(json.dumps(L.DEFAULT_STRATEGY_CONFIGS["TSG_V2"]))
    c.pop("adj_sl_from", None)
    c.update({"mtm_bank_per_lot": 4500, "adj_buy_ce_max": 100, "lots": 7,
              "trade_execution_mode": "LIVE"})
    c.update(over)
    (sdir / "TSG_V2.json").write_text(json.dumps(c))
    return (sdir / "TSG_V2.json").read_text()


def test_tc_tsg2_0024_default_is_ed11():
    d = L.DEFAULT_STRATEGY_CONFIGS["TSG_V2"]
    assert (d["mtm_bank_per_lot"], d["adj_buy_ce_max"], d["adj_sl_from"]) == (3500, 110, "14:00")
    assert d["adj_after_mtm_sl"] is True and d["adj_after_iv_sl"] is True and d["adj_buy_pe_max"] == 0


def test_tc_tsg2_0025_ed1_file_moves(sdir):
    before = _ed1_file(sdir)
    c = _load("TSG_V2")
    assert (c["mtm_bank_per_lot"], c["adj_buy_ce_max"], c["adj_sl_from"]) == (3500, 110, "14:00")
    assert c["lots"] == 7 and c["trade_execution_mode"] == "LIVE"
    assert (sdir / "TSG_V2.json").read_text() == before


def test_tc_tsg2_0026_user_values_kept(sdir):
    _ed1_file(sdir, mtm_bank_per_lot=5000, adj_buy_ce_max=90)
    c = _load("TSG_V2")
    assert (c["mtm_bank_per_lot"], c["adj_buy_ce_max"], c["adj_sl_from"]) == (5000, 90, "14:00")


def test_tc_tsg2_0027_saved_after_ed11_read_as_is(sdir):
    _ed1_file(sdir, adj_sl_from="")
    c = _load("TSG_V2")
    assert (c["mtm_bank_per_lot"], c["adj_buy_ce_max"], c["adj_sl_from"]) == (4500, 100, "")


def test_tc_tsg2_0028_backtest_and_live_agree():
    from app.backtest.tsg.backtest_tsg_runner import TSG_V2_BT_DEFAULTS as B
    d = L.DEFAULT_STRATEGY_CONFIGS["TSG_V2"]
    # ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225) the same key and figure on both sides; it was a ₹35,000 run total
    assert B["mtm_bank_per_lot"] == d["mtm_bank_per_lot"] == 3500 and "mtm_bank_target" not in B
    assert (B["adj_buy_ce_max"], B["adj_sl_from"]) == (d["adj_buy_ce_max"], d["adj_sl_from"])
