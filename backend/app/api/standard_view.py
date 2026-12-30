# backend/app/api/standard_view.py
#
# ── UI_SAY_IT_20261225 ── (TD-356) what a strategy's routes tell a licence that is not the admin's
#
# The panels hid a strategy's rules from a standard licence; the answers behind them still carried them
# (stops, targets, entry window, signal values, broker trigger ids), one look into the browser away.
# @for_licence goes under a route's @router line:
#   * admin licence     the route's own answer, the very same object;
#   * everybody else    a copy with only the fields in KEEP. It is an allow-list on purpose: a field added
#                       to a route later stays out for a standard licence until somebody lists it here.
# What stays is the user's own: contract, side, quantity, entry, price now, P&L, times, mode, is it running.
# The licence decides, never the address, and one that cannot be read counts as standard (fail closed):
# the helper is the one of the closed-positions, payoff and Dashboard routes.
# Only HTTP answers pass here. Telegram, the Fleet Monitor, payoff, recon and the book guard read the
# functions and tables below the routes and still see everything.
# Guard: test_standard_view_routes.py calls every strategy route and walks the whole answer.

import hashlib
import re
from functools import wraps

# ── UI_ONE_LOOK_20261225 ── (TD-360) ready: does the strategy decide yet, a plain yes or no without the numbers behind it
# ── SNX_LIVE_SAFE_20261228 ── unsettled: a real order of the user's that the broker has not confirmed
# ── CLOSED_LIKE_TRADES_20261230 ── leg_rows: the legs of a closed position, each with the fields of this list only (no stop, no target, no reason)
KEEP = frozenset("""
 ok error running ready engine_up strategy mode phase frozen disabled latched_today day_blocked paper heartbeat_ts server_ts
 cfg day position position_source second_leg group legs trades closed open open_trade sell hedge selection CE PE summary signal_engine
 group_id id leg_id symbol tradingsymbol side action opt_type instrument_type type direction trade_direction strike expiry
 qty lots lot_size entry entry_price buy_price entry_ts entry_time entry_date exit exit_price exit_ts exit_time
 mark mark_src last_mark ltp_age_s ltp open_pnl pnl pnl_value gross charges net net_pnl realized realized_pnl unrealized_pnl mtm
 day_mtm peak_mtm open_legs open_legs_priced open_legs_total state status trade_mode carried carry_committed exit_reason reason
 guarded skip_reason groups leg_rows book kind label sub approx today today_net closed_today closed_positions net_today net_earlier earlier_ts unsettled
""".split())

# A second leg sits under the name of the rule that opens it; a trigger order's id becomes "is there one": a LIVE
# position without an order at the broker must still be said to everybody.
_RENAME = {"wing": "second_leg", "has_wing": "second_leg", "kicker": "second_leg", "gtt_id": "guarded"}

READ_FAILED = "The app could not read this strategy just now."
CLOSE_FAILED = "The app could not close it. Try again; for a LIVE position also look in Kite (or Angel One)."


def _admin() -> bool:
    from app.api.closed_recent_routes import _is_admin
    return _is_admin()


def _phase(d) -> str:
    """Which window or arming step the day is in is a rule: running, in a position, paused is not."""
    ph, why = d.get("phase"), str(d.get("refused") or "")
    if ph in ("OFFLINE", "IN_POSITION", "NO_BOOK"):        # ── SNX_LIVE_SAFE_20261228 ── NO_BOOK: the app cannot read its own trades, a LIVE one may be open
        return ph
    fault = ph == "FROZEN" or (ph == "REFUSED" and not why.startswith(("DTE_SKIP", "EXPIRY_SKIP")))
    return "PAUSED" if fault else "WAITING"


def _legs(legs) -> list:
    """A simulated leg is no position of the user's. A leg that a rule added (L2A, L1#1, NOON) gets the next free number."""
    plain = re.compile(r"L(\d+)$")
    legs = [l for l in legs if not l.get("phantom")]
    top = max([int(m.group(1)) for m in (plain.match(str(l.get("leg_id"))) for l in legs) if m] or [0])
    out = []
    for l in legs:
        lid = str(l.get("leg_id"))
        if not plain.match(lid):
            top += 1
            lid = f"L{top}"
        out.append(_fields(dict(l, leg_id=lid)))
    return sorted(out, key=lambda l: int(l["leg_id"][1:]))


