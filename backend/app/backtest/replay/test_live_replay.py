# backend/app/backtest/replay/test_live_replay.py
#
# ── TRADE_REPLAY_LIVE_20261017 ── behavioural suite for Trade Replay on the
# Trades and Analytics pages.
#
# A throw-away HOME gets the REAL app.db migrations; rows are written into
# the REAL tables (paper_trades, vet_trades, tma2_trades, trades) and read
# back through the pages' OWN loaders. A synthetic corpus is built twice:
# SRC (what "Kite" knows) and the target corpus with holes (what the app
# has). A fake Kite serves SRC; the suite checks that the fill adds exactly
# the missing bars, never modifies an existing past row, upserts only today,
# reports expired contracts and a missing session, groups legs like the
# pages do, draws overlays on the saved Settings config, and that the route
# is admin-only on the REAL api_server app (driven as ASGI — no TestClient).
# ── TRADE_REPLAY_STREAM_20261017 ── + live mode: the forming bar from a
# sampled in-memory feed (never written), provisional indicator segments on
# the forming bar of each overlay's timeframe, the Kite bridge, live price
# lines and SL/TP distances, staleness, session gating, the sampler TTL, and
# the Dashboard lookup (find_keys + /api/replay/find).
# ── TRADE_REPLAY_WATCH_20261021 ── + watch mode: the strategy's live chart with
# no open position (build_watch + /api/replay/watch), find → "w|SID".
# ── TRADE_REPLAY_WAIT_20261029 ── + what each strategy is waiting for
# (waiting.py), cross-checked against the chart's own lines.
# ── TRADE_REPLAY_HOLD_20261030 ── + IN TRADE: each open position's exit
# conditions, SL and TP (waiting.explain_hold), same cross-checks.
# ── TRADE_REPLAY_METER_20261030 ── + the sentiment meter built from them.
# ── TRADE_REPLAY_LVB_20261030 ── + LVB levels (lvb_conditions), EMC setups
# consumed by a fill and the daily cap, money/timed formatting.
#
#   cd backend && PYTHONPATH=$PWD python3 app/backtest/replay/test_live_replay.py

import asyncio
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

FAILS = []
PASSES = [0]


def check(name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  PASS  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL  {name}  [{str(detail)[:300]}]")


TMP = tempfile.mkdtemp(prefix="live_replay_")
os.environ["HOME"] = TMP                     # app paths derive from Path.home() at import
IST = timezone(timedelta(hours=5, minutes=30))


def ts_of(d, hh, mm, ss=0):
    return int(datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=IST).timestamp())


from pathlib import Path                                   # noqa: E402
import app.backtest.repo.backtest_repo as BR               # noqa: E402
import app.backtest.data.candle_source as CS               # noqa: E402
DB = os.path.join(TMP, "backtest.db")
SRC = os.path.join(TMP, "src.db")
BR._db_path = lambda: Path(DB)
CS._backtest_db_path = lambda: Path(DB)
import app.backtest.replay.replay_core as RC               # noqa: E402
RC.runs_db_path = lambda: DB
import app.backtest.replay.live_replay as LR               # noqa: E402
_REAL_READ_LTP = LR._read_ltp                               # ── TRADE_REPLAY_WAIT_20261029 ── for the clock test
import app.backtest.backfill.kite_backfill as KB           # noqa: E402
KB.THROTTLE_S = 0.0
from app.backtest.replay.replay_synth import build         # noqa: E402
from app.db.sqlite import get_conn                         # noqa: E402
from app.db.migrations.runner import run_migrations        # noqa: E402
from app.event_bus.audit_logger import audit_muted         # noqa: E402

print("── 0. app.db (real migrations) + corpora")
APP = get_conn()
with audit_muted():
    run_migrations(APP)
check("app.db migrated in the throw-away HOME", str(TMP) in str(Path.home()))
build(SRC, date(2025, 1, 1), date(2025, 2, 28))
shutil.copy(SRC, DB)
D24, D25, D10 = date(2025, 2, 24), date(2025, 2, 25), date(2025, 2, 10)
src = sqlite3.connect(SRC)
src.row_factory = sqlite3.Row
exp = src.execute("SELECT expiry FROM backtest_candles_1m WHERE instrument_type='CE' AND ts>=? AND ts<? LIMIT 1",
                  (ts_of(D24, 9, 15), ts_of(D24, 9, 16))).fetchone()[0]
spot0915 = src.execute("SELECT open FROM backtest_candles_1m WHERE instrument_type='SPOT' AND ts=?",
                       (ts_of(D24, 9, 16),)).fetchone()[0]
atm = int(round(spot0915 / 50) * 50)
yy, mc = int(exp[2:4]), {"1": "1", "2": "2"}.get(str(int(exp[5:7])), str(int(exp[5:7])))
dd = exp[8:10]
S = lambda k, t: f"NIFTY{yy}{mc}{dd}{k}{t}"            # noqa: E731
SYMS = {"ce": S(atm + 150, "CE"), "pe": S(atm - 150, "PE"), "cew": S(atm + 300, "CE"), "pew": S(atm - 300, "PE"),
        "atm_ce": S(atm, "CE"), "atm_pe": S(atm, "PE"), "exp": S(atm + 250, "CE")}
have = {r[0] for r in src.execute("SELECT DISTINCT tradingsymbol FROM backtest_candles_1m WHERE expiry=?", (exp,))}
check("synthetic chain carries every symbol the suite trades", all(s in have for s in SYMS.values()),
      [s for s in SYMS.values() if s not in have])
TOK = {r[0]: r[1] for r in src.execute("SELECT DISTINCT tradingsymbol, instrument_token FROM backtest_candles_1m")}

# holes in the app's corpus: spot from 17 Feb on, the traded contracts on the
# trade days, and 10 Feb's spot afternoon (a partial past day) with one
# tampered morning bar that the fill must never touch.
tgt = sqlite3.connect(DB)
tgt.execute("DELETE FROM backtest_candles_1m WHERE instrument_type='SPOT' AND ts>=?", (ts_of(date(2025, 2, 17), 0, 0),))
for s in SYMS.values():
    tgt.execute("DELETE FROM backtest_candles_1m WHERE tradingsymbol=? AND ts>=?", (s, ts_of(D24, 0, 0)))
tgt.execute("DELETE FROM backtest_candles_1m WHERE instrument_type='SPOT' AND ts>=? AND ts<?",
            (ts_of(D10, 12, 0), ts_of(D10, 23, 0)))
TAMPER_TS = ts_of(D10, 10, 0)
tgt.execute("UPDATE backtest_candles_1m SET close=11111.11 WHERE instrument_type='SPOT' AND ts=?", (TAMPER_TS,))
tgt.commit()
tgt.close()


# ── fake Kite + dump + clock ──
class FakeKite:
    def __init__(self):
        self.calls = []
        self.bump = {}                       # (token, ts) → close override (today's forming bar moves)
        self.cut = None                      # serve nothing at/after this ts (today so far)

    def historical_data(self, instrument_token, from_date, to_date, interval, oi=False):
        self.calls.append((instrument_token, from_date[:10], to_date[:10]))
        tok = 1 if instrument_token == LR.SPOT_KITE_TOKEN else int(instrument_token)
        lo = int(datetime.fromisoformat(from_date).replace(tzinfo=IST).timestamp())
        hi = int(datetime.fromisoformat(to_date).replace(tzinfo=IST).timestamp())
        rows = src.execute("SELECT ts, open, high, low, close, volume, oi FROM backtest_candles_1m "
                           "WHERE instrument_token=? AND ts>=? AND ts<=? ORDER BY ts", (tok, lo, hi)).fetchall()
        out = []
        for r in rows:
            if self.cut and r["ts"] >= self.cut:
                continue
            out.append({"date": datetime.fromtimestamp(r["ts"], IST), "open": r["open"], "high": r["high"],
                        "low": r["low"], "close": self.bump.get((tok, r["ts"]), r["close"]),
                        "volume": r["volume"], "oi": r["oi"]})
        return out


KITE = FakeKite()
LR._kite = lambda: KITE
DUMP = {s: {"token": t, "underlying": "NIFTY", "instrument_type": s[-2:], "strike": float(s[len(f"NIFTY{yy}{mc}{dd}"):-2]),
            "expiry": exp} for s, t in TOK.items() if s.startswith("NIFTY") and s != SYMS["exp"] and s[-2:] in ("CE", "PE")}
LR._dump_by_sym = lambda: DUMP
NOW = [ts_of(date(2025, 3, 10), 12, 0)]
LR._now_ts = lambda: NOW[0]


def reset_fill_memory():
    LR._CHECKED.clear()
    LR._TODAY_AT.clear()


# ── rows in the REAL tables ──
def paper_row(pid, sid, sym, side, dirn, ent_ts, ent, ex_ts=None, ex=None, mode="PAPER", qty=65, sl=0.0, tp=0.0, token=None):
    APP.execute(
        "INSERT INTO paper_trades (paper_trade_id, strategy_name, trade_mode, symbol, token, side, entry_time, entry_price, "
        "candle_ts, sl_price, tp_price, rr, lots, lot_size, qty, exit_time, exit_price, exit_reason, pnl_points, pnl_value, "
        "total_charges, net_pnl, state, created_at, trade_direction) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (pid, sid, mode, sym, TOK.get(sym, 0) if token is None else token, side, ent_ts, ent, ent_ts, sl, tp, 0, qty // 65, 65, qty, ex_ts, ex,
         "EOD" if ex_ts else None, None, None, None, None, "CLOSED" if ex_ts else "OPEN", ent_ts, dirn))


def px(sym, ts, col="close"):
    r = src.execute(f"SELECT {col} FROM backtest_candles_1m WHERE tradingsymbol=? AND ts=?", (sym, ts)).fetchone()
    return float(r[0])


E24, X24 = ts_of(D24, 9, 16, 5), ts_of(D24, 15, 15, 2)
for i, (k, side, dirn) in enumerate((("ce", "CE", "SHORT"), ("pe", "PE", "SHORT"), ("cew", "CE", "LONG"), ("pew", "PE", "LONG"))):
    s = SYMS[k]
    paper_row(f"TSG-{i + 1}", "TSG_V1", s, side, dirn, E24, px(s, ts_of(D24, 9, 16)), X24, px(s, ts_of(D24, 15, 15)))
