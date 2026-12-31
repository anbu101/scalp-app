# monitor_server/test_screener.py — ── STOCK_SCREENER_20261231 ── (TD-434) TC-SCREEN-0001…0028, 0035, 0036, 0042
#
# The Stock screener: the rules on made-up stocks, the hours written down, splits, the safe sides, Telegram, the page, the app's
# data and the door for the 10-year highs. No network: NSE's servers are stand-ins, the web part is the real FastAPI app.
#   python3 monitor_server/test_screener.py
import atexit
import json
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="monsrv_scr_"))
(TMP / "secrets").mkdir()
atexit.register(shutil.rmtree, TMP, True)
os.environ.update(MONSRV_DB=str(TMP / "monitor.db"), MONSRV_LICENSE_DB=str(TMP / "licenses.db"), MONSRV_SECRETS_DIR=str(TMP / "secrets"),
                  MONSRV_LICENSE_TELEGRAM=str(TMP / "tg.json"), MONSRV_INSECURE_COOKIE="1", MONSRV_NO_WATCHER="1", MONSRV_LATEST_URLS="",
                  MONSRV_NEW_MACHINES="auto", MONSRV_NSE_LIVE="http://127.0.0.1:9/", MONSRV_NSE_EOD="http://127.0.0.1:9/")
sys.path.insert(0, str(HERE))
FAILS, OK = [], [0]


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:300]}]")


with sqlite3.connect(TMP / "licenses.db") as c:
    c.execute("CREATE TABLE licenses (key TEXT PRIMARY KEY, label TEXT, tier TEXT, machine_id TEXT, revoked INTEGER)")
    c.executemany("INSERT INTO licenses VALUES (?,?,?,?,?)", [("KEY-ANBU", "Anbu main", "ADMIN", "HW-ANBU", 0), ("KEY-RAVI", "Ravi", "STANDARD", "HW-RAVI", 0)])

import httpx      # noqa: E402
import uvicorn    # noqa: E402
import auth       # noqa: E402
import relay      # noqa: E402
import screener as X   # noqa: E402
import server     # noqa: E402
import store      # noqa: E402

relay._ensure_worker = lambda: None
store.init_db()
X.init()
TODAY = "2026-12-30"                         # a Wednesday


def ts(hm, day=TODAY):
    return datetime.strptime(f"{day} {hm}", "%Y-%m-%d %H:%M").replace(tzinfo=store.IST).timestamp()


def days_before(n, day=TODAY):
    out, d = [], date.fromisoformat(day)
    while len(out) < n:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            out.append(d.isoformat())
    return out[::-1]


def stock(n=260, start=100.0, step=0.12, wave=1.0, vol=1000.0):
    """A stock that climbs a little and swings: two days up, one day down. → [(day, o, h, l, c, pc, v)]"""
    rows, c = [], start
    for i, d in enumerate(days_before(n)):
        o, pc = c, c
        c = round(c + (wave if i % 3 else -1.45 * wave) + step, 2)
        rows.append((d, o, max(o, c) + 0.2, min(o, c) - 0.2, c, pc, vol))
    return rows


def quote(sym, c, pc, v=5000.0, at="11:30", h=None, lo=None):
    return {"symbol": sym, "o": pc, "h": h or max(c, pc), "l": lo or min(c, pc), "c": c, "pc": pc, "v": v, "ts": ts(at)}


ROWS = stock()
LAST = ROWS[-1][4]
TOP20 = max(r[2] for r in ROWS[-20:])
UP = round(TOP20 + 0.6, 2)


def hours_at(price, day_rows):
    return {(d[0], b): (price, 0.0) for d in day_rows for b in range(7)}


print("== the rules")
low = X.build("AAA", ROWS, hours_at(LAST - 1, ROWS[-40:]), set())
q = quote("AAA", UP, LAST)
crossing = {0: (LAST - 2, 5.0), 1: (UP, 5.0)}      # 11:30: the 10:15 candle ended below the average, the 11:15 one above it
r = X.check(low, q, crossing)
check("TC-SCREEN-0001 the last finished hour closed above its 20-hour average and the one before did not, all daily rules pass: a match", r["EMA20"], r)
later = X.check(low, {**q, "ts": ts("13:30")}, {**crossing, 2: (UP, 1.0), 3: (UP, 1.0)})
check("TC-SCREEN-0002 two hours later the exact rule no longer matches, \"any time today\" still does (the hour that ended 11:15)",
      not later["EMA20"] and later["EMA20_any"] == 1, later)
