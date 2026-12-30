# backend/app/engine/snx_v1/test_sphinx_share.py — ── SNX_HANDOUT_20261230 ── (TD-427) TC-SPHH-0009…0021
"""Sphinx's option days handed from one Mac to the machines that lack them. The licence server's own module
(license_server/sphinx_days.py) stands behind the calls, so both ends are held to one format. No network, throw-away HOME.
    cd backend && python3 app/engine/snx_v1/test_sphinx_share.py"""
import gzip, json, os, shutil, sys, tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="snx_share_"))
os.environ.update(HOME=str(TMP), LICSRV_DATA_DIR=str(TMP / "srv"))
ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(Path(__file__).resolve().parents[3]), str(ROOT / "license_server")]

import numpy as np                                       # noqa: E402
from app.engine.snx_v1 import sphinx_core as core        # noqa: E402
from app.engine.snx_v1 import sphinx_engine as EN        # noqa: E402
from app.engine.snx_v1 import sphinx_lines as SL         # noqa: E402
from app.engine.snx_v1 import sphinx_share as SH         # noqa: E402
FAILS = []


def check(tc, what, ok, got=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {tc} {what}" + ("" if ok else f"  [{str(got)[:500]}]"))
    if not ok:
        FAILS.append(tc)


def lines(seed, hole=0):
    r = np.random.default_rng(seed)
    x = {k: r.normal(0, .1, core.NB) for k in SL.KEEP}
    for k in SL.KEEP:
        x[k][:hole] = np.nan
    return x


TODAY = date.today()
DAYS = [d for d in (TODAY - timedelta(days=i) for i in range(100, 0, -1)) if d.weekday() < 5]


def store(name, days=(), src=SL.HISTORY, seed=0, ixs=core.INDEXES):
    s = SL.LinesStore(TMP / f"{name}.db")
    for i, d in enumerate(days):
        for j, ix in enumerate(ixs):
            s.put(ix, d, lines(seed + 10 * i + j), expiry=(d + timedelta(days=5)).isoformat(), src=src)
    return s


def same(a, b):
    return a is not None and b is not None and all(np.array_equal(a[k], b[k], equal_nan=True) for k in SL.KEEP) and a["expiry"] == b["expiry"]


def main():
    try:
        import sphinx_days as SD
    except ImportError:
        SD = None                                        # the app without the repository beside it
    if SD is None:
        print("license_server/ is not here"); return 1
    calls, down = [], [0]

    def go(what):
        calls.append(what)
        if down[0]:
            down[0] -= 1
            raise OSError("no route")

    def days_():
        go("days"); return (SD.meta_of(SL.RULES) or {}).get("parts") or {}

    def part(ix):
        go("get " + ix); return SD.part(SL.RULES, ix)[0]

    def put(b):
        go("put"); return SD.store(b)
    SH.http_days, SH.http_part, SH.http_put = days_, part, put

    mac = store("mac", DAYS)
    last = DAYS[-1]
    r = SH.share(mac, last)
    check("TC-SPHH-0009", "the Mac hands out the last 60 days of each index, one part an index", r == {"sent": {"S": 60, "N": 60, "B": 60}, "why": None} and calls.count("put") == 3, r)
    del calls[:]
    r = SH.share(mac, last)
    check("TC-SPHH-0010", "nothing has changed: nothing is sent again", r == {"sent": {}, "why": None} and calls == ["days"], (r, calls))

    new = store("new")
    r = SH.fetch(new, last)
    ok = all(same(new.get(ix, d), mac.get(ix, d)) and new.get(ix, d)["src"] == SL.LIVE for ix in core.INDEXES for d in DAYS[-60:])
    check("TC-SPHH-0011", "a new machine has all 60 days after one call, number for number, kept like days the app saw itself", r == {"got": {"S": 60, "N": 60, "B": 60}, "why": None} and ok, r)
    rec = [SL.recent(s, DAYS) for s in (mac, new)]
    today = lines(999)
    chains = [{ix: today for ix in core.INDEXES}, {ix: rec[0][ix] for ix in core.INDEXES}, {ix: rec[1][ix] for ix in core.INDEXES}]
    a, b = (core.gauge(chains[0], p) for p in chains[1:])
    aa, bb = (np.asarray(x[0] if isinstance(x, tuple) else x, float) for x in (a, b))
    left = lambda d, e: 3
    check("TC-SPHH-0012", "…and so its range break gauge and its evening prices are the Mac's to the last digit", np.isfinite(aa).any() and np.array_equal(aa, bb, equal_nan=True)
          and SL.late_prices(mac, DAYS, left) == SL.late_prices(new, DAYS, left), (aa[:5], bb[:5]))
    del calls[:]
    r = SH.fetch(new, last)
    check("TC-SPHH-0013", "a machine that has them all asks for the list only", r == {"got": {}, "why": None} and calls == ["days"], calls)

    part_ = store("part", DAYS[-1:], src=SL.LIVE, seed=5000)
    hist = store("hist", DAYS[-2:-1], seed=7000, ixs=("N",))
    own, own_h = part_.get("S", last), hist.get("N", DAYS[-2])
    SH.fetch(part_, last), SH.fetch(hist, last)
    check("TC-SPHH-0014", "a day the machine has is never replaced, whether it saw it itself or worked it out; the others come", same(part_.get("S", last), own) and len(part_.days("S")) == 60
          and same(hist.get("N", DAYS[-2]), own_h) and hist.get("N", DAYS[-2])["src"] == SL.HISTORY and len(hist.days("N")) == 60, (len(part_.days("S")), len(hist.days("N"))))
    early = store("early")
    SH.fetch(early, DAYS[-3])
    check("TC-SPHH-0015", "only days before today are taken", early.days("S")[-1] == DAYS[-3], early.days("S")[-1])

    x, y = store("x"), store("y")
    down[0] = 1
    once = SH.fetch(x, last)
    down[0] = 2
    twice = SH.fetch(y, last)
    down[0] = 0
    check("TC-SPHH-0016", "one lost call is made up for at once; without the server nothing is raised, nothing kept, and the words name no address", once["why"] is None and len(x.days("S")) == 60
          and twice == {"got": {}, "why": "OSError"} and not y.days("S"), (once, twice))
    real, bad = SH.http_part, []
    p = json.loads(gzip.decompress(real("S")))
    def forged(rows=None, **kw):
        return gzip.compress(json.dumps({**p, **kw, **({"rows": rows} if rows is not None else {})}).encode())
    import base64
    inf = base64.b64encode(np.full(4 * core.NB, np.inf).tobytes()).decode()
    hole = base64.b64encode(np.array([lines(1, hole=60)[k] for k in SL.KEEP]).tobytes()).decode()
    for blob, keep in ((b"junk", 0), (forged(rules=99), 0), (forged(ix="N"), 0), (forged([[*p["rows"][0][:3], "AAAA"]]), 0),
                       (forged([[*p["rows"][0][:3], inf], [*p["rows"][1][:3], hole], p["rows"][2]]), 1)):
        try:
            bad.append(len(SH.unpack(blob, "S")) == keep)
        except SH.ShareError:
            bad.append(keep == 0)
    z = store("z")
    SH.http_part = lambda ix: b"junk"
    r = SH.fetch(z, last)
    SH.http_part = real
    check("TC-SPHH-0017", "damaged bytes, other rules, another index: refused whole; a day with holes or impossible numbers is left out", all(bad) and "damaged" in r["why"] and not z.days("S"), (bad, r))

    lost = store("lost", DAYS[-25:])
    lost.drop("S", DAYS[-4]); lost.drop("N", last)
    few = store("few", DAYS[-6:])
    before = SD.part(SL.RULES, "S")[0]
    r1, r2 = SH.share(few, last), SH.share(lost, last)
    check("TC-SPHH-0018", "a Mac whose file is being built again (few days, a hole, an older end) does not take the place of the whole set", not r1["sent"] and list(r2["sent"]) == ["B"]
          and SD.part(SL.RULES, "S")[0] == before, (r1, r2))

    # ---- in the engine
    sender = [False]
    SH.sends = lambda: sender[0]
    EN._own_history = lambda s, u: {"sessions": 0, "last": None, "built": 0, "kept": 0, "missing": {}, "why": "no Sensex, NIFTY or BankNifty history on this machine"}
    LOG = []
    EN.write_audit_log = LOG.append
    SH.share(mac, last)

    class GM:
        closed, late, pos = [], None, None
        def new_day(self): pass
        def mode(self): return "PAPER"

    ist = timezone(timedelta(hours=5, minutes=30))
    clock = [datetime(TODAY.year, TODAY.month, TODAY.day, 8, 0, 5, tzinfo=ist).timestamp()]
    m = store("machine")
    eng = EN.SphinxEngine(GM(), feed=type("F", (), {})(), store=m, clock=lambda: clock[0], sleep=lambda s: None, trading_day_fn=lambda d: True, threads=False)
    seen = []
    down[0] = 4                                          # the first two turns find no server
    for minutes in (0, 5, 10, 21, 40):
        clock[0] = datetime(TODAY.year, TODAY.month, TODAY.day, 8, 0, 5, tzinfo=ist).timestamp() + 60 * minutes
        eng.tick(clock[0])
        seen.append((minutes, len(m.days("S")), len(LOG)))
    check("TC-SPHH-0019", "the engine asks at 08:00, ten minutes later when the server did not answer, and no more once the days are there; the log says it in words",
          [s[1:] for s in seen] == [(0, 1), (0, 1), (0, 2), (60, 3), (60, 3)] and "from the licence server nothing new, OSError" in LOG[0] and "from the licence server {'Sensex': 60" in LOG[2], (seen, LOG))
    empty = store("empty")
    SH.http_days = lambda: {}
    e2 = EN.SphinxEngine(GM(), feed=type("F", (), {})(), store=empty, clock=lambda: clock[0], sleep=lambda s: None, trading_day_fn=lambda d: True, threads=False)
    e2._history_start(TODAY)
    n = len(LOG)
    clock[0] = datetime(TODAY.year, TODAY.month, TODAY.day, 9, 31, tzinfo=ist).timestamp()
    if e2._hist_again and clock[0] >= e2._hist_again and 9 * 60 + 31 < EN.MORE_UNTIL:
        e2._history_start(TODAY)
    sender[0] = True
    SH.http_days = days_
    del calls[:]
    s = EN._app_history(mac, last)
    check("TC-SPHH-0020", "after 09:30 it does not ask again; the Mac that hands the days out does not fetch", len(LOG) == n and "sent" in s and "fetched" not in s and s["again"] is False
          and not [c for c in calls if c.startswith("get")], (s, calls))
    import app.event_bus.audit_logger as AL
    import app.trust.trust_job as TJ
    said, AL.write_audit_log = [], lambda t: said.append(t)
    SL.path_for, now = (lambda db_path=None: TMP / "mac.db"), datetime(TODAY.year, TODAY.month, TODAY.day, 17, 10, tzinfo=ist).timestamp()
    mac.put("S", TODAY, lines(77), expiry=TODAY.isoformat(), src=SL.HISTORY)
    TJ.on_vps, TJ.is_admin, TJ._settings, TJ.run = (lambda: False), (lambda: True), (lambda: {}), (lambda now=None: {"state": "current"})
    TJ._recorder = lambda: Path(__file__)
    import app.utils.market_hours as MH
    MH.is_trading_day = lambda *a: True
    from app.parity import vps_parity
    vps_parity.evening = lambda now=None: 1 / 0          # the parity before it fails: the days still go out
    sender[0] = False
    off = SH.evening(now)
    sender[0] = True
    r = TJ.evening_job(now)
    check("TC-SPHH-0021", "the evening run of the sending Mac hands today's day out, also when the parity before it failed; any other machine sends nothing", off == {"state": "off"}
          and r == {"state": "current"} and SD.meta_of(SL.RULES)["parts"]["S"]["days"][-1] == TODAY.isoformat() and [x for x in said if x.startswith("[SNX][HANDOUT]") and "'S': 60" in x], (off, r, said))

    print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'all passed'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(rc)
