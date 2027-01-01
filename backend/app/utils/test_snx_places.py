#!/usr/bin/env python3
# backend/app/utils/test_snx_places.py
#
# ── SNX_V1_20261228 ── (TD-390) TC-SNXP-0001 … 0045. Sphinx is the app's only strategy that trades SENSEX options. They are on
# BSE, not on NSE: Kite knows them as "BFO:…", BSE charges another rate, and they settle against the SENSEX. Every place
# outside Sphinx's own folder that took an option for an NSE one is asked here with a real Sensex symbol, and with a NIFTY
# one beside it, whose answer must be what it always was. The second half: Sphinx stands in every list of strategies.
# Throw-away HOME, no network, no broker.
#
#   python3 scripts/run_suites.py backend/app/utils/test_snx_places.py
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace as NS

TMP = Path(tempfile.mkdtemp(prefix="snx_places_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP)
os.environ.setdefault("SCALP_TEST_MODE", "1")
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
APP = Path(__file__).resolve().parents[1]
REPO = APP.parents[1]
sys.path.insert(0, str(APP.parent))

FAILS, DONE = [], [0]


def check(tc, name, cond, detail=""):
    DONE[0] += 1
    print(f"  {'PASS' if cond else 'FAIL'}  {tc} {name}" + ("" if cond else f"  -> {str(detail)[:900]}"))
    if not cond:
        FAILS.append(tc)


def tried(fn, *a, **k):
    """The answer, or the error as text: one broken place must not hide the others."""
    try:
        return fn(*a, **k)
    except Exception as e:
        return f"{type(e).__name__}: {e}"


SX, SX_PE, NF = "SENSEX26D3185000CE", "SENSEX2710785100PE", "NIFTY26D2926000CE"      # weekly Sensex 31 Dec and 7 Jan, weekly NIFTY 29 Dec
AT = datetime(2026, 12, 28, 10, 15, 0)


class Kite:
    """Kite as the app asks it: a price only for the exact name, exchange included, like the real one."""

    def __init__(self):
        self.px = {f"BFO:{SX}": 412.5, f"BFO:{SX_PE}": 380.0, f"NFO:{NF}": 151.0}
        self.asked, self.tokens, self.down = [], [], set()

    def _keys(self, keys):
        keys = [keys] if isinstance(keys, str) else list(keys)
        self.asked += keys
        return [k for k in keys if k in self.px]

    def ltp(self, keys):
        return {k: {"last_price": self.px[k]} for k in self._keys(keys)}

    def quote(self, keys):
        return {k: {"last_price": self.px[k], "last_trade_time": AT, "ohlc": {"close": self.px[k] - 10},
                    "depth": {"buy": [{"price": self.px[k] - 0.5}], "sell": [{"price": self.px[k] + 0.5}]}} for k in self._keys(keys)}

    def positions(self):
        row = lambda s, q, avg: {"tradingsymbol": s, "quantity": q, "average_price": avg, "day_buy_quantity": q, "day_sell_quantity": 0,   # noqa: E731
                                 "day_buy_price": avg, "day_sell_price": 0, "multiplier": 1, "product": "NRML", "exchange": "BFO" if s == SX else "NFO"}
        return {"net": [row(SX, 200, 400.0), row(NF, 65, 150.0)], "day": []}

    def basket_order_margins(self, params, consider_positions=True):
        self.basket = params
        return {"final": {"total": 1000.0}}

    def margins(self, seg):
        return {"available": {"live_balance": 5000.0}, "net": 5000.0}

    def instruments(self, ex):
        if ex in self.down:
            raise ConnectionError("Read timed out")
        return ([{"tradingsymbol": SX, "name": "SENSEX", "expiry": "2026-12-31", "lot_size": 20}, {"tradingsymbol": "BANKEX26DEC60000CE", "name": "BANKEX"}]
                if ex == "BFO" else [{"tradingsymbol": NF, "name": "NIFTY", "expiry": "2026-12-29", "lot_size": 65}])

    def historical_data(self, token, frm, to, interval, **kw):
        self.tokens.append(token)
        px = {265: 85200.0, 256265: 26100.0}.get(token)
        if px is None:
            return []
        if interval == "minute":          # 15:00 to 15:29 of the day asked for: px on average; the day closes 60 higher
            return [{"date": datetime(frm.year, frm.month, frm.day, 15, i), "close": px + (5 if i % 2 else -5)} for i in range(30)]
        return [{"date": datetime(frm.year, frm.month, frm.day), "close": px + 60}]


K = Kite()

try:
    print("── 1. which exchange a contract is on")
    from app.api import margin_log_routes as ML
    from app.execution import zerodha_executor as ZE
    from app.utils import fo_exchange as FX
    names = [SX, SX_PE, "sensex26d3185000ce", "BANKEX26DEC60000CE", NF, "BANKNIFTY26DEC58000CE", "NIFTYNXT5026DEC70000CE", "", "SENSEX26DEC85000PE"]
    three = {s: (FX.fo_exchange(s), ZE._fo_exchange(s), ML._exchange(s)) for s in names}
    check("TC-SNXP-0001", "prices and charges, orders and the margin log agree on the exchange of every contract",
          all(len(set(v)) == 1 for v in three.values()) and three[SX][0] == three[SX_PE][0] == "BFO" and three[NF][0] == three[""][0] == "NFO", three)
    check("TC-SNXP-0002", "Kite is asked for BFO:SENSEX… and, as always, NFO:NIFTY…; only a BSE contract tells the charges its exchange",
          (FX.quote_key(SX), FX.quote_key(NF), FX.charge_kw(SX), FX.charge_kw(NF), FX.fo_exchange(None)) ==
          ("BFO:" + SX, "NFO:" + NF, {"exchange": "BSE"}, {}, "NFO"))

    print("── 2. prices asked by name")
    from app.api import fleet_today_routes as FT, positions_routes as PR, zerodha_routes as ZR
    from app.marketdata.ltp_store import LTPStore
    from app.risk import account_guard as AG, risk_mtm_guard as RG
    ZR.zerodha_manager = NS(get_data_kite=lambda: K, get_trade_kite=lambda: None)
    got = tried(FT._rest_quote, [SX, NF])
    check("TC-SNXP-0003", "the Dashboard's price of a held contract without ticks", {s: v[0] for s, v in got.items()} == {SX: 412.5, NF: 151.0} if isinstance(got, dict) else False, got)
    got = tried(AG._quote_closes, [SX, NF])
    check("TC-SNXP-0004", "the account loss limit: yesterday's close of an open contract", got == {SX: 402.5, NF: 141.0}, got)
    got = tried(AG._quote_now, [SX, NF])
    check("TC-SNXP-0005", "the account loss limit: last price, bid and offer when a loss is confirmed",
          isinstance(got, dict) and (got.get(SX) or {}).get("bid") == 412.0 and (got.get(SX) or {}).get("last") == 412.5 and (got.get(NF) or {}).get("ask") == 151.5, got)
    ex = NS(broker_manager=NS(get_data_kite=lambda: K))
    got = [tried(RG._resolve_ltp, s, ex) for s in (SX, NF)]
    check("TC-SNXP-0006", "the running result of a strategy with loss limits, when there is no tick", got == [412.5, 151.0], got)
    PR.get_kite = lambda: K
    got = tried(PR.positions_today)
    rows = {p["tradingsymbol"]: p for p in got["open"]} if isinstance(got, dict) and "open" in got else {}
    text = json.dumps(got, default=str)
    check("TC-SNXP-0007", "the Positions table: a Sensex position is shown at its price now, not at Kite's old one", "412.5" in text and "151.0" in text and SX in text, text[:700])
    zx = ZE.ZerodhaOrderExecutor(NS(get_data_kite=lambda: K, get_trade_kite=lambda: K, get_kite=lambda: K, is_trade_ready=lambda: True))
    got = [tried(zx._resolve_entry_quote, s) for s in (SX, NF)]
    check("TC-SNXP-0008", "a LIVE buy that is priced from the bid and the offer", got == [{"ltp": 412.5, "bid": 412.0, "ask": 413.0}, {"ltp": 151.0, "bid": 150.5, "ask": 151.5}], got)
    zx._kite = lambda *a, **k: K
    got = tried(zx.get_basket_margin, [{"symbol": SX, "qty": 200, "transaction_type": "BUY"}, {"symbol": NF, "qty": 65, "transaction_type": "BUY"}])
    check("TC-SNXP-0009", "the margin Zerodha wants for an order", [p["exchange"] for p in getattr(K, "basket", [])] == ["BFO", "NFO"], (got, getattr(K, "basket", None)))
    check("TC-SNXP-0010", "no place asked Kite for a Sensex option under NSE's name, or for a NIFTY one under BSE's",
          K.asked and not [k for k in K.asked if k in ("NFO:" + SX, "BFO:" + NF)], K.asked)

    print("── 3. charges: BSE takes 0.0325 % of the premium, NSE 0.03553 %")
    from app.api import closed_recent_routes as CR
    from app.backtest.charges import charges_model as CM
    from app.backtest.replay import live_replay as LR
    from app.db import paper_trades_repo as PT
    from app.trading import zerodha_charges_calc as ZC
    turnover = (400.0 + 450.0) * 200
    a, b = (ZC.calculate_option_charges(entry_price=400.0, exit_price=450.0, qty=200, **FX.charge_kw(s)) for s in (SX, NF))
    check("TC-SNXP-0011", "one round trip, 200 units at 400 and 450: BSE 55.25, NSE 60.40, everything else but the tax on it the same",
          abs(a.exchange_charges - 0.000325 * turnover) < 0.011 and abs(b.exchange_charges - 0.0003553 * turnover) < 0.011
          and (a.brokerage, a.stt, a.sebi_charges, a.stamp_duty) == (b.brokerage, b.stt, b.sebi_charges, b.stamp_duty) and a.gst < b.gst, (a, b))
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE paper_trades (paper_trade_id TEXT PRIMARY KEY, strategy_name TEXT, trade_mode TEXT, symbol TEXT, entry_price REAL, qty INTEGER, "
                "trade_direction TEXT, state TEXT, exit_time INTEGER, exit_price REAL, exit_reason TEXT, pnl_points REAL, pnl_value REAL, brokerage REAL, "
                "stt REAL, exchange_charges REAL, sebi_charges REAL, stamp_duty REAL, gst REAL, total_charges REAL, net_pnl REAL)")
    PT.get_conn, PT._shadow = (lambda: con), None
    for i, s in enumerate((SX, NF)):
        con.execute("INSERT INTO paper_trades (paper_trade_id, strategy_name, trade_mode, symbol, entry_price, qty, trade_direction, state) VALUES (?,?,?,?,?,?,?,?)",
                    (str(i), "SNX_V1" if s == SX else "EMC_V1", "PAPER", s, 400.0, 200, "LONG", "OPEN"))
        tried(PT.close_paper_trade, paper_trade_id=str(i), exit_price=450.0, exit_reason="TIME")
    booked = lambda: [tuple(r) for r in con.execute("SELECT exchange_charges, total_charges, net_pnl FROM paper_trades ORDER BY paper_trade_id")]      # noqa: E731
    got = booked()
    check("TC-SNXP-0012", "a paper trade that is closed is booked with its own exchange's charge",
          got == [(round(a.exchange_charges, 2), a.total_charges, round(10000.0 - a.total_charges, 2)), (round(b.exchange_charges, 2), b.total_charges, round(10000.0 - b.total_charges, 2))],
          (got, a, b))
    a2, b2 = (ZC.calculate_option_charges(entry_price=400.0, exit_price=440.0, qty=200, **FX.charge_kw(s)) for s in (SX, NF))
    for i in range(2):
        tried(PT.reprice_closed_paper_trade, str(i), 450.0, 440.0)
    got = booked()
    check("TC-SNXP-0013", "… and again when its price is corrected later", [round(r[1], 2) for r in got] == [round(a2.total_charges, 2), round(b2.total_charges, 2)], (got, a2, b2))
    bse, nse = (CM.charges_for_long_trade(entry_price=400.0, exit_price=450.0, qty=200, **kw).total_charges for kw in ({"exchange": "BSE"}, {}))
    got = [tried(CR._model_charges, False, 400.0, 450.0, 200, s) for s in (SX, NF)]
    check("TC-SNXP-0014", "closed trades on the Dashboard whose row has no charges of its own", bse < nse and got == [(bse, True), (nse, True)], (got, bse, nse))
    meta = lambda s, t=None: {}      # noqa: E731
    row = dict(entry_time=1, entry_price=400.0, exit_time=2, exit_price=450.0, qty=200, trade_direction="LONG", paper_trade_id="1", exit_reason="TIME")
    got = [(tried(LR.to_trade, {**row, "symbol": s}, "paper", meta) or {}) for s in (SX, NF)]
    check("TC-SNXP-0015", "the trade chart's figures of such a row", [g.get("charges") if isinstance(g, dict) else g for g in got] == [round(bse, 2), round(nse, 2)], got)

    print("── 4. an option that expired while the app was closed")
    from app.trading import expired_settle as ES
    told, closed, stale = [], [], []
    leg = lambda **kw: dict(dict(id=1, group_id="SNX", tradingsymbol=SX, expiry="2026-12-31", direction="LONG", entry_price=400.0, qty=200, mode="PAPER"), **kw)   # noqa: E731
    left = tried(ES.settle_open_rows, sid="SNX_V1", rows=[leg()], kite=K, close_fn=lambda r, **kw: closed.append(kw), stale_fn=lambda r, n: stale.append(n),
                 alert=lambda m, s: told.append(m), today=date(2027, 1, 1))
    check("TC-SNXP-0016", "a Sensex option settles at the SENSEX's 15:00–15:30 average of its last day, as NIFTY's do since 7 Dec 2026 (85,200 for the 85000 call: 200), and says so",
          left == [] and K.tokens == [265] and closed and closed[0]["exit_price"] == 200.0 and "SENSEX 15:00–15:30 average 85,200.00" in told[0] and not stale, (left, K.tokens, closed, told, stale))
    check("TC-SNXP-0017", "… with BSE's charges", closed and closed[0]["charges"] == round(CM.charges_for_long_trade(entry_price=400.0, exit_price=200.0, qty=200, exchange="BSE").total_charges, 2), closed)
    told.clear(), closed.clear(), stale.clear()
    tried(ES.settle_open_rows, sid="SNX_V1", rows=[leg(tradingsymbol="SENSEX26N2685000CE", expiry="2026-11-26")], kite=K, close_fn=lambda r, **kw: closed.append(kw), stale_fn=lambda r, n: stale.append(n),
          alert=lambda m, s: told.append(m), today=date(2026, 11, 27))
    check("TC-SNXP-0042", "… and before 7 Dec 2026 at the SENSEX's close (85,260: 260)", closed and closed[0]["exit_price"] == 260.0 and "SENSEX close 85,260.00" in told[0] and not stale, (closed, told, stale))
    told.clear(), closed.clear(), stale.clear()
    tried(ES.settle_open_rows, sid="SNX_V1", rows=[leg()], kite=None, close_fn=lambda r, **kw: closed.append(kw), stale_fn=lambda r, n: stale.append(n),
          alert=lambda m, s: told.append(m), today=date(2027, 1, 1))
    check("TC-SNXP-0018", "without a price nothing is made up: the row is marked and the message names the SENSEX", not closed and len(stale) == 1 and "SENSEX settlement price unavailable" in told[0], (closed, stale, told))
    K.tokens.clear(), told.clear(), closed.clear()
    tried(ES.settle_open_rows, sid="TMA_V2", rows=[leg(tradingsymbol="NIFTY26D3126000CE")], kite=K, close_fn=lambda r, **kw: closed.append(kw), stale_fn=lambda r, n: stale.append(n),
          alert=lambda m, s: told.append(m), today=date(2027, 1, 1))
    check("TC-SNXP-0019", "a NIFTY option still settles against NIFTY", 265 not in K.tokens and 256265 in K.tokens and closed and closed[0]["exit_price"] == 100.0 and "NIFTY 15:00–15:30 average 26,100.00" in told[0], (K.tokens, closed, told))

    print("── 5. the day's list of contracts")
    from app.fetcher import instruments_snapshot as IS
    IS.SNAPSHOT_DIR = TMP / "hist"
    ok = tried(IS.snapshot_instruments_for_today, K, today=date(2026, 12, 28))
    bfo, nfo = IS.SNAPSHOT_DIR / "BFO_2026-12-28.csv", IS.SNAPSHOT_DIR / "NFO_2026-12-28.csv"
    check("TC-SNXP-0020", "the Sensex contracts are kept too, in a file of their own and without the other BSE names",
          ok is True and bfo.exists() and SX in bfo.read_text() and "BANKEX" not in bfo.read_text() and nfo.exists() and SX not in nfo.read_text(), (ok, sorted(p.name for p in IS.SNAPSHOT_DIR.glob("*"))))
    K.down = {"BFO"}
    ok = tried(IS.snapshot_instruments_for_today, K, today=date(2026, 12, 29))
    check("TC-SNXP-0021", "BSE's list cannot be read: NSE's file is there as before, and nothing is raised",
          ok is True and (IS.SNAPSHOT_DIR / "NFO_2026-12-29.csv").exists() and not (IS.SNAPSHOT_DIR / "BFO_2026-12-29.csv").exists(), ok)
    K.down = set()

    print("── 6. what only knows NIFTY leaves a Sensex option out and says so")
    from app.risk import gap_risk as GR
    held = lambda s, q: {"id": s, "book": "LIVE", "symbol": s, "short": False, "qty": q, "lots": None, "entry": 400.0, "exit": None, "entry_ts": 0, "exit_ts": None, "open": True, "leg": None}   # noqa: E731
    got = tried(GR.collect, "LIVE", datetime(2026, 12, 28, 15, 20).timestamp(), read=lambda t: [("SNX_V1", [held(SX, 200)], None), ("TMA_V2", [held("NIFTY26D2926000CE", 65)], None)],
                mark=lambda s, t: 100.0, spot=lambda: 26000.0, cfg_for=lambda sid: {"trade_mode": "POSITIONAL"}, settings={"moves": [1000], "limit": 0})
    check("TC-SNXP-0022", "the evening gap line (NIFTY moves by 1,000 points) does not count a Sensex option as a NIFTY one, and lists it as left out",
          isinstance(got, dict) and {"strategy_id": "SNX_V1", "symbol": SX, "why": "not a NIFTY option"} in got["skipped"] and SX not in [l["symbol"] for l in got["legs"]]
          and "NIFTY26D2926000CE" in [l["symbol"] for l in got["legs"]], got)

    print("── 7. the bell")
    from app.event_bus import alert_words as AW
    def say(sym, admin=True):
        said = AW._said([{"id": 1, "ts": 1000.0, "event_type": "ALERT", "strategy_id": "SNX_V1", "symbol": "", "side": None, "mode": "paper", "entry_price": None,
                          "exit_price": None, "pnl": None, "severity": "warning", "code": "LATE_EXIT", "message": f"{sym} sold late"}], admin)[0]
        return f"{said['title']} | {said['text']}"
    got = [tried(say, s) for s in (SX, SX_PE, "SENSEX26DEC85000CE")] + [tried(say, SX, False)]
    check("TC-SNXP-0023", "a Sensex contract is written in words, weekly and monthly; an admin reads Sphinx SNX V1, a standard licence Sphinx",
          "SENSEX 85000 CE 31 Dec" in got[0] and got[0].startswith("Sphinx SNX V1: ") and "SENSEX 85100 PE 7 Jan" in got[1] and "SENSEX 85000 CE Dec" in got[2]
          and got[3].startswith("Sphinx: ") and "SENSEX 85000 CE 31 Dec" in got[3] and not any("SNX_V1" in g or "SENSEX2" in g for g in got), got)

    print("── 8. Sphinx in every list of strategies")
    from app.api import setup_routes as SR, strategy_visibility_routes as SV, telegram_api as TG
    from app.config import account_bindings as AB, lots_whitelist as LW, strategy_display as SD, strategy_loader as SL
    from app.db import paper_trade_squareoff as SQ
    from app.engine.snx_v1 import sphinx_core as CORE
    from app.execution import executor_factory as EF, kill_check as KC, kill_switch as KS
    from app.license import license_state as LS
    from app.services import still_working as SW
    from app.strategy.strategy_registry import STRATEGIES
    S = "SNX_V1"
    where = {"registry": S in STRATEGIES and STRATEGIES[S]["enabled"], "names": SD.STRATEGY_DISPLAY.get(S) == ("SNX V1", "Sphinx"), "settings": S in SL.DEFAULT_STRATEGY_CONFIGS,
             "lots": LW.LOTS_PATHS.get(S) == ["lots"], "Dashboard and Fleet": S in FT.FLEET_IDS, "hidden when OFF": S in SV.IDS, "Setup": S in SR.ORDER,
             "Telegram switches": S in TG._ALL_STRATEGY_IDS, "KILL": S in KS.KILL_STRATEGIES and S in KS._VERIFIERS, "KILL's second look": S in KC.ONE_LEG,
             "held overnight": S in SQ.OVERNIGHT_EXEMPT_STRATEGIES, "still working": S in SW.RULES, "closing job": SW.CLOSING_JOBS.get("snx_v1_eod_backstop") == (S,)}
    check("TC-SNXP-0024", "Sphinx is in every list Beacon and Ember are in", all(where.values()), [k for k, v in where.items() if not v])
    mine, fixed = SL.DEFAULT_STRATEGY_CONFIGS[S], CORE.FLAT_DEFAULTS
    check("TC-SNXP-0025", "Settings holds the mode (PAPER), the lots and the four switches, nothing of the rules, and every value is the one the backtest uses",
          set(mine) == {"trade_execution_mode", "lots", "lot_size", "weekend_on", "evening_on", "morning_on", "break_on"} and mine["trade_execution_mode"] == "PAPER"
          and {k: v for k, v in mine.items() if k in fixed and fixed[k] != v} == {}, (mine, {k: fixed.get(k) for k in mine}))
    cfg, bad = SL.load_strategy_config_ex(S)
    check("TC-SNXP-0026", "a machine that has no Sphinx settings yet: PAPER, 10 lots, all four trades on, and the file is written",
          not bad and cfg == mine and (TMP / ".scalp-app" / "strategies" / "SNX_V1.json").exists(), (cfg, bad))
    import json as _json                                       # ── SNX_WEEKEND_20261229 ── the settings an earlier version saved: no weekend switch in them
    f = TMP / ".scalp-app" / "strategies" / "SNX_V1.json"
    f.write_text(_json.dumps({"trade_execution_mode": "LIVE", "lots": 1, "lot_size": 0, "evening_on": True, "morning_on": False, "break_on": True}), encoding="utf-8")
    old, bad = SL.load_strategy_config_ex(S)
    check("TC-SNXP-0045", "settings saved before there was a weekend trade: it is on, and the mode, the lots and the other switches stay as they were saved",
          not bad and old == {**mine, "trade_execution_mode": "LIVE", "lots": 1, "weekend_on": True, "morning_on": False}, (old, bad))
    held_over = {}
    for wk, ev in ((True, True), (True, False), (False, True), (False, False)):
        SL.save_strategy_config(S, {**mine, "weekend_on": wk, "evening_on": ev})
        held_over[(wk, ev)] = tried(SW._should_be_flat, S)
    SL.save_strategy_config(S, mine)
    check("TC-SNXP-0027", "a position after the close is expected while the weekend or the evening trade is on, and a fault when both are off",
          held_over == {(True, True): False, (True, False): False, (False, True): False, (False, False): True}, held_over)
    import app.db.sqlite as _conn_mod                          # ── SNX_WEEKEND_20261229 ──
    keep_conn = _conn_mod.get_conn
    mem = sqlite3.connect(":memory:")
    mem.execute("CREATE TABLE paper_trades (strategy_name TEXT, exit_price REAL, trade_class TEXT, trade_mode TEXT)")
    SL.save_strategy_config(S, {**mine, "weekend_on": False, "evening_on": False})
    got = []
    try:
        _conn_mod.get_conn = lambda: mem
        for row in (("SNX_V1", None, "break", "LIVE"), ("SNX_V1", 90.0, "weekend", "LIVE"), ("SNX_V1", None, "weekend", "PAPER"), ("SNX_V1", None, "weekend", "LIVE"), ("SNX_V1", None, "evening", "LIVE")):
            mem.execute("DELETE FROM paper_trades")
            mem.execute("INSERT INTO paper_trades VALUES (?,?,?,?)", row)
            got.append(tried(SW._should_be_flat, S))
        _conn_mod.get_conn = lambda: 1 / 0
        got.append(tried(SW._should_be_flat, S))
    finally:
        _conn_mod.get_conn = keep_conn
        SL.save_strategy_config(S, mine)
    check("TC-SNXP-0044", "with both night trades switched off meanwhile, a real weekend or evening option that is still held is expected after the close; a break trade or a paper row is not", got == [True, True, True, False, False, True], got)

    print("── 9. the licence, and the account its orders go to")
    keep = (LS.LICENSE_STATUS, LS.ENTITLEMENTS)
    LS.LICENSE_STATUS = next(iter(LS._USABLE))
    LS.ENTITLEMENTS = {"strategies": ["*"], "ui_level": "admin"}
    admin = LS.license_allows_strategy(S)
    LS.ENTITLEMENTS = {"strategies": ["VET_V1", "EMC_V1"], "ui_level": "standard"}
    friend = LS.license_allows_strategy(S)
    LS.LICENSE_STATUS, LS.ENTITLEMENTS = keep
    check("TC-SNXP-0028", "an admin licence (\"*\") runs Sphinx without a change on the licence server; a licence with a list of strategies does not", admin is True and friend is False, (admin, friend))
    AB.load_bindings = lambda: {S: "ANGELONE", "ORB_V1": "ANGELONE"}
    check("TC-SNXP-0029", "Sphinx cannot be put on Account 2 (Angel One knows NSE's contracts only), whatever the file says",
          S not in AB.BINDABLE_STRATEGIES and AB.resolve_broker(S) == EF.get_broker_for_strategy(S) == "ZERODHA" and AB.resolve_broker("ORB_V1") == "ANGELONE", AB.resolve_broker(S))
    from app.execution.strategy_executor import StrategyExecutor
    ex = tried(EF.get_executor_for_strategy, S)
    check("TC-SNXP-0030", "its orders pass the same guard as every LIVE strategy's (Stop button, loss limit, KILL, the other side held)", isinstance(ex, StrategyExecutor) and ex.broker == "ZERODHA", ex)
    from app.execution import broker_truth as BT
    sent, was = [], AG.refuse_order
    AG.refuse_order = lambda sid, side, sym: "no new trades today (pressed at 10:00)" if sid == S else None
    if isinstance(ex, StrategyExecutor):
        ex._routers["ZERODHA"] = NS(place_buy=lambda *a, **k: sent.append(a))
    try:
        ex.place_buy(SX, 1, 200)
        said = "sent"
    except BT.OpenRefused as e:
        said = str(e)
    except Exception as e:
        said = f"{type(e).__name__}: {e}"
    AG.refuse_order = was
    check("TC-SNXP-0031", "\"no new trades today\" pressed: a LIVE buy of Sphinx is refused and nothing reaches Zerodha", not sent and "no new trades today" in said, (sent, said))

    print("── 10. the names the app starts it by")
    import importlib
    api = (APP / "api_server.py").read_text(encoding="utf-8")
    asked = [m for m in re.findall(r"from (app\.\S+) import (\w+)", api) if "snx" in m[0] or "sphinx" in m[0]]
    miss = [f"{mod}.{n}" for mod, n in asked if not hasattr(tried(importlib.import_module, mod), n)]
    check("TC-SNXP-0032", "api_server starts Sphinx behind its own guard (a wrong name would only be a line in the log): route, engine and closing job are there",
          len(asked) == 3 and not miss, (asked, miss))
    RT = tried(importlib.import_module, "app.engine.snx_v1.sphinx_runtime")
    check("TC-SNXP-0033", "KILL, the closing job and the state route find the running manager and engine", all(hasattr(RT, n) for n in ("_MANAGER", "get_snx_manager", "get_snx_engine", "snx_v1_runtime")), RT)
    paths = [getattr(r, "path", "") for r in getattr(getattr(tried(importlib.import_module, "app.api.snx_state_routes"), "router", None), "routes", [])]
    check("TC-SNXP-0034", "the panel's two routes", {"/api/snx/state", "/api/snx/square_off"} <= set(paths), paths)

    print("── 11. what goes into the app")
    build = {"desktop/build-scalp.sh": 2, ".github/workflows/build-release.yml": 3}
    lost = []
    need = [f"app.engine.snx_v1.{p.stem}" for p in (APP / "engine" / "snx_v1").glob("sphinx_*.py")] + [
        "app.api.snx_state_routes", "app.jobs.snx_live_eod", "app.utils.fo_exchange", "app.backtest.snx.backtest_snx_runner"]
    for f, times in build.items():
        t = (REPO / f).read_text(encoding="utf-8")
        lost += [f"{f}: {m} {t.count(m)}x" for m in need if t.count(m) < times]
    check("TC-SNXP-0035", "both build scripts stop when a Sphinx module is missing from the finished app", not lost, lost)

    print("── 12. the chart of a trade")
    from app.backtest.replay import live_replay as LR
    from app.backtest.replay import replay_core as RC
    from app.marketdata.market_indices_state import MarketIndicesState as MIS
    BT_DB = TMP / "chart" / "backtest.db"
    (BT_DB.parent / "corpus").mkdir(parents=True)
    at = lambda d, h, m: int(datetime(2026, 12, d, h, m).timestamp())   # noqa: E731

    def candles(path, index, symbol, level, days):
        c = sqlite3.connect(path)
        c.execute("CREATE TABLE backtest_candles_1m (instrument_token INTEGER, ts INTEGER, underlying TEXT, tradingsymbol TEXT, instrument_type TEXT, strike REAL,"
                  " expiry TEXT, open REAL, high REAL, low REAL, close REAL, volume INTEGER, oi INTEGER, PRIMARY KEY(instrument_token, ts))")
        c.executemany("INSERT INTO backtest_candles_1m VALUES (?,?,?,?,'SPOT',0,'',?,?,?,?,0,0)",
                      [(1, at(d, 9, 15) + 60 * i, index, symbol, level, level + 5, level - 5, level + 1) for d in days for i in range(375)])
        c.commit()
        c.close()

    candles(BT_DB, "NIFTY", "NIFTYSPOT", 26000.0, (22, 23, 24))
    candles(BT_DB.parent / "corpus" / "SENSEX.db", "SENSEX", "SENSEXSPOT", 85000.0, (23, 24))
    candles(BT_DB.parent / "corpus" / "BANKNIFTY.db", "BANKNIFTY", "BANKNIFTYSPOT", 62000.0, (23, 24))
    asked = []

    class ChartKite:
        def historical_data(self, instrument_token, *a, **k):
            asked.append(instrument_token)
            return [{"date": datetime(2026, 12, 28, 9, 20), "open": 400.0, "high": 410.0, "low": 395.0, "close": 405.0, "volume": 40, "oi": 10}]

    keep = (RC.runs_db_path, LR._now_ts, LR._kite, LR._read_ltp, LR._TRACKER_THREAD, LR._sessions, LR.live_session)
    RC.runs_db_path = lambda: str(BT_DB)
    LR._now_ts, LR._kite, LR._TRACKER_THREAD = (lambda: at(28, 10, 15)), (lambda: ChartKite()), False
    LR._read_ltp = lambda ident: (26111.0, float(at(28, 10, 15))) if ident == LR.SPOT_IDENT else (412.5, float(at(28, 10, 15))) if not ident.startswith("SPOT:") else None
    LR.live_session = lambda now=None: True
    try:
        row = lambda sym: {"symbol": sym, "token": 777, "strategy_name": S, "trade_mode": "PAPER", "entry_time": at(28, 9, 40), "entry_price": 400.0, "qty": 200,   # noqa: E731
                           "trade_direction": "LONG", "state": "OPEN"}
        t = tried(LR.to_trade, row(SX), "trades", LR._Meta(str(BT_DB)))
        n = tried(LR.to_trade, row(NF), "trades", LR._Meta(str(BT_DB)))
        said = lambda x: (x.get("underlying"), x.get("instrument_type"), x.get("strike"), x.get("expiry")) if isinstance(x, dict) else x   # noqa: E731
        check("TC-SNXP-0036", "the chart reads a Sensex contract as one: index, side, strike, expiry",
              said(t) == ("SENSEX", "CE", 85000.0, "2026-12-31") and said(n) == ("NIFTY", "CE", 26000.0, "2026-12-29"), (said(t), said(n)))
        notes = tried(LR.ensure_candles, [t], (t.get("underlying") if isinstance(t, dict) else None) or "NIFTY")
        rec = [str(x) for x in TMP.rglob("NIFTY.db")]
        put = [r for x in rec for r in sqlite3.connect(x).execute("SELECT underlying, tradingsymbol FROM backtest_candles_1m WHERE tradingsymbol LIKE 'SENSEX%'")]
        dl = sqlite3.connect(BT_DB.parent / "corpus" / "SENSEX.db").execute("SELECT COUNT(*) FROM backtest_candles_1m").fetchone()[0]
        check("TC-SNXP-0037", "opening the chart of a Sphinx trade asks Kite for the Sensex and the option, and writes no Sensex candle into the NIFTY recorder or the download",   # ── REPLAY_OWN_INDEX_20261228 ──
              {265, 777} == set(asked) and not put and dl == 750, (asked, put, dl, notes))
        w = tried(LR.build_watch, S, fill=False, live=True)
        ok = isinstance(w, dict) and w.get("ok")
        closes = {round(b[4]) for b in w["spot"]["bars"]} if ok else set()
        check("TC-SNXP-0038", "its chart without a trade shows Sensex candles, and never NIFTY's price as the live one",
              ok and closes <= {85001, 405} and 85001 in closes and w["live"]["spot_ltp"] is None and not [o for o in w["spot"]["overlays"] if o.get("kind") == "live"],
              w if not ok else (closes, w.get("live")))
        w = tried(LR.build_watch, "VET_V1", fill=False, live=True)
        ok = isinstance(w, dict) and w.get("ok")
        check("TC-SNXP-0039", "… and a NIFTY strategy's chart still shows NIFTY with its live price", ok and w["live"]["spot_ltp"] == 26111.0 and {round(b[4]) for b in w["spot"]["bars"]} >= {26001},
              w if not ok else w.get("live"))
        w = tried(LR.build_watch, "BB_V3", fill=False, live=True)   # ── LIVE_CHART_FIX_20261228 ── (DEF-370)
        ok = isinstance(w, dict) and w.get("ok")
        closes = {round(b[4]) for b in w["spot"]["bars"]} if ok else set()
        check("TC-SNXP-0043", "… and Beacon's chart without a trade shows BankNifty candles, without NIFTY's price on them",
              ok and closes == {62001} and w["live"]["spot_ltp"] is None and not [o for o in w["spot"]["overlays"] if o.get("kind") == "live"],
              w if not ok else (closes, w.get("live")))
    finally:
        RC.runs_db_path, LR._now_ts, LR._kite, LR._read_ltp, LR._TRACKER_THREAD, LR._sessions, LR.live_session = keep

    print("── 13. a LIVE trade in the real tables")
    from app.db.migrations.runner import run_migrations
    from app.event_bus.audit_logger import audit_muted
    from app.recon import recon_core as RX
    book = TMP / "book.db"
    live = sqlite3.connect(book, isolation_level=None, check_same_thread=False)
    live.row_factory = sqlite3.Row
    with audit_muted():
        run_migrations(live)
    PT.get_conn = lambda: live
    CR._db_path = FT._db_path = lambda: str(book)
    PT.insert_paper_trade(paper_trade_id="L1", strategy_name=S, trade_mode="LIVE", symbol=SX, token=777, side="CE", entry_price=400.0, candle_ts=at(28, 9, 40),
                          sl_price=352.0, tp_price=700.0, rr=6.25, lots=10, lot_size=20, qty=200, trade_direction="LONG", group_id="SNX", trade_class="morning")
    qty, who, unread = tried(RX.app_book, [S])
    there = RX.broker_book(K)
    check("TC-SNXP-0040", "the check of the app against Zerodha counts an open LIVE Sphinx trade on both sides: 200 units here, 200 there", qty == {SX: 200} == {SX: there.get(SX)} and who == {SX: {S: 200}} and not unread,
          (qty, who, unread, there))
    from app.api import telegram_summary_data as TS
    TS.get_conn = lambda: live
    PT.close_paper_trade(paper_trade_id="L1", exit_price=450.0, exit_reason="TIME")
    card = [r for r in tried(TS._live_rows) if "Sphinx" in json.dumps(r.__dict__, default=str)]
    check("TC-SNXP-0041", "sold again it is on the evening card in Telegram under Live, with BSE's charges taken off",
          len(card) == 1 and any(isinstance(v, float) and abs(v - (10000.0 - a.total_charges)) < 0.02 for v in card[0].__dict__.values()), [r.__dict__ for r in card])
finally:
    shutil.rmtree(TMP, ignore_errors=True)

print()
if FAILS:
    print(f"FAILED {len(FAILS)} of {DONE[0]}: {FAILS}")
    sys.exit(1)
print(f"ALL {DONE[0]} CHECKS PASSED")
