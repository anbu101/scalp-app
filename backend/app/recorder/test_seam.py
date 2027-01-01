# backend/app/recorder/test_seam.py — ── RECORDED_AUTO_20261216 ── ── RECORDED_PACK_COPY_20261212 ── ── SEAM_CHECK_20261031 ── ── RECORDED_SOURCE_20261031 ── ── RECORDED_PACK_FAST_20261212 ── ── RECORDED_SKIP_PARTIAL_20261031 ── ── RECORDED_BLOCKS_20261031 ──
#   cd backend && PYTHONPATH=$PWD python3 app/recorder/test_seam.py
import json
import os
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone

FAILS, PASSES = [], [0]


def check(name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  PASS  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL  {name}  [{str(detail)[:300]}]")


os.environ["HOME"] = tempfile.mkdtemp(prefix="seam_")
IST = timezone(timedelta(hours=5, minutes=30))
from app.utils.app_paths import APP_HOME                    # noqa: E402
from app.event_bus.audit_logger import audit_muted          # noqa: E402
import app.backtest.backfill.kite_backfill as KB            # noqa: E402
KB.THROTTLE_S = 0.0
from app.backtest.replay.replay_synth import build          # noqa: E402
from app.recorder import rec_db as RD                       # noqa: E402
from app.recorder import rec_pull as RP                     # noqa: E402
from app.recorder import rec_seam as SM                     # noqa: E402

MAIN = APP_HOME / "backtest" / "backtest.db"
MAIN.parent.mkdir(parents=True, exist_ok=True)
build(str(MAIN), date(2025, 1, 1), date(2025, 2, 28))
src = sqlite3.connect(str(MAIN))
c = RD.connect()
RD.set_meta(c, "cutover", "2025-02-27")
c.close()
RP.now_ts = lambda: int(datetime(2025, 3, 3, 18, 0, tzinfo=IST).timestamp())


class FakeKite:
    def __init__(self, shift=0, drop=0, bump=0.0):
        self.shift, self.drop, self.bump = shift, drop, bump

    def historical_data(self, instrument_token, from_date, to_date, interval, oi=False):
        lo = int(datetime.fromisoformat(from_date).replace(tzinfo=IST).timestamp())
        hi = int(datetime.fromisoformat(to_date).replace(tzinfo=IST).timestamp())
        rows = src.execute("SELECT ts, open, high, low, close FROM backtest_candles_1m WHERE instrument_type='SPOT' "
                           "AND ts>=? AND ts<=? ORDER BY ts", (lo, hi)).fetchall()
        rows = rows[self.drop:]
        return [{"date": datetime.fromtimestamp(t + self.shift * 60, IST), "open": o, "high": h, "low": l,
                 "close": cl + self.bump, "volume": 0} for t, o, h, l, cl in rows]


print("── 1. seam check")
r = SM.run(3, kite=FakeKite(), main=MAIN)
check("identical candles → pass: 375 common minutes, shift 0, Δclose 0", r["ok"] and all(
    d["common"] == 375 and d["shift_min"] == 0 and d["mean_abs_close"] == 0 for d in r["days"]) and len(r["days"]) == 3, r["days"])
check("only Dhan-era sessions are sampled (before the cutover)", all(d["day"] < "2025-02-27" for d in r["days"]), r["days"])
check("verdict stored for the Run tab", SM.last()["ok"] is True)
r = SM.run(2, kite=FakeKite(shift=1), main=MAIN)
check("Kite stamped one minute later → found as shift +1, fails", (not r["ok"]) and all(d["shift_min"] == 1 for d in r["days"]), r["days"])
r = SM.run(2, kite=FakeKite(drop=30), main=MAIN)
check("30 minutes missing on the Kite side → fails (< 370 common), reported per side",
      (not r["ok"]) and all(d["common"] == 345 and d["only_corpus"] == 30 for d in r["days"]), r["days"])
r = SM.run(2, kite=FakeKite(bump=1.25), main=MAIN)
check("closes ₹1.25 apart → fails on mean |Δclose|", (not r["ok"]) and all(d["mean_abs_close"] == 1.25 for d in r["days"]), r["days"])
_rk = RP.resolve_kite
RP.resolve_kite = lambda: None
check("no Kite session → clear error, nothing stored", SM.run(2, main=MAIN).get("error", "").startswith("no Kite session"))
RP.resolve_kite = _rk
SM.run(3, kite=FakeKite(), main=MAIN)

print("── 2. recorded data source")
from app.backtest import queue_worker as QW                 # noqa: E402
from app.config.fixture_emc_e import EDITION_E              # noqa: E402  ── EMBER_F_20270101 ── the runs here are of Ember's older rules
from app.config.strategy_loader import load_strategy_config  # noqa: E402
cfg = {**EDITION_E, "data_source": "recorded"}


def _set_cutover(day):                                       # ── DHAN_RECORDED_SPAN_20261212 ──
    _c = RD.connect()
    RD.set_meta(_c, "cutover", day)
    _c.close()


_set_cutover("2025-02-20")      # the recorded pack segment is 24–27 Feb here (Dhan days before the cutover run on the corpus)
c = RD.connect()
RD.set_meta(c, "seam_check", json.dumps({"ok": False}))
c.close()
with audit_muted():
    r = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 24), dt=date(2025, 2, 27),
                              config=cfg, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
check("without a passed seam check → refused with the reason", r.get("aborted") and "seam check" in r["reason"], r.get("reason"))
SM.run(3, kite=FakeKite(), main=MAIN)
with audit_muted():
    r = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 24), dt=date(2025, 2, 27),
                              config=cfg, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
check("after a pass → the run reads the pack (corpus ∪ recorder) and trades", not r.get("aborted") and len(r.get("trades") or []) > 0,
      (r.get("reason"), len(r.get("trades") or [])))
