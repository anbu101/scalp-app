# backend/app/config/test_ic4_icefield_config.py — fence IC4_ICEFIELD_20261211
#
# Icefield (IC_V4) identity and defaults.
#   TC-IC4-0201  built-in default = Icarus's default + A/D/H/R, mode OFF,
#                adjustment lots = condor lots; Icarus's default untouched (no D)
#   TC-IC4-0202  first boot: seeded from the user's IC_V2.json (their lots and
#                stops), mode OFF, A/D/H/R on top; IC_V2.json is not written
#   TC-IC4-0203  IC_V4.json present → read as is (no re-seed)
#   TC-IC4-0204  IC_V4 is on every list IC_V2 is on (kill switch, squareoff
#                exemption, IC runtime ids, display name "Icefield", lots whitelist)
# Run: cd backend && HOME=$(mktemp -d) python3 -m pytest -q app/config/test_ic4_icefield_config.py
import json
import re
from pathlib import Path

import pytest

import app.config.strategy_loader as L

APP = Path(__file__).resolve().parents[1]


@pytest.fixture
def sdir(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "STRATEGY_DIR", tmp_path)
    return tmp_path


def _load(sid):
    cfg = L._load_strategy_config_ex_uncached(sid)
    return cfg[0] if isinstance(cfg, tuple) else cfg


def test_tc_ic4_0201_default():
    d4, d2 = L.DEFAULT_STRATEGY_CONFIGS["IC_V4"], L.DEFAULT_STRATEGY_CONFIGS["IC_V2"]
    assert d4["trade_execution_mode"] == "OFF"
    # ── IC4_ED2_20261213 ── Edition 2: caps 120 / 88, fixed TP off, trail 75 / 25, second condor by 14:30
    assert d4["adjust_open_drop_pct"] == 0.2 and d4["adjust"]["L2"]["tp_val"] == 0 and d4["adjust"]["L1"]["tp_val"] == 0
    assert d4["adjust"]["L2"]["premium_max"] == 88 and d4["adjust"]["L1"]["premium_max"] == 120
    for _s in ("L1", "L2"):
        assert d4["adjust"][_s]["trail_arm"] == 75 and d4["adjust"][_s]["trail_pct"] == 25
    assert "trail_arm" not in d2["adjust"]["L1"]                                          # Icarus untouched
    assert d4["second_condor"] == {"enabled": True, "delay_min": 30, "cutoff": "14:30"}
    assert d4["rsi_hold"]["enabled"] and d4["rsi_hold"]["backstop_pct"] == 55 and d4["rsi_hold"]["rsi_level"] == 70
    shorts = {l["lots"] for l in d4["legs"] if l["action"] == "SELL"}
    assert {d4["adjust"]["L1"]["lots"], d4["adjust"]["L2"]["lots"]} <= shorts
    assert not d2.get("adjust_open_drop_pct") and "second_condor" not in d2 and "rsi_hold" not in d2
    assert d4["entry_time"] == d2["entry_time"] and d4["legs"] == d2["legs"]


def test_tc_ic4_0202_first_boot_seed(sdir):
    ic2 = json.loads(json.dumps(L.DEFAULT_STRATEGY_CONFIGS["IC_V2"]))
    ic2["trade_execution_mode"] = "LIVE"
    for leg in ic2["legs"]:
        leg["lots"] = 10
    ic2["legs"][0]["sl_val"] = 40
    ic2["adjust"]["L1"]["premium_max"] = ic2["adjust"]["L2"]["premium_max"] = 100   # Icarus's caps
    (sdir / "IC_V2.json").write_text(json.dumps(ic2))
    before = (sdir / "IC_V2.json").read_text()
    c = _load("IC_V4")
    assert c["trade_execution_mode"] == "OFF"
    assert [l["lots"] for l in c["legs"]] == [10, 10, 10, 10] and c["legs"][0]["sl_val"] == 40
    assert c["adjust"]["L1"]["lots"] == 10 and c["adjust"]["L2"]["lots"] == 10
    assert c["adjust_open_drop_pct"] == 0.2 and c["adjust"]["L2"]["tp_val"] == 0   # ── IC4_ED2_20261213 ──
    assert c["adjust"]["L2"]["premium_max"] == 88 and c["adjust"]["L1"]["premium_max"] == 120
    assert c["adjust"]["L1"]["trail_arm"] == 75 and c["adjust"]["L2"]["trail_pct"] == 25
    assert c["second_condor"]["enabled"] and c["rsi_hold"]["enabled"]
    assert (sdir / "IC_V2.json").read_text() == before


# ── IC4_ED2_20261213 ── a saved IC_V4.json from before Edition 2 (no trail_arm key)
def _ed1_file(sdir, **edits):
    own = json.loads(json.dumps(L.DEFAULT_STRATEGY_CONFIGS["IC_V4"]))
    own["trade_execution_mode"] = "PAPER"
    ic2 = L.DEFAULT_STRATEGY_CONFIGS["IC_V2"]["adjust"]
    own["adjust"]["L1"] = {k: v for k, v in own["adjust"]["L1"].items() if not k.startswith("trail_")}
    own["adjust"]["L2"] = {k: v for k, v in own["adjust"]["L2"].items() if not k.startswith("trail_")}
    own["adjust"]["L1"].update({"premium_max": ic2["L1"]["premium_max"], "tp_val": ic2["L1"]["tp_val"]})
    own["adjust"]["L2"].update({"premium_max": 88, "tp_val": 90})
    own["second_condor"]["cutoff"] = "14:00"
    for k, v in edits.items():
        own["adjust"]["L1"][k] = v
    (sdir / "IC_V4.json").write_text(json.dumps(own))
    return own


