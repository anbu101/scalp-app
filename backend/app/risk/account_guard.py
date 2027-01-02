# backend/app/risk/account_guard.py
#
# ── ACCOUNT_GUARD_20261224 ── (TD-338, TD-339) the whole account, LIVE only.
#
# Three things, one small file on disk (~/.scalp-app/state/account_guard.json):
#
#   1. "No new trades today". Set by the Dashboard's Stop button or by the loss
#      limit; ends by itself when the next TRADING day starts; can be lifted the
#      same day. It is not the global Trading switch (trade_on), which is left
#      alone. While it is on, a NEW LIVE trade is refused:
#        * at each core strategy's own entry decision — refuse(sid, what)
#        * and, as the backstop for every strategy, at the order layer —
#          strategy_executor.guard_open() → refuse_order(sid, side, symbol)
#      Never refused: exits, stops, GTTs (they are not opening orders), a
#      protective / adjustment BUY of a trade already running (the strategy says
#      so with `with adjustment():`), and the rest of an entry whose first order
#      was already on its way when the state was set (its LiveLedger reservation
#      is older than the state).
#
#   2. The account loss limit: "warn", "stop" and "close" amounts, all empty by
#      default. evaluate() runs once a minute after the fleet MTM sample and does
#      nothing at all while no amount is set. The figure is TODAY's: trades closed
#      today after booked charges + today's change on what is open. A leg carried
#      from an earlier day counts from the last trading day's close, never from its
#      entry, so an old loss is not today's loss. That close is (a) the last fresh
#      price this module kept for the leg after 15:30 on that day, else (b) the
#      previous close in Kite's quote (one read per contract per day, never in the
#      09:15-09:20 quote burst), else the figure is "cannot be checked".
#      A level acts only when EVERY open leg has a fresh price and the breach holds
#      on two checks in a row, about a minute apart, the second on newer prices than
#      the first (a feed that stops repeats its last price; Kite is then asked within
#      three minutes). "stop" and "close" act only when Kite's own quote shows the
#      loss too (_kite_net: one read, only when such a level is reached, from 09:20):
#      the strategies' quote polls give an old last price a new time, so one trade at
#      a wrong price could look confirmed. Each level acts once a day (again only if
#      its amount is changed). Old or missing prices never act: they are reported
#      once a day.
#
#   3. Close everything now: state 1, then the existing KILL of every LIVE strategy
#      (execution/kill_switch.py: close, check flat, switch to PAPER), CLOSE_AT_ONCE
#      at a time, one failure never stopping the others. "Closed" is said only when
#      the trade book holds no open LIVE leg of the strategy, no entry order of it is on
#      its way, and the broker shows nothing of it either (execution/kill_check.py);
#      before "nothing is left open" the whole book is read once more, and the broker is
#      asked about every other strategy that has traded today. What cannot be known is
#      said to be so.
#
# The copy in memory decides; the file is written after every change (temp file,
# fsync, replace) and read once per process. Nothing here raises into a strategy.

from __future__ import annotations

import json
import math
import os
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.event_bus.audit_logger import write_audit_log
from app.utils import market_hours as MH
from app.utils.fo_exchange import quote_key   # ── SNX_V1_20261228 ──

FENCE = "ACCOUNT_GUARD_20261224"

STATE_PATH = Path.home() / ".scalp-app" / "state" / "account_guard.json"
LEVELS = ("warn", "stop", "close")          # low to high
CONFIRM_MIN_S = 45                          # the second check of a breach comes at least this much later
GAP_MAX_S = 150                             # no check for longer than this (the computer slept): not "in a row"
REST_SEEN_S = 150                           # a price Kite just confirmed counts as fresh this long
BLIND_ALERT_S = 300                         # "cannot be checked" is reported after this long
CLOSE_MARK_MIN = 15 * 60 + 30               # from here on the last fresh price is kept as the day's close
QUIET_UNTIL_MIN = 9 * 60 + 20               # no quote reads before this minute (the open's burst)
# KILLs running at the same time. One after another, the last strategy would wait for every
# earlier one's re-pricing and 30 s flat check. All at once would send every leg's order in the
# same second: the relay takes 10 requests at a time and answers "busy" above that, and Kite
# allows 10 orders a second. Each exit already closes only its own strategy's quantity, so
# strategies that share a contract may exit together (test_fleet_live.t_parallel_exits).
CLOSE_AT_ONCE = 3
OTHER_KILL_WAIT_S = 180                     # a KILL someone already pressed on a card
LOOK_EVERY_S = 30                           # the page asks the broker about one strategy at most this often
BOOK_TRIES = 5                              # a leg's row is closed a moment after its fill: read this often, a second apart

_BY = {"button": "the Stop button", "loss": "the loss limit"}

_lock = threading.RLock()
_tl = threading.local()
_sleep = time.sleep                         # test seam


def _blank() -> dict:
    return {"limits": {k: None for k in LEVELS}, "state": None, "fired": {}, "closes": {}, "job": None}


_S: dict = _blank()
_loaded = False
_unread = False                             # the file is there, but the last try to read it failed
_breach: Dict[str, Tuple[int, int]] = {}    # level -> (first, latest) check of the running breach
_blind_since: Optional[int] = None
_last: Optional[dict] = None                # the last figure, for the status route
_kite_close: Dict[Tuple[str, str], float] = {}      # (day, symbol) -> previous close from Kite
_kite_asked = 0
_said: Dict[tuple, float] = {}              # once-a-day keys and the audit throttle
_job_on = False
_look: Dict[str, float] = {}                # when the page last asked the broker about a strategy
_unsaved: set = set()                       # what was changed while the file could not be read


