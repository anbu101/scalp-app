#!/usr/bin/env python3
# backend/app/backtest/fib/test_fib_engine.py — ── FIB_V1_20261224 ── TC-FIB-0001…0016, 0051…0054
#
# The rules of the opening-candle Fibonacci breakout on made-up days. The studied rules are checked against
# a second version written here as one plain minute loop; every other option against two laws that hold
# whatever the settings: a day turned upside down gives the same trades turned upside down, and nothing
# that happens later can change a trade that is already closed. Then hand-made examples and the refusals.
#
#   python3 backend/app/backtest/fib/test_fib_engine.py
import os
import random
import sys
import tempfile

os.environ["HOME"] = os.environ["USERPROFILE"] = tempfile.mkdtemp(prefix="fib_test_")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..")))
from app.backtest.fib import fib_v1_engine as E                       # noqa: E402
from app.backtest.fib.backtest_fib_runner import DEFAULTS, _CHOICES, merge_cfg, rule_cfgs, rules_of   # noqa: E402

FAILS = []


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {note}" if note and not ok else ""))
    if not ok:
        FAILS.append(tc)


def rules(**o):
    c, why = merge_cfg(o)
    assert not why, why
    return rules_of(c)


def a_day(rnd, vol=6.0):
    x, p = ([], [], [], []), 24000.0
    drift = 0.0
    for m in range(375):
        if m % 40 == 0:
            drift = rnd.gauss(0, 1.6)
        o, c = p, round((p + drift + rnd.gauss(0, vol)) * 20) / 20
        for i, v in enumerate((o, max(o, c) + abs(rnd.gauss(0, vol / 3)), min(o, c) - abs(rnd.gauss(0, vol / 3)), c)):
            x[i].append(v)
        p = c
    return x


def flat(px=24000.0):
    return ([px] * 375, [px] * 375, [px] * 375, [px] * 375)


def walk(x, cfg):
    return [(s.minute, s.side, s.kind, round(p.px, 2), round(p.stop, 2), None if p.target is None else round(p.target, 2),
             e.reason, e.minute, round(e.spot, 2)) for s, p, _, e in E.walk_day(x, cfg)]


