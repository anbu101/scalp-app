# backend/app/brokers/test_page_read.py — ── ANGEL_SLOW_20261229 ── (TD-412, DEF-397)
# A broker that does not answer must not hold up a page. The real PageRead and the real routes /positions/today and /api/acc2/funds;
# only Kite and Angel One's executor are stand-ins, and the waits are short.
# Run: python3 scripts/run_suites.py backend/app/brokers/test_page_read.py
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("SCALP_TEST_MODE", "1")
from app.brokers.page_read import PageRead  # noqa: E402

BAD = []


def check(tc, what, ok, got=""):
    print(f"  {'✓' if ok else '✗'} {tc}  {what}" + ("" if ok else f"   got: {got}"))
    if not ok:
        BAD.append(tc)


class Broker:
    """answers at once; `hang`: waits for `go`; `fail`: raises."""

    def __init__(self, answer):
        self.answer, self.asked, self.hang, self.fail, self.go = answer, 0, False, False, threading.Event()

    def __call__(self):
        self.asked += 1
        if self.hang:
            self.go.wait(10)
        if self.fail:
            raise RuntimeError("Expecting value: line 1 column 1 (char 0)")
        return self.answer


NOW = [1000.0]
new = lambda **kw: PageRead("test", wait_s=0.15, clock=lambda: NOW[0], **kw)


def timed(f):
    t = time.monotonic()
    return f(), time.monotonic() - t


def until(f, s=3.0):
    end = time.monotonic() + s
    while not f() and time.monotonic() < end:
        time.sleep(0.01)
    return f()


print("the read itself")
b, r = Broker([1]), new()
check("TC-ANGEL-0001", "a broker that answers: its answer, asked anew each time", r.get(b) == ([1], None) and r.get(b) == ([1], None) and b.asked == 2, b.asked)

b.hang = True
(got, took) = timed(lambda: r.get(b))
check("TC-ANGEL-0002", "it stops answering: the page has the last answer after the short wait", got == ([1], None) and took < 1.0, (got, took))
for _ in range(5):
    r.get(b)
check("TC-ANGEL-0003", "five more pages ask while the first read is out: Angel One is not asked again", b.asked == 3, b.asked)
NOW[0] += 61
got = r.get(b)
check("TC-ANGEL-0004", "the last answer is over a minute old: none, and why", got[0] is None and "no answer" in got[1], got)
check("TC-ANGEL-0005", "a read that is out for over a minute is given up: one new read", b.asked == 4, b.asked)
b.hang, b.answer = False, [2]
b.go.set()
check("TC-ANGEL-0006", "it answers again: the next page has the new answer", until(lambda: r.get(b) == ([2], None)), r.get(b))

b, r = Broker([5]), new()
b.hang = True
r.get(b)
b.go.set()
b.hang = False
until(lambda: r._good is not None)
check("TC-ANGEL-0007", "an answer that comes too late for one page counts for the next", r._good is not None and r._good[1] == [5], r._good)

b, r = Broker([7]), new()
r.get(b)
b.fail = True
check("TC-ANGEL-0008", "one answer that cannot be read: the last good one stays", r.get(b) == ([7], None), r.get(b))
NOW[0] += 61
got = r.get(b)
check("TC-ANGEL-0009", "a minute of them: none, with the reason", got[0] is None and "Expecting value" in got[1], got)

a, c, r = Broker(["A"]), Broker(["C"]), new()
r.get(a, who="A1")
c.hang = True
got = r.get(c, who="C1")
check("TC-ANGEL-0010", "another Angel One account: never the first one's answer", got[0] is None, got)
c.go.set()

a, c, r = Broker(["A"]), Broker(["C"]), new()
a.hang = True
r.get(a, who="A1")
r.get(c, who="C1")
a.go.set()
time.sleep(0.1)
check("TC-ANGEL-0011", "the first account's late answer does not replace the second one's", r._good[1] == ["C"], r._good)

