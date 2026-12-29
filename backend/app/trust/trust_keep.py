# backend/app/trust/trust_keep.py
#
# ── TRUST_KEEP_20261217 ── (TD-275, phase P1 of the backtest-trust design TD-273)
# What a LIVE machine must keep each day so that live-vs-backtest slippage (S) and
# the gap (G) can be rebuilt later on the admin Mac. Light, admin licence only,
# nothing here is on the order path and nothing here can raise into a caller.
#
#   settings  ~/.scalp-app/exports/trust_config.json
#             The recorder keeps the 09:14 settings snapshot and every save, but
#             it is OFF on a VPS (RECORDER_OFF_VPS_20261215) and its database is
#             not in the nightly backup. This file holds the same two lists
#             (sessions, changes; configs stored once per hash) and IS in the
#             backup's slim copy (exports/). Written whether the recorder is on
#             or off; the recorder's own tables are not touched.
#   broker    ~/.scalp-app/slippage/raw/<YYYY-MM-DD>.json
#             Kite only returns TODAY's orders, trades and GTTs. fill_job() runs
#             every 5 min from 15:36 to 16:16 (Mon–Fri) until the day is whole:
#             it gives every stamped order its final status (slip_store.
#             fetch_fills, one orders() call per run) and saves the day book with
#             allow-listed fields only — never the client id (placed_by / user_id
#             / account_id are dropped and scrubbed from broker messages).
#             slippage/ is in the backup's slim copy.
#   prices    ~/.scalp-app/slippage/raw/prices-<YYYY-MM-DD>.json   (── SLIP_REPORT_20261229 ──)
#             The day's 1-minute candles of the BankNifty and Sensex options traded (trust_prices.save_prices).

from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

FENCE = "TRUST_KEEP_20261217"
IST = timezone(timedelta(hours=5, minutes=30))
CONFIG_MIN = 9 * 60 + 14                     # as the recorder's snapshot
CONFIG_UNTIL = 15 * 60 + 30
FILL_TIMES = tuple((15, m) for m in (36, 41, 46, 51, 56)) + tuple((16, m) for m in (1, 6, 11, 16))
RAW_KEEP_DAYS = 400
OPEN_STATES = {"OPEN", "OPEN PENDING", "TRIGGER PENDING", "VALIDATION PENDING", "PUT ORDER REQ RECEIVED",
               "MODIFY PENDING", "MODIFY VALIDATION PENDING", "CANCEL PENDING", "AMO REQ RECEIVED"}

ORDER_FIELDS = ("order_id", "exchange_order_id", "parent_order_id", "status", "status_message", "status_message_raw",
                "tradingsymbol", "exchange", "instrument_token", "transaction_type", "order_type", "product", "variety",
                "validity", "quantity", "filled_quantity", "pending_quantity", "cancelled_quantity",
                "disclosed_quantity", "price", "trigger_price", "average_price", "order_timestamp",
                "exchange_timestamp", "exchange_update_timestamp", "tag", "modified")
TRADE_FIELDS = ("trade_id", "order_id", "exchange_order_id", "tradingsymbol", "exchange", "instrument_token",
                "transaction_type", "product", "quantity", "average_price", "fill_timestamp", "order_timestamp",
                "exchange_timestamp")
GTT_FIELDS = ("id", "type", "status", "created_at", "updated_at", "expires_at")
GTT_COND_FIELDS = ("exchange", "tradingsymbol", "instrument_token", "trigger_values", "last_price")
GTT_ORDER_FIELDS = ("exchange", "tradingsymbol", "transaction_type", "quantity", "price", "order_type", "product")
GTT_RESULT_FIELDS = ("timestamp", "triggered_at")
GTT_ORDER_RESULT_FIELDS = ("order_id", "status", "rejection_reason")
ID_KEYS = ("placed_by", "user_id", "account_id")          # the client id; never stored

_CFG_LOCK = threading.Lock()
_CFG_THREADS: list = []
_DONE: dict = {}                              # day -> True once that day's book is whole
_SAID: dict = {}


def _audit(msg: str) -> None:
    try:
        from app.event_bus.audit_logger import write_audit_log
        write_audit_log(f"[TRUST] {msg}")
    except Exception:
        pass


def is_admin() -> bool:
    try:
        from app.license import license_state
        return license_state.ui_level() == "admin"
    except Exception:
        return False


def _home() -> Path:
    from app.utils.app_paths import APP_HOME
    return Path(APP_HOME)


def config_path() -> Path:
    return _home() / "exports" / "trust_config.json"


def raw_dir() -> Path:
    return _home() / "slippage" / "raw"


def _version() -> Optional[str]:
    try:
        from app.license.version_check import _read_current_version
        return _read_current_version()
    except Exception:
        return None


