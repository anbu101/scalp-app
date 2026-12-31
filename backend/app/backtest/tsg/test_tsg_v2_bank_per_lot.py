# backend/app/backtest/tsg/test_tsg_v2_bank_per_lot.py
#
# ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225, TD-304) the Tigris 2 backtest's profit bank follows the
# run's lots, as live does (tsg_v2_manager: mtm_bank_per_lot × the day's lots). The app's runner end
# to end on a synthetic day (a temp DB, never backtest.db): the two shorts decay by ₹53 a unit at
# 11:00 and by ₹54 at 12:00, so the basket is up ₹3,445 a lot, then ₹3,510 a lot, on either side of
# the ₹3,500-a-lot bank. The rupee figures below are what the runner gave BEFORE this change (v12.0.101)
# for the 10-lot Edition run and for configs that carry the old run total. TC-TSG2-0066 … TC-TSG2-0073.
#
# Run: python3 backend/app/backtest/tsg/test_tsg_v2_bank_per_lot.py

import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

BACKEND = str(Path(__file__).resolve().parents[3])
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)
os.environ.setdefault("SCALP_LOT_SIZE_OFFLINE", "1")

from app.backtest.tsg.backtest_tsg_runner import TSG_V2_BT_DEFAULTS, run_tsg_backtest  # noqa: E402

IST = 19800
LOT = 65
DDL = """CREATE TABLE backtest_candles_1m(instrument_token INTEGER,ts INTEGER,underlying TEXT,
tradingsymbol TEXT,instrument_type TEXT,strike REAL,expiry TEXT,open REAL,high REAL,low REAL,
close REAL,volume INTEGER,oi INTEGER);
CREATE INDEX i1 ON backtest_candles_1m(tradingsymbol,ts);
CREATE INDEX i2 ON backtest_candles_1m(underlying,expiry,ts);
CREATE INDEX i3 ON backtest_candles_1m(underlying,instrument_type,ts);"""
PE = {23850: 115, 23800: 100, 23750: 90, 23700: 80, 23650: 70, 23600: 60, 23550: 50, 23500: 40, 23450: 30,
      23400: 20, 23350: 12, 23300: 7, 23250: 4.5, 23200: 3.0, 23150: 2.0, 23100: 1.5, 23050: 1.0, 23000: 0.8}
CE = {24100: 115, 24150: 100, 24200: 90, 24250: 80, 24300: 70, 24350: 60, 24400: 50, 24450: 40, 24500: 30,
      24550: 20, 24600: 12, 24650: 7, 24700: 4.5, 24750: 3.0, 24800: 2.0, 24850: 1.5, 24900: 1.0, 24950: 0.8,
      25000: 0.6}
SHORTS = {(24100, "CE"), (23850, "PE")}          # the ₹115 shorts the basket sells (cap ₹120)


def _px(k, side, m):
    """Flat chain, but the two sold strikes: ₹115, ₹88.5 from 11:00 (−26.5), ₹88 from 12:00 (−27)."""
    if (k, side) in SHORTS:
        return 88.0 if m >= 12 * 60 else (88.5 if m >= 11 * 60 else 115.0)
    t = CE if side == "CE" else PE
    if k in t:
        return float(t[k])
    return 130.0 + ((24050 - k) if side == "CE" else (k - 23900)) / 50 * 20


