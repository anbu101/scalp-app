# test_engine_lease.py — ENGINE_LEASE_20261208 (TD-172)
# One LIVE engine per Zerodha account: the app claims its account on the
# licence server while a Zerodha strategy is LIVE; refused → new shorts are
# refused (exits never); no answer → carry on (fail-open).
#   cd backend && HOME=$(mktemp -d) python3 app/execution/test_engine_lease.py
import json
import os
import sys
import tempfile
import types
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[2])
sys.path.insert(0, ROOT)
os.environ["HOME"] = tempfile.mkdtemp(prefix="engine_lease_home_")
os.environ["SCALP_TEST_MODE"] = "1"
os.environ.pop("SCALP_INSTANCE_ID", None)

import app.event_bus.audit_logger as AL                               # noqa: E402
AUDIT = []
AL.write_audit_log = lambda m: AUDIT.append(m)
from app.execution import engine_lease as EL                          # noqa: E402
from app.execution import instance_guard as IG                        # noqa: E402
import app.api.telegram_api as _TG                                    # noqa: E402
# the licence client is replaced whole (hermetic; no PyJWT needed)
LC = types.ModuleType("app.license.license_client")
LC.KEY_FILE = Path(os.environ["HOME"]) / "license.key"
sys.modules["app.license.license_client"] = LC
import app.license as _lic_pkg                                         # noqa: E402
_lic_pkg.license_client = LC

PAGES = []
_TG.notify_critical = lambda d: PAGES.append(d)
PASSED, FAILS = [0], []


def check(name, cond, detail=""):
    if cond:
        PASSED[0] += 1
        print(f"  PASS  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL  {name}  [{str(detail)[:400]}]")


# ── a fake licence server ──────────────────────────────────────────────
SENT = []
ANSWER = {"mode": "grant"}


class Resp:
    def __init__(self, code, body):
        self.status_code, self._b = code, body

    def json(self):
        return self._b


def fake_post(path, body, timeout):
    SENT.append((path, dict(body)))
    m = ANSWER["mode"]
    if m == "down":
        raise OSError("connection refused")
    if m == "old":
        return Resp(404, {"detail": "Not Found"})
    if m == "500":
        return Resp(500, None)
    if m == "revoked":
        return Resp(200, {"status": "revoked", "message": "License has been revoked"})
    if body.get("action") == "release":
        return Resp(200, {"ok": True, "released": True})
    return Resp(200, {"ok": True, "granted": m == "grant", "holder": "Dhivakar-Mac", "ttl": 180})


LC.post_device = fake_post
LC._read_text = lambda p: "TEST-KEY-1234"
LIVE = {"sids": ["VET_V1"]}
EL.live_strategies = lambda: list(LIVE["sids"])
T0 = 1_800_000_000.0


def fresh(mode="grant", live=("VET_V1",), account="AB1234"):
    EL.reset_for_tests()
    IG.reset_for_tests()
    SENT.clear(); PAGES.clear(); AUDIT.clear()
    ANSWER["mode"] = mode
    LIVE["sids"] = list(live)
    if account:
        EL.set_account("ZERODHA", account)


# ── 0001 the account hash ──────────────────────────────────────────────
h = EL.account_hash("ZERODHA", "AB1234")
check("TC-LEASE-0001 the account is sent as 32 hex characters of a hash of broker + client id, never the id "
      "itself; the same for any case or spacing",
      len(h) == 32 and all(c in "0123456789abcdef" for c in h) and "AB1234" not in h.upper()
      and EL.account_hash("zerodha", " ab1234 ") == h and EL.account_hash("ZERODHA", "AB1235") != h, h)

fresh(account=None)
EL.tick(T0)
check("TC-LEASE-0002 before Kite is logged in (account unknown) nothing is sent and nothing is blocked",
      not SENT and EL.blocked(T0) is None)

fresh(live=())
EL.tick(T0)
check("TC-LEASE-0003 with no Zerodha strategy LIVE (PAPER or OFF, as on the VPS pilot) nothing is claimed",
      not SENT and EL.blocked(T0) is None)

fresh("grant")
EL.tick(T0)
path, body = SENT[0]
check("TC-LEASE-0004 LIVE: the app claims its account (key, machine ids, label, hash) and, granted, "
      "trades as usual",
      path == "/engine_lease" and body["action"] == "claim" and body["account"] == h
      and body["key"] == "TEST-KEY-1234" and "machine_id" in body and "AB1234" not in json.dumps(body)
      and EL.blocked(T0) is None and IG.blocked(T0) is None and not PAGES, (SENT, PAGES))

fresh("refuse")
EL.tick(T0)
why_el, why_ig = EL.blocked(T0 + 1), IG.blocked(T0 + 1)
EL.tick(T0 + 60)
n_pages_1 = len(PAGES)
EL.tick(T0 + 60 + EL.REPAGE_S)
check("TC-LEASE-0005 refused (another machine is LIVE on the account): new entries are refused through "
      "the instance guard's gate, naming the holder; one critical page, again every 10 minutes",
      why_el and "Dhivakar-Mac" in why_el and why_ig == why_el and n_pages_1 == 1 and len(PAGES) == 2
      and any("REFUSED" in a for a in AUDIT), (why_el, why_ig, PAGES))

