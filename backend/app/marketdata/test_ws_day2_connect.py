# backend/app/marketdata/test_ws_day2_connect.py
# ── DAY2_FEED_20261201 ── an app left running overnight must open its Kite
# sockets on day 2 exactly as on day 1. Day 1 starts the shared twisted
# reactor; at 15:30 the sockets close and the reactor idles. Day 2's 09:13
# connect must run ON the reactor thread (callFromThread wakes it); a dial
# queued from another thread sat unrun on Dhivakar's Mac on 2026-12-01.
# Uses the real twisted reactor; kiteconnect's network dial is faked.
#   cd backend && PYTHONPATH=$PWD python3 app/marketdata/test_ws_day2_connect.py
import os, sys, tempfile, threading, time
os.environ["HOME"] = tempfile.mkdtemp(prefix="ws_day2_")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1; print(f"  PASS  {n}")
    else:
        FAILS.append(n); print(f"  FAIL  {n}  [{str(d)[:300]}]")


from kiteconnect import KiteTicker                       # noqa: E402
from twisted.internet import reactor                      # noqa: E402
from twisted.python import threadable                     # noqa: E402
import app.marketdata.rotating_ticker as RT               # noqa: E402

LOG = []
RT.write_audit_log = LOG.append
CALLS = []   # (on_reactor_thread, dial_ran_event)


def fake_kite_connect(self, threaded=False, **kw):
    """Stand-in for KiteTicker.connect: like connectWS, it schedules the
    dial on the reactor (callLater) — work only a RUNNING, AWAKE reactor does."""
    ran = threading.Event()
    CALLS.append((bool(threadable.isInIOThread()), ran))
    reactor.callLater(0, ran.set)
    if getattr(self, "_boom", False):
        raise RuntimeError("dial failed")


KiteTicker.connect = fake_kite_connect


def ticker():
    return RT.RotatingKiteTicker("k", "tok", kind="data", token_provider=lambda: None)


print("── TC-WSRX-0001 day 1: no reactor yet → connect runs as before, no hand-off")
del LOG[:]
ticker().connect(threaded=True)
check("connect went straight to KiteTicker.connect", len(CALLS) == 1, CALLS)
check("no hand-off logged on day 1", not any("[WS][REACTOR]" in m for m in LOG), LOG)

# day 1 really starts the reactor in a thread; after 15:30 it idles
threading.Thread(target=reactor.run, kwargs={"installSignalHandlers": False}, daemon=True).start()
for _ in range(50):
    if reactor.running:
        break
    time.sleep(0.05)
time.sleep(1.0)
check("reactor running and idle (setup)", reactor.running)

print("── (info) the 2026-12-01 cause: work queued from another thread on an idle reactor")
_probe = threading.Event()
reactor.callLater(0, _probe.set)
print(f"  info  queued-from-another-thread ran within 2 s: {_probe.wait(2.0)} "
      f"(False reproduces the day-2 silence)")
reactor.callFromThread(lambda: None)        # wake it so the probe does not linger
time.sleep(0.2)

print("── TC-WSRX-0002 day 2: reactor already running → dial runs on the reactor thread")
del LOG[:]
n0 = len(CALLS)
t0 = time.time()
ticker().connect(threaded=True)
check("connect returned promptly", time.time() - t0 < 5, time.time() - t0)
check("KiteTicker.connect was called once", len(CALLS) == n0 + 1, CALLS)
on_io, ran = CALLS[-1]
check("it ran ON the reactor thread", on_io is True)
check("the dial it scheduled actually ran", ran.wait(3.0))
check("hand-off logged", any("[WS][REACTOR]" in m and "handed to the reactor thread" in m for m in LOG), LOG)

print("── TC-WSRX-0003 day 2, second socket a moment later (TMA2 then VET)")
n0 = len(CALLS)
ticker().connect(threaded=True)
check("second dial also ran on the reactor thread", CALLS[-1][0] is True and CALLS[-1][1].wait(3.0))

print("── TC-WSRX-0004 a dial that raises still raises to the engine (its FATAL log)")
t = ticker(); t._boom = True
try:
    t.connect(threaded=True)
    raised = False
except RuntimeError as e:
    raised = "dial failed" in str(e)
check("RuntimeError reached the caller", raised)

print("── TC-WSRX-0005 called from the reactor thread itself → direct, no deadlock")
box, done = {}, threading.Event()


def _on_reactor():
    try:
        n = len(CALLS)
        ticker().connect(threaded=True)
        box["direct"] = len(CALLS) == n + 1
    except Exception as e:
        box["err"] = e
    finally:
        done.set()


del LOG[:]
reactor.callFromThread(_on_reactor)
check("finished without waiting on itself", done.wait(5.0), box)
check("dialled directly", box.get("direct") is True, box)
check("no hand-off logged", not any("handed to the reactor thread" in m for m in LOG), LOG)

print("── TC-WSRX-0006 the reactor never takes the dial → bounded wait + WARN, no hang")


class DeafReactor:
    running = True

    def callFromThread(self, f, *a, **k):
        pass                                   # dropped: the stuck case


t = ticker()
t.DR_HANDOFF_WAIT_S = 0.5
t._dr_reactor = lambda: DeafReactor()
del LOG[:]
t0 = time.time()
r = t.connect(threaded=True)
check("returned within the wait", time.time() - t0 < 3, time.time() - t0)
check("returned None", r is None, r)
check("WARN logged", any("[WS][REACTOR][WARN]" in m for m in LOG), LOG)

print("── TC-WSRX-0007 token rotation still applies before a day-2 hand-off")
t = RT.RotatingKiteTicker("k", "old", kind="data", token_provider=lambda: "new")
del LOG[:]
t.connect(threaded=True)
check("socket_url carries the rotated token", "access_token=new" in (t.socket_url or ""), t.socket_url)
check("rotation and hand-off both logged",
      any("TOKEN_ROTATE" in m for m in LOG) and any("[WS][REACTOR]" in m for m in LOG), LOG)

reactor.callFromThread(reactor.stop)
time.sleep(0.3)
print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