# ── small helpers ──────────────────────────────────────────────────────

def _today() -> date:
    return MH._now_ist().date()


def _audit(msg: str) -> None:
    try:
        write_audit_log(f"[ACCOUNT_GUARD] {msg}")
    except Exception:
        pass


def _name(sid: str) -> str:
    try:
        from app.config.strategy_display import codename
        return codename(sid)
    except Exception:
        return str(sid)


def _bell(code: str, msg: str, severity: str = "warning", sid: str = "") -> None:
    try:
        from app.event_bus.inapp_events import record_alert
        record_alert(code, msg, severity=severity, strategy_id=sid, mode="live")
    except Exception:
        pass


def _spawn(fn) -> None:                     # test seam
    threading.Thread(target=fn, name="account-guard-alert", daemon=True).start()


def _page(msg: str, severity: str = "error") -> None:
    """Bell and Telegram, on its own thread: a slow Telegram must not hold up
    an order check or the closing of positions."""
    _audit(msg)

    def send():
        try:
            from app.api.telegram_api import notify_critical
            notify_critical({"message": msg, "severity": severity})
        except Exception as e:
            _audit(f"alert not sent: {e!r}")
    _spawn(send)


def _once(*key) -> bool:
    """True the first time today for this key."""
    k = (_today().isoformat(),) + key
    with _lock:
        if k in _said:
            return False
        if len(_said) > 500:
            _said.clear()
        _said[k] = time.time()
        return True


# ── the file ───────────────────────────────────────────────────────────

def _load() -> None:
    """Once per process. A missing file is the normal start; one that cannot be
    understood is set aside and the app goes on with no limits, saying so."""
    global _S, _loaded, _unread
    if _loaded:
        return
    mine = set(_unsaved)
    try:
        raw = STATE_PATH.read_bytes()
    except FileNotFoundError:
        _loaded, _unread = True, False
        if mine:                            # gone since it could not be read
            _unsaved.clear()
            _save()
        return
    except Exception as e:                  # locked / unreadable now: tried again at the next call
        _unread = True
        if _once("unreadable"):
            _page(f"The account loss limit settings could not be read ({type(e).__name__}). "
                  f"The limit is off until they can be.")
        return
    _loaded, _unread = True, False
    try:
        d = json.loads(raw)
        s = _blank()
        s["limits"], err = clean_limits(d.get("limits") or {})
        if err:
            raise ValueError(err)
        for k in ("state", "fired", "closes", "job"):
            if isinstance(d.get(k), dict):
                s[k] = d[k]
        if s["state"]:
            date.fromisoformat(s["state"]["day"])
            float(s["state"]["ts"])
        for k in mine:                      # set while the file could not be read: newer than what it says
            s[k] = {**s[k], **_S[k]} if k == "closes" else _S[k]
        _S = s
    except Exception as e:
        try:
            os.replace(STATE_PATH, str(STATE_PATH) + ".bad")
        except Exception:
            pass
        _page(f"The account loss limit settings were damaged and could not be read ({type(e).__name__}). "
              + ("" if "limits" in mine else "The limit is off. Set it again in Settings."))
    if mine:
        _unsaved.clear()
        _save()
    j, f = _S["job"], _S["fired"]
    if not mine & {"fired", "job"} and f.get("day") == _today().isoformat() and "close" in (f.get("levels") or {}) and (j or {}).get("day") != f["day"]:
        f["levels"].pop("close")            # the app stopped before closing had begun: the level is watched afresh
        _audit("the close level was reached before the restart, but closing had not begun: watched again")
        _save()
    if "job" not in mine and j and j.get("state") == "running":   # the app stopped in the middle of closing everything
        j["state"] = "interrupted"
        for r in j.get("rows") or []:
            if r.get("state") in ("waiting", "closing"):
                r.update(state="unknown", detail="The app restarted before this was finished. Check Kite.")
        _save()
        _page("Close everything was interrupted by an app restart. Check open positions on the Dashboard "
              "and in Kite, then press Stop again if anything is still open.")


def _save(*keys: str) -> bool:
    """keys = what was changed. A file that is there but could not be read yet is never written over: the change
    holds in memory and goes in when the file can be read (_load)."""
    if _unread:
        _unsaved.update(keys)
        if _once("save"):
            _page("The account limit state could not be saved to disk: its file cannot be read now. It holds in memory, "
                  "and is saved as soon as the file can be read.")
        return False
    try:
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with _lock:
            body = json.dumps(_S, indent=2)
            fd, tmp = tempfile.mkstemp(dir=str(STATE_PATH.parent), prefix="account_guard_", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(body)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, STATE_PATH)
            finally:
                if os.path.exists(tmp):
                    os.unlink(tmp)
        return True
    except Exception as e:
        _audit(f"could not save: {e!r}")
        if _once("save"):
            _page("The account limit state could not be saved to disk. It holds until the app restarts.")
        return False


# ── 1. "no new trades today" ───────────────────────────────────────────

def _active(st: Optional[dict]) -> bool:
    """From the day it was set until the next trading day starts (00:00 IST), so a
    state set on a Friday evening still holds over the weekend."""
    if not st:
        return False
    d, today = date.fromisoformat(st["day"]), _today()
    if d > today:                           # the clock was wrong when it was set
        return False
    while d < today:
        d += timedelta(days=1)
        if MH.is_trading_day(d):
            return False
    return True