check("TC-SCREEN-0003 without 1.5 times the average volume: no match", not X.check(low, {**q, "v": 1500.0}, crossing)["EMA20"]
      and X.check(low, {**q, "v": 1700.0}, crossing)["EMA20"])
check("TC-SCREEN-0004 at or below the highest price of the 20 days before: no match", not X.check(low, {**q, "c": TOP20}, crossing)["EMA20"])
steep = X.build("AAA", stock(wave=0.2, step=0.6), {}, set())
rs = X.check(steep, quote("AAA", steep["c"] + 4, steep["c"]), crossing)
check("TC-SCREEN-0005 RSI of 70 or more: not in the 20 EMA screen, but in the breakout screen", rs["rsi"] >= 70 and rs["EMA20_any"] is None and rs["HIGH"], rs)
gone = X.check(low, q, {1: (UP, 5.0)})
far = X.check(low, q, {0: (LAST - 2, 5.0), 1: (UP, 700.0)})
check("TC-SCREEN-0006 an hour nobody wrote down, or a price 11 minutes from its end, is never taken for a cross", not gone["EMA20"] and not far["EMA20"], (gone, far))

print("== the 10-year high")
d0 = ROWS[-1][0]
above = X.build("AAA", ROWS, {}, set(), (UP + 50, "2019-01-04", "2016-12-30", d0))
under = X.build("AAA", ROWS, {}, set(), (UP - 0.01, "2019-01-04", "2016-12-30", d0))
ra, ru = (X.check(s, q, {}) for s in (above, under))
check("TC-SCREEN-0007 above the 52-week high but below the high of 2019: no breakout", low["y"] < UP and not ra["HIGH"], ra)
check("TC-SCREEN-0008 one paisa above the 10-year high: a breakout, with the old high and its day", ru["HIGH"] and ru["top_day"] == "2019-01-04" and ru["whole"], ru)

print("== splits and missing days")
half = [(d, o / 2, h / 2, lo / 2, c / 2, pc / 2 if i > 199 else pc / 2, v * 2) if i >= 200 else (d, o, h, lo, c, pc, v)
        for i, (d, o, h, lo, c, pc, v) in enumerate(ROWS)]
s1, s2 = X.build("AAA", half, {}, set()), X.build("AAA", ROWS, {}, set())
check("TC-SCREEN-0009 a 1:1 bonus inside the history changes no figure (in the new prices)",
      all(abs(s1[k] - s2[k] / 2) < 0.02 for k in ("c", "s199", "y", "top", "ema")) and abs(s1["v19"] - 2 * s2["v19"]) < 1e-6 and abs(s1["adx"] - s2["adx"]) < 0.3, (s1, s2))
rx = X.check(low, {**quote("AAA", UP / 2, LAST / 2, v=10000.0)}, {0: ((LAST - 2) / 2, 5.0), 1: (UP / 2, 5.0)})
check("TC-SCREEN-0010 on the morning of a split the old figures are taken in the new prices: the same answer", {k: rx[k] for k in ("EMA20", "HIGH", "volx")}
      == {k: r[k] for k in ("EMA20", "HIGH", "volx")} and abs(rx["rsi"] - r["rsi"]) < 0.2, (rx, r))
old = X.build("AAA", half[:230], {}, set(), (300.0, "2019-01-04", "2016-12-30", half[150][0]))
check("TC-SCREEN-0011 a split after the 10-year high was read halves it too", abs(old["top"] - 150) < 0.01, old["top"])

print("== the hours")
check("TC-SCREEN-0012 candles end at 10:15 … 15:15 and 15:30; a price at 10:16 is the 09:15 candle's close as well",
      [X.bar_of(m) for m in (555, 614, 615, 929, 930, 950)] == [0, 0, 1, 6, 6, 6] and X.readings(ts("10:16")) == [(1, 3540.0), (0, 60.0)]
      and X.readings(ts("10:18")) == [(1, 3420.0)], X.readings(ts("10:16")))
X.note_hours([{"symbol": "HHH", "c": 1.0, "ts": ts("10:11")}], TODAY)
X.note_hours([{"symbol": "HHH", "c": 2.0, "ts": ts("10:16")}], TODAY)
with X.conn() as c:
    hh = {x["bar"]: x["c"] for x in c.execute("SELECT * FROM hourly WHERE symbol='HHH'")}
