# backend/app/backtest/tma/test_tma2_expiry_gap_bt.py
# ── TMA2_EXPIRY_GAP_20261227 ── (TD-388) Timberwolf's expiry-day gap rule G in the backtest: the
# parser and pure helpers in tma_v2_engine, then the runner on the synthetic corpus. Off / absent is
# the run it always was; on, an expiry day whose 09:15 open is more than the limit from the previous
# close takes no new entry, every other day and every position already open is unchanged.
#   cd backend && PYTHONPATH=$PWD python3 app/backtest/tma/test_tma2_expiry_gap_bt.py
import os, sys, tempfile
from datetime import date, datetime, timedelta, timezone
os.environ["HOME"] = tempfile.mkdtemp(prefix="tma2_eg_bt_")   # throw-away HOME (DEF-113)
BACKEND = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, BACKEND)
from app.backtest.tma import tma_v2_engine as V2                          # noqa: E402

OK, FAILS = [0], []
IST = timezone(timedelta(hours=5, minutes=30))


def check(n, c, d=""):
    if c:
        OK[0] += 1; print(f"  PASS  {n}")
    else:
        FAILS.append(n); print(f"  FAIL  {n}  [{str(d)[:300]}]")


P = V2.parse_expiry_gap
ON = {"expiry_gap": {"enabled": True, "gap_pct": 0.25}}
# TC-TMA2-0209 — config: off unless enabled and SELL; a value that cannot be used is off
check("TC-TMA2-0209 absent = off", P({}) == 0.0 and P(None) == 0.0)
check("TC-TMA2-0209b disabled = off", P({"expiry_gap": {"enabled": False, "gap_pct": 0.25}}) == 0.0)
check("TC-TMA2-0209c enabled = 0.25", P(ON) == 0.25)
check("TC-TMA2-0209d BUY mode = off", P(ON, "BUY") == 0.0)
check("TC-TMA2-0209e gap left out = the study's 0.25", P({"expiry_gap": {"enabled": True}}) == 0.25)
check("TC-TMA2-0209f 0, negative, 100+, text, None = off",
      all(P({"expiry_gap": {"enabled": True, "gap_pct": v}}) == 0.0 for v in (0, -0.3, 150, "x", None, float("nan"))))


def ds(y, m, d):
    return int(datetime(y, m, d, tzinfo=IST).timestamp())


def cd(day_start, hh, mm, close):
    return {"ts": day_start + (hh * 60 + mm) * 60, "open": close, "high": close, "low": close, "close": close}