# a different strategy in the same minute must not join the TSG group
paper_row("ORB-1", "ORB_V1", SYMS["atm_ce"], "CE", "LONG", E24 + 20, px(SYMS["atm_ce"], ts_of(D24, 9, 16)),
          ts_of(D24, 10, 40), px(SYMS["atm_ce"], ts_of(D24, 10, 40)), sl=40.0, tp=160.0)
# an expired contract (not in the dump) that the corpus lacks
paper_row("ORB-EXP", "ORB_V1", SYMS["exp"], "CE", "LONG", ts_of(D24, 11, 0), px(SYMS["exp"], ts_of(D24, 11, 0)),
          ts_of(D24, 12, 0), px(SYMS["exp"], ts_of(D24, 12, 0)), token=0)
# BRK LIVE row in the generic paper table → shows on Analytics too
paper_row("BRK-L1", "BRK_V1", SYMS["atm_pe"], "PE", "LONG", ts_of(D24, 13, 5), px(SYMS["atm_pe"], ts_of(D24, 13, 5)),
          ts_of(D24, 14, 0), px(SYMS["atm_pe"], ts_of(D24, 14, 0)), mode="LIVE", sl=30.0)

# VET paper spread (vet_trades)
for role, k, dirn in (("MAIN", "atm_pe", "SHORT"), ("HEDGE", "pew", "LONG")):
    s = SYMS[k]
    APP.execute("INSERT INTO vet_trades (group_id, leg_role, mode, direction, tradingsymbol, token, instrument_type, strike, "
                "expiry, qty, lots, lot_size, entry_ts, entry_price, status, exit_ts, exit_price, exit_reason, pnl, charges, net_pnl) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("VG1", role, "PAPER", dirn, s, TOK[s], s[-2:], 0, exp, 650, 10, 65, ts_of(D24, 10, 5), px(s, ts_of(D24, 10, 5)),
                 "CLOSED", ts_of(D24, 14, 30), px(s, ts_of(D24, 14, 30)), "XOVER", 0, 0, 0))

# IC_V2 live condor in `trades` with group_id: 4 legs at 09:20 + an adjustment leg at 11:00
IC_LEGS = (("L1", "ce", "SHORT"), ("L2", "pe", "SHORT"), ("L3", "cew", "LONG"), ("L4", "pew", "LONG"))
for tc, k, dirn in IC_LEGS:
    s = SYMS[k]
    APP.execute("INSERT INTO trades (trade_id, strategy_id, slot, symbol, token, entry_time, entry_price, qty, buy_order_id, "
                "sl_price, tp_price, tp_mode, state, exit_time, exit_price, exit_reason, trade_direction, group_id, trade_class) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f"IC-{tc}", "IC_V2", s[-2:], s, TOK[s], ts_of(D24, 9, 20), px(s, ts_of(D24, 9, 20)), 650, "o", 0, 0, "MANUAL",
                 "CLOSED", ts_of(D24, 15, 10), px(s, ts_of(D24, 15, 10)), "EOD", dirn, "ICG1", tc))
s = SYMS["atm_ce"]
APP.execute("INSERT INTO trades (trade_id, strategy_id, slot, symbol, token, entry_time, entry_price, qty, buy_order_id, "
            "sl_price, tp_price, tp_mode, state, exit_time, exit_price, exit_reason, trade_direction, group_id, trade_class) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("IC-ADJ", "IC_V2", "CE", s, TOK[s], ts_of(D24, 11, 0), px(s, ts_of(D24, 11, 0)), 650, "o", 0, 0, "MANUAL",
             "CLOSED", ts_of(D24, 15, 10), px(s, ts_of(D24, 15, 10)), "ADJ", "SHORT", "ICG1", "ADJ1"))

# TMA_V2 paper spread entered 24 Feb, still OPEN (used with "today" = 25 Feb)
for dirn, k in (("SELL", "atm_ce"), ("BUY", "cew")):
    s = SYMS[k]
    APP.execute("INSERT INTO tma2_trades (group_id, mode, direction, tradingsymbol, token, instrument_type, strike, expiry, qty, "
                "entry_ts, entry_price, sl, tp, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("TG1", "PAPER", dirn, s, TOK[s], s[-2:], 0, exp, 650, ts_of(D24, 10, 30), px(s, ts_of(D24, 10, 30)),
                 (60.0 if dirn == "SELL" else None), (10.0 if dirn == "SELL" else None), "OPEN"))

# VET saved Settings (sealed trend_len 36; live tf key is signal_tf)
from app.config import strategy_loader as SL               # noqa: E402
(SL.STRATEGY_DIR / "VET_V1.json").write_text(json.dumps({"trend_len": 36, "signal_tf": 5, "ema_fast1": 10, "ema_fast2": 20}))


REC = os.path.join(TMP, "recorder", "NIFTY.db")            # ── DATA_RECORDER_20261029 ── fills land here


def _union():
    from app.recorder.rec_db import open_union_ro          # corpus ∪ recorder (what the replay reads)
    return open_union_ro(DB, "NIFTY")


def _db_count():
    c = sqlite3.connect(DB)
    try:
        return c.execute("SELECT COUNT(*), COALESCE(SUM(close), 0) FROM backtest_candles_1m").fetchone()
    finally:
        c.close()


def corpus_rows(where, params):
    c = _union()
    try:
        return c.execute(f"SELECT ts, open, high, low, close FROM backtest_candles_1m WHERE {where} ORDER BY ts", params).fetchall()
    finally:
        c.close()


def src_rows(where, params):
    return [tuple(r) for r in src.execute(f"SELECT ts, open, high, low, close FROM backtest_candles_1m WHERE {where} ORDER BY ts",
                                         params).fetchall()]


def rep(scope, key, **kw):
    with audit_muted():
        return LR.build_live_replay(scope, key, **kw)


DB_COUNT0 = _db_count()                                     # ── DATA_RECORDER_20261029 ──
print("── 1. Trades page: TSG strangle (paper_trades) + Kite fill")
SPOT_W = "instrument_type='SPOT' AND ts>=? AND ts<?"
check("before: the corpus has no spot bars for 24 Feb", not corpus_rows(SPOT_W, (ts_of(D24, 0, 0), ts_of(D24, 23, 0))))
r = rep("trades", "TSG-2")
check("replay ok", r.get("ok"), r)
g = r.get("group") or {}
check("group = the four TSG legs (ORB in the same minute excluded)", sorted(g.get("ids") or []) == ["TSG-1", "TSG-2", "TSG-3", "TSG-4"], g.get("ids"))
check("trade_id echoes the page key", r.get("trade_id") == "TSG-2")
check("strategy is TSG_V1, scope trades, source live", (r.get("strategy_id"), r.get("scope"), r.get("source")) == ("TSG_V1", "trades", "live"))
check("basket MTM view offered for the strangle", any(v["key"] == "basket" for v in r.get("views") or []))
check("8 entry/exit markers", len(r.get("markers") or []) == 8, len(r.get("markers") or []))
spot = corpus_rows(SPOT_W, (ts_of(D24, 0, 0), ts_of(D24, 23, 0)))
check("after: 24 Feb spot bars added = Kite's bars, exactly", [tuple(x) for x in spot] == src_rows("instrument_token=1 AND ts>=? AND ts<?", (ts_of(D24, 0, 0), ts_of(D24, 23, 0))), len(spot))
check("spot written under the corpus's existing spot identity (no duplicate SPOT token)",
      {x[0] for x in _union().execute("SELECT DISTINCT instrument_token FROM backtest_candles_1m WHERE instrument_type='SPOT'")} == {1})
leg = corpus_rows("tradingsymbol=? AND ts>=? AND ts<?", (SYMS["ce"], ts_of(D24, 0, 0), ts_of(D24, 23, 0)))
check("leg bars added for the trade day", [tuple(x) for x in leg] == src_rows("tradingsymbol=? AND ts>=? AND ts<?", (SYMS["ce"], ts_of(D24, 0, 0), ts_of(D24, 23, 0))), len(leg))
check("payload spot pane has the trade day's bars", len(r["spot"]["bars"]) >= 370, len(r["spot"]["bars"]))
check("notes say what was added from Kite", any("added from Kite" in n for n in r.get("notes") or []), r.get("notes"))
check("net = Σ(gross − charges) of the legs", abs(g["net"] - sum(l["net"] for l in g["legs"])) < 0.05)
check("payload is JSON-serialisable", bool(json.dumps(r)))

print("── 2. past rows are never modified; partial past day completed")
tam = corpus_rows("instrument_type='SPOT' AND ts=?", (TAMPER_TS,))
check("tampered 10 Feb 10:00 bar untouched (INSERT OR IGNORE)", tam and abs(tam[0][4] - 11111.11) < 1e-6, tam)
aft = corpus_rows(SPOT_W, (ts_of(D10, 12, 0), ts_of(D10, 23, 0)))
check("10 Feb afternoon (warm-up window) filled", len(aft) == len(src_rows("instrument_token=1 AND ts>=? AND ts<?", (ts_of(D10, 12, 0), ts_of(D10, 23, 0)))) and len(aft) > 100, len(aft))

print("── 2b. DATA_RECORDER_20261029: fills land in the recorder; backtest.db never written")
check("backtest.db unchanged by every fill so far (rows and Σclose)", _db_count() == DB_COUNT0, (_db_count(), DB_COUNT0))
_rc = sqlite3.connect(REC)
_rspot = [tuple(x) for x in _rc.execute("SELECT ts, open, high, low, close FROM backtest_candles_1m WHERE instrument_type='SPOT' "
                                        "AND ts>=? AND ts<? ORDER BY ts", (ts_of(D24, 0, 0), ts_of(D24, 23, 0)))]
check("the recorder holds 24 Feb spot = Kite's bars", _rspot == src_rows("instrument_token=1 AND ts>=? AND ts<?",
      (ts_of(D24, 0, 0), ts_of(D24, 23, 0))) and len(_rspot) > 300, len(_rspot))
