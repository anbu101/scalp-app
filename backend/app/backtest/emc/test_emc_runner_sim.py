# backend/app/backtest/emc/test_emc_runner_sim.py
#
# ── EMC_V1_20261011 ── behavioural simulation suite (+ EMC_V1_FIX1_20261011: gap-cross
# toggle, arm tag, independent crossover proof, replay arming marker;
# EMC_V1_BLACKOUT_20261011: arming blackout window; EMC_CARRY_20261012: carry
# overnight, backtest only; EMC_SELL_20261012: leg action SELL + protective wing). Standalone:
#   cd backend && PYTHONPATH=$PWD python3 app/backtest/emc/test_emc_runner_sim.py
# Part 1 pure engine (EMA = Pine ta.ema, crosses, band pick, fills, trail,
# the option track vs a brute-force causal recompute). Part 2 scripted
# sessions through simulate_day (every rule of the spec, one scenario each).
# Part 3 the whole runner on the replay suite's synthetic Black-76 corpus:
# fill / band / ordering / cap / cutoff invariants on every trade.

from __future__ import annotations

import os
import random
import sys
import tempfile
from datetime import date, datetime, timedelta
from types import SimpleNamespace as NS

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, BACKEND)

from emc_v1_engine import (                       # noqa: E402
    EmcBar, Ema, EmaPair, ema_series, crossed, aligned, spot_crosses, pick_in_band,
    OptionEmaTrack, stop_fill, target_fill, effective_stop, DayParams, simulate_day,
    resample_session, SESSION_OPEN_MIN)

IST = 5 * 3600 + 30 * 60
FAILS = []
NPASS = [0]


def check(name: str, ok, note: str = "") -> None:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{('  — ' + str(note)) if (note and not ok) else ''}")
    if ok:
        NPASS[0] += 1
    else:
        FAILS.append(name)


def ds_for(d: date) -> int:
    return int((datetime(d.year, d.month, d.day) - datetime(1970, 1, 1)).total_seconds()) - IST


DS = ds_for(date(2026, 1, 5))
O = SESSION_OPEN_MIN


def b1(minute, o, h, l, c, ds=DS):
    return EmcBar(ds + minute * 60, o, h, l, c)


# ═══════════════════════════════ 1. engine ═══════════════════════════════
print("── engine: EMA (Pine ta.ema, SMA seed) ──")
vals = [10, 11, 12, 13, 14, 15, 16]
e = ema_series(vals, 3)
check("None until period values", e[0] is None and e[1] is None)
check("period-th value is the SMA seed", abs(e[2] - 11.0) < 1e-12)
check("recursive alpha 2/(n+1)", abs(e[3] - (13 * 0.5 + 11 * 0.5)) < 1e-12)
em = Ema(3)
em.update(10); em.update(11)
check("peek before ready returns the seed it would make", abs(em.peek(12) - 11.0) < 1e-12 and em.value is None)
em.update(12)
pk = em.peek(20)
check("peek does not commit", abs(pk - (20 * 0.5 + 11 * 0.5)) < 1e-12 and abs(em.value - 11.0) < 1e-12)
# parity with the fleet's TMA SMA-seeded EMA
try:
    from app.backtest.tma.tma_v1_engine import ema_series as tma_ema
    random.seed(3)
    xs = [100 + random.uniform(-5, 5) for _ in range(300)]
    a, b = ema_series(xs, 21), tma_ema(xs, 21)
    check("bit-identical to TMA_V1's SMA-seeded EMA (300 values)",
          all((p is None and q is None) or (p is not None and q is not None and abs(p - q) < 1e-9)
              for p, q in zip(a, b)))
except Exception as ex:   # pragma: no cover
    check("TMA EMA parity (import)", False, repr(ex))

print("── engine: crosses / alignment ──")
check("crossover", crossed(1, 2, 3, 2) == 1)
check("crossover from equality", crossed(2, 2, 3, 2) == 1)
check("crossunder", crossed(3, 2, 1, 2) == -1)
check("no cross when staying above", crossed(3, 2, 4, 2) == 0)
check("touch without crossing is not a cross", crossed(3, 2, 2, 2) == 0)
check("None → 0", crossed(None, 2, 3, 2) == 0)
check("aligned CE/PE", aligned("CE", 2, 1) and aligned("PE", 1, 2) and not aligned("CE", 1, 1) and not aligned("PE", None, 1))
pair = EmaPair(2, 3)
bars = [EmcBar(DS + (O + 5 * i) * 60, 0, 0, 0, c, O + 5 * i + 4) for i, c in enumerate([10, 10, 10, 12, 14, 9, 7, 7])]
xs = spot_crosses(bars, pair)
check("spot_crosses keyed by bar end minute, both directions",
      list(xs.values()) == [1, -1] and all((k - O + 1) % 5 == 0 for k in xs), str(xs))
p2 = EmaPair(2, 3)
x1 = spot_crosses(bars[:4], p2)
x2 = spot_crosses(bars[4:], p2)
check("continuous across sessions (split == whole)", {**x1, **x2} == xs)

print("── engine: band pick ──")
qs = [{"sym": "A", "strike": 23000, "price": 210}, {"sym": "B", "strike": 23050, "price": 195.5},
      {"sym": "C", "strike": 23100, "price": 168}, {"sym": "D", "strike": 23150, "price": 150},
      {"sym": "E", "strike": 23200, "price": 149.95}]
check("highest premium inside [150,200]", pick_in_band(qs, 150, 200)["sym"] == "B")
check("band is inclusive at both ends", pick_in_band(qs, 150, 195.5)["sym"] == "B" and
      pick_in_band(qs, 150, 150)["sym"] == "D")
check("lowest pick", pick_in_band(qs, 150, 200, pick="lowest")["sym"] == "D")
check("nothing in band → None", pick_in_band(qs, 300, 400) is None)
tie = [{"sym": "X", "strike": 23000, "price": 180}, {"sym": "Y", "strike": 23100, "price": 180}]
check("tie → strike nearer spot", pick_in_band(tie, 150, 200, spot=23090)["sym"] == "Y")

print("── engine: fills / trail ──")
B = NS(open=100, high=110, low=90, close=105)
check("stop touched books AT level", stop_fill(95, B) == 95)
check("stop gapped books the open", stop_fill(101, B) == 100)
check("stop not reached", stop_fill(89, B) is None)
check("target touched books AT level", target_fill(108, B) == 108)
check("target gapped books the open", target_fill(99, B) == 100)
check("trail not armed below trigger", effective_stop(entry=100, peak=115, sl_level=80, trail_on=True,
                                                      trail_trigger=20, trail_gap=10) == (80, False))
check("trail armed at trigger: peak − gap", effective_stop(entry=100, peak=120, sl_level=80, trail_on=True,
                                                           trail_trigger=20, trail_gap=10) == (110, True))
check("trail never below fixed SL", effective_stop(entry=100, peak=100, sl_level=80, trail_on=True,
                                                   trail_trigger=0, trail_gap=30) == (80, False))
check("trail with SL off", effective_stop(entry=100, peak=105, sl_level=None, trail_on=True,
                                          trail_trigger=0, trail_gap=10) == (95, True))

print("── engine: option track vs brute-force causal recompute ──")
random.seed(11)
px = 180.0
warm_1m, today_1m = [], []
DSW = ds_for(date(2026, 1, 2))
for m in range(O, O + 375):
    o = px; px = max(5, px + random.uniform(-2, 2))
    warm_1m.append(EmcBar(DSW + m * 60, o, max(o, px) + 0.5, min(o, px) - 0.5, px))
for m in range(O, O + 375):
    if random.random() < 0.07:                # missing prints
        continue
    o = px; px = max(5, px + random.uniform(-2, 2))
    today_1m.append(EmcBar(DS + m * 60, o, max(o, px) + 0.5, min(o, px) - 0.5, px))
