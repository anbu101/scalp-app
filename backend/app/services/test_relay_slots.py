# test_relay_slots.py — ── RELAY_SLOTS_20261224 ── (DEF-253)
# The order relay's own source (relay_deployer.RELAY_SERVICE_SOURCE), started for
# real in its own process on 127.0.0.1 on a free port. Its kiteconnect is a stand-in
# that talks to a fake broker inside this test: nothing here can reach a real one.
# The app side is the REAL ZerodhaOrderExecutor / RelayClient.
#
#   TC-RLYSL-0001  10 idle connections: an order still goes through within 2 s
#   TC-RLYSL-0002  50 idle connections: the same
#   TC-RLYSL-0003  more idle connections than the relay keeps, and more arriving: the same
#   TC-RLYSL-0004  headers sent a byte at a time: an order still goes through
#   TC-RLYSL-0005  an idle or dripping connection is dropped after the request time limit
#   TC-RLYSL-0006  a wrong secret: 403, nothing sent, no order slot used
#   TC-RLYSL-0007  a request over the size limit: 413, nothing sent
#   TC-RLYSL-0008  12 orders at once: all 12 go through, each exactly once
#   TC-RLYSL-0009  more orders at once than slots: the rest get 429 and are never sent
#   TC-RLYSL-0010  every normal call: the same bytes back and the same call to the broker as before
#   TC-RLYSL-0011  the broker takes longer than the request time limit: the order is not cut
#   TC-RLYSL-0012  the reply is lost after the order was sent: looked up, found, not sent twice
#   TC-RLYSL-0013  a body that never finishes: 408, nothing sent
#   TC-RLYSL-0014  every refusal of the relay reads as "not sent" in the app; a full relay = next relay at once
#   TC-RLYSL-0015  all order slots busy: /health still answers, so the relay is not restarted
#   TC-RLYSL-0016  /health carries the relay's version, and the app still reads it as healthy
#   TC-RLYSL-0017  a request that has shown the secret is never dropped to make room
#   TC-RLYSL-0018  the relay source parses as Python 3.6 (older relay servers)
#
#   PYTHONPATH=backend python3 backend/app/services/test_relay_slots.py
import ast
import http.server
import json
import os
import re
import shutil
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

os.environ.setdefault("SCALP_TEST_MODE", "1")
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
try:                                                    # each idle connection is a file
    import resource
    _soft, _hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if _soft < 2048:
        resource.setrlimit(resource.RLIMIT_NOFILE,
                           (2048 if _hard == resource.RLIM_INFINITY else min(2048, _hard), _hard))
except Exception:
    pass

import requests                                                       # noqa: E402
import app.event_bus.audit_logger as AL                               # noqa: E402
AL.write_audit_log = lambda m: None
import app.execution.zerodha_executor as ZE                           # noqa: E402
from app.services import relay_deployer as RD                         # noqa: E402

LOG = []
ZE.write_audit_log = LOG.append
RD.write_audit_log = lambda m: None
ZE._LOT_CSV_DONE.set()
sys.modules.setdefault("app.api.telegram_api", types.ModuleType("app.api.telegram_api"))
sys.modules["app.api.telegram_api"].notify_critical = lambda d: None

PASSED, FAILS = [0], []


def check(name, cond, detail=""):
    if cond:
        PASSED[0] += 1
        print(f"[ok  ] {name}")
    else:
        FAILS.append(name)
        print(f"[MISS] {name}\n         -> {detail}")


# ════════════════════════════════════════════════════════════════════════════
# the fake broker, and the kiteconnect stand-in the relay imports
# ════════════════════════════════════════════════════════════════════════════
class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def server_bind(self):                              # no reverse-DNS lookup of 127.0.0.1
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = "127.0.0.1", self.server_address[1]