check("the recorder never copies a minute the corpus holds (10 Feb morning stays corpus-only)",
      not _rc.execute("SELECT 1 FROM backtest_candles_1m WHERE instrument_type='SPOT' AND ts>=? AND ts<?",
                      (ts_of(D10, 9, 0), ts_of(D10, 12, 0))).fetchone())
check("…but it does hold the 10 Feb afternoon the corpus lacked",
      _rc.execute("SELECT COUNT(*) FROM backtest_candles_1m WHERE instrument_type='SPOT' AND ts>=? AND ts<?",
                  (ts_of(D10, 12, 0), ts_of(D10, 23, 0))).fetchone()[0] > 100)
check("the recorder carries its own schema (band / day_status / session_config / meta)",
      {r[0] for r in _rc.execute("SELECT name FROM sqlite_master WHERE type='table'")} >=
      {"backtest_candles_1m", "band", "day_status", "pull_log", "session_config", "meta"})
_rc.close()

print("── 3. second open: nothing asked again")
n0 = len(KITE.calls)
r = rep("trades", "TSG-1")
check("replay ok again", r.get("ok"))
check("no Kite call on a second open (complete / already asked)", len(KITE.calls) == n0, KITE.calls[n0:])

print("── 4. VET paper spread (vet_trades) — overlays on the saved Settings config")
r = rep("trades", "vet_trades:1")
check("VET replay ok", r.get("ok"), r)
check("main + wing grouped", sorted(r["group"]["ids"]) == ["vet_trades:1", "vet_trades:2"], r["group"]["ids"])
check("indicator builder ran (no overlay failure note)", not any("overlay unavailable" in n for n in r["notes"]), r["notes"])
check("drawn with Settings trend_len 36 (not the backtest default)", "SMA36" in (r.get("config_brief") or ""), r.get("config_brief"))
check("spot pane carries the VET channel overlays", any(o.get("id") == "channel" for o in r["spot"]["overlays"]))
check("parity detail says Settings-config", "Settings" in (r["parity"].get("detail") or ""), r["parity"])
check("note warns the config may differ from the trade's", any("current Settings" in n for n in r["notes"]), r["notes"])
check("SHORT main leg is short in the payload", any(l["short"] for l in r["group"]["legs"]))

print("── 5. Analytics: IC condor by group_id, BRK LIVE row from the paper table")
r = rep("analytics", "IC-L3")
check("IC replay ok", r.get("ok"), r)
check("condor grouped by group_id incl. the later adjustment leg", sorted(r["group"]["ids"]) == ["IC-ADJ", "IC-L1", "IC-L2", "IC-L3", "IC-L4"], r["group"]["ids"])
check("leg labels carry the trade_class tag", any("L1" in (v.get("label") or "") for v in r["views"]), [v.get("label") for v in r["views"]])
check("IC default view is the basket", r.get("default_view") == "basket")
prim = next(l for l in r["group"]["legs"] if l["id"] == r["group"]["primary_id"])
check("the condor is led by an opening leg, not the 11:00 adjustment", prim["key"] != "IC-ADJ" and prim["entry_ts"] == ts_of(D24, 9, 20), prim)
r = rep("analytics", "BRK-L1")
check("BRK LIVE row found on Analytics", r.get("ok") and r["group"]["ids"] == ["BRK-L1"], r.get("error"))
r = rep("trades", "BRK-L1")
check("…and on the Trades page (it lists paper_trades of every mode)", r.get("ok"))
check("an Analytics key is not looked up on the Trades page", rep("trades", "IC-L1").get("status") == 404)
# ── IC_PAPER_GROUP_20261118 (DEF-065): a PAPER condor in paper_trades groups by its group_id too — opening the
#    later adjustment leg (as the Dashboard card does) must replay the whole condor, not that leg alone
for _k, _sym, _side, _dirn, _ts in (("PIC-L1", SYMS["atm_ce"], "CE", "SHORT", ts_of(D24, 9, 20)), ("PIC-L2", SYMS["atm_pe"], "PE", "SHORT", ts_of(D24, 9, 20)),
                                   ("PIC-L3", SYMS["cew"], "CE", "LONG", ts_of(D24, 9, 20)), ("PIC-L4", SYMS["pew"], "PE", "LONG", ts_of(D24, 9, 20)),
                                   ("PIC-L2ADJ", SYMS["pew"], "PE", "LONG", ts_of(D24, 11, 0))):
    paper_row(_k, "IC_V1", _sym, _side, _dirn, _ts, px(_sym, _ts), X24, px(_sym, ts_of(D24, 15, 15)), qty=650)   # closed: keeps later open-position sections clean
    APP.execute("UPDATE paper_trades SET group_id='PG1', trade_class=? WHERE paper_trade_id=?", (_k.split("-")[1], _k))
APP.commit()
r = rep("trades", "PIC-L2ADJ")
check("Trades page: paper IC condor grouped by group_id from its 11:00 adjustment leg",
      r.get("ok") and sorted(r["group"]["ids"]) == ["PIC-L1", "PIC-L2", "PIC-L2ADJ", "PIC-L3", "PIC-L4"], r.get("group", {}).get("ids") if r.get("ok") else r)
check("…led by an opening leg, not the adjustment", r.get("ok") and next(l for l in r["group"]["legs"] if l["id"] == r["group"]["primary_id"])["key"] != "PIC-L2ADJ")

print("── 6. open position, 'today' = 25 Feb 13:00:05 — upsert only today")
reset_fill_memory()
NOW[0] = ts_of(D25, 13, 0, 5)          # 12:59 closed 5 s ago (≥ CLOSE_GRACE_S) — writable
KITE.cut = ts_of(D25, 13, 0)
r = rep("trades", "tma2_trades:1")
check("open TMA_V2 replay ok", r.get("ok"), r)
check("window runs from the entry day to today", r["window"]["days"][:1] == [D24.isoformat()] and r["window"]["days"][-1] == D25.isoformat(), r["window"]["days"])
check("open legs reported", r["group"]["open_legs"] == 2 and any("still open" in n for n in r["notes"]), r["notes"])
check("no exit markers for open legs", not any(m["kind"] == "exit" for m in r["markers"]))
today_bars = corpus_rows("tradingsymbol=? AND ts>=? AND ts<?", (SYMS["atm_ce"], ts_of(D25, 0, 0), ts_of(D25, 23, 0)))
check("today's bars so far are in the corpus", today_bars and today_bars[-1][0] == ts_of(D25, 12, 59), today_bars[-1:] if today_bars else None)
last_ts = ts_of(D25, 12, 59)
KITE.bump[(TOK[SYMS["atm_ce"]], last_ts)] = 777.77
LR.TODAY_REFRESH_S = 0
r = rep("trades", "tma2_trades:2")
moved = corpus_rows("tradingsymbol=? AND ts=?", (SYMS["atm_ce"], last_ts))
check("today's forming bar is UPDATED on a re-pull (upsert)", moved and abs(moved[0][4] - 777.77) < 1e-6, moved)
LR.TODAY_REFRESH_S = 10 ** 6
n0 = len(KITE.calls)
rep("trades", "tma2_trades:1")
check("today is not re-pulled inside the refresh interval", len(KITE.calls) == n0, KITE.calls[n0:])
KITE.cut = None
NOW[0] = ts_of(date(2025, 3, 10), 12, 0)

print("── 7. expired contract the corpus lacks")
r = rep("trades", "ORB-EXP")
check("replay still ok", r.get("ok"), r)
check("note names the contract and says no Kite token", any(SYMS["exp"] in n and "no Kite token" in n for n in r["notes"]), r["notes"])
check("nothing invented for it", not corpus_rows("tradingsymbol=? AND ts>=?", (SYMS["exp"], ts_of(D24, 0, 0))))
APP.execute("UPDATE paper_trades SET token=? WHERE paper_trade_id='ORB-EXP'", (TOK[SYMS["exp"]],))
reset_fill_memory()
r = rep("trades", "ORB-EXP")
check("a token stored on the row is used when the dump lacks the contract",
      len(corpus_rows("tradingsymbol=? AND ts>=? AND ts<?", (SYMS["exp"], ts_of(D24, 0, 0), ts_of(D24, 23, 0)))) > 300, r["notes"])

print("── 8. no Kite session")
reset_fill_memory()
for _p in (DB, REC):                                       # ── DATA_RECORDER_20261029 ── a hole in the union
    c = sqlite3.connect(_p)
    c.execute("DELETE FROM backtest_candles_1m WHERE tradingsymbol=? AND ts>=?", (SYMS["atm_ce"], ts_of(D24, 0, 0)))
    c.commit()
    c.close()
LR._kite = lambda: None
r = rep("trades", "ORB-1")
check("replay ok without Kite", r.get("ok"), r)
check("note says corpus only", any("no Kite session" in n for n in r["notes"]), r["notes"])
LR._kite = lambda: KITE
n0 = len(KITE.calls)
r = rep("trades", "ORB-1", fill=False)
check("fill=False never calls Kite", len(KITE.calls) == n0)

print("── 9. route on the REAL api_server app (ASGI, no TestClient)")
import app.api_server as API                               # noqa: E402
from app.license import license_state                      # noqa: E402
_real_level = license_state.ui_level


