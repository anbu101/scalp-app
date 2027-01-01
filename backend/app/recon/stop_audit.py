# backend/app/recon/stop_audit.py
#
# ── STOP_AUDIT_20261224 ── (TD-342) does every sold option really have its stop at Zerodha?
#
# Every 4 minutes from 09:20 to the options close, on every install, this compares the open LIVE positions with
# the GTTs that exist at Zerodha. ALERT ONLY: it never places, changes or cancels anything.
#
#   NO_STOP    a sold option of a strategy that keeps its stop at the broker has no active stop there
#   PART_STOP  its stops cover less than the position
#   LOOSE_GTT  a stop / target order is active for a contract nobody holds: if it fires, it opens a position
#   OWN_GTT    the same, but the app did not place it: one information in the bell, once ever
#
# WHO KEEPS A STOP AT THE BROKER. Only the strategies in AT_BROKER put one there for what they sell (Icarus and
# Icefield one per leg, Timberwolf one per sold leg), and only for a leg that has a stop price. The others are
# protected by the app only, by design (Tigris and Tigris 2: a rupee stop on the basket; Velvet: exits on its
# signal), and so are bought wings and a leg whose stop is switched off in Settings. They are never asked for one.
# ── SNX_BROKER_STOP_20261229 ── (TD-418) Sphinx, Beacon and Ember (BOUGHT_AT_BROKER) buy an option and put its stop there: an order that sells. Asked for from
# ENTRY_S after the buy to the end of that day; their weekend and evening trades have no stop price.
#
# TWO CHECKS IN A ROW, at least CONFIRM_S apart, before anything is said, and as many before "fixed". Then one
# alert per finding and day (told again only if it came back after a "fixed" note). Memory in a small file, so a
# restart repeats nothing.
#
# NORMAL GAPS, where a contract is left alone: ENTRY_S after an entry; FIRED_S after a stop fired (its order is
# filling); a carried Icarus / Icefield leg until CARRY_MIN minutes after its morning close (the app takes those
# stops down at 09:14 on purpose); a contract that expires today, after 15:30. A stop being replaced (cancel, then
# place) takes seconds, which the two checks cover.
#
# WHAT IT READS. One GTT list and one positions call per check, both strict (broker_truth: a list that could not
# be read is never "empty": no alert, no "fixed"), both DIRECT from Zerodha, never through the order relay. The
# positions the reconciliation read less than a minute ago are used again. The app's side is the trades tables.
from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
import threading
from contextlib import closing
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from app.execution import broker_truth as BT
from app.recon import recon_core as RC

FENCE = "STOP_AUDIT_20261224"
EVERY_MIN = 4
FROM, TO = 9 * 60 + 20, 15 * 60 + 45        # IST minutes
EXPIRY_CLOSE = 15 * 60 + 30
CONFIRM_S = 120
IN_A_ROW_S = 15 * 60                        # two sightings further apart than this are not "in a row"
ENTRY_S, FIRED_S, CARRY_MIN = 240, 300, 10
POS_REUSE_S = 60
CLOSED_S = 7 * 86400                        # ── ACCOUNT_GUARD_20261224 ── a LIVE trade closed since then is still looked after

AT_BROKER = ("IC_V1", "IC_V2", "IC_V4", "TMA_V1", "TMA_V2", "SCALP_V1")
BOUGHT_AT_BROKER = ("SNX_V1", "BB_V3", "EMC_V1")      # ── SNX_BROKER_STOP_20261229 ── ── EMBER_F_20270101 ── Ember, on both exchanges

_lock = threading.Lock()
_MEM: Dict[str, dict] = {}


# ───────────────────────────── memory ─────────────────────────────
def state_path() -> Path:
    from app.utils.app_paths import APP_HOME
    return APP_HOME / "recon" / "stop_audit.json"