check("overrides are reset after the run", QW.DB_OVERRIDE.get() is None)
_set_cutover("2024-06-01")      # …so a range of 270 days is ALL recorded segment
with audit_muted():
    r = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2024, 6, 1), dt=date(2025, 2, 27),
                              config=cfg, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
check("a recorded segment over 120 days is no longer refused (DHAN_RECORDED_SPAN_20261212)", not (r.get("aborted") and "120" in str(r.get("reason"))), r.get("reason"))
_set_cutover("2025-02-20")
with audit_muted():
    r2 = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 24), dt=date(2025, 2, 27),
                               config={**cfg, "data_source": "dhan"},     # ── RECORDED_AUTO_20261216 ── no key = recorded by default
                               progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
check("a run with data_source 'dhan' reads backtest.db as before", not r2.get("aborted") and len(r2.get("trades") or []) > 0
      and not (r2.get("summary") or {}).get("recorded_blocks"))

print("── 3. coverage reports the toggle state")
import app.api.backtest_routes as BRT                       # noqa: E402
info = BRT._recorded_info()
check("coverage info: seam passed, recorded_from from the recorder's clean days", info["seam_ok"] is True and "recorded_from" in info, info)

print("── 4. RECORDED_SOURCE_FIX2_20261031: the Run button path")
import time as _time                                         # noqa: E402
from app.api.backtest_routes import run_start, RunRequest, _JOBS   # noqa: E402
_CALLS = []
_orig_rec = QW._dispatch_recorded
QW._dispatch_recorded = lambda **k: (_CALLS.append(1), _orig_rec(**k))[1]
with audit_muted():
    run_start(RunRequest(strategy_id="EMC_V1", underlying="NIFTY", date_from="2025-02-24", date_to="2025-02-27",
                         config_override={**EDITION_E, "data_source": "recorded"}))
    for _ in range(600):
        if not _JOBS.run["running"] or _JOBS.run.get("result") or _JOBS.run.get("error"):
            if _JOBS.run.get("result") or _JOBS.run.get("error"):
                break
        _time.sleep(0.1)
check("Run button + 'Use recorded data' → the run goes through the recorded pack and is persisted",
      _CALLS == [1] and _JOBS.run.get("error") is None and (_JOBS.run.get("result") or {}).get("run_id"),
      (_CALLS, _JOBS.run.get("error"), _JOBS.run.get("result")))
check("…and the stored config carries no data_source key", "data_source" not in ((_JOBS.run.get("result") or {}).get("config") or {}))

print("── 5. RECORDED_SKIP_PARTIAL_20261031: partly recorded days are skipped")
QW._dispatch_recorded = _orig_rec
c = RD.connect()
c.execute("INSERT OR REPLACE INTO day_status (day, quality) VALUES ('2025-02-25', 'partial')")
c.execute("INSERT OR REPLACE INTO day_status (day, quality) VALUES ('2025-02-26', 'clean')")
c.commit()
c.close()
_d25 = lambda t: datetime.fromtimestamp(int(t.get("entry_ts") if isinstance(t, dict) else getattr(t, "entry_ts")), IST).date().isoformat()
with audit_muted():
    full = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 24), dt=date(2025, 2, 27),
                                 config={**cfg, "data_source": "dhan"},   # ── RECORDED_AUTO_20261216 ──
                                 progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
    rec = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 24), dt=date(2025, 2, 27),
                                config=cfg, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
check("the normal run trades on 25 Feb (so the skip is visible)", any(_d25(t) == "2025-02-25" for t in full["trades"]))
check("recorded run: the partial day is skipped and reported", rec["summary"].get("recorded_skipped_days") == ["2025-02-25"]
      and not any(_d25(t) == "2025-02-25" for t in rec["trades"]), (rec["summary"].get("recorded_skipped_days"), [_d25(t) for t in rec["trades"]]))
check("…clean days still trade", any(_d25(t) != "2025-02-25" for t in rec["trades"]))
check("coverage lists the partial days for the Run tab", "2025-02-25" in BRT._recorded_info()["partial_days"]
      and "2025-02-26" not in BRT._recorded_info()["partial_days"])

print("── 6. RECORDED_BLOCKS_20261031: no position carried across a skipped day")
check("the recorded run is split into blocks around the partial day",
      rec["summary"].get("recorded_blocks") == [["2025-02-24", "2025-02-24"], ["2025-02-26", "2025-02-27"]],
      rec["summary"].get("recorded_blocks"))
vcfg = {**load_strategy_config("VET_V1"), "data_source": "recorded"}
with audit_muted():
    vr = QW._dispatch_run_impl(strategy_id="VET_V1", underlying="NIFTY", df=date(2025, 2, 24), dt=date(2025, 2, 27),
                               config=vcfg, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)


def _xd(t):
    x = t.get("exit_ts") if isinstance(t, dict) else getattr(t, "exit_ts", None)
    return datetime.fromtimestamp(int(x), IST).date().isoformat() if x else None


cross = [t for t in vr.get("trades") or [] if _d25(t) <= "2025-02-24" and (_xd(t) or "9999") >= "2025-02-25"]
check("Velvet (positional): no trade opened on 24 Feb runs into or past the skipped 25th", vr.get("trades") and not cross,
      [(_d25(t), _xd(t)) for t in cross])
check("the summary adds the blocks' trades and recomputes the win rate",
      vr["summary"].get("total_trades") == len(vr["trades"]) or vr["summary"].get("total_trades") is None, vr["summary"].get("total_trades"))

print("── 7. DHAN_RECORDED_SPAN_20261212: one stretch, Dhan first then recorded")
_set_cutover("2025-02-24")                                   # Dhan segment: … 23 Feb · recorded segment: 24 Feb …
_ds = lambda t: _d25(t)
c = RD.connect()
c.execute("DELETE FROM day_status")
c.commit()
c.close()
SM.run(3, kite=FakeKite(), main=MAIN)
plain = {k: v for k, v in cfg.items() if k != "data_source"}
with audit_muted():
    span = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 3), dt=date(2025, 2, 27),
                                 config=cfg, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
    dh = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 3), dt=date(2025, 2, 23),
                               config=plain, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
