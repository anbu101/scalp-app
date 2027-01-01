# backend/app/monitor/test_monitor_bell.py — ── BELL_TO_PORTAL_20261201 ── (DEF-125) TC-MON-0035…0042, 0057
# 1 Dec 2026: IC_V2 L1's stop GTT failed (record_alert "IC_GTT_FAIL", severity error) and
# the Fleet Monitor never heard of it: only notify_critical / order-rejected / system alerts
# were shipped. Every LIVE error / critical in-app alert now ships as a CRITICAL, once.
#   cd backend && python3 app/monitor/test_monitor_bell.py
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))          # .../backend
os.environ.setdefault("SCALP_TEST_MODE", "1")
os.environ["HOME"] = tempfile.mkdtemp(prefix="mon_bell_home_")
TMP = Path(tempfile.mkdtemp(prefix="mon_bell_"))
os.environ["SCALP_MONITOR_OUTBOX"] = str(TMP / "outbox.db")

from app.monitor import outbox, tap          # noqa: E402
from app.event_bus import inapp_events as IE  # noqa: E402
import app.api.telegram_api as TG             # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  PASS  " if cond else "  FAIL  ") + name + ("" if cond else f"  [{str(detail)[:300]}]"))
    if not cond:
        FAILS.append(name)


CLOCK = [1_796_100_000.0]
tap._clock = lambda: CLOCK[0]
MODES = {"IC_V2": "LIVE", "TMA_V2": "LIVE", "PAPER_ONE": "PAPER"}
REAL_CONFIGURED = tap._configured_paper
tap._configured_paper = lambda sid: MODES.get(sid) == "PAPER"
IE._alert_entitled = lambda sid, sev: True          # licence gate: not under test here


def fresh(name):
    os.environ["SCALP_MONITOR_OUTBOX"] = str(TMP / f"{name}.db")
    outbox._reset_for_tests()
    tap._reset_bell_for_tests()
    CLOCK[0] += 10_000


def rows():
    return outbox.pending(1000)


# Telegram fan-out stubbed: notify_critical's own work (mode, tap, bell mirror) still runs
for _n in ("_send_to_channels", "send_message", "_fan_out", "_broadcast"):
    if hasattr(TG, _n):
        setattr(TG, _n, lambda *a, **k: None)

print("── TC-MON-0035 the 1 Dec case: IC_V2 stop GTT failed (bell only) → portal CRITICAL")
fresh("b1")
IE.record_alert("IC_GTT_FAIL", "NIFTY26D0125950CE SL GTT failed — tick-monitor only, retrying every 60s",
                severity="error", strategy_id="IC_V2", symbol="NIFTY26D0125950CE", mode="live")
r = rows()
check("one CRITICAL row shipped", [x["kind"] for x in r] == ["CRITICAL"], r)
d = r[0]["data"] if r else {}
check("it carries code, strategy, symbol and the message",
      d.get("title") == "IC_GTT_FAIL" and d.get("strategy_id") == "IC_V2" and d.get("symbol") == "NIFTY26D0125950CE"
      and "SL GTT failed" in (d.get("message") or "") and d.get("mode") == "live", d)

print("── TC-MON-0036 L1 and L2 both fail in the same second → two rows (different symbols)")
fresh("b2")
for s in ("NIFTY26D0125950CE", "NIFTY26D0126000PE"):
    IE.record_alert("IC_GTT_FAIL", f"{s} SL GTT failed", severity="error", strategy_id="IC_V2", symbol=s, mode="live")
check("two rows", len(rows()) == 2, rows())

print("── TC-MON-0037 warnings / info stay on the bell; PAPER (mode or strategy setting) stays home")
fresh("b3")
IE.record_alert("IC_LATE_SKIP", "late", severity="warning", strategy_id="IC_V2", mode="live")
IE.record_alert("IC_MTC", "moved", severity="info", strategy_id="IC_V2", mode="live")
IE.record_alert("IC_GTT_FAIL", "paper fail", severity="error", strategy_id="IC_V2", mode="paper")
IE.record_alert("X_FAIL", "paper strategy", severity="error", strategy_id="PAPER_ONE", mode="live")
check("nothing shipped", rows() == [], rows())

