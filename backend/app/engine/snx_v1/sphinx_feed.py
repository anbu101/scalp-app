# backend/app/engine/snx_v1/sphinx_feed.py
#
# ── SNX_V1_20261228 ── (TD-390) SNX_V1 "Sphinx": everything the live engine asks Kite for (REST only, no new KiteTicker).
#
# Three indexes and their option chains: Sensex (BSE, weekly options, exchange BFO), NIFTY (weekly, NFO) and BankNifty
# (monthly, NFO). Every expiry comes from the instrument list, never from a weekday rule. Every function is injectable:
# the suites give a fake Kite.
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Callable, Dict, List, Optional, Tuple

from app.engine.snx_v1.sphinx_core import INDEXES, NB, OPEN_MIN, SIDES

IST = 5 * 3600 + 30 * 60
TOKEN = {"S": 265, "N": 256265, "B": 260105}
KEY = {"S": "BSE:SENSEX", "N": "NSE:NIFTY 50", "B": "NSE:NIFTY BANK"}
NAME = {"S": "SENSEX", "N": "NIFTY", "B": "BANKNIFTY"}
SAY = {"S": "Sensex", "N": "NIFTY", "B": "BankNifty"}


def in_words(names) -> str:
    """── SNX_LIVE_SAFE_20261228 ── "Sensex, NIFTY and BankNifty"."""
    xs = [SAY.get(n, n) for n in names]
    return " and ".join([", ".join(xs[:-1])] * (len(xs) > 1) + xs[-1:])


EXCH = {"S": "BFO", "N": "NFO", "B": "NFO"}
WARM_DAYS = 59                     # calendar days of minutes asked for (Kite gives up to 60 a request)
QUOTE_KEYS = 400                   # names in one quote call at most (Kite's limit is 500)
STALE_S = 60                       # last trade older than this: the option is worth its best bid, not that trade


def naive_ist(ts: int) -> datetime:
    return datetime(1970, 1, 1) + timedelta(seconds=int(ts) + IST)


def day_start(ts: int) -> int:
    """00:00 IST of the day of ts."""
    return int(ts) - (int(ts) + IST) % 86400


def minute_of_day(ts: int) -> int:
    return ((int(ts) + IST) % 86400) // 60


def epoch_of(at) -> Optional[int]:
    """A time as Kite writes it (a datetime with or without a zone, or text) -> epoch seconds; None when unreadable."""
    try:
        if isinstance(at, str):
            at = datetime.fromisoformat(at)
        if at is None:
            return None
        if at.tzinfo is not None:
            return int(at.timestamp())
        return int((at - datetime(1970, 1, 1)).total_seconds()) - IST
    except Exception:
        return None