def call(path, qs, level):
    license_state.ui_level = lambda: level
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(m):
        sent.append(m)
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http",
             "path": path, "raw_path": path.encode(), "query_string": qs.encode(), "headers": [],
             "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 8000), "root_path": ""}
    with audit_muted():
        asyncio.run(API.app(scope, receive, send))
    status = next(m["status"] for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, body


st, body = call("/api/replay/trade", "scope=trades&key=TSG-1&fill=0", "admin")
check("admin → 200 with the payload", st == 200 and json.loads(body).get("ok"), (st, body[:200]))
st, _ = call("/api/replay/trade", "scope=trades&key=TSG-1&fill=0", "standard")
check("non-admin → 403 (router behind _require_admin_ui)", st == 403, st)
st, _ = call("/api/replay/trade", "scope=nope&key=TSG-1", "admin")
check("bad scope → 400", st == 400, st)
st, _ = call("/api/replay/trade", "scope=analytics&key=NOPE", "admin")
check("unknown key → 404", st == 404, st)
st, _ = call("/api/backtest/coverage", "", "standard")
check("backtest wall unchanged (non-admin 403)", st == 403, st)
license_state.ui_level = _real_level

print("── 11. live mode — forming bar + provisional indicators (TRADE_REPLAY_STREAM_20261017)")
LR._TRACKER_THREAD = False
LR.TODAY_REFRESH_S = 30
reset_fill_memory()
LTP = {}
LR._read_ltp = lambda ident: (LTP[ident], NOW[0]) if ident in LTP else None
MONO = [1000.0]
LR._mono = lambda: MONO[0]
CE, CEW = SYMS["atm_ce"], SYMS["cew"]
KITE.cut = None
seq = [(1, 23400.0, 80.0, 20.0), (10, 23410.0, 82.0, 21.0), (20, 23395.0, 79.0, 19.5), (30, 23405.0, 81.0, 20.5)]
for k, (sec, sp_, ce_, cew_) in enumerate(seq):
    NOW[0] = ts_of(D25, 13, 4, sec)
    LTP.update({LR.SPOT_IDENT: sp_, CE: ce_, CEW: cew_})
    if k == 0:
        LR._TRACKER.touch([LR.SPOT_IDENT, CE, CEW])
    else:
        LR._TRACKER.sample_once()
F = ts_of(D25, 13, 4)
r = rep("trades", "tma2_trades:1", live=True)
lv = r.get("live") or {}
check("live replay ok and active in session", r.get("ok") and lv.get("active"), (r.get("error"), lv))
check("forming minute = 13:04", lv.get("forming_ts") == F, lv.get("forming_ts"))
check("leg forming bar = sampled o/h/l/c", r["legs_bars"][CE][-1] == [F, 80.0, 82.0, 79.0, 81.0], r["legs_bars"][CE][-1:])
check("spot forming bar = sampled o/h/l/c", r["spot"]["bars"][-1] == [F, 23400.0, 23410.0, 23395.0, 23405.0], r["spot"]["bars"][-1:])
check("forming bar never written to the corpus", not corpus_rows("tradingsymbol=? AND ts>=?", (CE, F)))
check("Kite fill wrote the closed 13:03 minute", bool(corpus_rows("tradingsymbol=? AND ts=?", (CE, ts_of(D25, 13, 3)))))
check("…and nothing at/after the forming minute even though Kite served it",
      not corpus_rows("instrument_type='SPOT' AND ts>=? AND ts<?", (F, ts_of(D25, 23, 0))))
prov = [o for o in r["spot"]["overlays"] if o.get("provisional")]
b0 = ts_of(D25, 13, 0)        # 5m bucket holding 13:04 (09:15 grid)
check("TMA_V2 spot indicators carry provisional segments", len(prov) >= 1, [o.get("id") for o in r["spot"]["overlays"]])
check("provisional points sit on the forming 5m bar, joined to the last closed point",
      all(int(p[0]) >= b0 for o in prov for p in o["points"][1:]) and all(int(o["points"][0][0]) < b0 for o in prov),
      [o["points"][:3] for o in prov])
closed_lines = [o for o in r["spot"]["overlays"] if o.get("type") == "line" and not o.get("provisional")]
check("closed parts end before the forming bar", all(int(p[0]) < b0 for o in closed_lines for p in o["points"]))
check("provisional and closed parts share a label (one legend chip)",
      {o["label"] for o in prov} <= {o["label"] for o in closed_lines})
live_spot = [o for o in r["spot"]["overlays"] if o.get("kind") == "live"]
check("live price line on the spot pane", live_spot and live_spot[0]["value"] == 23405.0, live_spot)
live_leg = [l for l in r["premium"]["levels"].get(CE, []) if l.get("kind") == "live"]
check("LTP line on the leg's pane", live_leg and live_leg[0]["value"] == 81.0, live_leg)
ll = {x["symbol"]: x for x in lv.get("legs") or []}
check("live.legs: short label strike+type", ll.get(CE, {}).get("label") == CE[-7:], ll.get(CE))
check("live lines keep a stable legend label; the price rides on the axis tag",
      live_spot[0]["label"] == "live price" and live_spot[0]["tag"] == "live 23405.00" and live_leg[0]["label"] == "LTP")
check("live.legs: SL distance and pct", ll.get(CE, {}).get("sl_dist") == 21.0 and abs(ll[CE]["sl_pct"] - 25.93) < 0.01, ll.get(CE))
check("live.legs: short leg P&L at LTP", ll[CE]["pnl"] == round((ll[CE]["entry"] - 81.0) * 650, 2), ll[CE])
check("feed fresh → not stale", lv.get("stale") is False and lv.get("max_age_s") == 0, lv)
check("provisional padding stripped: nothing after the forming minute in the payload",
      all(b[0] <= F for b in r["spot"]["bars"]) and all(b[0] <= F for v in r["legs_bars"].values() for b in v)
      and all(int(p[0]) <= F for o in r["spot"]["overlays"] for p in (o.get("points") or []))
      and all(p[0] <= F for p in ((r.get("mtm") or {}).get("path") or [])))
NOW[0] = ts_of(D25, 13, 5, 5)
LTP.update({LR.SPOT_IDENT: 23401.0, CE: 83.0, CEW: 21.5})
LR._TRACKER.sample_once()
NOW[0] = ts_of(D25, 13, 5, 8)
LR.LIVE_GAP_S = 10 ** 6
r = rep("trades", "tma2_trades:1", live=True)
bars = {b[0]: b for b in r["legs_bars"][CE]}
check("a closed minute Kite has not served yet is bridged by the sampler", bars.get(F) == [F, 80.0, 82.0, 79.0, 81.0], bars.get(F))
check("new forming minute 13:05", r["live"]["forming_ts"] == ts_of(D25, 13, 5) and bars.get(ts_of(D25, 13, 5), [0])[4] == 83.0)
prov = [o for o in r["spot"]["overlays"] if o.get("provisional")]
b5 = ts_of(D25, 13, 5)
check("mid-bucket (13:05 of the 13:05–13:09 bar): TMA's completed-bar code still values the forming 5m bar",
      len(prov) >= 1 and all(int(p[0]) == b5 for o in prov for p in o["points"][1:]), [o["points"][-2:] for o in prov])
check("…and draws nothing past it", all(int(p[0]) <= b5 for o in r["spot"]["overlays"] for p in (o.get("points") or [])))
LR.LIVE_GAP_S = 0
r = rep("trades", "tma2_trades:1", live=True)
bars = {b[0]: b for b in r["legs_bars"][CE]}
src_1304 = src_rows("tradingsymbol=? AND ts=?", (CE, F))[0]
check("once Kite serves the minute, the corpus bar wins", tuple(bars[F]) == src_1304, (bars[F], src_1304))
LR.LIVE_GAP_S = 5
LTP.pop(CEW)
LR._TRACKER.bars.pop(CEW, None)
LR._TRACKER.last.pop(CEW, None)
r = rep("trades", "tma2_trades:1", live=True)
check("a leg without a live price is flagged (stale + note)", CEW in r["live"]["no_feed"] and r["live"]["stale"]
      and any("no live price" in n for n in r["notes"]), r["live"])
r = rep("trades", "tma2_trades:1")
check("live=False → snapshot only (no forming, no provisional)", r["live"]["active"] is False
      and not any(o.get("provisional") for o in r["spot"]["overlays"]))
r = rep("trades", "TSG-1", live=True)
check("closed trade with live=1 → not live", r["live"]["active"] is False and r["live"]["open"] is False)
NOW[0] = ts_of(D25, 15, 45)
r = rep("trades", "tma2_trades:1", live=True)
check("after 15:30 → not live, says market closed", r["live"]["active"] is False and r["live"]["session"] is False)
MONO[0] += 1000
LR._TRACKER.sample_once()
check("sampler drops instruments nobody polls (TTL)", not LR._TRACKER.watch, LR._TRACKER.watch)
NOW[0] = ts_of(date(2025, 3, 10), 12, 0)
KITE.cut = None

print("── 12. Dashboard lookup (find_keys)")
with audit_muted():
    f = LR.find_keys(strategy="TMA_V2")
check("by strategy → its newest open group, Trades-prefixed", f.get("ok") and f["key"] in ("t|tma2_trades:1", "t|tma2_trades:2"), f)
check("nav = the strategy's rows in entry order, then its live chart", f["nav"] == ["t|tma2_trades:1", "t|tma2_trades:2", "w|TMA_V2"], f["nav"])
with audit_muted():
    f = LR.find_keys(symbol=SYMS["ce"], entry_ts=E24)
check("by symbol + entry time → that row (TSG leg, not the IC leg 4 min later)", f.get("key") == "t|TSG-1", f)
with audit_muted():
    f = LR.find_keys(strategy="IC_V2")
check("no open IC group → watch key, IC rows (a|-prefixed) before it", f.get("key") == "w|IC_V2" and f.get("watch")
      and all(k.startswith("a|IC-") for k in f["nav"][:-1]) and f["nav"][-1] == "w|IC_V2", f)
with audit_muted():
    f = LR.find_keys(strategy="BRK_V1")
check("a row on both pages is listed once (as Trades)", f["nav"] == ["t|BRK-L1", "w|BRK_V1"], f)
with audit_muted():
    f = LR.find_keys(strategy="TSG_V1", book="LIVE")
check("no open TSG position in that book → watch", f.get("key") == "w|TSG_V1", f)
with audit_muted():
    f = LR.find_keys(symbol="NOPE", entry_ts=1)
check("nothing near → 404", f.get("status") == 404)

print("── 12b. watch mode — the strategy's chart with no open position (TRADE_REPLAY_WATCH_20261021)")
reset_fill_memory()
NOW[0] = ts_of(D25, 13, 20, 30)          # later than anything section 11 wrote
LTP = {LR.SPOT_IDENT: 23400.0}
LR._TRACKER.bars.clear(); LR._TRACKER.last.clear(); LR._TRACKER.watch.clear()
w = rep_w = None
with audit_muted():
    w = LR.build_watch("VET_V1", live=True)
check("watch ok, live in session", w.get("ok") and w["live"]["active"] and w["watch"]["day"] == D25.isoformat(), (w.get("error"), w.get("live")))
check("previous + current session drawn", w["window"]["days"] == [D24.isoformat(), D25.isoformat()], w["window"]["days"])
check("no legs, markers, levels or lower pane", w["group"]["legs"] == [] and w["markers"] == [] and w["views"] == []
      and w["legs_bars"] == {} and w["premium"]["levels"] == {} and w["mtm"] is None)
check("VET channel drawn on spot with Settings trend_len 36", "SMA36" in (w.get("config_brief") or "")
      and any(o.get("id") == "channel" for o in w["spot"]["overlays"]), w.get("config_brief"))
check("forming spot bar at 13:20 from the feed", w["spot"]["bars"][-1][0] == ts_of(D25, 13, 20) and w["spot"]["bars"][-1][4] == 23400.0, w["spot"]["bars"][-1])
check("provisional segments on the forming 5m bar", any(o.get("provisional") for o in w["spot"]["overlays"]))
check("live price line, no leg chips", any(o.get("kind") == "live" for o in w["spot"]["overlays"]) and w["live"]["legs"] == [])
check("frame = the last 2½ h up to now", w["group"]["entry_ts"] == ts_of(D25, 13, 20, 30) - 150 * 60 and w["group"]["exit_ts"] is None)
check("Kite fill ran spot-only (no 'no Kite token' note)", not any("no Kite token" in n for n in w["notes"]), w["notes"])
check("Kite wrote the closed minutes, nothing for the forming one",
      bool(corpus_rows("instrument_type='SPOT' AND ts=?", (ts_of(D25, 13, 19),)))
      and not corpus_rows("instrument_type='SPOT' AND ts>=? AND ts<?", (ts_of(D25, 13, 20), ts_of(D25, 23, 0))))
with audit_muted():
    w = LR.build_watch("TSG_V1", live=True)
check("time/premium strategies: spot only, says so", w.get("ok") and any("spot only" in n for n in w["notes"]), w.get("notes"))
NOW[0] = ts_of(D25, 8, 50)
with audit_muted():
    w = LR.build_watch("TMA_V2", live=True)
check("before 09:15 → the previous session, not live", w.get("ok") and w["watch"]["day"] == D24.isoformat() and not w["live"]["active"], (w.get("watch"), w.get("live")))
NOW[0] = ts_of(date(2025, 3, 1), 11, 0)       # a Saturday
with audit_muted():
    w = LR.build_watch("TMA_V2", live=True)
check("weekend → the last session (Kite-filled), not live", w.get("ok") and w["watch"]["day"] == "2025-02-28" and not w["live"]["active"], w.get("watch"))
with audit_muted():
    w = LR.build_watch("", live=True)
check("strategy required", w.get("status") == 400)
NOW[0] = ts_of(date(2025, 3, 10), 12, 0)

print("── 12c. what the strategy is waiting for (TRADE_REPLAY_WAIT_20261029)")
import app.backtest.replay.waiting as WT                    # noqa: E402
reset_fill_memory()
LR._TRACKER.bars.clear(); LR._TRACKER.last.clear(); LR._TRACKER.watch.clear()
LTP = {LR.SPOT_IDENT: 23300.0}


def watch(sid, hh, mm, ss=30, live=True):
    NOW[0] = ts_of(D25, hh, mm, ss)
    with audit_muted():
        return LR.build_watch(sid, live=live)


def last_line(w, label):
    pts = [o["points"] for o in w["spot"]["overlays"] if o.get("label") == label and o.get("type") == "line" and not o.get("provisional")]
    return pts[0][-1][1] if pts and pts[0] else None


w = watch("TMA_V2", 11, 2)
wt = w.get("waiting") or {}
check("TMA_V2: waiting block with headline, items, provisional", wt.get("status") in ("waiting", "blocked") and wt.get("headline")
      and len(wt.get("items") or []) >= 7 and wt.get("provisional"), wt)
it = {x["text"]: x for x in wt["items"]}
d1355 = last_line(w, "EMA 13") - last_line(w, "EMA 55")
check("TMA_V2: EMA13−EMA55 in the checklist = the chart's own lines", it["E2 · EMA13 > EMA55"]["value"] == f"{d1355:+,.1f}",
      (it["E2 · EMA13 > EMA55"], d1355))
check("TMA_V2: ✓/✗ follow the needed sign (E2 > 0, E1 < 0)", it["E2 · EMA13 > EMA55"]["ok"] == (d1355 > 0)
      and it["E1 · EMA13 < EMA55"]["ok"] == (d1355 < 0))
check("TMA_V2: live gates shown (extension band 0.8%, EMA144 slope)", any("extension ≤ 0.8%" in x for x in it)
      and any("EMA144 slope" in x for x in it), list(it))
check("TMA_V2: action follows the live credit-spread config", "SELL PE + hedge" in (wt.get("action") or ""), wt.get("action"))
check("TMA_V2: as_of = close of the last CLOSED 5m bar", wt["as_of_ts"] == ts_of(D25, 11, 0), wt.get("as_of_ts"))
standing = None
for hh in range(9, 15):
    for mm in (20, 50):
        x = watch("TMA_V2", hh, mm).get("waiting") or {}
        if "has stood since" in (x.get("headline") or ""):
            standing = x
            break
    if standing:
        break
check("TMA_V2: a standing stack says V2 waits for it to break and re-form",
      standing is not None and "break" in standing["items"][0]["text"], standing and standing["headline"])
# ── TRADE_REPLAY_WAIT_FIX1_20261029 ── the break is the WEAKEST pair, not always 13/55
_opp = [x for x in standing["items"][1:4]]
_weak = min(_opp, key=lambda x: abs(float(x["value"].replace(",", ""))))
check("TMA_V2: break item = the pair with the smallest gap (any pair breaks a strict stack)",
      standing["items"][0]["value"] == _weak["value"] and _weak["text"].split(" · ")[1].split()[0] in standing["items"][0]["text"],
      (standing["items"][0], _weak))
# ── TMA2_TEST_WINDOW_20261212 ── DEF-154: watch 2 min after the live TMA_V2 entry end
# (session_end, 15:10 since v12.0.62 / TMA2_DEFAULTS_TR_20261211), not a fixed 15:05
_tma_end = SL.load_strategy_config("TMA_V2").get("session_end") or "15:00"
_TMA_SHUT = divmod(int(_tma_end[:2]) * 60 + int(_tma_end[3:5]) + 2, 60)
w = watch("TMA_V2", *_TMA_SHUT)
check(f"TMA_V2: after the entry end ({_tma_end}) the entry window is reported closed", w["waiting"]["status"] == "blocked"
      and w["waiting"]["headline"].startswith("Entry window closed"), w["waiting"]["headline"])
w = watch("VET_V1", 11, 2)
wt = w["waiting"]
band = [o for o in w["spot"]["overlays"] if o.get("id") == "channel"][0]
top = [p for p in band["upper"] if p[0] < ts_of(D25, 11, 0)][-1][1]
check("VET: channel top in the checklist = the chart's band", f"{top:,.1f}" in wt["items"][0]["text"], (wt["items"][0], top))
check("VET: headline names the condition and the target side", "Condition" in wt["headline"] and ("SELL PE" in wt["headline"]
      or "SELL CE" in wt["headline"] or "flat" in wt["headline"]), wt["headline"])
check("VET: a condition held from a previous session is dated", "Mon" in wt["headline"] or "since 1" in wt["headline"]
      or "since 0" in wt["headline"], wt["headline"])
w = watch("EMC_V1", 11, 2)
wt = w["waiting"]
gap = last_line(w, "EMA 7") - last_line(w, "EMA 20")
check("EMC: EMA7−EMA20 gap = the chart's lines", wt["items"][0]["value"] == f"{gap:+,.1f}", (wt["items"][0], gap))
check("EMC: names the next arming cross", ("DOWN" if gap > 0 else "UP") in wt["headline"] or "armed" in wt["headline"], wt["headline"])
check("TSG: time-based entry at 09:16", "09:16" in watch("TSG_V1", 11, 2)["waiting"]["headline"])
# ── TRADE_REPLAY_WAIT_FIX1_20261029 ── mid-5m-bar (11:01:30 → bar 11:00–11:05) while the
# 15m padding runs to 11:15: the provisional line is about THIS bar only
for _sid in ("TMA_V2", "VET_V1", "EMC_V1", "TMA_V1"):
    _p = watch(_sid, 11, 1)["waiting"].get("provisional") or ""
    check(f"{_sid}: provisional names the forming bar's own close (11:05, not a padded 11:15)", "closes 11:05" in _p, _p)
check("EMC watch: trade-only builder notes dropped", not any("not found in the drawn sessions" in n
      for n in watch("EMC_V1", 11, 2)["notes"]))
check("ORB: not wired yet — says so with its entry rule", watch("ORB_V1", 11, 2)["waiting"]["status"] == "unknown"
      and "entry rule" in watch("ORB_V1", 11, 2)["waiting"]["headline"])
check("market closed: no provisional line", watch("TMA_V2", 16, 0)["waiting"]["provisional"] is None)
_orig = WT.EXPLAINERS["TMA_V2"]
WT.EXPLAINERS["TMA_V2"] = lambda *a: 1 / 0
w = watch("TMA_V2", 11, 2)
check("an explainer failure never breaks the chart (note instead)", w.get("ok") and "waiting" not in w
      and any("entry-condition status unavailable" in n for n in w["notes"]), w.get("notes"))
WT.EXPLAINERS["TMA_V2"] = _orig
import time as _t                                           # noqa: E402
from app.marketdata.market_indices_state import MarketIndicesState as _MIS   # noqa: E402
_MIS._ltp["NIFTY"] = 23456.0
_MIS._ltp_ws_ts["NIFTY"] = _t.monotonic() - 3.0
r_ = _REAL_READ_LTP(LR.SPOT_IDENT)
check("spot freshness: monotonic stamp converted to epoch (age ≈ 3 s, not seconds since boot)",
      r_ and abs((_t.time() - r_[1]) - 3.0) < 0.5, r_)
NOW[0] = ts_of(date(2025, 3, 10), 12, 0)

print("── 12d. DTE of a live position whose expiry is past the corpus (TRADE_REPLAY_WAIT_FIX2_20261029)")
# the synthetic corpus ends Fri 28 Feb 2025; a contract expiring Thu 6 Mar →
# sessions 3, 4, 5, 6 Mar = 4 (the corpus calendar alone said 0)
_leg = {"entry_ts": ts_of(date(2025, 2, 28), 10, 0), "expiry": "2025-03-06"}
check("DTE counts NSE sessions past the corpus end (4, not 0)", RC._dte("NIFTY", [_leg]) == 4, RC._dte("NIFTY", [_leg]))
_leg2 = {"entry_ts": ts_of(D24, 10, 0), "expiry": exp}
from app.backtest.repo.trading_calendar import sessions_to_expiry as _s2x, trading_dates as _tdates   # noqa: E402
_cal_only = _s2x(_tdates("NIFTY", db_path=DB), D24.isoformat(), exp)
check("DTE for an expiry inside the corpus = the corpus calendar's own count (unchanged)",
      RC._dte("NIFTY", [_leg2]) == _cal_only and _cal_only is not None, (RC._dte("NIFTY", [_leg2]), _cal_only))
check("EMC watch: intrabar-entry trade note dropped", not any("the entry can precede" in n
      for n in watch("EMC_V1", 11, 2)["notes"]))
NOW[0] = ts_of(date(2025, 3, 10), 12, 0)

print("── 13. stream routes on the REAL api_server app")
st, body = call("/api/replay/find", "strategy=TSG_V1", "admin")
check("find: admin → 200", st == 200 and json.loads(body)["key"] == "w|TSG_V1", (st, body[:160]))
st, _ = call("/api/replay/find", "strategy=TSG_V1", "standard")
check("find: non-admin → 403", st == 403, st)
st, body = call("/api/replay/trade", "scope=trades&key=TSG-1&fill=0&live=1", "admin")
check("trade?live=1 accepted (closed trade → live inactive)", st == 200 and json.loads(body)["live"]["active"] is False, (st, body[:160]))
st, _ = call("/api/replay/trade", "scope=trades&key=TSG-1&live=1", "standard")
check("trade?live=1: non-admin → 403", st == 403, st)
st, body = call("/api/replay/watch", "strategy=TMA_V2&fill=0", "admin")
check("watch: admin → 200", st == 200 and json.loads(body)["group"]["watch"] is True, (st, body[:160]))
st, _ = call("/api/replay/watch", "strategy=TMA_V2", "standard")
check("watch: non-admin → 403", st == 403, st)
license_state.ui_level = _real_level

print("── 14. IN TRADE: what would close the position (TRADE_REPLAY_HOLD_20261030)")
import app.backtest.replay.waiting as WT2                   # noqa: E402
reset_fill_memory()
LR._TRACKER.bars.clear(); LR._TRACKER.last.clear(); LR._TRACKER.watch.clear()
CE, CEW = SYMS["atm_ce"], SYMS["cew"]
_ep = APP.execute("SELECT entry_price FROM tma2_trades WHERE direction='SELL' AND group_id='TG1'").fetchone()[0]
APP.execute("UPDATE tma2_trades SET sl=?, tp=? WHERE direction='SELL' AND group_id='TG1'", (round(_ep * 1.3, 2), round(_ep * 0.5, 2)))
APP.commit()


def hold(key, hh, mm, ltp_ce, ss=30, scope="trades", live=True):
    NOW[0] = ts_of(D25, hh, mm, ss)
    LTP.clear(); LTP.update({LR.SPOT_IDENT: 23300.0, CE: ltp_ce, CEW: 18.0})
    with audit_muted():
        return LR.build_live_replay(scope, key, live=live)


r = hold("tma2_trades:1", 11, 2, round(_ep * 1.2, 2))
h = r.get("waiting") or {}
check("TMA_V2 open: hold panel (mode hold) with headline, XOVER, SL, TP, carry/EOD",
      h.get("mode") == "hold" and "In trade since" in (h.get("headline") or "") and len(h.get("items") or []) >= 4, h)
it = {x["text"].split(" (")[0]: x for x in h["items"]}
xo = [x for x in h["items"] if x["text"].startswith("XOVER")][0]
gap = last_line(r, "EMA 13") - last_line(r, "EMA 55")
check("TMA_V2: XOVER gap = the chart's EMA13 − EMA55", xo["value"] == f"{gap:+,.1f}", (xo, gap))
check("TMA_V2: XOVER ✓/✗ follows the position's side (E1 → exit when EMA13 ≥ EMA55)",
      xo["ok"] == (gap < 0) and "below" in xo["text"], xo)
sl = [x for x in h["items"] if x["text"].startswith("SL ")][0]
check("TMA_V2: SL against the live LTP — distance and share of the way",
      sl["ok"] is True and sl["value"].startswith(f"{_ep * 1.3 - _ep * 1.2:,.2f} away") and "67% of the way" in sl["value"], (sl, _ep))
# ── LEG_BAR_20261120 ── the SL item carries the numbers for the panel's bar
_b = sl.get("bar") or {}
check("TC-LEGBAR-0001 TMA_V2: SL item carries a bar — SL, entry and LTP of the leg; sold leg without TP ends at 0",
      _b.get("sl") == round(_ep * 1.3, 2) and _b.get("entry") == round(_ep, 2) and _b.get("ltp") == round(_ep * 1.2, 2)
      and _b.get("leg") and _b.get("name") and (_b.get("tp_label") == "TP" or (_b.get("tp_label") == "0" and _b.get("tp") == 0)), (_b, _ep))
check("TMA_V2: status exit when XOVER is met on the last closed bar, else holding/near",
      h["status"] == ("exit" if gap >= 0 else h["status"]) and h["status"] in ("holding", "near", "exit"), h["status"])
check("TMA_V2: provisional line on the forming bar's XOVER", "XOVER" in (h.get("provisional") or ""), h.get("provisional"))
r = hold("tma2_trades:1", 11, 2, round(_ep * 1.35, 2))
sl = [x for x in r["waiting"]["items"] if x["text"].startswith("SL ")][0]
check("TMA_V2: LTP through the SL → ✗ THROUGH and EXIT DUE", sl["ok"] is False and "THROUGH" in sl["value"]
      and r["waiting"]["status"] == "exit", (sl, r["waiting"]["status"]))
r = hold("tma2_trades:1", 16, 0, round(_ep * 1.2, 2), live=False)
check("market closed: hold panel still there, no provisional line", r["waiting"]["mode"] == "hold"
      and r["waiting"]["provisional"] is None)
# VET open position (SELL PE + wing) entered 25 Feb 10:05
for role, k, dirn in (("MAIN", "atm_pe", "SHORT"), ("HEDGE", "pew", "LONG")):
    s_ = SYMS[k]
    APP.execute("INSERT INTO vet_trades (group_id, leg_role, mode, direction, tradingsymbol, token, instrument_type, strike, "
                "expiry, qty, lots, lot_size, entry_ts, entry_price, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("VG2", role, "PAPER", dirn, s_, TOK[s_], s_[-2:], 0, exp, 650, 10, 65, ts_of(D25, 10, 5),
                 px(s_, ts_of(D25, 10, 5)), "OPEN"))
