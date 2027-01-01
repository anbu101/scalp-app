# backend/app/trading/expired_settle.py
# ── EXPIRED_CARRY_SETTLE_20261021 ──
# ============================================================================
# A POSITIONAL carry is supposed to be hard-closed ON its contract's expiry
# day by the running engine (expiry_today = expiry == today). If the app was
# NOT running that day, the next boot found expiry < today, so the equality
# never matched again: the expired legs were re-adopted as a live carry,
# marked from stale prices, and never closed (2026-10-21: a friend's TMA_V2
# 22800PE/21700PE spread, expiry 2026-10-19 — app off on expiry Monday).
#
# The exchange already settled those contracts. This module mirrors that at
# boot, BEFORE adoption: every OPEN leg whose expiry is strictly before today
# (IST) is closed at its FINAL SETTLEMENT — intrinsic value against the
# NIFTY 50 official close on the expiry date (NSE index-option settlement):
#     CE: max(0, close − strike)      PE: max(0, strike − close)
# No orders are placed in either mode (the contract no longer trades; for a
# LIVE book the broker has already settled it). exit_reason = "EXPIRED",
# exit_ts = 15:30 IST on the expiry day.
#
# If the settlement close cannot be fetched, the legs are marked STALE
# (never adopted, never priced by invention) and the user is alerted to
# review — the existing "never invent an exit" doctrine.
#
# ── CAS_DEC2026_20261204 ── from the 2026-12-07 expiry the exchange settles expiring
# index F&O on the 15:00–15:30 VWAPs of the index constituents, no longer on
# the official (closing-auction) close. The index itself has no volume, so
# the settlement is approximated by the mean of NIFTY's 15:00–15:29 one-minute
# closes; if those minutes cannot be read the official close is used and the
# message says so. Expiries before 2026-12-07 keep the official close.
#
# Strategy-independent by construction: each caller passes its own repo
# callbacks; nothing here depends on another strategy running.
# ============================================================================

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional, Tuple

try:
    from app.event_bus.audit_logger import write_audit_log
except Exception:                                    # standalone tests
    def write_audit_log(msg: str) -> None:
        print(msg)

IST = timezone(timedelta(hours=5, minutes=30))
NIFTY_INDEX_TOKEN = 256265          # NSE:NIFTY 50 (instrument master constant)
SENSEX_INDEX_TOKEN = 265            # ── SNX_V1_20261228 ── BSE:SENSEX: a Sensex contract settles against the SENSEX, never against NIFTY
REASON = "EXPIRED"


# ── small pure helpers ──────────────────────────────────────────────────────
def ist_today() -> date:
    return datetime.now(IST).date()


def expiry_date(row: Dict) -> Optional[date]:
    s = str(row.get("expiry") or "").strip()[:10]
    try:
        return date.fromisoformat(s) if s else None
    except ValueError:
        return None


def split_expired(rows: List[Dict], today: Optional[date] = None
                  ) -> Tuple[List[Dict], List[Dict]]:
    """(expired, rest). Expired = expiry strictly before today. A row
    expiring TODAY is not expired — the engine's own expiry-day close owns
    it. A row with no parseable expiry is never touched."""
    today = today or ist_today()
    expired, rest = [], []
    for r in rows or []:
        d = expiry_date(r)
        (expired if (d is not None and d < today) else rest).append(r)
    return expired, rest


def _opt_type(row: Dict) -> str:
    t = str(row.get("instrument_type") or "").upper()
    if t in ("CE", "PE"):
        return t
    return str(row.get("tradingsymbol") or "")[-2:].upper()


_SYM = re.compile(r"^(?:NIFTY|SENSEX)(\d{2}[0-9OND]\d{2}|\d{2}[A-Z]{3})(\d+)(CE|PE)$")   # ── SNX_V1_20261228 ── + SENSEX


def _index_of(row: Dict) -> str:   # ── SNX_V1_20261228 ──
    return "SENSEX" if str(row.get("tradingsymbol") or "").upper().startswith("SENSEX") else "NIFTY"


def _strike(row: Dict) -> Optional[float]:
    k = row.get("strike")
    try:
        if k is not None and float(k) > 0:
            return float(k)
    except (TypeError, ValueError):
        pass
    m = _SYM.match(str(row.get("tradingsymbol") or "").replace(" ", "").upper())
    return float(m.group(2)) if m else None


