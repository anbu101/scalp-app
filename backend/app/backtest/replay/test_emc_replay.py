#!/usr/bin/env python3
# backend/app/backtest/replay/test_emc_replay.py — ── EMBER_F_20270101 ── (TD-438) TC-EMF-0600…0603
#
# The Trade Replay of a stored backtest of the new Ember, on the made-up market of NIFTY and Sensex (fixture_snx.py) through the real
# runner: every trade on the chart of the index it traded, its 5-minute averages, the levels it was sold at. The pages' own rows, the chart
# without a trade and the evening job: test_replay_own_index.py. Throw-away HOME, no network.
#
#   python3 scripts/run_suites.py backend/app/backtest/replay/test_emc_replay.py
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="emc_replay_test_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP / "home")
(TMP / "home").mkdir()
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import app.backtest.repo.backtest_repo as BR                             # noqa: E402
from app.backtest.emc import ember_data as ED, ember_runner as RUN       # noqa: E402
from app.backtest.replay import overlays as OV, replay_core as RC        # noqa: E402
from app.backtest.snx import fixture_snx as FX, sphinx_data as SD        # noqa: E402
from app.config.fixture_emc_e import EDITION_E                           # noqa: E402
from app.engine.emc import ember_core as core                            # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FAILS, N = [], [0]


def check(tc, name, cond, detail=""):
    N[0] += 1
    try:
        ok = bool(cond() if callable(cond) else cond)
    except Exception as e:
        ok, detail = False, f"{type(e).__name__}: {e} · {detail}"
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {name}" + ("" if ok else f"  [{str(detail)[:900]}]"))
    if not ok:
        FAILS.append(tc)


day_of = lambda ts: datetime.fromtimestamp(ts, IST).date()      # noqa: E731
minute = lambda ts: (ts - FX.t915(day_of(ts))) // 60            # noqa: E731
M = FX.market(TMP / "bt")
SD.NIFTY_EARLY_DAYS, SD.RECORDER_FROM, SD.NOT_MONTHLY = M["early"], FX.REC_FROM, frozenset((FX.BAD_MONTHLY,))
DAYS = [d for d in FX.sessions() if d != FX.SHORT]
BR._db_path, RC.runs_db_path = (lambda: Path(M["db"])), (lambda: str(M["db"]))


def stored(**cfg):
    """A run as the page starts it, stored. -> [(trade, its chart)]"""
    r = RUN.run_ember_backtest(db_path=M["db"], strategy_id="EMC_V1", underlying="NIFTY", date_from=DAYS[0], date_to=DAYS[-1], config_override={"edition": "F", **cfg})
    r["meta"] = {"strategy_id": "EMC_V1", "underlying": "NIFTY", "date_from": DAYS[0].isoformat(), "date_to": DAYS[-1].isoformat()}
    rid = BR.persist_run(r)
    ids = {(x["entry_ts"], x["tradingsymbol"]): x["id"] for x in RC.load_run(rid)["trades"]}
    return [(t, RC.build_replay(rid, ids[(t.entry_ts, t.tradingsymbol)])) for t in r["trades"]]


def line(o, name):
    return dict(next((x["points"] for x in o["spot"]["overlays"] if x.get("id") == name), []))


def level(o, word):
    return next((x["value"] for x in o["spot"]["overlays"] if x["type"] == "level" and x["label"].startswith(word)), None)


print("── a stored run of the new rules")
charts = stored()
src = ED.open_stores(M["db"])
src.load(DAYS[0], DAYS[-1])
early = {str(d) for d in M["early"]}                         # NIFTY days the made-up store has a minute early: the real one is put right in the file
own = {}                                                     # the averages as the rules made them: from the first session on, all of them
for ix, name in ED.NAMES.items():
    a = core.Averages()
    for d in src.days[ix]:
        x = src.index_day(ix, d)[:, 3]
        for k in range(75):
            a.close(x[5 * k:5 * k + 5])
            own[(name, FX.t915(d) + 300 * k)] = (a.fast, a.slow)
src.close()
wrong = []
for t, o in charts:
    d = day_of(t.entry_ts)
    before = [x for x in DAYS if x < d][-1]
    f, s = line(o, "ema_fast"), line(o, "ema_slow")
    off = max([abs(v - own[(t.underlying, ts)][i]) for i, p in enumerate((f, s)) for ts, v in p.items() if str(day_of(ts)) not in early] or [9])
    base = {"NIFTY": (14000, 16500), "SENSEX": (50000, 56000)}[t.underlying]
    if not (o["ok"] and o["underlying"] == t.underlying and base[0] < o["spot"]["bars"][-1][4] < base[1] and o["window"]["days"] == [before.isoformat(), d.isoformat()]
            and len(f) == len(s) == 150 and off < .02 and [(m["ts"], m["price"]) for m in o["markers"]] == [(t.entry_ts, t.entry_price), (t.exit_ts, t.exit_price)]):
        wrong.append((t.tradingsymbol, o.get("error"), o.get("underlying"), o.get("window"), len(f), len(s), off, o.get("notes")))