def test_tc_ic4_0205_edition1_file_moves_to_edition2(sdir):
    _ed1_file(sdir)
    c = _load("IC_V4")
    assert c["trade_execution_mode"] == "PAPER"
    assert c["adjust"]["L1"]["premium_max"] == 120 and c["adjust"]["L2"]["premium_max"] == 88
    assert c["adjust"]["L1"]["tp_val"] == 0 and c["adjust"]["L2"]["tp_val"] == 0
    for _s in ("L1", "L2"):
        assert c["adjust"][_s]["trail_arm"] == 75 and c["adjust"][_s]["trail_pct"] == 25
    assert c["second_condor"]["cutoff"] == "14:30"


def test_tc_ic4_0206_hand_edited_file_keeps_values_trail_off(sdir):
    _ed1_file(sdir, premium_max=95, tp_val=150)              # not Edition 1's values
    c = _load("IC_V4")
    assert c["adjust"]["L1"]["premium_max"] == 95 and c["adjust"]["L1"]["tp_val"] == 150
    assert c["adjust"]["L2"]["premium_max"] == 88 and c["adjust"]["L2"]["tp_val"] == 90
    for _s in ("L1", "L2"):
        assert c["adjust"][_s]["trail_arm"] == 0 and c["adjust"][_s]["trail_pct"] == 0
    assert c["second_condor"]["cutoff"] == "14:00"


# ── IC_ADJ_GRID_20261214 ── the migration is saved into the file once (DEF-165)
def _audit(monkeypatch):
    lines = []
    monkeypatch.setattr(L, "write_audit_log", lambda m, *a, **k: lines.append(m))
    return lines


def test_tc_ic4_0207_edition1_file_is_saved_as_edition2_once(sdir, monkeypatch):
    lines = _audit(monkeypatch)
    own = _ed1_file(sdir)
    own["rsi_hold"]["enabled"] = False                       # a user's own choice elsewhere in the file
    (sdir / "IC_V4.json").write_text(json.dumps(own))
    _load("IC_V4")
    f = json.loads((sdir / "IC_V4.json").read_text())
    assert f["adjust"]["L1"]["premium_max"] == 120 and f["adjust"]["L2"]["premium_max"] == 88
    for _s in ("L1", "L2"):
        assert f["adjust"][_s]["tp_val"] == 0
        assert f["adjust"][_s]["trail_arm"] == 75 and f["adjust"][_s]["trail_pct"] == 25
    assert f["second_condor"]["cutoff"] == "14:30"
    assert f["trade_execution_mode"] == "PAPER" and f["rsi_hold"]["enabled"] is False
    c = _load("IC_V4")
    assert c["adjust"]["L1"]["trail_arm"] == 75 and c["second_condor"]["cutoff"] == "14:30"
    assert sum("Edition 2" in m for m in lines) == 1, lines


def test_tc_ic4_0208_hand_edited_file_saves_trail_off_keeps_values(sdir, monkeypatch):
    lines = _audit(monkeypatch)
    _ed1_file(sdir, premium_max=95, tp_val=150)
    _load("IC_V4")
    f = json.loads((sdir / "IC_V4.json").read_text())
    assert f["adjust"]["L1"]["premium_max"] == 95 and f["adjust"]["L1"]["tp_val"] == 150
    assert f["adjust"]["L2"]["premium_max"] == 88 and f["adjust"]["L2"]["tp_val"] == 90
    for _s in ("L1", "L2"):
        assert f["adjust"][_s]["trail_arm"] == 0 and f["adjust"][_s]["trail_pct"] == 0
    assert f["second_condor"]["cutoff"] == "14:00"
    _load("IC_V4")
    assert len([m for m in lines if "[CONFIG][IC_V4]" in m]) == 1, lines


def test_tc_ic4_0203_own_file_wins(sdir):
    own = json.loads(json.dumps(L.DEFAULT_STRATEGY_CONFIGS["IC_V4"]))
    own["trade_execution_mode"] = "PAPER"
    own["rsi_hold"]["enabled"] = False
    (sdir / "IC_V4.json").write_text(json.dumps(own))
    (sdir / "IC_V2.json").write_text(json.dumps(L.DEFAULT_STRATEGY_CONFIGS["IC_V2"]))
    c = _load("IC_V4")
    assert c["trade_execution_mode"] == "PAPER" and c["rsi_hold"]["enabled"] is False


@pytest.mark.parametrize("rel", [
    "execution/kill_switch.py", "db/paper_trade_squareoff.py", "engine/ic/ic_runtime.py",
    "config/strategy_display.py", "config/lots_whitelist.py", "api/ic_state_routes.py",
    "strategy/strategy_registry.py", "trading/paper_lots.py", "risk/live_sizer.py",
])
def test_tc_ic4_0204_on_every_ic2_list(rel):
    src = (APP / rel).read_text()
    assert "IC_V4" in src, rel
    if rel == "config/strategy_display.py":
        assert re.search(r'"IC_V4":\s*\("Iron Condor V4",\s*"Icefield"\)', src)