def _is_short(row: Dict) -> bool:
    return str(row.get("direction") or "").upper() in ("SELL", "SHORT")


def intrinsic(opt_type: str, strike: float, spot: float) -> float:
    if opt_type == "CE":
        return max(0.0, spot - strike)
    if opt_type == "PE":
        return max(0.0, strike - spot)
    raise ValueError(f"unknown option type {opt_type!r}")


def settle_ts(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, 15, 30, tzinfo=IST).timestamp())


def nifty_close_on(kite, d: date, index: str = "NIFTY") -> Optional[float]:
    """Official NIFTY 50 (or SENSEX) close for day d via Kite historical (day candle)."""
    if kite is None:
        return None
    try:
        rows = kite.historical_data(SENSEX_INDEX_TOKEN if index == "SENSEX" else NIFTY_INDEX_TOKEN, d, d, "day") or []
    except Exception as e:
        write_audit_log(f"[EXPIRED_SETTLE] {index} close fetch for {d} failed: {e!r}")
        return None
    for r in rows:
        rd = r.get("date")
        try:
            rd = rd.date() if hasattr(rd, "date") else date.fromisoformat(str(rd)[:10])
        except Exception:
            continue
        if rd == d and r.get("close"):
            return float(r["close"])
    return None


# ── CAS_DEC2026_20261204 BEGIN ── settlement reference per expiry date
VWAP_SETTLE_FROM = date(2026, 12, 7)     # first expiry settled on the 15:00–15:30 VWAP
VWAP_MIN_BARS = 20                       # of the 30 one-minute bars 15:00–15:29


def settle_basis(d: date) -> str:
    """How the exchange settles an index contract expiring on d."""
    return "vwap" if d >= VWAP_SETTLE_FROM else "close"


def nifty_vwap_proxy_on(kite, d: date, index: str = "NIFTY") -> Optional[float]:
    """Mean of NIFTY 50's (or the SENSEX's) 15:00–15:29 one-minute closes on d (the index has
    no volume of its own); None when fewer than VWAP_MIN_BARS bars come back."""
    if kite is None:
        return None
    try:
        frm = datetime(d.year, d.month, d.day, 15, 0)
        to = datetime(d.year, d.month, d.day, 15, 29, 59)
        rows = kite.historical_data(SENSEX_INDEX_TOKEN if index == "SENSEX" else NIFTY_INDEX_TOKEN, frm, to, "minute") or []   # ── SNX_V1_20261228 ──
    except Exception as e:
        write_audit_log(f"[EXPIRED_SETTLE] {index} 15:00-15:30 fetch for {d} failed: {e!r}")
        return None
    vals = []
    for r in rows:
        t = r.get("date")
        try:
            if hasattr(t, "hour"):
                if getattr(t, "tzinfo", None) is not None:
                    t = t.astimezone(IST)
                hm, rd = t.hour * 60 + t.minute, t.date()
            else:
                s = str(t)
                rd, hm = date.fromisoformat(s[:10]), int(s[11:13]) * 60 + int(s[14:16])
        except Exception:
            continue
        if rd == d and 15 * 60 <= hm < 15 * 60 + 30 and r.get("close"):
            vals.append(float(r["close"]))
    if len(vals) < VWAP_MIN_BARS:
        write_audit_log(f"[EXPIRED_SETTLE] {index} 15:00-15:30 for {d}: only "
                        f"{len(vals)} bar(s) — not used")
        return None
    return round(sum(vals) / len(vals), 2)


def nifty_settle_on(kite, d: date, index: str = "NIFTY") -> Tuple[Optional[float], str]:
    """(settlement reference, label) for an index contract expiring on d."""
    # ── SNX_V1_20261228 ── the same days for the SENSEX: the last prices of Sensex options on their expiry day fit the SENSEX's
    # last price within 1 point from 6 Aug to 3 Dec 2026, and its 15:00–15:30 average within 29 on 10, 17 and 24 Dec 2026.
    if settle_basis(d) == "vwap":
        v = nifty_vwap_proxy_on(kite, d, index)
        if v is not None:
            return v, "15:00–15:30 average"
        c = nifty_close_on(kite, d, index)
        return c, "close (15:00–15:30 average unavailable — approximate)"
    return nifty_close_on(kite, d, index), "close"
# ── CAS_DEC2026_20261204 END ──


