# backend/app/engine/emc/test_ember_share.py — ── EMBER_F_20270101 ── (TD-438) TC-EMF-0370…0389
"""Ember's option days handed from one Mac to the machines that lack them. The licence server's own module (license_server/
sphinx_days.py) stands behind the calls, so both ends are held to one format; the way over HTTP is in license_server/test_ember_days.py.
No network, throw-away HOME.
    cd backend && python3 app/engine/emc/test_ember_share.py"""
import base64, gzip, json, os, shutil, sys, tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="emf_share_"))
os.environ.update(HOME=str(TMP), LICSRV_DATA_DIR=str(TMP / "srv"))
ROOT = Path(__file__).resolve().parents[4]
sys.path[:0] = [str(Path(__file__).resolve().parents[3]), str(ROOT / "license_server")]

import numpy as np                                       # noqa: E402
from app.engine.emc import ember_core as core            # noqa: E402
from app.engine.emc import ember_lines as EL             # noqa: E402
from app.engine.emc import ember_share as SH             # noqa: E402
from app.engine.snx_v1 import sphinx_share as SS         # noqa: E402
FAILS = []
IST = timezone(timedelta(hours=5, minutes=30))


def check(what, ok, got=""):
    print(f"  {'PASS' if ok else 'FAIL'}  {what}" + ("" if ok else f"  [{str(got)[:600]}]"))
    if not ok:
        FAILS.append(what[:11])


def lines(seed, dark=0):
    """One made-up session: three skews, open interest, rupees of calls and puts, the future's premium; the first `dark` minutes unknown."""
    r = np.random.default_rng(seed)
    x = r.normal(0, 0.2, (7, core.NB))
    x[4:6] = np.round(1e8 * np.abs(x[4:6]))
    x[6] /= 100
    x[2, 200:260] = np.nan                               # the widest skew is often out of the ten strikes
    x[:, :dark] = np.nan
    return x


TODAY = datetime.now(IST).date()
CAL = [d for d in (TODAY - timedelta(days=i) for i in range(110, 0, -1)) if d.weekday() < 5]
DAYS = CAL[-66:]


def store(name, days=(), src=EL.HISTORY, seed=0, ixs=core.INDEXES):
    s = EL.LinesStore(TMP / f"{name}.db")
    for i, d in enumerate(days):
        for j, ix in enumerate(ixs):
            s.put(ix, d, lines(seed + 10 * i + j), expiry=(d + timedelta(days=5)).isoformat(), src=src)
    return s


def same(a, b):
    return a is not None and b is not None and np.array_equal(a["lines"], b["lines"], equal_nan=True) and a["expiry"] == b["expiry"]