check("TC-SCREEN-0013 of two prices the one nearer to the end of the hour stays", hh == {0: 2.0, 1: 2.0}, hh)

print("== a scan")
SYMS = [f"S{i:02d}" for i in range(24)] + ["GOLDBEES"]
with X.conn() as c:
    c.executemany("INSERT INTO stocks (symbol,name,filled) VALUES (?,?,?)", [(s, "Name <b> " + s, TODAY) for s in SYMS])
for s in SYMS:
    X.put_days([(s, *r_) for r_ in ROWS])
X.load()
at = [quote(s, LAST, LAST) for s in SYMS]
at[0], at[24] = quote("S00", UP, LAST), quote("GOLDBEES", UP, LAST)
new = X.scan(at, ts("11:30"))
check("TC-SCREEN-0014 a breakout whose 10-year high is not known yet is on the page and says so, and is not sent", new == []
      and [x["symbol"] for x in X.view(TODAY, now=ts("11:31"))["screens"][1]["rows"]] == ["GOLDBEES", "S00"], new)
check("TC-SCREEN-0015 the portal asks for the 10-year high of a stock, never of a fund",
      "S00" in X.need_highs(ts("18:00")) and "GOLDBEES" not in X.need_highs(ts("18:00")))
was = X.STATE["S05"]["y"]
X.STATE["S05"]["y"] = was * 2                # half of its high: far away
order = X.need_highs(ts("18:00"))
X.STATE["S05"]["y"] = was
check("TC-SCREEN-0036 every stock is asked for, the ones near their high first", order[-1] == "S05" and len(order) == 24, order)
n = X.take_highs([{"symbol": s, "high": UP - 0.1, "day": "2019-01-04", "from": "2016-12-30", "asof": d0} for s in SYMS]
                 + [{"symbol": "S01", "high": "x", "day": "2019-01-04"}, "junk"], {"S00": "New name"})
new = X.scan(at, ts("11:33"))
check("TC-SCREEN-0016 once it is known the match goes out, one time only, and a fund never does",
      n == 25 and [x["symbol"] for x in new] == ["S00"] and X.scan(at, ts("11:36")) == [], (n, new))
text = X.message(new)
check("TC-SCREEN-0017 the message says the stock, price, day's change, volume, RSI and the old high with its day",
      all(w in text for w in ("All-time high breakout", "<b>S00</b> ₹", "volume", "RSI", "old high", "04 Jan 2019", "/screener")), text)
at[0] = quote("S00", LAST - 1, LAST)
X.scan(at, ts("11:39"))
row = X.view(TODAY, now=ts("11:40"))["screens"][1]["rows"][1]
check("TC-SCREEN-0018 a stock that fell back stays listed as \"no longer\", with the price of the match and the price now",
      row["symbol"] == "S00" and not row["on_now"] and row["px"] == UP and row["last"] == LAST - 1 and row["since"] < 0, row)
stale = X.scan([{**quote(s, UP * 1.02, LAST * 1.01), "ts": ts("11:42")} for s in SYMS], ts("11:42"))
check("TC-SCREEN-0019 when yesterday is missing for the whole market nothing is matched and the page says why", stale == []
      and "Yesterday's prices" in X.view(TODAY, now=ts("11:42"))["notes"][0], X.STATUS)

fund = [("PVTBANK", "KOTAKMAMC - PVTBANK"), ("SBIMID150", "SBIAMC-SBIMID150"), ("GILT10BETA", "UTI NIFTY 10 YR BENCHMARK G-SEC ETF"), ("LIQUIDSHRI", None)]
firm = [("HDFCAMC", "HDFC AMC"), ("ABSLAMC", "ADIT BIRL SUN LIF AMC"), ("DCAL", "DISHMAN CARBO AMCIS"), ("SCPL", "SHEETAL COOL PRODUCTS"), ("GOLDTECH", "AION-TECH SOLUTIONS"), ("NEW", None)]
check("TC-SCREEN-0035 a fund that Kite names after its fund house is a fund, the fund houses themselves are companies", all(X.is_fund(*f) for f in fund)
      and not any(X.is_fund(*f) for f in firm), [f for f in fund if not X.is_fund(*f)] + [f for f in firm if X.is_fund(*f)])

