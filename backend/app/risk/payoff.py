# backend/app/risk/payoff.py — ── PAYOFF_20261224 ── (TD-346)
#
# The payoff of every open position taken together, as pure maths: open NIFTY option legs + NIFTY's level + the
# time in, two lines out. Nothing is read or written here; api/payoff_routes.py collects the legs.
#
#   at expiry  the P&L if NIFTY closes at x on the NEAREST expiry day among the open legs. Legs that expire that
#              day are worth their intrinsic value; later legs are worth their Black-Scholes value with the time
#              they still have then.
#   now        the P&L if NIFTY moved to x at once: every leg at its Black-Scholes value with the time left now.
#
# Each leg keeps its OWN implied volatility, solved from its last price and NIFTY's level now, so at today's level
# the "now" line is the open P&L the Dashboard shows. The solver and the pricing are the ones the live IV stop
# uses (backtest/ic/ic_synth_wing.py).
#
# P&L is measured from the entry prices of the OPEN legs only, before charges. What cannot be valued is left out
# or valued at its intrinsic value, and always named in "notes": never a silent guess.
from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional, Tuple

from app.backtest.ic import ic_synth_wing as SW
from app.risk.gap_risk import _num, _rs, intrinsic
from app.utils.market_hours import FNO_EXPIRY_CLOSE

IST = timezone(timedelta(hours=5, minutes=30))
MIN_RANGE = 0.04          # at least this far either side of NIFTY
MOVE_MULT = 1.5           # and at least this many expected moves to the nearest expiry
ROOM = 0.01               # beyond the outermost strike, so that the line is seen to go flat (or not)
FLAT = 0.005              # rupees: smaller than this is zero


def _close_ts(d: date) -> int:
    """15:30 IST on the expiry day, when the contract stops trading."""
    return int(datetime.combine(d, FNO_EXPIRY_CLOSE, IST).timestamp())


def solve_vol(price: float, is_call: bool, spot: float, strike: float, tau: float) -> Optional[Tuple[float, float]]:
    """(volatility, interest rate) that give back `price`, or None when nothing does. The equation is solved on the
    out-of-the-money side of the strike (put-call parity, the same volatility), where a price holds only time value.
    An in-the-money call under the model's floor (NIFTY futures carry less than SW.RISK_FREE) is tried again at 0 %."""
    otm = strike >= spot if is_call else strike <= spot
    for r in (SW.RISK_FREE, 0.0):
        carry = spot - strike * math.exp(-r * tau)          # call − put at one strike
        px, call = (price, is_call) if otm else ((price - carry if is_call else price + carry), not is_call)
        vol = SW.implied_vol(px, call, spot, strike, tau, r)
        if vol is not None:
            return vol, r
    return None


def _inr(v: float, signed: bool = True) -> str:
    """Whole rupees, a half rounded up as the page's own figures are (Math.round), so the two never differ by ₹1."""
    return _rs(math.floor(v + 0.5), signed)


def _lvl(x: float) -> str:
    """A NIFTY level in words, a half rounded up as on the chart's own labels (Math.round)."""
    return _num(math.floor(x + 0.5))


def _day(d: date) -> str:
    return f"{d.day} {d:%b}"


def _count(n: int, one: str = "is", many: str = "are") -> str:
    return f"{n} leg {one}" if n == 1 else f"{n} legs {many}"


def _net(legs: List[dict]) -> List[dict]:
    """One row per contract: signed quantity and signed cost added up over every strategy that holds it."""
    by: Dict[str, dict] = {}
    for lg in legs:
        c = by.setdefault(lg["symbol"], {"symbol": lg["symbol"], "type": lg["type"], "strike": float(lg["strike"]), "expiry": lg["expiry"],
                                         "qty": 0, "cost": 0.0, "px": None, "legs": 0, "sides": set(), "strategies": []})
        q = -int(lg["qty"]) if lg["short"] else int(lg["qty"])
        c["qty"] += q
        c["cost"] += q * float(lg["entry"])
        c["legs"] += 1
        c["sides"].add(bool(lg["short"]))
        if c["px"] is None and lg.get("px") is not None:
            c["px"] = float(lg["px"])
        if lg["sid"] not in c["strategies"]:
            c["strategies"].append(lg["sid"])
    return sorted(by.values(), key=lambda c: (c["expiry"], c["strike"], c["type"]))