def main():
    try:
        import sphinx_days as SD
    except ImportError:                                  # the app without the repository beside it
        print("license_server/ is not here"); return 1
    calls, down, sizes = [], [0], []

    def go(what):
        calls.append(what)
        if down[0]:
            down[0] -= 1
            raise OSError("no route")

    def days_():
        go("list"); return (SD.meta_of(EL.RULES, SD.EMBER) or {}).get("parts") or {}

    def part_(name):
        go("get " + name); return SD.part(EL.RULES, name, SD.EMBER)[0]

    def put_(b):
        name = json.loads(gzip.decompress(b))["ix"]
        go("put " + name); sizes.append(len(b)); return SD.store(b, kind=SD.EMBER)
    real_http = SH.http_days, SH.http_part, SH.http_put
    SH.http_days, SH.http_part, SH.http_put = days_, part_, put_

    # ---- the Mac hands out
    mac, last = store("mac", DAYS), DAYS[-1]
    r = SH.share(mac, last)
    there = days_()
    check("TC-EMF-0370 the Mac hands out the last 60 days of each index in two parts, the older 30 days first, each far under 1 MB", r == {"sent": {"N": 60, "S": 60}, "why": None}
          and [c for c in calls if c.startswith("put")] == ["put N1", "put N2", "put S1", "put S2"] and there["N1"]["days"] + there["N2"]["days"] == [d.isoformat() for d in DAYS[-60:]]
          and max(sizes) < 700_000, (r, calls, sizes))
    del calls[:]
    r = SH.share(mac, last)
    mac.put("N", DAYS[-3], lines(4711), expiry=last.isoformat(), src=EL.HISTORY)
    once = list(calls)
    r2 = SH.share(mac, last)
    check("TC-EMF-0371 nothing has changed: nothing is sent again; one day read again: only the part that holds it", r == {"sent": {}, "why": None} and once == ["list"]
          and r2 == {"sent": {"N": 60}, "why": None} and calls[1:] == ["list", "put N2"], (r, once, r2, calls))

    # ---- a machine without days
    del calls[:]
    new = store("new")
    r = SH.fetch(new, last)
    ok = all(same(new.get(ix, d), mac.get(ix, d)) and new.get(ix, d)["src"] == EL.LIVE for ix in core.INDEXES for d in DAYS[-60:]) if len(new.days("N")) == 60 else False
    check("TC-EMF-0372 a new machine has all 60 days of both indexes after one call, number for number, unknown ones too, kept like days the app saw itself; the newest 30 days come first",
          r == {"got": {"N": 60, "S": 60}, "why": None} and ok and calls[0] == "list" and {c[-1] for c in calls[1:3]} == {"2"} and {c[-1] for c in calls[3:]} == {"1"} and len(calls) == 5, (r, ok, calls))
    now, out = core.Session(lines(999)), []
    for s in (mac, new):
        for ix in core.INDEXES:
            u = core.Usual(EL.past(s, ix, DAYS))
            out.append((u.known, u.quiet(now), u.loud(now)))
    a, b = out[:2], out[2:]
    check("TC-EMF-0373 …and so today's two readings of the crowd are the Mac's to the last digit", all(x[0] == y[0] == core.BACK and np.isfinite(x[1]).any() and np.isfinite(x[2]).any()
          and np.array_equal(x[1], y[1], equal_nan=True) and np.array_equal(x[2], y[2], equal_nan=True) for x, y in zip(a, b)), [x[0] for x in out])
    del calls[:]
    r = SH.fetch(new, last)
    new.drop("S", DAYS[-2])
    r2 = SH.fetch(new, last)
    check("TC-EMF-0374 a machine that has them all asks for the list only; one that lacks a day of last week fetches that part only", r == {"got": {}, "why": None} and calls == ["list", "list", "get S2"]
          and r2 == {"got": {"S": 1}, "why": None} and same(new.get("S", DAYS[-2]), mac.get("S", DAYS[-2])), (r, r2, calls))
    own, hist = store("own", DAYS[-1:], src=EL.LIVE, seed=5000), store("hist", DAYS[-2:-1], seed=7000, ixs=("N",))
    o, h = own.get("S", last), hist.get("N", DAYS[-2])
    SH.fetch(own, last), SH.fetch(hist, last)
    late, seen = store("late"), lines(31)
    def meanwhile(name):
        if name == "S2":                                   # (the engine keeps this day itself while its part is being fetched)
            late.put("S", last, seen, expiry=last.isoformat(), src=EL.LIVE)
        return part_(name)
    SH.http_part = meanwhile
    SH.fetch(late, last)
    SH.http_part = part_
    check("TC-EMF-0375 a day the machine has is never replaced, whether it saw it itself, worked it out or kept it while the days were on their way; the others come", same(own.get("S", last), o) and len(own.days("S")) == 60
          and np.array_equal(late.get("S", last)["lines"], seen, equal_nan=True) and len(late.days("S")) == 60
          and same(hist.get("N", DAYS[-2]), h) and hist.get("N", DAYS[-2])["src"] == EL.HISTORY and len(hist.days("N")) == 60, (len(own.days("S")), len(hist.days("N"))))
    early = store("early")
    SH.fetch(early, DAYS[-3])
    SH.http_days = lambda: {"N2": {**there["N2"], "days": ["2019-01-01", "2036-01-01"]}, "B2": there["N2"], "x": {}}
    odd = store("odd")
    del calls[:]
    r = SH.fetch(odd, last)
    SH.http_days = days_
    check("TC-EMF-0376 only days before today are taken, none that is long gone, and nothing of an index Ember does not read", early.days("S")[-1] == early.days("N")[-1] == DAYS[-3]
          and r == {"got": {}, "why": None} and not odd.days("N") and not calls, (early.days("S")[-1:], r, calls))

    # ---- what can go wrong
    x, y = store("x"), store("y")
    down[0] = 1
    once = SH.fetch(x, last)
    down[0] = 2
    twice = SH.fetch(y, last)
    down[0] = 0
    check("TC-EMF-0377 one lost call is made up for at once; without the server nothing is raised, nothing kept, and the words name no address", once["why"] is None and len(x.days("S")) == 60
          and twice == {"got": {}, "why": "OSError"} and not y.days("S"), (once, twice))
    p = json.loads(gzip.decompress(SD.part(EL.RULES, "N2", SD.EMBER)[0]))
    forged = lambda rows=None, **kw: gzip.compress(json.dumps({**p, **kw, **({"rows": rows} if rows is not None else {})}).encode())
    b64 = lambda a: base64.b64encode(np.asarray(a, "<f8").tobytes()).decode()
    R = p["rows"]
    huge, inf, no_options = lines(1), lines(1), np.full((7, core.NB), np.nan)
    huge[0, 9], inf[4, 9], no_options[6] = 1e4, np.inf, 0.0
    whole = [b"junk", SD.part(EL.RULES, "N2", SD.EMBER)[0][:-40], forged(rules=EL.RULES + 1), forged(ix="S2"), forged(ix="N1"), forged([[*R[0][:3], "AAAA"]]), forged([[*R[0][:3], b64(np.zeros((4, core.NB)))]]),
             forged(more="0" * SH.MAX_UNPACKED)]
    bad = []
    for blob in whole:
        try:
            SH.unpack(blob, "N2"); bad.append(blob[:20])
        except SH.ShareError as e:
            bad += [] if "damaged" in str(e) else [str(e)]
    left = SH.unpack(forged([[*R[0][:3], b64(huge)], [*R[1][:3], b64(inf)], [*R[2][:3], b64(lines(1, dark=60))], [*R[3][:3], b64(no_options)], [R[4][0], (date.fromisoformat(R[4][0]) - timedelta(days=1)).isoformat(), *R[4][2:]], R[5]]), "N2")
    check("TC-EMF-0378 damaged bytes, other rules, another index or half, a day of another size: refused whole; a day with an impossible number, with holes, without options or after its expiry is left out",
          not bad and [d.isoformat() for d in left] == [R[5][0]], (bad, list(left)))
    z, r = store("z"), []
    for blob in (b"junk", SH.pack("N2", SH.whole_days(mac, "N", DAYS[-2]))):           # the second is a whole part in itself, but not the one of the list
        SH.http_part = lambda name: blob
        r.append(SH.fetch(z, last))
    SH.http_part = part_
    check("TC-EMF-0379 bytes that are not those the list names are not taken, not even a whole part, and the words say so", r == [{"got": {}, "why": "the days came damaged"}] * 2 and not z.days("N") and not z.days("S"), r)
    few, lost = store("few", DAYS[-20:]), store("lost", DAYS[-45:])
    lost.drop("S", DAYS[-4])
    old_end = store("old_end", DAYS[:-1])
    before = {n: v["sha256"] for n, v in days_().items()}
    r1, r2, r3 = SH.share(few, last), SH.share(lost, last), SH.share(old_end, last)
    after = {n: v["sha256"] for n, v in days_().items()}
    check("TC-EMF-0380 a Mac whose file is being built again (few days, a hole, an older end) does not take the place of the whole set", not r1["sent"] and list(r2["sent"]) == ["N"] and not r3["sent"]
          and all(x["why"] for x in (r1, r2, r3)) and {n for n in after if after[n] != before[n]} <= {"N1", "N2"} and before["S2"] == after["S2"], (r1, r2, r3))
    SH.share(mac, last)
    SH.sends = lambda: True
    r = SH.after_history(lost, last)
    check("TC-EMF-0381 …it first gets back what it lost, and then hands out again: a lost file never leaves the others without new days", r["fetched"]["got"].get("S") == 16 and same(lost.get("S", DAYS[-4]), mac.get("S", DAYS[-4]))
          and r["sent"]["why"] is None and len(lost.days("S")) == 60, r)
    SH.share(mac, last)

    # ---- an upload that breaks off between the two parts
    mac.put("N", TODAY, lines(77), expiry=TODAY.isoformat(), src=EL.HISTORY)
    mac.put("S", TODAY, lines(78), expiry=TODAY.isoformat(), src=EL.HISTORY)
    def put_one(b, n=[0]):
        n[0] += 1
        if n[0] == 2:
            raise OSError("cut")
        return put_(b)
    SH.http_put = put_one
    r1 = SH.share(mac, TODAY)
    mid = days_()
    union = sorted({*mid["N1"]["days"], *mid["N2"]["days"]})
    SH.http_put = put_
    del calls[:]
    r2 = SH.share(mac, TODAY)
    check("TC-EMF-0382 an upload that breaks off between the two parts leaves no hole on the server, and the next one sends what is missing", r1 == {"sent": {}, "why": "OSError"}
          and union == [d.isoformat() for d in DAYS[-59:]] and r2 == {"sent": {"N": 60, "S": 60}, "why": None} and [c for c in calls if c.startswith("put")] == ["put N2", "put S1", "put S2"]
          and days_()["N2"]["days"][-1] == TODAY.isoformat(), (r1, len(union), r2, calls))

    # ---- which machine does what
    import app.utils.market_hours as MH
    MH.is_trading_day = lambda d=None: d.weekday() < 5
    full, gap, week = store("full", DAYS[-30:]), store("gap", DAYS[-30:]), store("week", DAYS[-5:])
    gap.drop("S", last)
    check("TC-EMF-0383 short(): the indexes that lack one of the last 30 sessions, yesterday's included", SH.short(full, last) == [] and SH.short(gap, last) == ["S"] and SH.short(week, last) == ["N", "S"]
          and SH.short(store("none"), last) == ["N", "S"], (SH.short(full, last), SH.short(gap, last)))
    SH.sends = lambda: False
    del calls[:]
    r = SH.after_history(week, last)
    check("TC-EMF-0384 in the morning a machine that does not send fills up and hands nothing out", list(r) == ["fetched"] and r["fetched"]["why"] is None and not SH.short(week, last)
          and not [c for c in calls if c.startswith("put")], (r, calls))

    # ---- the evening
    import app.event_bus.audit_logger as AL
    import app.trust.trust_job as TJ
    said, looked, AL.write_audit_log = [], [], lambda t: said.append(t)
    EL.path_for = lambda db_path=None: TMP / "mac.db"
    def history(st, db, upto, sessions=0, **kw):
        looked.append((Path(db).name, upto, sessions))
        st.put("N", TODAY, lines(80), expiry=TODAY.isoformat(), src=EL.HISTORY)
        return {"last": {"N": TODAY.isoformat(), "S": TODAY.isoformat()}}
    EL.ensure_history = history
    now = datetime(TODAY.year, TODAY.month, TODAY.day, 17, 10, tzinfo=IST).timestamp()
    off = SH.evening(now)
    SH.sends = lambda: True
    r = SH.evening(now)
    r2 = SH.evening(now)
    check("TC-EMF-0385 in the evening the sending Mac works today's day out and hands it out, once; any other machine does nothing", off == {"state": "off"} and r["state"] == "done" and r["sent"] == {"N": 60}
          and looked == [("backtest.db", TODAY, 60)] * 2 and r2["state"] == "done" and not r2["sent"] and len(said) == 1 and said[0].startswith("[EMC][HANDOUT]") and "NIFTY" in said[0]
          and days_()["N2"]["days"][-1] == TODAY.isoformat(), (off, r, r2, looked, said))
    EL.ensure_history = lambda *a, **k: 1 / 0
    r = SH.evening(now)
    SH.sends = lambda: 1 / 0
    r2 = SH.evening(now)
    check("TC-EMF-0386 whatever breaks in the evening, nothing is raised", r == {"state": "failed", "why": "ZeroDivisionError"} == r2, (r, r2))
    TJ.on_vps, TJ.is_admin, TJ._settings, TJ.run = (lambda: False), (lambda: True), (lambda: {}), (lambda now=None: {"state": "current"})
    TJ._recorder, MH.is_trading_day = (lambda: Path(__file__)), (lambda *a: True)
    from app.parity import vps_parity
    vps_parity.evening = lambda now=None: 1 / 0
    SS.evening, seen = (lambda now: 1 / 0), []
    keep, SH.evening = SH.evening, seen.append
    r = TJ.evening_job(now)
    SH.evening = keep
    check("TC-EMF-0387 the evening run (trust_job.evening_job) hands Ember's days out, also when the parity or Sphinx's hand-out before it failed", r == {"state": "current"} and seen == [now], (r, seen))

    # ---- the calls themselves
    asked, answer = [], [None]
    class R:
        def __init__(self, code, body=None, content=b""):
            self.status_code, self._b, self.content = code, body, content
        def json(self):
            return self._b
    def call(method, path, **kw):
        asked.append((method, path, kw)); return answer[0]
    SS._call = call
    SH.http_days, SH.http_part, SH.http_put = real_http
    say = []
    def ask(code, body=None, content=b""):
        answer[0] = R(code, body, content)
        t = store(f"t{len(say)}")
        say.append((code, SH.fetch(t, last)["why"], SH.share(mac, last)["why"], t.days("N")))
    for c in (404, 400, 403, 500):
        ask(c, {})
    del asked[:]
    answer[0] = R(200, {"parts": {}})
    SH.http_days(); answer[0] = R(200, content=b"b"); got = SH.http_part("N2"); answer[0] = R(200, {"ok": True}); SH.http_put(b"zz")
    check("TC-EMF-0388 a server that does not know Ember's days (404) is no fault for a machine that asks, any other answer is said by its number; the Mac's log says 'does not know Ember's days yet'",
          say[0][:3] == (404, None, "the licence server does not know Ember's days yet: it needs its update") and [x[1:3] for x in say[1:]] == [(f"the licence server answered {c}",) * 2 for c in (400, 403, 500)]
          and asked == [("GET", "/ember/days", {"params": {"rules": EL.RULES}}), ("GET", "/ember/lines", {"params": {"rules": EL.RULES, "ix": "N2"}}), ("POST", "/ember/days", {"content": b"zz"})] and got == b"b",
          (say, asked))
    d = json.loads(gzip.decompress(SH.pack("N2", SH.whole_days(mac, "N", last)[-2:])))
    check("TC-EMF-0389 what travels: the number of the reading rules, the index and half, and for each day its date, its contract's end, where it came from and seven lines of market numbers; nothing else",
          sorted(d) == ["ix", "rows", "rules"] and all(len(x) == 4 and x[2] in ("history", "live") and len(base64.b64decode(x[3])) == 7 * 375 * 8 for x in d["rows"])
          and d["rows"][-1][:2] == [last.isoformat(), (last + timedelta(days=5)).isoformat()], (sorted(d), [x[:3] for x in d["rows"]]))

    print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'all passed'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    try:
        rc = main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(rc)
