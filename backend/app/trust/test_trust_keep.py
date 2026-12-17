# backend/app/trust/test_trust_keep.py — ── TRUST_KEEP_20261217 ── (TD-275) TC-TRUST-0040…0052
#   cd backend && PYTHONPATH=$PWD python3 app/trust/test_trust_keep.py
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

FAILS, PASSES = [], [0]


def check(name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  PASS  {name}")
    else:
        FAILS.append(name)
        print(f"  FAIL  {name}  [{str(detail)[:400]}]")


TMP = tempfile.mkdtemp(prefix="trust_keep_")
os.environ["HOME"] = TMP
os.environ["SCALP_SUPERVISED"] = "systemd"          # a VPS: the recorder is off (RECORDER_OFF_VPS_20261215)
os.environ.pop("SCALP_RECORDER", None)
os.environ["SCALP_APP_VERSION"] = "99.0.1"
IST = timezone(timedelta(hours=5, minutes=30))

from app.trust import trust_keep as TK                   # noqa: E402
from app.slippage import slip_store as SS                # noqa: E402
from app.recorder import rec_jobs as RJ                  # noqa: E402
from app.recorder import rec_db as RD                    # noqa: E402
from app.license import license_state as LS              # noqa: E402
from app.config import strategy_loader as SLD            # noqa: E402

check("throw-away HOME", str(TK.config_path()).startswith(TMP) and str(TK.raw_dir()).startswith(TMP))
check("the recorder is off here (systemd install)", RJ.enabled() is False)


def ts(d, hh, mm, ss=0):
    y, m, dd = d
    return int(datetime(y, m, dd, hh, mm, ss, tzinfo=IST).timestamp())


WED, THU, SAT = (2026, 12, 16), (2026, 12, 17), (2026, 12, 19)
TK._is_trading_day = lambda d: d.weekday() < 5
LS.license_allows_strategy = lambda sid: sid in ("VET_V1", "TMA_V2")
CFGS = {"VET_V1": {"trade_execution_mode": "LIVE", "lots": 1, "flip_guard_enabled": False},
        "TMA_V2": {"trade_execution_mode": "PAPER_LIVE", "lots": 1}}
LOADS = []


def _load_ex(sid):
    LOADS.append(sid)
    return dict(CFGS[sid]), sid == "TMA_V2"


SLD.load_strategy_config_ex = _load_ex


def cfg_file():
    return json.load(open(TK.config_path()))


# ── TC-TRUST-0040: standard licence keeps nothing ──
TK.is_admin = lambda: False
check("TC-TRUST-0040 standard licence: no snapshot", TK.capture_session(ts(WED, 9, 14)) == 0 and not TK.config_path().exists())
check("TC-TRUST-0040 standard licence: no change kept", TK.record_change("VET_V1", {"a": 1}) is False and not TK.config_path().exists())
TK.is_admin = lambda: True

# ── TC-TRUST-0041: the 09:14 snapshot, recorder off ──
TK.config_job(ts(WED, 9, 13))
check("TC-TRUST-0041 nothing before 09:14", not TK.config_path().exists())
check("TC-TRUST-0041 nothing on a non-trading day", TK.capture_session(ts(SAT, 9, 14)) == 0 and not TK.config_path().exists())
TK.config_job(ts(WED, 9, 14))
d = cfg_file()
s = {r["strategy_id"]: r for r in d["sessions"]}
check("TC-TRUST-0041 one row per licensed strategy", sorted(s) == ["TMA_V2", "VET_V1"], s)
check("TC-TRUST-0041 mode, version, day and time kept",
      s["VET_V1"]["mode"] == "LIVE" and s["VET_V1"]["app_version"] == "99.0.1" and s["VET_V1"]["day"] == "2026-12-16"
      and s["VET_V1"]["captured_at"] == ts(WED, 9, 14), s["VET_V1"])
check("TC-TRUST-0041 a degraded load is marked", s["TMA_V2"]["degraded"] == 1 and s["VET_V1"]["degraded"] == 0)
check("TC-TRUST-0041 the config is stored under its hash, whole", d["configs"][s["VET_V1"]["config_hash"]] == CFGS["VET_V1"])
check("TC-TRUST-0041 the hash is the recorder's hash", s["VET_V1"]["config_hash"] == RJ._cfg_blob(CFGS["VET_V1"])[1])
n = len(LOADS)
TK.config_job(ts(WED, 9, 44))
check("TC-TRUST-0041 a second run the same day adds nothing and loads nothing", len(cfg_file()["sessions"]) == 2 and len(LOADS) == n)
check("TC-TRUST-0041 the recorder's database is not created", not RD.db_path().exists(), RD.db_path())

# ── TC-TRUST-0042: saved changes ──
check("TC-TRUST-0042 the same config as the snapshot is not a change", TK.record_change("VET_V1", dict(CFGS["VET_V1"]), now=ts(WED, 10, 0)) is False)
new = dict(CFGS["VET_V1"], flip_guard_enabled=True)
check("TC-TRUST-0042 a changed config is kept", TK.record_change("VET_V1", new, now=ts(WED, 10, 5)) is True)
check("TC-TRUST-0042 the same change again is not kept twice", TK.record_change("VET_V1", new, now=ts(WED, 10, 6)) is False)
c = cfg_file()["changes"]
check("TC-TRUST-0042 time, mode, version and source kept",
      len(c) == 1 and c[0]["ts"] == ts(WED, 10, 5) and c[0]["mode"] == "LIVE" and c[0]["app_version"] == "99.0.1"
      and c[0]["source"] == "save" and cfg_file()["configs"][c[0]["config_hash"]]["flip_guard_enabled"] is True, c)
check("TC-TRUST-0042 changing back is kept too", TK.record_change("VET_V1", dict(CFGS["VET_V1"]), now=ts(WED, 11, 0)) is True)
# the file was edited by hand overnight (no save): the next snapshot is the last config seen
CFGS["VET_V1"] = new
TK.config_job(ts(THU, 9, 14))
check("TC-TRUST-0042 next day's snapshot is added", len([r for r in cfg_file()["sessions"] if r["day"] == "2026-12-17"]) == 2)
check("TC-TRUST-0042 a save equal to the newer snapshot is not a change", TK.record_change("VET_V1", dict(new), now=ts(THU, 9, 30)) is False)
check("TC-TRUST-0042 a value that cannot be stored never raises", TK.record_change("VET_V1", {"a": object()}, now=ts(THU, 9, 31)) in (True, False))
check("TC-TRUST-0042 configs are stored once per hash", len(cfg_file()["configs"]) == len(set(json.dumps(v, sort_keys=True) for v in cfg_file()["configs"].values())))

# ── TC-TRUST-0043: the Settings save reaches it ──
import inspect                                           # noqa: E402
src = inspect.getsource(SLD.save_strategy_config)
check("TC-TRUST-0043 save_strategy_config calls the trust hook, guarded", "record_change_async(strategy_id, cfg)" in src
      and src.index("trust_keep import record_change_async") > src.index("rec_jobs import record_config_change_async"))
before = len(cfg_file()["changes"])
TK.record_change_async("TMA_V2", {"trade_execution_mode": "LIVE", "lots": 2})
TK.wait_for_changes()
check("TC-TRUST-0043 the hook writes on its own thread", len(cfg_file()["changes"]) == before + 1)

# ── TC-TRUST-0044: an unreadable file is set aside, never lost ──
good = TK.config_path().read_text()
TK.config_path().write_text("{ not json")
check("TC-TRUST-0044 a change is still kept", TK.record_change("VET_V1", {"z": 1}, now=ts(THU, 12, 0)) is True)
aside = list(TK.config_path().parent.glob("trust_config.unreadable-*.json"))
check("TC-TRUST-0044 the unreadable file is kept beside it", len(aside) == 1 and aside[0].read_text() == "{ not json")
check("TC-TRUST-0044 the new file holds the change", len(cfg_file()["changes"]) == 1)
aside[0].unlink()
TK.config_path().write_text(good)
check("TC-TRUST-0044 no temp file is left", not list(TK.config_path().parent.glob("*.tmp")))

# ── the broker ──
CID = "QX4321"


class Kite:
    def __init__(self):
        self.calls = {"orders": 0, "trades": 0, "get_gtts": 0}
        self.fail = set()
        self.book = [
            {"order_id": "1001", "status": "COMPLETE", "tradingsymbol": "NIFTY26D2226000CE", "transaction_type": "SELL",
             "quantity": 65, "filled_quantity": 65, "average_price": 101.25, "price": 0, "order_type": "MARKET",
             "product": "NRML", "variety": "regular", "exchange": "NFO", "tag": "VET",
             "order_timestamp": datetime(2026, 12, 16, 9, 19, 2), "exchange_timestamp": datetime(2026, 12, 16, 9, 19, 3),
             "exchange_update_timestamp": "2026-12-16 09:19:03", "placed_by": CID, "guid": "g-1", "meta": {"x": 1},
             "status_message": None},
            {"order_id": "1002", "status": "REJECTED", "tradingsymbol": "NIFTY26D2226500CE", "transaction_type": "BUY",
             "quantity": 65, "filled_quantity": 0, "average_price": 0, "order_type": "LIMIT", "product": "NRML",
             "order_timestamp": datetime(2026, 12, 16, 9, 19, 5), "placed_by": CID,
             "status_message": f"Insufficient funds for entity account-{CID} across exchange. Account balance low",
             "status_message_raw": f"RMS:Margin Exceeds for {CID.lower()}"},
        ]
        self.fills = [{"trade_id": "t1", "order_id": "1001", "tradingsymbol": "NIFTY26D2226000CE", "transaction_type": "SELL",
                       "quantity": 65, "average_price": 101.25, "fill_timestamp": datetime(2026, 12, 16, 9, 19, 3),
                       "exchange": "NFO", "product": "NRML", "user_id": CID}]
        self.gtts = [{"id": 77, "type": "single", "status": "triggered", "user_id": CID, "created_at": "2026-12-16 09:20:00",
                      "updated_at": "2026-12-16 11:00:00", "meta": {"k": 1},
                      "condition": {"exchange": "NFO", "tradingsymbol": "NIFTY26D2226000CE", "trigger_values": [140.0],
                                    "last_price": 101.0, "instrument_token": 123456},
                      "orders": [{"transaction_type": "BUY", "quantity": 65, "price": 142.0, "order_type": "LIMIT", "product": "NRML",
                                  "result": {"account_id": CID, "timestamp": "2026-12-16 11:00:01",
                                             "order_result": {"order_id": "1003", "status": "success", "rejection_reason": ""}}}]}]

    def _get(self, name, rows):
        self.calls[name] += 1
        if name in self.fail:
            raise RuntimeError("kite down")
        return [dict(r) for r in rows]

    def orders(self):
        return self._get("orders", self.book)

    def trades(self):
        return self._get("trades", self.fills)

    def get_gtts(self):
        return self._get("get_gtts", self.gtts)


def stamp(oid, sym, when):
    c = SS.connect()
    c.execute("INSERT INTO order_stamps (order_id, op, side, symbol, ref_ltp, ref_age_s, sent_at) VALUES (?,?,?,?,?,?,?)",
              (oid, "SELL_ENTRY", "SELL", sym, 101.0, 0.2, when))
    c.commit()
    c.close()


def stamps():
    c = SS.connect()
    try:
        return {r[0]: r[1:] for r in c.execute("SELECT order_id, status, fill_price, filled_qty FROM order_stamps")}
    finally:
        c.close()


def raw(day="2026-12-16"):
    return json.load(open(TK.raw_dir() / f"{day}.json"))


# ── TC-TRUST-0045: the day book holds allow-listed fields, never the client id ──
k = Kite()
b = TK.day_book(TK.Book(k), ts(WED, 15, 36))
text = json.dumps(b)
check("TC-TRUST-0045 the client id is nowhere in the day book", CID.lower() not in text.lower(), text[:300])
check("TC-TRUST-0045 no placed_by, user_id, account_id, guid or meta",
      not any(x in text for x in ('"placed_by"', '"user_id"', '"account_id"', '"guid"', '"meta"')))
check("TC-TRUST-0045 the broker's reason is kept with the id hidden, other words whole",
      b["orders"][1]["status_message"] == "Insufficient funds for entity account-<hidden> across exchange. Account balance low"
      and b["orders"][1]["status_message_raw"] == "RMS:Margin Exceeds for <hidden>", b["orders"][1])
check("TC-TRUST-0045 order fields kept",
      b["orders"][0]["order_id"] == "1001" and b["orders"][0]["average_price"] == 101.25 and b["orders"][0]["tag"] == "VET"
      and b["orders"][0]["order_timestamp"] == "2026-12-16 09:19:02" and b["orders"][0]["status"] == "COMPLETE")
check("TC-TRUST-0045 trade fields kept", b["trades"] == [{"trade_id": "t1", "order_id": "1001", "tradingsymbol": "NIFTY26D2226000CE",
      "exchange": "NFO", "transaction_type": "SELL", "product": "NRML", "quantity": 65, "average_price": 101.25,
      "fill_timestamp": "2026-12-16 09:19:03"}], b["trades"])
g = b["gtts"][0]
check("TC-TRUST-0045 GTT trigger and its order id kept",
      g["id"] == 77 and g["status"] == "triggered" and g["condition"]["trigger_values"] == [140.0]
      and g["orders"][0]["result"]["order_result"]["order_id"] == "1003" and g["orders"][0]["price"] == 142.0, g)
check("TC-TRUST-0045 every key in the file is on an allow-list",
      set(b["orders"][0]) <= set(TK.ORDER_FIELDS) and set(g) <= set(TK.GTT_FIELDS) | {"condition", "orders"})

# ── TC-TRUST-0046: fill_job gives stamps their final status and saves the day book ──
stamp("1001", "NIFTY26D2226000CE", ts(WED, 9, 19, 2))
k = Kite()
r = TK.fill_job(now=ts(WED, 15, 36), kite=k)
st = stamps()
check("TC-TRUST-0046 the stamped order has its final status and fill", st["1001"][:3] == ("COMPLETE", 101.25, 65), st)
check("TC-TRUST-0046 the GTT-triggered order is not invented when the book lacks it", "1003" not in st)
check("TC-TRUST-0046 each broker list was read once", k.calls == {"orders": 1, "trades": 1, "get_gtts": 1}, k.calls)
f = raw()
check("TC-TRUST-0046 the day book is on disk, marked complete", f["complete"] is True and len(f["orders"]) == 2 and len(f["trades"]) == 1
      and f["day"] == "2026-12-16" and f["fetched_at"] == ts(WED, 15, 36) and f["app_version"] == "99.0.1")
check("TC-TRUST-0046 the run reports done", r["done"] is True and r["raw"]["saved"] is True)
check("TC-TRUST-0046 once whole, later runs do not call Kite", TK.fill_job(now=ts(WED, 15, 41), kite=k) == {"done": True}
      and k.calls["orders"] == 1)
check("TC-TRUST-0046 no temp file is left", not list(TK.raw_dir().glob("*.tmp")))

# ── TC-TRUST-0047: an order still open is tried again ──
TK._DONE.clear()
k = Kite()
k.book.append({"order_id": "2001", "status": "OPEN", "tradingsymbol": "NIFTY26D2226000PE", "transaction_type": "BUY",
               "quantity": 65, "filled_quantity": 0, "average_price": 0, "order_timestamp": datetime(2026, 12, 17, 15, 20, 0)})
stamp("2001", "NIFTY26D2226000PE", ts(THU, 15, 20))
r = TK.fill_job(now=ts(THU, 15, 36), kite=k)
check("TC-TRUST-0047 saved but not whole while an order is open", r["done"] is False and raw("2026-12-17")["complete"] is False
      and raw("2026-12-17")["open_orders"] == 1 and stamps()["2001"][0] == "OPEN")
k.book[-1].update(status="CANCELLED")
r = TK.fill_job(now=ts(THU, 15, 41), kite=k)
check("TC-TRUST-0047 the next run closes the day", r["done"] is True and raw("2026-12-17")["complete"] is True
      and stamps()["2001"][0] == "CANCELLED" and k.calls["orders"] == 2)

# ── TC-TRUST-0048: failures are tried again and never damage a saved day ──
TK._DONE.clear()
whole = (TK.raw_dir() / "2026-12-17.json").read_text()
k = Kite()
k.fail = {"orders"}
r = TK.fill_job(now=ts(THU, 15, 46), kite=k)
check("TC-TRUST-0048 orders() failing: not done, the saved file is untouched", "error" in r and (TK.raw_dir() / "2026-12-17.json").read_text() == whole)
k = Kite()                                   # a shorter book than the one saved (3 orders + 1 trade)
r = TK.fill_job(now=ts(THU, 15, 51), kite=k)
check("TC-TRUST-0048 a fetch with fewer rows never replaces a fuller file", (TK.raw_dir() / "2026-12-17.json").read_text() == whole
      and r["raw"].get("kept_fuller") is True)
TK._DONE.clear()
k = Kite()
k.fail = {"trades"}
FRI = (2026, 12, 18)
r = TK.fill_job(now=ts(FRI, 15, 36), kite=k)
check("TC-TRUST-0048 trades() failing: orders saved, named under errors, not done",
      r["done"] is False and raw("2026-12-18")["errors"] == {"trades": "RuntimeError"} and raw("2026-12-18")["complete"] is False
      and len(raw("2026-12-18")["orders"]) == 2)
k.fail = set()
check("TC-TRUST-0048 the next run completes it", TK.fill_job(now=ts(FRI, 15, 41), kite=k)["done"] is True
      and raw("2026-12-18")["complete"] is True and len(raw("2026-12-18")["trades"]) == 1)
TK._DONE.clear()
import app.recon.recon_core as RC                        # noqa: E402
RC.trade_kite = lambda: None
MON = (2026, 12, 21)
check("TC-TRUST-0048 no Kite session: nothing written, tried again", TK.fill_job(now=ts(MON, 15, 36)) == {"error": "no Kite session"}
      and not (TK.raw_dir() / "2026-12-21.json").exists() and not TK._DONE)

TK._DONE.clear()
k = Kite()
k.get_gtts = lambda: None
r = TK.fill_job(now=ts(MON, 15, 37), kite=k)
check("TC-TRUST-0048 a list answered as None is unreadable, never empty: named, not done",
      r["done"] is False and r["raw"]["errors"] == {"get_gtts": "RuntimeError"} and raw("2026-12-21")["complete"] is False)
k = Kite()
k.orders = lambda: None
check("TC-TRUST-0048 orders answered as None: an error, the saved file untouched",
      "error" in TK.fill_job(now=ts(MON, 15, 38), kite=k) and len(raw("2026-12-21")["orders"]) == 2)
(TK.raw_dir() / "2026-12-21.json").unlink()
TK._DONE.clear()

# ── TC-TRUST-0049: a day with no order writes no file ──
k = Kite()
k.book, k.fills = [], []
r = TK.fill_job(now=ts(MON, 15, 41), kite=k)
check("TC-TRUST-0049 empty day: no file, done", r["done"] is True and r["raw"].get("empty") is True
      and not (TK.raw_dir() / "2026-12-21.json").exists())

# ── TC-TRUST-0050: standard licence keeps the old behaviour ──
TK._DONE.clear()
called = []
SS.slip_fill_job = lambda: called.append(1)
TK.is_admin = lambda: False
k = Kite()
check("TC-TRUST-0050 standard licence: slippage fill fetch only, no day book",
      TK.fill_job(now=ts((2026, 12, 22), 15, 36), kite=k) is None and called == [1] and k.calls["orders"] == 0
      and not (TK.raw_dir() / "2026-12-22.json").exists())
TK.is_admin = lambda: True

# ── TC-TRUST-0051: old day books are removed after RAW_KEEP_DAYS ──
old = TK.raw_dir() / "2025-01-02.json"
old.write_text("{}")
other = TK.raw_dir() / "notes.json"
other.write_text("{}")
n = TK.prune_raw(ts(MON, 16, 0))
check("TC-TRUST-0051 only dated files older than the limit go", n == 1 and not old.exists() and other.exists()
      and (TK.raw_dir() / "2026-12-16.json").exists())

# ── TC-TRUST-0052: the schedule ──
check("TC-TRUST-0052 fills every 5 min from 15:36 to 16:16", TK.FILL_TIMES == ((15, 36), (15, 41), (15, 46), (15, 51), (15, 56),
                                                                                  (16, 1), (16, 6), (16, 11), (16, 16)))
api = (Path(__file__).resolve().parents[1] / "api_server.py").read_text(encoding="utf-8")
check("TC-TRUST-0052 api_server schedules the fill job at FILL_TIMES, Mon–Fri, IST",
      "from app.trust.trust_keep import fill_job as _trust_fill_job, FILL_TIMES as _TRUST_FILL_TIMES" in api
      and 'id=f"slip_fill_{_hh}{_mm:02d}"' in api)
check("TC-TRUST-0052 the old two-run schedule is the fallback if the trust module cannot load",
      "for _hh, _mm in ((15, 36), (15, 50)):" in api)
check("TC-TRUST-0052 api_server schedules the settings capture", 'id="trust_config_capture"' in api and 'minute="14,44"' in api
      and 'hour="9-15"' in api)
_bk = Path(__file__).resolve().parents[3] / "vps" / "scalp_vps_backup.py"       # absent in a bundled copy
_dirs = [ln for ln in (_bk.read_text(encoding="utf-8").splitlines() if _bk.exists() else []) if ln.startswith("OFFSITE_DIRS = ")]
check("TC-TRUST-0052 the backup's slim copy carries both folders",
      not _bk.exists() or (len(_dirs) == 1 and '"slippage"' in _dirs[0] and '"exports"' in _dirs[0]), _dirs)

import shutil                                            # noqa: E402
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
for x in FAILS:
    print("  FAILED:", x)
sys.exit(1 if FAILS else 0)