def _levels(cs: List[dict], spot: float, move: float) -> List[float]:
    """The NIFTY levels of the chart: even steps, plus every strike and NIFTY itself (the lines bend there)."""
    ks = [c["strike"] for c in cs] + [spot]
    away = max(MOVE_MULT * move, MIN_RANGE * spot)
    lo, hi = min(min(ks) - ROOM * spot, spot - away), max(max(ks) + ROOM * spot, spot + away)
    step = next((s for s in (25, 50, 100, 250) if (hi - lo) / s <= 200), 500)
    lo, hi = max(step, math.floor(lo / step) * step), math.ceil(hi / step) * step
    xs = {float(x) for x in range(int(lo), int(hi) + 1, step)}
    return sorted(xs | set(float(k) for k in ks))


def _break_even(f: Callable[[float], float], xs: List[float], ys: List[float]) -> List[float]:
    out, last = [], None
    for x, y in zip(xs, ys):
        if abs(y) < FLAT:
            continue
        if last and (last[1] > 0) != (y > 0):
            a, b = last[0], x
            for _ in range(60):
                m = 0.5 * (a + b)
                if (f(m) > 0) == (last[1] > 0):
                    a = m
                else:
                    b = m
            out.append(round(0.5 * (a + b), 2))
        last = (x, y)
    return out


def _flat_best(xs: List[float], ys: List[float]) -> dict:
    """The highest value, the unbroken stretch of levels that (nearly) earn it, and the level where the line peaks
    (the middle of a flat top)."""
    i = max(range(len(ys)), key=ys.__getitem__)
    floor = ys[i] - max(1.0, 0.002 * (ys[i] - min(ys)))
    a = b = i
    while a > 0 and ys[a - 1] >= floor:
        a -= 1
    while b < len(ys) - 1 and ys[b + 1] >= floor:
        b += 1
    top = [x for x, y in zip(xs[a:b + 1], ys[a:b + 1]) if y > ys[i] - 1.0]
    return {"value": round(ys[i], 2), "from": xs[a], "to": xs[b], "at": (top[0] + top[-1]) / 2}


def _flat_start(xs: List[float], ys: List[float], up: bool) -> Optional[Tuple[float, float, float]]:
    """From the edge where the profit grows, inwards: the level stretch the growth starts from, if that is a profit
    too (a spread keeps its credit there once its other side is closed). (value, from, to) or None."""
    i, step = (len(ys) - 1, -1) if up else (0, 1)
    more = lambda j: 0 <= j + step < len(ys)
    level = lambda j: abs(ys[j + step] - ys[j]) <= abs(xs[j + step] - xs[j])      # under ₹1 a NIFTY point
    while more(i) and ys[i + step] < ys[i] and not level(i):
        i += step
    j = i
    while more(j) and level(j):
        j += step
    a, b = sorted((xs[i], xs[j]))
    return (ys[i], a, b) if ys[i] >= FLAT and b - a > 0.003 * b else None


def _ways(g: dict) -> str:
    return "rising or falling" if g["up"] and g["down"] else "rising" if g["up"] else "falling"