def _state_text(st: dict) -> str:
    when = f"at {st['at']}" if st["day"] == _today().isoformat() else \
        f"on {date.fromisoformat(st['day']).strftime('%d %b')} at {st['at']}"
    return f"set {when} by {_BY.get(st.get('by'), 'the Stop button')}"


def no_new_trades() -> Optional[str]:
    """Why no new LIVE trade may open now, or None. Never raises: if this check
    itself fails, trading goes on as before."""
    try:
        with _lock:
            _load()
            st = _S["state"]
            return f"no new trades today ({_state_text(st)})" if _active(st) else None
    except Exception as e:
        _audit(f"state check failed: {e!r}")
        return None


def _say_refused(sid: str, what: str, why: str, then: str = "") -> None:
    msg = f"{_name(sid)}: {what} not opened, {why}.{(' ' + then) if then else ''}"
    now = time.time()
    if now - _said.get(("audit", sid), 0.0) >= 60:        # a strategy that asks every tick leaves a line a minute
        _said[("audit", sid)] = now
        _audit(msg)
    if _once("refused", sid):
        _bell("NO_NEW_TRADES", msg, "warning", sid)


def refuse(sid: str, what: str = "a new trade", then: str = "") -> Optional[str]:
    """A strategy's entry decision asks this (LIVE only). The reason when the
    trade must not start (said once a day per strategy), else None."""
    why = no_new_trades()
    if why:
        _say_refused(sid, what, why, then)
    return why


@contextmanager
def adjustment():
    """Around a protective or adjustment BUY of a trade that is already running."""
    _tl.adjust = True
    try:
        yield
    finally:
        _tl.adjust = False


def refuse_order(sid: str, side: str, symbol: str) -> Optional[str]:
    """The order layer's question for every opening order of every strategy."""
    why = no_new_trades()
    if not why:
        return None
    if side == "BUY" and getattr(_tl, "adjust", False):
        return None
    try:                                    # an entry already on its way is finished, never left half built
        from app.execution import broker_truth as BT
        since = BT.LEDGER.reserved_since(sid)
        if since is not None and since <= float(_S["state"]["ts"]):
            return None
    except Exception as e:
        _audit(f"reservation check failed for {sid}: {e!r}")
    _say_refused(sid, f"{side} {symbol}", why)
    return why


def stop_new_trades(by: str = "button") -> bool:
    """Set the state (an earlier one of today keeps its time). False = could not be saved."""
    with _lock:
        _load()
        if _active(_S["state"]):
            return True
        now = MH._now_ist()
        _S["state"] = {"day": now.date().isoformat(), "at": now.strftime("%H:%M"), "ts": time.time(),
                       "by": by if by in _BY else "button"}
        ok = _save("state")
        text = _state_text(_S["state"])
    _audit(f"no new trades today: {text}")
    if by != "loss":                        # the loss limit sends its own message
        _bell("NO_NEW_TRADES", "No new LIVE trades today. Open trades keep their stops and exits.", "warning")
    return ok


def allow_new_trades() -> bool:
    with _lock:
        _load()
        was = _active(_S["state"])
        _S["state"] = None
        ok = _save("state")
    if was:
        _audit("new trades allowed again")
        _bell("NO_NEW_TRADES", "New LIVE trades are allowed again.", "info")
    return ok


# ── 2. the loss limit ──────────────────────────────────────────────────

_LABEL = {"warn": "Warn me at", "stop": "Stop new trades at", "close": "Close everything at"}


def clean_limits(d: dict) -> Tuple[dict, Optional[str]]:
    """({warn, stop, close}, None) or (_, what is wrong). Empty / missing = off."""
    out: dict = {}
    for k in LEVELS:
        v = (d or {}).get(k)
        if v is None or v == "":
            out[k] = None
            continue
        try:
            if isinstance(v, bool):
                raise ValueError
            v = float(v)
        except (TypeError, ValueError):
            return {}, f"{_LABEL[k]}: enter an amount in rupees."
        if not math.isfinite(v) or v <= 0 or v > 1e9:
            return {}, f"{_LABEL[k]}: enter an amount above 0."
        out[k] = round(v, 2)
    on = [k for k in LEVELS if out[k] is not None]
    for a, b in zip(on, on[1:]):
        if out[a] > out[b]:
            return {}, f"\"{_LABEL[a]}\" cannot be more than \"{_LABEL[b]}\"."
    return out, None


def set_limits(d: dict) -> bool:
    """Raises ValueError with a plain sentence. False = could not be saved."""
    global _blind_since, _last
    lim, err = clean_limits(d)
    if err:
        raise ValueError(err)
    with _lock:
        _load()
        old, _S["limits"] = _S["limits"], lim
        for k in LEVELS:
            if old.get(k) != lim[k]:
                _breach.pop(k, None)
        if not any(lim.values()):
            _blind_since = _last = None
        ok = _save("limits")
    _audit(f"limits {old} -> {lim}")
    return ok


def _live_legs(ids: Optional[List[str]] = None) -> Tuple[List[Tuple[str, dict]], List[str]]:
    """Every LIVE leg of every strategy (or of these), and what could not be read.
    Licence does not matter here: money that was booked counts."""
    from app.api import fleet_today_routes as F
    warns: list = []
    out = []
    for sid in ids or F.FLEET_IDS:
        out += [(sid, l) for l in F._legs_for(sid, warns) if l["book"] == "LIVE"]
    bad = [w for w in warns if "no such table" not in w and " paper mapper:" not in w and " open mapper:" not in w]
    return out, bad