def _fields(d: dict) -> dict:
    out = {}
    for k, v in d.items():
        k = _RENAME.get(k, k)
        if k not in KEEP and ":" not in k:                 # "SCALP_V1:CE_1" = a slot of the scalp routes, not a field
            continue
        if k in ("entry_time", "exit_time") and not isinstance(v, (int, float)):
            continue                                       # a trade's own time is a number; "09:16" is a setting
        if k == "trade_mode" and v not in ("PAPER", "LIVE"):
            continue                                       # a spread's INTRADAY / POSITIONAL
        if k == "phase":
            v = _phase(d)
        elif k in ("reason", "exit_reason"):
            v = "CLOSED" if v else None
        elif k == "state" and v in ("SL_HIT", "TP_HIT"):
            v = "CLOSED"
        elif k == "guarded":
            v = bool(v)
        elif k == "skip_reason":
            v = True if v else None
        elif k == "error":
            v = READ_FAILED if v else v
        elif k == "group_id":                              # only there to match rows; the id itself holds a name ("ORB", "TMA-…")
            v = hashlib.sha256(str(v).encode()).hexdigest()[:12] if v else v
        elif k == "kind":
            v = "S" if v == "IC" else v
        elif k == "sub":                                   # "wings 24200CE / 22600PE · +1 adj": the contracts are the user's
            m = re.match(r"wings ([^·]*?)(?: ·|$)", str(v or ""))
            v = f"with {m.group(1)}" if m else None
        out[k] = _legs(v) if k == "legs" and isinstance(v, list) else plain(v)
    return out


def plain(v):
    """The standard licence's copy of an answer (or of any part of it)."""
    if isinstance(v, dict):
        return _fields(v)
    if isinstance(v, (list, tuple)):
        return [plain(x) for x in v]
    return v


def for_licence(route):
    """Under @router.get(…): the admin gets the answer as it is, every other licence the plain copy."""
    @wraps(route)
    def run(*a, **k):
        ans = route(*a, **k)
        return ans if _admin() else plain(ans)
    return run


def close_for_licence(route):
    """Under a Square off route: why it failed is for the admin; everybody else is told what to do now."""
    @wraps(route)
    def run(*a, **k):
        ans = route(*a, **k)
        if ans.get("ok") or _admin():
            return ans
        # "runtime not up": no rule in it, and the page has to know it, or it says "try again" where only closing by hand helps
        return dict(ans, **{x: CLOSE_FAILED for x in ("error", "detail", "reason") if x in ans and not str(ans[x]).startswith("runtime not")})
    return run


# The rows of /paper_trades, /trades/today and /trades/history: one row is one leg. A standard licence gets the fields that
# components/trades/groupTrades.js reads, and of the ways a trade ended only the three that say nothing about a rule (its OPENLY).
# The page knows a sold leg of an old row, stored without its side, by its stop; the stop stays here, so the side is written down first.
_TRADE = KEEP | {"paper_trade_id", "trade_id", "strategy_name", "strategy_id", "total_charges", "charges_est", "in_range",
                 "sl_order_id", "created_at"}   # ── UI_CHECK_20261228 ── not stop_now / order_known (live_stops.py): they tell of a rule
_OPENLY = re.compile(r"MANUAL(_EXIT)?|KILL(_SWITCH)?|SQUARE_?OFF|USER|BROKER_.*|UNWIND|ENTRY_\w+", re.I)
_BOUGHT = {"SCALP_V3", "SCALP_V5", "ORB_V1"}                 # Outrider's stop is a level of the index


def plain_trade(t: dict) -> dict:
    out = {k: v for k, v in t.items() if k in _TRADE}
    entry, sl, tp = (t.get(k) or 0 for k in ("entry_price", "sl_price", "tp_price"))
    if (t.get("strategy_id") or t.get("strategy_name")) not in _BOUGHT and 0 < tp < entry < sl:
        out["trade_direction"] = "SHORT"
    why = str(t.get("exit_reason") or "")
    if why and not _OPENLY.fullmatch(why):
        out["exit_reason"] = "CLOSED"
    return out


def trades_for_licence(fn):
    """For the route only: the Statement, the trade replay and the Fleet Monitor call the function itself and see everything."""
    @wraps(fn)
    def answer(*a, **k):
        out = fn(*a, **k)
        if _admin():
            return out
        if isinstance(out, dict):
            return {k: [plain_trade(t) for t in v] if isinstance(v, list) else READ_FAILED if k == "error" else v for k, v in out.items()}
        return [plain_trade(t) for t in out]
    return answer
