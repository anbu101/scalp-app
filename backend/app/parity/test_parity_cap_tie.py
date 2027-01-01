# backend/app/parity/test_parity_cap_tie.py — ── PICK_RECORD_20261218 ── (TD-297) TC-CAPTIE-0001…0016
# A "different strike" row that was only a tie at the premium cap says so, with the cap and the two
# prices; a leg entered on an earlier day is marked carried in. Cases are the real ones of 17 and
# 18 Dec 2026 (Icefield's short PE at the ₹100 cap, Tigris 2's PE wing at the ₹3.5 cap).
# Run: cd backend && PYTHONPATH=$PWD python3 app/parity/test_parity_cap_tie.py
import json
import os
import sqlite3
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from app.parity import parity_core as PC          # noqa: E402
from app.engine import pick_record as PR          # noqa: E402
from app.recorder import rec_db as RD             # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
OK, FAILS = [0], []
D = date(2026, 12, 17)


def check(tc, name, cond, detail=""):
    if cond:
        OK[0] += 1
        print(f"  PASS  {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL  {tc} {name}  [{str(detail)[:500]}]")


def T(h, mi, s=0, d=D):
    return int(datetime(d.year, d.month, d.day, h, mi, s, tzinfo=IST).timestamp())


def leg(sym, side, entry, entry_ts, exit=None, exit_ts=None, qty=130, **kw):
    l = {"symbol": sym, "side": side, "type": sym[-2:], "strike": float(sym[-7:-2]), "qty": qty, "entry": entry,
         "entry_ts": entry_ts, "exit": exit, "exit_ts": exit_ts, "reason": "SL" if exit else None,
         "synthetic": False, "book": "PAPER", "open": exit is None}
    l.update(kw)
    return l


P400, P350 = "NIFTY26D2225400PE", "NIFTY26D2225350PE"
# the candles the replay used: 25400PE closed 09:17 at 100.30 (over the ₹100 cap), 25350PE at 83.75
CIDX = {P400: [(T(9, 16), 104.0, 105.0, 101.0, 102.1), (T(9, 17), 102.1, 102.4, 99.9, 100.30), (T(9, 18), 100.2, 100.4, 97.0, 98.0)],
        P350: [(T(9, 17), 85.0, 85.2, 83.1, 83.75), (T(9, 18), 83.7, 84.0, 81.0, 82.0)]}
picks = Path(tempfile.mkdtemp(prefix="picks_"))
_real = PR.root
PR.root = lambda: picks
PR.note("IC_V4", "PAPER", "ENTRY", "L2", "SELL", "PE", 100, P400,
        [(P400, 99.2), (P350, 83.1), ("NIFTY26D2225450PE", 118.0), ("NIFTY26D2225300PE", 70.0)], now=T(9, 18, 2))
PR.root = _real


def rows_for(bt, app):
    rows = PC.match(bt, app)
    return PC.tag_cap_ties(rows, "IC_V4", "PAPER", D, CIDX, picks)


# ── TC-CAPTIE-0001 ── the 17 Dec Icefield case with the app's record: a tie, both prices shown
b = leg(P350, "SELL", 83.75, T(9, 18), 60.0, T(14, 0))
a = leg(P400, "SELL", 99.2, T(9, 18, 2), 70.0, T(14, 0))
r = rows_for([b], [a])[0]
ct = r.get("cap_tie") or {}
check("TC-CAPTIE-0001", "still a DIFF_STRIKE row, now marked a tie at the cap", r["status"] == "DIFF_STRIKE" and ct.get("tie") == "yes", r)
check("TC-CAPTIE-0001", "with the cap, the deciding contract and what each side saw",
      (ct.get("cap"), ct.get("sym"), ct.get("bt_px"), ct.get("app_px"), ct.get("at"), ct.get("steps"), ct.get("recorded"))
      == (100.0, P400, 100.30, 99.2, "09:18:02", 1, True), ct)
check("TC-CAPTIE-0001", "and one plain sentence",
      ct.get("text") == f"tie at the cap ₹100: {P400} was ₹100.30 on the backtest's candle and ₹99.20 when the app picked (09:18:02)", ct.get("text"))