APP.commit()
_vk = "vet_trades:%d" % APP.execute("SELECT MIN(id) FROM vet_trades WHERE group_id='VG2'").fetchone()[0]
r = hold(_vk, 11, 2, 80.0)
h = r["waiting"]
w_ = watch("VET_V1", 11, 2)["waiting"]
check("VET open: hold panel says it holds while the condition stays +1 (SELL PE)",
      h.get("mode") == "hold" and "+1" in h["headline"] and "In trade since" in h["headline"], h.get("headline"))
cond = h["items"][0]
check("VET: the held-condition item agrees with the watch chart's own condition reading",
      cond["text"] == "condition +1 held" and (cond["value"] == "now +1") == ("+1" in w_["headline"] and "Condition +1" in w_["headline"]),
      (cond, w_["headline"]))
check("VET: status exit exactly when the condition left +1", (h["status"] == "exit") == (cond["ok"] is False) or h["status"] == "exit")
# EMC open BUY CE (paper_trades) with SL −31 / TP +100
_emc_ep = px(CE, ts_of(D25, 10, 40))
paper_row("EMC-OPEN", "EMC_V1", CE, "CE", "LONG", ts_of(D25, 10, 40), _emc_ep, sl=_emc_ep - 31, tp=_emc_ep + 100)
APP.commit()
r = hold("EMC-OPEN", 11, 2, _emc_ep - 10)
h = r["waiting"]
egap = last_line(r, "EMA 7") - last_line(r, "EMA 20")
xo = [x for x in h["items"] if x["text"].startswith("XOVER")]
check("EMC open: SL / TP / EOD items", any(x["text"].startswith("SL ") for x in h["items"]) and
      any(x["text"].startswith("TP ") for x in h["items"]) and any("EOD square-off 15:15" in x["text"] for x in h["items"]), h["items"])
