# backend/app/engine/test_pick_record.py — ── PICK_RECORD_20261218 ── (TD-297) TC-PICK-0001…0008
# The record of what a strike pick saw: one line per pick under exports/picks, log only, never raises.
# Run: cd backend && PYTHONPATH=$PWD python3 app/engine/test_pick_record.py
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from app.engine import pick_record as PR                       # noqa: E402
from app.engine.ic.ic_selection import select_ic_strikes       # noqa: E402
from app.engine.tsg.tsg_live_core import TsgDayCore            # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
OK, FAILS = [0], []


def check(tc, name, cond, detail=""):
    if cond:
        OK[0] += 1
        print(f"  PASS  {tc} {name}")
    else:
        FAILS.append(f"{tc} {name}")
        print(f"  FAIL  {tc} {name}  [{str(detail)[:400]}]")


def T(h, mi, s=0, day=(2026, 12, 17)):
    return datetime(*day, h, mi, s, tzinfo=IST).timestamp()


def lines(day="2026-12-17"):
    return PR.load(day)


PE = [("NIFTY26D2225300PE", 70.0), ("NIFTY26D2225350PE", 83.75), ("NIFTY26D2225400PE", 99.2),
      ("NIFTY26D2225450PE", 118.0), ("NIFTY26D2225500PE", 141.0), ("NIFTY26D2225550PE", 168.0),
      ("NIFTY26D2225600PE", 199.0), ("NIFTY26D2225650PE", 233.0), ("NIFTY26D2225250PE", 58.0),
      ("NIFTY26D2225200PE", 48.0), ("NIFTY26D2225150PE", 40.0)]

# ── TC-PICK-0001 ── one pick, one line, under exports/picks of the app folder
PR.note("IC_V4", "PAPER", "ENTRY", "L2", "SELL", "PE", 100, "NIFTY26D2225400PE", PE, now=T(9, 18, 2))
f = PR.root() / "2026-12-17.jsonl"
check("TC-PICK-0001", "the line is written to exports/picks/<day>.jsonl inside the app folder",
      f.is_file() and str(f).startswith(os.environ["HOME"]) and f.parent.name == "picks" and f.parent.parent.name == "exports", f)
r = lines()[0]
check("TC-PICK-0001", "it says when, who, which leg, the cap, the pick and its price",
      (r["at"], r["sid"], r["book"], r["kind"], r["leg"], r["action"], r["type"], r["cap"], r["pick"], r["px"])
      == ("09:18:02", "IC_V4", "PAPER", "ENTRY", "L2", "SELL", "PE", 100.0, "NIFTY26D2225400PE", 99.2), r)

# ── TC-PICK-0002 ── the strikes either side of the cap, dearest first, four a side
near = r["near"]
check("TC-PICK-0002", "four strikes above the cap (the cheapest four) and four at or under it (the dearest four)",
      [x[0][-7:] for x in near] == ["25600PE", "25550PE", "25500PE", "25450PE", "25400PE", "25350PE", "25300PE", "25250PE"], near)
check("TC-PICK-0002", "with the prices seen, and the count of priced strikes", near[4] == ["NIFTY26D2225400PE", 99.2] and r["n"] == 11, r)
six = [("A", 100.0), ("B", 100.05), ("C", 101.0), ("D", 102.0), ("E", 103.0), ("F", 104.0), ("U1", 90.0), ("U2", 80.0), ("U3", 70.0), ("U4", 60.0)]
check("TC-PICK-0002", "a price exactly at the cap is under it (the rule is at or under): it is kept on the under side, the 5th over it is dropped",
      PR.around(six, 100) == [["E", 103.0], ["D", 102.0], ["C", 101.0], ["B", 100.05], ["A", 100.0], ["U1", 90.0], ["U2", 80.0], ["U3", 70.0]], PR.around(six, 100))

# ── TC-PICK-0003 ── both candidate shapes, bad rows left out
check("TC-PICK-0003", "(strike, symbol, price) rows and (symbol, price) rows both read",
      PR.pairs([(25400, "X", 9.5), ("Y", 3.0)]) == [("X", 9.5), ("Y", 3.0)])
check("TC-PICK-0003", "zero, missing or unreadable prices are left out, never raise",
      PR.pairs([("A", 0), ("B", None), ("C", "x"), None, (), ("D", 1.5)]) == [("D", 1.5)])

# ── TC-PICK-0004 ── nothing qualified is still a line
PR.note("TSG_V2", "LIVE", "BANK", "L1", "SELL", "CE", 5, None, [("C1", 9.0), ("C2", 7.0)], now=T(10, 1, 2))
r4 = lines()[-1]
check("TC-PICK-0004", "no pick: the line says so and keeps what was on offer",
      r4["pick"] is None and r4["px"] is None and r4["near"] == [["C1", 9.0], ["C2", 7.0]] and r4["book"] == "LIVE", r4)