# ── TC-CAPTIE-0002 ── the other direction: the backtest took the dearer strike, the app saw it over the cap
picks2 = Path(tempfile.mkdtemp(prefix="picks2_"))
PR.root = lambda: picks2
PR.note("IC_V4", "PAPER", "ENTRY", "L2", "SELL", "PE", 100, P350, [(P400, 100.6), (P350, 84.0)], now=T(9, 18, 3))
PR.root = _real
c2 = {P400: [(T(9, 17), 101.0, 101.5, 99.0, 99.60)], P350: CIDX[P350]}
rows = PC.tag_cap_ties(PC.match([leg(P400, "SELL", 99.60, T(9, 18), 60.0, T(14, 0))], [leg(P350, "SELL", 84.0, T(9, 18, 3), 61.0, T(14, 0))]),
                       "IC_V4", "PAPER", D, c2, picks2)
ct2 = rows[0]["cap_tie"]
check("TC-CAPTIE-0002", "backtest's strike was under the cap on its candle (99.60) and over it when the app looked (100.60): a tie",
      ct2["tie"] == "yes" and ct2["sym"] == P400 and ct2["bt_px"] == 99.60 and ct2["app_px"] == 100.6, ct2)

# ── TC-CAPTIE-0003 ── the record does not explain it: said plainly, not called a tie
picks3 = Path(tempfile.mkdtemp(prefix="picks3_"))
PR.root = lambda: picks3
PR.note("IC_V4", "PAPER", "ENTRY", "L2", "SELL", "PE", 100, P350, [(P400, 97.0), (P350, 83.0)], now=T(9, 18, 3))
PR.root = _real
rows = PC.tag_cap_ties(PC.match([leg(P400, "SELL", 99.60, T(9, 18), 60.0, T(14, 0))], [leg(P350, "SELL", 83.0, T(9, 18, 3), 61.0, T(14, 0))]),
                       "IC_V4", "PAPER", D, c2, picks3)
ct3 = rows[0]["cap_tie"]
check("TC-CAPTIE-0003", "both sides saw the dearer strike under the cap yet the app took the cheaper: not a tie",
      ct3["tie"] == "no" and "do not explain" in ct3["text"], ct3)

# ── TC-CAPTIE-0004 ── no record (an older day, another machine without the file): candles only → "likely"
none = Path(tempfile.mkdtemp(prefix="nopicks_"))
rows = PC.tag_cap_ties(PC.match([b], [a]), "IC_V4", "PAPER", D, CIDX, none)
ct4 = rows[0]["cap_tie"]
check("TC-CAPTIE-0004", "app took the dearer strike below the price the backtest's candle closed at: likely a tie",
      ct4["tie"] == "likely" and ct4["recorded"] is False and ct4["cap"] is None and ct4["bt_px"] == 100.30 and ct4["app_px"] == 99.2
      and ct4["text"] == f"likely a tie at the cap: {P400} was ₹100.30 on the backtest's candle; the app took it at ₹99.20", ct4)
rows = PC.tag_cap_ties(PC.match([leg(P400, "SELL", 99.60, T(9, 18), 60.0, T(14, 0))], [leg(P350, "SELL", 84.0, T(9, 18, 3), 61.0, T(14, 0))]),
                       "IC_V4", "PAPER", D, {P400: [(T(9, 17), 101.0, 101.5, 99.0, 99.60), (T(9, 18), 99.7, 101.2, 98.0, 98.5)], P350: CIDX[P350]}, none)
check("TC-CAPTIE-0004", "the other direction (backtest took the dearer strike) proves nothing without the cap: no label, never guessed",
      rows[0]["cap_tie"]["tie"] is None and rows[0]["cap_tie"]["text"] is None, rows[0]["cap_tie"])
rows = PC.tag_cap_ties(PC.match([leg(P350, "SELL", 83.75, T(9, 18), 60.0, T(14, 0))], [leg(P400, "SELL", 101.0, T(9, 18, 2), 70.0, T(14, 0))]),
                       "IC_V4", "PAPER", D, CIDX, none)