check("a range across the cutover runs as one stretch", not span.get("aborted") and span.get("trades"), span.get("reason"))
check("…the Dhan part is reported, up to the day before the cutover",
      span["summary"].get("dhan_segment") == ["2025-02-03", "2025-02-23"], span["summary"].get("dhan_segment"))
_pre = sorted((t.get("entry_ts") if isinstance(t, dict) else t.entry_ts) for t in span["trades"] if _ds(t) < "2025-02-24")
_pre_dh = sorted((t.get("entry_ts") if isinstance(t, dict) else t.entry_ts) for t in dh["trades"])
check("…the trades before the cutover are exactly a plain Dhan run's", _pre and _pre == _pre_dh, (len(_pre), len(_pre_dh)))
check("…and the recorded part trades after it", any(_ds(t) >= "2025-02-24" for t in span["trades"]))
check("…the recorded blocks cover only the days from the cutover",
      span["summary"].get("recorded_blocks") and span["summary"]["recorded_blocks"][0][0] >= "2025-02-24", span["summary"].get("recorded_blocks"))
check("…overrides are reset", QW.DB_OVERRIDE.get() is None)
with audit_muted():
    long_ = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2020, 1, 1), dt=date(2025, 2, 27),
                                  config=cfg, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
check("a 5-year range is NOT refused (no day cap)", not (long_.get("aborted") and "120" in str(long_.get("reason"))),
      long_.get("reason"))
check("…and still trades", long_.get("trades"))
c = RD.connect()
RD.set_meta(c, "seam_check", json.dumps({"ok": False}))
c.close()
with audit_muted():
    pre_only = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 3), dt=date(2025, 2, 21),
                                     config=cfg, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
    needs = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 3), dt=date(2025, 2, 27),
                                  config=cfg, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
check("a range wholly before the cutover needs no seam check", not pre_only.get("aborted") and pre_only.get("trades"), pre_only.get("reason"))
check("a range that reaches the recorded part still needs the seam check", needs.get("aborted") and "seam check" in needs["reason"], needs.get("reason"))

print("── 8. DHAN_RECORDED_SPAN_20261212: sizing and drawdown run on through the parts")
from app.backtest.engine import lot_compounding as LCM          # noqa: E402
c = RD.connect()
RD.set_meta(c, "seam_check", json.dumps({"ok": True}))
c.close()
SM.run(3, kite=FakeKite(), main=MAIN)
_eq = {**plain, "lot_comp_mode": "equity", "lot_comp_capital_per_lot": 4000, "lot_comp_max_lots": 0}
_qty = lambda t: (t.get("qty") if isinstance(t, dict) else getattr(t, "qty", None))
_key = lambda t: ((t.get("entry_ts") if isinstance(t, dict) else t.entry_ts), _qty(t), round(LCM._trade_net(t) or 0, 2))
_set_cutover("2025-03-31")                                    # whole range before the cutover → ONE uninterrupted run
with audit_muted():
    one = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 3), dt=date(2025, 2, 27),
                                config={**_eq, "data_source": "recorded"}, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
_set_cutover("2025-02-17")                                    # same range in two parts: Dhan 3–14 Feb, recorded 17–27 Feb
with audit_muted():
    two = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 3), dt=date(2025, 2, 27),
                                config={**_eq, "data_source": "recorded"}, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
_late = [t for t in one.get("trades") or [] if _ds(t) >= "2025-02-17"]
_base_q = min((_qty(t) for t in one.get("trades") or [] if _ds(t) < "2025-02-06"), default=None)
check("(equity sizing has moved the lots by the second part, so the test can tell)",
      _late and _base_q and any(_qty(t) != _base_q for t in _late), (_base_q, sorted({_qty(t) for t in _late})))
check("equity sizing carries across the seam: the two-part run's trades (entry, qty, net) equal the one-run's",
      two.get("summary", {}).get("dhan_segment") and sorted(map(_key, two["trades"])) == sorted(map(_key, one["trades"])),
      (two.get("reason"), len(two.get("trades") or []), len(one.get("trades") or []),
       [k for k in sorted(map(_key, two.get("trades") or [])) if k not in set(map(_key, one.get("trades") or []))][:3]))
check("max drawdown is the whole stretch's (equals the one-run's), not the worst part's",
      abs(float(two["summary"]["max_drawdown"]) - float(one["summary"]["max_drawdown"])) < 0.01,
      (two["summary"].get("max_drawdown"), one["summary"].get("max_drawdown")))
check("the saved config carries no internal anchor", "lot_comp_anchor" not in (two.get("config") or {}), two.get("config"))
check("the resume hand-off is cleared after the run", LCM.RESUME.get() is None)
_m = QW._merge_block_results([
    {"trades": [{"entry_ts": 1, "exit_ts": 2, "net_pnl": 100.0}, {"entry_ts": 3, "exit_ts": 4, "net_pnl": -60.0}],
     "summary": {"total_trades": 2, "wins": 1, "losses": 1, "max_drawdown": -60.0}},
    {"trades": [{"entry_ts": 5, "exit_ts": 6, "net_pnl": -50.0}, {"entry_ts": 7, "exit_ts": 8, "net_pnl": 10.0}],
     "summary": {"total_trades": 2, "wins": 1, "losses": 1, "max_drawdown": -50.0}}])
check("negative-sign runners: −60 and −50 in two parts → −110 over the stretch (was max(−60, −50) = −50)",
      _m["summary"]["max_drawdown"] == -110.0, _m["summary"]["max_drawdown"])