def _sentence(day: str, xs, ys, be: List[float], best: dict, profit_grows: dict, loss_grows: dict) -> str:
    head = f"At {day} expiry: "
    if not be:
        lo, hi = min(ys), max(ys)
        if hi - lo < 1.0:
            body = "no profit or loss at any level shown." if abs(hi) < 0.5 else f"a {'profit' if hi > 0 else 'loss'} of {_inr(abs(hi), False)} at every level shown."
        elif lo > -FLAT:
            body = f"{'a profit at every' if lo >= 0.5 else 'no loss at any'} level shown, from {_inr(lo)} to {_inr(hi)}."
        else:
            body = f"{'a loss at every' if hi <= -0.5 else 'no profit at any'} level shown, from {_inr(hi)} to {_inr(lo)}."
    else:
        a, b = best["from"], best["to"]
        # "the profit grows" only where the best of the range is a profit still growing at its edge. More bought than
        # sold can also mean a loss there that shrinks far beyond the range; then the best is told where it is.
        g = {"up": profit_grows["up"] and ys[-1] >= FLAT and ys[-1] > ys[-2], "down": profit_grows["down"] and ys[0] >= FLAT and ys[0] > ys[1]}
        if (g["up"] and b == xs[-1]) or (g["down"] and a == xs[0]):
            flat = None if g["up"] and g["down"] else _flat_start(xs, ys, g["up"])
            if flat:
                body = f"{_inr(flat[0])} between {_lvl(flat[1])} and {_lvl(flat[2])}, growing " + (f"above {_lvl(flat[2])}" if g["up"] else f"below {_lvl(flat[1])}")
            else:
                body = "the profit grows as NIFTY " + _ways(g).replace("rising", "rises").replace("falling", "falls")
        else:
            where = (f"below {_lvl(b)}" if a == xs[0] else f"above {_lvl(a)}" if b == xs[-1]
                     else f"near {_lvl(best['at'])}" if b - a <= 0.003 * b else f"between {_lvl(a)} and {_lvl(b)}")
            body = f"best {_inr(best['value'])} {where}"
        first = next(y for y in ys if abs(y) >= FLAT)
        edges = [None] + be + [None]
        lose = []
        for i in range(len(be) + 1):
            if (first < 0) == (i % 2 == 0):                 # the sign turns at every break-even
                a, b = edges[i], edges[i + 1]
                lose.append(f"below {_lvl(b)}" if a is None else f"above {_lvl(a)}" if b is None else f"between {_lvl(a)} and {_lvl(b)}")
        body += f", loses {' or '.join(lose)}."
    if loss_grows["up"] or loss_grows["down"]:
        body += f" Nothing caps the loss if NIFTY keeps {_ways(loss_grows)}."
    return head + body


