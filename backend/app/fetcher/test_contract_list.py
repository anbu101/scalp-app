# backend/app/fetcher/test_contract_list.py
#
# ── CONTRACT_LIST_20261229 ── (TD-416, DEF-402) Zerodha's contract list is never downloaded inside an entry or an adjustment.
# In December 2026 the 24-hour rule let the list run out at 09:16 / 09:18, and the 4 to 12 s of the download ran inside real entries.
# The REAL loader, the REAL scheduled job and the REAL lot-size cache; Kite and the clock are stand-ins.
#   python3 scripts/run_suites.py backend/app/fetcher/test_contract_list.py          TC-CLIST-0001 … 0017
import os
import re
import sys
import tempfile
import threading
import time
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("SCALP_TEST_MODE", "1")
APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP.parent))

SAID = []
import app.event_bus.audit_logger as AL                               # noqa: E402
AL.write_audit_log = lambda m, *a, **k: SAID.append(str(m))
import app.fetcher.zerodha_instruments as Z                           # noqa: E402
import app.execution.zerodha_executor as ZE                           # noqa: E402
import app.event_bus.inapp_events as AE                                  # noqa: E402
import app.utils.market_hours as MH                                   # noqa: E402

Z.write_audit_log = ZE.write_audit_log = lambda m: SAID.append(str(m))
ALERTS = []
AE.record_alert = lambda code, msg, **k: ALERTS.append((code, msg))
MH.is_nse_holiday = lambda d: d == datetime(2026, 12, 25).date()

IST = timezone(timedelta(hours=5, minutes=30))
HOME = Path(tempfile.mkdtemp())
Z.STATE_DIR, Z.INSTRUMENTS_PATH = HOME, HOME / "instruments.csv"
ZE._LOT_CSV_PATH = Z.INSTRUMENTS_PATH
FAILS = []