class Broker:
    """Records every call; answers after `delay` seconds, or with the exception named in `fail`."""

    def __init__(self):
        self.calls, self.delay, self.fail, self._lock = [], 0.0, None, threading.Lock()
        br = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                call = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                with br._lock:
                    br.calls.append(call)
                    n = len(br.calls)
                time.sleep(br.delay)
                out = json.dumps(br.fail or {"result": f"O{n}"}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        self.srv = _Server(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def reset(self, delay=0.0, fail=None):
        self.calls, self.delay, self.fail = [], delay, fail


_FAKE_KITE = '''
import os
import requests
from . import exceptions as ex


class KiteConnect:
    def __init__(self, api_key):
        self.key, self.token = api_key, None

    def set_access_token(self, t):
        self.token = t

    def _call(self, op, args):
        r = requests.post(os.environ["FAKE_BROKER"], json={
            "op": op, "key": self.key, "token": self.token, "args": args}, timeout=30).json()
        if r.get("raise"):
            cls = getattr(ex, r["raise"], RuntimeError)
            raise cls(r["msg"], code=r["code"]) if cls is not RuntimeError else cls(r["msg"])
        return r["result"]

    def place_order(self, **kw): return self._call("place_order", kw)
    def modify_order(self, **kw): return self._call("modify_order", kw)
    def cancel_order(self, **kw): return self._call("cancel_order", kw)
    def delete_gtt(self, tid): return self._call("delete_gtt", {"id": tid})
    def place_gtt(self, **kw): return {"trigger_id": self._call("place_gtt", kw)}
'''
_FAKE_EXC = '''
class KiteException(Exception):
    def __init__(self, message, code=500):
        super().__init__(message)
        self.code = code
class InputException(KiteException): pass
class OrderException(KiteException): pass
class PermissionException(KiteException): pass
class TokenException(KiteException): pass
class NetworkException(KiteException): pass
'''
SECRET, TOKEN = "s" * 64, "broker-login-value"
_TMP = Path(tempfile.mkdtemp(prefix="relay_slots_"))
_PROCS = []


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Relay:
    """The deployed service: same file, same start line, only the addresses changed."""

    def __init__(self, name):
        self.broker, self.port = Broker(), _free_port()
        d = _TMP / name
        (d / "kiteconnect").mkdir(parents=True)
        (d / "kiteconnect" / "__init__.py").write_text(_FAKE_KITE)
        (d / "kiteconnect" / "exceptions.py").write_text(_FAKE_EXC)
        src = RD.RELAY_SERVICE_SOURCE
        assert src.count('("0.0.0.0", 8001)') == 1, "the relay's address or port changed"
        assert src.count("https://apiconnect.angelone.in") == 1
        (d / "oci_order_relay.py").write_text(
            src.replace('("0.0.0.0", 8001)', f'("127.0.0.1", {self.port})')
               .replace("https://apiconnect.angelone.in", self.broker.url.rstrip("/")), encoding="utf-8")
        env = dict(os.environ, RELAY_SECRET=SECRET, FAKE_BROKER=self.broker.url)
        env.pop("PYTHONPATH", None)
        self.out = open(d / "relay.log", "w")
        self.proc = subprocess.Popen([sys.executable, str(d / "oci_order_relay.py")], cwd=d, env=env,
                                     stdout=self.out, stderr=subprocess.STDOUT)
        _PROCS.append(self.proc)
        self.url, self.log = f"http://127.0.0.1:{self.port}", d / "relay.log"
        end = time.time() + 40
        while True:
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=1).close()
                return
            except OSError:
                if time.time() > end or self.proc.poll() is not None:
                    raise RuntimeError("relay did not start:\n" + self.log.read_text()[-2000:])
                time.sleep(0.1)

    def client(self, secret=SECRET):
        return ZE.RelayClient(url=self.url, secret=secret, api_key="KEY", access_token=TOKEN)

    def connect(self, data=b""):
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        if data:
            s.sendall(data)
        return s

    def idle(self, n, data=b""):
        out = []
        for _ in range(n):
            out.append(self.connect(data))
            time.sleep(0.002)
        return out

    def raw(self, method, path, body=None, secret=SECRET, data=None):
        """One request as bytes; the whole answer as bytes, clock and Python version removed."""
        if data is None:
            data = json.dumps(body).encode() if body is not None else b""
        head = f"{method} {path} HTTP/1.1\r\nHost: r\r\nAuthorization: Bearer {secret}\r\n"
        if data:
            head += f"Content-Length: {len(data)}\r\n"
        s = self.connect(head.encode() + b"\r\n" + data)
        return drop_clock(read_all(s))


def drop_clock(raw):
    raw = re.sub(rb"Server: [^\r]*\r\nDate: [^\r]*\r\n", b"", raw)
    return re.sub(rb'"ts": \d+', b'"ts": 0', raw)


def read_all(s, timeout=20):
    s.settimeout(timeout)
    out = b""
    try:
        while True:
            c = s.recv(65536)
            if not c:
                break
            out += c
    except OSError:
        pass
    s.close()
    return out


def close(socks):
    for s in socks:
        try:
            s.close()
        except OSError:
            pass
    time.sleep(0.3)


ORDER = {"variety": "regular", "exchange": "NFO", "tradingsymbol": "NIFTY26D3125000CE",
         "transaction_type": "BUY", "quantity": 65, "product": "NRML", "order_type": "LIMIT",
         "price": 101.3, "tag": "ST1"}
GTT = {"trigger_type": "single", "tradingsymbol": "NIFTY26D3125000CE", "exchange": "NFO",
       "trigger_values": [80.0], "last_price": 101.0, "orders": [{"quantity": 65, "price": 79.0}]}


def order(relay, **kw):
    """(order id or the exception, seconds)"""
    t0 = time.time()
    try:
        out = relay.client().place_order(**dict(ORDER, **kw))
    except Exception as e:
        out = e
    return out, time.time() - t0


def at_once(n, fn):
    out, ths = [None] * n, []
    for i in range(n):
        ths.append(threading.Thread(target=lambda i=i: out.__setitem__(i, fn(i)), daemon=True))
    for t in ths:
        t.start()
    for t in ths:
        t.join(40)
    return out


def closed_after(s, limit):
    """Seconds until the relay closes `s` (None = still open after `limit`)."""
    t0 = time.time()
    s.settimeout(limit)
    try:
        while s.recv(4096):
            pass
    except socket.timeout:
        return None
    except OSError:
        pass
    return time.time() - t0


R = None                                                # the relay most tests share


def t_idle():
    for tc, n in (("0001", 10), ("0002", 50)):
        R.broker.reset()
        socks = R.idle(n)
        time.sleep(0.3)
        out, took = order(R)
        check(f"TC-RLYSL-{tc} {n} idle connections: an order goes through within 2 s",
              out == "O1" and took < 2 and len(R.broker.calls) == 1, f"{out!r} after {took:.1f}s")
        gtt = None
        try:
            gtt = R.client().place_gtt(**GTT)
            R.client().cancel_gtt(5)
        except Exception as e:
            gtt = e
        check(f"TC-RLYSL-{tc} … and so do a GTT and a GTT cancel", gtt == {"trigger_id": "O2"}
              and [c["op"] for c in R.broker.calls] == ["place_order", "place_gtt", "delete_gtt"], repr(gtt))
        close(socks)


def t_more_idle_than_kept():
    R.broker.reset()
    socks = R.idle(150)
    stop = threading.Event()

    def more():
        while not stop.is_set() and len(socks) < 600:
            try:
                socks.append(R.connect())
            except OSError:
                pass
            time.sleep(0.01)
    th = threading.Thread(target=more, daemon=True)
    th.start()
    res = [order(R) for _ in range(8)]
    stop.set()
    th.join(5)
    check("TC-RLYSL-0003 150 idle connections and more arriving: 8 orders in a row go through, each within 2 s",
          [r[0] for r in res] == [f"O{i}" for i in range(1, 9)] and max(r[1] for r in res) < 2, repr(res)[:300])
    check("TC-RLYSL-0003 … the relay let the oldest ones go", closed_after(socks[0], 0.5) is not None)
    close(socks)


def t_drip():
    R.broker.reset()
    head = b"POST /relay/place_order HTTP/1.1\r\nHost: r\r\nX-A: " + b"a" * 400
    socks = R.idle(15)
    idle = R.connect()
    t0 = time.time()
    stop = threading.Event()

    def drip():
        for b in head:
            if stop.is_set():
                return
            for s in socks:
                try:
                    s.sendall(bytes([b]))
                except OSError:
                    pass
            time.sleep(0.1)
    th = threading.Thread(target=drip, daemon=True)
    th.start()
    time.sleep(0.5)
    out, took = order(R)
    check("TC-RLYSL-0004 15 connections sending their headers a byte at a time: an order goes through within 2 s",
          out == "O1" and took < 2, f"{out!r} after {took:.1f}s")
    a = closed_after(idle, 9)
    b = closed_after(socks[0], 4)
    total = time.time() - t0
    check("TC-RLYSL-0005 an idle connection is dropped after the request time limit (about 5 s)",
          a is not None and a < 7, f"{a}")
    check("TC-RLYSL-0005 … sending a byte now and then does not extend it", b is not None and total < 8,
          f"{b} total={total:.1f}")
    stop.set()
    th.join(2)
    close(socks)


def t_wrong_secret():
    R.broker.reset()
    try:
        out = R.client(secret="x" * 64).place_order(**dict(ORDER))
    except Exception as e:
        out = e
    check("TC-RLYSL-0006 a wrong secret: 403, nothing sent", "failed HTTP 403" in str(out) and not R.broker.calls,
          repr(out))
    held = R.idle(30, b"POST /relay/place_order HTTP/1.1\r\nAuthorization: Bearer no\r\nContent-Length: 900\r\n\r\n{")
    time.sleep(0.3)
    out, took = order(R)
    check("TC-RLYSL-0006 … 30 of them held open use no order slot: an order goes through within 2 s",
          out == "O1" and took < 2, f"{out!r} after {took:.1f}s")
    close(held)


def t_big_body():
    R.broker.reset()
    raw = R.raw("POST", "/relay/place_order", dict(ORDER, tag="x" * 70000, api_key="K", access_token="T"))
    check("TC-RLYSL-0007 a body over the size limit: 413, nothing sent",
          raw.startswith(b"HTTP/1.0 413 ") and not R.broker.calls, repr(raw[:120]))
    s = R.connect(f"POST /relay/place_order HTTP/1.1\r\nAuthorization: Bearer {SECRET}\r\n"
                  f"Content-Length: 500000000\r\n\r\n".encode())
    t0 = time.time()
    first = s.recv(4096)
    check("TC-RLYSL-0007 … a huge announced size is refused at once, not waited for",
          first.startswith(b"HTTP/1.0 413 ") and time.time() - t0 < 1, repr(first[:80]))
    s.close()
    raw = R.raw("POST", "/relay/place_order", dict(ORDER, api_key="K", access_token="T", note="x" * 30000))
    check("TC-RLYSL-0007 … 30 KB, far over any real order, still passes", b'{"order_id": "O1"}' in raw, repr(raw[:120]))


def t_parallel():
    R.broker.reset(delay=0.4)
    res = at_once(12, lambda i: order(R, tag=f"P{i}"))
    tags = sorted(c["args"]["tag"] for c in R.broker.calls)
    check("TC-RLYSL-0008 12 orders at once: all 12 go through, each sent exactly once",
          all(isinstance(r[0], str) for r in res) and tags == sorted(f"P{i}" for i in range(12)),
          f"{[repr(r[0])[:80] for r in res if not isinstance(r[0], str)]} sent={len(tags)}")


    R.broker.reset(delay=0.3)
    res = at_once(28, lambda i: order(R, tag=f"Q{i}"))
    check("TC-RLYSL-0008 28 at once, more than the relay sends side by side: the last ones wait their turn, all go through",
          all(isinstance(r[0], str) for r in res) and len(R.broker.calls) == 28,
          f"{[repr(r[0])[:80] for r in res if not isinstance(r[0], str)]} sent={len(R.broker.calls)}")


def t_full():
    R.broker.reset(delay=3.0)
    box = {}
    th = threading.Thread(target=lambda: box.update(res=at_once(30, lambda i: order(R, tag=f"F{i}"))), daemon=True)
    th.start()
    time.sleep(0.8)
    t0 = time.time()
    try:
        h = requests.get(R.url + "/health", timeout=5)
        healthy = h.status_code == 200 and RD._check_relay_health_with_retry(R.url)
    except Exception as e:
        healthy = repr(e)
    check("TC-RLYSL-0015 all order slots busy: /health answers at once, the app reads it as healthy",
          healthy is True and time.time() - t0 < 1, repr(healthy))
    th.join(40)
    ok = [i for i, r in enumerate(box["res"]) if isinstance(r[0], str)]
    no = [r[0] for r in box["res"] if not isinstance(r[0], str)]
    sent = sorted(c["args"]["tag"] for c in R.broker.calls)
    check("TC-RLYSL-0009 more orders at once than slots: some are refused, the others go through",
          len(no) >= 1 and len(ok) >= 12, f"ok={len(ok)} refused={len(no)}")
    check("TC-RLYSL-0009 … a refused order was never sent, an accepted one exactly once",
          sent == sorted(f"F{i}" for i in ok), f"sent={sent}")
    check("TC-RLYSL-0009 … and the refusal is a 429 the app reads as 'not sent'",
          no and all("failed HTTP 429" in str(e) and ZE._maybe_sent(e) is False for e in no), repr(no[:2]))
    out, took = order(R)
    check("TC-RLYSL-0009 … afterwards every slot is free again", isinstance(out, str), repr(out))


# ── TC-RLYSL-0010 ── captured from the relay as it was before RELAY_SLOTS_20261224:
# (what is asked, broker says, the answer on the wire, what the broker was asked)
C = {"api_key": "K", "access_token": "T"}


def _ans(status, body):
    return (f"HTTP/1.0 {status}\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\n\r\n{body}").encode()


def _kite(name, msg, code):
    return {"raise": name, "msg": msg, "code": code}


_O = {k: ORDER[k] for k in ORDER}
GOLDEN = [
    ("order", ("POST", "/relay/place_order", dict(ORDER, **C)), None,
     _ans("200 OK", '{"order_id": "O1"}'), ("place_order", _O)),
    ("exit (SELL, SL-M, no tag)", ("POST", "/relay/place_order", dict(
        {k: v for k, v in ORDER.items() if k not in ("price", "tag")}, transaction_type="SELL",
        order_type="SL-M", trigger_price=90.5, price=None, other="ignored", **C)), None,
     _ans("200 OK", '{"order_id": "O1"}'),
     ("place_order", dict({k: v for k, v in ORDER.items() if k not in ("price", "tag")},
                          transaction_type="SELL", order_type="SL-M", trigger_price=90.5))),
    ("order the broker rejects", ("POST", "/relay/place_order", dict(ORDER, **C)),
     _kite("InputException", "Insufficient funds", 400),
     _ans("422 Unprocessable Entity",
          '{"error": "Insufficient funds", "kite_exception": "InputException", "code": 400}'), ("place_order", _O)),
    ("order, broker network error", ("POST", "/relay/place_order", dict(ORDER, **C)),
     _kite("NetworkException", "gateway", 503),
     _ans("502 Bad Gateway", '{"error": "gateway", "kite_exception": "NetworkException", "code": 503}'),
     ("place_order", _O)),
    ("order, relay fault", ("POST", "/relay/place_order", dict(ORDER, **C)), _kite("RuntimeError", "boom", 0),
     _ans("500 Internal Server Error", '{"error": "boom"}'), ("place_order", _O)),
    ("order without a quantity", ("POST", "/relay/place_order",
                                  dict({k: v for k, v in ORDER.items() if k != "quantity"}, **C)), None,
     _ans("500 Internal Server Error", '{"error": "\'quantity\'"}'), None),
    ("GTT", ("POST", "/relay/place_gtt", dict(GTT, **C)), None,
     _ans("200 OK", '{"trigger_id": "O1"}'), ("place_gtt", GTT)),
    ("GTT cancel", ("DELETE", "/relay/gtt/77?api_key=K&access_token=T", None), None,
     _ans("200 OK", '{"cancelled": 77}'), ("delete_gtt", {"id": 77})),
    ("GTT cancel the broker rejects", ("DELETE", "/relay/gtt/77?api_key=K&access_token=T", None),
     _kite("InputException", "Trigger not found", 404),
     _ans("422 Unprocessable Entity", '{"error": "Trigger not found", "kite_exception": "InputException"}'),
     ("delete_gtt", {"id": 77})),
    ("GTT cancel, bad path", ("DELETE", "/relay/other", None), None,
     _ans("404 Not Found", '{"error": "not found"}'), None),
    ("order cancel", ("POST", "/relay/cancel_order", dict(variety="regular", order_id="9", **C)), None,
     _ans("200 OK", '{"cancelled": "9"}'), ("cancel_order", {"variety": "regular", "order_id": "9"})),
    ("order change", ("POST", "/relay/modify_order", dict(variety="regular", order_id="9", price=5.5, **C)), None,
     _ans("200 OK", '{"order_id": "O1"}'), ("modify_order", {"variety": "regular", "order_id": "9", "price": 5.5})),
    ("Angel, path not allowed", ("POST", "/relay/angel", dict(angel_path="/x", **C)), None,
     _ans("403 Forbidden", '{"error": "path not allowed: /x"}'), None),
    ("unknown call", ("POST", "/relay/none", dict(C)), None,
     _ans("404 Not Found", '{"error": "unknown endpoint"}'), None),
    ("no broker login in the request", ("POST", "/relay/place_order", {"a": 1}), None,
     _ans("400 Bad Request", '{"error": "missing credentials"}'), None),
    ("empty body", ("POST", "/relay/place_order", None), None,
     _ans("400 Bad Request", '{"error": "missing credentials"}'), None),
    ("GET elsewhere", ("GET", "/x", None), None, _ans("404 Not Found", '{"error": "not found"}'), None),
]


def t_same_bytes():
    for name, req, fail, want, asked in GOLDEN:
        R.broker.reset(fail=fail)
        got = R.raw(*req)
        calls = [(c["op"], c["args"]) for c in R.broker.calls]
        check(f"TC-RLYSL-0010 {name}: same answer, same broker call as before",
              got == want and calls == ([asked] if asked else [])
              and all((c["key"], c["token"]) == ("K", "T") for c in R.broker.calls), f"{got!r} {calls}")
    R.broker.reset()
    got = R.raw("POST", "/relay/angel", dict(
        angel_path="/rest/secure/angelbroking/order/v1/placeOrder", angel_jwt="J", angel_api_key="A",
        angel_payload={"quantity": "65"}, **C))
    check("TC-RLYSL-0010 Angel order: same answer, the payload as given",
          got == _ans("200 OK", '{"result": "O1"}') and R.broker.calls == [{"quantity": "65"}],
          f"{got!r} {R.broker.calls}")
    R.broker.reset()
    got = R.raw("POST", "/relay/place_order", data=b"{no", secret=SECRET)
    check("TC-RLYSL-0010 not JSON: 400, nothing sent",
          got.startswith(b"HTTP/1.0 400 ") and b"bad request: " in got and not R.broker.calls, repr(got))
    got = R.raw("POST", "/relay/place_order", dict(ORDER, **C), secret="no")
    check("TC-RLYSL-0010 wrong secret: same 403", got == _ans("403 Forbidden", '{"error": "forbidden"}')
          and not R.broker.calls, repr(got))


def t_slow_broker_not_cut():
    R.broker.reset(delay=6.5)                           # longer than the request time limit
    out, took = order(R)
    check("TC-RLYSL-0011 the broker takes 6.5 s: the relay waits and returns the order id",
          out == "O1" and took > 6 and len(R.broker.calls) == 1, f"{out!r} after {took:.1f}s")


class Kite:
    api_key, access_token = "KEY", TOKEN

    def __init__(self, broker):
        self.br = broker

    def orders(self):
        return [{"order_id": f"O{i + 1}", "tag": c["args"].get("tag"), "status": "OPEN"}
                for i, c in enumerate(self.br.calls)]


def executor(kite, *relays):
    ZE._relay_cfg = {"enabled": True, "relays": [
        {"url": r.url, "host": f"relay{i + 1}", "secret": SECRET, "is_primary": i == 0} for i, r in enumerate(relays)]}
    ex = ZE.ZerodhaOrderExecutor(types.SimpleNamespace(
        is_trade_ready=lambda: True, refresh=lambda: None, get_trade_kite=lambda: kite, get_data_kite=lambda: kite))
    return ex


def _send(ex, tag, watched=None):
    """One order through the app's own send path. (id or exception, seconds)"""
    ex._watch_late = lambda find, op, sym, oid: (watched if watched is not None else []).append(oid)
    t0 = time.time()
    try:
        out = ex._relay_call(relay_fn=lambda r: r.place_order(**dict(ORDER, tag=tag)),
                             direct_fn=lambda: 1 / 0, op_name="BUY_EXIT", symbol="S", tag=tag)
    except Exception as e:
        out = e
    return out, time.time() - t0


def t_reply_lost():
    R.broker.reset(delay=2.0)
    ex = executor(Kite(R.broker), R)
    keep, ZE.RelayClient.TIMEOUT = ZE.RelayClient.TIMEOUT, 1.0
    LOG.clear()
    try:
        out, _ = _send(ex, "LOST1")
    finally:
        ZE.RelayClient.TIMEOUT = keep
    check("TC-RLYSL-0012 the reply is lost after the order went out: looked up at the broker, found, not sent twice",
          out == "O1" and len(R.broker.calls) == 1 and any("outcome UNCLEAR" in m for m in LOG),
          f"{out!r} sent={len(R.broker.calls)}")
    time.sleep(1.5)
    # the relay dies with the order in flight: the same
    R2 = Relay("dies")
    R2.broker.reset(delay=3.0)
    ex = executor(Kite(R2.broker), R2)
    threading.Timer(1.0, R2.proc.kill).start()
    LOG.clear()
    out, _ = _send(ex, "LOST2")
    check("TC-RLYSL-0012 the relay dies with the order in flight: the same",
          out == "O1" and len(R2.broker.calls) == 1 and any("outcome UNCLEAR" in m for m in LOG),
          f"{out!r} sent={len(R2.broker.calls)}")


def t_half_body():
    R.broker.reset()
    body = json.dumps(dict(ORDER, **C)).encode()
    t0 = time.time()
    s = R.connect(f"POST /relay/place_order HTTP/1.1\r\nAuthorization: Bearer {SECRET}\r\n"
                  f"Content-Length: {len(body)}\r\n\r\n".encode() + body[:-1])
    raw = read_all(s)
    check("TC-RLYSL-0013 a body that never finishes: 408 after the time limit, nothing sent",
          raw.startswith(b"HTTP/1.0 408 ") and time.time() - t0 < 7 and not R.broker.calls, repr(raw[:120]))
    s = R.connect(f"POST /relay/place_order HTTP/1.1\r\nAuthorization: Bearer {SECRET}\r\n"
                  f"Content-Length: {len(body)}\r\n\r\n".encode() + body[:-1])
    s.shutdown(socket.SHUT_WR)
    raw = read_all(s)
    check("TC-RLYSL-0013 … cut off before the end: 400, nothing sent",
          raw.startswith(b"HTTP/1.0 400 ") and not R.broker.calls, repr(raw[:120]))


def t_app_side():
    for code in (400, 403, 408, 413, 429):
        e = RuntimeError(f"Relay /relay/place_order failed HTTP {code}: x")
        check(f"TC-RLYSL-0014 a relay refusal with {code} reads as 'not sent' in the app", ZE._maybe_sent(e) is False)
    B = Relay("second")
    R.broker.reset(delay=4.0)
    B.broker.reset()
    ex = executor(Kite(R.broker), R, B)
    th = threading.Thread(target=lambda: at_once(24, lambda i: order(R, tag=f"X{i}")), daemon=True)
    th.start()
    time.sleep(1.5)
    LOG.clear()
    watched = []
    out, took = _send(ex, "SECOND", watched)
    check("TC-RLYSL-0014 first relay full: the order goes to the second at once, sent once, no lookup",
          out == "O1" and took < 3 and [c["args"]["tag"] for c in B.broker.calls] == ["SECOND"]
          and "SECOND" not in [c["args"]["tag"] for c in R.broker.calls]
          and not any("UNCLEAR" in m for m in LOG) and not watched, f"{out!r} after {took:.1f}s {LOG}")
    th.join(20)


def t_version():
    raw = R.raw("GET", "/health")
    body = json.loads(raw.split(b"\r\n\r\n", 1)[1])
    check("TC-RLYSL-0016 /health: the same keys as before, plus the relay's version",
          raw.startswith(b"HTTP/1.0 200 ") and {k: body[k] for k in ("status", "relay", "ts")}
          == {"status": "ok", "relay": "scalp-terminal", "ts": 0} and body.get("version") == 2, repr(body))
    check("TC-RLYSL-0016 … and the app's own check says healthy", RD._check_relay_health_with_retry(R.url) is True)


def t_admitted_stays():
    R.broker.reset()
    body = json.dumps(dict(ORDER, **C)).encode()
    s = R.connect(f"POST /relay/place_order HTTP/1.1\r\nAuthorization: Bearer {SECRET}\r\n"
                  f"Content-Length: {len(body)}\r\n\r\n".encode())
    time.sleep(0.3)
    socks = R.idle(150)
    time.sleep(0.3)
    try:
        s.sendall(body)
    except OSError:
        pass
    raw = read_all(s)
    check("TC-RLYSL-0017 a request that has shown the secret is never dropped to make room for 150 idle ones",
          b'{"order_id": "O1"}' in raw and len(R.broker.calls) == 1, repr(raw[:120]))
    close(socks)


def t_no_slot_lost():
    # GTT cancels take their slot on a path of their own: one accepted, one the broker rejects
    for fail in (None, _kite("InputException", "Trigger not found", 404)):
        R.broker.reset(fail=fail)
        R.raw("DELETE", "/relay/gtt/77?api_key=K&access_token=T")
    # longer than a request waits for a slot: all 20 have to be free at the same time
    R.broker.reset(delay=1.6)
    res = at_once(20, lambda i: order(R, tag=f"Z{i}"))
    check("TC-RLYSL-0009 … after everything above, 20 orders at once go through: no slot was lost on the way",
          all(isinstance(r[0], str) for r in res) and len(R.broker.calls) == 20,
          f"{[repr(r[0])[:80] for r in res if not isinstance(r[0], str)][:3]} sent={len(R.broker.calls)}")


def t_old_python():
    try:
        ast.parse(RD.RELAY_SERVICE_SOURCE, feature_version=(3, 6))
        err = None
    except SyntaxError as e:
        err = e
    check("TC-RLYSL-0018 the relay source parses as Python 3.6", err is None, repr(err))


if __name__ == "__main__":
    try:
        R = Relay("first")
        for t in (t_version, t_same_bytes, t_idle, t_more_idle_than_kept, t_drip, t_wrong_secret, t_big_body,
                  t_parallel, t_full, t_slow_broker_not_cut, t_reply_lost, t_half_body, t_admitted_stays,
                  t_app_side, t_no_slot_lost, t_old_python):
            try:
                t()
            except Exception as e:
                FAILS.append(t.__name__)
                print(f"[ERROR] {t.__name__}: {e!r}")
        log = R.log.read_text()
        check("the relay's log holds no secret and no broker login", SECRET not in log and TOKEN not in log)
    finally:
        for p in _PROCS:
            if p.poll() is None:
                p.kill()
            p.wait()
        shutil.rmtree(_TMP, ignore_errors=True)
    print(f"\n{PASSED[0]} passed, {len(FAILS)} failed")
    if FAILS:
        sys.exit(1)
    print("ALL RELAY SLOT CHECKS PASSED")