sl = [x for x in h["items"] if x["text"].startswith("SL ")][0]
check("EMC: long SL 31 below entry, LTP 10 below → 21 away, 32% of the way", sl["value"].startswith("21.00 away")
      and "32% of the way" in sl["value"], sl)
# ── LEG_BAR_20261120
_tp = [x for x in h["items"] if x["text"].startswith("TP ")][0]
_b = sl.get("bar") or {}
check("TC-LEGBAR-0002 EMC: SL and TP items of one leg carry the same bar (SL −31, TP +100, LTP −10, entry)",
      _b and _b == _tp.get("bar") and _b["sl"] == round(_emc_ep - 31, 2) and _b["tp"] == round(_emc_ep + 100, 2)
      and _b["tp_label"] == "TP" and _b["ltp"] == round(_emc_ep - 10, 2) and _b["entry"] == round(_emc_ep, 2), (_b, _tp))
check("EMC: XOVER item (if xover_exit on) = the chart's spot EMA gap", (not xo) or xo[0]["value"] == f"{egap:+,.1f}", (xo, egap))
# TSG open strangle (4 legs, 25 Feb 09:16) — time exit + basket MTM
_live25 = [k for k in ("atm_ce", "atm_pe", "cew", "pew", "ce", "pe")
           if src.execute("SELECT 1 FROM backtest_candles_1m WHERE tradingsymbol=? AND ts=?", (SYMS[k], ts_of(D25, 9, 16))).fetchone()]