check("TC-PICK-0004", "any book that is not LIVE is PAPER", PR._book("live") == "LIVE" and PR._book("Paper") == "PAPER" and PR._book(None) == "PAPER")

# ── TC-PICK-0005 ── never raises, whatever it is handed
n0 = len(lines())
PR.note("IC_V4", "PAPER", "ENTRY", "L1", "SELL", "CE", "not a number", "X", PE, now=T(9, 18, 3))
PR.note("IC_V4", "PAPER", "ENTRY", "L1", "SELL", "CE", 100, "X", object(), now=T(9, 18, 3))
PR.note_ic("IC_V4", "PAPER", "ENTRY", [{"id": "L1"}], None, None, None)
PR.note_tsg("TSG_V2", "PAPER", "ENTRY", [{"id": "L1"}], None, None)


class _Boom:
    @property
    def picks(self):
        raise RuntimeError("selection cannot be read")


_note = PR.note
PR.note = lambda *a, **k: 1 / 0                   # the writer itself failing, under the two helpers
PR.note_ic("IC_V4", "PAPER", "ENTRY", [{"id": "L1", "lots": 1, "action": "SELL", "opt_type": "CE", "premium_max": 100}], [], [], None)
PR.note_tsg("TSG_V2", "PAPER", "ENTRY", [{"id": "L1", "action": "SELL", "opt_type": "CE", "premium_max": 100}], {"CE": []}, None)
PR.note = _note
PR.note_ic("IC_V4", "PAPER", "ENTRY", [{"id": "L1", "lots": 1}], [], [], _Boom())           # an unreadable selection
PR.note_ic("IC_V4", "PAPER", "ENTRY", [{"id": "L1", "lots": 1}, {"lots": "x"}], [], [], None)   # legs missing keys
PR.note_tsg("TSG_V2", "PAPER", "ENTRY", [{"id": "L1"}, None], {"CE": []}, [object()])
_real_root = PR.root
PR.root = lambda: Path("/dev/null/not-a-folder")
PR.note("IC_V4", "PAPER", "ENTRY", "L1", "SELL", "CE", 100, "X", PE, now=T(9, 18, 4))
PR.root = _real_root
check("TC-PICK-0005", "a bad cap, bad candidates, half-made legs and a folder that cannot be written raise nothing",
      len(lines()) == n0, (n0, len(lines())))

# ── TC-PICK-0006 ── a real Icefield selection: one line per enabled leg
LEGS = [{"id": "L1", "action": "SELL", "opt_type": "CE", "lots": 2, "premium_max": 100},
        {"id": "L2", "action": "SELL", "opt_type": "PE", "lots": 2, "premium_max": 100},
        {"id": "L3", "action": "BUY", "opt_type": "CE", "lots": 2, "premium_max": 4},
        {"id": "L4", "action": "BUY", "opt_type": "PE", "lots": 0, "premium_max": 4}]
ce = [(26300, "C26300", 104.0), (26350, "C26350", 88.0), (26900, "C26900", 3.9), (26950, "C26950", 3.1)]
pe = [(25400, "P25400", 99.2), (25350, "P25350", 83.75), (24800, "P24800", 3.6)]
sel = select_ic_strikes(LEGS, ce, pe, {}, date(2026, 12, 22))
PR.note_ic("IC_V4", "LIVE", "ENTRY", LEGS, ce, pe, sel, now=T(9, 18, 2, day=(2026, 12, 18)))
got = {x["leg"]: x for x in lines("2026-12-18")}
check("TC-PICK-0006", "three enabled legs, three lines; the leg with 0 lots has none", sorted(got) == ["L1", "L2", "L3"], sorted(got))
check("TC-PICK-0006", "each carries the engine's own pick and price",
      (got["L1"]["pick"], got["L1"]["px"], got["L2"]["pick"], got["L3"]["pick"]) == ("C26350", 88.0, "P25400", "C26900"), got)
check("TC-PICK-0006", "and the strike the cap turned away, with its price", ["C26300", 104.0] in got["L1"]["near"], got["L1"]["near"])

# ── TC-PICK-0007 ── a real Tigris basket plan
core = TsgDayCore(mtm_sl=3000, mtm_sl_hard_mult=0, mtm_target=0, iv_sl_pct=0, iv_sl_delta_pts=0, entry_date="2026-12-18")
TL = [{"id": "L1", "action": "SELL", "opt_type": "CE", "premium_max": 120},
      {"id": "L2", "action": "SELL", "opt_type": "PE", "premium_max": 120},
      {"id": "L3", "action": "BUY", "opt_type": "CE", "premium_max": 5},
      {"id": "L4", "action": "BUY", "opt_type": "PE", "premium_max": 5}]