def _state() -> dict:
    """{"issues": {"<group>:<contract>": …}, "own": [GTT ids already mentioned], "last": the last check}"""
    st = _MEM.get("st")
    if st is None:
        st = {"v": 1, "issues": {}, "own": [], "last": None}
        try:
            d = json.loads(state_path().read_text(encoding="utf-8"))
            if isinstance(d["issues"], dict) and isinstance(d["own"], list) and all(
                    {"kind", "symbol", "since", "seen", "told"} <= set(i) and isinstance(i["told"], dict)
                    for i in d["issues"].values()):
                st.update(issues=d["issues"], own=d["own"], last=d.get("last"))
        except FileNotFoundError:
            pass
        except Exception as e:
            RC._audit(f"[STOPS] the memory of earlier findings could not be read ({type(e).__name__}); starting afresh")
        st = _MEM.setdefault("st", st)      # the page may have loaded it in the same moment: one memory for both
    return st


def _save(st: dict) -> None:
    p, tmp = state_path(), None
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".stop_audit_")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(st, f)
        os.replace(tmp, p)
    except Exception as e:                  # memory still holds it: only a restart would repeat an alert
        RC._audit(f"[STOPS] findings not saved: {e!r}")
        try:
            if tmp:
                os.unlink(tmp)
        except OSError:
            pass


# ───────────────────────────── what the app holds ─────────────────────────────
def _live_legs(sids: List[str]) -> Tuple[List[Tuple[str, dict]], List[str]]:
    """Every LIVE leg, open and closed, as the dashboard reads them; and the strategies that could not be read
    (the same test as recon_core.app_book)."""
    from app.api import fleet_today_routes as F
    out, bad = [], []
    for sid in sids:
        warns: list = []
        try:
            legs = F._legs_for(sid, warns)
        except Exception as e:
            bad.append(f"{sid}: {type(e).__name__}")
            continue
        if any("live mapper" in str(w) or "trades:" in str(w) for w in warns):
            bad.append(f"{sid}: {warns[0]}"[:160])
            continue
        out += [(sid, l) for l in legs if l.get("book") == "LIVE" and l.get("symbol")]
    return out, bad


def stops_due(sids: List[str]) -> Dict[str, Dict[str, int]]:
    """{contract: {strategy: quantity}} of the open sold legs that must have a stop at the broker."""
    from app.api import fleet_today_routes as F
    out: Dict[str, Dict[str, int]] = {}
    with closing(sqlite3.connect(str(F._db_path()), timeout=30)) as c:
        for sid in sids:
            if sid not in AT_BROKER:
                continue
            tbl = F.PRIVATE_TABLES.get(sid)
            if tbl:
                q, args = (f"SELECT tradingsymbol, SUM(qty) FROM {tbl} WHERE mode='LIVE' AND status='OPEN' "
                           "AND direction='SELL' AND COALESCE(sl, 0) > 0 GROUP BY 1"), ()
            else:
                q, args = ("SELECT symbol, SUM(qty) FROM trades WHERE strategy_id=? AND exit_time IS NULL "
                           "AND trade_direction='SHORT' AND COALESCE(sl_price, 0) > 0 GROUP BY 1"), (sid,)
            try:
                rows = c.execute(q, args).fetchall()
            except sqlite3.OperationalError as e:
                if "no such table" in str(e):
                    continue
                raise
            for sym, n in rows:
                out.setdefault(str(sym), {})[sid] = int(n)
    return out


def bought_due(sids: List[str]) -> Dict[str, Dict[str, int]]:
    """── SNX_BROKER_STOP_20261229 ── The same for the options they have bought."""
    from app.api import fleet_today_routes as F
    out: Dict[str, Dict[str, int]] = {}
    with closing(sqlite3.connect(str(F._db_path()), timeout=30)) as c:
        for sid in [s for s in BOUGHT_AT_BROKER if s in sids]:
            for sym, n in c.execute("SELECT symbol, SUM(qty) FROM trades WHERE strategy_id=? AND exit_time IS NULL AND trade_direction='LONG' "
                                    "AND COALESCE(sl_price, 0) > 0 GROUP BY 1", (sid,)).fetchall():
                out.setdefault(str(sym), {})[sid] = int(n)
    return out


def _cfg(sid: str) -> dict:
    from app.config.strategy_loader import load_strategy_config
    return load_strategy_config(sid) or {}


def _carry_until(sid: str) -> int:
    """The IST minute from which a carried Icarus / Icefield leg should be gone."""
    try:
        hh, mm = str(_cfg(sid).get("next_open_time") or "09:16").split(":")[:2]
        return int(hh) * 60 + int(mm) + CARRY_MIN
    except Exception:
        return 9 * 60 + 16 + CARRY_MIN


