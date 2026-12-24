# license_server/test_liveness_hours.py
# ── MARKET_CLOCK_20261224 ── (DEF-251) TC-CLOCK-0024: the dead-man's switch watches until 5 min after the 15:45 close
# of the options market. Temp data folder; Telegram is a recorder.
#   python3 license_server/test_liveness_hours.py      (from the repo root)
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

os.environ["LICSRV_DATA_DIR"] = tempfile.mkdtemp(prefix="liveness_hours_")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import liveness_watch as LW   # noqa: E402

SENT = []
LW._send = lambda token, chat, text: SENT.append(text) or True
LW._admin_copy = lambda *a, **k: None


def at(h, m, d=22):                       # Tue 22 Dec 2026
    return datetime(2026, 12, d, h, m, tzinfo=LW.IST)


def silent_at(h, m, holidays=()):
    """A machine last heard 4 min ago: what one scan at h:m does."""
    now = int(at(h, m).timestamp())
    LW._save({"K": {"label": "Ravi", "machine_id": "M", "last_seen": now - 240, "alerted_at": None,
                    "telegram": {"bot_token": "T", "chat_id": "1"}, "holidays": list(holidays)}})
    return [a for a, _ in LW.scan_once(now)]


got = {"window": [LW.in_window(at(*x), []) for x in ((9, 14), (9, 15), (15, 36), (15, 50), (15, 51), (15, 40, 26))],
       "15:40": silent_at(15, 40), "15:51": silent_at(15, 51), "15:40 holiday": silent_at(15, 40, ["2026-12-22"])}
ok = (got["window"] == [False, True, True, True, False, False] and got["15:40"] == ["alert"] and got["15:51"] == []
      and got["15:40 holiday"] == [] and len(SENT) == 1)
print(f"  {'PASS' if ok else 'FAIL'}  TC-CLOCK-0024 a machine that goes silent at 15:36 is still reported: the licence server "
      "watches 09:15 to 15:50 IST (the 15:45 close and 5 min), Mon–Fri, not on a holiday" + ("" if ok else f"  [{got}]"))
print("\nALL PASS" if ok else "\n1 FAILED")
sys.exit(0 if ok else 1)