_m = QW._merge_block_results([
    {"trades": [{"entry_ts": 1, "exit_ts": 2, "net_pnl": -40.0}], "summary": {"total_trades": 1, "max_drawdown": 40.0}},
    {"trades": [{"entry_ts": 3, "exit_ts": 4, "net_pnl": -30.0}], "summary": {"total_trades": 1, "max_drawdown": 30.0}}])
check("positive-sign runners: 40 and 30 in two parts → 70 over the stretch", _m["summary"]["max_drawdown"] == 70.0,
      _m["summary"]["max_drawdown"])
# the compounder alone: resumed == uninterrupted (equity + hard DD guard + tax across an FY end)
_D = lambda m, d: date(2025, m, d)
_cfg = {"lot_comp_mode": "equity", "lot_comp_capital_per_lot": 1000, "lot_comp_dd_limit_pct": 5, "lot_comp_tax_pct": 30}
_tr = [{"entry_ts": 0, "exit_ts": int(datetime(2025, m, d, 15, 0, tzinfo=IST).timestamp()), "net_pnl": v}
       for (m, d, v) in [(3, 3, 3000.0), (3, 10, -900.0), (3, 20, 2500.0), (4, 2, -1200.0), (4, 9, 4000.0), (4, 16, -700.0)]]
_days = [_D(3, 3) + timedelta(days=i) for i in range(50) if (_D(3, 3) + timedelta(days=i)).weekday() < 5]
_cut = _D(3, 28)
full = LCM.LotCompounder(_cfg, _days[0], 10)
_want = [full.begin_day(d, [t for t in _tr if LCM._trade_exit_day(t) < d]) for d in _days]
first = [d for d in _days if d < _cut]
tok = LCM.RESUME.set({"anchor": _days[0].isoformat(), "days": [x.isoformat() for x in first],
                      "trades": [t for t in _tr if LCM._trade_exit_day(t) < _cut]})
try:
    part = LCM.LotCompounder(_cfg, _cut, 10)
finally:
    LCM.RESUME.reset(tok)
_got = [part.begin_day(d, [t for t in _tr if _cut <= LCM._trade_exit_day(t) < d]) for d in _days if d >= _cut]
check("a resumed compounder sizes every later day like the uninterrupted one (equity, DD guard, FY tax)",
      _got == _want[len(first):] and abs(part.tax_paid - full.tax_paid) < 1e-6
      and part.diag()["dd_guard"]["events"] == full.diag()["dd_guard"]["events"],
      (_got, _want[len(first):], part.tax_paid, full.tax_paid))
check("…and the test really crosses a guard event and a tax settlement",
      full.diag()["dd_guard"]["events"] and full.tax_paid > 0, (full.diag()["dd_guard"], full.tax_paid))
check("with no resume hand-off the compounder is unchanged (starts from base)",
      LCM.LotCompounder(_cfg, _cut, 10).begin_day(_cut, []) == 10)

print("── 9. RECORDED_PACK_FAST_20261212: every pack query uses the index")
import inspect as _insp                                         # noqa: E402
import re as _re                                                # noqa: E402
from app.parity.parity_core import build_pack as _bp            # noqa: E402
import app.parity.parity_core as PCX                            # noqa: E402
_pk, _ = _bp(date(2025, 2, 27), d_from=date(2025, 2, 3))
try:
    _pc = sqlite3.connect(_pk)
    _plan = " | ".join(r[3] for r in _pc.execute("EXPLAIN QUERY PLAN " + QW._OPT_DAY, (0, 1)))
    _dplan = " | ".join(r[3] for r in _pc.execute(
        "EXPLAIN QUERY PLAN DELETE FROM backtest_candles_1m WHERE underlying='NIFTY' AND instrument_type IN ('CE','PE') "
        "AND ts>=? AND ts<?", (0, 1)))
    _pc.close()
finally:
    os.unlink(_pk)
check("the per-day option probe SEARCHes the (underlying, type, ts) index", "SEARCH" in _plan and "SCAN" not in _plan, _plan)
check("the partial-day DELETE SEARCHes it too", "SEARCH" in _dplan and "SCAN" not in _dplan, _dplan)
_src = _insp.getsource(QW._partial_days) + _insp.getsource(QW._drop_partial_days) + _insp.getsource(QW._usable_blocks)
_stmts = [m.group(0) for m in _re.finditer(r'"(?:SELECT|DELETE)[^"]*backtest_candles_1m[^"]*"(?:\s*"[^"]*")*', _src)]
check("no pack query in _drop_partial_days / _usable_blocks leaves out underlying (a full-pack scan)",
      all("underlying='NIFTY'" in x for x in _stmts), [x for x in _stmts if "underlying='NIFTY'" not in x])
with audit_muted():
    _r9 = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 3), dt=date(2025, 2, 27),
                                config=cfg, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
check("…and a recorded run still finds its blocks", not _r9.get("aborted") and _r9["summary"].get("recorded_blocks"), _r9.get("reason"))

print("── 10. RECORDED_PACK_COPY_20261212 (DEF-161): the pack is copied in SQLite, partial days never copied")
_D, _F = date(2025, 2, 27), date(2025, 2, 17)
_cw = sqlite3.connect(str(MAIN))
_o = _cw.execute(f"SELECT {RD.COLS} FROM backtest_candles_1m WHERE instrument_type='CE' AND ts>=? ORDER BY ts LIMIT 1",
                 (int(datetime(2025, 2, 20, tzinfo=IST).timestamp()),)).fetchone()