def _price(symbol: str, now: int) -> Optional[Tuple[float, float]]:
    """(price, when it was printed or last confirmed by Kite) if it is fresh, else
    None. A contract that has not traded for a while (a far wing) is fresh when Kite
    has just confirmed its price."""
    from app.api import fleet_today_routes as F
    px, ts, stale = F._mark(symbol, now)
    kite_px, kite_ts = F._rest_confirmed.get(symbol) or (None, 0)
    if px is not None and not stale:        # _mark's own time is when the print was last looked at
        return float(px), max(F._print_ts(symbol) or 0, kite_ts) or ts
    if now - kite_ts <= REST_SEEN_S:
        return float(kite_px), kite_ts
    return None


def _quote_closes(symbols: List[str]) -> Dict[str, float]:
    """Previous day's close from Kite, {symbol: price}. Never raises (test seam)."""
    try:
        from app.api.zerodha_routes import zerodha_manager
        kite = zerodha_manager.get_data_kite() or zerodha_manager.get_trade_kite()
        if kite is None:
            return {}
        q = kite.quote([quote_key(s) for s in symbols]) or {}   # ── SNX_V1_20261228 ── a Sensex option is on BFO
        out = {}
        for k, v in q.items():
            c = float(((v or {}).get("ohlc") or {}).get("close") or 0)
            if c > 0:
                out[k.split(":", 1)[-1]] = c
        return out
    except Exception as e:
        _audit(f"previous close not read: {e!r}")
        return {}


def _prev_closes(symbols, now: int) -> Dict[str, float]:
    """The last trading day's closing price of each contract; one that is not known is left out."""
    global _kite_asked
    from app.api import fleet_today_routes as F
    today = _today()
    d = today - timedelta(days=1)
    while not MH.is_trading_day(d) and (today - d).days < 15:
        d -= timedelta(days=1)
    day, out = today.isoformat(), {}
    for s in symbols:
        own = _S["closes"].get(s)
        if own and own[0] == d.isoformat():
            out[s] = float(own[1])
        elif (day, s) in _kite_close:
            out[s] = _kite_close[(day, s)]
    missing = sorted(set(symbols) - set(out))
    if missing and F._now_min(now) >= QUIET_UNTIL_MIN and now - _kite_asked >= 55:
        _kite_asked = now
        for s, c in _quote_closes(missing).items():
            if s in missing:
                _kite_close[(day, s)] = out[s] = c
    return out


def _never_held(sid: str, l: dict) -> bool:
    """A row whose entry order was rejected, or cancelled unfilled: closed without a price, and no money moved.
    Scenic and Scribe book a rejected entry as BROKER_EXIT, and use that word for nothing else."""
    return not l["open"] and l["exit"] is None and (
        l["reason"] in ("ENTRY_TIMEOUT", "ENTRY_REJECTED") or (sid in ("SCALP_V3", "SCALP_V5") and l["reason"] == "BROKER_EXIT"))


def today_pnl(now: int) -> dict:
    """{"ok", "net", "why", "marks", "asof", "legs"}: today's P&L of all LIVE strategies
    together; asof = the time of the oldest price in it; legs = (symbol, signed quantity,
    today's starting price) of what is open. ok False = it cannot be worked out right now,
    and why in plain words."""
    from app.api import closed_recent_routes as CR
    with _lock:
        _load()
    try:
        legs, bad = _live_legs()
    except Exception as e:
        bad, legs = [repr(e)], []
    if bad:
        _audit(f"trades not read: {bad[:3]}")
        return {"ok": False, "net": None, "why": "today's trades could not be read", "marks": {}}
    day0 = CR._day_start(now)
    mine = [l for sid, l in legs if (l["open"] or (l["exit_ts"] and int(l["exit_ts"]) >= day0)) and not _never_held(sid, l)]
    carried = {l["symbol"] for l in mine if int(l["entry_ts"] or 0) < day0}
    closes = _prev_closes(carried, now) if carried else {}
    net, marks, asof, held = 0.0, {}, now, []
    for l in mine:
        sym, qty = l["symbol"], int(l["qty"] or 0) * (-1 if l["short"] else 1)
        base = l["entry"]
        if sym in carried and int(l["entry_ts"] or 0) < day0:
            base = closes.get(sym)
            if base is None:
                return {"ok": False, "net": None, "why": f"yesterday's closing price of {sym} is not known", "marks": marks}
        if l["entry"] is None:
            return {"ok": False, "net": None, "why": f"the entry price of {sym} is not known", "marks": marks}
        if l["open"]:
            got = _price(sym, now)
            if got is None:
                return {"ok": False, "net": None, "why": f"there is no fresh price for {sym}", "marks": marks}
            marks[sym], asof = got[0], min(asof, got[1])
            net += (got[0] - float(base)) * qty
            held.append((sym, qty, float(base)))
        else:
            if l["exit"] is None:
                return {"ok": False, "net": None, "why": f"the exit price of {sym} is not known", "marks": marks, "lasts": True}
            # the booked result, less what was already made or lost before today
            net += float(l["gross"]) - (float(base) - float(l["entry"])) * qty - float(l["charges"] or 0)
    return {"ok": True, "net": round(net, 2), "why": None, "marks": marks, "asof": asof, "legs": held}