def build(legs: List[dict], spot: Optional[float], now: float) -> dict:
    """One book. Each leg {"sid", "symbol", "type", "strike", "expiry" (date or None), "short", "qty", "entry",
    "px" (last price or None), "stale", "asof"}. "curve" is [[NIFTY, P&L at expiry, P&L now], ...]; the last one is
    None when no leg has a price. With nothing to draw, "curve" is empty and "error" says why."""
    today = datetime.fromtimestamp(float(now), IST).date()
    out = {"legs": len(legs), "counted": 0, "expiry": None, "expiry_label": None, "days": None, "curve": [], "break_even": [],
           "best": None, "worst": None, "loss_grows": None, "profit_grows": None, "here": None, "summary": None,
           "contracts": [], "notes": [], "error": None}
    many = len({lg["expiry"] for lg in legs if lg["expiry"]}) > 1

    def names(rows) -> str:
        seen = []
        for r in rows:
            n = f"{r['strike']:g} {r['type']}" + (f" {_day(r['expiry'])}" if many and r["expiry"] else "")
            if n not in seen:
                seen.append(n)
        return ", ".join(seen)

    def note(rows, text: str, n: Optional[int] = None) -> None:
        if rows:
            n = len(rows) if n is None else n
            has = "has" if n == 1 else "have"
            it = ("it is", "its", "is") if n == 1 else ("they are", "their", "are")
            out["notes"].append(f"{n} leg{'' if n == 1 else 's'} {text.format(has=has, it=it[0], its=it[1], be=it[2], days='day' if n == 1 else 'days')}: {names(rows)}.")

    unknown = [lg for lg in legs if lg["expiry"] is None]
    gone = [lg for lg in legs if lg["expiry"] and lg["expiry"] < today]
    free = [lg for lg in legs if lg["expiry"] and lg["expiry"] >= today and lg["entry"] is None]
    good = [lg for lg in legs if lg["expiry"] and lg["expiry"] >= today and lg["entry"] is not None]
    note(unknown, "{be} not in the exchange's contract list, so {its} expiry day is not known and {it} left out")
    note(gone, "{has} already expired and {be} left out")
    note(free, "{has} no entry price and {be} left out")
    if not good:
        out["error"] = "None of the open legs can be valued." if legs else "No NIFTY option is open here."
        return out
    if not spot or float(spot) <= 0:
        out["error"] = "NIFTY's level is not known yet, so the chart cannot be drawn."
        return out

    spot = float(spot)
    cs = _net(good)
    near = cs[0]["expiry"]
    then = max(_close_ts(near), int(now))                   # "at expiry" is never in the past
    vols = []
    for c in cs:
        c["over"] = int(now) >= _close_ts(c["expiry"])      # expires today and it is past 15:30
        c["vol"] = None
        if c["px"] is not None and not c["over"]:
            c["tau_now"] = SW.tau_years(int(now), _close_ts(c["expiry"]))
            c["tau_then"] = SW.tau_years(then, _close_ts(c["expiry"])) if c["expiry"] > near else 0.0
            c["vol"] = solve_vol(c["px"], c["type"] == "CE", spot, c["strike"], c["tau_now"])
            if c["vol"]:
                vols.append((abs(c["strike"] - spot), c["vol"][0]))

    def worth(c: dict, x: float, tau: str) -> float:
        if not c["vol"] or c[tau] <= 0:                     # (after 15:30 on its last day a contract has no "vol")
            return intrinsic(c["type"], c["strike"], x)
        return SW.bs_price(c["type"] == "CE", x, c["strike"], c[tau], c["vol"][0], c["vol"][1])

    in_exp = [c for c in cs if c["expiry"] == near or c["px"] is not None]
    in_now = [c for c in cs if c["px"] is not None or c["over"]]
    at_exp = lambda x: sum(c["qty"] * (intrinsic(c["type"], c["strike"], x) if c["expiry"] == near else worth(c, x, "tau_then")) - c["cost"] for c in in_exp)
    at_now = lambda x: sum(c["qty"] * worth(c, x, "tau_now") - c["cost"] for c in in_now)

    def legs_of(rows) -> int:
        return sum(c["legs"] for c in rows)

    no_px = [c for c in cs if c["px"] is None and not c["over"]]
    for rows, where in (([c for c in no_px if c["expiry"] == near], "the 'now' line"), ([c for c in no_px if c["expiry"] > near], "both lines")):
        note(rows, "{has} no last price, so {it} left out of " + where, legs_of(rows))
    odd = [c for c in cs if c["px"] is not None and not c["over"] and not c["vol"]]
    note(odd, "{has} a last price that does not fit NIFTY's level now, so {it} valued without time value", legs_of(odd))
    old = [lg for lg in good if lg.get("stale") and lg.get("px") is not None]
    if old:
        first = min((float(lg["asof"]) for lg in old if lg.get("asof")), default=None)
        when = datetime.fromtimestamp(first, IST) if first else None
        out["notes"].append(f"{_count(len(old))} valued at an older price"
                            + (f", the oldest from {'' if when.date() == today else _day(when.date()) + ' '}{when:%H:%M}." if when else "."))
    if any(c["over"] for c in cs):
        out["notes"].append("Contracts that expire today stopped trading at 15:30; they are shown at their value at expiry.")

    vol = min(vols)[1] if vols else 0.0                     # the leg nearest to NIFTY's level
    xs = _levels(in_exp, spot, spot * vol * math.sqrt(SW.tau_years(int(now), _close_ts(near))))
    ys = [at_exp(x) for x in xs]
    be = _break_even(at_exp, xs, ys)
    calls, puts = (sum(c["qty"] for c in in_exp if c["type"] == t) for t in ("CE", "PE"))
    loss_grows, profit_grows = {"up": calls < 0, "down": puts < 0}, {"up": calls > 0, "down": puts > 0}
    best = _flat_best(xs, ys)
    w = min(range(len(ys)), key=ys.__getitem__)
    worst = {"value": round(ys[w], 2), "at": xs[w]}
    pts = sorted(set(xs) | set(be))                         # the break-evens too: the shaded loss area ends exactly there
    out.update({
        "counted": legs_of(in_exp), "expiry": near.isoformat(), "expiry_label": _day(near), "days": (near - today).days,
        "curve": [[x, round(at_exp(x), 2), round(at_now(x), 2) if in_now else None] for x in pts],
        "break_even": be, "best": best, "worst": worst, "loss_grows": loss_grows, "profit_grows": profit_grows,
        "here": {"expiry": round(at_exp(spot), 2), "now": round(at_now(spot), 2) if in_now else None},
        "summary": _sentence("today's" if near == today else f"the {_day(near)}", xs, ys, be, best, profit_grows, loss_grows),
        "contracts": [{"symbol": c["symbol"], "type": c["type"], "strike": c["strike"], "expiry": c["expiry"].isoformat(), "expiry_label": _day(c["expiry"]),
                       "days": (c["expiry"] - today).days, "qty": c["qty"], "entry": round(c["cost"] / c["qty"], 2) if len(c["sides"]) == 1 and c["qty"] else None,
                       "px": c["px"], "strategies": list(c["strategies"])} for c in cs]})
    return out