ok_modes = []
for mode in ("down", "old", "500", "revoked"):
    fresh(mode)
    EL.tick(T0)
    ok_modes.append((mode, EL.blocked(T0), IG.blocked(T0)))
check("TC-LEASE-0006 fail-open: server unreachable, an old server without /engine_lease (404), a 500 or a "
      "licence denial never blocks trading",
      all(b is None and g is None for _, b, g in ok_modes), ok_modes)

fresh("refuse")
EL.tick(T0)
ANSWER["mode"] = "down"
EL.tick(T0 + 60)
held = EL.blocked(T0 + 61)
gone = EL.blocked(T0 + EL.REFUSAL_KEEP_S + 1)
ANSWER["mode"] = "grant"
fresh("refuse"); EL.tick(T0)
ANSWER["mode"] = "grant"
EL.tick(T0 + 60)
lifted = EL.blocked(T0 + 61)
check("TC-LEASE-0007 a refusal holds while the server is silent for up to 5 minutes, then fades (fail-open); "
      "a grant lifts it at once",
      held is not None and gone is None and lifted is None, (held, gone, lifted))

fresh("grant")
EL.tick(T0)
LIVE["sids"] = []
SENT.clear()
EL.tick(T0 + 60)
first = list(SENT)
EL.tick(T0 + 120)
check("TC-LEASE-0008 when no Zerodha strategy is LIVE any more the lease is released once (the other "
      "machine can take over at once), then nothing is sent",
      len(first) == 1 and first[0][1]["action"] == "release" and len(SENT) == 1, SENT)

fresh("grant")
EL.tick(T0)
EL.set_account("ZERODHA", "ZZ9999")
check("TC-LEASE-0009 a different Kite account logging in resets the lease state",
      EL.snapshot()["granted"] is None and EL._S["account"] == EL.account_hash("ZERODHA", "ZZ9999"))

# ── 0010 the real executor: a refusal stops a short entry, never an exit ──
import app.execution.zerodha_executor as ZE                            # noqa: E402
ZE.write_audit_log = lambda m: None
ZE.time.sleep = lambda s: None


class Kite:
    VARIETY_REGULAR, EXCHANGE_NFO, ORDER_TYPE_LIMIT = "regular", "NFO", "LIMIT"
    TRANSACTION_TYPE_BUY, TRANSACTION_TYPE_SELL, PRODUCT_NRML = "BUY", "SELL", "NRML"
    api_key, access_token = "k", "t"

    def __init__(self):
        self.book = []

    def place_order(self, **kw):
        o = dict(kw, order_id=f"O{len(self.book) + 1}", status="OPEN")
        self.book.append(o)
        return o["order_id"]

    def orders(self):
        return [dict(o) for o in self.book]


k = Kite()
ZE._load_relay_config = lambda: None
bm = types.SimpleNamespace(is_trade_ready=lambda: True, refresh=lambda: None,
                           get_trade_kite=lambda: k, get_data_kite=lambda: k)
ex = ZE.ZerodhaOrderExecutor(bm)
ex._ensure_trading_enabled = lambda: None
ex._get_lot_size = lambda kite, symbol, qty: 65
ex._resolve_ltp = lambda symbol: 100.0
fresh("refuse")
import time as _t                                                      # noqa: E402
EL.tick(_t.time())
err = None
try:
    ex.place_sell_entry("NIFTY26N1725000CE", 1, 130)
except Exception as e:
    err = e
sent_entry = len(k.book)
ex.place_buy_exit("NIFTY26N1725000CE", 130, "T")
check("TC-LEASE-0010 refused: place_sell_entry raises and sends nothing; an exit still goes out",
      err is not None and "ANOTHER SCALP TERMINAL" in str(err) and sent_entry == 0
      and len(k.book) == 1 and k.book[0]["transaction_type"] == "BUY", (err, k.book))

# ── 0011 which strategies count as LIVE (the real reader) ─────────────
import importlib                                                       # noqa: E402
importlib.reload(EL)
from app.config import strategy_loader as SL                           # noqa: E402
for sid, mode in (("VET_V1", "LIVE"), ("IC_V1", "PAPER"), ("TMA_V2", "PAPER_LIVE"), ("BB_V1", "OFF")):
    (SL.STRATEGY_DIR / f"{sid}.json").write_text(json.dumps({"trade_execution_mode": mode}))
real = EL.live_strategies()
check("TC-LEASE-0011 LIVE and PAPER_LIVE Zerodha strategies count, PAPER and OFF do not",
      set(real) == {"VET_V1", "TMA_V2"}, real)

# ── 0012 wiring ───────────────────────────────────────────────────────
src_zm = (Path(ROOT) / "app/brokers/zerodha_manager.py").read_text()
src_lp = (Path(ROOT) / "app/jobs/liveness_ping.py").read_text()
check("TC-LEASE-0012 the Kite profile read the app already makes sets the account, and the 60 s liveness "
      "loop runs the claim",
      '_EL.set_account("ZERODHA", (_prof or {}).get("user_id"))' in src_zm
      and "run_in_executor(None, _EL.tick)" in src_lp)

print(f"\n{PASSED[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