for i, k in enumerate(_live25[:4]):
    s_ = SYMS[k]
    paper_row(f"TSG-O{i + 1}", "TSG_V1", s_, s_[-2:], "SHORT" if i < 2 else "LONG", ts_of(D25, 9, 16, 5), px(s_, ts_of(D25, 9, 16)))
APP.commit()
r = hold("TSG-O1", 11, 2, 80.0, live=False)
h = r["waiting"]
check("TSG open: time exit and basket MTM", h.get("mode") == "hold" and any(x["text"].startswith("time exit") for x in h["items"])
      and any(x["text"].startswith("basket MTM") for x in h["items"]), h)
paper_row("ORB-OPEN", "ORB_V1", SYMS["atm_pe"], "PE", "LONG", ts_of(D25, 10, 0), px(SYMS["atm_pe"], ts_of(D25, 10, 0)), sl=40.0, tp=160.0)
APP.commit()
r = hold("ORB-OPEN", 11, 2, 80.0)
check("ORB open: per-leg SL/TP, says its other exits are not tracked",
      "not tracked" in r["waiting"]["headline"] and any(x["text"].startswith("SL 40.00") for x in r["waiting"]["items"]), r["waiting"])
# ── TRADE_REPLAY_HOLD_FIX1_20261030 ── TMA_V1 open spread (tma_trades): XOVER = both fast EMAs vs EMA89
_cols = [c[1] for c in APP.execute("PRAGMA table_info(tma_trades)")]
for dirn, k in (("SELL", "atm_pe"), ("BUY", "pew")):
    s_ = SYMS[k]
    vals = {"group_id": "T1G", "mode": "PAPER", "direction": dirn, "tradingsymbol": s_, "token": TOK[s_], "instrument_type": s_[-2:],
            "strike": 0, "expiry": exp, "qty": 650, "entry_ts": ts_of(D25, 10, 0), "entry_price": px(s_, ts_of(D25, 10, 0)),
            "sl": (round(px(s_, ts_of(D25, 10, 0)) * 1.3, 2) if dirn == "SELL" else None),
            "tp": (round(px(s_, ts_of(D25, 10, 0)) * 0.5, 2) if dirn == "SELL" else None), "status": "OPEN",
            "condition": "C1", "slot": "c1", "leg_role": ("MAIN" if dirn == "SELL" else "HEDGE"), "lots": 10, "lot_size": 65}
    use = {c: v for c, v in vals.items() if c in _cols}
    APP.execute(f"INSERT INTO tma_trades ({', '.join(use)}) VALUES ({', '.join('?' * len(use))})", tuple(use.values()))
APP.commit()
_tk = "tma_trades:%d" % APP.execute("SELECT MIN(id) FROM tma_trades WHERE group_id='T1G'").fetchone()[0]
r = hold(_tk, 11, 2, 80.0)
h = r.get("waiting") or {}
check("TMA_V1 open: hold panel names its XOVER rule (both fast EMAs vs EMA89)",
      h.get("mode") == "hold" and "XOVER exits at the first 5m close" in (h.get("headline") or ""), h.get("headline"))
xo = [x for x in h.get("items", []) if x["text"].startswith("XOVER")]
check("TMA_V1: two XOVER items (EMA5 and EMA13 vs EMA89) with values", len(xo) == 2 and all(x["value"] for x in xo), xo)
_e89 = last_line(r, "EMA 89")
if _e89 is not None and last_line(r, "EMA 5") is not None:
    check("TMA_V1: XOVER gaps = the chart's EMA lines",
          xo[0]["value"] == f"{last_line(r, 'EMA 5') - _e89:+,.1f}" and xo[1]["value"] == f"{last_line(r, 'EMA 13') - _e89:+,.1f}",
          (xo, last_line(r, "EMA 5"), last_line(r, "EMA 13"), _e89))
check("TMA_V1: EXIT DUE exactly when either XOVER item fails (first breach)",
      (h["status"] == "exit") == (any(x["ok"] is False for x in xo) or any(x["text"].startswith("SL ") and x["ok"] is False for x in h["items"])),
      (h["status"], xo))
check("TMA_V1: SL/TP on the sold leg only", sum(1 for x in h["items"] if x["text"].startswith("SL ")) == 1
      and any(x["text"].startswith("TP ") for x in h["items"]), h["items"])
# ── TRADE_REPLAY_METER_20261030 ── the sentiment meter, from the same checklist
_m = []
for _key, _ltp in (("tma2_trades:1", round(_ep * 1.2, 2)), (_vk, 80.0), (_tk, 80.0), ("EMC-OPEN", _emc_ep - 10)):
    _r = hold(_key, 11, 2, _ltp)
    _m.append((_key, _r["waiting"]))
for _key, _w in _m:
    mt = _w.get("meter") or {}
    conds = [i for i in _w["items"] if i.get("role") == "cond"]
    check(f"meter {_key}: exit/hold side, 0–100 score, word from the 5 levels",
          mt.get("side") in ("exit", "hold") and 0 <= mt.get("score", -1) <= 100
          and mt.get("word") in ("calm", "watch", "close", "imminent", "due"), mt)
    check(f"meter {_key}: flipped count = ✗ hold conditions in the checklist",
          mt.get("flipped") == sum(1 for c in conds if c["ok"] is False) and mt.get("of") == len(conds), (mt, conds))
    check(f"meter {_key}: status drives it — EXIT DUE → 100/due, EXIT NEAR → ≥ 70",
          (_w["status"] != "exit" or (mt["score"] == 100 and mt["word"] == "due"))
          and (_w["status"] != "near" or mt["score"] >= 70), (_w["status"], mt))
_tp = [_w for k, _w in _m if k == "tma2_trades:1"][0]
_tpi = [i for i in _tp["items"] if i["text"].startswith("TP ")][0]
check("meter: TP progress = the TP item's % of the way", _tp["meter"].get("tp_pct") == int(_tpi["value"].split("% of the way")[0].split()[-1]) or
      (_tp["meter"].get("tp_pct") is None and "0% of the way" in _tpi["value"]), (_tp["meter"], _tpi))
# ── TRADE_REPLAY_METER_FIX1_20261030 ──
_vw = [_w for k, _w in _m if k == _vk][0]
_vg = []
for _i in _vw["items"]:
    if _i["text"].startswith("EMA") and _i.get("value"):
        _vg.append(abs(float(_i["value"].replace(",", "").replace("−", "-"))))
    if _i["text"].startswith("flip to") and "(" in str(_i.get("value")):
        _vg.append(abs(float(_i["value"].split("(")[1].rstrip(")").replace(",", "").replace("−", "-"))))
_edge = float(_vw["meter"]["reason"].split("edge ")[1].split(" pts")[0].replace(",", "")) if "edge " in _vw["meter"]["reason"] else None
check("VET meter: the edge is the nearest EMA / channel distance — never the condition state 'now +1'",
      _edge is not None and abs(_edge - min(_vg)) < 0.051, (_vw["meter"], _vg))
_ts = hold("TSG-O1", 11, 2, 80.0, live=False)["waiting"]["meter"]
check("TSG meter: basket MTM and room to the MTM SL in the reason (not the headline)",
      "MTM" in _ts["reason"] and ("SL room" in _ts["reason"] or "exit" in _ts["reason"]) and "In trade since" not in _ts["reason"], _ts)
_ww = watch("TMA_V2", 11, 2)["waiting"]
mt = _ww["meter"]
conds = [i for i in _ww["items"] if i.get("role") == "cond"]
_side = lambda tag: [c for c in conds if c["text"].startswith(tag + " ·")]                      # noqa: E731
_shared = [c for c in conds if not (c["text"].startswith("E1 ·") or c["text"].startswith("E2 ·"))]
_best = max((_side("E1"), _side("E2")), key=lambda g: sum(1 for c in g if c["ok"]) / max(1, len(g))) if (_side("E1") or _side("E2")) else []
check("entry meter: side entry, counts the CLOSEST direction only (+ shared items), gates excluded",
      mt.get("side") == "entry" and mt.get("of") == len(_best) + len(_shared)
      and mt.get("in_place") == sum(1 for c in _best + _shared if c["ok"] is True)
      and not any(i.get("role") == "cond" and ("window" in i["text"] or "extension" in i["text"]) for i in _ww["items"]), (mt, conds))
_we = watch("EMC_V1", 11, 2)["waiting"]
check("entry meter: EMC (no ✓/✗ conditions) uses the gap to the next cross", _we["meter"]["side"] == "entry"
      and ("gap to the cross" in _we["meter"]["reason"] or "armed" in _we["meter"]["reason"]), _we["meter"])
_wv = watch("VET_V1", 11, 2)["waiting"]
check("entry meter: VET groups +1 / −1 needs separately", _wv["meter"]["side"] == "entry" and _wv["meter"]["of"] in (2, 3), _wv["meter"])
_g = _wv["meter"]["reason"].split("nearest ")[-1].split(" pts")[0].replace(",", "") if "nearest" in _wv["meter"]["reason"] else "0"
check("entry meter: VET nearest gap is the channel distance, not the close price", float(_g) < 1000, _wv["meter"])
check("entry meter: reason names in-place count and nearest gap", f"{mt['in_place']}/{mt['of']} in place" in mt["reason"], mt)
_wb = watch("TMA_V2", *_TMA_SHUT)["waiting"]          # TMA2_TEST_WINDOW_20261212 (DEF-154)
check(f"entry meter: entry window closed (after {_tma_end}) → blocked, ≤ 10", _wb["meter"]["word"] == "blocked" and _wb["meter"]["score"] <= 10, _wb["meter"])
check("entry meter: time-based strategy → side timed", watch("TSG_V1", 11, 2)["waiting"]["meter"]["side"] == "timed")
check("entry meter: untracked strategy → side none", watch("ORB_V1", 11, 2)["waiting"]["meter"]["side"] == "none")
# ── TRADE_REPLAY_LVB_20261030 ── EMC: a FILLED setup is consumed; daily trade cap
_we2 = watch("EMC_V1", 11, 2)["waiting"]
_arm = [e for e in _we2["events"] if "armed a" in e]
_last_arm = _arm[-1].split()[0] if _arm else None
if _last_arm and _last_arm <= "10:40":
    check("EMC: the arming cross before the 10:40 entry is reported as USED, not armed",
          "was used by the 10:40 entry" in _we2["headline"] and _we2["status"] == "waiting", _we2["headline"])