check("TC-EMF-0600", f"{len(charts)} trades: each opens on the chart of the index it traded, NIFTY or Sensex, with the session before it, the entry and the exit, and "
      "the 5-minute averages 7 and 20 as the rules had them", len({t.underlying for t, _ in charts}) == 2 and not wrong, wrong[:2])
opt = [(t, {x["label"].split()[0]: x["value"] for x in o["premium"]["levels"][t.tradingsymbol]}, o) for t, o in charts]
check("TC-EMF-0600", "… on the option's chart its stop, and the target of the two ways in that have one; the line above names the way in",
      lambda: all(v.get("SL") == t.sl and v.get("TP") == t.tp and o["config_brief"].startswith(f"Ember · {RUN.PART_WORDS[t.leg]} · ") for t, v, o in opt)
      and {t.leg for t, v, _ in opt if "TP" in v} == {"turn"} and not any("unavailable" in n for _, _, o in opt for n in o["notes"]), [(v, o.get("config_brief"), o["notes"]) for _, v, o in opt][:2])
back = []
for t, o in charts:
    if t.exit_reason == "XOVER":                             # the last finished 5-minute candle before the sale
        k, g = FX.t915(day_of(t.exit_ts)) + (minute(t.exit_ts) // 5 - 1) * 300, 1 if t.instrument_type == "CE" else -1
        gap = [g * (line(o, "ema_fast")[q] - line(o, "ema_slow")[q]) for q in (k - 300, k)]
        back.append(gap[0] > 0 > gap[1] or (t.entry_ts > k - 300 and gap[1] < 0))
check("TC-EMF-0601", f"a trend that was sold because the averages crossed back ({len(back)} trades): the lines cross on that very candle", len(back) >= 5 and all(back), back)

print("── the index levels of an open option")
near = stored(index_stop=0.05)
hit = []
for t, o in near:
    if t.exit_reason == "INDEX_SL":
        g, lv = 1 if t.instrument_type == "CE" else -1, level(o, "index stop")
        c = {b[0]: b[4] for b in o["spot"]["bars"]}
        hit.append(lv is not None and g * (c[t.exit_ts - 60] - lv) <= .01 and all(g * (c[q] - lv) > -.01 for q in range(t.entry_ts, t.exit_ts - 60, 60)))
check("TC-EMF-0602", f"pause and trend: the index level they are sold at is drawn, and the index closes beyond it in the very minute before the sale ({len(hit)} trades)", len(hit) >= 5 and all(hit), hit)
run = RC.load_run(charts[0][1]["run_id"])
t0 = next(x for x in run["trades"] if x["tradingsymbol"].startswith("NIFTY") and "Pause" in x["condition"])
trap = {**t0, "id": 1, "instrument_type": "PE", "condition": "Trap · signal 10:47 · at the money"}
o = RC.build_replay_for({**run, "trades": [trap]}, 1)
d = day_of(trap["entry_ts"])
src = ED.open_stores(M["db"])
src.load(DAYS[0], DAYS[-1])
prior = [src.index_day("N", x) for x in src.days["N"] if x < d]
day, sig = core.Day(src.index_day("N", d), prior, 1, core.Averages()), core.mm("10:47")
src.close()
q0 = day.c.copy()
said = {}
for v in (level(o, "index stop"), level(o, "index target")):
    for eps in (-.01, .01):
        day.c = q0.copy()
        day.c[sig + 5] = (v or 0) + eps
        said[(v, eps)] = core.leaves("trap", 1, day, day.c, sig, sig + 1, sig + 5, core.FLAT_DEFAULTS)
check("TC-EMF-0602", "a trap: the levels against it and with it, where the rules sell it; the turn and the morning put have none",
      lambda: list(said.values()) == [None, "INDEX_SL", "INDEX_TP", None] and all(level(o, w) is None for t, o in charts if t.leg == "turn" for w in ("index stop", "index target")), said)

print("── a stored run of the rules before")
old = {**run, "config": {**EDITION_E, "sel_prem_min": 1.0, "sel_prem_max": 999.0}}
o = RC.build_replay_for(old, t0["id"])
ids = {x.get("id") for x in o["spot"]["overlays"]}
check("TC-EMF-0603", "keeps its picture: the crosses of the averages it bought on, and the option's own averages",
      {"ema_fast", "ema_slow", "crosses"} <= ids and [x["id"] for x in o["premium"]["overlays"][t0["tradingsymbol"]]] == ["opt_ema_fast", "opt_ema_slow"]
      and "cross → option" in o["config_brief"] and OV.source_of("EMC_V1", t0["tradingsymbol"]) == {}, (ids, o.get("config_brief"), o.get("notes")))

print(f"\n{N[0] - len(FAILS)} passed, {len(FAILS)} failed")
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if FAILS else 0)