def check(name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {name}" + (f"\n         -> {str(detail)[:600]}" if not cond else ""))
    if not cond:
        FAILS.append(name)


def guarded(name, fn):
    try:
        fn()
    except Exception as e:
        check(f"{name} (stopped: {type(e).__name__}: {e})", False)


def T(day, hm, s=0):
    return datetime(2026, 12, day, int(hm[:2]), int(hm[3:]), s, tzinfo=IST)


def rows(strikes=(25300,), expiries=("2026-12-29", "2027-01-05")):
    out = [dict(instrument_token=256265, tradingsymbol="NIFTY 50", name="NIFTY 50", expiry="", strike=0, lot_size=0, instrument_type="EQ",
                segment="INDICES", exchange="NSE"),
           dict(instrument_token=9, tradingsymbol="SENSEX27JAN83000CE", name="SENSEX", expiry="2027-01-28", strike=83000, lot_size=20, instrument_type="CE",
                segment="BFO-OPT", exchange="BFO")]
    for e in expiries:
        for k in strikes:
            for o in ("CE", "PE"):
                out.append(dict(instrument_token=len(out), tradingsymbol=f"NIFTY{e[2:].replace('-', '')}{k}{o}", name="NIFTY", expiry=e, strike=k,
                                lot_size=65, instrument_type=o, segment="NFO-OPT", exchange="NFO"))
    return out


class Kite:
    """Kite's list call: how often, when it was asked, how long it takes, what it answers."""
    asked, slow, answer, gate = [], 0.0, None, None

    def __init__(self, api_key=None):
        self.api_key, self.access_token = api_key, "t"

    def set_access_token(self, t):
        pass

    def instruments(self, *a):
        Kite.asked.append(CLOCK[0])
        if Kite.gate:
            Kite.gate.wait(10)
        time.sleep(Kite.slow)
        if isinstance(Kite.answer, Exception):
            raise Kite.answer
        return rows((25300, 25350)) if Kite.answer is None else Kite.answer


Z.KiteConnect = Kite
CLOCK = [None]
Z._now = lambda: CLOCK[0] or datetime.now(IST)
MGR = types.SimpleNamespace(get_data_kite=lambda: Kite("k"), get_trade_kite=lambda: None)
NOBODY = types.SimpleNamespace(get_data_kite=lambda: None, get_trade_kite=lambda: None)


def disk(at, body=None):
    """The list on the disk, written at `at` (None = there is none)."""
    for f in HOME.iterdir():
        f.unlink()
    if at is not None:
        import pandas as pd
        pd.DataFrame(body or rows()).to_csv(Z.INSTRUMENTS_PATH, index=False)
        os.utime(Z.INSTRUMENTS_PATH, (at.timestamp(), at.timestamp()))


def reset(now=None, at=None, **kw):
    CLOCK[0] = now
    disk(at, kw.get("body"))
    Kite.asked, Kite.slow, Kite.answer, Kite.gate = [], kw.get("slow", 0.0), kw.get("answer"), None
    ALERTS.clear()
    getattr(Z, "_TOLD", {}).clear()


def fetched(at):
    """A download writes the file with the real clock: give it the time of the story."""
    os.utime(Z.INSTRUMENTS_PATH, (at.timestamp(), at.timestamp()))


print("── a trade never waits for the list ──")


def _entry():
    real = datetime.now(IST)
    ahead = rows(expiries=[(real + timedelta(days=n)).date().isoformat() for n in (3, 10)])   # WEEKLY_TESTS_20270101 (DEF-455): the real date, so never ended
    reset(real, real - timedelta(hours=24, minutes=2), slow=3.0, body=ahead)
    t0 = time.monotonic()
    df = Z.load_instruments_df("k", "t")
    took = time.monotonic() - t0
    check("TC-CLIST-0001 the list is 24 hours and 2 minutes old at the entry, as on 29 Dec: it is read at once, nothing is downloaded",
          len(df) == 6 and not Kite.asked and took < 2.5, (len(df), Kite.asked, took))
    old = real - timedelta(days=6, hours=23)
    reset(real, old, slow=3.0, body=ahead)
    check("TC-CLIST-0002 …also when it is almost a week old", len(Z.load_instruments_df("k", "t")) > 0 and not Kite.asked, Kite.asked)


guarded("TC-CLIST-0001", _entry)


def _during():
    reset(T(29, "09:05", 30), T(28, "09:16"))
    Kite.gate = threading.Event()
    th = threading.Thread(target=Z.contract_list_job, args=(MGR,), daemon=True)
    th.start()
    for _ in range(100):
        if Kite.asked:
            break
        time.sleep(0.02)
    t0 = time.monotonic()
    df = Z.load_instruments_df("k", "t")
    took = time.monotonic() - t0
    n = len(Kite.asked)
    Kite.gate.set()
    th.join(10)
    check("TC-CLIST-0003 while the job downloads, a reader gets the list on the disk at once, whole", n == 1 and len(df) == 6 and took < 5, (n, len(df), took))
    CLOCK[0] = T(29, "09:06")
    check("TC-CLIST-0003b …and the new one after that", len(Z.load_instruments_df("k", "t")) == 10 and [p.name for p in HOME.iterdir()] == ["instruments.csv"],
          [p.name for p in HOME.iterdir()])


guarded("TC-CLIST-0003", _during)


def _none():
    for tc, what, at in (("TC-CLIST-0004", "there is no list", None), ("TC-CLIST-0005", "the list is over a week old", T(21, "09:00"))):
        reset(T(29, "09:18"), at, slow=0.3)
        got = []
        ths = [threading.Thread(target=lambda: got.append(len(Z.load_instruments_df("k", "t")))) for _ in range(4)]
        [t.start() for t in ths]
        [t.join(20) for t in ths]
        check(f"{tc} {what}: then it is downloaded on the spot, once for all who ask", got == [10] * 4 and len(Kite.asked) == 1, (got, len(Kite.asked)))
    reset(T(29, "09:18"), None)
    check("TC-CLIST-0006 no list and no login: an empty answer, no error", Z.load_instruments_df(None, None).empty and not Kite.asked)


guarded("TC-CLIST-0004", _none)

print("── a bad answer never replaces a good list ──")


def _bad():
    many = rows()
    for tc, what, ans in (("TC-CLIST-0007", "the download fails", RuntimeError("read timed out")), ("TC-CLIST-0007b", "an empty answer", []),
                          ("TC-CLIST-0007c", "a list without the NIFTY options", many[:2]), ("TC-CLIST-0007d", "a list without the index", many[1:]),
                          ("TC-CLIST-0007e", "a list without the Sensex options (Sphinx would download it again itself)", many[:1] + many[2:])):
        reset(T(29, "08:40", 30), T(28, "09:16"), answer=ans)
        before = Z.INSTRUMENTS_PATH.read_bytes()
        ok = Z.contract_list_job(MGR)
        check(f"{tc} {what}: the old list stays as it was, nothing half written is left behind", len(Kite.asked) == 1 and not ok
              and Z.INSTRUMENTS_PATH.read_bytes() == before and [p.name for p in HOME.iterdir()] == ["instruments.csv"], [p.name for p in HOME.iterdir()])
    Kite.answer = None
    CLOCK[0] = T(29, "08:41", 30)
    check("TC-CLIST-0008 …and it is asked for again the next minute", Z.contract_list_job(MGR) and len(Kite.asked) == 2)


guarded("TC-CLIST-0007", _bad)

print("── when the job downloads ──")


def day(d, at, login="00:00", works=None):
    """Runs the job at :30 of every minute from 08:00 to 15:59, as the scheduler does. -> the minutes it asked Kite."""
    reset(None, at)
    out = []
    for m in range(8 * 60, 16 * 60):
        now = CLOCK[0] = T(d, f"{m // 60:02d}:{m % 60:02d}", 30)
        hm = f"{now:%H:%M}"
        Kite.answer = None if works is None or hm >= works else RuntimeError("down")
        n = len(Kite.asked)
        if Z.contract_list_job(MGR if hm >= login else NOBODY):
            fetched(now)
        if len(Kite.asked) > n:
            out.append(hm)
    return out


def _when():
    got = day(29, T(28, "09:16", 12))
    check("TC-CLIST-0009 a normal day, the last list from 09:16 the day before: once, at 08:31, long before the first entry", got == ["08:31"], got)
    got = day(29, T(28, "08:31", 34))
    check("TC-CLIST-0009b …and so every day after that", got == ["08:31"], got)
    got = day(28, T(24, "08:31"))
    check("TC-CLIST-0010 the Monday after a holiday and a weekend", got == ["08:31"], got)
    check("TC-CLIST-0010b nothing on a holiday or a Sunday", day(25, T(24, "08:31")) == [] and day(27, T(24, "08:31")) == [])
    got = [day(29, T(28, "08:31"), login=x) for x in ("08:55", "09:13", "09:14", "09:18", "10:01", "15:44")]
    check("TC-CLIST-0011 a late login: at once until 09:13, never in the opening minutes 09:14 to 09:19, later every five minutes until 15:45",
          got == [["08:55"], ["09:13"], ["09:20"], ["09:20"], ["10:05"], []], got)
    got = day(29, T(28, "08:31"), works="09:33")
    check("TC-CLIST-0012 Kite is down all morning: asked every minute, then every five, never from 09:14 to 09:19, until it is there",
          got[0] == "08:31" and got[-1] == "09:35" and not [x for x in got if "09:14" <= x <= "09:19"] and got[-4:] == ["09:20", "09:25", "09:30", "09:35"], got)
    check("TC-CLIST-0013 …which is told once, shortly before the market opens", [c for c, _ in ALERTS] == ["CONTRACT_LIST_OLD"] and "28 Dec 08:31" in ALERTS[0][1], ALERTS)
    day(29, T(28, "08:31"), login="09:30")
    check("TC-CLIST-0013b a morning without a login is not told as this", ALERTS == [], ALERTS)


guarded("TC-CLIST-0009", _when)


def _boot():
    out = {}
    for name, now, at in (("in the market", T(29, "11:00"), T(28, "08:31")), ("before the market", T(29, "09:00"), T(28, "08:31")),
                          ("in the market, no list", T(29, "11:00"), None), ("in the evening", T(29, "18:00"), T(28, "08:31")),
                          ("today's list is there", T(29, "11:00"), T(29, "08:31"))):
        reset(now, at)
        Z.ensure_instruments_dump("k", "t")
        out[name] = len(Kite.asked)
    check("TC-CLIST-0014 the app starts: it waits for the list before and after the market, during the market only when there is none",
          out == {"in the market": 0, "before the market": 1, "in the market, no list": 1, "in the evening": 1, "today's list is there": 0}, out)


guarded("TC-CLIST-0014", _boot)

print("── what the list says ──")


def _content():
    reset(T(30, "09:18"), T(29, "08:31"))
    df = Z.load_instruments_df("k", "t")
    got = sorted({str(x) for x in df["expiry"].dropna()})
    check("TC-CLIST-0015 yesterday's list on the day after an expiry: the expired contracts are gone, the index and the next week stay",
          got == ["2027-01-05", "2027-01-28"] and (df["segment"] == "INDICES").sum() == 1 and list(df.index) == list(range(len(df))), got)
    CLOCK[0] = T(29, "09:18")
    got = sorted({str(x) for x in Z.load_instruments_df("k", "t")["expiry"].dropna()})
    check("TC-CLIST-0015b on the expiry day itself they are there", got == ["2026-12-29", "2027-01-05", "2027-01-28"], got)


guarded("TC-CLIST-0015", _content)


def _lots():
    reset(T(29, "08:31", 30), T(28, "09:16"))
    ZE._LOT_CACHE.clear(), ZE._LOT_SRC.clear(), ZE._LOT_CSV_DONE.clear()
    ZE._load_lot_sizes_from_csv()
    ZE._LOT_CACHE["NIFTY27010525300CE"], ZE._LOT_SRC["NIFTY27010525300CE"] = 75, "kite"
    new = "NIFTY27010525350CE"
    was = new in ZE._LOT_CACHE
    Z.contract_list_job(MGR)
    k = types.SimpleNamespace(instruments=lambda e=None: (_ for _ in ()).throw(AssertionError("the list was downloaded inside an order")))
    ex = types.SimpleNamespace(_instrument_cache={})
    got = ZE.ZerodhaOrderExecutor._get_lot_size(ex, k, new, 130)
    check("TC-CLIST-0016 a strike that is new today: its first order knows the lot size from the day's list and downloads nothing", not was and got == 65, (was, got))
    check("TC-CLIST-0016b what Kite itself said about a contract stays", ZE._LOT_CACHE["NIFTY27010525300CE"] == 75)


guarded("TC-CLIST-0016", _lots)

print("── it stays that way ──")


def _source():
    # every place that can ask Kite for its list. A new one must not sit in the way of an entry: add it here with its reason.
    may = {"fetcher/zerodha_instruments.py": "the list itself", "fetcher/instruments_snapshot.py": "the dated copy, 09:05 and at start-up",
           "execution/zerodha_executor.py": "a contract that no list knows", "engine/ic/ic_selection.py": "only when there is no list at all",
           "engine/snx_v1/sphinx_feed.py": "only when the list lacks Sensex or NIFTY options",
           "engine/bb_v3/beacon_engine.py": "only when there is no list at all", "marketdata/zerodha_symbols.py": "not used by a strategy",
           "monitor/screener_highs.py": "the stock screener's NSE list, after 16:00 in its own thread"}   # WEEKLY_TESTS_20270101 (DEF-454)
    got, boot = set(), set()
    for p in APP.rglob("*.py"):
        rel = p.relative_to(APP).as_posix()
        if rel.startswith(("tests/", "tools/")) or p.name.startswith("test_"):       # run by hand, not by the app
            continue
        code = "\n".join(ln.split("#", 1)[0] for ln in p.read_text(encoding="utf-8").splitlines())
        if re.search(r"\b\w*kite\w*\.instruments\(|\bk\.instruments\(", code):
            got.add(rel)
        if re.search(r"\bensure_instruments_dump\(", code):
            boot.add(rel)
    check("TC-CLIST-0017 no other part of the app asks Kite for its list, and only the start of the app waits for the day's list",
          got <= set(may) and boot == {"api_server.py", "fetcher/zerodha_instruments.py"}, (sorted(got - set(may)), sorted(boot)))
    s = (APP / "api_server.py").read_text(encoding="utf-8")
    job = s[s.find("contract_list_job, args=[zerodha_manager]"):][:300]
    check("TC-CLIST-0017b the job runs every minute at :30 from 08 to 15 on weekdays, Indian time",
          all(x in job for x in ('day_of_week="mon-fri"', 'hour="8-15"', 'minute="*"', "second=30", 'timezone="Asia/Kolkata"')), job)


guarded("TC-CLIST-0017", _source)

print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