warm = resample_session(warm_1m, day_start_epoch=DSW, tf_minutes=5)
tr = OptionEmaTrack(fast=9, slow=21, tf=5, ds=DS, warm_bars=warm, today_1m=today_1m)
tr2 = OptionEmaTrack(fast=9, slow=21, tf=5, ds=DS, warm_bars=warm, today_1m=today_1m)
ok_i = ok_c = True
for k in range(O, O + 375):
    known = [c for c in today_1m if (c.ts - DS) // 60 <= k]
    tb = resample_session(known, day_start_epoch=DS, tf_minutes=5)   # last bar = forming (partial) when k isn't an end
    closes_i = [b.close for b in warm] + [b.close for b in tb]
    closes_c = [b.close for b in warm] + [b.close for b in tb if b.end_min <= k]
    fi, si, ni = tr.at(k, True)
    fc, sc, nc = tr2.at(k, False)
    rf, rs = ema_series(closes_i, 9)[-1], ema_series(closes_i, 21)[-1]
    cf, cs = ema_series(closes_c, 9)[-1], ema_series(closes_c, 21)[-1]
    if abs(fi - rf) > 1e-9 or abs(si - rs) > 1e-9 or ni != len(closes_i):
        ok_i = False
    if abs(fc - cf) > 1e-9 or abs(sc - cs) > 1e-9 or nc != len(closes_c):
        ok_c = False
check("intrabar: every minute equals EMA over closed bars + the forming bar's latest print", ok_i)
check("bar_close: every minute equals EMA over closed bars only", ok_c)
cold = OptionEmaTrack(fast=9, slow=21, tf=5, ds=DS, warm_bars=[], today_1m=today_1m)
f, s, n = cold.at(O + 30, True)
check("cold contract: slow EMA not ready after 7 bars", s is None and n <= 7)
try:
    cold.at(O + 10)
    back = False
except ValueError:
    back = True
check("track refuses to go backwards in time (no accidental lookahead)", back)

# ═══════════════════════════ 2. scripted sessions ═══════════════════════════
print("── simulate_day: scripted sessions ──")


class FakeTrack:
    """Scripted option EMA: aligned (for its side) from minute `from_k` on."""
    def __init__(self, side, from_k, ready_k=None):
        self.side, self.from_k, self.ready_k = side, from_k, ready_k

    def at(self, k, intrabar=True):
        if self.ready_k is not None and k < self.ready_k:
            return None, None, 5
        up = k >= self.from_k
        if self.side == "CE":
            return (2.0, 1.0, 30) if up else (1.0, 2.0, 30)
        return (1.0, 2.0, 30) if up else (2.0, 1.0, 30)


def flat_bars(price_by_min, hl=1.0):
    """{min: bar} from {min: close}; open = previous close."""
    out, prev = {}, None
    for m in sorted(price_by_min):
        v = price_by_min[m]
        if isinstance(v, tuple):                 # explicit (o, h, l, c)
            out[m] = NS(open=v[0], high=v[1], low=v[2], close=v[3])
            prev = v[3]
            continue
        c = v
        o = prev if prev is not None else c
        out[m] = NS(open=o, high=max(o, c) + hl, low=min(o, c) - hl, close=c)
        prev = c
    return out


def P(**kw):
    base = dict(sel_lo=150, sel_hi=200, sel_pick="highest", direction="BOTH", intrabar=True, opt_min_bars=21,
                fill="close", sl_pts=20, tp_pts=40, trail_on=False, trail_trigger=20, trail_gap=15,
                xover_exit=True, block_min=14 * 60 + 30, eod_min=15 * 60 + 15, max_trades=0, max_losses=0)
    base.update(kw)
    return DayParams(**base)


def run(p, cross_at, chain, tracks, net=None):
    """chain: {sym: (side, strike, {min: close})}; tracks: {sym: FakeTrack}."""
    bars = {s: flat_bars(v[2]) for s, v in chain.items()}

    def quotes_at(k, side):
        return [{"sym": s, "strike": v[1], "price": bars[s][k].close} for s, v in chain.items()
                if v[0] == side and k in bars[s]]

    dg = {}
    tr = simulate_day(p=p, cross_at=cross_at, quotes_at=quotes_at, bars_of=lambda s: bars.get(s, {}),
                      track_of=lambda c: tracks[c["sym"]],
                      net_of=net or (lambda a, b: (b - a) * 65 - 40), spot_at=lambda k: 23000.0, diag=dg)
    return tr, dg


M = lambda hh, mm: hh * 60 + mm            # noqa: E731
ALL = range(O, M(15, 30))


def const(v, **over):
    d = {m: v for m in ALL}
    d.update(over)
    return d


# S1: up cross 10:04 → highest CE in band; option already aligned → entry at once (close fill)
chain = {"CE1": ("CE", 23000, const(230)), "CE2": ("CE", 23050, const(190)), "CE3": ("CE", 23100, const(160)),
         "PE1": ("PE", 23000, const(175))}
tr, dg = run(P(), {M(10, 4): 1}, chain, {"CE2": FakeTrack("CE", 0)})
t = tr[0] if tr else None
check("S1 picks the highest CE premium in [150,200]", t and t.sym == "CE2" and t.side == "CE", tr)
check("S1 already aligned → entry at the cross minute's close", t and t.entry_min == M(10, 4) and t.aligned_at_setup and t.entry_px == 190)
check("S1 flat premium → EOD exit at the open of 15:15", t and t.reason == "EOD" and t.exit_min == M(15, 15))

# S2: not aligned at setup → waits; option EMA aligns at 10:21 → entry 10:21 (close) / 10:22 open (next_open)
ce = const(180)
ce.update({M(10, 21): 184, M(10, 22): 186})
chain = {"CE2": ("CE", 23050, ce)}
tr, dg = run(P(), {M(10, 4): 1}, chain, {"CE2": FakeTrack("CE", M(10, 21))})
check("S2 waits for the option's own EMA alignment, then buys (close fill)",
      tr and tr[0].entry_min == M(10, 21) and tr[0].entry_px == 184 and tr[0].waited == 17 and not tr[0].aligned_at_setup, tr)
tr, dg = run(P(fill="next_open"), {M(10, 4): 1}, chain, {"CE2": FakeTrack("CE", M(10, 21))})
check("S2 next_open fill = the next minute's open", tr and tr[0].entry_min == M(10, 22) and tr[0].entry_px == 184, tr)

# S3: SL / TP on premium points, pessimistic order
ce = const(180)
ce.update({M(10, 30): 158, M(10, 31): 150})           # bar 10:30 low = 157 → SL 160 touched
chain = {"CE2": ("CE", 23050, ce)}
tr, _ = run(P(), {M(10, 4): 1}, chain, {"CE2": FakeTrack("CE", 0)})
check("S3 SL = entry − sl_pts, books AT the level", tr and tr[0].reason == "SL" and tr[0].exit_px == 160 and tr[0].exit_min == M(10, 30), tr)
ce = const(180)
ce.update({M(11, 0): 221})
tr, _ = run(P(), {M(10, 4): 1}, {"CE2": ("CE", 23050, ce)}, {"CE2": FakeTrack("CE", 0)})
check("S3 TP = entry + tp_pts, books AT the level", tr and tr[0].reason == "TP" and tr[0].exit_px == 220, tr)
ce = const(180)
ce[M(11, 0)] = (180, 190, 170, 182)                     # touches 176 AND 184
tr, _ = run(P(sl_pts=4, tp_pts=4), {M(10, 4): 1}, {"CE2": ("CE", 23050, ce)}, {"CE2": FakeTrack("CE", 0)})
check("S3 bar touching both → stop first (pessimistic)", tr and tr[0].reason == "SL" and tr[0].exit_min == M(11, 0)
      and tr[0].exit_px == 176, tr)
ce = const(180)
ce[M(11, 0)] = (150, 152, 149, 151)                     # gaps through the stop at the open
tr, _ = run(P(), {M(10, 4): 1}, {"CE2": ("CE", 23050, ce)}, {"CE2": FakeTrack("CE", 0)})
check("S3 gap through the stop books the open (worse than the level)", tr and tr[0].exit_px == 150, tr)

# S4: opposite spot cross exits (XOVER) and arms the other side in the same minute
ce, pe = const(180), const(170)
ce[M(11, 9)] = 190
chain = {"CE2": ("CE", 23050, ce), "PE2": ("PE", 23000, pe)}
tr, dg = run(P(tp_pts=0, sl_pts=0), {M(10, 4): 1, M(11, 9): -1}, chain,
             {"CE2": FakeTrack("CE", 0), "PE2": FakeTrack("PE", 0)})
check("S4 down cross exits the CE at that close (XOVER)", len(tr) >= 1 and tr[0].reason == "XOVER" and tr[0].exit_min == M(11, 9) and tr[0].exit_px == 190, tr)
check("S4 …and buys the PE (already aligned) in the same minute", len(tr) == 2 and tr[1].side == "PE" and tr[1].entry_min == M(11, 9))
tr, dg = run(P(tp_pts=0, sl_pts=0, xover_exit=False), {M(10, 4): 1, M(11, 9): -1}, chain,
             {"CE2": FakeTrack("CE", 0), "PE2": FakeTrack("PE", 0)})
check("S4 xover_exit off: CE held to EOD, PE signal dropped (one position at a time)",
      len(tr) == 1 and tr[0].reason == "EOD" and dg.get("sig_dropped_open") == 1, (tr, dg))

# S5: a pending setup is REPLACED by the opposite cross; expires at the cutoff
chain = {"CE2": ("CE", 23050, const(180)), "PE2": ("PE", 23000, const(170))}
tr, dg = run(P(), {M(10, 4): 1, M(10, 29): -1}, chain,
             {"CE2": FakeTrack("CE", 10 ** 9), "PE2": FakeTrack("PE", M(10, 40))})
check("S5 opposite cross replaces the unfilled CE setup; PE fills later",
      len(tr) == 1 and tr[0].side == "PE" and tr[0].entry_min == M(10, 40) and dg.get("setups_replaced") == 1, (tr, dg))
tr, dg = run(P(), {M(14, 9): 1}, {"CE2": ("CE", 23050, const(180))}, {"CE2": FakeTrack("CE", M(14, 30))})
check("S5 option aligns at 14:30 → no entry (cutoff), setup expired", tr == [] and dg.get("setups_expired_cutoff") == 1, dg)
tr, dg = run(P(), {M(14, 9): 1}, {"CE2": ("CE", 23050, const(180))}, {"CE2": FakeTrack("CE", M(14, 29))})
check("S5 alignment on the 14:29 close is still in time", len(tr) == 1 and tr[0].entry_min == M(14, 29))
tr, dg = run(P(), {M(14, 34): 1}, {"CE2": ("CE", 23050, const(180))}, {"CE2": FakeTrack("CE", 0)})
check("S5 spot cross after the cutoff arms nothing", tr == [] and dg.get("sig_dropped_cutoff") == 1, dg)

# S6: band / direction / warm-up
tr, dg = run(P(), {M(10, 4): 1}, {"CE1": ("CE", 23000, const(240))}, {})
check("S6 nothing in band → no setup (counted)", tr == [] and dg.get("setup_no_band") == 1, dg)
tr, dg = run(P(direction="PE"), {M(10, 4): 1}, {"CE2": ("CE", 23050, const(180))}, {"CE2": FakeTrack("CE", 0)})
check("S6 direction PE ignores up crosses", tr == [] and dg.get("sig_dropped_dir") == 1)
tr, dg = run(P(), {M(9, 19): 1}, {"CE2": ("CE", 23050, const(180))}, {"CE2": FakeTrack("CE", 0, ready_k=M(10, 30))})
check("S6 option EMA not ready → waits; enters once ready", len(tr) == 1 and tr[0].entry_min == M(10, 30)
      and dg.get("entries_after_warmup_wait") == 1, (tr, dg))

# S7: daily caps — max trades, max losing trades
crosses = {M(9, 29): 1, M(9, 49): -1, M(10, 9): 1, M(10, 29): -1, M(10, 49): 1}
chain = {"CE2": ("CE", 23050, const(180)), "PE2": ("PE", 23000, const(170))}
tks = {"CE2": FakeTrack("CE", 0), "PE2": FakeTrack("PE", 0)}
tr, dg = run(P(max_trades=2), crosses, chain, tks)
check("S7 max trades/day = 2", len(tr) == 2 and dg.get("sig_dropped_trades", 0) >= 1, (len(tr), dg))
tr, dg = run(P(max_losses=2), crosses, chain, tks, net=lambda a, b: -100.0)
check("S7 max losing trades/day = 2 halts new entries", len(tr) == 2 and dg.get("days_halted_losses") == 1
      and dg.get("sig_dropped_losses", 0) >= 1, (len(tr), dg))
tr, dg = run(P(max_losses=2), crosses, chain, tks, net=lambda a, b: 100.0)
check("S7 winners do not count toward the losing cap", len(tr) == 5)

# S8: trailing SL
ce = const(180)
ce.update({M(10, 10): 195, M(10, 11): 205, M(10, 12): 212, M(10, 13): 199, M(10, 14): 196})
tr, _ = run(P(tp_pts=0, trail_on=True, trail_trigger=20, trail_gap=15), {M(10, 4): 1}, {"CE2": ("CE", 23050, ce)},
            {"CE2": FakeTrack("CE", 0)})
# peak through 10:12 = 213 (high = close+1) → stop 198; 10:13 bar low 198 → TSL @ 198
check("S8 trailing stop arms at +trigger and books peak − gap", tr and tr[0].reason == "TSL" and tr[0].exit_px == 198
      and tr[0].exit_min == M(10, 13), tr)
tr, _ = run(P(tp_pts=0, trail_on=False), {M(10, 4): 1}, {"CE2": ("CE", 23050, ce)}, {"CE2": FakeTrack("CE", 0)})
check("S8 same path without trail → held (EOD)", tr and tr[0].reason == "EOD")
ce2 = const(180)
ce2.update({M(10, 10): 230})                            # one bar: high 231 → the same bar's low must NOT hit a trail set by its own high
tr, _ = run(P(tp_pts=0, trail_on=True, trail_trigger=20, trail_gap=15), {M(10, 4): 1}, {"CE2": ("CE", 23050, ce2)},
            {"CE2": FakeTrack("CE", 0)})
check("S8 trail uses the PREVIOUS bars' peak (no same-bar high→low)", tr and tr[0].exit_min == M(10, 11) and tr[0].reason == "TSL", tr)

# S9: EOD with a missing 15:15 bar → last mark; positions never cross the day
ce = {m: 180 for m in range(O, M(15, 12))}
tr, dg = run(P(), {M(10, 4): 1}, {"CE2": ("CE", 23050, ce)}, {"CE2": FakeTrack("CE", 0)})
check("S9 EOD at last mark when the square-off minute has no print", tr and tr[0].reason == "EOD" and tr[0].exit_px == 180
      and dg.get("stale_marks", 0) >= 1, (tr, dg))

# S10: arming blackout (EMC_V1_BLACKOUT_20261011)
chain = {"CE2": ("CE", 23050, const(180)), "PE2": ("PE", 23000, const(170))}
tks = {"CE2": FakeTrack("CE", 0), "PE2": FakeTrack("PE", 0)}
tr, dg = run(P(skip_from=M(9, 30), skip_to=M(10, 0)), {M(9, 44): 1}, chain, tks)
check("S10 a cross closing inside the blackout arms nothing", tr == [] and dg.get("sig_dropped_blackout") == 1, (tr, dg))
tr, dg = run(P(skip_from=M(9, 30), skip_to=M(10, 0)), {M(10, 4): 1}, chain, tks)
check("S10 'to' is exclusive: the 10:04 close arms", len(tr) == 1 and tr[0].sel_min == M(10, 4))
tr, dg = run(P(skip_from=M(9, 30), skip_to=M(10, 0)), {M(9, 29): 1}, chain, tks)
check("S10 'from' is inclusive only for minutes ≥ from: the 09:29 close arms", len(tr) == 1)
tr, dg = run(P(skip_from=M(9, 30), skip_to=M(10, 0), sl_pts=0, tp_pts=0), {M(9, 24): 1, M(9, 49): -1}, chain, tks)
check("S10 a blacked-out opposite cross still exits the open position (XOVER), arms no PE",
      len(tr) == 1 and tr[0].reason == "XOVER" and tr[0].exit_min == M(9, 49) and dg.get("sig_dropped_blackout") == 1, (tr, dg))
tr, dg = run(P(skip_from=M(9, 30), skip_to=M(10, 0)), {M(9, 24): 1, M(9, 49): -1}, chain,
             {"CE2": FakeTrack("CE", 10 ** 9), "PE2": FakeTrack("PE", 0)})
check("S10 a blacked-out opposite cross still cancels the pending setup", tr == [] and dg.get("setups_replaced") == 1, dg)

# S11: leg action SELL (EMC_SELL_20261012)
SP = lambda **kw: P(sell=True, **kw)                       # noqa: E731
chain = {"CE2": ("CE", 23050, const(180)), "PE2": ("PE", 23000, const(170)), "PE1": ("PE", 22950, const(140))}
tr, dg = run(SP(), {M(10, 4): 1}, chain, {"PE2": FakeTrack("PE", 0)})
check("S11 SELL: an UP cross sells the PUT (highest in band), not the call",
      tr and tr[0].side == "PE" and tr[0].sym == "PE2" and tr[0].sell, tr)
check("S11 SELL: SL above / TP below the entry premium", tr and tr[0].sl == 190 and tr[0].tp == 130, tr)
tr, _ = run(SP(), {M(10, 4): -1}, chain, {"CE2": FakeTrack("PE", 0)})
check("S11 SELL: a DOWN cross sells the CALL", tr and tr[0].side == "CE" and tr[0].sym == "CE2")
tr, _ = run(SP(), {M(10, 4): 1}, chain, {"PE2": FakeTrack("CE", 0)})
check("S11 SELL: the sold option's own EMA must be FALLING (fast < slow) — rising premium never triggers", tr == [], tr)
tr, _ = run(SP(), {M(10, 4): 1}, chain, {"PE2": FakeTrack("PE", M(10, 30))})
check("S11 SELL: waits until the sold premium turns down", tr and tr[0].entry_min == M(10, 30) and not tr[0].aligned_at_setup)
pe = const(170)
pe[M(11, 0)] = (172, 192, 171, 185)                     # high 192 ≥ SL 190
tr, _ = run(SP(), {M(10, 4): 1}, {"PE2": ("PE", 23000, pe)}, {"PE2": FakeTrack("PE", 0)})
check("S11 SELL: stop on the bar HIGH, books AT the level", tr and tr[0].reason == "SL" and tr[0].exit_px == 190
      and tr[0].exit_min == M(11, 0), tr)
pe = const(170)
pe[M(11, 0)] = (205, 210, 200, 202)                     # opens through the stop
tr, _ = run(SP(), {M(10, 4): 1}, {"PE2": ("PE", 23000, pe)}, {"PE2": FakeTrack("PE", 0)})
check("S11 SELL: a gap through the stop books the open (worse than the level)", tr and tr[0].exit_px == 205, tr)
pe = const(170)
pe[M(11, 0)] = (168, 169, 128, 131)                     # low 128 ≤ TP 130
tr, _ = run(SP(), {M(10, 4): 1}, {"PE2": ("PE", 23000, pe)}, {"PE2": FakeTrack("PE", 0)})
check("S11 SELL: target on the bar LOW, books AT the level", tr and tr[0].reason == "TP" and tr[0].exit_px == 130, tr)
pe = const(170)
pe[M(11, 0)] = (170, 195, 125, 170)                     # touches both
tr, _ = run(SP(), {M(10, 4): 1}, {"PE2": ("PE", 23000, pe)}, {"PE2": FakeTrack("PE", 0)})
check("S11 SELL: a bar touching both → stop first (pessimistic)", tr and tr[0].reason == "SL", tr)
tr, dg = run(SP(sl_pts=0, tp_pts=0), {M(10, 4): 1, M(11, 9): -1}, {"PE2": ("PE", 23000, const(170)), "CE2": ("CE", 23050, const(180))},
             {"PE2": FakeTrack("PE", 0), "CE2": FakeTrack("PE", 0)})
check("S11 SELL: the opposite cross buys back the short PE and sells the CE", len(tr) == 2 and tr[0].reason == "XOVER"
      and tr[0].side == "PE" and tr[1].side == "CE" and tr[1].entry_min == M(11, 9), tr)
pe = const(170)
pe.update({M(10, 10): 150, M(10, 11): 140, M(10, 12): 145, M(10, 13): 156})
tr, _ = run(SP(tp_pts=0, trail_on=True, trail_trigger=20, trail_gap=15), {M(10, 4): 1}, {"PE2": ("PE", 23000, pe)},
            {"PE2": FakeTrack("PE", 0)})
# trough through 10:12 = 139 (low = close − 1) → stop 154; 10:13 bar high 157 → TSL @ 154
check("S11 SELL: trailing stop follows the TROUGH (+gap), books AT it", tr and tr[0].reason == "TSL" and tr[0].exit_px == 154, tr)
tr, _ = run(SP(direction="CE"), {M(10, 4): -1}, chain, {"CE2": FakeTrack("PE", 0)})
check("S11 SELL: direction filter reads the CROSS (bullish only drops a down cross)", tr == [])

# ═══════════════════════════ 3. runner on a corpus ═══════════════════════════
print("── runner: synthetic Black-76 corpus (replay suite generator) ──")
try:
    from app.backtest.replay import replay_synth
    from app.backtest.emc.backtest_emc_runner import run_emc_backtest, _merge_cfg, validate, DEFAULTS
    APP = True
except Exception as ex:   # pragma: no cover
    APP = False
    print(f"  SKIP  runner e2e (app tree unavailable: {ex!r})")

if APP:
    tmp = tempfile.mkdtemp(prefix="emc_sim_")
    db = os.path.join(tmp, "backtest.db")
    days = replay_synth.build(db, d0=date(2025, 1, 1), d1=date(2025, 2, 28), strikes_each_side=8, with_fut=False)
    import sqlite3
    from app.backtest.engine.expiry_calendar import expected_expiry_for_day

    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row

    def opt_bar(sym, ts):
        r = con.execute("SELECT open, high, low, close FROM backtest_candles_1m WHERE tradingsymbol=? AND ts=?",
                        (sym, ts)).fetchone()
        return r

    def chain_close(day, side, ts):
        exp = expected_expiry_for_day(day).isoformat()
        return [(r["tradingsymbol"], r["close"]) for r in con.execute(
            "SELECT tradingsymbol, close FROM backtest_candles_1m WHERE underlying='NIFTY' AND instrument_type=? "
            "AND expiry=? AND ts=?", (side, exp, ts))]

    def IST_DATE(ts):
        return (datetime(1970, 1, 1) + timedelta(seconds=ts + IST)).date()

    base = {"sel_prem_min": 60, "sel_prem_max": 140}   # synthetic chain is cheaper than live NIFTY
    progress = []
    res = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                           date_to=date(2025, 2, 28), config_override=dict(base, fill_mode="close"),
                           progress_cb=progress.append)
    T = res["trades"]
    dg = res["summary"].get("diag_emc", {})
    check("runner produced trades on the synthetic corpus", len(T) >= 10, f"{len(T)} trades · {dg}")
    check("progress callback per session", len(progress) == dg.get("days_total"))
    ok_band = ok_hi = ok_ord = ok_time = ok_fill = ok_lvl = True
    bad = []
    for t in T:
        d = IST_DATE(t.entry_ts)
        sel = float(t.condition.split("sel₹")[1].split("·")[0])
        if not (60 <= sel <= 140):
            ok_band = False
        # selection minute = entry minute − wait (close fill)
        wait = 0 if "·aligned·" in t.condition else int(t.condition.split("·wait")[1].split("m")[0])
        sel_ts = t.entry_ts - wait * 60
        others = [c for s, c in chain_close(d, t.instrument_type, sel_ts) if 60 <= c <= 140]
        if others and abs(max(others) - sel) > 1e-6:
            ok_hi = False
            bad.append((t.tradingsymbol, sel, max(others)))
        if not (t.entry_ts < t.exit_ts or (t.exit_reason in ("SL", "TP", "TSL") and t.exit_ts > t.entry_ts)):
            ok_ord = False
        em = (t.entry_ts - ds_for(d)) // 60
        xm = (t.exit_ts - ds_for(d)) // 60
        if em >= 14 * 60 + 30 or xm > 15 * 60 + 15 or IST_DATE(t.exit_ts) != d:
            ok_time = False
        eb = opt_bar(t.tradingsymbol, t.entry_ts)
        if eb is None or abs(eb["close"] - t.entry_price) > 0.011:
            ok_fill = False
        if t.exit_reason == "SL" and t.exit_price > t.entry_price - 20 + 0.011:
            ok_lvl = False
        if t.exit_reason == "TP" and t.exit_price < t.entry_price + 40 - 0.011:
            ok_lvl = False
        if t.exit_reason == "EOD":
            xb = opt_bar(t.tradingsymbol, t.exit_ts)
            if xb is not None and abs(xb["open"] - t.exit_price) > 0.011:
                ok_lvl = False
        if t.exit_reason == "XOVER":
            xb = opt_bar(t.tradingsymbol, t.exit_ts)
            if xb is not None and abs(xb["close"] - t.exit_price) > 0.011:
                ok_lvl = False
    check("every selection premium inside the band", ok_band)
    check("every selection is the HIGHEST in-band premium of its side at that minute", ok_hi, bad[:3])
    check("exit strictly after entry", ok_ord)
    check("no entry at/after 14:30, no exit after 15:15, no overnight", ok_time)
    check("close-fill entry price = the option's 1m close", ok_fill)
    check("SL/TP/EOD/XOVER exit prices obey their conventions", ok_lvl)
    srt = sorted(T, key=lambda x: x.entry_ts)
    check("one position at a time", all(a.exit_ts <= b.entry_ts for a, b in zip(srt, srt[1:])))
    reasons = {t.exit_reason for t in T}
    check("several exit kinds exercised", len(reasons) >= 3, reasons)
    check("expiry is the expected weekly", all(t.expiry == expected_expiry_for_day(IST_DATE(t.entry_ts)).isoformat() for t in T))
    check("net = gross − charges on every trade", all(abs(t.net_pnl - (t.pnl - t.charges)) < 0.02 for t in T))
    check("both option-trigger paths used (aligned at setup / after wait)",
          dg.get("entries_aligned_at_setup", 0) > 0 and dg.get("entries_after_wait", 0) > 0, dg)

    # next_open fill
    r2 = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                          date_to=date(2025, 2, 28), config_override=dict(base))
    ok = True
    for t in r2["trades"]:
        b = opt_bar(t.tradingsymbol, t.entry_ts)
        if b is None or abs(b["open"] - t.entry_price) > 0.011:
            ok = False
    check("default next_open fill = the following minute's option open", ok and r2["trades"])

    # caps
    r3 = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                          date_to=date(2025, 2, 28), config_override=dict(base, max_trades_per_day=1))
    per = {}
    for t in r3["trades"]:
        per[IST_DATE(t.entry_ts)] = per.get(IST_DATE(t.entry_ts), 0) + 1
    check("max_trades_per_day = 1 honoured", per and max(per.values()) == 1)
    r4 = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                          date_to=date(2025, 2, 28), config_override=dict(base, max_losses_per_day=1))
    ok = True
    by = {}
    for t in sorted(r4["trades"], key=lambda x: x.entry_ts):
        by.setdefault(IST_DATE(t.entry_ts), []).append(t)
    for d, ts in by.items():
        losers = [i for i, t in enumerate(ts) if t.net_pnl < 0]
        if losers and losers[0] != len(ts) - 1:
            ok = False
    check("max_losses_per_day = 1: nothing is entered after the day's first loser", ok and by)
    # cutoff / eod knobs
    r5 = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                          date_to=date(2025, 2, 28), config_override=dict(base, entry_cutoff="12:00", eod_square_off="14:00"))
    check("entry cutoff 12:00 / EOD 14:00 honoured",
          r5["trades"] and all((t.entry_ts - ds_for(IST_DATE(t.entry_ts))) // 60 < 720 and
                               (t.exit_ts - ds_for(IST_DATE(t.exit_ts))) // 60 <= 840 for t in r5["trades"]))
    # trailing
    r6 = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                          date_to=date(2025, 2, 28),
                          config_override=dict(base, tp_pts=0, trail_on=True, trail_trigger_pts=8, trail_gap_pts=6))
    check("trailing SL produces TSL exits", any(t.exit_reason == "TSL" for t in r6["trades"]))
    # skip-expiry must not perturb the spot EMA on other days (R1)
    r7 = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                          date_to=date(2025, 2, 28), config_override=dict(base, fill_mode="close", skip_expiry_day=True))
    exp_days = {d for d in days if expected_expiry_for_day(d) == d}
    keep = [(t.tradingsymbol, t.entry_ts, t.exit_ts) for t in T if IST_DATE(t.entry_ts) not in exp_days]
    got = [(t.tradingsymbol, t.entry_ts, t.exit_ts) for t in r7["trades"]]
    check("skip-expiry = same trades minus expiry days (spot EMA keeps advancing)", got == keep and exp_days,
          (len(got), len(keep)))
    # option bar_close mode never enters mid-bar (close fill, opt_tf 5)
    r8 = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                          date_to=date(2025, 2, 28), config_override=dict(base, fill_mode="close", opt_check="bar_close"))
    check("bar_close mode: entries only on 5m bar closes",
          r8["trades"] and all(((t.entry_ts - ds_for(IST_DATE(t.entry_ts))) // 60 - O + 1) % 5 == 0 for t in r8["trades"]))
    # lots / compounding hooks
    r9 = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                          date_to=date(2025, 2, 28), config_override=dict(base, fill_mode="close", lots=3))
    check("lots scale qty (3 × 65)", r9["trades"] and all(t.qty == 195 for t in r9["trades"]))
    r10 = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                           date_to=date(2025, 2, 28), config_override=dict(base, fill_mode="close", dte_lot_mult="0:0"))
    check("DTE × lots 0:0 skips expiry days", r10["summary"]["diag_emc"].get("dte_skipped_days", 0) >= 1
          and not any(IST_DATE(t.entry_ts) in exp_days for t in r10["trades"]))

    print("── FIX1: every entry is armed by a TRUE spot crossover (independent recompute) ──")
    from app.backtest.emc.emc_v1_engine import ema_series as _es
    from app.backtest.emc.backtest_emc_runner import _day_start_epoch as _dse
    allspot = sorted({IST_DATE(r["ts"]) for r in con.execute(
        "SELECT ts FROM backtest_candles_1m WHERE underlying='NIFTY' AND instrument_type='SPOT'")})
    def xmap(from_day, warm=5):
        prior = [d for d in allspot if d < from_day][-warm:]
        seq = []
        for d in prior + [d for d in allspot if d >= from_day]:
            ds_ = _dse(d)
            rows_ = [NS(ts=r["ts"], open=r["open"], high=r["high"], low=r["low"], close=r["close"]) for r in con.execute(
                "SELECT ts, open, high, low, close FROM backtest_candles_1m WHERE underlying='NIFTY' "
                "AND instrument_type='SPOT' AND ts>=? AND ts<? ORDER BY ts", (ds_, ds_ + 86400))]
            for i_, b in enumerate(resample_session(rows_, day_start_epoch=ds_, tf_minutes=5)):
                seq.append((d, b.end_min, b.close, i_ == 0))
        f_, s_ = _es([x[2] for x in seq], 9), _es([x[2] for x in seq], 21)
        out_ = {}
        for i_ in range(1, len(seq)):
            if None in (f_[i_ - 1], s_[i_ - 1], f_[i_], s_[i_]):
                continue
            if f_[i_ - 1] <= s_[i_ - 1] and f_[i_] > s_[i_]:
                out_[(seq[i_][0], seq[i_][1])] = ("CE", seq[i_][3])
            elif f_[i_ - 1] >= s_[i_ - 1] and f_[i_] < s_[i_]:
                out_[(seq[i_][0], seq[i_][1])] = ("PE", seq[i_][3])
        return out_
    XM = xmap(date(2025, 1, 15))
    def arm_of(t):
        hh_, mm_ = t.condition.split("·arm")[1][:5].split(":")
        return int(hh_) * 60 + int(mm_)
    bad = [(t.tradingsymbol, t.condition) for t in T
           if XM.get((IST_DATE(t.entry_ts), arm_of(t)), (None,))[0] != t.instrument_type
           or arm_of(t) > (t.entry_ts - ds_for(IST_DATE(t.entry_ts))) // 60]
    check(f"every trade's arm minute is a genuine EMA9/21 crossover of its side, at/before entry ({len(T)} trades)",
          not bad and T, bad[:3])
    # no other cross of either side between the arm and the entry (else the setup would have been replaced)
    bad2 = []
    for t in T:
        d_, a_, e_ = IST_DATE(t.entry_ts), arm_of(t), (t.entry_ts - ds_for(IST_DATE(t.entry_ts))) // 60
        if any(k[0] == d_ and a_ < k[1] < e_ for k in XM):
            bad2.append(t.condition)
    check("no spot cross between a trade's arming cross and its entry", not bad2, bad2[:3])
    gap_trades = [t for t in T if XM.get((IST_DATE(t.entry_ts), arm_of(t)), (None, False))[1]]
    rg = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                          date_to=date(2025, 2, 28), config_override=dict(base, fill_mode="close", first_candle_cross=False))
    dgg = rg["summary"]["diag_emc"]
    check(f"FIX1: gap crosses exist on the corpus and are counted ({dg.get('gap_crosses')}; {len(gap_trades)} trades armed by one)",
          dg.get("gap_crosses", 0) > 0 and gap_trades)
    check("FIX1: first_candle_cross=False ignores every gap cross and arms nothing from them",
          dgg.get("gap_crosses_ignored") == dgg.get("gap_crosses") > 0
          and not [t for t in rg["trades"] if arm_of(t) == O + 4])
    check("FIX1: trades not armed by a gap cross are unaffected on days without one",
          [x.condition for x in rg["trades"] if all(not (k[0] == IST_DATE(x.entry_ts) and v[1]) for k, v in XM.items())]
          == [x.condition for x in T if all(not (k[0] == IST_DATE(x.entry_ts) and v[1]) for k, v in XM.items())])
    check("FIX1: default still counts gap crosses (existing runs reproduce)", DEFAULTS["first_candle_cross"] is True)

    print("── BLACKOUT: runner ──")
    rk = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                          date_to=date(2025, 2, 28), config_override=dict(base, fill_mode="close",
                                                                           arm_skip_from="09:30", arm_skip_to="11:00"))
    dk = rk["summary"]["diag_emc"]
    check("blackout: no trade armed in [09:30, 11:00)", rk["trades"] and not [t for t in rk["trades"] if 570 <= arm_of(t) < 660])
    check(f"blackout: crosses inside the window counted ({dk.get('sig_dropped_blackout', 0)})", dk.get("sig_dropped_blackout", 0) > 0)
    keep_days = {IST_DATE(t.entry_ts) for t in T if 570 <= arm_of(t) < 660}
    check("blackout: days with no arm inside the window trade identically",
          [t.condition for t in rk["trades"] if IST_DATE(t.entry_ts) not in keep_days]
          == [t.condition for t in T if IST_DATE(t.entry_ts) not in keep_days])
    rb0 = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                           date_to=date(2025, 2, 28), config_override=dict(base, fill_mode="close", arm_skip_from="", arm_skip_to=""))
    check("blackout blank = off (identical to no key)", [t.condition for t in rb0["trades"]] == [t.condition for t in T])

    print("── EDITION E (EMC_E_SEAL_20261212): runner ──")
    import app.backtest.emc.backtest_emc_runner as _RE0
    EB = dict(base, fill_mode="close", arm_skip_from="09:30", arm_skip_to="11:00")
    EK = dict(arm_hyst_pct=0.0075, rearm_after_tp=True, blackout_no_entry=True, expiry_sl_pts=18,
              expiry_entry_cutoff="13:15")
    _rr = lambda c: run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY",   # noqa: E731
                                     date_from=date(2025, 1, 15), date_to=date(2025, 2, 28), config_override=c)
    rE0 = _rr(EB)
    rEoff = _rr(dict(EB, arm_hyst_pct=0, rearm_after_tp=False, blackout_no_entry=False, expiry_sl_pts=0,
                     expiry_entry_cutoff=""))
    check("TC-EMC-0040 Edition E keys all off = byte-identical to a config without them (the 2026-10-11 seal path)",
          [(t.condition, t.exit_ts, t.net_pnl) for t in rEoff["trades"]]
          == [(t.condition, t.exit_ts, t.net_pnl) for t in rE0["trades"]] and rE0["trades"])
    rE = _rr(dict(EB, **EK))
    dE = rE["summary"]["diag_emc"]
    exp_set = {d for d in {IST_DATE(t.entry_ts) for t in rE["trades"]} if expected_expiry_for_day(d) == d}
    ex_tr = [t for t in rE["trades"] if IST_DATE(t.entry_ts) in exp_set]
    _sl0 = _RE0.DEFAULTS["sl_pts"]
    check(f"TC-EMC-0041 Edition E on the corpus: expiry days use SL 18 and no entries from 13:15, other days the "
          f"normal SL ({dE.get('expiry_rule_days')} expiry days, {len(ex_tr)} expiry-day trades)",
          rE["trades"] and dE.get("expiry_rule_days", 0) >= 1 and ex_tr
          and all(abs((t.entry_price - t.sl) - 18) < 0.011 for t in ex_tr)
          and all((t.entry_ts - ds_for(IST_DATE(t.entry_ts))) // 60 <= 13 * 60 + 15 for t in ex_tr)
          and all(abs((t.entry_price - t.sl) - _sl0) < 0.011 for t in rE["trades"] if t not in ex_tr),
          (dE.get("expiry_rule_days"), [(t.entry_price, t.sl) for t in ex_tr][:3]))
    check("TC-EMC-0042 Edition E arms on the delayed cross and changes the trade list (arm crosses counted)",
          (dE.get("arm_crosses_up", 0) + dE.get("arm_crosses_dn", 0)) > 0
          and [t.condition for t in rE["trades"]] != [t.condition for t in rE0["trades"]],
          {k: dE.get(k) for k in ("arm_crosses_up", "arm_crosses_dn", "setups_rearm_tp", "setups_dropped_blackout")})

    print("── CARRY OVERNIGHT (EMC_CARRY_20261012, backtest only) ──")
    CB = dict(base, fill_mode="close", sl_pts=0, tp_pts=0)     # no SL/TP → positions live to the cross / EOD
    T_off = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                             date_to=date(2025, 2, 28), config_override=dict(CB))["trades"]
    rc = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                          date_to=date(2025, 2, 28), config_override=dict(CB, carry_overnight=True))
    TC = sorted(rc["trades"], key=lambda t: t.entry_ts)
    dc = rc["summary"]["diag_emc"]
    carried = [t for t in TC if "·carry" in t.condition]
    check(f"carry: some positions are carried overnight ({len(carried)} trades, {dc.get('carry_nights', 0)} nights)",
          len(carried) >= 3 and dc.get("carry_nights", 0) >= len(carried) and dc.get("carried_trades") == len(carried)
          and all(IST_DATE(t.exit_ts) > IST_DATE(t.entry_ts) for t in carried if t.exit_reason != "RUN_END"))
    check("carry: tagged ·carryNn and counted in carried_pnl",
          all("·carry" in t.condition for t in carried) and abs(dc["carried_pnl"] - sum(t.net_pnl for t in carried)) < 1)
    check("carry: never held past the contract's expiry day, and never carried ON it",
          all(IST_DATE(t.exit_ts).isoformat() <= t.expiry for t in TC)
          and all(IST_DATE(t.entry_ts).isoformat() < t.expiry for t in carried))
    exp_eod = [t for t in TC if t.exit_reason == "EOD" and IST_DATE(t.exit_ts).isoformat() == t.expiry]
    check("carry: on expiry day the position exits at the square-off (EOD 15:15)",
          exp_eod and all((t.exit_ts - ds_for(IST_DATE(t.exit_ts))) // 60 == 915 for t in exp_eod))
    check("carry: non-expiry EOD exits disappear (they are carried instead)",
          all(IST_DATE(t.exit_ts).isoformat() == t.expiry for t in TC if t.exit_reason == "EOD"))
    check("carry: one position at a time across days", all(a.exit_ts <= b.entry_ts for a, b in zip(TC, TC[1:])))
    gap_ok, gap_n = True, 0
    gap_runs = [t for sl_, tp_ in ((15, 0), (20, 60), (0, 30)) for t in run_emc_backtest(
        db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15), date_to=date(2025, 3, 31),
        config_override=dict(CB, sl_pts=sl_, tp_pts=tp_, carry_overnight=True))["trades"] if "·carry" in t.condition]
    for t in gap_runs:
        if t.exit_reason in ("SL", "TP") and (t.exit_ts - ds_for(IST_DATE(t.exit_ts))) // 60 == 555:
            b = opt_bar(t.tradingsymbol, t.exit_ts)
            gap_n += 1
            lvl = t.sl if t.exit_reason == "SL" else t.tp
            through = (b["open"] <= lvl) if t.exit_reason == "SL" else (b["open"] >= lvl)
            if through and abs(t.exit_price - b["open"]) > 0.011:
                gap_ok = False
            if not through and abs(t.exit_price - lvl) > 0.011:
                gap_ok = False
    check(f"carry: next-morning SL/TP books the open when gapped through, else the level ({gap_n} cases)", gap_ok and gap_n >= 3)
    cut = ds_for(IST_DATE(carried[0].entry_ts)) + 915 * 60          # the first square-off that carries
    pre_on = [(t.condition, t.exit_ts, t.exit_price) for t in TC if t.exit_ts < cut]
    pre_off = [(t.condition, t.exit_ts, t.exit_price) for t in T_off if t.exit_ts < cut]
    check(f"carry: identical to intraday until the first carried night ({len(pre_on)} trades)", pre_on == pre_off)
    # qty of a carried trade is its ENTRY day's qty (DTE × lots scales other days)
    rq = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                          date_to=date(2025, 2, 28), config_override=dict(CB, carry_overnight=True, dte_lot_mult="1:3"))
    from app.backtest.engine.dte_lots import dte_for_day
    from app.backtest.repo.trading_calendar import trading_dates
    cal = trading_dates("NIFTY", db)
    q_ok, q_n = True, 0
    for t in rq["trades"]:
        dte = dte_for_day(cal, IST_DATE(t.entry_ts).isoformat(), expected_expiry_for_day(IST_DATE(t.entry_ts)).isoformat())
        want_q = 195 if dte == 1 else 65
        q_n += IST_DATE(t.exit_ts) > IST_DATE(t.entry_ts)
        if t.qty != want_q:
            q_ok = False
    check(f"carry: a carried trade keeps its entry day's qty (DTE × lots 1:3; {q_n} carried)", q_ok and q_n)
    # sessions skipped for entries still manage the carry
    rs = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                          date_to=date(2025, 2, 28), config_override=dict(CB, carry_overnight=True, skip_expiry_day=True))
    ds_ = rs["summary"]["diag_emc"]
    exp_days = {d for d in days if expected_expiry_for_day(d) == d}
    managed = [t for t in rs["trades"] if IST_DATE(t.exit_ts) in exp_days and IST_DATE(t.entry_ts) not in exp_days]
    check("carry + skip expiry day: no entry on expiry days, but a carried position is managed there",
          not any(IST_DATE(t.entry_ts) in exp_days for t in rs["trades"]) and managed
          and ds_.get("carry_managed_skip_days", 0) > 0, (len(managed), ds_.get("carry_managed_skip_days")))
    # open at the end of the run → RUN_END
    found = None
    for t in carried:
        d_end = IST_DATE(t.entry_ts)
        if d_end.weekday() < 4 and IST_DATE(t.exit_ts) > d_end:
            found = d_end; break
    if found:
        rr2 = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                               date_to=found, config_override=dict(CB, carry_overnight=True))
        last = sorted(rr2["trades"], key=lambda t: t.exit_ts)[-1]
        check("carry: a position open when the run ends is closed at its last mark (RUN_END)",
              last.exit_reason == "RUN_END" and rr2["summary"]["diag_emc"]["run_end_exits"] == 1)
    from app.engine.emc.emc_live_core import live_params
    check("carry is refused by the paper/live engine (backtest-only)",
          live_params(dict(DEFAULTS, carry_overnight=True))[2] is not None and live_params(dict(DEFAULTS))[2] is None)

    print("── SELL + wing (EMC_SELL_20261012, backtest only) ──")
    SB = dict(base, fill_mode="close", leg_action="SELL")
    r_s = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                           date_to=date(2025, 2, 28), config_override=dict(SB))
    TS = r_s["trades"]
    check(f"SELL: trades are SELL rows ({len(TS)})", len(TS) >= 10 and all(t.direction == "SELL" for t in TS))
    ok_side = all(XM.get((IST_DATE(t.entry_ts), arm_of(t)), ("?",))[0] == ("CE" if t.instrument_type == "PE" else "PE")
                  for t in TS)
    check("SELL: every short is the OPPOSITE type of its arming cross (up → PE, down → CE)", ok_side)
    from app.backtest.charges.charges_model import charges_for_short_trade, charges_for_long_trade
    ok_pnl = all(abs(t.pnl - (t.entry_price - t.exit_price) * t.qty) < 0.6 and
                 abs(t.charges - charges_for_short_trade(entry_price=t.entry_price, exit_price=t.exit_price,
                                                         qty=t.qty).total_charges) < 0.6 for t in TS)
    check("SELL naked: gross = (entry − exit) × qty, short-side charges (STT on the sale)", ok_pnl)
    check("SELL: SL above / TP below every entry", all(t.sl > t.entry_price and t.tp < t.entry_price for t in TS))
    ok_lv = all((t.exit_reason != "SL" or t.exit_price >= t.sl - 0.011) and (t.exit_reason != "TP" or t.exit_price <= t.tp + 0.011)
                for t in TS)
    check("SELL: stop fills at/above its level, target at/below", ok_lv)
    r_h = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                           date_to=date(2025, 2, 28), config_override=dict(SB, hedge_enabled=True, hedge_max_premium=20,
                                                                            hedge_synth_enabled=False))
    TH, dh = r_h["trades"], r_h["summary"]["diag_emc"]
    check(f"wing: every hedged short carries a wing ({len(TH)} trades, {dh['hedge_real']} real)",
          TH and all(t.wing_symbol and 0 < t.wing_entry <= 20 for t in TH) and dh["hedge_real"] == len(TH))
    ok_w = ok_dear = True
    for t in TH:
        if t.wing_symbol[-2:] != t.instrument_type:
            ok_w = False
        r_ = con.execute("SELECT expiry FROM backtest_candles_1m WHERE tradingsymbol=? LIMIT 1", (t.wing_symbol,)).fetchone()
        if r_ is None or r_["expiry"] != t.expiry:
            ok_w = False
        px_at = con.execute("SELECT close FROM backtest_candles_1m WHERE tradingsymbol=? AND ts<=? AND ts>=? ORDER BY ts DESC LIMIT 1",
                            (t.wing_symbol, t.entry_ts, ds_for(IST_DATE(t.entry_ts)))).fetchone()
        if px_at is None or abs(px_at["close"] - t.wing_entry) > 0.011:
            ok_w = False
        for (sym2,) in con.execute("SELECT DISTINCT tradingsymbol FROM backtest_candles_1m WHERE expiry=? AND instrument_type=? "
                                   "AND ts>=? AND ts<?", (t.expiry, t.instrument_type, ds_for(IST_DATE(t.entry_ts)),
                                                          ds_for(IST_DATE(t.entry_ts)) + 86400)):
            if sym2 in (t.tradingsymbol, t.wing_symbol):
                continue
            q2 = con.execute("SELECT close FROM backtest_candles_1m WHERE tradingsymbol=? AND ts<=? AND ts>=? ORDER BY ts DESC LIMIT 1",
                             (sym2, t.entry_ts, ds_for(IST_DATE(t.entry_ts)))).fetchone()
            if q2 is not None and t.wing_entry < q2["close"] <= 20:
                ok_dear = False
    check("wing: same type & expiry as the short, priced at its last print at/before the fill", ok_w)
    check("wing: the DEAREST real contract at or under the cap (VET's rule)", ok_dear)
    ok_pair = all(abs(t.pnl - ((t.entry_price - t.exit_price) + (t.wing_exit - t.wing_entry)) * t.qty) < 0.6 for t in TH)
    check("wing: the row's P&L is the PAIR (short + wing), one row per position", ok_pair)
    check("wing: diag hedge_cost_total = Σ wing net", abs(dh["hedge_cost_total"] - sum(
        (t.wing_exit - t.wing_entry) * t.qty - charges_for_long_trade(entry_price=t.wing_entry, exit_price=t.wing_exit,
                                                                      qty=t.qty).total_charges for t in TH)) < 1)
    r_n = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                           date_to=date(2025, 2, 28), config_override=dict(SB, hedge_enabled=True, hedge_max_premium=0.6,
                                                                            hedge_synth_enabled=False))
    dn = r_n["summary"]["diag_emc"]
    check(f"no wing → no trade (fail-closed; {dn['no_hedge_entries']} entries refused)",
          dn["no_hedge_entries"] > 0 and all(t.wing_symbol for t in r_n["trades"]) and len(r_n["trades"]) < len(TS))
    r_y = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                           date_to=date(2025, 2, 28), config_override=dict(SB, hedge_enabled=True, hedge_max_premium=2))
    dy = r_y["summary"]["diag_emc"]
    check(f"wing: model-priced fallback when nothing real fits the cap ({dy['hedge_synth']} synthetic), rows flagged synthetic",
          dy["hedge_synth"] > 0 and sum(1 for t in r_y["trades"] if t.synthetic) == dy["hedge_synth_exits"] > 0)
    r_c = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                           date_to=date(2025, 2, 28), config_override=dict(SB, sl_pts=0, tp_pts=0, carry_overnight=True,
                                                                            hedge_enabled=True, hedge_max_premium=20,
                                                                            hedge_synth_enabled=False))
    cs = [t for t in r_c["trades"] if "·carry" in t.condition]
    check(f"SELL + carry: shorts carry with their wing ({len(cs)} carried)",
          cs and all(t.wing_symbol and t.direction == "SELL" for t in cs)
          and all(abs(t.pnl - ((t.entry_price - t.exit_price) + (t.wing_exit - t.wing_entry)) * t.qty) < 0.6 for t in cs))
    for nm, over in (("SELL TP reaching the band bottom", dict(SB, tp_pts=60)),
                     ("hedge on a BUY", dict(base, hedge_enabled=True)),
                     ("hedge cap reaching the sold band", dict(SB, hedge_enabled=True, hedge_max_premium=60))):
        r_ = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 2, 3),
                              date_to=date(2025, 2, 4), config_override=over)
        check(f"abort: {nm}", r_.get("aborted") and not r_["trades"], r_.get("reason"))
    from app.engine.emc.emc_live_core import live_params as _lp
    check("SELL / hedge refused by the paper/live engine (backtest-only)",
          _lp(dict(DEFAULTS, leg_action="SELL"))[2] is not None and _lp(dict(DEFAULTS, hedge_enabled=True))[2] is not None)

    print("── runner: config guards (abort, never run) ──")
    for name, over in (("fast >= slow", {"ema_fast": 21, "ema_slow": 9}),
                       ("band inverted", {"sel_prem_min": 200, "sel_prem_max": 150}),
                       ("cutoff after eod", {"entry_cutoff": "15:20", "eod_square_off": "15:15"}),
                       ("eod after 15:29", {"eod_square_off": "15:40"}),
                       ("bad time text", {"entry_cutoff": "2pm"}),
                       ("sl looks like a %", {"sl_pts": 250}),
                       ("trail without gap", {"trail_on": True, "trail_gap_pts": 0}),
                       ("tf 90", {"spot_tf": 90}),
                       ("blackout from only", {"arm_skip_from": "09:30"}),
                       ("blackout inverted", {"arm_skip_from": "10:00", "arm_skip_to": "09:30"}),
                       ("blackout bad text", {"arm_skip_from": "9.30", "arm_skip_to": "10:00"})):
        r = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 2, 3),
                             date_to=date(2025, 2, 4), config_override=over)
        check(f"abort: {name}", r.get("aborted") and not r["trades"], r.get("reason"))
    r = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 2, 3),
                         date_to=date(2025, 2, 28), config_override=base, cancel_cb=lambda: True)
    check("cancel_cb stops before trading", not r["trades"])
    cfg = _merge_cfg({"trail_on": "false", "direction": "x", "opt_check": "BAR_CLOSE"})
    check("merge: string booleans / unknown enums normalised", cfg["trail_on"] is False and cfg["direction"] == "BOTH"
          and cfg["opt_check"] == "bar_close")
    check("defaults are the spec (5m, EMA 9/21, ₹150–200 highest, cutoff 14:30, EOD 15:15)",
          DEFAULTS["spot_tf"] == 5 and DEFAULTS["opt_tf"] == 5 and DEFAULTS["ema_fast"] == 9 and DEFAULTS["ema_slow"] == 21
          and DEFAULTS["sel_prem_min"] == 150 and DEFAULTS["sel_prem_max"] == 200 and DEFAULTS["sel_pick"] == "highest"
          and DEFAULTS["entry_cutoff"] == "14:30" and DEFAULTS["eod_square_off"] == "15:15")
    print("── replay: persisted run → Trade Replay (EMC overlay) ──")
    from pathlib import Path
    import app.backtest.repo.backtest_repo as BR
    import app.backtest.replay.replay_core as RC
    import app.backtest.replay.overlays as OV
    BR._db_path = lambda: Path(db)
    RC.runs_db_path = lambda: db
    check("EMC_V1 registered in the replay overlay registry", "EMC_V1" in OV.REGISTRY)
    rr = run_emc_backtest(db_path=db, strategy_id="EMC_V1", underlying="NIFTY", date_from=date(2025, 1, 15),
                          date_to=date(2025, 2, 28), config_override=dict(base, fill_mode="close"))
    rr["meta"] = {"strategy_id": "EMC_V1", "underlying": "NIFTY", "date_from": "2025-01-15", "date_to": "2025-02-28"}
    rid = BR.persist_run(rr)
    rows = [dict(r) for r in con.execute("SELECT * FROM backtest_trades WHERE run_id=? ORDER BY entry_ts, id", (rid,))]
    check("persist_run stores every EMC trade with its condition", len(rows) == len(rr["trades"]) and
          all(r.get("condition", "").startswith("EMC·") for r in rows))
    ok_tier = ok_x = ok_opt = ok_arm = ok_win = ok_frame = True
    n = 0
    for r in rows[:12]:
        out = RC.build_replay(rid, int(r["id"]))
        if not out.get("ok", True) or "spot" not in out:
            ok_tier = False
            continue
        n += 1
        par = (out.get("parity") or {}).get("tier") or (out.get("meta") or {}).get("parity", {}).get("tier")
        sp = {o.get("id"): o for o in out["spot"]["overlays"]}
        if not (sp.get("ema_fast", {}).get("points") and sp.get("ema_slow", {}).get("points")):
            ok_tier = False
        # the arming cross: selection minute = entry − wait (close fill); its spot bar starts 4 min earlier
        cond = r["condition"]
        hh, mm = cond.split("·arm")[1][:5].split(":")
        d_ = IST_DATE(int(r["entry_ts"]))
        bar_ts = ds_for(d_) + (int(hh) * 60 + int(mm) - 4) * 60
        dots = [p for p in sp.get("crosses", {}).get("points", []) if p[0] == bar_ts]
        if not dots or (("▲" in dots[0][2]) != (r["instrument_type"] == "CE")):
            ok_x = False
        armed = sp.get("armed", {}).get("points", [])
        if not armed or armed[0][0] != bar_ts or f"ARMED {r['instrument_type']}" not in armed[0][2]:
            ok_arm = False
        if len(out["window"]["days"]) != 2 or out["window"]["days"][1] != d_.isoformat():
            ok_win = False
        if out["window"].get("frame_from_ts") != bar_ts:
            ok_frame = False
        po = out["premium"]["overlays"].get(r["tradingsymbol"], [])
        if not any(o.get("id") == "opt_ema_slow" and o.get("points") for o in po):
            ok_opt = False
    check(f"replay builds with spot EMA lines ({n} trades)", ok_tier and n)
    check("every replayed entry's arming spot cross is drawn at its bar, same direction", ok_x)
    check("the traded option's own EMA pair is drawn on the premium pane", ok_opt)
    check("FIX1: the ARMED marker sits on the arming spot candle", ok_arm)
    check("FIX1: the previous session is drawn before the entry day", ok_win)
    check("FIX1: 'Trade' framing starts at the arming candle", ok_frame)
    con.close()