lad = {"CE": [("TC1", 135.85), ("TC2", 118.0), ("TC9", 4.4)], "PE": [("TP1", 121.45), ("TP2", 86.25), ("TP9", 3.2)]}
planned = core.plan_entry(lad, TL, 65, 1, {s: {"strike": 1} for k in lad for s, _ in lad[k]})
PR.note_tsg("TSG_V1", "PAPER", "ENTRY", TL, lad, planned, now=T(9, 16, 4, day=(2026, 12, 19)))
gt = {x["leg"]: x for x in lines("2026-12-19")}
check("TC-PICK-0007", "four legs, four lines, each with the planned contract",
      planned is not None and {k: v["pick"] for k, v in gt.items()} == {l.leg_id: l.symbol for l in planned} and len(gt) == 4, gt)
check("TC-PICK-0007", "the short that sat over the cap is on the line (TP1 121.45 against a cap of 120)",
      gt["L2"]["pick"] == "TP2" and ["TP1", 121.45] in gt["L2"]["near"] and gt["L2"]["px"] == 86.25, gt["L2"])
PR.note_tsg("TSG_V1", "PAPER", "ENTRY", TL, lad, None, now=T(9, 16, 5, day=(2026, 12, 19)))
check("TC-PICK-0007", "a skipped day (no plan) still keeps the caps and the chain", len(lines("2026-12-19")) == 8
      and lines("2026-12-19")[-1]["pick"] is None)

# ── TC-PICK-0008 ── reading back: the right pick is found, damage is survived, old files go
check("TC-PICK-0008", "find: the side, when asked for, must be the record's side",
      PR.find(lines(), "IC_V4", "PAPER", "NIFTY26D2225400PE", T(9, 18, 5), action="SELL") is not None
      and PR.find(lines(), "IC_V4", "PAPER", "NIFTY26D2225400PE", T(9, 18, 5), action="BUY") is None)
check("TC-PICK-0008", "find: this strategy, this book, this contract, nearest in time",
      PR.find(lines(), "IC_V4", "PAPER", "NIFTY26D2225400PE", T(9, 18, 5))["at"] == "09:18:02"
      and PR.find(lines(), "IC_V4", "LIVE", "NIFTY26D2225400PE", T(9, 18, 5)) is None
      and PR.find(lines(), "IC_V2", "PAPER", "NIFTY26D2225400PE", T(9, 18, 5)) is None
      and PR.find(lines(), "IC_V4", "PAPER", "NIFTY26D2225400PE", T(11, 0)) is None)
with open(f, "a", encoding="utf-8") as fh:
    fh.write("{not json\n[1,2]\n")
check("TC-PICK-0008", "a damaged line and a non-record line are left out; a missing day is empty",
      len(lines()) == n0 and PR.load("2020-01-01") == [] and PR.load(None) == [])
check("TC-PICK-0008", "another machine's copy is read from the folder given (the VPS mirror)",
      len(PR.load(date(2026, 12, 17), PR.root())) == n0 and PR.load("2026-12-17", "/no/such/folder") == [])
old = PR.root() / "2025-01-02.jsonl"
old.write_text("{}\n", encoding="utf-8")
keep = PR.root() / "notes.txt"
keep.write_text("mine", encoding="utf-8")
PR._swept["day"] = None
PR.note("IC_V4", "PAPER", "ENTRY", "L1", "SELL", "CE", 100, None, [], now=T(9, 18, 9))
check("TC-PICK-0008", "day files older than the keep window are removed, today's and other files stay",
      not old.exists() and f.is_file() and keep.is_file(), list(PR.root().iterdir()))
import threading                                   # noqa: E402
PR._swept["day"] = None
ths = [threading.Thread(target=lambda i=i: [PR.note("IC_V4", "PAPER", "ENTRY", f"T{i}", "SELL", "CE", 100, "X", PE, now=T(9, 30, day=(2026, 12, 20)))
                                             for _ in range(50)]) for i in range(8)]
[t.start() for t in ths]
[t.join() for t in ths]
raw = (PR.root() / "2026-12-20.jsonl").read_text(encoding="utf-8").splitlines()
check("TC-PICK-0008", "eight threads writing at once: every line whole", len(raw) == 400 and len(PR.load("2026-12-20")) == 400, len(raw))
check("TC-PICK-0008", "a line is small (a few hundred bytes)", len(json.dumps(r)) < 600, len(json.dumps(r)))

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
if FAILS:
    print("FAILED:", *FAILS, sep="\n  ")
    sys.exit(1)