check("TC-CAPTIE-0004", "the app took the dearer strike ABOVE the backtest's price for it: not a tie, no label",
      rows[0]["cap_tie"]["tie"] is None, rows[0]["cap_tie"])
far = "NIFTY26D2225000PE"
rows = PC.tag_cap_ties(PC.match([leg(far, "BUY", 3.1, T(9, 18), 1.0, T(14, 0))], [leg("NIFTY26D2225500PE", "BUY", 5.1, T(9, 18, 2), 2.0, T(14, 0))]),
                       "IC_V4", "PAPER", D, {}, none)
check("TC-CAPTIE-0004", "ten strikes apart with no record is not called a tie", rows[0]["cap_tie"]["tie"] is None and rows[0]["cap_tie"]["steps"] == 10, rows[0]["cap_tie"])

# ── TC-CAPTIE-0005 ── picks minutes apart (an adjustment after a stop at another minute): timing, not a tie
rows = PC.tag_cap_ties(PC.match([leg(P350, "BUY", 83.75, T(10, 41), 90.0, T(14, 0))], [leg(P400, "BUY", 99.2, T(10, 48), 95.0, T(14, 0))]),
                       "IC_V4", "PAPER", D, CIDX, picks)
ct5 = rows[0]["cap_tie"]
check("TC-CAPTIE-0005", "7 minutes apart: a timing difference", rows[0]["status"] == "DIFF_STRIKE" and ct5["tie"] == "no" and ct5["text"].startswith("picked 7 min apart"), ct5)

# ── TC-CAPTIE-0006 ── carried in: a leg entered on an earlier day, closed today
yday = date(2026, 12, 16)
bc = leg(P350, "SELL", 83.75, T(9, 18, d=yday), 60.0, T(9, 20))
ac = leg(P400, "SELL", 99.2, T(9, 18, 2, d=yday), 70.0, T(9, 20))
same = leg(P350, "SELL", 83.75, T(9, 18, 1, d=yday), 60.0, T(9, 20))
rows = PC.tag_cap_ties(PC.match([bc], [ac]) + PC.match([dict(bc)], [same]) + PC.match([b], [a]), "IC_V4", "PAPER", D, CIDX, none)
check("TC-CAPTIE-0006", "the legs entered yesterday are marked carried in (a different strike and a matched one); today's is not",
      [bool(x.get("carried_in")) for x in rows] == [True, True, False], [(x["status"], x.get("carried_in")) for x in rows])

# ── TC-CAPTIE-0007 ── the summary counts them and the one-line status says so; the verdict is unchanged
s = PC.summarise(rows_for([b], [a]))
check("TC-CAPTIE-0007", "summary: 1 different strike, 1 tie at the cap, verdict as before",
      s["diff_strike"] == 1 and s["cap_ties"] == 1 and s["diff_strike_carried"] == 0 and s["verdict"] == "same trades, different strikes", s)
res = {"ok": True, "strategy_id": "IC_V4", "name": "Icefield", "book": "PAPER", "summary": s, "rows": []}
check("TC-CAPTIE-0007", "line: every different strike was a tie", PC.line_for(res) == "Icefield ⚠ 1 strike tie at the cap", PC.line_for(res))
s2 = dict(s, diff_strike=3, cap_ties=2, diff_strike_carried=1)
check("TC-CAPTIE-0007", "line: some were ties", PC.line_for(dict(res, summary=s2)) == "Icefield ⚠ 3 different strike · 2 ties", PC.line_for(dict(res, summary=s2)))
check("TC-CAPTIE-0007", "line: two, both ties", PC.line_for(dict(res, summary=dict(s, diff_strike=2, cap_ties=2))) == "Icefield ⚠ 2 strike ties at the cap")
check("TC-CAPTIE-0007", "the status part fits the evening card's 30 characters",
      all(len(PC.line_for(dict(res, summary=x)).split("Icefield ", 1)[1]) <= 30 for x in (s, s2, dict(s, diff_strike=9, cap_ties=8))))