def build_day(path, d):
    """09:15–15:29, NIFTY flat at 24,000 (no noon buy). Returns the expiry, YYYYMMDD."""
    from app.backtest.engine.expiry_calendar import expected_expiry_for_day
    exp = expected_expiry_for_day(d).isoformat()
    ds = int((datetime(d.year, d.month, d.day) - datetime(1970, 1, 1)).total_seconds()) - IST
    conn = sqlite3.connect(path)
    conn.executescript(DDL)
    rows = []
    for m in range(9 * 60 + 15, 15 * 60 + 30):
        ts = ds + m * 60
        rows.append((1, ts, "NIFTY", "NIFTY", "SPOT", None, None, 24000.0, 24000.0, 24000.0, 24000.0, 0, 0))
        for k in range(23000, 25001, 50):
            for side in ("CE", "PE"):
                px = _px(k, side, m)
                rows.append((2, ts, "NIFTY", f"NIFTY{exp.replace('-', '')}{k}{side}", side, float(k), exp,
                             px, px, px, px, 100, 100))
    conn.executemany("INSERT INTO backtest_candles_1m VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    conn.close()
    return exp.replace("-", "")


def legs(n):
    return [{"id": "L1", "action": "SELL", "opt_type": "CE", "lots": n, "premium_max": 120},
            {"id": "L2", "action": "SELL", "opt_type": "PE", "lots": n, "premium_max": 120},
            {"id": "L3", "action": "BUY", "opt_type": "CE", "lots": n, "premium_max": 5},
            {"id": "L4", "action": "BUY", "opt_type": "PE", "lots": n, "premium_max": 5}]


QUIET = {"iv_sl_delta_pts": 0, "iv_sl_pct": 0, "min_entry_iv": 0, "mtm_check": "close"}   # the bank alone decides


class Day:
    """One synthetic day in a temp DB; run(cfg) = the app's runner on it."""

    def __enter__(self):
        import app.backtest.data.candle_source as cs
        from app.backtest.engine.expiry_calendar import expected_expiry_for_day
        d = date(2026, 1, 21)
        while expected_expiry_for_day(d) == d:                # a day away from expiry
            d += timedelta(days=1)
        self.d, self.cs, self.saved = d, cs, cs._backtest_db_path
        self.td = tempfile.mkdtemp(prefix="tsg_bankpl_")
        self.db = os.path.join(self.td, "bt.db")
        self.exp = build_day(self.db, d)
        cs._backtest_db_path = lambda: Path(self.db)
        return self

    def __exit__(self, *a):
        self.cs._backtest_db_path = self.saved
        shutil.rmtree(self.td, ignore_errors=True)

    def run(self, cfg, sid="TSG_V2"):
        r = run_tsg_backtest(db_path=self.db, strategy_id=sid, underlying="NIFTY", date_from=self.d,
                             date_to=self.d, config_override=dict(cfg))
        assert not r.get("aborted"), r.get("reason")
        return r

    def hm(self, ts):
        return datetime.utcfromtimestamp(ts + IST).strftime("%H:%M") if ts else None


def rows(day, r):
    """Each leg as (tag, contract, lots, entry time, entry, exit time, exit, reason, gross, charges, net)."""
    return sorted((t.condition, t.tradingsymbol.replace("NIFTY" + day.exp, ""), t.qty // LOT, day.hm(t.entry_ts),
                   t.entry_price, day.hm(t.exit_ts), t.exit_price, t.exit_reason, round(t.pnl, 2),
                   round(t.charges, 2), round(t.net_pnl, 2)) for t in r["trades"])

# (tag, contract, lots, in, entry, out, exit, reason, gross, charges, net), v12.0.101's runner; charges with the stamp duty on the purchase (CHARGES_OPEN_LEGS_20261231)
OLD_10_LOTS = [
    ("L1", "24100CE", 10, "09:16", 115.0, "12:01", 88.0, "MTM_BANK", 17550.0, 216.52, 17333.48),
    ("L1#1", "24150CE", 10, "12:02", 100.0, "15:29", 100.0, "EOD", 0.0, 201.31, -201.31),
    ("L2", "23850PE", 10, "09:16", 115.0, "12:01", 88.0, "MTM_BANK", 17550.0, 216.52, 17333.48),
    ("L2#1", "23800PE", 10, "12:02", 100.0, "15:29", 100.0, "EOD", 0.0, 201.31, -201.31),
    ("L3", "24750CE", 10, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 51.82, -51.82),
    ("L4", "23200PE", 10, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 51.82, -51.82),
]
OLD_2_LOTS_35000 = [          # the defect: 2 lots under the ₹35,000 run total never bank (₹17,500 a lot)
    ("L1", "24100CE", 2, "09:16", 115.0, "15:29", 88.0, "EOD", 3510.0, 81.06, 3428.94),
    ("L2", "23850PE", 2, "09:16", 115.0, "15:29", 88.0, "EOD", 3510.0, 81.06, 3428.94),
    ("L3", "24750CE", 2, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 48.12, -48.12),
    ("L4", "23200PE", 2, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 48.12, -48.12),
]
BANKED_2_LOTS = [             # 2 lots banking once the basket is up ₹7,020 (v12.0.101 with a ₹7,020 run total)
    ("L1", "24100CE", 2, "09:16", 115.0, "12:01", 88.0, "MTM_BANK", 3510.0, 81.06, 3428.94),
    ("L1#1", "24150CE", 2, "12:02", 100.0, "15:29", 100.0, "EOD", 0.0, 78.02, -78.02),
    ("L2", "23850PE", 2, "09:16", 115.0, "12:01", 88.0, "MTM_BANK", 3510.0, 81.06, 3428.94),
    ("L2#1", "23800PE", 2, "12:02", 100.0, "15:29", 100.0, "EOD", 0.0, 78.02, -78.02),
    ("L3", "24750CE", 2, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 48.12, -48.12),
    ("L4", "23200PE", 2, "09:16", 3.0, "15:29", 3.0, "EOD", 0.0, 48.12, -48.12),
]
# a run as v12.0.101 stored it: the Edition 2 rules with the bank as a run total, no per-lot key
OLD_SAVED = {k: v for k, v in TSG_V2_BT_DEFAULTS.items() if k != "mtm_bank_per_lot"}
OLD_SAVED.update(QUIET, mtm_bank_target=35000)


def bank_times(day, r):
    return sorted({day.hm(t.exit_ts) for t in r["trades"] if t.exit_reason == "MTM_BANK"})


def test_tc_tsg2_0066_two_lots_bank_at_7000():
    """TC-TSG2-0066: a Tigris 2 run at 2 lots with nothing typed for the bank banks at ₹7,000 (₹3,500 × 2):
    not at 11:01 with the basket up ₹6,890, at 12:01 with it up ₹7,020; the shorts are re-sold at 12:02.
    Net ₹6,605.60 (it was ₹6,761.64 with no bank at all, the target standing at ₹35,000)."""
    with Day() as day:
        r = day.run({**QUIET, "legs": legs(2)})
        assert bank_times(day, r) == ["12:01"], rows(day, r)
        assert rows(day, r) == BANKED_2_LOTS, rows(day, r)
        s = r["summary"]
        assert (s["net_pnl"], s["gross_pnl"], s["total_charges"]) == (6605.6, 7020.0, 414.4), s
        dg = s["diag_tsg"]
        assert (dg["mtm_bank_per_lot"], dg["mtm_bank_target"], dg["bank_events"]) == (3500.0, 7000.0, 1), dg
        assert r["config"]["mtm_bank_per_lot"] == 3500 and "mtm_bank_target" not in r["config"], r["config"]


def test_tc_tsg2_0067_ten_lot_edition_run_unchanged():
    """TC-TSG2-0067: the 10-lot Edition 2 run is the same to the paisa as before the change: every leg's
    contract, minute, price, charges and net, and the run's net ₹34,160.70. The bank stands at ₹35,000."""
    with Day() as day:
        r = day.run(dict(QUIET))
        assert rows(day, r) == OLD_10_LOTS, rows(day, r)
        s = r["summary"]
        assert (s["net_pnl"], s["gross_pnl"], s["total_charges"]) == (34160.7, 35100.0, 939.3), s
        assert s["diag_tsg"]["mtm_bank_target"] == 35000.0, s["diag_tsg"]
        full = day.run({**TSG_V2_BT_DEFAULTS, **QUIET})        # the form sending every Edition value
        assert rows(day, full) == OLD_10_LOTS and full["summary"]["net_pnl"] == 34160.7


def test_tc_tsg2_0068_old_saved_run_replays_the_same():
    """TC-TSG2-0068: a config saved before the change (bank ₹35,000 as a run total, no per-lot key) replays
    to the same rows: at 2 lots it still never banks (net ₹6,761.64), at 10 lots it banks at 12:01
    (net ₹34,160.70). The run total it carries wins over the new default per lot."""
    with Day() as day:
        r2 = day.run({**OLD_SAVED, "legs": legs(2)})
        assert rows(day, r2) == OLD_2_LOTS_35000 and r2["summary"]["net_pnl"] == 6761.64, rows(day, r2)
        assert "mtm_bank_per_lot" not in r2["config"] and "mtm_bank_per_lot" not in r2["summary"]["diag_tsg"]
        r10 = day.run(dict(OLD_SAVED))
        assert rows(day, r10) == OLD_10_LOTS and r10["summary"]["net_pnl"] == 34160.7, rows(day, r10)
        again = day.run(dict(r2["config"]))                    # the stored config of that replay, run again
        assert rows(day, again) == OLD_2_LOTS_35000


def test_tc_tsg2_0069_old_run_total_other_figures():
    """TC-TSG2-0069: a run total someone typed still means the whole run: ₹6,890 at 2 lots banks at 11:01
    (net ₹6,475.54), ₹7,020 at 12:01 (net ₹6,605.60), and 0 turns the bank off (no MTM_BANK exit)."""
    with Day() as day:
        a = day.run({**QUIET, "legs": legs(2), "mtm_bank_target": 6890})
        assert bank_times(day, a) == ["11:01"] and a["summary"]["net_pnl"] == 6475.54, rows(day, a)
        b = day.run({**QUIET, "legs": legs(2), "mtm_bank_target": 7020})
        assert rows(day, b) == BANKED_2_LOTS and b["summary"]["net_pnl"] == 6605.6, rows(day, b)
        off = day.run({**QUIET, "legs": legs(2), "mtm_bank_target": 0})
        assert bank_times(day, off) == [] and rows(day, off) == OLD_2_LOTS_35000, rows(day, off)


def test_tc_tsg2_0070_same_trades_at_any_lots():
    """TC-TSG2-0070: with the bank per lot, runs at 1, 2, 3, 5 and 10 lots take the same trades: same
    contracts, minutes, prices and exit reasons, and a gross that is the 10-lot gross × lots ÷ 10."""
    with Day() as day:
        shape = lambda r: [x[:2] + x[3:8] for x in rows(day, r)]            # noqa: E731  lots and money left out
        base = day.run(dict(QUIET))
        for n in (1, 2, 3, 5, 10):
            r = day.run({**QUIET, "legs": legs(n)})
            assert shape(r) == shape(base), (n, rows(day, r))
            assert r["summary"]["gross_pnl"] == round(35100.0 * n / 10, 2), (n, r["summary"]["gross_pnl"])
            assert r["summary"]["diag_tsg"]["mtm_bank_target"] == 3500.0 * n


def test_tc_tsg2_0071_per_lot_wins_and_zero_is_off():
    """TC-TSG2-0071: a per-lot figure wins over a run total sent with it (₹3,445 a lot at 2 lots banks at
    11:01 although the total says ₹35,000); per lot 0 is off even with a total; a blank per lot counts as
    absent (the total decides); TSG_V1 takes the per-lot key too and is off by default."""
    with Day() as day:
        a = day.run({**QUIET, "legs": legs(2), "mtm_bank_per_lot": 3445, "mtm_bank_target": 35000})
        assert bank_times(day, a) == ["11:01"] and a["summary"]["diag_tsg"]["mtm_bank_target"] == 6890.0
        off = day.run({**QUIET, "legs": legs(2), "mtm_bank_per_lot": 0, "mtm_bank_target": 7020})
        assert bank_times(day, off) == [], rows(day, off)
        blank = day.run({**QUIET, "legs": legs(2), "mtm_bank_per_lot": "", "mtm_bank_target": 7020})
        assert rows(day, blank) == BANKED_2_LOTS, rows(day, blank)
        v1 = {**OLD_SAVED, "legs": legs(2)}
        v1.pop("mtm_bank_target")
        assert bank_times(day, day.run(v1, "TSG_V1")) == []
        assert bank_times(day, day.run({**v1, "mtm_bank_per_lot": 3500}, "TSG_V1")) == ["12:01"]


def test_tc_tsg2_0072_bank_follows_the_days_lots():
    """TC-TSG2-0072: the bank follows the lots the day really trades. With every day doubled (DTE × lots)
    a 1-lot run trades 2 lots and banks at ₹7,000, row for row the 2-lot run; the old run total (₹3,500
    for the run) does not follow and banks the doubled day at 11:01."""
    with Day() as day:
        all2 = ",".join(f"{i}:2" for i in range(0, 8))
        r = day.run({**QUIET, "legs": legs(1), "dte_lot_mult": all2})
        assert r["summary"]["diag_tsg"]["dte_scaled_days"] == 1, r["summary"]["diag_tsg"]
        assert rows(day, r) == BANKED_2_LOTS, rows(day, r)
        old = day.run({**QUIET, "legs": legs(1), "dte_lot_mult": all2, "mtm_bank_target": 3500})
        assert bank_times(day, old) == ["11:01"], rows(day, old)


def test_tc_tsg2_0073_live_settings_replay_with_live_bank():
    """TC-TSG2-0073: live's own settings (strategy_loader's TSG_V2 defaults, ₹3,500 a lot) at 2 lots, taken
    through the parity translation the evening replay uses, bank at ₹7,000 as live does, and at 4,000 a
    lot (₹8,000) not at all on this day. The runner's default and live's default are the same figure."""
    import json
    from app.config.strategy_loader import DEFAULT_STRATEGY_CONFIGS
    from app.parity.parity_core import to_runner_config
    live = json.loads(json.dumps(DEFAULT_STRATEGY_CONFIGS["TSG_V2"]))
    assert TSG_V2_BT_DEFAULTS["mtm_bank_per_lot"] == live["mtm_bank_per_lot"] == 3500
    with Day() as day:
        cfg, _notes = to_runner_config("TSG_V2", {**live, "lots": 2, **QUIET}, day.d)
        assert "mtm_bank_target" not in cfg and cfg["mtm_bank_per_lot"] == 3500
        r = day.run(cfg)
        assert rows(day, r) == BANKED_2_LOTS, rows(day, r)
        cfg4, _ = to_runner_config("TSG_V2", {**live, "lots": 2, "mtm_bank_per_lot": 4000, **QUIET}, day.d)
        assert bank_times(day, day.run(cfg4)) == []


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("  PASS ", name)
            except Exception as e:
                fails += 1
                print("  FAIL ", name, type(e).__name__, str(e)[:600])
    print(f"\n{'ALL PASS' if not fails else f'{fails} FAILED'}")
    sys.exit(1 if fails else 0)