def plain(x, B, tf, ent, stop, meas, tgt, both, reject):
    """The studied rules as one minute loop; shares nothing with the engine."""
    X = list(zip(*x))
    cd = lambda n, k: (X[k * n][0], max(q[1] for q in X[k * n:k * n + n]), min(q[2] for q in X[k * n:k * n + n]), X[k * n + n - 1][3])   # noqa: E731
    f, out = cd(B, 0), []
    if f[3] == f[0]:
        return out
    red, k = f[3] < f[0], 1
    while (k + 1) * B <= 375 and not (cd(B, k)[3] > cd(B, k)[0] if red else cd(B, k)[3] < cd(B, k)[0]):
        k += 1
    end = (k + 1) * B
    if end > 375:
        return out
    hi, lo = max(q[1] for q in X[:end]), min(q[2] for q in X[:end])
    up, dn, pos, done = lo + ent * (hi - lo), hi - ent * (hi - lo), None, -1
    for m in range(end, 360):
        if pos is None and done < m < 345 and m % tf == 0 and m - tf >= end:
            b, a, sg = cd(tf, m // tf - 1), cd(tf, m // tf - 2), None
            whole = m - 2 * tf >= end
            if a[3] <= up < b[3]:
                sg = (1, "cross")
            elif a[3] >= dn > b[3]:
                sg = (-1, "cross")
            elif reject and whole and a[0] < dn and a[3] < dn <= a[1] and b[3] < dn and b[3] < b[0]:
                sg = (-1, "reject")
            elif reject and whole and a[0] > up and a[3] > up >= a[2] and b[3] > up and b[3] > b[0]:
                sg = (1, "reject")
            if sg and (both or (sg[0] > 0) == red):
                px, s = b[3], sg[0]
                price = lambda fr: lo + fr * (hi - lo) if s > 0 else hi - fr * (hi - lo)   # noqa: E731
                st = px * (1 - s * .002) if stop is None else price(stop)
                pos = (m, *sg, px, st, px + tgt * (px - (st if meas is None else price(meas))))
        if pos:
            s, (_, h, l, _c) = pos[1], X[m]
            if (l <= pos[4]) if s > 0 else (h >= pos[4]):
                out.append((*pos, "SL", m, pos[4]))
            elif (h >= pos[5]) if s > 0 else (l <= pos[5]):
                out.append((*pos, "TP", m, pos[5]))
            else:
                continue
            done, pos = m, None
    if pos:
        out.append((*pos, "EOD", 360, X[359][3]))
    return [tuple(round(v, 2) if isinstance(v, float) else v for v in t) for t in out]


rnd = random.Random(24)
DAYS = [a_day(rnd) for _ in range(60)]

print("── the studied rules against a plain loop ──")
n = diff = 0
for B, tf in ((15, 15), (15, 5), (15, 1), (5, 5), (5, 3), (10, 15)):
    for ent, stop, meas, both, rej in ((.618, .382, None, False, False), (.618, .382, None, True, True), (.618, None, None, True, True),
                                       (.618, .5, None, True, True), (.618, .5, .382, True, True), (.764, .236, None, True, True), (1.0, .764, None, True, True)):
        for tgt in (2.0, 3.0):
            c = rules(range_minutes=B, trigger_minutes=tf, entry_level=ent, target_mult=tgt, target_from=meas,
                      direction="BOTH" if both else "FIRST", entry_reject="close" if rej else "off",
                      **({"stop_mode": "pct"} if stop is None else {"stop_level": stop}))
            for x in DAYS[:30]:
                a, b = walk(x, c), plain(x, B, tf, ent, stop, meas, tgt, both, rej)
                n += len(b)
                diff += a != b
check("TC-FIB-0001", f"{n} trades of the seven studied rules are the same in both versions", diff == 0 and n > 3000, f"{diff} days differ, {n} trades")

print("── laws for every option ──")


def any_rules(r):
    while True:
        o = {k: r.choice(v) for k, v in _CHOICES.items()}
        o.update(range_minutes=r.choice((3, 5, 15, 30)), trigger_minutes=r.choice((1, 3, 5, 15)), entry_level=r.choice((.5, .618, .764, 1.0, 1.1)),
                 stop_level=r.choice((.236, .382, .5, 0.0)), stop_pct=r.choice((.1, .2)), stop_points=r.choice((15, 40)), entry_buffer_pts=r.choice((0, 3)),
                 target_mult=r.choice((1, 2, 3)), target_from=r.choice((None, .382)), target_level=1.618, target_points=50, target_pct=.3,
                 breakeven_r=r.choice((0, 1)), trail_start_r=r.choice((0, 1)), trail_gap_r=r.choice((.5, 1)), max_hold_min=r.choice((0, 45)),
                 max_trades_per_day=r.choice((0, 2)), max_losses_per_day=r.choice((0, 1)), cooldown_min=r.choice((0, 10)),
                 min_stop_pts=r.choice((0, 5)), max_stop_pts=r.choice((0, 90)))
        c, why = merge_cfg(o)
        if not why:
            return rules_of(c)


def upside_down(x):
    f = lambda v: [48000.0 - q for q in v]   # noqa: E731
    return (f(x[0]), f(x[2]), f(x[1]), f(x[3]))


bad = seen = 0
swap = {"UP": "DOWN", "DOWN": "UP"}
for i in range(1500):
    # a % of Nifty differs between a price and its mirror image: those modes are left to 0001 and 0005
    c = any_rules(rnd)
    if c["stop_mode"] in ("pct", "tighter", "wider") or c["target_mode"] == "pct":
        continue
    x = DAYS[i % 60]
    a = walk(x, c)
    b = walk(upside_down(x), {**c, "direction": swap.get(c["direction"], c["direction"])})
    f = lambda v: None if v is None else round(48000.0 - v, 2)   # noqa: E731
    b = [(m, -s, k, f(px), f(st), f(tp), w, q, f(sp)) for m, s, k, px, st, tp, w, q, sp in b]
    seen += len(a)
    same = len(a) == len(b) and all(p[:3] == q[:3] and p[6:8] == q[6:8] and all((u is None) == (v is None) and (u is None or abs(u - v) < .02)
                                    for u, v in zip(p[3:6] + p[8:], q[3:6] + q[8:])) for p, q in zip(a, b))
    bad += not same
check("TC-FIB-0002", f"a day turned upside down gives the mirrored trades ({seen} trades, random options)", bad == 0 and seen > 300, f"{bad} differ, {seen} trades")

bad = seen = 0
for i in range(500):
    c, x = any_rules(rnd), DAYS[i % 60]
    cut = rnd.randrange(60, 370)
    other = a_day(rnd, 20)
    y = tuple(x[k][:cut] + other[k][cut:] for k in range(4))
    # a signal on a candle that ends by `cut` and every exit before it use only what was known
    a = [t for t in walk(x, c) if t[7] < cut and t[6] != "EOD"]
    b = [t for t in walk(y, c) if t[7] < cut and t[6] != "EOD"]
    seen += len(a)
    bad += a != b
check("TC-FIB-0003", f"later prices never change a trade that is already closed ({seen} trades, random options)", bad == 0 and seen > 300, f"{bad} differ")

print("── made-up days ──")


def shaped(points, wick=0.0):
    """Straight lines through {minute: price}; every 1m bar opens at the last close."""
    ks = sorted(points)
    px = []
    for a, b in zip(ks, ks[1:]):
        px += [points[a] + (points[b] - points[a]) * (m - a) / (b - a) for m in range(a, b)]
    px += [points[ks[-1]]] * (376 - len(px))
    o, c = px[:375], px[1:376]
    return (o, [max(p) + wick for p in zip(o, c)], [min(p) - wick for p in zip(o, c)], c)


# red 24100 → 24000, green 24000 → 24040: range 24000–24100, levels 24061.8 and 24038.2
base = {0: 24100, 15: 24000, 30: 24040}
x = shaped({**base, 45: 24070, 60: 24080, 120: 24400})
t = walk(x, rules(target_mode="off"))
check("TC-FIB-0004", "red then green: the 15m close at 24,070 is past 0.618 (24,061.80) → up at minute 45, stop 24,038.20, held to 15:15",
      t == [(45, 1, "cross", 24070.0, 24038.2, None, "EOD", 360, 24400.0)], t)
t = walk(x, rules())[0]
check("TC-FIB-0005", "target 2x the 31.8-point stop = 24,133.60, hit on the way up", t[5] == 24133.6 and t[6] == "TP" and t[8] == 24133.6, t)
t = [walk(x, rules(**o))[0][4:6] for o in (dict(stop_mode="pct"), dict(stop_mode="points", stop_points=20), dict(stop_mode="tighter"), dict(stop_mode="wider"),
                                           dict(target_from=0.236), dict(target_mode="level", target_level=1.5), dict(target_mode="points", target_points=55), dict(target_mode="pct", target_pct=.5))]
check("TC-FIB-0006", "every stop and target choice gives the price worked out by hand",
      t == [(24021.86, 24166.28), (24050.0, 24110.0), (24038.2, 24133.6), (24021.86, 24166.28), (24038.2, 24162.8), (24038.2, 24150.0), (24038.2, 24125.0), (24038.2, 24190.35)], t)
up = shaped({**base, 45: 24070, 60: 24110, 75: 24060, 90: 24000, 120: 24000})
t = [walk(up, rules(target_mode="off", **o))[0][6:] for o in (dict(), dict(breakeven_r=1), dict(trail_start_r=1, trail_gap_r=.5), dict(max_hold_min=10), dict(stop_trigger="close"))]
check("TC-FIB-0007", "stop at the level; to the entry after 1x risk; trailing half a risk behind the best price; time limit; a stop that waits for the close",
      t[0] == ("SL", 80, 24038.2) and t[1] == ("TRAIL", 71, 24070.0) and t[2][0] == "TRAIL" and t[2][2] == round(24110 - 15.9, 2)
      and t[3] == ("TIME", 54, round(up[3][54], 2)) and t[4] == ("SL", 80, round(up[3][80], 2)), t)
rej = shaped({**base, 45: 24070, 60: 24120, 67: 24060, 75: 24090, 90: 24130, 200: 24130})
c = dict(target_mode="points", target_points=20, stop_level=.236)
t = [[(q[0], q[2]) for q in walk(rej, rules(**c, entry_reject=r))] for r in ("off", "close", "break")]
check("TC-FIB-0008", "candle 60–75 dips through the level and closes above it, the next one rises: a rejection entry at minute 90, only when it is on",
      t == [[(45, "cross")], [(45, "cross"), (90, "reject")], [(45, "cross"), (90, "reject")]], t)
t = [len(walk(rej, rules(trigger_minutes=5, **c, **o))) for o in (dict(entry_cross="state", entry_reject="off"), dict(entry_cross="state", entry_reject="off", max_trades_per_day=1),
                                                                 dict(entry_cross="state", entry_reject="off", max_wins_per_day=2), dict(entry_cross="state", entry_reject="off", entry_from="10:30", entry_until="10:35"))]
check("TC-FIB-0009", "any close past the level enters again after each exit; the day limits and the entry window hold", t[0] >= 3 and t[1] == 1 and t[2] == 2 and t[3] == 1, t)
t = [E.day_setup(x, 15, r) for r in ("opposite", "first")]
check("TC-FIB-0010", "the range ends with the first opposite candle, or with the first candle alone", (t[0].end, t[1].end, t[0].side0) == (30, 15, 1), t)
sg = E.signals(shaped({**base, 45: 24070, 100: 24500, 200: 24100, 300: 24480}), E.day_setup(x, 15), rules(range_mode="rolling", trigger_minutes=5, direction="UP"))
check("TC-FIB-0011", "levels that move with the day are read from the high and low before the trigger candle", sg[-1].minute > 250 and sg[-1].hi == 24500 and sg[0].hi == 24100,
      [(s.minute, s.hi, s.lo) for s in sg][-3:])
d = {}
r = [E.walk_day(x, rules(**o), diag=d) for o in (dict(min_range_pts=150), dict(max_range_pts=80), dict(setup_by="09:40"))]
check("TC-FIB-0012", "days outside the range limits or with a late range are not traded, and counted", r == [[], [], []] and d == {"days_range_filter": 2, "days_no_setup": 1}, d)
rows = [(m * 60, 1.0 + m, 2.0 + m, m, 1.5 + m) for m in range(555, 930)]
full = E.day_matrix(rows, 0)
hole = E.day_matrix([q for q in rows if q[0] != 600 * 60], 0)
check("TC-FIB-0013", "a missing minute is flat at the last close; a day without 09:15 or with 16 minutes missing is left out",
      full[3][45] == 601.5 and [hole[i][45] for i in range(4)] == [600.5] * 4 and E.day_matrix(rows[1:], 0) is None and E.day_matrix(rows[:359], 0) is None and E.day_matrix(rows[:360], 0) is not None)

print("── several rules in one run (FIB_RULES_20261225) ──")
row = lambda i, s, p, e: (i, s.minute, s.side, s.kind, p.px, p.stop, p.target, e.reason, e.minute, e.spot)   # noqa: E731


def one_at_a_time(x, cs):
    """Rule E6 "one" again, minute by minute: the first rule that can start when nothing is open."""
    ready, out, free, lost, won = [], [], 0, 0, 0
    for c in cs:
        su = E.day_setup(x, c["range_minutes"], c["range_rule"])
        ready.append({s.minute: s for s in E.signals(x, su, c)} if su and su.hi > su.lo else {})
    for m in range(376):
        for i, c in enumerate(cs):
            s = ready[i].get(m)
            if s is None or m < free or not c["_first"] <= m < min(c["_last"], c["_eod"]):
                continue
            if any(c[k] and v >= c[k] for k, v in (("max_trades_per_day", len(out)), ("max_losses_per_day", lost), ("max_wins_per_day", won))):
                continue
            p, _ = E.make_plan(x[3][m - 1], s, c)
            if p is None:
                continue
            e = E.scan_exit(x, m, s.side, p, c, c["_eod"])
            out.append(row(i, s, p, e))
            gain = (e.spot - p.px) * s.side
            lost, won, free = lost + (gain < 0), won + (gain > 0), e.minute + 1 + c["cooldown_min"]
    return out


bad = seen = bad1 = seen1 = both = 0
for i in range(400):
    x, cs = DAYS[i % 60], [any_rules(rnd) for _ in range(rnd.choice((2, 3, 4)))]
    got = [row(*t[:3], t[4]) for t in E.walk_rules(x, cs, "separate")]
    want = sorted((row(k, s, p, e) for k, c in enumerate(cs) for s, p, _, e in E.walk_day(x, c)), key=lambda t: (t[1], t[0]))
    bad, seen = bad + (got != want), seen + len(got)
    both += any(a[1] <= b[1] <= a[8] for a, b in zip(got, got[1:]))
    one = [row(*t[:3], t[4]) for t in E.walk_rules(x, cs, "one")]
    bad1, seen1 = bad1 + (one != one_at_a_time(x, cs) or any(b[1] <= a[8] for a, b in zip(one, one[1:]))), seen1 + len(one)
check("TC-FIB-0051", f"each rule on its own: the run's trades are the trades of the rules added up ({seen} trades, 400 days, random rules, {both} days with two open at once)", bad == 0 and seen > 800 and both > 100, (bad, seen, both))
check("TC-FIB-0052", f"one trade at a time: never two open, the first signal wins ({seen1} trades, checked against a minute loop)", bad1 == 0 and 300 < seen1 < seen, (bad1, seen1))
two = [rules(target_mode="off", stop_level=s, **o) for s, o in ((.5, {}), (.382, {}))]
cap = [rules(target_mode="points", target_points=5, trigger_minutes=5, max_trades_per_day=2, entry_level=e, stop_level=.236) for e in (.618, .764)]
y = shaped({**base, 45: 24070, 100: 24500, 200: 24000, 300: 24500})
t = [[q[0] for q in E.walk_rules(y, cs, m)] for cs in (two, cap) for m in ("one", "separate")]
check("TC-FIB-0053", "in the same minute the rule that comes first takes the trade; a limit of 2 trades is 2 for the day when they share it, 2 for each rule when they do not",
      t[0] and set(t[0]) == {0} and set(t[1]) == {0, 1} and len(t[2]) == 2 and [t[3].count(k) for k in (0, 1)] == [2, 2], t)
seven = dict(entry_level=1, stop_level=.764)
said = [merge_cfg({"extra_rules": q})[1] for q in ([dict(stop_level=.9)], [{}], [seven, dict(seven)], [dict(lot_size=75)], [dict(entri_level=1)], [dict(entry_level="x")], [dict(lots=n + 2) for n in range(12)], "abc", ["abc"])]
c, why = merge_cfg({"stop_level": .5, "target_from": .382, "extra_rules": [{**seven, "target_from": ""}, {"trigger_minutes": "5"}]})
check("TC-FIB-0054", "a rule that cannot run, repeats another or changes a setting of the whole run is refused by its letter; 12 rules at most; the rest follows rule A",
      why == "" and all(said) and said[0].startswith("Rule B: Stop level") and "Rule B is the same as rule A" in said[1] and "Rule C is the same as rule B" in said[2] and "At most 12" in said[6]
      and merge_cfg(c) == (c, "") and [q["entry_level"] for q in rule_cfgs(c)] == [.618, 1, .618] and [q["target_from"] for q in rule_cfgs(c)] == [.382, None, .382]
      and [q["trigger_minutes"] for q in rule_cfgs(c)] == [15, 15, 5] and merge_cfg({"extra_rules": [dict(lots=n + 2) for n in range(11)]})[1] == "", (said, why, c["extra_rules"]))

print("── settings ──")
check("TC-FIB-0014", "the default settings run", merge_cfg(None)[1] == "" and merge_cfg({})[0]["target_from"] is None)
refused = [dict(stop_level=.7), dict(entry_level=.4), dict(entry_cross="off", entry_reject="off"), dict(entry_until="15:20"), dict(eod_square_off="15:30"), dict(entry_from="09:00"),
           dict(stop_mode="pct", stop_pct=20), dict(stop_mode="points", stop_points=0), dict(target_mult=0), dict(target_mode="level", target_level=.5), dict(target_from=.618),
           dict(strike_offset=9), dict(leg_action="SELL", hedge_strikes=0), dict(leg_action="SELL", strike_offset=5, hedge_strikes=4), dict(prem_sl_pct=100), dict(lots=0),
           dict(min_stop_pts=50, max_stop_pts=40), dict(premium_min=200, premium_max=100), dict(range_minutes=0), dict(trail_start_r=1, trail_gap_r=0), dict(max_hold_min=-5)]
quiet = [o for o in refused if not merge_cfg(o)[1]]
check("TC-FIB-0015", f"{len(refused)} settings that contradict each other are refused with a reason", not quiet, quiet)
junk = [k for k, v in DEFAULTS.items() if k not in ("skip_expiry_day",) and not merge_cfg({k: "abc"})[1]]
check("TC-FIB-0016", "text where a number, a time or a choice belongs is an error, never a silent default; half a lot too", not junk and merge_cfg({"lots": 1.5})[1], junk)

print(f"\n{'ALL PASS' if not FAILS else 'FAILED: ' + ', '.join(FAILS)}")
sys.exit(1 if FAILS else 0)