def _expiry(symbol: str):
    from app.risk import gap_risk as GR
    return GR._listed_expiry(symbol) or (GR.parse_symbol(symbol) or {}).get("expiry")


# ───────────────────────────── what Zerodha holds ─────────────────────────────
def _executor():
    from app.execution.executor_factory import get_executor_for_broker
    return get_executor_for_broker("ZERODHA")


def _net(ex, now: int) -> Dict[str, int]:
    """Net quantity per contract; the reconciliation's own read when it is fresh."""
    ts, pos = RC._STATE.get("pos") or (0, None)
    if not (isinstance(pos, dict) and isinstance(pos.get("net"), list) and 0 <= now - ts <= POS_REUSE_S):
        pos = {"net": BT.positions_strict(ex)}
    return RC.broker_book(None, pos)


def _orders(g: dict) -> List[dict]:
    return [o for o in (g.get("orders") or []) if isinstance(o, dict)]


def _gtt_sym(g: dict) -> str:
    """The contract of a GTT, or "" when it is not a derivatives one."""
    c, o = g.get("condition") or {}, (_orders(g) or [{}])[0]
    if str(c.get("exchange") or o.get("exchange") or "") not in RC.OPTION_EXCHANGES:
        return ""
    return str(c.get("tradingsymbol") or o.get("tradingsymbol") or "")


def _buys(g: dict, side: str = "BUY") -> int:
    """How much a GTT buys back when it fires (or sells). A stop-and-target GTT fires one of its two orders."""
    q = [int(o.get("quantity") or 0) for o in _orders(g) if str(o.get("transaction_type")).upper() == side]
    return min(q) if q else 0


def _is_stop(g: dict) -> bool:
    """False for a GTT that only buys back at a target: its one trigger waits below the price it was placed at."""
    c = g.get("condition") or {}
    t = c.get("trigger_values") or []
    return not (len(t) == 1 and float(t[0]) < float(c.get("last_price") or 0))


def _is_sell_stop(g: dict) -> bool:
    """── SNX_BROKER_STOP_20261229 ── For a bought option: False for one that only sells at a target, above the price it was placed at."""
    c = g.get("condition") or {}
    t = c.get("trigger_values") or []
    return not (len(t) == 1 and float(t[0]) > float(c.get("last_price") or 0) > 0)


def _written_down() -> str:
    """The files in which the strategies keep the ids of their GTTs."""
    from app.utils.app_paths import STATE_DIR
    out = []
    for pat in ("*_gtt_kill.json", "*_session.json", "*_carry.json", "*_stop.json"):      # ── SNX_BROKER_STOP_20261229 ── _stop.json
        for p in Path(STATE_DIR).glob(pat):
            try:
                out.append(p.read_text(encoding="utf-8"))
            except Exception:
                continue
    return "\n".join(out)


def _app_made(g: dict, hist: List[dict]) -> bool:
    """The app placed it: made while the app held the contract, or its id is in the app's own files."""
    t = RC._ts(g.get("created_at"))
    if any(t is None or l["entry_ts"] - 900 <= t <= (l["exit_ts"] or t) + 60 for l in hist):
        return True
    return f'"{g.get("id")}"' in _written_down()


