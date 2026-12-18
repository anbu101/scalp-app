# backend/app/risk/gap_risk.py — ── GAP_RISK_20261218 ── (TD-289)
#
# The evening gap-risk line. The positional strategies hold sold options overnight behind a far wing. An
# overnight gap of 1,000 to 1,500 NIFTY points jumps past every stop, so what the account loses is whatever
# the wings leave. At 15:20 IST on a trading day this reads every LIVE leg still open that will be carried
# tonight, across all strategies, and works out what the account loses or gains if NIFTY opens that far away,
# up or down.
#
#   what_if()      pure: legs + NIFTY + moves -> the P&L change of each move, per strategy and in total
#   collect()      this machine's open legs (the Fleet feed's reader), their last prices and NIFTY
#   line()         the message
#   send()         one line to the Fleet Monitor from a machine that carries LIVE legs, and a Telegram message
#                  on an ADMIN licence only. A standard user's machine shows nothing: no Telegram, no bell.
#   evening_job()  15:20 Mon–Fri, trading days, once a day
#
# VALUATION. Each option is worth its intrinsic value after the move, against its last price now. Time value
# and the spreads of a gap open are left out, so a real open can be somewhat worse. NIFTY options only: a leg
# on another index is named, not valued. Read-only: no order, no strategy state. Never raises to the scheduler.
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

IST = timezone(timedelta(hours=5, minutes=30))
JOB_TIME = (15, 20)
TITLE = "Gap risk tonight"
UNDERLYING = "NIFTY"
DEFAULTS = {"enabled": True, "telegram": True, "moves": [1000, 1500], "limit": 0}
MOVE_MIN, MOVE_MAX, MOVES_MAX = 100, 5000, 3
LOT = 65
# Strategies that square off the same day whatever their settings say (checked in config/strategy_loader.py).
INTRADAY = ("TSG_V1", "TSG_V2", "IC_V1")

_SYM = re.compile(r"^([A-Z]+?)(\d{2})([A-Z]{3}|[1-9OND]\d{2})(\d+(?:\.\d+)?)(CE|PE)$")
_WEEK_MONTH = {**{str(i): i for i in range(1, 10)}, "O": 10, "N": 11, "D": 12}


def _audit(msg: str) -> None:
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(msg)
    except Exception:
        pass


def is_admin() -> bool:
    """The licence decides, and an unreadable licence is not an admin."""
    try:
        from app.license import license_state
        return license_state.ui_level() == "admin"
    except Exception:
        return False


def _dir() -> Path:
    from app.utils.app_paths import APP_HOME
    return Path(APP_HOME) / "risk"


def name(sid: str) -> str:
    try:
        from app.config.strategy_display import codename
        return str(codename(sid) or sid)
    except Exception:
        return str(sid)


# ───────────────────────────── settings ─────────────────────────────
def clean_moves(v) -> List[int]:
    """1 to 3 gap sizes in NIFTY points, smallest first; anything unusable falls back to the default."""
    out: List[int] = []
    for x in (v if isinstance(v, (list, tuple)) else str(v or "").replace(";", ",").split(",")):
        try:
            n = int(round(float(str(x).strip())))
        except Exception:
            continue
        if MOVE_MIN <= n <= MOVE_MAX and n not in out:
            out.append(n)
    return sorted(out)[:MOVES_MAX] or list(DEFAULTS["moves"])


def clean_settings(d) -> dict:
    d = d if isinstance(d, dict) else {}
    try:
        limit = max(0.0, float(d.get("limit") or 0))
    except Exception:
        limit = 0.0
    return {"enabled": bool(d.get("enabled", DEFAULTS["enabled"])),
            "telegram": bool(d.get("telegram", DEFAULTS["telegram"])),
            "moves": clean_moves(d.get("moves", DEFAULTS["moves"])),
            "limit": round(min(limit, 1e9), 0)}


def load_settings() -> dict:
    try:
        p = _dir() / "gap_risk.json"
        return clean_settings(json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {})
    except Exception:
        return clean_settings({})