def session(day_start, last_hm=(15, 29), close=24000.0):
    out, t = [], 9 * 60 + 15
    while t <= last_hm[0] * 60 + last_hm[1]:
        out.append(cd(day_start, t // 60, t % 60, close if t == last_hm[0] * 60 + last_hm[1] else close - 50))
        t += 1
    return out


MON, TUE = ds(2026, 12, 21), ds(2026, 12, 22)
# TC-TMA2-0210 — the previous close: the 15:29 candle's close, strays left out
s = session(MON) + [cd(MON, 15, 30, 1.0), cd(MON, 18, 5, 2.0)]
check("TC-TMA2-0210 the last candle 09:15–15:29 is the close; 15:30 and evening rows are left out",
      V2.prev_close_of([(s, MON)], TUE) == 24000.0, V2.prev_close_of([(s, MON)], TUE))
s = [cd(MON, 8, 59, 3.0)] + session(MON)
check("TC-TMA2-0210b a pre-09:15 row does not change it", V2.prev_close_of([(s, MON)], TUE) == 24000.0)
check("TC-TMA2-0210c rows out of order: still the 15:29 one",
      V2.prev_close_of([(list(reversed(session(MON))), MON)], TUE) == 24000.0)
FRI = ds(2026, 12, 18)
muh = [cd(MON, 18, 15, 5.0), cd(MON, 19, 0, 6.0)]
check("TC-TMA2-0210d an evening-only session is passed over: the one before counts",
      V2.prev_close_of([(session(FRI, close=23900.0), FRI), (muh, MON)], TUE) == 23900.0)
check("TC-TMA2-0210e a session that ends before 15:25 → unknown (None)",
      V2.prev_close_of([(session(MON, last_hm=(14, 0)), MON)], TUE) is None)
check("TC-TMA2-0210f ends at 15:25 → its 15:25 close",
      V2.prev_close_of([(session(MON, last_hm=(15, 25)), MON)], TUE) == 24000.0)
check("TC-TMA2-0210g no session → None", V2.prev_close_of([], TUE) is None and V2.prev_close_of(None) is None)
OLD = ds(2026, 12, 14)
check("TC-TMA2-0210h previous session more than 5 days back (a missing day) → None",
      V2.prev_close_of([(session(OLD), OLD)], TUE) is None)
check("TC-TMA2-0210i Friday → Tuesday after a Monday holiday (4 days) still counts",
      V2.prev_close_of([(session(FRI), FRI)], TUE) == 24000.0)

# TC-TMA2-0211 — the gap and the block: more than the limit, up or down; exactly the limit is not
G, B = V2.expiry_gap_pct_of, V2.expiry_gap_blocks
check("TC-TMA2-0211 +0.30 % blocks", G(24072.0, 24000.0) == 0.3 and B(G(24072.0, 24000.0), 0.25))
check("TC-TMA2-0211b −0.30 % blocks", G(23928.0, 24000.0) == -0.3 and B(G(23928.0, 24000.0), 0.25))
check("TC-TMA2-0211c exactly 0.25 % does not", G(24060.0, 24000.0) == 0.25 and not B(G(24060.0, 24000.0), 0.25))
check("TC-TMA2-0211d 0.20 % does not", not B(G(24048.0, 24000.0), 0.25))
check("TC-TMA2-0211e open or close unknown → no gap, no block",
      G(None, 24000.0) is None and G(24072.0, None) is None and G(0, 24000.0) is None and not B(None, 0.25))
check("TC-TMA2-0211f limit 0 never blocks", not B(5.0, 0.0))

# ── the runner on the synthetic corpus ──────────────────────────────────────
from app.backtest.replay.replay_synth import build                    # noqa: E402
from app.backtest.tma import backtest_tma_v2_runner as TR               # noqa: E402
from app.backtest.engine.expiry_calendar import expected_expiry_for_day  # noqa: E402
from app.config.strategy_loader import load_strategy_config             # noqa: E402
from app.parity import parity_core as PC                                # noqa: E402

db = os.path.join(os.environ["HOME"], "corpus.db")
D0, D1 = date(2025, 1, 20), date(2025, 3, 14)
build(db, date(2025, 1, 1), D1)
CFG = PC.to_runner_config("TMA_V2", dict(load_strategy_config("TMA_V2")), date(2025, 2, 3))[0]
CFG = dict(CFG, trade_mode="POSITIONAL")
check("TC-TMA2-0212 the app's default carries the rule OFF at 0.25", (CFG.get("expiry_gap") or {}) == {"enabled": False, "gap_pct": 0.25},
      CFG.get("expiry_gap"))
CFG.pop("expiry_gap", None)


def run(**kw):
    return TR.run_tma_v2_backtest(db_path=db, strategy_id="TMA_V2", underlying="NIFTY", date_from=D0,
                                  date_to=D1, config_override=dict(CFG, **kw))


def key(ts):
    return sorted((t.symbol, t.direction, t.entry_ts, t.exit_ts, t.entry_price, t.exit_price, t.exit_reason, t.qty)
                  for t in ts)


base = run()
off = run(expiry_gap={"enabled": False, "gap_pct": 0.25})
check(f"TC-TMA2-0212b switched off = the run without the key ({len(base['trades'])} rows, summary too)",
      key(base["trades"]) == key(off["trades"]) and base["summary"] == off["summary"])
check("TC-TMA2-0212c an off run has no gap diagnostics", "expiry_gap" not in str(base.get("summary")))

# the corpus's own expiry-day gaps, measured the way the runner does
import sqlite3                                                          # noqa: E402
con = sqlite3.connect(db)
gaps, prev = {}, None
d = date(2025, 1, 1)
while d <= D1:
    _d0 = ds(d.year, d.month, d.day)
    sp = [{"ts": r[0], "open": r[1], "close": r[2]} for r in con.execute(
        "SELECT ts, open, close FROM backtest_candles_1m WHERE underlying='NIFTY' AND instrument_type='SPOT' "
        "AND ts>=? AND ts<? ORDER BY ts", (_d0, _d0 + 86400))]
    if sp:
        if prev and expected_expiry_for_day(d) == d and d >= D0:
            gaps[d] = V2.expiry_gap_pct_of(V2.day_open_of(sp, 0, ds(d.year, d.month, d.day) + 555 * 60),
                                           V2.prev_close_of([prev], ds(d.year, d.month, d.day)))
        prev = (sp, ds(d.year, d.month, d.day))
    d += timedelta(days=1)
known = sorted(abs(g) for g in gaps.values() if g is not None)
check(f"TC-TMA2-0213 the corpus has expiry days with a measurable gap ({len(known)})", len(known) >= 4, gaps)
LIM = known[len(known) // 2] if known else 0.25          # about half the expiry days blocked
# …and low enough to block at least one expiry day that a position of the off run is carried INTO (0213e)
_into = [abs(gaps[dd]) for t in base["trades"] for dd in gaps
         if gaps[dd] is not None and datetime.fromtimestamp(t.entry_ts, IST).date() < dd <= datetime.fromtimestamp(t.exit_ts, IST).date()]
if _into and min(_into) - 0.001 > 0:
    LIM = min(LIM, round(min(_into) - 0.001, 4))
blocked = {dd for dd, g in gaps.items() if g is not None and abs(g) > LIM}
on = run(expiry_gap={"enabled": True, "gap_pct": LIM})
dg = on["summary"].get("diag_tma2") or {}


def entry_day(t):
    return datetime.fromtimestamp(t.entry_ts, IST).date()


ent_on = {entry_day(t) for t in on["trades"]}
ent_base = {entry_day(t) for t in base["trades"]}
check(f"TC-TMA2-0213a the run without the rule entered on a day the rule blocks ({sorted(ent_base & blocked)})",
      bool(ent_base & blocked))
check(f"TC-TMA2-0213b on: no entry on a blocked expiry day ({len(blocked)} days)",
      blocked and not (ent_on & blocked), sorted(ent_on & blocked))
check("TC-TMA2-0213c on: the blocked days and the skipped signals are counted",
      dg.get("expiry_gap_days", 0) >= 1 and dg.get("expiry_gap_skips", 0) >= 1 and "expiry_gap" in dg
      and dg.get("expiry_gap_days") <= len(blocked), {k: v for k, v in dg.items() if "gap" in k})
# expiry-day trades never carry, so a blocked day leaves no trace on any other day: the on run is the off run
# without the entries of the blocked days, leg for leg (a position carried INTO a blocked day included)
same_b = [t for t in base["trades"] if entry_day(t) not in blocked]
check("TC-TMA2-0213d on: every trade not entered on a blocked day is the same, leg for leg, before and after it",
      key(same_b) == key(on["trades"]) and len(on["trades"]) < len(base["trades"]), (len(same_b), len(on["trades"])))
held = [t for t in base["trades"] if entry_day(t) < datetime.fromtimestamp(t.exit_ts, IST).date() <= max(blocked)
        and any(entry_day(t) < b <= datetime.fromtimestamp(t.exit_ts, IST).date() for b in blocked)]
on_keys = set(key(on["trades"]))
check(f"TC-TMA2-0213e on: a position carried into a blocked expiry day is kept and closes as before ({len(held)})",
      len(held) >= 1 and all(key([t])[0] in on_keys for t in held), len(held))
check("TC-TMA2-0213f on: the signals seen are the same as off (only entries are skipped)",
      dg.get("signals_total") == (base["summary"].get("diag_tma2") or {}).get("signals_total"))

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILED:", FAILS)
    sys.exit(1)
