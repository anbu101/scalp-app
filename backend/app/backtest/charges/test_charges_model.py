#!/usr/bin/env python3
# backend/app/backtest/charges/test_charges_model.py — ── SNX_V1_20261228 ── TC-SPH-0060…0061 (TD-390)
#
# The charges of an option trade in the backtest, against figures worked out by hand from the rates: NSE (NIFTY and
# BankNifty) as they were before Sphinx, BSE (Sensex) for whoever asks for it.
#
#   python3 backend/app/backtest/charges/test_charges_model.py
import os
import sys
import tempfile
from pathlib import Path

os.environ["HOME"] = os.environ["USERPROFILE"] = tempfile.mkdtemp(prefix="charges_test_")
sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "backend"))

from app.backtest.charges.charges_model import (calculate_option_charges, charges_for_long_trade,   # noqa: E402
                                                charges_for_short_trade)

FAILS = []


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {note}" if note and not ok else ""))
    if not ok:
        FAILS.append(tc)


T = dict(entry_price=512.35, exit_price=640.1, qty=200)             # 1,02,470 bought, 1,28,020 sold: turnover 2,30,490
long_, short, bse = charges_for_long_trade(**T), charges_for_short_trade(**T), charges_for_long_trade(**T, exchange="BSE")
row = lambda c: (c.brokerage, c.stt, c.exchange_charges, c.sebi_charges, c.stamp_duty, c.gst, c.total_charges)      # noqa: E731
check("TC-SPH-0060", "NSE, as before: brokerage 40, STT 0.15 % of the sale, exchange 0.03553 %, SEBI, stamp on the purchase, GST; who names no exchange gets NSE",
      row(long_) == (40.0, 192.03, 81.89, 0.23, 3.07, 21.98, 339.21) and row(short) == (40.0, 153.71, 81.89, 0.23, 3.07, 21.98, 300.88)
      and long_ == charges_for_long_trade(**T, exchange="NSE") == calculate_option_charges(**T, direction="LONG") and long_.net_pnl == 25210.79, (row(long_), row(short)))
try:
    charges_for_long_trade(**T, exchange="MCX")
    unknown = False
except KeyError:
    unknown = True
check("TC-SPH-0061", "BSE for a bought Sensex option: exchange 0.0325 % and its GST, all else the same; an exchange nobody knows is an error, never NSE's rate",
      row(bse) == (40.0, 192.03, 74.91, 0.23, 3.07, 20.73, 330.97) and bse.net_pnl == 25219.03 and unknown, row(bse))

os.rmdir(os.environ["HOME"]) if not os.listdir(os.environ["HOME"]) else None
print(f"\n{'ALL PASS' if not FAILS else 'FAILED: ' + ', '.join(FAILS)}")
sys.exit(1 if FAILS else 0)