print("== NSE's servers as stand-ins: the history, the day, a holiday")
calls = []


def fake(url, name, args, tries=4):
    calls.append((name, args))
    if name == "get_stock_history":
        if args["symbol"] == "NOBODY":
            raise X.NoAnswer(name)
        if args["symbol"] == "BROKEN":
            raise OSError("502")
        rows = [r_ for r_ in ROWS if r_[0] <= args.get("endDate", "9999")][-65:]
        return {"data": [{"series": "EQ", "date": d, "open": o, "high": h, "low": lo, "close": c, "prevClose": pc, "volume": v}
                         for d, o, h, lo, c, pc, v in rows], "next_end_date": (date.fromisoformat(rows[0][0]) - timedelta(days=1)).isoformat() if rows else None}
    if name == "get_bulk_quote":
        return {"quotes": [{"symbol": s, "date": d0, "open": 1, "high": 3, "low": 1, "close": 2, "prev_close": 2, "volume": 9} for s in args["symbols"]]}
    return {"stocks": [{"symbol": "RELIANCE", "series": "EQ", "openPrice": 1, "highPrice": 1, "lowPrice": 1, "lastTradedPrice": 1, "preClosePrice": 1,
                        "volume": 1, "latestTimestamp": "2026-12-24 15:59:00"}]}


real, X.call = X.call, fake
with X.conn() as c:
    c.executemany("INSERT INTO stocks (symbol,turnover) VALUES (?,?)", [("NEWONE", 5), ("NOBODY", 9), ("BROKEN", 1)])
done, left = X.fill(ts("17:00"))
again = X.fill(ts("17:10"))
with X.conn() as c:
    f = {r_["symbol"]: r_["filled"] for r_ in c.execute("SELECT symbol,filled FROM stocks WHERE symbol IN ('NEWONE','NOBODY','BROKEN')")}
check("TC-SCREEN-0020 the history is filled once; a stock NSE does not know waits a day, one that failed is asked again at once",
      (done, left) == (2, 1) and "NEWONE" in X.STATE and f == {"NEWONE": TODAY, "NOBODY": "?" + TODAY, "BROKEN": None} and again == (0, 1), (done, left, again, f))
X.meta("official", ROWS[-2][0])
got = X.update_days(ts("18:00"))
with X.conn() as c:
    b = c.execute("SELECT c FROM daily WHERE symbol='S05' AND day=?", (d0,)).fetchone()["c"]
X.own_day([quote("S05", 77.0, 77.0)], d0)
with X.conn() as c:
    b2 = c.execute("SELECT c FROM daily WHERE symbol='S05' AND day=?", (d0,)).fetchone()["c"]
check("TC-SCREEN-0021 the evening takes NSE's official day in blocks of 50, and our own copy never replaces it", got == d0 and b == b2 == 2.0
      and all(len(a["symbols"]) <= 50 for n_, a in calls if n_ == "get_bulk_quote"), (got, b, b2))
calls.clear()
w = X.market_tick(ts("10:00", "2026-12-25"))
check("TC-SCREEN-0022 on a holiday one letter is asked, nothing is scanned and it waits", w == 300 and len(calls) == 1 and X.meta("open_day") is None, (w, calls))
X.call = real

print("== Telegram")
sent = []
relay._q.put_nowait = lambda item: sent.append(item)
hit = {"screen": "HIGH", "symbol": "M&M", "name": "", "px": 1234567.5, "ts": ts("12:00"), "rsi": 66.0, "adx": 30.0, "volx": 2.0, "pct": -0.4,
       "top": 1.0, "top_day": None}
(TMP / "secrets" / "monitor.json").write_text(json.dumps({"bot_token": "T", "telegram_targets": [{"chat_id": "-1"}]}))
X.tell([hit])
silent = list(sent)
(TMP / "secrets" / "monitor.json").write_text(json.dumps({"bot_token": "T", "telegram_targets": [{"chat_id": "-1"}], "screener_targets": [{"chat_id": "-2"}]}))
sent.clear()
X.tell([hit])
own = list(sent)
(TMP / "secrets" / "monitor.json").write_text(json.dumps({"bot_token": "T", "telegram_targets": [{"chat_id": "-1"}], "screener_telegram": False}))
sent.clear()
X.tell([hit])
check("TC-SCREEN-0023 the fleet's channel gets it without a sound, a chat of its own with one, and it can be switched off",
      isinstance(silent[0], dict) and silent[0]["chat_id"] == "-1" and own[0][1] == "-2" and len(own) == 1 and sent == [], (silent, own, sent))