_cw.close()
_rc = RD.connect()
_ins = f"INSERT OR REPLACE INTO backtest_candles_1m ({RD.COLS}) VALUES ({','.join('?' * len(RD.COLS.split(',')))})"
_clash = (_o[0] + 777777,) + tuple(_o[1:7]) + (999.0, 999.0, 999.0, 999.0) + tuple(_o[11:])   # same symbol+ts, other token
_ronly = (_o[0] + 888888, _o[1], _o[2], "NIFTYRECONLY", _o[4], _o[5], _o[6], 5.0, 5.0, 5.0, 5.0) + tuple(_o[11:])
_rc.execute(_ins, _clash)
_rc.execute(_ins, _ronly)
_rc.commit()
_rc.close()
_u = RD.open_union_ro(MAIN, "NIFTY")
_lo, _hi = PCX.day_start(_F) - PCX.OPT_WARM_DAYS * 86400, PCX.day_start(_D) + 86400
_want = set(_u.execute(f"SELECT {RD.COLS} FROM backtest_candles_1m WHERE underlying='NIFTY' AND instrument_type IN ('CE','PE') "
                       "AND ts>=? AND ts<?", (_lo, _hi)).fetchall())
_u.close()
_pk2, _i2 = _bp(_D, d_from=_F)
_pc2 = sqlite3.connect(_pk2)
_got = set(_pc2.execute(f"SELECT {RD.COLS} FROM backtest_candles_1m WHERE instrument_type IN ('CE','PE')").fetchall())
_ix = {r[0] for r in _pc2.execute("SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'idx_%'")}
_pc2.close()
check("TC-REC-0170 the pack holds exactly the corpus ∪ recorder option rows of its range, with all three indexes",
      _got == _want and len(_got) > 1000
      and _ix == {"idx_bt1m_sym_ts", "idx_bt1m_under_exp_ts", "idx_bt1m_under_type_ts"}, (len(_got), len(_want), _ix))
check("TC-REC-0171 the corpus wins where the recorder holds the same contract-minute; a recorder-only row is copied",
      tuple(_o) in _got and _clash not in _got and _ronly in _got, [r for r in _got if r[1] == _o[1] and r[3] in (_o[3], "NIFTYRECONLY")])
_skipd = date(2025, 2, 24)
_pk3, _i3 = _bp(_D, d_from=_F, skip_opt_days=[_skipd.isoformat()])
_pc3 = sqlite3.connect(_pk3)
_s0, _s1 = PCX.day_start(_skipd), PCX.day_start(_skipd) + 86400
_n_opt = _pc3.execute("SELECT COUNT(*) FROM backtest_candles_1m WHERE instrument_type IN ('CE','PE') AND ts>=? AND ts<?",
                      (_s0, _s1)).fetchone()[0]
_n_spot = _pc3.execute("SELECT COUNT(*) FROM backtest_candles_1m WHERE instrument_type='SPOT' AND ts>=? AND ts<?",
                       (_s0, _s1)).fetchone()[0]
_rest = set(_pc3.execute(f"SELECT {RD.COLS} FROM backtest_candles_1m WHERE instrument_type IN ('CE','PE')").fetchall())
_pc3.close()
check("TC-REC-0172 a skipped day's option rows are never copied; its spot stays and every other day is untouched",
      _n_opt == 0 and _n_spot >= 375 and _rest == {r for r in _got if not (_s0 <= r[1] < _s1)},
      (_n_opt, _n_spot, len(_rest)))
for _f in (_pk2, _pk3):
    os.unlink(_f)
_dsrc = _insp.getsource(QW._PackPrep)        # ── RECORDED_AUTO_20261216 ── the pack is prepared there now
check("TC-REC-0173 the recorded run reads the partial days first and hands them to build_pack (no copy-then-delete)",
      _dsrc.index("_source_partial_days(") < _dsrc.index("build_pack(self.d1")
      and "skip_opt_days=self.skipped" in _dsrc and "_drop_partial_days(" not in _dsrc
      and "_drop_partial_days(" not in _insp.getsource(QW._dispatch_recorded))
_tmpd = tempfile.gettempdir()
_before = {f for f in os.listdir(_tmpd) if f.startswith("parity_2025-02-27_")}
_orig_union = RD.open_union_ro


def _boom(*a, **k):
    raise RuntimeError("disk gone")


RD.open_union_ro = _boom
try:
    _bp(_D, d_from=_F)
    _raised = False
except RuntimeError:
    _raised = True
finally:
    RD.open_union_ro = _orig_union
_after = {f for f in os.listdir(_tmpd) if f.startswith("parity_2025-02-27_")}
check("TC-REC-0174 a pack build that fails part-way deletes its temp file and re-raises (no orphaned packs, DEF-157)",
      _raised and _after == _before, (_raised, sorted(_after - _before)))
_rc = RD.connect()
_rc.execute("DELETE FROM backtest_candles_1m WHERE instrument_token IN (?,?)", (_clash[0], _ronly[0]))
_rc.commit()
_rc.close()

print("── 11. RECORDED_AUTO_20261216: recorded data by default; the pack is built during the Dhan part")
import threading as _th                                         # noqa: E402
import app.backtest.tools.corpus_sanitizer as _CS               # noqa: E402
from app.backtest.repo import backtest_queue_repo as _BQ        # noqa: E402


def _seam(ok):
    _c = RD.connect()
    RD.set_meta(_c, "seam_check", json.dumps({"ok": ok}))
    _c.close()


def _packs():
    return {f for f in os.listdir(tempfile.gettempdir()) if f.startswith("parity_2025-02-27_")}


def _join_prep(t=20.0):
    for _t in [x for x in _th.enumerate() if x.name == "recorded-pack"]:
        _t.join(t)