def _is_trading_day(d: date) -> bool:
    try:
        from app.utils.market_hours import is_trading_day
        return bool(is_trading_day(d))
    except Exception:
        return d.weekday() < 5


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, sort_keys=True, default=str, separators=(",", ":"))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


# ─────────────────────────────────────────────────────────────────────
# settings: the 09:14 snapshot and every save
# ─────────────────────────────────────────────────────────────────────
def _blob(cfg) -> tuple:
    import hashlib
    blob = json.dumps(cfg or {}, sort_keys=True, default=str)
    return json.loads(blob), hashlib.sha256(blob.encode()).hexdigest()[:16]     # the recorder's hash


def _load() -> dict:
    p = config_path()
    empty = {"fence": FENCE, "version": 1, "configs": {}, "sessions": [], "changes": []}
    if not p.exists():
        return empty
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        if (isinstance(d, dict) and isinstance(d.get("configs"), dict) and isinstance(d.get("sessions"), list)
                and isinstance(d.get("changes"), list)):
            return d
        raise ValueError("not a trust_config file")
    except Exception as e:                    # never lose it: set the unreadable file aside, start a new one
        aside = p.with_name(f"trust_config.unreadable-{int(time.time())}.json")
        try:
            os.replace(p, aside)
            _audit(f"trust_config.json could not be read ({type(e).__name__}); kept as {aside.name}, a new one starts")
        except Exception:
            pass
        return empty


def _last_hash(d: dict, sid: str) -> Optional[str]:
    """The config last seen for a strategy: the later of its last save and its last 09:14 snapshot."""
    best = (-1, None)
    for r in d["changes"]:
        if r.get("strategy_id") == sid and int(r.get("ts") or 0) >= best[0]:
            best = (int(r.get("ts") or 0), r.get("config_hash"))
    for r in d["sessions"]:
        if r.get("strategy_id") == sid and int(r.get("captured_at") or 0) > best[0]:
            best = (int(r.get("captured_at") or 0), r.get("config_hash"))
    return best[1]


def capture_session(now: Optional[int] = None) -> int:
    """Today's settings + mode of every licensed strategy, once per trading day. Rows written."""
    if not is_admin():
        return 0
    now = int(now or time.time())
    day = datetime.fromtimestamp(now, IST).date()
    if not _is_trading_day(day):
        return 0
    from app.strategy.strategy_registry import STRATEGIES
    from app.license import license_state
    from app.config.strategy_loader import load_strategy_config_ex
    from app.risk.execution_modes import normalize
    with _CFG_LOCK:
        if any(r.get("day") == day.isoformat() for r in _load()["sessions"]):
            return 0
    ver = _version()
    rows = []                                 # read every config BEFORE taking the lock: a load can seed a
    for sid in STRATEGIES:                    # missing file, whose save comes back here through the hook
        try:
            if not license_state.license_allows_strategy(sid):
                continue
            cfg, degraded = load_strategy_config_ex(sid)
            cfg, h = _blob(cfg or {})
            rows.append((sid, cfg, h, normalize(cfg.get("trade_execution_mode")), 1 if degraded else 0))
        except Exception as e:
            _audit(f"settings of {sid} not captured: {type(e).__name__}: {e}")
    wait_for_changes()
    with _CFG_LOCK:
        d = _load()
        if any(r.get("day") == day.isoformat() for r in d["sessions"]):
            return 0
        for sid, cfg, h, mode, degraded in rows:
            d["configs"].setdefault(h, cfg)
            d["sessions"].append({"day": day.isoformat(), "strategy_id": sid, "mode": mode, "degraded": degraded,
                                  "config_hash": h, "app_version": ver, "captured_at": now})
        if rows:
            _write_json(config_path(), d)
    return len(rows)


def record_change(strategy_id: str, cfg: dict, source: str = "save", now: Optional[int] = None) -> bool:
    """A saved config that differs from the last one seen for the strategy. Never raises."""
    try:
        if not is_admin():
            return False
        from app.risk.execution_modes import normalize
        now = int(now or time.time())
        cfg, h = _blob(cfg)
        with _CFG_LOCK:
            d = _load()
            if _last_hash(d, strategy_id) == h:
                return False
            d["configs"].setdefault(h, cfg)
            d["changes"].append({"ts": now, "strategy_id": strategy_id, "mode": normalize(cfg.get("trade_execution_mode")),
                                 "config_hash": h, "app_version": _version(), "source": source})
            _write_json(config_path(), d)
        return True
    except Exception as e:
        _audit(f"settings change of {strategy_id} not kept: {type(e).__name__}: {e}")
        return False