# ── ORDER_FAULTS_20270101 ── (DEF-435) Sphinx and Ember: one bought option, by its name
def expiry_of(symbol) -> Optional[date]:
    """The last day of a NIFTY, BANKNIFTY or SENSEX option (from Sep 2025 on), by its name; None = not told. A monthly name does not
    say the day: it is the month's last Tuesday (NSE) or Thursday (BSE), or the trading day before that one."""
    m = re.match(r"^(NIFTY|BANKNIFTY|SENSEX)(\d{2})(?:([1-9OND])(\d{2})|([A-Z]{3}))\d+(?:CE|PE)$", str(symbol or "").upper())
    if not m:
        return None
    try:
        y = 2000 + int(m.group(2))
        if m.group(3):
            return date(y, int({"O": 10, "N": 11, "D": 12}.get(m.group(3), m.group(3))), int(m.group(4)))
        from app.backtest.util import banknifty_expiry as nse, sensex_expiry as bse
        from app.utils.market_hours import is_trading_day
        last = (bse if m.group(1) == "SENSEX" else nse).monthly_expiry_of(y, datetime.strptime(m.group(5), "%b").month)
        return next(d for d in (last - timedelta(days=i) for i in range(7)) if is_trading_day(d))
    except Exception:
        return None


def settled_option(kite, symbol: str, today: date) -> Optional[Tuple[float, date, str]]:
    """What the exchange paid for a unit of an option whose last day is before `today`: (price, that day, in words).
    None = the contract is not over, its name does not tell (BANKNIFTY: its settlement is not known here), or the index cannot be read."""
    m, d = _SYM.match(str(symbol or "")), expiry_of(symbol)
    if m is None or d is None or d >= today:
        return None
    ix = _index_of({"tradingsymbol": symbol})
    spot, how = nifty_settle_on(kite, d, ix)
    return None if spot is None else (round(intrinsic(m.group(3), float(m.group(2)), spot), 2), d, f"{ix} {how} {spot:,.2f}")


def _leg_money(row: Dict, settle_px: float) -> Tuple[float, float, float]:
    entry = float(row["entry_price"])
    qty = int(row["qty"])
    short = _is_short(row)
    gross = (entry - settle_px) * qty if short else (settle_px - entry) * qty
    charges = 0.0
    try:
        from app.backtest.charges.charges_model import (
            charges_for_long_trade, charges_for_short_trade)
        fn = charges_for_short_trade if short else charges_for_long_trade
        # the model returns ALL-ZERO charges for exit_price 0 (falsy guard),
        # which would drop the real entry-side costs of a worthless expiry;
        # price charges at one tick instead (≈ one extra exit brokerage).
        from app.utils.fo_exchange import charge_kw   # ── SNX_V1_20261228 ── BSE's rate for a bought Sensex option (none is ever sold)
        charges = float(getattr(fn(entry_price=entry,
                                   exit_price=max(float(settle_px), 0.05),
                                   qty=qty, **({} if short else charge_kw(row.get("tradingsymbol")))), "total_charges", 0.0) or 0.0)
    except Exception:
        charges = 0.0
    return round(gross, 2), round(charges, 2), round(gross - charges, 2)