_set_cutover("2025-02-24")                                       # Dhan 3–21 Feb (15 sessions) · recorded 24–27 Feb (4)
_seam(True)
plain = {k: v for k, v in cfg.items() if k != "data_source"}
_W = QW.recorded_wanted
check("TC-REC-0175 a range reaching the cutover takes the recorded part by itself; a range before it, data_source 'dhan', "
      "SCALP_V1 / V3 or another underlying do not; 'recorded' still does",
      _W("EMC_V1", "NIFTY", date(2025, 2, 27), plain) and _W("VET_V1", "NIFTY", "2025-02-24", {})
      and not _W("EMC_V1", "NIFTY", date(2025, 2, 23), plain)
      and not _W("EMC_V1", "NIFTY", date(2025, 2, 27), {**plain, "data_source": "dhan"})
      and not _W("SCALP_V3", "NIFTY", date(2025, 2, 27), plain) and not _W("SCALP_V1", "NIFTY", date(2025, 2, 27), plain)
      and not _W("EMC_V1", "BANKNIFTY", date(2025, 2, 27), plain)
      and _W("EMC_V1", "NIFTY", date(2025, 2, 27), {**plain, "data_source": "recorded"}))
_seam(False)
with audit_muted():
    _nos = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 3), dt=date(2025, 2, 27),
                                 config=plain, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
check("TC-REC-0176 without a passed seam check a run past the cutover runs on Dhan data as before (not refused); "
      "an explicit 'recorded' still asks for the check",
      not _W("EMC_V1", "NIFTY", date(2025, 2, 27), plain) and _W("EMC_V1", "NIFTY", date(2025, 2, 27), {**plain, "data_source": "recorded"})
      and not _nos.get("aborted") and _nos.get("trades") and not (_nos.get("summary") or {}).get("recorded_blocks"),
      (_nos.get("reason"), (_nos.get("summary") or {}).get("recorded_blocks")))
_seam(True)
_before = _packs()
_jb = _BQ.enqueue(strategy_id="EMC_V1", underlying="NIFTY", date_from="2025-02-03", date_to="2025-02-27", config=plain, label="auto")
_nx = _BQ.next_pending()
with audit_muted():
    QW._run_one(_nx)
_row = [j for j in _BQ.list_jobs() if j["job_id"] == _nx["job_id"]][0]
_mc = sqlite3.connect(str(MAIN))
_sj = (_mc.execute("SELECT summary_json FROM backtest_runs WHERE run_id=?", (_row.get("run_id"),)).fetchone() or [None])[0]
_mc.close()
_qs = json.loads(_sj or "{}")
check("TC-REC-0177 a queued job (config without data_source) runs Dhan then recorded data, like the Run button",
      _row["status"] == "done" and _qs.get("dhan_segment") == ["2025-02-03", "2025-02-23"] and _qs.get("recorded_blocks")
      and _qs["recorded_blocks"][0][0] >= "2025-02-24", (_row.get("status"), _row.get("error_text"), _qs.get("dhan_segment"), _qs.get("recorded_blocks")))
_CALLS = []
QW._dispatch_recorded = lambda **k: (_CALLS.append(1), _orig_rec(**k))[1]
_JOBS.run.update(result=None, error=None)
with audit_muted():
    run_start(RunRequest(strategy_id="EMC_V1", underlying="NIFTY", date_from="2025-02-03", date_to="2025-02-27",
                         config_override=plain))
    for _ in range(600):
        if _JOBS.run.get("result") or _JOBS.run.get("error"):
            break
        _time.sleep(0.1)
QW._dispatch_recorded = _orig_rec
check("TC-REC-0178 the Run button with no box ticked (no data_source) takes the recorded part too",
      _CALLS == [1] and _JOBS.run.get("error") is None and (_JOBS.run.get("result") or {}).get("run_id"),
      (_CALLS, _JOBS.run.get("error")))
for _ in range(100):
    if not _JOBS.run["running"]:
        break
    _time.sleep(0.1)
# the pack build is slowed by 2.5 s, so the wait shows; the Dhan part's first progress call is slowed so the build starts in it
import app.parity.parity_core as _PC11                          # noqa: E402
_obp, _ocs = _PC11.build_pack, _CS.ensure_corpus_sane
_ev, _san, _progs = {}, [], []


def _slow_bp(*a, **k):
    _ev["build_start"], _ev["thread"] = _time.time(), _th.current_thread().name
    _r = _obp(*a, **k)
    _time.sleep(2.5)
    return _r


def _wrap_cs(path, **k):
    _r = _ocs(path, **k)
    _san.append((os.path.basename(str(path)), _th.current_thread().name, _r.get("reason")))
    return _r


def _pcb(p):
    if not _progs:
        _time.sleep(0.3)
    _progs.append((_time.time(), dict(p)))


_PC11.build_pack, _CS.ensure_corpus_sane = _slow_bp, _wrap_cs
try:
    with audit_muted():
        _a11 = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 3), dt=date(2025, 2, 27),
                                     config=plain, progress_cb=_pcb, cancel_cb=lambda: False)
finally:
    _PC11.build_pack, _CS.ensure_corpus_sane = _obp, _ocs
_dh_end = max([t for t, p in _progs if not p.get("stage") and p.get("day", 0) <= 15] or [0])
_stage = [p for t, p in _progs if p.get("stage")]
_days = [p.get("day") for t, p in _progs]
check("TC-REC-0179 the recorded part's pack is built on its own thread while the Dhan part runs",
      _ev.get("thread") == "recorded-pack" and _ev.get("build_start", 9e18) < _dh_end and _a11.get("summary", {}).get("recorded_blocks"),
      (_ev, _dh_end))
check("TC-REC-0180 one progress bar over the whole stretch: every update counts the 19 sessions, never goes back, "
      "ends at 19; while the pack is still building it says 'preparing recorded data' at day 15",
      _progs and all(p.get("total_days") == 19 for t, p in _progs) and _days == sorted(_days) and _days[-1] == 19
      and _stage and all(p.get("day") == 15 and p.get("stage") == "preparing recorded data" for p in _stage),
      ([(p.get("day"), p.get("total_days"), p.get("stage")) for t, p in _progs][:40]))
_pk_calls = [x for x in _san if x[0].startswith("parity_")]
check("TC-REC-0181 the pack is sanitized once, on the build thread; every runner then finds it stamped (no 31 s first block)",
      len(_pk_calls) >= 2 and _pk_calls[0][1] == "recorded-pack" and _pk_calls[0][2] != "already sane (stamped)"
      and all(x[2] == "already sane (stamped)" for x in _pk_calls[1:]), _pk_calls)