def record_change_async(strategy_id: str, cfg: dict) -> None:
    """The Settings-save hook: a copy of the config, written on its own short thread (a save never waits)."""
    try:
        snap = json.loads(json.dumps(cfg or {}, default=str))
        t = threading.Thread(target=record_change, args=(strategy_id, snap), kwargs={"now": int(time.time())},
                             daemon=True, name="trust-config-log")
        _CFG_THREADS[:] = [x for x in _CFG_THREADS if x.is_alive()] + [t]
        t.start()
    except Exception:
        pass


def wait_for_changes(timeout: float = 10.0) -> None:
    for t in list(_CFG_THREADS):
        if t is not threading.current_thread():
            t.join(timeout)


def config_job(now: Optional[int] = None) -> None:
    """Scheduler entry (Mon–Fri, :14 and :44 from 09:14 to 15:14). The first run of a trading day writes the
    snapshot; later runs find it and return. Never raises."""
    try:
        now = int(now or time.time())
        t = datetime.fromtimestamp(now, IST)
        if not CONFIG_MIN <= t.hour * 60 + t.minute < CONFIG_UNTIL:
            return
        n = capture_session(now)
        if n:
            _audit(f"settings of {n} strategies kept for {t.date().isoformat()} (exports/trust_config.json)")
    except Exception as e:
        _audit(f"settings capture failed: {type(e).__name__}: {e}")


# ─────────────────────────────────────────────────────────────────────
# broker: today's orders, trades and GTTs
# ─────────────────────────────────────────────────────────────────────
class Book:
    """Today's broker book: orders(), trades() and the GTT list, each read from Kite once per run
    (fetch_fills and the day book share it). A read that fails, or answers None, raises and is not
    remembered: an unreadable list is never an empty one (checklist CL-02)."""
    LISTS = ("orders", "trades", "get_gtts")

    def __init__(self, kite):
        self._kite = kite
        self._got: dict = {}

    def _once(self, name):
        if name not in self._got:
            rows = getattr(self._kite, name)()
            if rows is None:
                raise RuntimeError(f"{name}: no answer")
            self._got[name] = list(rows)
        return self._got[name]

    def __getattr__(self, name):
        if name in Book.LISTS:
            return lambda: self._once(name)
        raise AttributeError(name)


def _val(v):
    if isinstance(v, datetime):
        return v.isoformat(sep=" ")
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    if isinstance(v, (list, tuple)):
        return [_val(x) for x in v]
    return str(v)


def _pick(row, fields) -> dict:
    row = row if isinstance(row, dict) else {}
    return {k: _val(row[k]) for k in fields if k in row}


def _scrub(obj, ids):
    """The client id out of every kept text (a broker message can name the account)."""
    if isinstance(obj, dict):
        return {k: _scrub(v, ids) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_scrub(v, ids) for v in obj]
    if isinstance(obj, str):
        for i in ids:
            obj = re.sub(re.escape(i), "<hidden>", obj, flags=re.I)
        return re.sub(r"(?i)\b(account[\s:\-]+)(?=[a-z]*\d)[a-z0-9]{4,}", r"\1<hidden>", obj)
    return obj


def day_book(book: Book, now: int) -> dict:
    """The allow-listed day book. A list that could not be read is named under "errors"."""
    out = {"fence": FENCE, "day": datetime.fromtimestamp(now, IST).date().isoformat(), "fetched_at": int(now),
           "app_version": _version(), "orders": [], "trades": [], "gtts": [], "errors": {}}
    ids = set()

    def read(name):
        try:
            return list(getattr(book, name)())
        except Exception as e:
            out["errors"][name] = type(e).__name__
            return []

    orders, trades, gtts = read("orders"), read("trades"), read("get_gtts")
    for o in orders:
        ids.update(str(o.get(k)) for k in ID_KEYS if isinstance(o, dict) and o.get(k))
        out["orders"].append(_pick(o, ORDER_FIELDS))
    for t in trades:
        out["trades"].append(_pick(t, TRADE_FIELDS))
    for g in gtts:
        if not isinstance(g, dict):
            continue
        ids.update(str(g.get(k)) for k in ID_KEYS if g.get(k))
        row = _pick(g, GTT_FIELDS)
        row["condition"] = _pick(g.get("condition"), GTT_COND_FIELDS)
        row["orders"] = []
        for o in g.get("orders") or []:
            o = o if isinstance(o, dict) else {}
            leg = _pick(o, GTT_ORDER_FIELDS)
            res = o.get("result") if isinstance(o.get("result"), dict) else None
            if res is not None:
                ids.update(str(res.get(k)) for k in ID_KEYS if res.get(k))
                leg["result"] = _pick(res, GTT_RESULT_FIELDS)
                leg["result"]["order_result"] = _pick(res.get("order_result"), GTT_ORDER_RESULT_FIELDS)
            row["orders"].append(leg)
        out["gtts"].append(row)
    ids = sorted((i for i in ids if len(i) >= 4), key=len, reverse=True)
    for k in ("orders", "trades", "gtts"):
        out[k] = _scrub(out[k], ids)
    out["open_orders"] = sum(1 for o in out["orders"] if str(o.get("status") or "").upper() in OPEN_STATES)
    return out