def save_settings(d) -> dict:
    st = clean_settings({**load_settings(), **(d if isinstance(d, dict) else {})})
    p = _dir() / "gap_risk.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1), encoding="utf-8")
    tmp.replace(p)
    return st


def last_sent() -> Optional[dict]:
    try:
        p = _dir() / "gap_risk_last.json"
        d = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def _save_last(d: dict) -> None:
    try:
        p = _dir() / "gap_risk_last.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, default=str), encoding="utf-8")
        tmp.replace(p)
    except Exception as e:
        _audit(f"[GAP_RISK][WARN] could not note today's line: {e!r}")


# ───────────────────────────── pure core ─────────────────────────────
def parse_symbol(sym) -> Optional[dict]:
    """NIFTY26D1525850CE / NIFTY2690124000CE (weekly) / NIFTY26DEC25850CE (monthly) ->
    {"underlying", "strike", "type", "expiry"}; expiry is a date for a weekly code, None for a monthly one."""
    m = _SYM.match(str(sym or "").replace(" ", "").upper())
    if not m:
        return None
    und, yy, code, strike, typ = m.groups()
    exp = None
    if code[0] in _WEEK_MONTH and code[1:].isdigit():
        try:
            exp = date(2000 + int(yy), _WEEK_MONTH[code[0]], int(code[1:]))
        except ValueError:
            return None
    return {"underlying": und, "strike": float(strike), "type": typ, "expiry": exp}


def carries(sid: str, cfg: Optional[dict]) -> bool:
    """Whether a leg of this strategy that is still open at 15:20 stays open overnight. A strategy this does
    not know counts as carrying: better a leg named that closes later than a carried one left out."""
    c = cfg if isinstance(cfg, dict) else {}
    s = str(sid or "").upper()
    if s in INTRADAY:
        return False
    if s in ("IC_V2", "IC_V4"):
        return str(c.get("exit_mode") or "NEXT_OPEN").upper() != "EOD"
    if s in ("TMA_V1", "TMA_V2"):
        return str(c.get("trade_mode") or "POSITIONAL").upper() != "INTRADAY"
    if s == "VET_V1":
        return not bool(c.get("eod_square"))
    return True


def intrinsic(typ: str, strike: float, spot: float) -> float:
    return max(spot - strike, 0.0) if typ == "CE" else max(strike - spot, 0.0)


def what_if(legs: List[dict], spot: float, moves: List[int]) -> List[dict]:
    """Each leg {"strategy_id", "type", "strike", "short", "qty", "px"} revalued at its intrinsic value with NIFTY
    at spot + move. -> [{"move", "total", "by_strategy"}], the up moves first, then the down moves. A loss is
    negative."""
    out = []
    for m in [int(x) for x in moves] + [-int(x) for x in moves]:
        by: Dict[str, float] = {}
        for lg in legs:
            chg = (intrinsic(lg["type"], float(lg["strike"]), float(spot) + m) - float(lg["px"])) * int(lg["qty"])
            by[lg["strategy_id"]] = by.get(lg["strategy_id"], 0.0) + (-chg if lg["short"] else chg)
        out.append({"move": m, "total": round(sum(by.values()), 2), "by_strategy": {k: round(v, 2) for k, v in by.items()}})
    return out


# ───────────────────────────── this machine ─────────────────────────────
def _read_legs(now: int) -> List[Tuple[str, Optional[List[dict]], Optional[str]]]:
    """Every strategy's legs as the Fleet feed reads them: [(strategy, legs or None, error or None)]."""
    from app.api import fleet_today_routes as F
    warns: List[str] = []
    try:
        F._load_db_marks()
    except Exception:
        pass
    read: List[Tuple[str, Optional[List[dict]], Optional[str]]] = []
    for sid in F.FLEET_IDS:
        try:
            read.append((sid, F._legs_for(sid, warns), None))
        except Exception as e:
            read.append((sid, None, type(e).__name__))
    try:
        F._rest_fill([l for _, ls, _e in read if ls for l in ls], int(now))
    except Exception:
        pass
    return read