def _quote_now(symbols: List[str]) -> Dict[str, dict]:
    """Kite's quote: {symbol: {"last", "bid", "ask", "traded": time of the last trade}}, 0 = not there.
    Never raises (test seam)."""
    try:
        from app.api.zerodha_routes import zerodha_manager
        kite = zerodha_manager.get_data_kite() or zerodha_manager.get_trade_kite()
        q = (kite.quote([quote_key(s) for s in symbols]) or {}) if kite is not None else {}   # ── SNX_V1_20261228 ──
        out = {}
        for k, v in q.items():
            v = v or {}
            best = {side: float(((((v.get("depth") or {}).get(side) or [{}])[0]) or {}).get("price") or 0) for side in ("buy", "sell")}
            t = v.get("last_trade_time")
            t = t if isinstance(t, datetime) else None
            if t is not None and t.tzinfo is None:
                t = MH.IST.localize(t)      # Kite's time has no zone; the computer's may be another one
            out[k.split(":", 1)[-1]] = {"last": float(v.get("last_price") or 0), "bid": best["buy"], "ask": best["sell"],
                                        "traded": t.timestamp() if t else 0}
        return out
    except Exception as e:
        _audit(f"prices not confirmed by Kite: {e!r}")
        return {}


def _sure_price(q: Optional[dict], short: bool, since: int) -> Optional[float]:
    """The price of an open contract that Kite's quote stands for, or None. The last price alone is not enough (it may
    be one wrong trade of long ago): it must lie between bid and offer, or be a trade made since the first check. With
    one side of the market missing, a short costs at least the bid, a bought one brings at most the offer."""
    if not q:
        return None
    if q["bid"] > 0 and q["ask"] > 0:
        return min(max(q["last"], q["bid"]), q["ask"])
    if q["last"] > 0 and q["traded"] >= since:
        return q["last"]
    return (q["bid"] if short else q["ask"]) or None


def _kite_net(p: dict, since: int) -> Tuple[float, List[str]]:
    """Today's figure on Kite's own quote, and the contracts it has no price for. Their loss is left out and
    their profit kept, so the figure is never worse than what is certain."""
    quote = _quote_now(sorted({s for s, _, _ in p["legs"]}))
    net, unsure = p["net"], []
    for sym, qty, base in p["legs"]:
        was = (p["marks"][sym] - base) * qty
        px = _sure_price(quote.get(sym), qty < 0, since)
        if px is None:
            unsure.append(sym)
        net += (max(was, 0.0) if px is None else (px - base) * qty) - was
    return round(net, 2), sorted(set(unsure))


def _keep_closing_marks(marks: Dict[str, float]) -> None:
    today = _today()
    old = (today - timedelta(days=10)).isoformat()
    with _lock:
        for s in [s for s, v in _S["closes"].items() if v[0] < old]:
            _S["closes"].pop(s, None)
        for s, p in marks.items():
            _S["closes"][s] = [today.isoformat(), round(float(p), 2)]
        _save("closes")


def _fired(level: str, amount: float) -> bool:
    f = _S["fired"]
    return f.get("day") == _today().isoformat() and (f.get("levels") or {}).get(level) == amount


def evaluate() -> None:
    """Once a minute, from the fleet MTM job. Never raises."""
    try:
        with _lock:
            _load()
            lim = dict(_S["limits"])
        if any(lim.values()) and MH.is_market_open():
            _evaluate(lim, int(MH._now_ist().timestamp()))
    except Exception as e:
        _audit(f"loss limit check failed: {e!r}")


def _cannot_check(now: int, why: str, lasts: bool = False) -> None:
    """Say it once a day, after five minutes of it."""
    global _blind_since
    from app.api import fleet_today_routes as F
    _last.update(ok=False, why=why, net=None)
    if F._now_min(now) < QUIET_UNTIL_MIN:
        return
    _blind_since = _blind_since or now
    if now - _blind_since >= BLIND_ALERT_S and _once("blind"):
        then = "The limit does nothing until it is, most likely for the rest of today." if lasts else \
            "The limit does nothing until this is solved, then it works again by itself."
        _page(f"The account loss limit cannot be checked: {why}. {then} Keep an eye on the account.", "warning")


def _evaluate(lim: dict, now: int) -> None:
    global _blind_since, _last
    from app.api import fleet_today_routes as F
    if _last is None or now - _last["ts"] > GAP_MAX_S:
        _blind_since = None                 # a night, or the computer slept: not five minutes in a row
    p = today_pnl(now)
    _last = {"net": p["net"], "ok": p["ok"], "why": p["why"], "ts": now, "at": F._hhmm(now)}
    minute = F._now_min(now)
    if minute >= CLOSE_MARK_MIN and p["marks"]:
        _keep_closing_marks(p["marks"])
    if not p["ok"]:
        _breach.clear()                     # "two checks in a row" starts again
        _cannot_check(now, p["why"], bool(p.get("lasts")))
        return
    loss, hit, since = -p["net"], [], now
    for k in LEVELS:
        amt = lim[k]
        if not amt or loss < amt or _fired(k, amt):
            _breach.pop(k, None)
            continue
        first, latest = _breach.get(k, (now, now))
        if now - latest > GAP_MAX_S:
            first = now
        _breach[k] = (first, now)
        if now - first >= CONFIRM_MIN_S and p["asof"] >= first + 1:     # the same old prices do not confirm themselves
            hit.append(k)
            since = min(since, first) if k != "warn" else since
    unsure: List[str] = []
    if set(hit) - {"warn"}:                 # Kite has the last word before anything is stopped or closed
        if minute < QUIET_UNTIL_MIN:        # not inside the open's burst: it is asked at the first check after it
            hit = [k for k in hit if k == "warn"]
        else:
            net, unsure = _kite_net(p, since)
            if not unsure and _last:        # (None: the limit was switched off meanwhile)
                _last["net"] = net
            wanted, hit = hit, [k for k in hit if k == "warn" or -net >= lim[k]]
            if len(hit) < len(wanted):      # its breach stays noted, so the next check asks again
                _audit(f"loss ₹{loss:,.0f}, by Kite's quote ₹{-net:,.0f}: {[k for k in wanted if k not in hit]} not acted on"
                       + (f"; no price for {unsure}" if unsure else ""))
            else:
                unsure = []                 # the loss is certain without them
            if set(hit) - {"warn"}:
                loss = -net
    if unsure:
        _cannot_check(now, f"Kite shows no price for {', '.join(unsure[:3])}")
    else:
        _blind_since = None
    if not hit:
        return
    today = _today().isoformat()
    with _lock:                             # on disk before anything is done: a restart never repeats it
        hit = [k for k in hit if _S["limits"].get(k) == lim[k]]     # not one that was changed or switched off while this check ran
        if not hit:
            return
        if set(hit) - {"warn"}:
            stop_new_trades("loss")
        if _S["fired"].get("day") != today:
            _S["fired"] = {"day": today, "levels": {}}
        for k in hit:
            _S["fired"]["levels"][k] = lim[k]
            _breach.pop(k, None)
        _save("fired")
    _act(hit[-1], loss, lim)