def _count(path: Path) -> int:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return len(d.get("orders") or []) + len(d.get("trades") or [])
    except Exception:
        return -1


def save_day_book(book: Book, now: int) -> dict:
    """Writes slippage/raw/<day>.json. A day with no order and no trade writes nothing; a fetch with fewer
    orders + trades than the file already holds never replaces it."""
    b = day_book(book, now)
    n = len(b["orders"]) + len(b["trades"])
    res = {"orders": len(b["orders"]), "trades": len(b["trades"]), "gtts": len(b["gtts"]),
           "open_orders": b["open_orders"], "errors": dict(b["errors"]), "saved": False}
    if "orders" in b["errors"]:
        return res
    if n == 0:
        res["empty"] = True
        return res
    p = raw_dir() / f"{b['day']}.json"
    if p.exists() and _count(p) > n:
        res["kept_fuller"] = True
        return res
    b["complete"] = not b["errors"] and b["open_orders"] == 0
    _write_json(p, b)
    res["saved"] = True
    return res


def prune_raw(now: int) -> int:
    cut = (datetime.fromtimestamp(now, IST).date() - timedelta(days=RAW_KEEP_DAYS)).isoformat()
    n = 0
    try:
        for p in raw_dir().glob("????-??-??.json"):
            if p.stem < cut:
                p.unlink()
                n += 1
        for p in raw_dir().glob("prices-????-??-??.json"):  # ── SLIP_REPORT_20261229 ──
            if p.stem[7:] < cut:
                p.unlink()
    except Exception:
        pass
    return n


def fill_job(now: Optional[int] = None, kite=None) -> Optional[dict]:
    """── SLIP_LABEL_JOB_20261222 ── (DEF-236) Scheduler entry (FILL_TIMES, Mon–Fri): _fill_job, then the stamps
    of the last 30 days get their strategy, also when the broker could not be read. Never raises.
    (A standard licence's slip_fill_job names them itself.)"""
    res = _fill_job(now, kite)
    try:
        if is_admin():
            from app.slippage import slip_resolve
            slip_resolve.resolve_job()
    except Exception:
        pass
    return res


def _fill_job(now: Optional[int] = None, kite=None) -> Optional[dict]:
    """Never raises. Standard licence: the slippage fill fetch only,
    as before. Admin licence: fills + the day book, repeated until the day is whole."""
    try:
        if not is_admin():
            from app.slippage.slip_store import slip_fill_job
            slip_fill_job()
            return None
        now = int(now or time.time())
        day = datetime.fromtimestamp(now, IST).date().isoformat()
        if _DONE.get(day):
            return {"done": True}
        if kite is None:
            from app.recon.recon_core import trade_kite
            kite = trade_kite()
        if kite is None:
            if _SAID.get("nokite") != day:
                _SAID["nokite"] = day
                _audit("no Kite session: today's broker day book is not saved yet (tried again every 5 min to 16:16)")
            return {"error": "no Kite session"}
        from app.slippage.slip_store import fetch_fills
        book = Book(kite)
        fills = fetch_fills(book, now)
        if "error" in fills:
            return {"error": fills["error"]}
        raw = save_day_book(book, now)
        try:                                                # ── SLIP_REPORT_20261229 ── (TD-407) before the contracts expire
            from app.trust import trust_prices
            prices = trust_prices.save_prices(raw_dir(), kite, book.trades(), now)
        except Exception as e:
            prices = {"contracts": 0, "missing": 1, "error": type(e).__name__}
        whole = (not raw["errors"] and raw["open_orders"] == 0 and not fills.get("pending") and not prices["missing"]
                 and (raw["saved"] or raw.get("empty") or raw.get("kept_fuller")))
        if whole:
            _DONE.clear()
            _DONE[day] = True
            prune_raw(now)
        _audit(f"broker day book {day}: {raw['orders']} orders, {raw['trades']} trades, {raw['gtts']} GTTs"
               f"{'' if raw['saved'] else ' (nothing written)'}; fills {fills}; option prices {prices}; {'whole' if whole else 'tried again in 5 min'}")
        return {"fills": fills, "raw": raw, "done": bool(whole)}
    except Exception as e:
        _audit(f"broker day book not saved: {type(e).__name__}: {e}")
        return {"error": type(e).__name__}
