# backend/app/engine/tsg/test_tsg_pick_record.py — ── PICK_RECORD_20261218 ── (TD-297) TC-PICK-0021…0024
# Tigris / Tigris 2 leave a line for every strike pick (the 09:16 basket and each mid-day order),
# driven through the real manager over the Kite-shaped fake broker (test_tsg_v2_live.py's harness).
# The record is log only: when it fails, the day opens and the orders land exactly as before.
# Run standalone:  python3 test_tsg_pick_record.py
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3]))          # .../backend
sys.path.insert(0, str(HERE.parent))              # the harness beside this file
os.environ.setdefault("SCALP_TEST_MODE", "1")

import test_tsg_v2_live as H                      # noqa: E402
from app.engine import pick_record as PR          # noqa: E402

FAILS = []


def check(tc, name, cond, detail=""):
    print(f"[{'ok  ' if cond else 'MISS'}] {tc} {name}" + (f" — {str(detail)[:400]}" if detail and not cond else ""))
    if not cond:
        FAILS.append(f"{tc} {name}")


def _in_real_home(p) -> bool:
    try:
        import pwd
        real = os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)
    except Exception:
        return False
    return os.path.realpath(str(p)).startswith(os.path.join(real, ".scalp-app"))


def fresh():
    d = PR.root()
    if d.is_dir():
        for f in d.glob("*.jsonl"):
            f.unlink()


def recs():
    out = []
    d = PR.root()
    for f in sorted(d.glob("*.jsonl")) if d.is_dir() else []:
        out += PR.load(f.stem)
    return out


def t_basket_live():
    fresh()
    m, kite, _ = H.entered(mode="LIVE")
    r = [x for x in recs() if x["kind"] == "ENTRY"]
    by = {x["leg"]: x for x in r}
    check("TC-PICK-0021", "LIVE basket: one line per leg, Tigris 2, book LIVE",
          sorted(by) == ["L1", "L2", "L3", "L4"] and {x["sid"] for x in r} == {"TSG_V2"} and {x["book"] for x in r} == {"LIVE"}, r)
    L = m._core.legs
    check("TC-PICK-0021", "each line names the contract the basket really took",
          all(by[i]["pick"] == L[i].symbol for i in ("L1", "L2", "L3", "L4")), {i: (by[i]["pick"], L[i].symbol) for i in by})
    check("TC-PICK-0021", "with the cap of the leg and the chain price the pick was made on",
          by["L1"]["cap"] == float(next(l for l in H.LEGS if l["id"] == "L1")["premium_max"])
          and by["L1"]["px"] == H.PX[H.CE2] and [H.CE2, H.PX[H.CE2]] in by["L1"]["near"], by["L1"])
    check("TC-PICK-0021", "the record is under the app folder of this test run, never the real one",
          str(PR.root()).startswith(os.environ["HOME"]) and not _in_real_home(PR.root()) and "exports" in PR.root().parts, PR.root())
    m.square_off_all("EOD")


def t_midday_orders():
    fresh()
    m, kite, _ = H.entered(mode="LIVE", mtm_bank_per_lot=1000)
    kite.set_px(H.CE2, 74.0); kite.set_px(H.PE2, 72.0)
    H.minute(m, 10, 0)                              # the bank closes both shorts
    H.minute(m, 10, 1)                              # both are re-sold
    b = [x for x in recs() if x["kind"] == "BANK"]
    check("TC-PICK-0022", "bank re-entry: one line per short re-sold, with the contract it landed on",
          sorted(x["pick"] for x in b) == sorted([H.CE2, H.PE2]) and {x["action"] for x in b} == {"SELL"}
          and {x["book"] for x in b} == {"LIVE"}, b)
    check("TC-PICK-0022", "the line carries the landing's own cap and the fresh quote", all(x["cap"] > 0 and x["px"] in (74.0, 72.0) for x in b), b)
    m.square_off_all("EOD")
    fresh()
    m, kite, _ = H.entered(mode="LIVE", mtm_sl_per_lot=1000)
    kite.set_px(H.CE2, 104.0)                       # the basket SL
    H.minute(m, 11, 0)
    H.minute(m, 11, 1)                              # the CE adjustment buy lands
    a = [x for x in recs() if x["kind"] not in ("ENTRY", "BANK")]
    check("TC-PICK-0022", "adjustment buy after the basket SL: a BUY CE line with its pick",
          len(a) == 1 and a[0]["action"] == "BUY" and a[0]["type"] == "CE" and a[0]["pick"] and a[0]["pick"].endswith("CE"), a)
    m.square_off_all("EOD")


def t_paper_book():
    fresh()
    m, kite, _ = H.entered(mode="PAPER")
    r = recs()
    check("TC-PICK-0023", "PAPER basket: four lines, book PAPER", len(r) == 4 and {x["book"] for x in r} == {"PAPER"}, r)
    m.square_off_all("EOD")


def t_recorder_failure_changes_nothing():
    fresh()
    real = (PR.note, PR.note_tsg)
    try:
        PR.note = lambda *a, **k: 1 / 0
        PR.note_tsg = lambda *a, **k: 1 / 0
        m, kite, _ = H.entered(mode="LIVE", mtm_bank_per_lot=1000)
        kite.set_px(H.CE2, 74.0); kite.set_px(H.PE2, 72.0)
        H.minute(m, 10, 0)
        H.minute(m, 10, 1)
        L = m._core.legs
        check("TC-PICK-0024", "a recorder that raises: the basket still opens with its four legs",
              m._core.state == H.D_OPEN and all(i in L for i in ("L1", "L2", "L3", "L4")))
        check("TC-PICK-0024", "…and both shorts are still re-sold after the bank",
              L.get("L1#1") is not None and L["L1#1"].state == H.L_OPEN and L.get("L2#1") is not None
              and L["L2#1"].state == H.L_OPEN, {k: v.state for k, v in L.items()})
        check("TC-PICK-0024", "nothing was written", recs() == [])
        m.square_off_all("EOD")
    finally:
        PR.note, PR.note_tsg = real


if __name__ == "__main__":
    for t in (t_basket_live, t_midday_orders, t_paper_book, t_recorder_failure_changes_nothing):
        t()
    print(f"\n{'ALL OK' if not FAILS else 'FAILED: ' + '; '.join(FAILS)}")
    sys.exit(1 if FAILS else 0)