check("TC-SCREEN-0024 M&amp;M, Indian grouping, and 40 matches become 15 lines and \"25 more\"", "M&amp;M</b> ₹12,34,567.50 (−0.4%)" in own[0][2]
      and X.message([{**hit, "symbol": f"Z{i}"} for i in range(40)]).count("volume") == 15 and "… and 25 more" in X.message([{**hit, "symbol": f"Z{i}"} for i in range(40)]), own)

print("== the website, the app and the door for the highs")
s = socket.socket()
s.bind(("127.0.0.1", 0))
PORT = s.getsockname()[1]
s.close()
uv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=PORT, log_level="warning"))
threading.Thread(target=uv.run, daemon=True).start()
while not uv.started:
    time.sleep(0.05)
api = httpx.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=10)
import users as U   # noqa: E402,F401
import app_fleet, pages   # noqa: E401,E402
with store.conn() as c:
    c.execute("INSERT INTO users (username,pw_hash,totp_secret,role,created_at) VALUES ('friend','x','x','viewer',0)")
    c.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?)", (auth._hash("TOK") if hasattr(auth, "_hash") else __import__("hashlib").sha256(b"TOK").hexdigest(),
                                                             "friend", "CSRF", time.time(), time.time(), ""))
p0, a0 = api.get("/screener", follow_redirects=False), api.get("/api/v1/app/screener")
check("TC-SCREEN-0025 without a sign-in: the login page, and a refusal for the app", p0.status_code == 303 and a0.status_code == 401, (p0.status_code, a0.status_code))
ck, be = {"Cookie": f"{auth.COOKIE}=TOK"}, {"Authorization": "Bearer TOK"}
p1, a1 = api.get(f"/screener?day={TODAY}", headers=ck), api.get(f"/api/v1/app/screener?day={TODAY}&any=1", headers=be)
j = a1.json()
check("TC-SCREEN-0026 a normal Fleet login (viewer) sees the page: both screens, the rows, no script from a company's name", p1.status_code == 200
      and all(w in p1.text for w in ("20 EMA crossover", "All-time high breakout", "S00", "no longer", "Name &lt;b&gt; GOLDBEES", 'href="/screener" class=on'))
      and "Name <b>" not in p1.text, p1.text[-1500:])
check("TC-SCREEN-0027 the app reads the same rows and words", a1.status_code == 200 and j["ok"] and [x["symbol"] for x in j["screens"][1]["rows"]] == ["GOLDBEES", "S00"]
      and j["head"] in p1.text and j["wide"] is True, str(j)[:300])
for k, m in (("KEY-ANBU", "HW-ANBU"), ("KEY-RAVI", "HW-RAVI")):
    api.post("/api/v1/ingest", json={"key": k, "machine_id": m, "app_version": "12.0.150", "epoch": "E", "events": []})
H = "/api/v1/screener/highs"
ok = api.post(H, json={"key": "KEY-ANBU", "machine_id": "HW-ANBU", "highs": [{"symbol": "S02", "high": 5.0, "day": "2020-01-01", "from": "2016-12-30", "asof": d0}]})
no = [api.post(H, json={"key": k, "machine_id": m}).status_code for k, m in (("KEY-RAVI", "HW-RAVI"), ("KEY-ANBU", "HW-OTHER"), ("NONE", "X"))] + [api.post(H, content=b"[").status_code]
check("TC-SCREEN-0028 only an admin's licence on its own machine may bring highs; others and junk are refused", ok.json().get("saved") == 1 and isinstance(ok.json()["need"], list)
      and no == [401, 401, 401, 400], (ok.text[:200], no))
with store.conn() as c:
    c.execute("UPDATE devices SET membership='out' WHERE key='KEY-ANBU'")
out = api.post(H, json={"key": "KEY-ANBU", "machine_id": "HW-ANBU"})
check("TC-SCREEN-0042 the admin's Mac may bring highs also after it was taken out of the fleet",
      not any(d["key"] == "KEY-ANBU" for d in store.devices()) and out.status_code == 200 and isinstance(out.json().get("need"), list), out.text[:200])
uv.should_exit = True
print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