with audit_muted():
    _x11 = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 3), dt=date(2025, 2, 27),
                                 config={**plain, "data_source": "recorded"}, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
_tk = lambda r: sorted(((t.get("entry_ts") if isinstance(t, dict) else t.entry_ts), round(LCM._trade_net(t) or 0, 2)) for t in r.get("trades") or [])
check("TC-REC-0182 the default run's trades equal an explicit 'recorded' run's (same pack, same blocks)",
      _tk(_a11) and _tk(_a11) == _tk(_x11) and _a11["summary"].get("recorded_blocks") == _x11["summary"].get("recorded_blocks"),
      (len(_tk(_a11)), len(_tk(_x11))))
_cn = []
_PC11.build_pack = _slow_bp
try:
    _t0 = _time.time()
    with audit_muted():
        _c11 = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 3), dt=date(2025, 2, 27),
                                     config=plain, progress_cb=lambda p: _cn.append(1), cancel_cb=lambda: len(_cn) > 0)
    _t_cancel = _time.time() - _t0
    _join_prep()
finally:
    _PC11.build_pack = _obp
_join_prep()
check("TC-REC-0183 cancelled during the Dhan part: the run returns without waiting for the pack, and no pack file is left "
      "(nor after the normal runs above)",
      _t_cancel < 2.4 and not (_c11.get("summary") or {}).get("recorded_blocks") and _packs() == _before,
      (_t_cancel, sorted(_packs() - _before)))
_FE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "frontend", "src", "pages")
if os.path.isdir(_FE):
    _bt = open(os.path.join(_FE, "Backtest.jsx"), encoding="utf-8").read()
    _bq = open(os.path.join(_FE, "backtest", "BacktestQueue.jsx"), encoding="utf-8").read()
    check("TC-REC-0184 Backtest page: no 'Use recorded data' box, the Run button sends no data_source, a note says which data "
          "a run uses; both progress labels show the step",
          "setDataSource" not in _bt and 'type="checkbox" checked={dataSource' not in _bt
          and "const config_override = buildConfig(strategyId);" in _bt and "Queued runs too." in _bt
          and "runProg.stage" in _bt and "prog.stage" in _bq)

print("── 12. DAY_SOURCE_20261226: a day the recorder did not grade clean runs from the download when that holds the whole day")
from app.backtest.util import day_source as _DS                 # noqa: E402
_DS.WHOLE_SIDE = 12                      # the synthetic history holds 13 calls and 13 puts a day (a real downloaded day: 22 to 31)
_set_cutover("2025-02-24")
_seam(True)
_c = RD.connect()
_c.execute("DELETE FROM day_status")
for _d, _q in (("2025-02-24", "clean"), ("2025-02-25", "partial"), ("2025-02-26", "clean"), ("2025-02-27", "clean")):
    _c.execute("INSERT OR REPLACE INTO day_status (day, quality) VALUES (?, ?)", (_d, _q))
_c.commit()
_c.close()
_p0, _p1 = PCX.day_start(date(2025, 2, 25)), PCX.day_start(date(2025, 2, 25)) + 86400
_FL = RD.DHAN_TOKEN_FLOOR


def _retoken(delta, where="", args=()):
    _m = sqlite3.connect(str(MAIN))
    _m.execute("UPDATE backtest_candles_1m SET instrument_token = instrument_token + ? WHERE underlying='NIFTY' "
               f"AND instrument_type IN ('CE','PE') AND ts>=? AND ts<? {where}", (delta, _p0, _p1) + tuple(args))
    _m.commit()
    _m.close()


def _run12():
    with audit_muted():
        _r = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 24), dt=date(2025, 2, 27),
                                   config=plain, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
    _join_prep()
    return _r


def _on25(r_):
    return sorted((t.get("entry_ts") if isinstance(t, dict) else t.entry_ts) for t in r_["trades"] if _d25(t) == "2025-02-25")


_b = _run12()
check("TC-DSRC-0020 before any download the partial day is left out, as it always was",
      _b["summary"].get("recorded_skipped_days") == ["2025-02-25"] and _b["summary"].get("downloaded_days") == [] and not _on25(_b)
      and _b["summary"].get("recorded_blocks") == [["2025-02-24", "2025-02-24"], ["2025-02-26", "2025-02-27"]],
      (_b["summary"].get("recorded_skipped_days"), _b["summary"].get("downloaded_days"), _b["summary"].get("recorded_blocks")))
with audit_muted():
    _full = QW._dispatch_run_impl(strategy_id="EMC_V1", underlying="NIFTY", df=date(2025, 2, 24), dt=date(2025, 2, 27),
                                  config={**plain, "data_source": "dhan"}, progress_cb=lambda *a, **k: None, cancel_cb=lambda: False)
_retoken(_FL)                                                    # the day's chain is now a downloaded one
_a = _run12()
check("TC-DSRC-0021 with the whole day downloaded, the partial day is no longer left out: it trades, and the run is one stretch again",
      _a["summary"].get("recorded_skipped_days") == [] and _a["summary"].get("downloaded_days") == ["2025-02-25"] and len(_on25(_a)) > 0
      and _a["summary"].get("recorded_blocks") == [["2025-02-24", "2025-02-27"]],
      (_a["summary"].get("recorded_skipped_days"), _a["summary"].get("downloaded_days"), _a["summary"].get("recorded_blocks"), len(_on25(_a))))
check("TC-DSRC-0021 …and its trades on that day are those of a run on the downloaded history alone",
      _on25(_a) == _on25(_full) and len(_a["trades"]) == len(_full["trades"]), (_on25(_a), _on25(_full), len(_a["trades"]), len(_full["trades"])))