# ───────────────────────────── the comparison ─────────────────────────────
def judge(now: int, legs: List[Tuple[str, dict]], due: Dict[str, Dict[str, int]], gtts: List[dict],
          net: Dict[str, int], bought: Optional[Dict[str, Dict[str, int]]] = None) -> Tuple[List[dict], set, Tuple[int, int]]:
    """(findings, contracts left alone, (contracts that need a stop, of those covered)). Reads nothing at the broker."""
    m, today = RC.mod_of(now), RC.ist(now).date()
    held: Dict[str, List[Tuple[str, dict]]] = {}
    for sid, l in legs:
        if l["open"]:
            held.setdefault(l["symbol"], []).append((sid, l))
    active: Dict[str, List[dict]] = {}
    fired: Dict[str, Tuple[int, int]] = {}                   # contract -> (when, how much) of the last stop that fired
    fired_sale: Dict[str, Tuple[int, int]] = {}              # ── SNX_BROKER_STOP_20261229 ── the same for a stop that sells
    for g in gtts:
        sym, st = _gtt_sym(g), str(g.get("status") or "").lower()
        if sym and st == "active":
            active.setdefault(sym, []).append(g)
        elif sym and st == "triggered" and _buys(g):
            fired[sym] = max(fired.get(sym, (0, 0)), (RC._ts(g.get("updated_at")) or 0, _buys(g)))
        elif sym and st == "triggered" and _buys(g, "SELL"):
            fired_sale[sym] = max(fired_sale.get(sym, (0, 0)), (RC._ts(g.get("updated_at")) or 0, _buys(g, "SELL")))

    def entering(sym):
        return any(now - l["entry_ts"] < ENTRY_S for _, l in held.get(sym, []))

    def expired(sym):
        e = _expiry(sym)
        return e is not None and (e < today or (e == today and m >= EXPIRY_CLOSE))

    def carried(sym):
        return any(sid.startswith("IC_") and RC.ist(l["entry_ts"]).date() < today and m < _carry_until(sid)
                   for sid, l in held.get(sym, []))

    found, alone, need_n, ok_n = [], set(), 0, 0
    for sym, who in sorted(due.items()):
        at, fired_qty = fired.get(sym, (0, 0))
        if entering(sym) or now - at < FIRED_S or carried(sym) or (m >= EXPIRY_CLOSE and expired(sym)):
            alone.add("STOP:" + sym)
            continue
        need = min(sum(who.values()), -net.get(sym, 0))      # what Zerodha still shows as sold
        if need <= 0:
            continue
        need_n += 1
        cov = sum(_buys(g) for g in active.get(sym, []) if _is_stop(g))
        if cov >= need:
            ok_n += 1
            continue
        # "its stop fired" is only said when it can be this position's: same quantity, and after it was opened
        own = not cov and fired_qty == need and at > max((l["entry_ts"] for _, l in held.get(sym, [])), default=now)
        found.append({"key": "STOP:" + sym, "symbol": sym, "kind": "PART_STOP" if cov else "NO_STOP", "need": need,
                      "covered": cov, "who": who, "gtts": [], "app_open": True,
                      "fired": at if own else None})
    for sym, who in sorted((bought or {}).items()):          # ── SNX_BROKER_STOP_20261229 ──
        at, fired_qty = fired_sale.get(sym, (0, 0))
        since = max((l["entry_ts"] for _, l in held.get(sym, [])), default=now)
        if entering(sym) or now - at < FIRED_S or RC.ist(since).date() < today or (m >= EXPIRY_CLOSE and expired(sym)):
            alone.add("STOP:" + sym)
            continue
        need = min(sum(who.values()), net.get(sym, 0))       # what Zerodha still shows as held
        if need <= 0:
            continue
        need_n += 1
        cov = sum(_buys(g, "SELL") for g in active.get(sym, []) if _is_sell_stop(g))
        if cov >= need:
            ok_n += 1
            continue
        found.append({"key": "STOP:" + sym, "symbol": sym, "kind": "PART_STOP" if cov else "NO_STOP", "need": need, "covered": cov, "who": who, "gtts": [],
                      "app_open": True, "fired": at if not cov and fired_qty == need and at > since else None, "long": True})
    for sym, gs in sorted(active.items()):
        n, mine = net.get(sym, 0), held.get(sym, [])
        both = len({l["short"] for _, l in mine}) > 1        # sold by one, bought by another: Zerodha may show 0
        if n or both:
            # more waits there than the position needs: an order told as left behind is still there, so not "fixed"
            if both or sum(map(_buys, gs)) > max(0, -n) or sum(_buys(g, "SELL") for g in gs) > max(0, n):
                alone.add("GTT:" + sym)
            continue
        if entering(sym):
            alone.add("GTT:" + sym)
            continue
        if expired(sym):                                     # it can fire no more
            continue
        hist = [l for _, l in legs if l["symbol"] == sym]
        app = gs if mine else [g for g in gs if _app_made(g, hist)]
        base = {"symbol": sym, "need": 0, "covered": 0, "fired": None, "app_open": bool(mine)}
        if app:
            found.append({**base, "key": "GTT:" + sym, "kind": "LOOSE_GTT", "gtts": [str(g.get("id")) for g in app],
                          "who": {sid: int(l["qty"]) for sid, l in mine}})
        for g in gs:
            if g not in app:
                found.append({**base, "key": f"OWN:{g.get('id')}", "kind": "OWN_GTT", "gtts": [str(g.get("id"))], "who": {}})
    return found, alone, (need_n, ok_n)