a, c, r = Broker(["A"]), Broker(["C"]), new()
a.hang = True
late = []
h = threading.Thread(target=lambda: late.append(r.get(a, who="A1")))
h.start()
time.sleep(0.05)
r.get(c, who="C1")
h.join(3)
check("TC-ANGEL-0023", "a page that still waits for the first account does not get the second one's answer", late and late[0][0] is None, late)
a.go.set()

b, r = Broker([3]), new()
r.get(b)
b.hang = True
NOW[0] -= 300
got = r.get(b)
check("TC-ANGEL-0024", "the computer's clock is set back: an answer of unknown age is not used", got[0] is None, got)
b.go.set()

b, r = Broker([9]), new()
b.hang = True
hs = [threading.Thread(target=r.get, args=(b,)) for _ in range(20)]
[h.start() for h in hs]
[h.join(5) for h in hs]
check("TC-ANGEL-0012", "twenty pages at the same moment: one read", b.asked == 1 and not any(h.is_alive() for h in hs), b.asked)
b.go.set()

print("the two routes")
import app.api.acc2_routes as FUNDS  # noqa: E402
import app.api.positions_routes as POS  # noqa: E402
import app.config.angel_credentials_store as CRED  # noqa: E402
import app.execution.executor_factory as FACT  # noqa: E402

ROW = {"tradingsymbol": "NIFTY05JAN2725400PE", "exchange": "NFO", "netqty": "-65", "netprice": "100.0", "ltp": "90.0"}


class Angel:
    pos, funds = Broker([ROW]), Broker({"net": 10.0, "available_cash": 5000.0, "utilised_debits": 0.0})

    def positions_for_page(self):
        return self.pos()

    def get_funds(self):
        try:
            return self.funds()
        except Exception:
            return None                                    # as the real one: it writes why and says None


class Kite:
    def positions(self):
        return {"net": []}

    def ltp(self, syms):
        return {}


ANGEL, SAID = Angel(), []
POS.get_kite = lambda: Kite()
POS.write_audit_log = SAID.append
CRED.load_credentials = FUNDS.load_credentials = lambda: {"client_code": "T1"}
FACT._get_angel_executor = lambda: ANGEL
POS._ANGEL_READ, FUNDS._FUNDS_READ = new(), new()

d = POS.positions_today()
check("TC-ANGEL-0013", "Angel One answers: its row and its result are in today's positions, as before",
      [p["account"] for p in d["open"]] == ["ANGELONE"] and d["totals"]["total"] == 650.0 and d["partial"] is False, d)
check("TC-ANGEL-0014", "and its balance", FUNDS.get_funds() == {"available": 5000.0, "net": 10.0}, FUNDS.get_funds())
ANGEL.pos.hang = ANGEL.funds.hang = True
d, took = timed(POS.positions_today)
f, took2 = timed(FUNDS.get_funds)
check("TC-ANGEL-0015", "Angel One hangs: both answer all the same, with what it said last", took < 1 and took2 < 1 and len(d["open"]) == 1 and f["available"] == 5000.0, (took, took2, f))
NOW[0] += 61
SAID.clear()
d, f = POS.positions_today(), FUNDS.get_funds()
check("TC-ANGEL-0016", "after a minute: no Angel One rows, marked as not complete, said in the log; no balance",
      d["open"] == [] and d["partial"] is True and any("Angel read failed ERR=no answer" in s for s in SAID) and f == {"available": None, "net": None}, (d, f, SAID))
ANGEL.pos.hang = ANGEL.funds.hang = False
ANGEL.pos.go.set()
ANGEL.funds.go.set()
check("TC-ANGEL-0017", "it is back: rows and balance again", until(lambda: len(POS.positions_today()["open"]) == 1 and FUNDS.get_funds()["available"] == 5000.0))
CRED.load_credentials = FUNDS.load_credentials = lambda: None
n = ANGEL.pos.asked + ANGEL.funds.asked
d, f = POS.positions_today(), FUNDS.get_funds()
check("TC-ANGEL-0018", "no Angel One account: not asked, nothing missing", ANGEL.pos.asked + ANGEL.funds.asked == n and d["partial"] is False and f == {"available": None}, (d, f))