check("TC-DSRC-0022 the Run tab stops listing that day as left out and names it as read from the download",
      "2025-02-25" not in BRT._recorded_info()["partial_days"] and BRT._recorded_info()["downloaded_days"] == ["2025-02-25"],
      BRT._recorded_info())
# the recorder's own candles of such a day are not mixed in; a recorded day beside it keeps them
_rc = RD.connect()
_mk = lambda _day, _sym: (555000 + _day, PCX.day_start(date(2025, 2, _day)) + 9 * 3600 + 20 * 60, "NIFTY", _sym, "CE", 99999.0, "2025-02-27",   # noqa: E731
                          5.0, 5.0, 5.0, 5.0, 0, 0)
_rc.execute(_ins, _mk(25, "NIFTYMARK25"))
_rc.execute(_ins, _mk(26, "NIFTYMARK26"))
_rc.execute("CREATE TABLE IF NOT EXISTS capture_import (day TEXT NOT NULL, tradingsymbol TEXT NOT NULL, instrument_token INTEGER NOT NULL, "
            "rows INTEGER NOT NULL, first_ts INTEGER NOT NULL, last_ts INTEGER NOT NULL, source TEXT NOT NULL, imported_at INTEGER NOT NULL, "
            "PRIMARY KEY (day, tradingsymbol))")
_rc.execute("INSERT OR REPLACE INTO capture_import VALUES ('2025-02-25', 'NIFTYMARK25', 555025, 1, 0, 0, 't', 0)")
_rc.execute("INSERT OR REPLACE INTO capture_import VALUES ('2025-02-26', 'NIFTYMARK26', 555026, 1, 0, 0, 't', 0)")
_rc.commit()
_rc.close()
_dh = []
_sk = QW._source_partial_days(date(2025, 2, 27), _dh, date(2025, 2, 24))
_pp = QW._PackPrep(date(2025, 2, 24), date(2025, 2, 27)).start()
_pack12 = _pp.wait(lambda: None, lambda: False)
_pc = sqlite3.connect(_pack12)
_marks = {r[0] for r in _pc.execute("SELECT tradingsymbol FROM backtest_candles_1m WHERE tradingsymbol LIKE 'NIFTYMARK%'")}
_n25 = _pc.execute("SELECT COUNT(DISTINCT tradingsymbol) FROM backtest_candles_1m WHERE instrument_type IN ('CE','PE') AND ts>=? AND ts<?", (_p0, _p1)).fetchone()[0]
_pc.close()
_vunk, _pdh = set(_pp.vunk), list(_pp.dhan_days)
_pp.close()
check("TC-DSRC-0023 a day read from the download takes none of the recorder's option candles; the recorded day beside it keeps its own",
      _sk == [] and _dh == ["2025-02-25"] == _pdh and _marks == {"NIFTYMARK26"} and _n25 == 26, (_sk, _dh, _marks, _n25))
check("TC-DSRC-0024 volume checks apply on a day read from the download (it has real volume); they stay off for a recorded day's imported contracts",
      _vunk == {("NIFTYMARK26", "2025-02-26")}, _vunk)
_pkb, _ = _bp(date(2025, 2, 27), d_from=date(2025, 2, 24))
_pcb = sqlite3.connect(_pkb)
_marks_b = {r[0] for r in _pcb.execute("SELECT tradingsymbol FROM backtest_candles_1m WHERE tradingsymbol LIKE 'NIFTYMARK%'")}
_pcb.close()
os.unlink(_pkb)
check("TC-DSRC-0023 …a pack built without the list (the live-against-backtest check of one day) copies as before",
      _marks_b == {"NIFTYMARK25", "NIFTYMARK26"}, _marks_b)
# a thin download is not used
_keep = [r[0] for r in sqlite3.connect(str(MAIN)).execute(
    "SELECT DISTINCT tradingsymbol FROM backtest_candles_1m WHERE instrument_type IN ('CE','PE') AND ts>=? AND ts<? ORDER BY 1 LIMIT 3", (_p0, _p1))]
_retoken(-_FL, "AND tradingsymbol NOT IN (?,?,?)", _keep)
_t = _run12()
check("TC-DSRC-0025 a download that left only a few contracts on the day is not used: the day stays left out",
      _t["summary"].get("recorded_skipped_days") == ["2025-02-25"] and _t["summary"].get("downloaded_days") == [] and not _on25(_t),
      (_t["summary"].get("recorded_skipped_days"), _t["summary"].get("downloaded_days")))
_retoken(_FL, "AND tradingsymbol NOT IN (?,?,?)", _keep)          # whole again
# a day the recorder never graded (after it stops recording): used when the download is whole
_real_cut = RD.CUTOVER
RD.CUTOVER = date(2025, 2, 24)
try:
    _c = RD.connect()
    _c.execute("DELETE FROM day_status WHERE day='2025-02-25'")
    _c.commit()
    _c.close()
    _u = _run12()
    _retoken(-_FL)                                               # the same day with a chain that is not a downloaded one
    _v = _run12()
finally:
    RD.CUTOVER = _real_cut
check("TC-DSRC-0026 a day the recorder never graded runs from the download when that holds the whole day",
      _u["summary"].get("recorded_skipped_days") == [] and _u["summary"].get("downloaded_days") == ["2025-02-25"] and _on25(_u) == _on25(_full),
      (_u["summary"].get("recorded_skipped_days"), _u["summary"].get("downloaded_days")))
check("TC-DSRC-0026 …and stays left out when it holds option candles that are neither recorded clean nor a whole download (DEF-155)",
      _v["summary"].get("recorded_skipped_days") == ["2025-02-25"] and not _on25(_v), _v["summary"].get("recorded_skipped_days"))
_DS.WHOLE_SIDE = 15

print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILED:", FAILS)
    sys.exit(1)
print("ALL SEAM / RECORDED_SOURCE CHECKS PASSED")
