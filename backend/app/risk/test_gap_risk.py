#!/usr/bin/env python3
# backend/app/risk/test_gap_risk.py — ── GAP_RISK_20261218 ── (TD-289) TC-GAPRISK-0001…0022
#
# The evening gap-risk line: what the open LIVE legs lose or gain if NIFTY opens 1,000 / 1,500 points away,
# who is told (an admin licence: Telegram; every machine: the Fleet Monitor; a standard user: nothing on the
# machine), and the admin-only routes. Throw-away folder; no network; no broker; real epoch times (IST).
# No TestClient (Build-Mac rule): routes are called as plain functions.
#
#   python3 backend/app/risk/test_gap_risk.py
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(tempfile.mkdtemp(prefix="gap_risk_test_"))
os.environ["HOME"] = str(ROOT / "home")
os.environ["USERPROFILE"] = str(ROOT / "home")
(ROOT / "home").mkdir()
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR", "SCALP_SUPERVISED"):
    os.environ.pop(_v, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi import HTTPException  # noqa: E402

from app.risk import gap_risk as GR, gap_risk_routes as RT  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
FAILS, PASSES = [], [0]


def check(tc, name, cond, detail=""):
    if cond:
        PASSES[0] += 1
        print(f"  ok   {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL {tc} {name}  -> {str(detail)[:600]}")


def ts(day, hm):
    return datetime.fromisoformat(f"{day} {hm}:00").replace(tzinfo=IST).timestamp()


def leg(sym, short, qty, entry=50.0, book="LIVE", open_=True):
    """A leg as the Fleet feed gives it (closed_recent_routes._norm)."""
    return {"id": f"{book}:{sym}", "book": book, "symbol": sym, "short": short, "qty": qty, "lots": None,
            "entry": entry, "exit": None, "entry_ts": 0, "exit_ts": None, "open": open_, "leg": None}


NOW = ts("2026-12-18", "15:20")                    # a real Friday afternoon, IST
PX = {"NIFTY26D2225800CE": 90.0, "NIFTY26D2226600CE": 4.0, "NIFTY26D2225700PE": 120.0}
IC = [leg("NIFTY26D2225800CE", True, 65), leg("NIFTY26D2226600CE", False, 65)]
VET = [leg("NIFTY26D2225700PE", True, 130)]
CFG = {"IC_V4": {"exit_mode": "NEXT_OPEN", "quantity": {"lot_size": 65}}, "VET_V1": {"eod_square": False, "quantity": {"lot_size": 65, "lots": 2}},
       "TMA_V2": {"trade_mode": "POSITIONAL"}, "TSG_V2": {}}


def run(rows, book="LIVE", now=NOW, px=PX, spot=25900.0, settings=None, cfg=CFG):
    return GR.collect(book, now, read=lambda t: rows, mark=lambda s, t: px.get(s), spot=lambda: spot,
                      cfg_for=lambda sid: cfg.get(sid, {}), settings=settings or {"moves": [1000, 1500], "limit": 0})


def by_move(res):
    return {s["move"]: s for s in res["scenarios"]}


try:
    # ── TC-GAPRISK-0001 ── contract names are read into strike, type and expiry
    p = GR.parse_symbol
    a, b, c = p("NIFTY26D2225800CE"), p("NIFTY2690124000PE"), p("NIFTY26DEC25850CE")
    check("TC-GAPRISK-0001", "weekly with a letter month", a and (a["underlying"], a["strike"], a["type"], str(a["expiry"])) == ("NIFTY", 25800.0, "CE", "2026-12-22"), a)
    check("TC-GAPRISK-0001", "weekly with a digit month", b and (b["strike"], b["type"], str(b["expiry"])) == (24000.0, "PE", "2026-09-01"), b)
    check("TC-GAPRISK-0001", "monthly has no day", c and (c["strike"], c["type"], c["expiry"]) == (25850.0, "CE", None), c)
    check("TC-GAPRISK-0001", "another index keeps its own name", (p("BANKNIFTY26D2255000CE") or {}).get("underlying") == "BANKNIFTY")
    check("TC-GAPRISK-0001", "not an option -> nothing", p("NIFTY26DECFUT") is None and p("") is None and p(None) is None and p("NIFTY26D3225800CE") is None)

    # ── TC-GAPRISK-0002 ── a sold call behind a wing: the loss stops growing at the wing
    w = GR.what_if([{"strategy_id": "IC_V4", "type": "CE", "strike": 25800, "short": True, "qty": 65, "px": 90.0},
                    {"strategy_id": "IC_V4", "type": "CE", "strike": 26600, "short": False, "qty": 65, "px": 4.0}], 25900.0, [1000, 1500])
    m = {s["move"]: s["total"] for s in w}
    check("TC-GAPRISK-0002", "1,000 up loses the spread width less what is still to be earned", m[1000] == -46410.0, m)
    check("TC-GAPRISK-0002", "1,500 up loses the same: capped by the wing", m[1500] == -46410.0, m)
    check("TC-GAPRISK-0002", "a gap down keeps what is left of the premium", m[-1000] == 5590.0 and m[-1500] == 5590.0, m)
    check("TC-GAPRISK-0002", "four cases, the up moves first", [s["move"] for s in w] == [1000, 1500, -1000, -1500], w)

    # ── TC-GAPRISK-0003 ── several strategies: each one's share and the total
    r = run([("IC_V4", IC, None), ("VET_V1", VET, None)])
    bm = by_move(r)
    check("TC-GAPRISK-0003", "valued, two strategies, three legs", r["ok"] and len(r["legs"]) == 3 and [s["id"] for s in r["strategies"]] == ["IC_V4", "VET_V1"], r)
    check("TC-GAPRISK-0003", "1,500 down: the sold put with no wing loses 1,180 a unit", bm[-1500]["by_strategy"] == {"IC_V4": 5590.0, "VET_V1": -153400.0} and bm[-1500]["total"] == -147810.0, bm[-1500])
    check("TC-GAPRISK-0003", "1,000 up: the put's premium offsets part of the call spread", bm[1000]["total"] == -30810.0, bm[1000])
    check("TC-GAPRISK-0003", "the worst of the four cases is named", r["worst"]["move"] == -1500 and r["worst"]["total"] == -147810.0, r["worst"])
    check("TC-GAPRISK-0003", "lots carried per strategy", {s["id"]: s["lots"] for s in r["strategies"]} == {"IC_V4": 1.0, "VET_V1": 2.0}, r["strategies"])

    # ── TC-GAPRISK-0004 ── which strategies carry overnight
    c = GR.carries
    check("TC-GAPRISK-0004", "Tigris and Tigris 2 never carry", not c("TSG_V1", {}) and not c("TSG_V2", {}) and not c("IC_V1", {}))
    check("TC-GAPRISK-0004", "Icarus / Icefield carry unless set to close at the end of day", c("IC_V4", {"exit_mode": "NEXT_OPEN"}) and c("IC_V2", {}) and not c("IC_V4", {"exit_mode": "EOD"}))
    check("TC-GAPRISK-0004", "Timberwolf carries unless intraday", c("TMA_V2", {"trade_mode": "POSITIONAL"}) and not c("TMA_V2", {"trade_mode": "INTRADAY"}))
    check("TC-GAPRISK-0004", "Velvet carries unless it squares off daily", c("VET_V1", {"eod_square": False}) and not c("VET_V1", {"eod_square": True}))
    check("TC-GAPRISK-0004", "a strategy it does not know counts as carrying", c("NEW_V9", {}) and c("HA_V1", None))
    r = run([("TSG_V2", [leg("NIFTY26D2225800CE", True, 650)], None), ("IC_V4", IC, None)])
    check("TC-GAPRISK-0004", "an intraday strategy's open legs are left out and said so", [s["id"] for s in r["strategies"]] == ["IC_V4"] and any("closes before the end of day" in n for n in r["notes"]), r["notes"])

    # ── TC-GAPRISK-0005 ── only open legs, and only the book that was asked for
    mixed = IC + [leg("NIFTY26D2225700PE", True, 650, book="PAPER"), leg("NIFTY26D2225900CE", True, 65, open_=False)]
    live, paper = run([("IC_V4", mixed, None)]), run([("IC_V4", mixed, None)], book="PAPER")
    check("TC-GAPRISK-0005", "LIVE: the two open LIVE legs only", sorted(x["symbol"] for x in live["legs"]) == ["NIFTY26D2225800CE", "NIFTY26D2226600CE"], live["legs"])
    check("TC-GAPRISK-0005", "PAPER: the paper leg only", [x["symbol"] for x in paper["legs"]] == ["NIFTY26D2225700PE"] and paper["book"] == "PAPER", paper["legs"])
    check("TC-GAPRISK-0005", "any other book name reads LIVE", run([("IC_V4", mixed, None)], book="both")["book"] == "LIVE")

    # ── TC-GAPRISK-0006 ── a contract that expires today cannot gap overnight (real clock, IST day)
    rows = [("IC_V4", [leg("NIFTY26D1825800CE", True, 65), leg("NIFTY26D2225800CE", True, 65), leg("NIFTY26DEC25800CE", True, 65)], None)]
    px = {"NIFTY26D1825800CE": 10.0, "NIFTY26D2225800CE": 90.0, "NIFTY26DEC25800CE": 150.0}
    r = run(rows, px=px)
    check("TC-GAPRISK-0006", "15:20 on the 18th: the contract of the 18th is left out", sorted(x["symbol"] for x in r["legs"]) == ["NIFTY26D2225800CE", "NIFTY26DEC25800CE"]
          and [x["why"] for x in r["skipped"]] == ["expires today"], (r["legs"], r["skipped"]))
    early = run(rows, px=px, now=ts("2026-12-18", "00:10"))      # 18:40 UTC on the 17th: still the 18th in India
    check("TC-GAPRISK-0006", "00:10 IST on the 18th is the 18th, not the UTC day", len(early["legs"]) == 2 and early["skipped"][0]["symbol"] == "NIFTY26D1825800CE", early["skipped"])
    before = run(rows, px=px, now=ts("2026-12-17", "15:20"))
    check("TC-GAPRISK-0006", "the day before, it is carried and counted", len(before["legs"]) == 3 and not before["skipped"], before["skipped"])

    # ── TC-GAPRISK-0022 ── ── GAP_RISK_MONTHLY_20261218 ── a contract named by month, on its own expiry day
    from datetime import date as _date
    mrows = [("VET_V1", [leg("NIFTY26DEC25800CE", True, 65), leg("NIFTY27JAN25800CE", True, 65)], None)]
    mpx = {"NIFTY26DEC25800CE": 12.0, "NIFTY27JAN25800CE": 300.0}
    listed = {"NIFTY26DEC25800CE": _date(2026, 12, 29), "NIFTY27JAN25800CE": _date(2027, 1, 26)}

    def mrun(day, exp):
        return GR.collect("LIVE", ts(day, "15:20"), read=lambda t: mrows, mark=lambda s, t: mpx.get(s), spot=lambda: 25900.0,
                          cfg_for=lambda sid: CFG.get(sid, {}), settings={}, expiry_of=exp)

    on = mrun("2026-12-29", listed.get)
    check("TC-GAPRISK-0022", "on its expiry day the month's contract is left out, next month's stays", [x["symbol"] for x in on["legs"]] == ["NIFTY27JAN25800CE"]
          and on["skipped"] == [{"strategy_id": "VET_V1", "symbol": "NIFTY26DEC25800CE", "why": "expires today"}], (on["legs"], on["skipped"]))
    check("TC-GAPRISK-0022", "the day before, both are carried", len(mrun("2026-12-28", listed.get)["legs"]) == 2)
    check("TC-GAPRISK-0022", "no contract list: it is counted (risk shown, never hidden)", len(mrun("2026-12-29", lambda s: None)["legs"]) == 2)
    check("TC-GAPRISK-0022", "a failing lookup falls back to the day in the name", len(mrun("2026-12-29", lambda s: 1 / 0)["legs"]) == 2
          and len(run([("IC_V4", [leg("NIFTY26D1825800CE", True, 65)], None)], px={"NIFTY26D1825800CE": 10.0})["legs"]) == 0)
    moved = GR.collect("LIVE", ts("2026-12-17", "15:20"), read=lambda t: [("IC_V4", [leg("NIFTY26D1825800CE", True, 65)], None)], mark=lambda s, t: 10.0,
                       spot=lambda: 25900.0, cfg_for=lambda sid: CFG.get(sid, {}), settings={}, expiry_of=lambda s: _date(2026, 12, 17))
    check("TC-GAPRISK-0022", "a listed day earlier than the name's (expiry moved for a holiday) wins", not moved["legs"] and moved["skipped"][0]["why"] == "expires today", moved)
    from app.fetcher import zerodha_instruments as ZI
    check("TC-GAPRISK-0022", "the list lives under the throw-away home here, and a missing list reads as 'not known'", str(ROOT) in str(ZI.INSTRUMENTS_PATH)
          and GR._listed_expiry("NIFTY26DEC25800CE") is None, ZI.INSTRUMENTS_PATH)
    ZI.INSTRUMENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    ZI.INSTRUMENTS_PATH.write_text("instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
                                   "1,1,NIFTY26DEC25800CE,NIFTY,0.0,2026-12-29,25800.0,0.05,65,CE,NFO-OPT,NFO\n"
                                   "2,2,NIFTY26DECFUT,NIFTY,0.0,2026-12-29,0,0.05,65,FUT,NFO-FUT,NFO\n"
                                   "3,3,BANKNIFTY26DEC55000CE,BANKNIFTY,0.0,2026-12-29,55000.0,0.05,30,CE,NFO-OPT,NFO\n"
                                   "4,4,NIFTY27JAN25800PE,NIFTY,0.0,not-a-date,25800.0,0.05,65,PE,NFO-OPT,NFO\n", encoding="utf-8")
    check("TC-GAPRISK-0022", "the real reader: a NIFTY option's listed day; futures, other indexes and a bad date are not known",
          GR._listed_expiry("NIFTY26DEC25800CE") == _date(2026, 12, 29) and GR._listed_expiry("NIFTY26DECFUT") is None
          and GR._listed_expiry("BANKNIFTY26DEC55000CE") is None and GR._listed_expiry("NIFTY27JAN25800PE") is None)
    real = GR.collect("LIVE", ts("2026-12-29", "15:20"), read=lambda t: mrows, mark=lambda s, t: mpx.get(s), spot=lambda: 25900.0, cfg_for=lambda sid: CFG.get(sid, {}), settings={})
    check("TC-GAPRISK-0022", "and collect uses it by default", [x["symbol"] for x in real["legs"]] == ["NIFTY27JAN25800CE"], real["legs"])
    ZI.INSTRUMENTS_PATH.unlink()

    # ── TC-GAPRISK-0007 ── gaps in what can be read are named, never guessed silently
    r = run([("IC_V4", IC + [leg("BANKNIFTY26D2255000CE", True, 30), leg("NIFTY26D2226000CE", True, 65, entry=40.0)], None), ("VET_V1", None, "OperationalError")])
    lg = {x["symbol"]: x for x in r["legs"]}
    check("TC-GAPRISK-0007", "no last price: valued from the entry price and counted", lg["NIFTY26D2226000CE"]["px"] == 40.0 and lg["NIFTY26D2226000CE"]["approx"] and r["approx"] == 1, lg)
    check("TC-GAPRISK-0007", "another index: named, not valued", r["skipped"] == [{"strategy_id": "IC_V4", "symbol": "BANKNIFTY26D2255000CE", "why": "not a NIFTY option"}], r["skipped"])
    check("TC-GAPRISK-0007", "a strategy that could not be read is said so", any("Velvet" in n and "could not be read" in n for n in r["notes"]) or any("VET_V1" in n and "could not be read" in n for n in r["notes"]), r["notes"])
    txt = GR.line(r) or ""
    check("TC-GAPRISK-0007", "the message carries all three", "valued from their entry price" in txt and "Not valued: BANKNIFTY26D2255000CE" in txt and "could not be read" in txt, txt)
    r2 = run([("IC_V4", [leg("NIFTY26D2226000CE", True, 65, entry=None)], None)], px={})
    check("TC-GAPRISK-0007", "no last price and no entry price: left out as 'no price'", r2["ok"] and not r2["legs"] and r2["skipped"][0]["why"] == "no price", r2)

    # ── TC-GAPRISK-0008 ── nothing to value, or NIFTY unknown
    r = run([("IC_V4", IC, None)], spot=None)
    check("TC-GAPRISK-0008", "NIFTY unknown: not ok, an error in words, no message", not r["ok"] and "NIFTY" in r["error"] and GR.line(r) is None, r)
    r = run([("IC_V4", [], None), ("VET_V1", [leg("NIFTY26D2225700PE", True, 130, open_=False)], None)], spot=None)
    check("TC-GAPRISK-0008", "nothing open: ok, no legs, no message (NIFTY is not even needed)", r["ok"] and not r["legs"] and GR.line(r) is None, r)
    boom = GR.collect("LIVE", NOW, read=lambda t: (_ for _ in ()).throw(RuntimeError("db")), settings={})
    check("TC-GAPRISK-0008", "the reader failing is an error in words, not an exception", not boom["ok"] and "could not be read" in boom["error"], boom)

    # ── TC-GAPRISK-0009 ── the limit
    rows = [("IC_V4", IC, None), ("VET_V1", VET, None)]
    check("TC-GAPRISK-0009", "worst case 1,47,810 against a limit of 1,00,000: over", run(rows, settings={"limit": 100000})["over"] is True)
    check("TC-GAPRISK-0009", "against 1,50,000: inside", run(rows, settings={"limit": 150000})["over"] is False)
    check("TC-GAPRISK-0009", "a limit of 0 never alerts", run(rows, settings={"limit": 0})["over"] is False)
    check("TC-GAPRISK-0009", "exactly at the limit is not over", run(rows, settings={"limit": 147810})["over"] is False)

    # ── TC-GAPRISK-0010 ── the message
    r = run(rows, settings={"limit": 100000})
    txt = GR.line(r)
    want = ["LIVE positions at 15:20 · NIFTY 25,900", "Carried tonight: Icefield 1 lot · Velvet 2 lots", "NIFTY opens 1,000 up: −₹30,810 · 1,500 up: −₹30,810",
            "NIFTY opens 1,000 down: −₹82,810 · 1,500 down: −₹1,47,810", "Worst case −₹1,47,810 (1,500 down): Velvet −₹1,53,400 · Icefield +₹5,590",
            "⚠️ Over your limit of ₹1,00,000.", "Options are valued at intrinsic value after the gap; a real open can be worse."]
    check("TC-GAPRISK-0010", "every line, in Indian digit grouping", txt.split("\n") == want, txt)
    check("TC-GAPRISK-0010", "nothing that breaks Telegram's HTML", not any(ch in txt for ch in "<>&"), txt)
    safe = run([("IC_V4", [leg("NIFTY26D2226600CE", False, 65)], None)])
    check("TC-GAPRISK-0010", "only bought options: 'No loss in any of these cases' is wrong when premium can be lost", "Worst case −₹260" in (GR.line(safe) or ""), GR.line(safe))
    gainy = run([("IC_V4", [leg("NIFTY26D2226600CE", False, 65)], None)], px={"NIFTY26D2226600CE": 0.0})
    check("TC-GAPRISK-0010", "nothing to lose: says so", "No loss in any of these cases." in (GR.line(gainy) or ""), GR.line(gainy))
    check("TC-GAPRISK-0010", "numbers: 0, hundreds, lakhs, crores", [GR._num(x) for x in (0, 999, 1000, 147810, 12345678)] == ["0", "999", "1,000", "1,47,810", "1,23,45,678"])

    # ── TC-GAPRISK-0011…0014 ── who is told
    def fresh():
        shutil.rmtree(GR._dir(), ignore_errors=True)

    def do(admin, rows=rows, settings=None, force=False, now=NOW):
        got = {"tg": [], "fleet": []}
        if settings is not None:
            GR.save_settings(settings)
        res = GR.send(now=now, force=force, collect_fn=lambda book, t: {**run(rows, book=book, now=t, settings=GR.load_settings()), "asked": book},
                      admin=admin, notify=got["tg"].append, fleet=got["fleet"].append)
        return res, got

    fresh()
    res, got = do(True, settings={"limit": 100000})
    d = (got["tg"] or [{}])[0]
    check("TC-GAPRISK-0011", "admin licence: one Telegram message, no separate Fleet call (the alert sender files it)", len(got["tg"]) == 1 and not got["fleet"] and res["sent"] == {"fleet": True, "telegram": True}, (got, res.get("sent")))
    check("TC-GAPRISK-0011", "it goes to the personal route with its own title", d.get("personal") is True and d.get("title") == "Gap risk tonight" and d.get("message") == res["text"], d)
    check("TC-GAPRISK-0011", "over the limit it is a warning", d.get("severity") == "warning", d)
    fresh()
    res, got = do(True, settings={"limit": 0})
    check("TC-GAPRISK-0011", "inside the limit it is information", got["tg"][0]["severity"] == "info", got["tg"])

    fresh()
    res, got = do(False, settings={"limit": 100000, "telegram": True})
    check("TC-GAPRISK-0012", "standard licence: the Fleet Monitor only, Telegram never", not got["tg"] and len(got["fleet"]) == 1 and res["sent"] == {"fleet": True, "telegram": False}, (got, res.get("sent")))
    last = GR.last_sent() or {}
    check("TC-GAPRISK-0012", "nothing with figures is kept on a standard user's machine", last.get("day") == "2026-12-18" and "text" not in last and "worst" not in last, last)

    fresh()
    res, got = do(True, settings={"telegram": False})
    check("TC-GAPRISK-0013", "admin with Telegram switched off: the Fleet Monitor only", not got["tg"] and len(got["fleet"]) == 1 and res["sent"]["telegram"] is False, (got, res.get("sent")))

    fresh()
    GR.save_settings({"telegram": True})
    r1, g1 = do(True)
    r2, g2 = do(True, now=NOW + 600)
    r3, g3 = do(True, now=NOW + 900, force=True)
    r4, g4 = do(True, now=NOW + 86400 * 3)
    check("TC-GAPRISK-0014", "once a day", len(g1["tg"]) == 1 and not g2["tg"] and not g2["fleet"] and r2["why"] == "already sent today", r2)
    check("TC-GAPRISK-0014", "'send now' sends again", len(g3["tg"]) == 1)
    check("TC-GAPRISK-0014", "and the next trading day it goes again", len(g4["tg"]) == 1)
    fresh()
    r5, g5 = do(True, rows=[("IC_V4", [], None)])
    check("TC-GAPRISK-0014", "nothing carried: nothing sent, and tomorrow is not blocked", r5["sent"] is None and not g5["tg"] and not g5["fleet"] and GR.last_sent() is None, r5)
    r6 = GR.send(now=NOW, collect_fn=lambda b, t: {"ok": False, "error": "NIFTY's price is not known"}, admin=True, notify=lambda d: 1 / 0, fleet=lambda d: 1 / 0)
    check("TC-GAPRISK-0014", "could not be valued: nothing sent", r6["sent"] is None and "NIFTY" in r6["why"], r6)
    r7 = GR.send(now=NOW, collect_fn=lambda b, t: run(rows), admin=True, notify=lambda d: 1 / 0)
    check("TC-GAPRISK-0014", "a failing sender is reported, not raised, and can be retried", r7["sent"] is None and "could not be sent" in r7["why"] and GR.last_sent() is None, r7)

    # ── TC-GAPRISK-0015 ── the 15:20 job
    fresh()
    calls = []
    real_send, real_td = GR.send, GR._trading_day
    GR.send = lambda now=None, **kw: calls.append(now) or {"ok": True}
    try:
        GR._trading_day = lambda d: False
        check("TC-GAPRISK-0015", "a holiday: nothing", GR.evening_job(NOW) is None and not calls)
        GR._trading_day = lambda d: str(d) == "2026-12-18"
        check("TC-GAPRISK-0015", "a trading day: it runs, with the IST day of the real clock", GR.evening_job(NOW) == {"ok": True} and calls == [NOW], calls)
        GR.save_settings({"enabled": False})
        check("TC-GAPRISK-0015", "switched off: nothing", GR.evening_job(NOW) is None and len(calls) == 1)
        GR.save_settings({"enabled": True})
        GR.send = lambda now=None, **kw: 1 / 0
        check("TC-GAPRISK-0015", "an error inside never reaches the scheduler", GR.evening_job(NOW) is None)
    finally:
        GR.send, GR._trading_day = real_send, real_td
    check("TC-GAPRISK-0015", "the job time is 15:20", GR.JOB_TIME == (15, 20))

    # ── TC-GAPRISK-0016 ── settings
    fresh()
    check("TC-GAPRISK-0016", "defaults", GR.load_settings() == {"enabled": True, "telegram": True, "moves": [1000, 1500], "limit": 0})
    s = GR.save_settings({"moves": "1500, 500; 1500, 99, 9000, x", "limit": "250000.4", "telegram": 0})
    check("TC-GAPRISK-0016", "gap sizes: sorted, no repeats, 100 to 5,000 only", s["moves"] == [500, 1500] and s["limit"] == 250000 and s["telegram"] is False, s)
    check("TC-GAPRISK-0016", "read back from the file", GR.load_settings() == s and json.loads((GR._dir() / "gap_risk.json").read_text())["limit"] == 250000)
    check("TC-GAPRISK-0016", "at most three sizes; nothing usable falls back", GR.clean_moves([400, 300, 200, 100]) == [100, 200, 300] and GR.clean_moves("abc") == [1000, 1500] and GR.clean_moves(None) == [1000, 1500])
    check("TC-GAPRISK-0016", "a negative or unreadable limit is 0", GR.clean_settings({"limit": -5})["limit"] == 0 and GR.clean_settings({"limit": "x"})["limit"] == 0 and GR.clean_settings(None)["limit"] == 0)
    s2 = GR.save_settings({"limit": 100000})
    check("TC-GAPRISK-0016", "saving one field keeps the others", s2["moves"] == [500, 1500] and s2["telegram"] is False and s2["limit"] == 100000, s2)
    (GR._dir() / "gap_risk.json").write_text("{not json")
    check("TC-GAPRISK-0016", "a broken file reads as the defaults", GR.load_settings()["moves"] == [1000, 1500])

    # ── TC-GAPRISK-0017 ── the routes are for an admin licence only
    fresh()
    real_admin, real_collect, real_send = GR.is_admin, GR.collect, GR.send

    def code(fn, *a):
        try:
            fn(*a)
            return 200
        except HTTPException as e:
            return e.status_code

    try:
        GR.collect = lambda book="LIVE", *a, **k: {"ok": True, "book": book, "legs": []}
        GR.send = lambda **k: {"sent": None, "why": "nothing is carried tonight"}
        GR.is_admin = lambda: False
        check("TC-GAPRISK-0017", "standard licence: 403 on all three, and nothing saved", [code(RT.now), code(RT.settings, {"limit": 5}), code(RT.send)] == [403, 403, 403]
              and not (GR._dir() / "gap_risk.json").exists())
        GR.is_admin = lambda: 1 / 0
        check("TC-GAPRISK-0017", "a licence that cannot be read: 403", [code(RT.now), code(RT.settings, {}), code(RT.send)] == [403, 403, 403])
        GR.is_admin = lambda: True
        j = RT.now("PAPER")
        check("TC-GAPRISK-0017", "admin: the figures, the settings and the job time", j["ok"] and j["result"]["book"] == "PAPER" and j["settings"]["moves"] == [1000, 1500] and j["job_time"] == "15:20", j)
        check("TC-GAPRISK-0017", "admin: settings are cleaned and saved", RT.settings({"limit": 300000, "moves": "800"})["settings"] == {"enabled": True, "telegram": True, "moves": [800], "limit": 300000})
        check("TC-GAPRISK-0017", "admin: 'send now' says why nothing went", RT.send() == {"ok": True, "sent": None, "why": "nothing is carried tonight", "text": None})
    finally:
        GR.is_admin, GR.collect, GR.send = real_admin, real_collect, real_send
    check("TC-GAPRISK-0017", "outside the app there is no admin licence: fail closed", GR.is_admin() is False)

    # ── TC-GAPRISK-0018 ── the real readers on an empty home never raise
    fresh()
    r = GR.collect("LIVE", NOW)
    check("TC-GAPRISK-0018", "ok with nothing open, or an error in words", isinstance(r, dict) and (r["ok"] and not r["legs"] or bool(r.get("error"))), r)
    check("TC-GAPRISK-0018", "and the job, on the same empty home, sends nothing", GR.send(now=NOW, admin=False, notify=lambda d: 1 / 0, fleet=lambda d: 1 / 0)["sent"] is None)

    # ── TC-GAPRISK-0019 ── the message is about LIVE positions; paper never reaches it
    fresh()
    asked = []
    GR.send(now=NOW, collect_fn=lambda book, t: asked.append(book) or run([("IC_V4", [leg("NIFTY26D2225700PE", True, 650, book="PAPER")], None)], book=book),
            admin=True, notify=lambda d: asked.append("SENT"), fleet=lambda d: asked.append("SENT"))
    check("TC-GAPRISK-0019", "it asks for the LIVE book and a paper-only machine sends nothing", asked == ["LIVE"], asked)

    # ── TC-GAPRISK-0020 / 0021 ── wiring (read from the files next to this suite)
    top = Path(__file__).resolve().parents[3]
    srv, page = top / "backend" / "app" / "api_server.py", top / "frontend" / "src" / "pages" / "Analytics.jsx"
    if srv.is_file():
        s = srv.read_text(encoding="utf-8")
        check("TC-GAPRISK-0020", "the routes are mounted behind the admin gate", "app.include_router(gap_risk_router, dependencies=[Depends(_require_admin_ui)])" in s)
        check("TC-GAPRISK-0020", "the job is on the app scheduler, Mon–Fri, India time, one at a time", 'id="gap_risk_evening"' in s and "_gap_risk_job" in s
              and s[s.index("_gap_risk_job, trigger"):s.index('id="gap_risk_evening"') + 200].count('timezone="Asia/Kolkata"') == 1 and "max_instances=1" in s[s.index('id="gap_risk_evening"'):s.index('id="gap_risk_evening"') + 200])
    else:
        print("  skip TC-GAPRISK-0020 (api_server.py is not beside this copy)")
    if page.is_file():
        s = page.read_text(encoding="utf-8")
        check("TC-GAPRISK-0021", "the tab is listed for an admin licence only, once the licence is known", '...(entLoaded && isAdminUi ? [["gaprisk"' in s)
        check("TC-GAPRISK-0021", "and drawn under the same condition", '{activeTab === "gaprisk" && entLoaded && isAdminUi && <GapRiskPanel />}' in s)
    else:
        print("  skip TC-GAPRISK-0021 (Analytics.jsx is not beside this copy)")
finally:
    shutil.rmtree(ROOT, ignore_errors=True)

print(f"\n{PASSES[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILED: " + "; ".join(FAILS))
sys.exit(1 if FAILS else 0)