# ───────────────────────────── the words ─────────────────────────────
def _text(f: dict) -> str:
    """Plain words for everybody; only an admin licence sees which strategy."""
    names = ""
    if f["who"] and RC.is_admin():
        from app.config.strategy_display import codename
        names = " (" + ", ".join(codename(s) for s in sorted(f["who"])) + ")"
    sym, deal = f["symbol"], "bought" if f.get("long") else "sold"      # ── SNX_BROKER_STOP_20261229 ──
    if f["kind"] == "NO_STOP":
        what = (f"its stop fired at {RC.ist(f['fired']):%H:%M}, but the position is still open"
                if f.get("fired") else "there is no active stop at Zerodha")
        return (f"Stop check: {sym}\n{f['need']} {deal}{names}, and {what}.\n"
                "Check it in Kite: place a stop or close the position.")
    if f["kind"] == "PART_STOP":
        return (f"Stop check: {sym}\n{f['need']} {deal}{names}, but the stops at Zerodha cover only {f['covered']}.\n"
                "Check it in Kite: cover the rest or close it.")
    if f["kind"] == "LOOSE_GTT":
        who = (f"The app still counts this position as open{names}, but Zerodha shows none"
               if f["app_open"] else "Nobody holds this contract")
        return (f"Stop check: {sym}\n{who}, and a stop order (GTT) for it is still active. If it fires, it opens a new position.\n"
                "Check Kite and delete the GTT if it is not needed.")
    return (f"Stop check: {sym}\nA GTT that the app did not place is active, and there is no position in this contract. "
            "If it fires, it opens one. The app leaves it alone.")


def _fixed_text(iss: dict, due: dict, net: Dict[str, int]) -> str:
    sym, sold = iss["symbol"], net.get(iss["symbol"], 0) * (1 if iss.get("long") else -1)      # ── SNX_BROKER_STOP_20261229 ── long
    if iss["kind"] == "LOOSE_GTT":
        what = "No stop order (GTT) can open a position in it any more."
    elif sold <= 0:
        what = "The position is closed."
    elif sym in due:
        what = "The position is covered by its stop again."
    else:                                   # held by a strategy without a stop at the broker, or by the user
        what = f"The position that needed the stop is closed. Zerodha still shows {sold} {'bought' if iss.get('long') else 'sold'} in this contract."
    return f"✅ Stop check: fixed\n{sym}: {what}"


def _tell(code: str, sym: str, text: str, severity: str, phone: bool = True) -> None:
    """The bell first, under its own code (notify_critical would drop the second of two findings in one check),
    then Telegram through the critical route."""
    RC._audit(f"[STOPS][{code}] " + text.replace("\n", " | "))
    try:
        from app.event_bus.inapp_events import record_alert
        record_alert(code, text, severity=severity, symbol=sym, mode="live")
        if phone:
            from app.api.telegram_api import notify_critical
            notify_critical({"severity": severity, "message": text, "mode": "LIVE"})
    except Exception as e:
        RC._audit(f"[STOPS] alert failed: {e!r}")


