# backend/app/trust/trust_prices.py
#
# ── SLIP_REPORT_20261229 ── (TD-407) the market prices Beacon's and Sphinx's real orders are compared with (── EMBER_F_20270101 ── and Ember's in Sensex).
# The recorder of the admin's Mac holds NIFTY only. A 1-minute candle of a BankNifty or Sensex option comes from
#   1. the LIVE machine: with its day book it keeps the day's candles of every such contract it traded
#      (slippage/raw/prices-<day>.json, save_prices below; the nightly backup carries the folder);
#   2. this Mac: what the Trade Replay has or can still get from Kite (backtest/replay/<INDEX>.db). Kite forgets a
#      contract when it expires, which is why the LIVE machine keeps its own.
# A price found in neither stays unknown (NO_REF) and the report says so. Nothing is ever guessed. Read-only for
# the corpus and the recorder.
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional

FENCE = "SLIP_REPORT_20261229"
IST = timezone(timedelta(hours=5, minutes=30))
OTHER_INDEX = re.compile(r"^(BANKNIFTY|SENSEX)\d")
PAUSE_S = 0.4                          # Kite: three candle requests a second for the whole app
Prices = Dict[str, Dict[str, Dict[int, tuple]]]                 # contract -> ISO day -> minute -> (o, h, l, c)


def index_of(symbol) -> Optional[str]:
    m = OTHER_INDEX.match(str(symbol or "").upper())
    return m.group(1) if m else None


def _day0(iso: str) -> int:
    d = date.fromisoformat(iso)
    return int(datetime(d.year, d.month, d.day, tzinfo=IST).timestamp())


# ── the LIVE machine ─────────────────────────────────────────────────────────────────────────────────────
def save_prices(raw_dir, kite, trades: List[dict], now: int, sleep=time.sleep) -> dict:
    """Today's candles of every BankNifty and Sensex option in the day book's trades -> prices-<day>.json. A contract
    that is in the file already is not asked for again. -> {"contracts", "missing"}; missing = asked, not answered."""
    from app.marketdata.kite_minutes import minute_candles
    want = {str(t.get("tradingsymbol") or "").upper(): t.get("instrument_token") for t in trades if index_of(t.get("tradingsymbol"))}
    if not want:
        return {"contracts": 0, "missing": 0}
    iso = datetime.fromtimestamp(now, IST).date().isoformat()
    p, have = Path(raw_dir) / f"prices-{iso}.json", {}
    try:
        have = json.loads(p.read_text(encoding="utf-8")).get("contracts") or {}
    except Exception:
        pass
    d0, missing, new = _day0(iso), 0, False
    for sym, token in sorted(want.items()):
        if have.get(sym):
            continue
        try:
            rows = minute_candles(kite, token, d0 + (9 * 60 + 15) * 60, d0 + (15 * 60 + 44) * 60)
        except Exception:
            rows = []
        if rows:
            have[sym], new = [[r["ts"], r["open"], r["high"], r["low"], r["close"]] for r in rows], True
        else:
            missing += 1
        sleep(PAUSE_S)
    if new:
        from app.trust.trust_keep import _write_json
        _write_json(p, {"fence": FENCE, "day": iso, "contracts": have})
    return {"contracts": len(have), "missing": missing}


# ── the admin's Mac ──────────────────────────────────────────────────────────────────────────────────────
def _kept(raw_dir) -> Prices:
    out: Prices = {}
    for p in sorted(Path(raw_dir).glob("prices-????-??-??.json")) if Path(raw_dir).is_dir() else ():
        try:
            b = json.loads(p.read_text(encoding="utf-8"))
            for sym, rows in (b.get("contracts") or {}).items():
                out.setdefault(sym, {})[p.stem[7:]] = {int(r[0]): tuple(float(x) for x in r[1:5]) for r in rows}
        except Exception:
            continue                                       # an unreadable file is no price; the Mac's own source is asked
    return out


def _from_replay(ix: str, sid: str, legs: List[dict], want: List[tuple]) -> Prices:
    """What the Trade Replay's file holds for these (contract, day), after asking Kite for what is missing there."""
    from app.backtest.replay import live_replay as LR
    main, own = LR._index_file(sid, ix), LR.own_file(ix)
    ask = []
    for lg in legs:
        c = LR._parse_symbol(lg["symbol"])
        ask.append({"tradingsymbol": lg["symbol"], "token": lg.get("token"), "underlying": ix, "strike": c["strike"],
                    "instrument_type": c["instrument_type"], "expiry": c["expiry"], "entry_ts": _ts(lg["entry_dt"]), "exit_ts": _ts(lg["exit_dt"])})
    LR.ensure_candles(ask, ix, main=main)
    out: Prices = {}
    c = LR._ro(main, ix, own)
    try:
        for sym, iso in want:
            rows = {int(r[0]): tuple(r[1:5]) for r in c.execute(
                "SELECT ts, open, high, low, close FROM backtest_candles_1m WHERE tradingsymbol=? AND ts>=? AND ts<?",
                (sym, _day0(iso), _day0(iso) + 86400))}
            if rows:
                out.setdefault(sym, {})[iso] = rows
    finally:
        c.close()
    return out


def _ts(dt: datetime) -> int:
    return int(dt.replace(tzinfo=IST).timestamp())


def gather(raw_dir, legs: List[dict], notes: List[str], replay=_from_replay) -> Prices:
    """The candles of every BankNifty and Sensex contract in `legs`, on the days it was bought and sold."""
    need: Dict[str, List[dict]] = {}
    for lg in legs:
        ix = index_of(lg["symbol"])
        if ix and lg.get("entry_dt") and lg.get("exit_dt"):
            need.setdefault(ix, []).append(lg)
    if not need:
        return {}
    out = _kept(raw_dir)
    for ix, its in need.items():
        def gone():
            return sorted({(lg["symbol"], t.date().isoformat()) for lg in its for t in (lg["entry_dt"], lg["exit_dt"])
                           if not (out.get(lg["symbol"]) or {}).get(t.date().isoformat())})
        miss = gone()
        if miss:
            try:
                syms = {s for s, _ in miss}
                got = replay(ix, its[0]["strategy"], [lg for lg in its if lg["symbol"] in syms], miss)
                for sym, days in got.items():
                    out.setdefault(sym, {}).update(days)
            except Exception as e:
                notes.append(f"{ix}: this computer's own option prices could not be read ({type(e).__name__})")
        for sym, iso in gone():
            notes.append(f"{sym} {iso}: no market prices, so its orders are not compared")
    return out