def _act(level: str, loss: float, lim: dict) -> None:
    head = f"Account loss limit: LIVE trades are down ₹{loss:,.0f} today."
    if level == "warn":
        _page(f"{head} You asked to be warned at ₹{lim['warn']:,.0f}. Nothing was stopped.", "warning")
        return
    if level == "stop":
        _page(f"{head} No new LIVE trades today (your limit is ₹{lim['stop']:,.0f}). Open trades keep their "
              f"stops and exits. You can allow new trades again on the Dashboard.")
        return
    try:
        start_close_all("loss")
    except Exception as e:                  # its last step is the start of the run: nothing is running
        _audit(f"close everything could not be started: {e!r}")
        with _lock:                         # not done: the next two checks try again
            _S["fired"]["levels"].pop("close", None)
            if (_S["job"] or {}).get("state") == "running" and not _job_on:
                _S["job"] = None
            _save("fired", "job")
        if _once("close_failed", int(MH._now_ist().timestamp()) // 600):       # again every ten minutes at most
            _page(f"{head} Closing every LIVE position (your limit is ₹{lim['close']:,.0f}) could NOT be started. It is tried "
                  f"again in about two minutes. Check Kite now, and press KILL on each strategy.")
        return
    _page(f"{head} Closing every LIVE position now (your limit is ₹{lim['close']:,.0f}). No new LIVE trades "
          f"today, and each strategy is switched to PAPER once it is flat.")


# ── 3. close everything ────────────────────────────────────────────────

def _targets() -> List[dict]:
    """What "close everything" will act on: every strategy the KILL button accepts,
    plus any other one that still holds LIVE legs (the KILL cannot close those;
    they are listed so nobody believes they were closed)."""
    from app.execution import kill_switch as KS
    from app.api import fleet_today_routes as F
    elig = KS.eligibility()
    now = int(MH._now_ist().timestamp())
    try:
        legs, bad = _live_legs()
    except Exception as e:
        legs, bad = [], [repr(e)]
    if bad:
        _audit(f"open legs not read for the close list: {bad[:3]}")
    held: Dict[str, List[dict]] = {}
    for sid, l in legs:
        if l["open"]:
            held.setdefault(sid, []).append(l)
    out = []
    for sid in list(elig) + [s for s in held if s not in elig]:
        can = bool((elig.get(sid) or {}).get("eligible"))
        mine = held.get(sid, [])
        if not can and not mine:
            continue
        pnl, rows = 0.0, []
        for l in mine:
            px = F._mark(l["symbol"], now)[0]
            if px is None or l["entry"] is None:
                pnl = None
            elif pnl is not None:
                pnl += (float(px) - float(l["entry"])) * int(l["qty"] or 0) * (-1 if l["short"] else 1)
            rows.append({"symbol": l["symbol"], "side": "SELL" if l["short"] else "BUY", "qty": l["qty"]})
        out.append({"id": sid, "can_close": can, "legs": rows, "known": not bad,
                    "pnl": None if pnl is None else round(pnl, 2)})
    return sorted(out, key=lambda t: -len(t["legs"]))      # open positions first, flat strategies last


def _row(job: dict, sid: str, **kw) -> None:
    with _lock:
        for r in job["rows"]:
            if r["id"] == sid:
                r.update(kw)
        _save("job")


def _held(sid: str) -> Optional[int]:
    """The strategy's open LIVE legs in the trade book. None = it cannot be read."""
    try:
        legs, bad = _live_legs([sid])
    except Exception as e:
        legs, bad = [], [repr(e)]
    if bad:
        _audit(f"open legs of {sid} not read: {bad[:3]}")
        return None
    return sum(1 for _, l in legs if l["open"])


def _held_after_kill(sid: str) -> Optional[int]:
    for i in range(BOOK_TRIES):
        n = _held(sid)
        if n == 0 or i == BOOK_TRIES - 1:
            break
        _sleep(1)
    return n


def _left_text(sid: str, r: dict) -> str:
    from app.execution import kill_check as KC, kill_switch as KS
    n, names = r.get("remaining"), KC.open_text(sid)
    done = "" if names else KC.closed_text(sid)
    legs = "Could not check what is left" if n is None or n < 0 else f"{n} still open"
    legs += f" ({names})" if names else ""
    if r.get("not_running"):
        by = " by the app's own records: compare with Kite first" if names else ""
        return f"{legs}{by}. {KS.NOT_RUNNING}"
    if done:
        return done
    if r.get("ok"):                         # its KILL found nothing more to close
        return f"{legs} in the app's records. Check Kite, and close it there. {KC.STOP_TOO}"
    return f"{legs}. Check Kite, then press KILL on this strategy."


def _close_one(job: dict, t: dict, started: float) -> None:
    sid = t["id"]
    try:
        from app.execution import kill_check as KC, kill_switch as KS
        if not t["can_close"]:
            _row(job, sid, state="still_open", detail="Not in LIVE mode, so the app cannot close it here. "
                 f"Set it to LIVE and press KILL, or close it in Kite. {KC.STOP_TOO}")
            return
        _row(job, sid, state="closing")
        r = KS.kill(sid)
        if r.get("error") in ("IN_FLIGHT", "NOT_LIVE"):      # somebody pressed KILL on its card a moment ago: what that one says counts
            t0 = time.monotonic()
            while KS._LOCKS[sid].locked() and time.monotonic() - t0 < OTHER_KILL_WAIT_S:
                _sleep(1)
            r = KS.report(sid, started) or ({"remaining": -1} if r["error"] == "IN_FLIGHT" else r)
            if r.get("error") == "NOT_LIVE":    # switched to PAPER since, by hand or by the watch of an older KILL: the broker says what is left
                there = KC.left(sid)
                r = {**r, "left": there["left"], "checked": there["known"]}
        had = bool(t["legs"]) or not t["known"] or bool(r.get("held"))
        if r.get("ok") or r.get("left") or r.get("error") in ("NOT_LIVE", "UNKNOWN_STRATEGY"):      # already closed on its card / not started: the book knows
            n = _held_after_kill(sid)
            if n != 0:
                _row(job, sid, state="still_open", detail=_left_text(sid, {"ok": True, "remaining": n}))
            elif r.get("left"):
                _row(job, sid, state="still_open", detail=" ".join(r["left"]))
            else:
                _row(job, sid, state="closed" if had else "nothing_open", unchecked=r.get("checked") is False, waits=bool(r.get("mode_waits")),      # ── SETTINGS_KEPT_20270102 ──
                     detail=" ".join(x for x in (
                         "" if r.get("error") or r.get("mode_flipped") else f"Flat. {KS.PAPER_LATER}" if r.get("mode_waits") else      # ── SETTINGS_KEPT_20270102 ──
                         "Flat, but still in LIVE mode. Switch it to PAPER in Settings.",
                         KC.NOT_CHECKED if r.get("checked") is False else "") if x))
        elif r.get("error"):
            _row(job, sid, state="still_open", detail="Closing failed. Check Kite, then press KILL on this strategy.")
        else:
            _row(job, sid, state="still_open", detail=_left_text(sid, r), watching=bool(r.get("watching")),
                 beyond_book=_held(sid) == 0)     # KILL sees something the book does not have: see _by_now
    except Exception as e:                  # this one failed; the others go on
        _audit(f"close everything: {sid} failed {e!r}")
        _row(job, sid, state="still_open", detail="Closing failed. Check Kite, then press KILL on this strategy.")


def _read_book_again(job: dict) -> bool:
    """The whole book once more before the result is said: a leg that is still open, of whatever
    strategy, is named. So is what the broker still has of a strategy that was not on the list
    (set to PAPER while its order was on its way). False = the book cannot be read."""
    from app.execution import kill_check as KC
    for sid in sorted(set(KC.traded_today()) - {r["id"] for r in job["rows"]}):
        texts = KC.left(sid)["left"]
        if texts:
            with _lock:
                job["rows"].append({"id": sid, "legs": 0, "state": "still_open", "detail": " ".join(texts)})
    try:
        legs, bad = _live_legs()
    except Exception as e:
        legs, bad = [], [repr(e)]
    if bad:
        _audit(f"close everything: the last look at the book failed: {bad[:3]}")
    left: Dict[str, int] = {}
    for sid, l in legs:
        if l["open"]:
            left[sid] = left.get(sid, 0) + 1
    with _lock:
        for sid, n in left.items():
            r = next((r for r in job["rows"] if r["id"] == sid), None)
            if r is None:
                r = {"id": sid, "legs": n, "state": "", "detail": ""}
                job["rows"].append(r)
            if r["state"] != "still_open":
                r.update(state="still_open", detail=_left_text(sid, {"ok": True, "remaining": n}))
    return not bad


def _run_close(job: dict, targets: List[dict]) -> None:
    global _job_on
    known, started = False, time.monotonic()
    try:
        with ThreadPoolExecutor(max_workers=CLOSE_AT_ONCE, thread_name_prefix="close-all") as pool:
            list(pool.map(lambda t: _close_one(job, t, started), targets))
        known = _read_book_again(job)
    except Exception as e:                  # the message below still goes out: "could not read"
        _audit(f"close everything: {e!r}")
    finally:
        with _lock:
            job.update(state="done", ended=MH._now_ist().strftime("%H:%M"), known=known)     # known: the page says it too
            _save("job")
            _job_on = False
    names = lambda st: ", ".join(_name(r["id"]) for r in job["rows"] if r["state"] == st)
    left, done = names("still_open"), names("closed")
    unsure = ", ".join(_name(r["id"]) for r in job["rows"] if r.get("unchecked"))
    msg = "Close everything: " + (f"closed {done}. " if done else "") + \
        (f"STILL OPEN: {left}. Check Kite now." if left else "No LIVE position is left open." if known
         else "The app could not read its open positions at the end. Check Kite now.") + \
        (f" Not checked at the broker: {unsure}. Look there yourself." if unsure else "")
    if left or not known or job["by"] == "loss":
        _page(msg, "error" if left or not known else "info")
    else:
        _audit(msg)
        _bell("CLOSE_ALL", msg, "info")


def start_close_all(by: str = "button") -> bool:
    """Set "no new trades today" and start closing in the background. False =
    a run is already going; it is not started twice."""
    global _job_on
    with _lock:
        _load()
        if _job_on:
            return False
        _job_on = True
    try:
        stop_new_trades(by)
        targets = _targets()
        now = MH._now_ist()
        job = {"day": now.date().isoformat(), "at": now.strftime("%H:%M"), "by": by, "state": "running", "ended": None,
               "rows": [{"id": t["id"], "legs": len(t["legs"]), "state": "waiting", "detail": ""} for t in targets]}
        with _lock:
            _S["job"] = job
            _save("job")
        _audit(f"close everything started by {_BY.get(by, by)}: {[t['id'] for t in targets]}")
        threading.Thread(target=_run_close, args=(job, targets), name="close-everything", daemon=True).start()
        return True
    except Exception:
        with _lock:
            _job_on = False
        raise


# ── what the screens read ──────────────────────────────────────────────

def _by_now(r: dict) -> dict:
    """What has become of a strategy that was left open (a KILL that was waiting for a fill, KILL on its card, closed in
    Kite and booked, an app restart in the middle), or closed without a look at the broker: what changes in its row.
    Neither the mode nor an empty book is the last word: the broker is asked, and what is left there is named."""
    from app.execution import kill_check as KC, kill_switch as KS
    sid, ended = r["id"], r["state"] in ("closed", "nothing_open")
    if KS._mode(sid) in (*KS.LIVE_MODES, KS.UNREAD) or _held(sid) != 0:      # ── SETTINGS_KEPT_20270102 ── UNREAD: nobody knows it at this moment
        return {}
    # the page asks every few seconds, the broker is not; and Angel One could not say it a second time either
    if time.monotonic() - _look.get(sid, -1e9) < LOOK_EVERY_S or (ended and not KC.can_ask(sid)):
        return {}
    _look[sid] = time.monotonic()
    if r.get("beyond_book") and sid in KS._VERIFIERS and KS._verify(sid) != 0:
        return {}
    now = KC.left(sid, once=True)
    if now["left"]:
        return {"state": "still_open", "detail": " ".join(now["left"]), "unchecked": False}
    if _held(sid) != 0:                     # the book last: a row written meanwhile is seen
        return {}
    return {"state": r["state"] if ended else "closed", "unchecked": not now["known"], "detail": "" if now["known"] else KC.NOT_CHECKED}


def _job_view(j: Optional[dict], real: Optional[dict]) -> Optional[dict]:
    """The run as the page shows it (j is a copy of real). Called without the lock: it may read the book."""
    for r in (j or {}).get("rows", []):
        if r.get("waits"):                          # ── SETTINGS_KEPT_20270102 ── its switch to PAPER waited: done by now?
            from app.execution import kill_switch as KS
            if r["id"] not in KS._HOLD:
                r.update(waits=False, detail=r["detail"].replace(KS.PAPER_LATER, "It is not LIVE any more."))
                _row(real, r["id"], waits=False, detail=r["detail"])
        if r["state"] in ("still_open", "unknown") or r.get("unchecked"):
            try:
                new = {k: v for k, v in _by_now(r).items() if r.get(k) != v}
                if new:
                    r.update(new)
                    _row(real, r["id"], **new)       # kept: a row that is closed is not read again at every look
            except Exception as e:
                _audit(f"{r['id']}: not known whether it is closed by now: {e!r}")
    return j


def status() -> dict:
    with _lock:
        _load()
        st = _S["state"] if _active(_S["state"]) else None
        fired = _S["fired"] if _S["fired"].get("day") == _today().isoformat() else {}
        real = _S["job"] if (_S["job"] or {}).get("day") == _today().isoformat() else None
        j = json.loads(json.dumps(real))
        out = {"ok": True, "stopped": bool(st),
                "text": f"No new trades today, {_state_text(st)}" if st else None,
                "by": st["by"] if st else None, "at": st["at"] if st else None,
                "limits": dict(_S["limits"]), "fired": sorted((fired.get("levels") or {})),
                "today": dict(_last) if _last and any(_S["limits"].values()) else None,
                "closing": _job_on}
    return {**out, "job": _job_view(j, real)}      # every opening order needs the lock: no reading under it


def closing() -> bool:
    return _job_on


def close_list() -> dict:
    """The strategies, legs and open P&L the Stop dialog shows before closing. known False = the open
    positions could not be read, so an empty list does not mean that nothing is open."""
    rows = _targets()
    try:
        known = all(t["known"] for t in rows) if rows else not _live_legs()[1]
    except Exception:
        known = False
    return {"ok": True, "rows": rows, "known": known, "running": _job_on}


def _reset_for_tests(path: Optional[Path] = None) -> None:
    """A new process: memory empty, the file (if any) read again."""
    global _S, _loaded, _unread, _blind_since, _last, _kite_asked, _job_on, STATE_PATH
    with _lock:
        if path is not None:
            STATE_PATH = Path(path)
        _S, _loaded, _unread, _blind_since, _last, _kite_asked, _job_on = _blank(), False, False, None, None, 0, False
        _breach.clear()
        _look.clear()
        _unsaved.clear()
        _kite_close.clear()
        _said.clear()