# ── EMC_WARM_WEEKLY_20261030 ── option warm-up = sessions where the contract
# was the expected weekly (live's rule), whatever else the corpus holds
print("── EMC_WARM_WEEKLY_20261030")
from types import SimpleNamespace as _NS                    # noqa: E402
from datetime import datetime as _dt, timezone as _tz, timedelta as _td   # noqa: E402
import app.backtest.emc.backtest_emc_runner as _R           # noqa: E402
_IST = _tz(_td(hours=5, minutes=30))


def _ds(y, m, d):
    return int(_dt(y, m, d, tzinfo=_IST).timestamp())


class _Src:
    def __init__(self, days):
        self.rows = [_NS(ts=_ds(*d) + (555 + i) * 60, open=100.0 + i, high=101.0 + i, low=99.0 + i, close=100.5 + i,
                         volume=0, oi=0) for d in days for i in range(375)]

    def warmup_candles_before(self, sym, before, limit):
        r = [c for c in self.rows if c.ts < before]
        return r[-limit:]


_src = _Src([(2026, 10, 27), (2026, 10, 28), (2026, 10, 29)])   # 27 Oct: the 3 Nov contract was NEXT week
_today = _ds(2026, 10, 30)
_w_all = _R.option_warm_bars(_src, "NIFTY26N0322850CE", _today, 3, 5)
_w_wk = _R.option_warm_bars(_src, "NIFTY26N0322850CE", _today, 3, 5, expiry="2026-11-03")
check("without the expiry: 3 sessions (27, 28, 29 Oct) — the old behaviour", len({b.ts // 86400 for b in _w_all}) == 3)
check("with the expiry: only 28 + 29 Oct, where it was the expected weekly — what live loads (2 sessions)",
      len(_w_wk) == 2 * 75 and min(b.ts for b in _w_wk) >= _ds(2026, 10, 28))
_src2 = _Src([(2025, 2, 21), (2025, 2, 24), (2025, 2, 25)])   # front-week only (Dhan corpus shape)
_a = _R.option_warm_bars(_src2, "NIFTY2522723200CE", _ds(2025, 2, 26), 3, 5)
_b = _R.option_warm_bars(_src2, "NIFTY2522723200CE", _ds(2025, 2, 26), 3, 5, expiry="2025-02-27")
check("front-week-only data (the Dhan corpus): identical with or without the filter",
      [(x.ts, x.close) for x in _a] == [(x.ts, x.close) for x in _b] and len(_a) == 3 * 75)

# ── EMC_E_SEAL_20261212 ── Edition E (E10–E13): engine units ──────────────────
print("── EDITION E: engine units ──")
from emc_v1_engine import ArmHysteresis                    # noqa: E402

_h = ArmHysteresis(0.01)                                   # threshold = 0.01 % of slow = 2.0 at 20000
_seq = [_h.step(f, 20000.0) for f in (19990.0, 20001.0, 20003.0, 19999.0, 19997.0, 20001.0)]
check("TC-EMC-0031 arming delay: arms only once EMA fast is pct % past EMA slow, both ways; never on the first bar",
      _seq == [0, 0, 1, 0, -1, 0] and ArmHysteresis(0.01).step(None, 1.0) == 0, _seq)

_rnd = random.Random(7)
_px, _bars = 23000.0, []
for _i in range(600):
    _px += _rnd.uniform(-8, 8)
    _bars.append(EmcBar(_i * 300, _px, _px + 2, _px - 2, _px, 560 + _i * 5))
_plain = spot_crosses(_bars, EmaPair(7, 20))
_ao, _ao2 = {}, {}
_plain2 = spot_crosses(_bars, EmaPair(7, 20), arm=ArmHysteresis(1e-9), arm_out=_ao)
spot_crosses(_bars, EmaPair(7, 20), arm=ArmHysteresis(0.0075), arm_out=_ao2)
check("TC-EMC-0032 spot_crosses with an arming delay: plain crosses unchanged; a ~0 delay arms exactly on the plain "
      "crosses; 0.0075 % arms no earlier than the plain cross and never twice the same way",
      _plain == _plain2 and _ao == _plain and len(_ao2) <= len(_plain)
      and all(any(m0 <= m and _plain[m0] == v for m0 in _plain) for m, v in _ao2.items())
      and all(a != b for a, b in zip(list(_ao2.values()), list(_ao2.values())[1:])), (len(_plain), len(_ao2)))


def runE(p, cross_at, arm_at, chain, tracks):
    bars = {s_: flat_bars(v[2]) for s_, v in chain.items()}

    def quotes_at(k, side):
        return [{"sym": s_, "strike": v[1], "price": bars[s_][k].close} for s_, v in chain.items()
                if v[0] == side and k in bars[s_]]

    dg = {}
    tr = simulate_day(p=p, cross_at=cross_at, arm_at=arm_at, quotes_at=quotes_at, bars_of=lambda s_: bars.get(s_, {}),
                      track_of=lambda c: tracks[c["sym"]], net_of=lambda a, b: (b - a) * 65 - 40,
                      spot_at=lambda k: 23000.0, diag=dg)
    return tr, dg


_ch = {"CE2": ("CE", 23050, const(180)), "PE2": ("PE", 23000, const(170))}
_tk = lambda: {"CE2": FakeTrack("CE", 0), "PE2": FakeTrack("PE", 0)}   # noqa: E731
tr, dg = runE(P(tp_pts=0, sl_pts=0), {M(10, 4): 1, M(11, 9): -1}, {M(10, 9): 1, M(11, 14): -1}, _ch, _tk())
check("TC-EMC-0033 with arming crosses: the plain up cross (10:04) arms nothing, the arming cross (10:09) does; the "
      "plain down cross (11:09) exits the CE; the PE is bought on the down arming cross (11:14)",
      len(tr) == 2 and tr[0].entry_min == M(10, 9) and tr[0].reason == "XOVER" and tr[0].exit_min == M(11, 9)
      and tr[1].side == "PE" and tr[1].entry_min == M(11, 14), tr)
_a, _ = run(P(tp_pts=0, sl_pts=0), {M(10, 4): 1, M(11, 9): -1}, _ch, _tk())
_b, _ = runE(P(tp_pts=0, sl_pts=0), {M(10, 4): 1, M(11, 9): -1}, {M(10, 4): 1, M(11, 9): -1}, _ch, _tk())
_c, _ = runE(P(tp_pts=0, sl_pts=0), {M(10, 4): 1, M(11, 9): -1}, None, _ch, _tk())
check("TC-EMC-0034 arming crosses equal to the plain crosses (or none given) = the sealed behaviour, trade for trade",
      [(t.sym, t.entry_min, t.exit_min, t.reason) for t in _a] == [(t.sym, t.entry_min, t.exit_min, t.reason) for t in _b]
      == [(t.sym, t.entry_min, t.exit_min, t.reason) for t in _c] and len(_a) == 2)

_ce = const(180)
_ce[M(11, 0)] = 221                                        # TP 220 on the 11:00 bar; CE2 then out of band
_ch2 = {"CE2": ("CE", 23050, _ce), "CE3": ("CE", 23100, const(160))}
_tk2 = lambda: {"CE2": FakeTrack("CE", 0), "CE3": FakeTrack("CE", 0)}   # noqa: E731
tr, dg = run(P(rearm_tp=True), {M(10, 4): 1}, _ch2, _tk2())
tr0, _ = run(P(), {M(10, 4): 1}, _ch2, _tk2())
check("TC-EMC-0035 re-arm after a target: the same side is armed again in the TP minute with a fresh band pick "
      "(off = wait for the next cross)",
      len(tr) == 2 and tr[0].reason == "TP" and tr[1].sym == "CE3" and tr[1].entry_min == M(11, 0)
      and dg.get("setups_rearm_tp") == 1 and len(tr0) == 1, (tr, dg))
_ce = const(180)
_ce[M(10, 0)] = 221
_ch3 = {"CE2": ("CE", 23050, _ce), "CE3": ("CE", 23100, const(160)), "PE2": ("PE", 23000, const(170))}
_tk3 = lambda: {"CE2": FakeTrack("CE", 0), "CE3": FakeTrack("CE", 0), "PE2": FakeTrack("PE", 10 ** 9)}   # noqa: E731
tr, dg = run(P(rearm_tp=True, skip_from=M(9, 30), skip_to=M(11, 0)), {M(9, 19): 1}, _ch3, _tk3())
tr2, dg2 = run(P(rearm_tp=True, skip_from=M(9, 30), skip_to=M(11, 0)), {M(9, 19): 1, M(10, 30): -1}, _ch3, _tk3())
check("TC-EMC-0036 a TP inside the blackout re-arms at its end (11:00); an arming cross before then cancels the re-arm",
      len(tr) == 2 and tr[0].exit_min == M(10, 0) and tr[1].entry_min == M(11, 0) and tr[1].side == "CE"
      and len(tr2) == 1 and not dg2.get("setups_rearm_tp"), (tr, tr2))

_tk4 = lambda: {"CE2": FakeTrack("CE", M(9, 45))}           # noqa: E731
tr, dg = run(P(blackout_no_entry=True, skip_from=M(9, 30), skip_to=M(11, 0)), {M(9, 19): 1},
             {"CE2": ("CE", 23050, const(180))}, _tk4())
tr0, _ = run(P(skip_from=M(9, 30), skip_to=M(11, 0)), {M(9, 19): 1}, {"CE2": ("CE", 23050, const(180))}, _tk4())
check("TC-EMC-0037 no entries inside the blackout: a 09:19 setup aligning at 09:45 is dropped (off = it enters 09:45)",
      tr == [] and dg.get("setups_dropped_blackout") == 1 and len(tr0) == 1 and tr0[0].entry_min == M(9, 45), (tr, dg))

import app.backtest.emc.backtest_emc_runner as _RE           # noqa: E402
_p = P()
_pe = _RE.expiry_day_params(_p, {"expiry_sl_pts": 18, "expiry_entry_cutoff": "13:15"})
_td = lambda d: d.weekday() < 5 and d != date(2026, 3, 31)  # noqa: E731
check("TC-EMC-0038 expiry-day params: SL 18 and cutoff 13:15 on that day only; unset = the same params; the session "
      "before a holiday expiry counts as the expiry day (30 Mar 2026, expiry 31 Mar a holiday)",
      _pe.sl_pts == 18 and _pe.block_min == 13 * 60 + 15 and _pe.tp_pts == _p.tp_pts and _p.sl_pts == 20
      and _RE.expiry_day_params(_p, {}) is _p
      and _RE.is_expiry_session(date(2026, 3, 30), date(2026, 3, 31), _td)
      and not _RE.is_expiry_session(date(2026, 3, 27), date(2026, 3, 31), _td)
      and _RE.is_expiry_session(date(2026, 4, 7), date(2026, 4, 7), _td)
      and not _RE.is_expiry_session(date(2026, 4, 8), date(2026, 4, 7), _td))
_m = _RE._merge_cfg({})
_bad = [_RE.validate(_RE._merge_cfg(o)) for o in ({"arm_hyst_pct": 2}, {"expiry_sl_pts": 250},
                                                    {"expiry_entry_cutoff": "9.30"}, {"expiry_entry_cutoff": "15:20"})]
check("TC-EMC-0039 runner defaults keep every Edition E rule off; bad values abort (delay > 1 %, expiry SL above the "
      "band, cutoff not HH:MM or after the square-off); string flags parse",
      _m["arm_hyst_pct"] == 0 and not _m["rearm_after_tp"] and not _m["blackout_no_entry"]
      and _m["expiry_sl_pts"] == 0 and _m["expiry_entry_cutoff"] == "" and all(_bad)
      and _RE.validate(_RE._merge_cfg({"arm_hyst_pct": 0.0075, "expiry_sl_pts": 18, "expiry_entry_cutoff": "13:15",
                                       "arm_skip_from": "09:30", "arm_skip_to": "11:00"})) is None
      and _RE._merge_cfg({"rearm_after_tp": "true"})["rearm_after_tp"] is True, _bad)

if FAILS:
    print(f"\n{len(FAILS)} FAILURES: {FAILS}")
    sys.exit(1)
print(f"\nALL {NPASS[0]} EMC CHECKS PASSED")