def _mark(symbol: str, now: float) -> Optional[float]:
    from app.api import fleet_today_routes as F
    px = F._mark(symbol, int(now))[0]
    return float(px) if px is not None and float(px) > 0 else None


def _spot() -> Optional[float]:
    try:
        from app.marketdata.market_indices_state import MarketIndicesState
        v = (MarketIndicesState.snapshot().get(UNDERLYING) or {}).get("ltp")
        if v and float(v) > 0:
            return float(v)
    except Exception:
        pass
    try:
        from app.api.zerodha_routes import zerodha_manager
        kite = zerodha_manager.get_data_kite() or zerodha_manager.get_trade_kite()
        if kite is not None:
            v = ((kite.quote(["NSE:NIFTY 50"]) or {}).get("NSE:NIFTY 50") or {}).get("last_price")
            if v and float(v) > 0:
                return float(v)
    except Exception:
        pass
    return None


# ── GAP_RISK_MONTHLY_20261218 ── the expiry day of a contract, from the exchange's contract list the app keeps
# (~/.scalp-app/state/instruments.csv, refreshed daily). A contract of the month's last week is named by month
# (NIFTY26DEC25800CE): its name has no day, so without this it was counted as carried on its own expiry day.
_LISTED: dict = {"key": None, "map": {}}