else:
    check("EMC: no stale 'armed' setup once an entry followed it", "armed a" not in _we2["headline"] or _we2["status"] == "ready", _we2["headline"])
check("EMC: today's entry listed as consuming its setup", any("10:40 entry — setup consumed" in e for e in _we2["events"]), _we2["events"])
(SL.STRATEGY_DIR / "EMC_V1.json").write_text(json.dumps({"max_trades_per_day": 1}))
_wc = watch("EMC_V1", 11, 2)["waiting"]
check("EMC: daily trade cap reached → blocked (1/1)", _wc["status"] == "blocked" and "cap reached (1/1)" in _wc["headline"]
      and _wc["meter"]["word"] == "blocked", (_wc["headline"], _wc["meter"]))
(SL.STRATEGY_DIR / "EMC_V1.json").unlink()
# TSG money format and IC timed reason
_ts2 = hold("TSG-O1", 11, 2, 80.0, live=False)["waiting"]["meter"]
check("TSG meter: MTM carries its sign before ₹ (−₹… / +₹…)", ("MTM +₹" in _ts2["reason"] or "MTM −₹" in _ts2["reason"]) and "₹-" not in _ts2["reason"], _ts2)
check("IC timed chip: 'next entry …'", watch("IC_V2", 11, 2)["waiting"]["meter"]["reason"].startswith("next entry "))
check("timed chip: no doubled 'TIMED timed' word", watch("IC_V2", 11, 2)["waiting"]["meter"]["word"] == "")   # ── TRADE_REPLAY_LVB_FIX1_20261030 ──
# LVB: your levels (lvb_conditions), not the previous strategy and not "premium or clock"
from app.engine.lvb.lvb_repo import LvbRepo                 # noqa: E402
LvbRepo().conn()                                            # creates the table in the throw-away app.db
NOW[0] = ts_of(D25, 11, 2, 30)
w0 = watch("LVB_V1", 11, 2)
check("LVB: no levels today → says so, meter none", "No LVB levels for today" in w0["waiting"]["headline"]
      and w0["waiting"]["meter"]["side"] == "none", w0["waiting"]["headline"])
_lc = float(src.execute("SELECT close FROM backtest_candles_1m WHERE instrument_token=1 AND ts=?", (ts_of(D25, 10, 59),)).fetchone()[0])
_up, _lo = round(_lc + 30, 1), round(_lc - 40, 1)
APP.execute("INSERT INTO lvb_conditions (day, instrument, upper, lower, prem_min, prem_max, sl_pts, tp_pts, eod, lots, status, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (D25.isoformat(), "NIFTY", _up, _lo, 150, 200, 25, 50, "15:15", 1, "ARMED", ts_of(D25, 9, 0)))
APP.execute("INSERT INTO lvb_conditions (day, instrument, upper, lower, prem_min, prem_max, sl_pts, tp_pts, eod, lots, status, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (D25.isoformat(), "SENSEX", 76000, None, 150, 200, 75, 150, "15:15", 1, "ARMED", ts_of(D25, 9, 0)))
APP.commit()
w1 = watch("LVB_V1", 11, 2)
wt = w1["waiting"]
_bar_close = float(src.execute("SELECT close FROM backtest_candles_1m WHERE instrument_token=1 AND ts=?", (ts_of(D25, 10, 59),)).fetchone()[0])
check("LVB armed: waits for a 5m close beyond the nearest level, distance from the last closed 5m bar",
      "Waiting for a 5m close above Upper" in wt["headline"] and f"({_up - _bar_close:.1f} pts away)" in wt["headline"], (wt["headline"], _up, _bar_close))
check("LVB armed: CE and PE conditions listed with gaps; SENSEX counted, not charted",
      any(i["text"].startswith("CE · 5m close above Upper") for i in wt["items"]) and any(i["text"].startswith("PE · 5m close below Lower") for i in wt["items"])
      and any("non-NIFTY" in i["text"] for i in wt["items"]), [i["text"] for i in wt["items"]])
check("LVB: your Upper / Lower drawn on the spot pane", {o.get("label") for o in w1["spot"]["overlays"] if o.get("type") == "level"} >= {"LVB Upper", "LVB Lower"})
check("LVB: meter is an ENTRY meter on the nearer side", wt["meter"]["side"] == "entry" and wt["meter"]["of"] == 1, wt["meter"])
check("LVB: no 'premium or the clock' note; says it uses YOUR levels",
      not any("premium or the clock" in n for n in w1["notes"]) and any("YOUR spot levels" in n for n in w1["notes"]), w1["notes"])
APP.execute("UPDATE lvb_conditions SET status='TRIGGERED', side='CE', symbol=?, entry_ts=?, entry_spot=?, sl_spot=?, tp_spot=? "
            "WHERE instrument='NIFTY'", (CE, ts_of(D25, 10, 30), _up + 2, _up - 25, _up + 50))
APP.commit()
w2 = watch("LVB_V1", 11, 2)
wt = w2["waiting"]
_spot = w2["spot"]["bars"][-1][4]
_sl_dist = _spot - (_up - 25)
check("LVB open trade: IN TRADE panel with spot SL / TP / EOD", wt.get("mode") == "hold" and "BUY CE" in wt["headline"]
      and any(i["text"].startswith("SL spot") for i in wt["items"]) and any(i["text"].startswith("TP spot") for i in wt["items"]), wt)
_sli = [i for i in wt["items"] if i["text"].startswith("SL spot")][0]
check("LVB: SL spot distance = live spot − stop", _sli["value"].startswith(f"{abs(_sl_dist):,.1f} "), (_sli, _spot))
check("LVB: SL / TP lines on the chart while the trade is open",
      {o.get("label") for o in w2["spot"]["overlays"] if o.get("type") == "level"} >= {"LVB SL", "LVB TP"})
check("LVB: hold meter", wt["meter"]["side"] in ("hold", "exit"), wt["meter"])
APP.execute("UPDATE lvb_conditions SET exit_ts=?, exit_reason='TP' WHERE instrument='NIFTY'", (ts_of(D25, 10, 50),))
APP.commit()
w3 = watch("LVB_V1", 11, 2)
check("LVB levels used up → blocked; chip says 'blocked', not '—'", w3["waiting"]["status"] == "blocked"
      and w3["waiting"]["meter"]["word"] == "blocked", (w3["waiting"]["status"], w3["waiting"]["meter"]))
check("LVB: no 'no indicator builder for LVB_V1' note", not any("no indicator builder for LVB_V1" in n for n in w3["notes"]), w3["notes"])
APP.execute("DELETE FROM lvb_conditions")
APP.commit()
check("closed trade: no hold panel", "waiting" not in rep("trades", "TSG-1"))
_o = WT2.HOLD_EXPLAINERS["TMA_V2"]
WT2.HOLD_EXPLAINERS["TMA_V2"] = lambda *a: 1 / 0
r = hold("tma2_trades:1", 11, 2, 80.0)
check("a hold-explainer failure never breaks the replay", r.get("ok") and "waiting" not in r
      and any("entry-condition status unavailable" in n for n in r["notes"]))
WT2.HOLD_EXPLAINERS["TMA_V2"] = _o
NOW[0] = ts_of(date(2025, 3, 10), 12, 0)

print("── 10. helpers")
check("row_key: page id first", LR.row_key({"paper_trade_id": 7, "entry_time": 1, "symbol": "X"}, "trades") == "7")
check("row_key: the pages' fallback", LR.row_key({"entry_time": 1700000000, "symbol": "NIFTYX"}, "trades") == "1700000000_NIFTYX")
check("row_key: analytics uses trade_id / tradingsymbol", LR.row_key({"entry_time": 5, "tradingsymbol": "Y"}, "analytics") == "5_Y")
p = LR._parse_symbol("NIFTY25O1425500CE")
check("weekly symbol parsed", (p["expiry"], p["strike"], p["instrument_type"]) == ("2025-10-14", 25500.0, "CE"), p)
p = LR._parse_symbol("NIFTY25OCT25500PE")
check("monthly symbol parsed (month only)", (p["expiry"], p["strike"], p["instrument_type"]) == ("2025-OCT", 25500.0, "PE"), p)
check("canon_sid maps page names", [LR.canon_sid(x) for x in ("SCALP V1", "1M_SCALP", "BB", "HA", "TMA V2")] ==
      ["SCALP_V1", "SCALP_V1", "BB_V1", "HA_V1", "TMA_V2"])
check("live_cfg never seeds a missing strategy file", (LR.live_cfg("ORB_V1")[1] or "").startswith("no saved") and
      not (SL.STRATEGY_DIR / "ORB_V1.json").exists())
check("VET signal_tf aliased to timeframe_minutes", LR.live_cfg("VET_V1")[0].get("timeframe_minutes") == 5)

print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
# ── LEG_BAR_20261120 ── _bar on its own: the right end when a leg has no TP, and no bar without an SL
from app.backtest.replay.waiting import _bar as _legbar
_s = _legbar("X", "S 25300PE", 127.37, None, 63.69, 61.40, short_option=True)
_l = _legbar("Y", "B 25600CE", 60.83, None, 86.90, 84.40)
check("TC-LEGBAR-0003 bar: a sold option with no TP ends at 0 (full decay); a bought one at +1R past entry",
      _s["tp"] == 0 and _s["tp_label"] == "0" and _l["tp"] == round(86.90 + (86.90 - 60.83), 2) and _l["tp_label"] == "+1R", (_s, _l))
check("TC-LEGBAR-0004 bar: no SL, or SL at entry → no bar (the text item stays)",
      _legbar("Z", "z", None, 50, 40, 41) is None and _legbar("Z", "z", 40, 50, 40, 41) is None and _legbar("Z", "z", 0, 50, 40, 41) is None)
if FAILS:
    print("FAILED:", FAILS)
    sys.exit(1)
print("ALL TRADE_REPLAY_LIVE CHECKS PASSED")
shutil.rmtree(TMP, ignore_errors=True)
