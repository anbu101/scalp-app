# backend/app/api/test_trade_history_charges.py
# ── ANALYTICS_GROSS_PNL_20261209 ── (DEF-145) TC-API-0334…0338
# /trades/history gave VET/TMA legs their AFTER-charges net_pnl as pnl_value
# while IC/TSG legs carried the BEFORE-charges P&L, so the Analytics total
# matched neither Kite's Realized P&L nor a true net. Now pnl_value is gross
# for every row; charges and net travel beside it (booked, else modelled).
#   cd backend && PYTHONPATH=$PWD python3 app/api/test_trade_history_charges.py
import sqlite3
import sys
import tempfile
from pathlib import Path

import app.api.trade_history_routes as H

FAILS = []


def check(name, cond, detail=""):
    print(f"  {'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


db = Path(tempfile.mkdtemp(prefix="hist_charges_")) / "app.db"
H.DB_PATH = db
T0 = 1_796_000_000
with sqlite3.connect(db) as c:
    c.executescript("""
    CREATE TABLE trades (trade_id TEXT, strategy_id TEXT, slot TEXT, symbol TEXT, trade_direction TEXT,
      qty INTEGER, entry_price REAL, exit_price REAL, exit_reason TEXT, entry_time INTEGER,
      exit_time INTEGER, state TEXT);
    CREATE TABLE vet_trades (id INTEGER PRIMARY KEY, mode TEXT, status TEXT, group_id TEXT, direction TEXT,
      tradingsymbol TEXT, instrument_type TEXT, token INTEGER, qty INTEGER, entry_ts INTEGER, entry_price REAL,
      sl REAL, tp REAL, exit_ts INTEGER, exit_price REAL, exit_reason TEXT, pnl REAL, charges REAL, net_pnl REAL,
      sell_gtt_id TEXT);
    CREATE TABLE tma2_trades AS SELECT * FROM vet_trades WHERE 0;
    """)
    # Rows of the real 11 Nov export: VET short + long wing, TMA2 sell, IC short (trades table), one open VET leg.
    c.execute("INSERT INTO vet_trades VALUES (1,'LIVE','CLOSED','g1','SHORT','NIFTY26N1725400PE','PE',1,130,?,223.15,"
              "NULL,NULL,?,254.15,'SIGNAL_EXIT',-4030,117.67,-4147.67,NULL)", (T0, T0 + 3600))
    c.execute("INSERT INTO vet_trades VALUES (2,'LIVE','CLOSED','g1','LONG','NIFTY26N1723400PE','PE',2,130,?,5.05,"
              "NULL,NULL,?,3.45,'SIGNAL_EXIT',-208,48.36,-256.36,NULL)", (T0, T0 + 3600))
    c.execute("INSERT INTO vet_trades VALUES (3,'LIVE','OPEN','g2','SHORT','NIFTY26N1725250CE','CE',3,130,?,270.95,"
              "NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL)", (T0 + 10,))
    c.execute("INSERT INTO vet_trades VALUES (4,'PAPER','CLOSED','g3','SHORT','X','CE',4,65,?,100,"
              "NULL,NULL,?,90,'X',650,40,610,NULL)", (T0, T0 + 60))
    c.execute("INSERT INTO tma2_trades VALUES (1,'LIVE','CLOSED','t1','SELL','NIFTY26N1725050CE','CE',5,130,?,191.325,"
              "NULL,NULL,?,190.75,'BROKER_EXIT',74.75,106.15,-31.4,NULL)", (T0 + 20, T0 + 900))
    c.execute("INSERT INTO trades VALUES ('ic1','IC_V2','L1','NIFTY26N1725750CE','SHORT',195,93.5,58.9,'NEXT_OPEN',?,?,'CLOSED')",
              (T0 + 5, T0 + 86000))

rows = H.get_trade_history(from_ts=None, to_ts=None, strategy_id=None)
by = {(r["strategy_id"], r["symbol"]): r for r in rows}
vs, vl = by[("VET_V1", "NIFTY26N1725400PE")], by[("VET_V1", "NIFTY26N1723400PE")]
tm, ic = by[("TMA_V2", "NIFTY26N1725050CE")], by[("IC_V2", "NIFTY26N1725750CE")]
vo = by[("VET_V1", "NIFTY26N1725250CE")]

# TC-API-0334: a VET leg's pnl_value is gross (Kite's Realized P&L), booked charges + net beside it
check("TC-API-0334 VET short pnl_value is gross", vs["pnl_value"] == -4030.0, vs["pnl_value"])
check("TC-API-0334 VET long wing pnl_value is gross", vl["pnl_value"] == -208.0, vl["pnl_value"])
check("TC-API-0334 VET booked charges carried, not modelled",
      vs["total_charges"] == 117.67 and vs["net_pnl"] == -4147.67 and vs["charges_est"] is False, vs)

# TC-API-0335: a TMA2 SELL leg is gross with the short sign
check("TC-API-0335 TMA2 SELL leg gross, short sign", tm["pnl_value"] == 74.75 and tm["trade_direction"] == "SHORT", tm)
check("TC-API-0335 TMA2 net = gross - booked charges", tm["net_pnl"] == round(74.75 - 106.15, 2), tm["net_pnl"])

# TC-API-0336: a row with no booked charges gets the Zerodha model, marked as an estimate
check("TC-API-0336 IC row gross unchanged", ic["pnl_value"] == 6747.0, ic["pnl_value"])
check("TC-API-0336 IC row modelled charges > 0, flagged estimate",
      (ic.get("total_charges") or 0) > 0 and ic.get("charges_est") is True, ic)
check("TC-API-0336 IC row net = gross - charges",
      ic.get("net_pnl") == round(ic["pnl_value"] - ic["total_charges"], 2), ic)

# TC-API-0337: open legs and paper rows carry no charges / do not appear
check("TC-API-0337 open leg has no charges or net", vo.get("total_charges") is None and vo.get("net_pnl") is None, vo)
check("TC-API-0337 PAPER rows stay off live history", ("VET_V1", "X") not in by)

# TC-API-0338: the period total of pnl_value equals Σ (exit-entry)×qty with the direction sign,
# i.e. Kite's Realized P&L, whatever the strategy
gross = sum(((r["exit_price"] - r["entry_price"]) * r["qty"]) * (-1 if r["trade_direction"] == "SHORT" else 1)
            for r in rows if r["state"] == "CLOSED")
total = sum(r["pnl_value"] for r in rows if r["state"] == "CLOSED")
check("TC-API-0338 total P&L = gross from fills (Kite Realized P&L)", abs(total - gross) < 0.01, (total, gross))

print(f"\n{'FAIL' if FAILS else 'OK'}: {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