print("── TC-MON-0038 an alert raised on a loop ships once per 10 minutes")
fresh("b4")
for i in range(5):
    IE.record_alert("IC_EXIT_STUCK", "stuck", severity="error", strategy_id="IC_V2", symbol="S", mode="live")
    CLOCK[0] += 60
check("5 in 5 minutes → 1 row", len(rows()) == 1, rows())
CLOCK[0] += 600
IE.record_alert("IC_EXIT_STUCK", "stuck", severity="error", strategy_id="IC_V2", symbol="S", mode="live")
check("again after 10 minutes → a 2nd row", len(rows()) == 2, rows())

print("── TC-MON-0039 a site that records the bell THEN calls notify_critical → one row (notify_critical's)")
fresh("b5")
IE.record_alert("TMA_EXIT_STUCK", "bell text", severity="error", strategy_id="TMA_V2", mode="live")
CLOCK[0] += 0.5
TG.notify_critical({"severity": "error", "message": "critical text", "strategy_id": "TMA_V2", "mode": "LIVE"})
r = rows()
check("one row, the critical's message", len(r) == 1 and r[0]["data"].get("message") == "critical text", r)

print("── TC-MON-0040 notify_critical THEN the bell → still one row")
fresh("b6")
TG.notify_critical({"severity": "error", "message": "critical first", "strategy_id": "TMA_V2", "mode": "LIVE"})
CLOCK[0] += 0.5
IE.record_alert("TMA_EXIT_STUCK", "bell after", severity="error", strategy_id="TMA_V2", mode="live")
r = rows()
check("one row, the critical's message", len(r) == 1 and r[0]["data"].get("message") == "critical first", r)

print("── TC-MON-0041 a bell row already shipped is never taken back (no lost event)")
fresh("b7")
seq = tap.bell("IC_KILL", "kill", "error", "IC_V2", "", "live")
outbox.mark_sent(seq)
CLOCK[0] += 0.5
TG.notify_critical({"severity": "error", "message": "kill critical", "strategy_id": "IC_V2", "mode": "LIVE"})
check("discard refuses a sent row; the critical still ships", outbox.discard(seq) is False
      and [x["data"].get("message") for x in rows()] == ["kill critical"], rows())

print("── TC-MON-0042 notify_critical 5 s before an unrelated bell of the same strategy → both ship")
fresh("b8")
TG.notify_critical({"severity": "error", "message": "earlier", "strategy_id": "IC_V2", "mode": "LIVE"})
CLOCK[0] += 5
IE.record_alert("IC_GTT_FAIL", "later", severity="error", strategy_id="IC_V2", symbol="S", mode="live")
check("two rows", [x["data"].get("message") for x in rows()] == ["earlier", "later"], rows())

print("── TC-MON-0057 a real order of Sphinx that is still out while its setting is PAPER already")   # ── SNX_LIVE_SAFE_20261228 ──
fresh("b9")
import app.config.strategy_loader as SL          # noqa: E402
tap._configured_paper, SL.load_strategy_config = REAL_CONFIGURED, lambda sid: {"trade_execution_mode": "PAPER"}
IE.record_alert("SNX_ORDER_OPEN", "the buy order is still not settled", severity="critical", strategy_id="SNX_V1", mode="live")
IE.record_alert("SNX_NO_PRICES", "no option prices", severity="error", strategy_id="SNX_V1", mode="paper")
IE.record_alert("BRK_STUCK", "a paper strategy that does not say its mode", severity="error", strategy_id="BRK_V1", mode="live")
check("it is told; its paper alerts and those of a strategy on PAPER stay home", [x["data"].get("title") for x in rows()] == ["SNX_ORDER_OPEN"], rows())

print("── TC-EMF-0626 the same for Ember, whose orders are Sphinx's code")       # ── EMBER_F_20270101 ──
fresh("b10")
IE.record_alert("SNX_ORDER_OPEN", "the buy order is still not settled", severity="critical", strategy_id="EMC_V1", mode="live")
IE.record_alert("NO_QUOTE", "no price for the option right now", severity="error", strategy_id="EMC_V1", mode="paper")
check("a real order that is still out is told although Ember stands on PAPER meanwhile; its paper alerts stay home",
      [(x["data"].get("title"), x["data"].get("strategy_id")) for x in rows()] == [("SNX_ORDER_OPEN", "EMC_V1")], rows())

print(f"\n{'FAILED: ' + ', '.join(FAILS) if FAILS else 'all passed'} — {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