sl = PC.summarise(PC.tag_cap_ties(PC.match([b], [a]), "IC_V4", "PAPER", D, CIDX, none))
check("TC-CAPTIE-0007", "a likely tie is counted as a tie, and counted apart as likely",
      sl["cap_ties"] == 1 and sl["cap_ties_likely"] == 1 and s["cap_ties_likely"] == 0
      and PC.line_for(dict(res, summary=sl)) == "Icefield ⚠ 1 strike tie at the cap", sl)
s3 = {k: v for k, v in s.items() if k not in ("cap_ties", "diff_strike_carried")}
check("TC-CAPTIE-0007", "a result stored before this change reads as it did", PC.line_for(dict(res, summary=s3)) == "Icefield ⚠ 1 different strike")
plain = PC.summarise(PC.match([b], [leg(P350, "SELL", 83.7, T(9, 18, 2), 60.0, T(14, 0))]))
check("TC-CAPTIE-0007", "matched legs: no tie counted, verdict untouched", plain["cap_ties"] == 0 and plain["diff_strike"] == 0, plain)

# ── TC-CAPTIE-0008 ── the candles are read from the replay's own pack, around the entries only
fd, pack = tempfile.mkstemp(suffix=".db")
os.close(fd)
c = sqlite3.connect(pack)
c.executescript(RD._SCHEMA.split("CREATE TABLE IF NOT EXISTS band")[0])
tok = 1
for sym, cs in CIDX.items():
    for (ts, o, h, l_, cl) in cs + [(T(13, 0), 50.0, 51.0, 49.0, 50.5)]:
        c.execute(f"INSERT INTO backtest_candles_1m ({RD.COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (tok, ts, "NIFTY", sym, "PE", float(sym[-7:-2]), "2026-12-22", o, h, l_, cl, 10, 10))
    tok += 1
c.commit()
c.close()
idx = PC.cap_candles(pack, [b], [a])
os.unlink(pack)
check("TC-CAPTIE-0008", "both contracts' candles around 09:18 are read; the 13:00 candle is not",
      sorted(idx) == sorted([P350, P400]) and [x[0] for x in idx[P400]] == [T(9, 16), T(9, 17), T(9, 18)]
      and PC._bt_view(idx, b, P400) == (83.75, [100.30]), idx)
check("TC-CAPTIE-0008", "no legs, nothing read", PC.cap_candles("/no/such/pack.db", [], []) == {})

# ── TC-CAPTIE-0009 ── never raises: unreadable rows are left as they were
bad = [{"status": "DIFF_STRIKE", "bt": {"symbol": "X"}, "app": {"symbol": "Y"}}, {"status": "MISSED", "bt": b, "app": None}, {}]
out = PC.tag_cap_ties(bad, "IC_V4", "PAPER", D, None, "/no/such/folder")
check("TC-CAPTIE-0009", "rows it cannot read come back untouched", out is bad and "cap_tie" not in bad[0] and "cap_tie" not in bad[1])

# ── TC-CAPTIE-0010 ── a price exactly at the cap is under it (the rule is "at or under"), on either side
def with_rec(app_prices, pick, bt, app, cidx, kind="ENTRY", action="SELL", at=(9, 18, 2)):
    root = Path(tempfile.mkdtemp(prefix="picksx_"))
    PR.root = lambda: root
    PR.note("IC_V4", "PAPER", kind, "L2", action, "PE", 100, pick, app_prices, now=T(*at))
    PR.root = _real
    return PC.tag_cap_ties(PC.match([bt], [app]), "IC_V4", "PAPER", D, cidx, root)[0]["cap_tie"]


x = with_rec([(P400, 100.0), (P350, 83.1)], P400, b, leg(P400, "SELL", 100.0, T(9, 18, 2), 70.0, T(14, 0)), CIDX)
check("TC-CAPTIE-0010", "the app saw the strike at exactly the cap and took it; the backtest saw 100.30: a tie", x["tie"] == "yes" and x["app_px"] == 100.0, x)
c100 = {P400: [(T(9, 17), 101.0, 101.5, 99.0, 100.0)], P350: CIDX[P350]}
x = with_rec([(P400, 100.05), (P350, 83.1)], P350, leg(P400, "SELL", 100.0, T(9, 18), 60.0, T(14, 0)),
             leg(P350, "SELL", 83.1, T(9, 18, 2), 61.0, T(14, 0)), c100)
check("TC-CAPTIE-0010", "the backtest's candle was exactly at the cap (taken), the app saw 100.05 (passed over): a tie",
      x["tie"] == "yes" and x["bt_px"] == 100.0 and x["app_px"] == 100.05, x)

# ── TC-CAPTIE-0011 ── which contract the cap decides on, when the candles cannot say: lower strike for a CE, higher for a PE
C300, C350 = "NIFTY26D2226300CE", "NIFTY26D2226350CE"
x = PC.tag_cap_ties(PC.match([leg(C350, "SELL", 88.0, T(9, 18), 60.0, T(14, 0))], [leg(C300, "SELL", 99.0, T(9, 18, 2), 70.0, T(14, 0))]),
                    "IC_V4", "PAPER", D, {}, none)[0]["cap_tie"]
y = PC.tag_cap_ties(PC.match([b], [a]), "IC_V4", "PAPER", D, {}, none)[0]["cap_tie"]
check("TC-CAPTIE-0011", "CE: the lower strike is the dearer one; PE: the higher strike", x["sym"] == C300 and y["sym"] == P400 and x["tie"] is None and y["tie"] is None, (x, y))
cce = {C300: [(T(9, 17), 103.0, 103.5, 100.0, 100.6)], C350: [(T(9, 17), 89.0, 89.5, 87.5, 88.0)]}
x = PC.tag_cap_ties(PC.match([leg(C350, "SELL", 88.0, T(9, 18), 60.0, T(14, 0))], [leg(C300, "SELL", 99.0, T(9, 18, 2), 70.0, T(14, 0))]),
                    "IC_V4", "PAPER", D, cce, none)[0]["cap_tie"]
check("TC-CAPTIE-0011", "a CE pair with candles: likely a tie, on the lower strike", x["tie"] == "likely" and x["sym"] == C300 and x["bt_px"] == 100.6, x)

# ── TC-CAPTIE-0012 ── two strikes apart, candles there, no record: not called a tie
P450 = "NIFTY26D2225450PE"
c2s = dict(CIDX, **{P450: [(T(9, 17), 120.0, 121.0, 118.0, 119.0)]})
x = PC.tag_cap_ties(PC.match([b], [leg(P450, "SELL", 99.0, T(9, 18, 2), 70.0, T(14, 0))]), "IC_V4", "PAPER", D, c2s, none)[0]["cap_tie"]
check("TC-CAPTIE-0012", "two steps apart without a record: no label", x["steps"] == 2 and x["tie"] is None and x["bt_px"] == 119.0, x)

# ── TC-CAPTIE-0013 ── the app's price is the one on its record, not its fill (a LIVE fill differs from the quote)
x = with_rec([(P400, 99.2), (P350, 83.1)], P400, b, leg(P400, "SELL", 98.6, T(9, 18, 4), 70.0, T(14, 0)), CIDX)
check("TC-CAPTIE-0013", "quote 99.20 on the record, fill 98.60: the sentence quotes 99.20", x["tie"] == "yes" and x["app_px"] == 99.2 and "₹99.20 when the app picked" in x["text"], x)
x = with_rec([(P400, 99.2), (P350, 83.1)], P400, b, a, CIDX, action="BUY")
check("TC-CAPTIE-0013", "a record of the other side (a BUY of the same contract) is not this SELL's record", x["recorded"] is False and x["tie"] == "likely", x)

# ── TC-CAPTIE-0014 ── an adjustment buy: the runner picks on the OPEN of the entry minute, not the close before it
adj_b = leg(P350, "BUY", 83.0, T(10, 41), 90.0, T(14, 0))
adj_a = leg(P400, "BUY", 99.2, T(10, 41, 5), 95.0, T(14, 0))
cadj = {P350: [(T(10, 40), 85.0, 85.5, 83.5, 84.0), (T(10, 41), 83.0, 83.4, 82.0, 82.5)],
        P400: [(T(10, 40), 101.0, 101.5, 100.0, 100.40), (T(10, 41), 99.50, 99.9, 98.0, 98.4)]}
check("TC-CAPTIE-0014", "the reading that reproduces the runner's own price is the 10:41 open, so the other strike was 99.50 (not 100.40)",
      PC._bt_view(cadj, adj_b, P400) == (83.0, [99.50]))
x = with_rec([(P400, 99.2), (P350, 83.1)], P400, adj_b, adj_a, cadj, kind="ADJ", action="BUY", at=(10, 41, 5))
check("TC-CAPTIE-0014", "the backtest saw the dearer strike UNDER the cap and still passed it over: not a tie, said so",
      x["tie"] == "no" and "do not explain" in x["text"], x)
camb = {P350: [(T(10, 40), 85.0, 85.5, 83.0, 83.0), (T(10, 41), 83.0, 83.4, 82.0, 82.5)], P400: cadj[P400]}
x = with_rec([(P400, 99.2), (P350, 83.1)], P400, adj_b, adj_a, camb, kind="ADJ", action="BUY", at=(10, 41, 5))
check("TC-CAPTIE-0014", "two readings reproduce the runner's price and fall on either side of the cap (100.40 / 99.50): not known, no label",
      PC._bt_view(camb, adj_b, P400) == (83.0, [100.40, 99.50]) and x["tie"] is None and x["text"] is None, x)
cagree = {P350: camb[P350], P400: [(T(10, 40), 101.0, 101.5, 100.0, 100.40), (T(10, 41), 100.60, 100.9, 98.0, 98.4)]}
x = with_rec([(P400, 99.2), (P350, 83.1)], P400, adj_b, adj_a, cagree, kind="ADJ", action="BUY", at=(10, 41, 5))
check("TC-CAPTIE-0014", "two readings that differ (100.40 / 100.60) but both sit over the cap: a tie, the first price quoted",
      x["tie"] == "yes" and x["bt_px"] == 100.40, x)
cnone = {P350: [(T(10, 40), 85.0, 85.5, 83.5, 84.2), (T(10, 41), 83.6, 83.9, 82.0, 82.5)], P400: cadj[P400]}
check("TC-CAPTIE-0014", "no reading reproduces the runner's price: the other strike is unknown", PC._bt_view(cnone, adj_b, P400) == (83.0, []))
c2nd = {P350: [(T(11, 30), 85.0, 85.5, 83.0, 83.75)], P400: [(T(11, 30), 101.0, 101.5, 100.0, 100.30)]}
check("TC-CAPTIE-0014", "a second condor (the close of its own minute) is read the same self-checking way",
      PC._bt_view(c2nd, leg(P350, "SELL", 83.75, T(11, 30), 60.0, T(14, 0)), P400) == (83.75, [100.30]))

# ── TC-CAPTIE-0015 ── a candle the runner would not have used (older than 3 minutes) is not quoted as its price
cold = {P350: CIDX[P350], P400: [(T(9, 14), 101.0, 101.5, 100.0, 100.40)]}
x = with_rec([(P400, 99.2), (P350, 83.1)], P400, b, a, cold)
check("TC-CAPTIE-0015", "the app's strike last traded 4 minutes before entry: the backtest's price for it is unknown, no label",
      PC._bt_view(cold, b, P400) == (83.75, []) and x["tie"] is None, x)

# ── TC-CAPTIE-0016 ── the day run itself: the label, the count and the picks folder reach the stored result
packs = []


def fake_pack(d, main_path=None, d_from=None, **k):
    fd2, pk = tempfile.mkstemp(suffix=".db")
    os.close(fd2)
    cc = sqlite3.connect(pk)
    cc.executescript(RD._SCHEMA.split("CREATE TABLE IF NOT EXISTS band")[0])
    n = 1
    for sym, cs in CIDX.items():
        for (ts, o, h, l_, cl) in cs:
            cc.execute(f"INSERT INTO backtest_candles_1m ({RD.COLS}) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (n, ts, "NIFTY", sym, "PE", float(sym[-7:-2]), "2026-12-22", o, h, l_, cl, 10, 10))
        n += 1
    cc.commit()
    cc.close()
    packs.append(pk)
    return pk, {"special_days": [], "day_spot_bars": 375, "option_rows": 10}


_bp, _rp = PC.build_pack, PC.replay
PC.build_pack = fake_pack
PC.replay = lambda sid, d, pack, cfg, d_from=None, summary_out=None: [dict(b)]
raw = [{"symbol": P400, "short": True, "qty": 130, "entry": 99.2, "exit": 70.0, "entry_ts": T(9, 18, 2), "exit_ts": T(14, 0),
        "reason": "SL", "open": False, "book": "PAPER"}]
try:
    res = PC.run_day("IC_V4", D, "PAPER", legs_raw=raw, cfg_provider=lambda day, sid, until=None: ({"legs": []}, []), picks_root=picks)
    res0 = PC.run_day("IC_V4", D, "PAPER", legs_raw=raw, cfg_provider=lambda day, sid, until=None: ({"legs": []}, []), picks_root=none)
finally:
    PC.build_pack, PC.replay = _bp, _rp
row = next((r for r in (res.get("rows") or []) if r["status"] == "DIFF_STRIKE"), {})
check("TC-CAPTIE-0016", "run_day: the row carries the tie from the given picks folder and the replay's candles",
      res.get("ok") and (row.get("cap_tie") or {}).get("tie") == "yes" and row["cap_tie"]["bt_px"] == 100.30 and row["cap_tie"]["recorded"], res.get("error") or row)
check("TC-CAPTIE-0016", "…the summary counts it, the verdict is as before, the line says tie",
      res.get("ok") and res["summary"]["cap_ties"] == 1 and res["summary"]["verdict"] == "same trades, different strikes"
      and PC.line_for(res) == "Icefield ⚠ 1 strike tie at the cap", res.get("summary"))
row0 = next((r for r in (res0.get("rows") or []) if r["status"] == "DIFF_STRIKE"), {})
check("TC-CAPTIE-0016", "…another folder with no record: the same row is only 'likely'", (row0.get("cap_tie") or {}).get("tie") == "likely", row0.get("cap_tie"))
check("TC-CAPTIE-0016", "…the result is stored and read back whole (plain JSON), and the pack is removed",
      json.loads(json.dumps(res, default=str))["rows"][0].get("cap_tie", row["cap_tie"]) is not None and not any(os.path.exists(x) for x in packs))

# ── TC-CAPTIE-0017…0019 ── ── ENTRY_ON_TIME_20270101 ── (DEF-445) the account guard left the backtest's strike out.
# 23 Dec 2026, Icefield LIVE on the VPS: the adjustment buy at 12:43:45 saw 25550 CE at 115.90 under its ₹120 cap. Another
# strategy on the account was short that call, so the app bought 25600 CE.
C500, C550, C600 = "NIFTY26DEC25500CE", "NIFTY26DEC25550CE", "NIFTY26DEC25600CE"
CHELD = {C550: [(T(12, 42), 117.0, 117.5, 114.0, 115.2), (T(12, 43), 115.85, 117.0, 114.5, 116.4)],
         C600: [(T(12, 42), 93.0, 93.4, 91.0, 91.6), (T(12, 43), 92.00, 93.1, 91.2, 92.7)]}


def held_case(book="LIVE", pick=C600, prices=((C550, 115.9), (C600, 92.1)), took=C550, fallback=False, sid="IC_V4", at=T(12, 43, 45)):
    root = Path(tempfile.mkdtemp(prefix="picksh_"))
    PR.root = lambda: root
    PR.note(sid, book, "ADJ", "L1A", "BUY", "CE", 120, pick, list(prices), fallback=fallback, now=at)
    PR.root = _real
    px = {C550: 115.85, C600: 92.00}[took]
    rows = PC.match([leg(took, "BUY", px, T(12, 43), 90.0, T(14, 0))], [leg(pick, "BUY", dict(prices)[pick], at + 1, 95.0, T(14, 0), book=book)])
    return PC.tag_cap_ties(rows, sid, book, D, CHELD, root)


hr = held_case()
h = hr[0]["cap_tie"]
check("TC-CAPTIE-0017", "LIVE: the app saw the backtest's strike under its cap and took the next one: not free on the account, said in one plain sentence",
      hr[0]["status"] == "DIFF_STRIKE" and h["tie"] == "blocked" and h["sym"] == C550 and (h["bt_px"], h["app_px"], h["cap"]) == (115.85, 115.9, 120.0)
      and h["text"] == f"the app would have taken {C550} too (₹115.90, cap ₹120), but it was not free on the account (another trade or an old stop order in it): it took the next strike", h)
hs = PC.summarise(hr)
check("TC-CAPTIE-0017", "the summary counts it apart from the ties, the verdict is as before, the line says it in 30 characters",
      (hs["cap_blocked"], hs["cap_ties"], hs["diff_strike"]) == (1, 0, 1) and hs["verdict"] == "same trades, different strikes"
      and PC.line_for(dict(res, summary=hs)) == "Icefield ⚠ 1 strike not free"
      and PC.line_for(dict(res, summary=dict(hs, diff_strike=2, cap_blocked=2))) == "Icefield ⚠ 2 strikes not free"
      and PC.line_for(dict(res, summary=dict(hs, diff_strike=2, cap_blocked=1, cap_ties=1))) == "Icefield ⚠ 2 different strike · 1 tie", hs)
x = held_case(book="PAPER")[0]["cap_tie"]
check("TC-CAPTIE-0018", "a paper book has no guard: the same prices are not explained, as before", x["tie"] == "no" and "do not explain" in x["text"], x)
x = held_case(fallback=True)[0]["cap_tie"]
check("TC-CAPTIE-0018", "a wing taken for want of any under the cap is no case of it", x["tie"] != "blocked", x)
x = held_case(prices=((C550, 120.4), (C600, 92.1)))[0]["cap_tie"]
check("TC-CAPTIE-0018", "the strike stood over the cap when the app looked (120.40): a tie", x["tie"] == "yes", x)
x = held_case(pick=C550, prices=((C550, 115.9), (C600, 115.9)), took=C600)[0]["cap_tie"]
check("TC-CAPTIE-0018", "two strikes at the same price: nothing was left out", x["tie"] != "blocked", x)
x = held_case(prices=((C550, 120.0), (C600, 92.1)))[0]["cap_tie"]
check("TC-CAPTIE-0018", "the strike stood exactly at the cap (120.00), which still counts as under it: not free", x["tie"] == "blocked", x)
x = held_case(prices=((C500, 118.0), (C550, 121.0), (C600, 92.1)))[0]["cap_tie"]
check("TC-CAPTIE-0018", "the strike that was not free is a third one, the backtest's stood over the cap: a tie", x["tie"] == "yes" and x["sym"] == C550, x)
x = held_case(at=T(12, 50, 45))[0]["cap_tie"]
check("TC-CAPTIE-0018", "picked seven minutes apart: a timing difference, whatever was free", x["tie"] == "no" and "min apart" in x["text"], x)
check("TC-CAPTIE-0018", "a result stored before this change reads as it did",
      PC.line_for(dict(res, summary={k: v for k, v in hs.items() if k != "cap_blocked"})) == "Icefield ⚠ 1 different strike")
vt = PC.tag_cap_ties(PC.match([b], [a]), "VET_V1", "PAPER", D, CIDX, none)[0]
check("TC-CAPTIE-0019", "Velvet's short is chosen by its distance from the index, not by a cap: never called a tie", vt["status"] == "DIFF_STRIKE" and "cap_tie" not in vt, vt)
vb = PC.tag_cap_ties(PC.match([dict(b, side="BUY")], [dict(a, side="BUY")]), "VET_V1", "PAPER", D, CIDX, none)[0]
check("TC-CAPTIE-0019", "its wing has a cap: still labelled", (vb.get("cap_tie") or {}).get("tie") == "likely", vb)

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILED:", *FAILS, sep="\n  ")
    sys.exit(1)