# ── the settlement pass ─────────────────────────────────────────────────────
def settle_open_rows(*, sid: str, rows: List[Dict], kite,
                     close_fn: Callable[..., None],
                     stale_fn: Callable[[Dict, str], None],
                     notify: Optional[Callable] = None,
                     alert: Optional[Callable] = None,
                     today: Optional[date] = None,
                     close_lookup: Optional[Callable[[date], Optional[float]]] = None,
                     reason: str = REASON) -> List[Dict]:
    """Settle every expired OPEN leg in `rows`; return the rows still to adopt.

    close_fn(row, exit_ts=, exit_price=, exit_reason=, pnl=, charges=, net_pnl=)
    stale_fn(row, note)
    """
    expired, rest = split_expired(rows, today)
    if not expired:
        return rest
    # ── CAS_DEC2026_20261204 ── a caller's close_lookup keeps the old meaning (a
    # price, labelled "close"); the default follows the exchange's basis.
    if close_lookup is not None:
        lookup = lambda d, ix: (close_lookup(d), "close")
    else:
        lookup = lambda d, ix: nifty_settle_on(kite, d) if ix == "NIFTY" else nifty_settle_on(kite, d, ix)
    closes: Dict[tuple, Optional[float]] = {}   # ── SNX_V1_20261228 ── by (expiry, index)
    labels: Dict[tuple, str] = {}
    groups: Dict[str, List[Dict]] = {}
    for r in expired:
        groups.setdefault(str(r.get("group_id") or r.get("id")), []).append(r)

    for gid, legs in groups.items():
        exp = expiry_date(legs[0])
        mode = str(legs[0].get("mode") or "PAPER").upper()
        ix = _index_of(legs[0])
        if (exp, ix) not in closes:
            closes[exp, ix], labels[exp, ix] = lookup(exp, ix)
        spot = closes[exp, ix]
        syms = " + ".join(str(l.get("tradingsymbol")) for l in legs)

        priced = []
        if spot is not None:
            for l in legs:
                k, t = _strike(l), _opt_type(l)
                if k is None or t not in ("CE", "PE"):
                    priced = None
                    break
                priced.append((l, round(intrinsic(t, k, spot), 2)))

        if spot is None or priced is None:
            why = (f"{ix} settlement price unavailable" if spot is None
                   else "strike/type unreadable")
            for l in legs:
                try:
                    stale_fn(l, f"expired {exp} unpriced")
                except Exception as e:
                    write_audit_log(f"[{sid}][EXPIRED_SETTLE] stale mark failed "
                                    f"#{l.get('id')}: {e!r}")
            msg = (f"{sid}: carried {mode} position {syms} expired on {exp} while "
                   f"the app was not running. {why} — legs marked STALE (not "
                   f"adopted). Review the P&L manually.")
            write_audit_log(f"[{sid}][EXPIRED_SETTLE][STALE] group {gid}: {msg}")
            _emit(sid, msg, "error", notify, alert)
            continue

        net_total = 0.0
        parts = []
        ts = settle_ts(exp)
        for l, px in priced:
            gross, ch, net = _leg_money(l, px)
            try:
                close_fn(l, exit_ts=ts, exit_price=px, exit_reason=reason,
                         pnl=gross, charges=ch, net_pnl=net)
            except Exception as e:
                write_audit_log(f"[{sid}][EXPIRED_SETTLE] close failed "
                                f"#{l.get('id')}: {e!r}")
                continue
            net_total += net
            parts.append(f"{l.get('tradingsymbol')} "
                         f"{'S' if _is_short(l) else 'B'}@{px:.2f}")
        msg = (f"{sid}: carried {mode} position expired on {exp} while the app "
               f"was not running — settled at {ix} {labels[exp, ix]} {spot:,.2f}: "
               f"{', '.join(parts)} · net ₹{net_total:,.0f}"
               + (" · no orders placed (exchange already settled it)"
                  if mode == "LIVE" else ""))
        write_audit_log(f"[{sid}][EXPIRED_SETTLE] group {gid}: {msg}")
        _emit(sid, msg, "warning", notify, alert)
    return rest


def _emit(sid, msg, severity, notify, alert) -> None:
    if alert is not None:
        try:
            alert(msg, severity)
        except Exception:
            pass
    if notify is not None:
        try:
            notify(msg, severity)
        except Exception:
            pass


def _bell(sid: str):
    def _a(msg, severity):
        from app.event_bus.inapp_events import record_alert
        record_alert("EXPIRED_SETTLE", msg, severity=severity, strategy_id=sid)
    return _a


# ── repo adapters (one per table family) ────────────────────────────────────
def settle_tma_family(sid: str, repo, rows: List[Dict], *, kite,
                      notify=None) -> List[Dict]:
    """TMA_V1 / TMA_V2 (tma_trades / tma2_trades — SELL/BUY legs)."""
    return settle_open_rows(
        sid=sid, rows=rows, kite=kite, notify=notify, alert=_bell(sid),
        close_fn=lambda r, **k: repo.close_leg(int(r["id"]), ambiguous=False, **k),
        stale_fn=lambda r, note: repo.mark_stale(int(r["id"])))


def settle_vet(repo, rows: List[Dict], *, kite, notify=None) -> List[Dict]:
    """VET_V1 (vet_trades — SHORT/LONG legs, MAIN/WING roles)."""
    return settle_open_rows(
        sid="VET_V1", rows=rows, kite=kite, notify=notify, alert=_bell("VET_V1"),
        reason="EXPIRY_EXIT",                      # VET's own vocabulary (R_EXPIRY)
        close_fn=lambda r, **k: repo.close_leg(int(r["id"]), **k),
        stale_fn=lambda r, note: repo.mark_stale(int(r["id"]), note))