print("after a start: the first login hangs")
import app.brokers.angel_manager as AM  # noqa: E402
import app.execution.angel_executor as AE  # noqa: E402
import importlib  # noqa: E402

importlib.reload(FACT)                                     # the real factory again
CREDS = {"client_code": "T1", "api_key": "k", "pin": "0", "totp_secret": "JBSWY3DPEHPK3PXP", "enabled": True}
CRED.load_credentials = FUNDS.load_credentials = AM.load_credentials = lambda: CREDS
AM.load_session, AM.save_session = (lambda: None), (lambda *a: None)
AM.pyotp = type("P", (), {"TOTP": staticmethod(lambda s: type("T", (), {"now": staticmethod(lambda: "000000")}))})   # not on every machine
LOGINS, GO, UP, NO = [], threading.Event(), [False], []


class Reply:
    ok, status_code = True, 200

    def __init__(self, body):
        self.body, self.text = body, ""

    def json(self):
        return self.body


def login(url, **kw):
    LOGINS.append(url)
    GO.wait(10)
    if not UP[0]:
        raise OSError("name not found")
    return Reply({"status": True, "data": {"jwtToken": "x.y.z"}})


def ask(url, **kw):
    if NO:
        return Reply({"status": False, "message": "Invalid Token", "errorcode": "AG8001", "data": None})
    return Reply({"status": True, "data": [ROW] if "getPosition" in url else {"net": "10.0", "availablecash": "5000.0", "utiliseddebits": None}})


AM.requests = type("R", (), {"post": staticmethod(login)})
AE.requests = type("R", (), {"get": staticmethod(ask), "post": staticmethod(login)})
FUNDS.get_angel_manager = FACT.get_angel_manager
POS._ANGEL_READ, FUNDS._FUNDS_READ, FUNDS._STATUS_READ = new(), new(), new()
UP[0] = True
took, got = [], []


def page(f):
    r, t = timed(f)
    took.append(t)
    got.append(r)


hs = [threading.Thread(target=page, args=(f,)) for f in (POS.positions_today, FUNDS.get_funds, FUNDS.get_status) * 3]
[h.start() for h in hs]
[h.join(5) for h in hs]
check("TC-ANGEL-0025", "nine pages ask while the first login hangs: all have an answer within a second, and there is one login",
      len(took) == 9 and max(took) < 1 and len(LOGINS) == 1, (took, LOGINS))
st = [g for g in got if "last_error" in g]
check("TC-ANGEL-0026", "meanwhile: account set up, not connected, with the reason", len(st) == 3 and all(s["configured"] and s["waiting"] and not s["connected"] and "no answer" in s["last_error"] for s in st), st)
GO.set()
check("TC-ANGEL-0027", "the login ends: connected, balance and rows are there", until(lambda: FUNDS.get_status()["connected"] and not FUNDS.get_status()["waiting"] and FUNDS.get_funds()["available"] == 5000.0
      and [p["account"] for p in POS.positions_today()["open"]] == ["ANGELONE"] and POS.positions_today()["accounts"]["angelone"]["connected"] is True) and len(LOGINS) == 1, LOGINS)

NO.append(1)
got = POS.positions_today(), FUNDS.get_funds()
check("TC-ANGEL-0028", "Angel One refuses the read: that is not an empty account, the last answer stays",
      [p["account"] for p in got[0]["open"]] == ["ANGELONE"] and got[1]["available"] == 5000.0, got)
NOW[0] += 61
got = POS.positions_today(), FUNDS.get_funds()
check("TC-ANGEL-0029", "a minute of refusals: positions marked as not complete, no balance, never 0 rupees",
      not got[0]["open"] and got[0]["partial"] is True and got[1]["available"] is None, got)

print(f"\n{25 - len(set(BAD))} passed, {len(set(BAD))} failed")
sys.exit(1 if BAD else 0)