def _listed_expiry(symbol: str) -> Optional[date]:
    """Expiry day of a NIFTY option as the exchange lists it; None when the list or the contract is not there."""
    try:
        import csv
        from app.fetcher.zerodha_instruments import INSTRUMENTS_PATH
        p = Path(INSTRUMENTS_PATH)
        key = (str(p), p.stat().st_mtime)
        if _LISTED["key"] != key:
            m = {}
            with open(p, newline="", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    if r.get("name") == UNDERLYING and r.get("instrument_type") in ("CE", "PE"):
                        try:
                            m[r["tradingsymbol"]] = date.fromisoformat(str(r.get("expiry") or "")[:10])
                        except Exception:
                            continue
            _LISTED.update(key=key, map=m)
        return _LISTED["map"].get(symbol)
    except Exception:
        return None


def _cfg(sid: str) -> dict:
    try:
        from app.config.strategy_loader import load_strategy_config
        return load_strategy_config(sid) or {}
    except Exception:
        return {}


def _lot(cfg: dict) -> int:
    try:
        return int(((cfg.get("quantity") or {}).get("lot_size")) or cfg.get("lot_size") or LOT) or LOT
    except Exception:
        return LOT


def collect(book: str = "LIVE", now: Optional[float] = None, *, read: Optional[Callable] = None,
            mark: Optional[Callable] = None, spot: Optional[Callable] = None, cfg_for: Optional[Callable] = None,
            settings: Optional[dict] = None, expiry_of: Optional[Callable] = None) -> dict:
    """The open legs of one book that will be carried tonight, and what a gap does to them. Never raises."""
    expiry_of = expiry_of or _listed_expiry          # ── GAP_RISK_MONTHLY_20261218 ──
    t = float(now or time.time())
    book = "PAPER" if str(book or "").upper() == "PAPER" else "LIVE"
    st = clean_settings(settings) if settings is not None else load_settings()
    today = datetime.fromtimestamp(t, IST).date()
    out = {"ok": False, "book": book, "ts": int(t), "spot": None, "moves": st["moves"], "limit": st["limit"],
           "over": False, "scenarios": [], "worst": None, "strategies": [], "legs": [], "skipped": [],
           "approx": 0, "notes": []}
    try:
        rows = (read or _read_legs)(int(t))
    except Exception as e:
        out["error"] = f"the positions could not be read ({type(e).__name__})"
        return out
    mark, cfg_for = mark or _mark, cfg_for or _cfg
    legs: List[dict] = []
    strat: Dict[str, dict] = {}
    for row in rows:
        sid, ls, err = (tuple(row) + (None,))[:3]
        if ls is None:
            out["notes"].append(f"{name(sid)}: positions could not be read ({err or 'error'}); not counted")
            continue
        mine = [l for l in ls if l.get("open") and l.get("book") == book and int(l.get("qty") or 0) > 0]
        if not mine:
            continue
        cfg = cfg_for(sid) or {}
        if not carries(sid, cfg):
            out["notes"].append(f"{name(sid)}: closes before the end of day; left out")
            continue
        for l in mine:
            sym = str(l.get("symbol") or "")
            p = parse_symbol(sym)
            if not p or p["underlying"] != UNDERLYING:
                out["skipped"].append({"strategy_id": sid, "symbol": sym, "why": "not a NIFTY option"})
                continue
            try:                                     # ── GAP_RISK_MONTHLY_20261218 ── the listed day first, the day in the name next
                ex = expiry_of(sym) or p["expiry"]
            except Exception:
                ex = p["expiry"]
            if ex is not None and ex <= today:
                out["skipped"].append({"strategy_id": sid, "symbol": sym, "why": "expires today"})
                continue
            try:
                px = mark(sym, t)
            except Exception:
                px = None
            approx = px is None
            if approx:
                try:
                    px = float(l.get("entry"))
                except Exception:
                    out["skipped"].append({"strategy_id": sid, "symbol": sym, "why": "no price"})
                    continue
            qty = int(l.get("qty") or 0)
            legs.append({"strategy_id": sid, "symbol": sym, "type": p["type"], "strike": p["strike"],
                         "short": bool(l.get("short")), "qty": qty, "px": round(float(px), 2), "approx": approx})
            s = strat.setdefault(sid, {"id": sid, "name": name(sid), "legs": 0, "lot": _lot(cfg), "short_ce": 0,
                                       "short_pe": 0, "long_ce": 0, "long_pe": 0})
            s["legs"] += 1
            s[("short_" if l.get("short") else "long_") + p["type"].lower()] += qty
    for s in strat.values():
        units = max(s["short_ce"], s["short_pe"]) or max(s["long_ce"], s["long_pe"])
        s["lots"] = round(units / s["lot"], 2) if s["lot"] else None
    out["legs"], out["strategies"] = legs, list(strat.values())
    out["approx"] = sum(1 for lg in legs if lg["approx"])
    if not legs:
        out["ok"] = True
        return out
    try:
        sp = (spot or _spot)()
    except Exception:
        sp = None
    if not sp or float(sp) <= 0:
        out["error"] = "NIFTY's price is not known, so the open legs could not be valued"
        return out
    out["spot"] = round(float(sp), 2)
    out["scenarios"] = what_if(legs, float(sp), st["moves"])
    w = min(out["scenarios"], key=lambda x: x["total"])
    out["worst"] = {"move": w["move"], "total": w["total"], "by_strategy": w["by_strategy"]}
    out["over"] = bool(st["limit"] > 0 and w["total"] < -st["limit"])
    out["ok"] = True
    return out


# ───────────────────────────── the message ─────────────────────────────
def _num(n: float) -> str:
    s = str(int(round(abs(n))))
    if len(s) <= 3:
        return s
    head, tail, parts = s[:-3], s[-3:], []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return ",".join(([head] if head else []) + parts + [tail])


def _rs(v: float, signed: bool = True) -> str:
    sign = ("−" if v < 0 else "+" if v > 0 else "") if signed else ""
    return f"{sign}₹{_num(v)}"


def _lots(x) -> str:
    return "" if x is None else f"{x:g} lot" + ("" if x == 1 else "s")


def line(res: dict) -> Optional[str]:
    """The evening message for a collect() result; None when nothing is carried or it could not be valued."""
    if not res.get("ok") or not res.get("legs") or not res.get("scenarios"):
        return None
    hhmm = datetime.fromtimestamp(float(res["ts"]), IST).strftime("%H:%M")
    by_move = {s["move"]: s for s in res["scenarios"]}
    moves = res["moves"]
    out = [f"{res['book']} positions at {hhmm} · NIFTY {_num(res['spot'])}",
           "Carried tonight: " + " · ".join(f"{s['name']} {_lots(s.get('lots'))}".strip() for s in res["strategies"]),
           "NIFTY opens " + " · ".join(f"{_num(m)} up: {_rs(by_move[m]['total'])}" for m in moves),
           "NIFTY opens " + " · ".join(f"{_num(m)} down: {_rs(by_move[-m]['total'])}" for m in moves)]
    w = res["worst"]
    if w["total"] < 0:
        way = "up" if w["move"] > 0 else "down"
        parts = sorted(w["by_strategy"].items(), key=lambda kv: kv[1])
        out.append(f"Worst case {_rs(w['total'])} ({_num(w['move'])} {way}): "
                   + " · ".join(f"{name(k)} {_rs(v)}" for k, v in parts))
        if res.get("over"):
            out.append(f"⚠️ Over your limit of {_rs(res['limit'], signed=False)}.")
    else:
        out.append("No loss in any of these cases.")
    out.append("Options are valued at intrinsic value after the gap; a real open can be worse.")
    if res.get("approx"):
        out.append(f"{res['approx']} leg(s) had no last price and are valued from their entry price.")
    other = [x for x in res.get("skipped") or [] if x.get("why") != "expires today"]
    if other:
        out.append("Not valued: " + ", ".join(sorted({str(x.get("symbol")) for x in other}))[:300])
    out += [n for n in res.get("notes") or [] if "could not be read" in n]
    return "\n".join(out)


def _notify(data: dict) -> None:
    from app.api.telegram_api import notify_system_alert
    notify_system_alert(data)


def _fleet(data: dict) -> None:
    from app.monitor import tap
    tap.alert("SYSTEM_ALERT", data)


def send(now: Optional[float] = None, force: bool = False, *, collect_fn: Optional[Callable] = None,
         admin: Optional[bool] = None, notify: Optional[Callable] = None, fleet: Optional[Callable] = None) -> dict:
    """Tonight's line for the LIVE book. An admin licence with Telegram on gets the Telegram message (which also
    files the line with the Fleet Monitor); every other machine files it with the Fleet Monitor only and shows
    nothing itself. Once a day unless `force`. -> the collect() result plus "sent" and "why"."""
    t = float(now or time.time())
    st = load_settings()
    day = datetime.fromtimestamp(t, IST).date().isoformat()
    if not force and (last_sent() or {}).get("day") == day:
        return {"ok": True, "sent": None, "why": "already sent today"}
    res = (collect_fn or collect)("LIVE", t)
    if not res.get("ok"):
        _audit(f"[GAP_RISK][WARN] no line: {res.get('error')}")
        return {**res, "sent": None, "why": res.get("error")}
    text = line(res)
    if not text:
        return {**res, "sent": None, "why": "nothing is carried tonight"}
    adm = is_admin() if admin is None else bool(admin)
    tg = bool(adm and st["telegram"])
    data = {"title": TITLE, "emoji": "🌙", "severity": "warning" if res["over"] else "info", "message": text,
            "personal": True}
    try:
        (notify or _notify)(data) if tg else (fleet or _fleet)(data)
    except Exception as e:
        _audit(f"[GAP_RISK][ERR] the line could not be sent: {e!r}")
        return {**res, "sent": None, "why": f"could not be sent ({type(e).__name__})"}
    _save_last({"day": day, "ts": int(t), "telegram": tg, **({"worst": res["worst"], "over": res["over"], "text": text} if adm else {})})
    _audit("[GAP_RISK] tonight's line filed" + (f": worst {_rs(res['worst']['total'])}" if adm else " with the Fleet Monitor"))
    return {**res, "sent": {"fleet": True, "telegram": tg}, "text": text}


def _trading_day(d: date) -> bool:
    try:
        from app.utils.market_hours import is_trading_day
        return bool(is_trading_day(d))
    except Exception:
        return d.weekday() < 5


def evening_job(now: Optional[float] = None) -> Optional[dict]:
    """15:20 IST, Mon–Fri. Nothing on a holiday, when switched off, or when nothing LIVE is carried."""
    try:
        t = float(now or time.time())
        if not load_settings()["enabled"] or not _trading_day(datetime.fromtimestamp(t, IST).date()):
            return None
        return send(now=t)
    except Exception as e:
        _audit(f"[GAP_RISK][ERR] evening job: {e!r}")
        return None