class SphinxFeed:
    def __init__(self, kite_fn: Callable, instruments_fn: Optional[Callable] = None):
        self.kite_fn = kite_fn
        self.instruments_fn = instruments_fn
        self.pace: Optional[Callable] = None                    # called before every quote call (the engine keeps a second between them)

    def kite(self):
        try:
            return self.kite_fn()
        except Exception:
            return None

    # ---------------------------------------------------------------- candles
    def hist(self, token: int, frm: datetime, to: datetime, oi: bool = False) -> List[tuple]:
        """[(epoch of the minute, o, h, l, c, volume, open interest)], oldest first. Raises when Kite cannot be asked."""
        k = self.kite()
        if k is None:
            raise RuntimeError("no Kite session")
        kw = {"oi": True} if oi else {}
        out = []
        for r in k.historical_data(instrument_token=int(token), from_date=frm, to_date=to, interval="minute", **kw) or []:
            d = r["date"]
            ts = int(d.timestamp()) if getattr(d, "tzinfo", None) else epoch_of(d)
            out.append((ts - ts % 60, float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]),
                        int(r.get("volume") or 0), float(r.get("oi") or 0)))
        out.sort(key=lambda c: c[0])
        return out

    def index_sessions(self, ix: str, today: date) -> Dict[date, Dict[int, tuple]]:
        """{day: {minute: (o, h, l, c)}} of an index for the days before today (minute 0 = 09:15)."""
        to = datetime(today.year, today.month, today.day) - timedelta(minutes=1)
        frm = datetime(today.year, today.month, today.day, 9, 0) - timedelta(days=WARM_DAYS)
        out: Dict[date, dict] = {}
        for c in self.hist(TOKEN[ix], frm, to):
            t = naive_ist(c[0])
            m = t.hour * 60 + t.minute - OPEN_MIN
            if 0 <= m < NB and t.date() < today:
                out.setdefault(t.date(), {})[m] = c[1:5]
        return out

    def today(self, token: int, ds: int, now: int, oi: bool = False) -> Dict[int, tuple]:
        """{minute: (o, h, l, c, volume, open interest)}: today's finished 1-minute candles of a token."""
        out = {}
        if now < ds + (OPEN_MIN + 1) * 60:                     # none has finished yet (Kite refuses a time before the open)
            return out
        for c in self.hist(token, naive_ist(ds + OPEN_MIN * 60), naive_ist(now), oi=oi):
            m = (c[0] - ds) // 60 - OPEN_MIN
            if 0 <= m < NB and c[0] + 60 <= now:
                out[int(m)] = c[1:]
        return out

    def one_minute(self, token: int, ds: int, m: int) -> Optional[tuple]:
        """(o, h, l, c, volume, open interest) of one finished minute, None = no trade in it."""
        t = ds + (OPEN_MIN + m) * 60
        for c in self.hist(token, naive_ist(t), naive_ist(t + 60)):
            if c[0] == t:
                return c[1:]
        return None

    # ---------------------------------------------------------------- quotes
    def quotes(self, keys: List[str]) -> dict:
        """Kite's own quote answer for the names (one call up to 400 names). Raises when Kite cannot be asked."""
        k = self.kite()
        if k is None:
            raise RuntimeError("no Kite session")
        out: dict = {}
        for i in range(0, len(keys), QUOTE_KEYS):
            if self.pace is not None:
                self.pace()
            out.update(k.quote(list(keys[i:i + QUOTE_KEYS])) or {})
        return out

    @staticmethod
    def publish(prices: Dict[str, float]) -> None:
        """The panels, the Trades page and the order price read their prices from the app's own store."""
        try:
            from app.marketdata.ltp_store import LTPStore
            for s, v in prices.items():
                if v and v > 0:
                    LTPStore.update(s, float(v))
        except Exception:
            pass

    def ltp(self, sym: str, exch: str = "BFO") -> Optional[float]:
        """The option's last price now (None = not known)."""
        px = float((self.quotes([f"{exch}:{sym}"]).get(f"{exch}:{sym}") or {}).get("last_price") or 0) or None
        if px:
            self.publish({sym: px})
        return px

    def sale_quote(self, sym: str, now: int, exch: str = "BFO") -> Tuple[Optional[float], Optional[float]]:
        """(last traded price, what it sells for now), each None when unknown. An option deep in the money can stop trading
        for an hour while it keeps moving: its last price is then old, and only the best bid is real."""
        q = self.quotes([f"{exch}:{sym}"]).get(f"{exch}:{sym}") or {}
        last = float(q.get("last_price") or 0) or None
        buys = (q.get("depth") or {}).get("buy") or []
        bid = float((buys[0] or {}).get("price") or 0) if buys else 0.0
        at = epoch_of(q.get("last_trade_time"))
        age = None if at is None else now - at
        old = age is not None and age > STALE_S
        px = bid if bid > 0 and (last is None or old) else last
        if at is not None and day_start(at) != day_start(now) and px == last:
            return None, None                                  # not one trade today and no bid: yesterday's price is no price
        if px:
            self.publish({sym: px})
        return last, px

    # ---------------------------------------------------------------- the contracts
    def chains(self, today: date) -> Dict[str, tuple]:
        """{"S" | "N" | "B": (expiry, {(strike, side 0 / 1): {"sym", "token", "lot"}})}: the nearest expiry on or after
        today (Sensex, NIFTY), the nearest monthly one (BankNifty). An index without contracts is left out."""
        out: Dict[str, tuple] = {}
        df = self._listed()
        if df is None or df.empty:
            return out
        o = df[df["instrument_type"].isin(["CE", "PE"])]
        for ix in INDEXES:
            x = o[o["name"] == NAME[ix]]
            if "exchange" in x.columns:
                x = x[x["exchange"] == EXCH[ix]]
            x = x[x["expiry"].apply(lambda e: isinstance(e, date) and e == e and e >= today)]      # (NaT is no date)
            if x.empty:
                continue
            days = sorted(set(x["expiry"].tolist()))
            if ix == "B":                                      # the last expiry of the nearest month that has one left
                days = [max(d for d in days if (d.year, d.month) == (days[0].year, days[0].month))]
            rows = {}
            for r in x[x["expiry"] == days[0]].to_dict("records"):
                rows[(float(round(float(r["strike"]))), SIDES.index(r["instrument_type"]))] = {
                    "sym": str(r["tradingsymbol"]), "token": int(r["instrument_token"]), "lot": int(r.get("lot_size") or 0)}
            out[ix] = (days[0], rows)
        return out

    def _listed(self):
        import pandas as pd
        if self.instruments_fn is not None:
            return self.instruments_fn()
        k, df = self.kite(), None
        try:
            from app.fetcher.zerodha_instruments import load_instruments_df
            df = load_instruments_df(getattr(k, "api_key", None), getattr(k, "access_token", None))
        except Exception:
            df = None
        have = set() if df is None or df.empty or "exchange" not in df.columns else set(df["exchange"].unique())
        if {"BFO", "NFO"} <= have:
            return df
        if k is None:
            return df
        rows = []
        for ex in ("BFO", "NFO"):
            rows += k.instruments(ex) or []
        df = pd.DataFrame(rows)
        if not df.empty:
            df["expiry"] = pd.to_datetime(df["expiry"], errors="coerce").dt.date
            df["strike"] = pd.to_numeric(df["strike"], errors="coerce").fillna(0.0)
        return df