# ───────────────────────────── one check ─────────────────────────────
def _track(st: dict, found: List[dict], alone: set, due: dict, net: Dict[str, int], now: int) -> List[str]:
    """Two checks in a row, one alert per finding and day, one note when it is fixed. -> the codes told."""
    day, told, issues = RC.ist(now).date().isoformat(), [], st["issues"]
    seen = set()
    for f in found:
        if f["kind"] == "OWN_GTT" and f["gtts"][0] in st["own"]:
            continue
        seen.add(f["key"])
        iss = issues.setdefault(f["key"], {"told": {}, "since": now, "seen": now, "kind": f["kind"]})
        if iss["kind"] != f["kind"] or now - iss["seen"] > IN_A_ROW_S:
            iss["since"] = now
        iss.update(f, seen=now, clear=None)
        if now - iss["since"] < CONFIRM_S or iss["told"].get(f["kind"]) == day:
            continue
        if f["kind"] == "OWN_GTT":
            st["own"] = (st["own"] + f["gtts"])[-500:]
            issues.pop(f["key"])
            _tell("GTT_NOT_OURS", f["symbol"], _text(f), "info", phone=False)
        else:
            iss["told"][f["kind"]], iss["at"] = day, now
            _tell("GTT_LOOSE" if f["kind"] == "LOOSE_GTT" else "STOP_MISSING", f["symbol"], _text(f), "error")
        told.append(f["kind"])
    for key, iss in list(issues.items()):
        if key in seen:
            continue
        if not iss["told"]:
            issues.pop(key)                                  # seen once only: nothing happened
        elif key in alone:
            continue
        elif not iss.get("clear"):
            iss["clear"] = now
        elif now - iss["clear"] >= CONFIRM_S:
            issues.pop(key)
            _tell("STOP_FIXED", iss["symbol"], _fixed_text(iss, due, net), "info")
            told.append("FIXED")
    return told


def run_once(now: Optional[int] = None) -> dict:
    """One check. Never raises, never waits for another one."""
    now = RC.now_ts() if now is None else int(now)
    if not _lock.acquire(blocking=False):
        return {"ran": False, "reason": "a check is already running"}
    try:
        if not FROM <= RC.mod_of(now) < TO or not RC.trading_day(RC.ist(now).date()):
            return {"ran": False, "reason": "outside 09:20 to the options close"}
        st = _state()
        try:
            sids = RC.zerodha_strategies()
            if not sids:                                     # the licence ran out: that proves nothing "fixed"
                return {"ran": False, "reason": "no strategy on this licence trades on Zerodha"}
            legs, bad = _live_legs(sids)
            if bad:
                raise RuntimeError("the app's own trades could not be read: " + "; ".join(bad))
            # ── ACCOUNT_GUARD_20261224 ── what was closed in the last days counts as well: after "Close everything now"
            # every strategy is in PAPER and nothing is held, and that is when a stop order left behind must be found.
            if (not any(l["open"] or now - (l["exit_ts"] or 0) < CLOSED_S for _, l in legs)
                    and not st["issues"] and not RC.any_live_mode(sids)):
                return {"ran": False, "reason": "no strategy is LIVE on Zerodha, nothing is held and nothing was closed lately"}
            due, bought, ex = stops_due(sids), bought_due(sids), _executor()      # ── SNX_BROKER_STOP_20261229 ── bought
            gtts = BT.gtts_strict(ex)
            net = _net(ex, now)
            found, alone, (need, ok) = judge(now, legs, due, gtts, net, bought)
            told = _track(st, found, alone, {**due, **bought}, net, now)
            st["last"] = {"ts": now, "ok": True, "contracts": need, "covered": ok}
        except Exception as e:                               # unreadable: nothing told, nothing "fixed"
            why = "Zerodha could not be read" if isinstance(e, BT.BrokerUnreadable) else f"{type(e).__name__}: {e}"[:300]
            RC._audit(f"[STOPS] no check: {why}")
            st["last"] = {"ts": now, "ok": False, "error": why}
            _save(st)
            return {"ran": True, "ok": False, "error": why}
        _save(st)
        return {"ran": True, "ok": True, "found": found, "told": told, "contracts": need, "covered": ok}
    finally:
        _lock.release()


def view() -> dict:
    """For /api/recon/status: the last check and every finding that was told and is not fixed."""
    st = _state()
    return {"every_min": EVERY_MIN, "last": st["last"],
            "issues": [{k: i.get(k) for k in ("symbol", "kind", "need", "covered", "who", "gtts", "app_open", "fired", "at", "clear", "long")}
                       for i in list(st["issues"].values()) if i["told"]]}


def stop_audit_job() -> None:
    """APScheduler entry, every EVERY_MIN minutes, on every licence. One at a time, in the scheduler's own thread;
    each read ends by itself (Kite's client gives up after 7 seconds)."""
    try:
        run_once()
    except Exception as e:
        RC._audit(f"[STOPS] job error: {e!r}")
