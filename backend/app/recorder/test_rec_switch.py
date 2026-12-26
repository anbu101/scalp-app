# backend/app/recorder/test_rec_switch.py
# ── REC_SWITCH_20261226 ── (TD-369) TC-REC-0185…0198
# Backtest → Backfill, admins: is it recording, the ON / OFF switch, and the Telegram message for a trading day
# that was not recorded whole. Hermetic: HOME is a temp folder, no Kite, no Telegram (the sender is a list here),
# no keep-awake helper. Every clock value is a real epoch built from an India wall-clock time.
#
#   cd backend && PYTHONPATH=$PWD python3 app/recorder/test_rec_switch.py
import json
import os
import shutil
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[2]))
HOME = tempfile.mkdtemp(prefix="rec_switch_home_")
os.environ["HOME"] = HOME
os.environ.setdefault("SCALP_TEST_MODE", "1")
for _k in ("SCALP_RECORDER", "SCALP_SUPERVISED"):
    os.environ.pop(_k, None)

from app.recorder import rec_db as RD            # noqa: E402
from app.recorder import rec_jobs as RJ          # noqa: E402
from app.recorder import rec_pull as RP          # noqa: E402
from app.recorder import rec_routes as RR        # noqa: E402

assert str(RD.db_path()).startswith(HOME), RD.db_path()
IST = timezone(timedelta(hours=5, minutes=30))
OK, FAILS = [0], []


def check(tc, cond, name, note=""):
    if cond:
        OK[0] += 1
        print(f"  PASS  {tc} {name}")
    else:
        FAILS.append(tc)
        print(f"  FAIL  {tc} {name}  [{str(note)[:500]}]")


def ts(d, hh, mm):
    return int(datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST).timestamp())


SAID = []
RJ._audit = lambda m: SAID.append(m)
RJ.is_admin = lambda: True
RJ.is_trading_day = lambda d: d.weekday() < 5
RJ.ensure_awake = lambda *a, **k: False
MON, TUE, WED, THU, FRI, SAT = (date(2026, 12, 14) + timedelta(days=i) for i in range(6))
NEXT_MON = date(2026, 12, 21)


def grade(d, quality=None, *, last=None, final=None):
    """Write one day's grade as the recorder would; quality None removes the day."""
    c = RD.connect()
    c.execute("DELETE FROM day_status WHERE day=?", (d.isoformat(),))
    if quality:
        c.execute("INSERT INTO day_status (day, quality, last_pull_at, final_at, attempts) VALUES (?,?,?,?,1)",
                  (d.isoformat(), quality, last, final))
    c.commit()
    c.close()


def clean(*days):
    for d in days:
        grade(d, "clean", last=ts(d, 15, 41), final=ts(d, 15, 41))


def reset(err=None):
    c = RD.connect()
    c.execute("DELETE FROM day_status")
    c.execute("DELETE FROM meta WHERE key=?", (RJ.ALERTED_KEY,))
    c.commit()
    c.close()
    RJ.STATE.last_error = err
    del SENT[:]


SENT = []
ANSWER = [True]


def tell(title, text):
    SENT.append((title, text))
    return ANSWER[0]


def watch(d, hh, mm):
    return RJ.watch_missed(ts(d, hh, mm), notify=tell)


def alerted():
    c = RD.connect()
    try:
        return json.loads(RD.get_meta(c, RJ.ALERTED_KEY) or "{}")
    finally:
        c.close()


NOLOGIN = "RuntimeError: no Kite session (log in to Zerodha)"
OFFLINE = "Kite could not be reached; the day stays open and is pulled again"

print("The check: what the card is told")
h0 = RJ.health(ts(TUE, 11, 0))
check("TC-REC-0185", h0["on"] is True and h0["switch"] == "default" and h0["state"] == "wait" and h0["code"] == "first" and not RD.db_path().exists(),
      "switched on with nothing recorded yet: it says so, and the look itself creates no file", h0)
reset()
clean(MON)
grade(TUE, "recording", last=ts(TUE, 10, 45))
a = RJ.health(ts(TUE, 11, 0))
b = RJ.health(ts(TUE, 11, 40))
RJ.STATE.last_error = NOLOGIN
c_ = RJ.health(ts(TUE, 11, 40))
d_ = RJ.health(ts(TUE, 11, 0))
RJ.STATE.last_error = None
grade(TUE)
e = RJ.health(ts(TUE, 9, 30))
f = RJ.health(ts(TUE, 10, 30))
check("TC-REC-0186", (a["state"], a["code"], a["at"]) == ("ok", "live", ts(TUE, 10, 45)) and (b["state"], b["code"]) == ("trouble", "live_stale"),
      "in the session: candles stored 15 minutes ago mean it records; none for 55 minutes mean it does not", (a, b))
check("TC-REC-0186", (c_["state"], c_["code"], c_["why"]) == ("trouble", "error", "login") and d_["code"] == "live"
      and (e["state"], e["code"]) == ("wait", "before_first") and (f["state"], f["code"]) == ("trouble", "nothing_today"),
      "a failed try is told with its reason once the candles are old, not while they are fresh; before 09:45 it waits; at 10:30 with nothing stored it is trouble",
      (c_, d_, e, f))
reset()
clean(MON, TUE)
g = RJ.health(ts(WED, 8, 30))
RJ.STATE.last_error = NOLOGIN
g2 = RJ.health(ts(WED, 8, 30))
RJ.STATE.last_error = None
grade(TUE, "partial", last=ts(TUE, 15, 41), final=ts(TUE, 15, 41))
g3 = RJ.health(ts(WED, 8, 30))
grade(TUE)
g4 = RJ.health(ts(WED, 8, 30))
RJ.STATE.last_error = OFFLINE
g5 = RJ.health(ts(WED, 8, 30))
RJ.STATE.last_error = None
clean(TUE)
grade(WED, "recording", last=ts(WED, 15, 30))
g6 = RJ.health(ts(WED, 15, 50))
g7 = RJ.health(ts(WED, 16, 20))
clean(WED, THU, FRI)
g8 = RJ.health(ts(SAT, 11, 0))
check("TC-REC-0187", (g["state"], g["code"], g["day"], g["note"]) == ("ok", "day_whole", TUE.isoformat(), None) and (g2["state"], g2["code"], g2["note"]) == ("ok", "day_whole", "login"),
      "before the open: the last trading day recorded whole is good news, and a missing Zerodha login is a note, not trouble", (g, g2))
check("TC-REC-0187", (g3["state"], g3["code"], g3["why"]) == ("trouble", "day_part", "partial") and (g4["state"], g4["code"]) == ("wait", "catching_up")
      and (g5["state"], g5["code"], g5["why"]) == ("trouble", "day_open", "offline"),
      "a day recorded in part is trouble; a day not fetched yet waits while the app fetches it, and is trouble once a try has failed", (g3, g4, g5))
check("TC-REC-0187", (g6["state"], g6["code"]) == ("wait", "closing") and (g7["state"], g7["code"]) == ("wait", "catching_up") and g7["missed"] == [{"day": WED.isoformat(), "why": "open"}]
      and (g8["state"], g8["code"], g8["day"]) == ("ok", "day_whole", FRI.isoformat()),
      "after the close the day is being stored until 16:15, then it is listed as missed; on a Saturday the check speaks of Friday", (g6, g7, g8))

print("Which days are missed")
reset()
clean(MON, WED)
grade(TUE, "partial", last=ts(TUE, 15, 41), final=ts(TUE, 15, 41))
grade(THU, "lost", last=ts(THU, 15, 41), final=ts(THU, 15, 41))
grade(FRI, "recording", last=ts(FRI, 14, 0))
cn = RD.connect()
m1 = RJ.missed_days(cn, FRI, ts(FRI, 16, 0))
m2 = RJ.missed_days(cn, FRI, ts(FRI, 16, 15))
m3 = RJ.missed_days(cn, date(2027, 1, 4), ts(date(2027, 1, 4), 9, 0))
before = RJ.missed_days(cn, MON, ts(MON, 17, 0))
cn.close()
clean(date(2026, 8, 28))                    # a recorder that is older than its first allowed day
cn = RD.connect()
old = RJ.missed_days(cn, date(2026, 9, 3), ts(date(2026, 9, 3), 17, 0))
cn.execute("DELETE FROM day_status WHERE day='2026-08-28'")
cn.commit()
RJ.save_settings({"on_since": THU.isoformat()})
since = RJ.missed_days(cn, FRI, ts(FRI, 17, 0))
cn.close()
RJ.settings_path().unlink()
reset()
cn = RD.connect()
fresh = RJ.missed_days(cn, FRI, ts(FRI, 15, 0))
fresh2 = RJ.missed_days(cn, FRI, ts(FRI, 17, 0))
cn.close()
check("TC-REC-0188", [x["day"] for x in m1][-2:] == [TUE.isoformat(), THU.isoformat()] and m2[-1] == {"day": FRI.isoformat(), "why": "open"}
      and {x["day"]: x["why"] for x in m2 if x["day"] >= MON.isoformat()} == {TUE.isoformat(): "partial", THU.isoformat(): "lost", FRI.isoformat(): "open"},
      "missed = a trading day graded partial or lost, or without a final grade; today counts from 16:15; a day recorded whole and a weekend never count", (m1, m2))
check("TC-REC-0188", all(x["day"] >= "2026-12-21" for x in m3) and min(x["day"] for x in old) == "2026-09-01" and len(old) == 3,
      "only the last 14 days are looked at (the days the app still tries to fetch), and none before 1 Sep 2026", (m3, old))
check("TC-REC-0188", before == [] and [x["day"] for x in since] == [THU.isoformat(), FRI.isoformat()] and fresh == [] and fresh2 == [{"day": FRI.isoformat(), "why": "open"}],
      "days before this computer's first recorded day, and days before recording was switched on, are not missed; a new recorder owes only today", (before, since, fresh, fresh2))

print("The Telegram message")
reset()
clean(MON)
grade(TUE, "partial", last=ts(TUE, 15, 41), final=ts(TUE, 15, 41))
r1 = watch(WED, 8, 30)
n1 = len(SENT)
r2 = watch(WED, 8, 31)
check("TC-REC-0189", r1["told"] == [TUE.isoformat()] and n1 == 1 and SENT[0][0] == "MARKET DATA NOT RECORDED" and "Tue 15 Dec (recorded only in part)" in SENT[0][1]
      and "This day was not recorded whole on this computer" in SENT[0][1] and "Backtest, Backfill" in SENT[0][1]
      and r2["told"] == [] and len(SENT) == 1 and alerted()[TUE.isoformat()]["sent"] is True,
      "a day recorded in part is told once, in plain words with the day, and not again a minute later", (r1, r2, SENT))
hh = RJ.health(ts(WED, 8, 31))
check("TC-REC-0189", hh["missed"] == [{"day": TUE.isoformat(), "why": "partial"}] and hh["alert"] == {"at": ts(WED, 8, 30), "sent": True},
      "the card is told which day is missed and that the message went out", hh)
reset()
clean(MON)
w1 = watch(WED, 8, 30)                     # Tuesday has no grade: the app was closed
RJ.STATE.last_error = NOLOGIN
w2 = watch(WED, 8, 40)
check("TC-REC-0190", w1["told"] == [] and SENT[:0] == [] and w2["told"] == [TUE.isoformat()] and len(SENT) == 1 and "Tue 15 Dec (not recorded)" in SENT[0][1]
      and "Why: there is no Zerodha login." in SENT[0][1] and "keeps trying for 14 days" in SENT[0][1],
      "a day with no grade is not told while the app is still fetching it; once a try has failed it is told with the reason", (w1, w2, SENT))
reset(OFFLINE)
clean(MON)
grade(TUE, "lost", last=ts(TUE, 15, 41), final=ts(TUE, 15, 41))
grade(WED)
x1 = watch(THU, 8, 30)
check("TC-REC-0190", x1["told"] == [TUE.isoformat(), WED.isoformat()] and len(SENT) == 1 and "These days were not recorded whole" in SENT[0][1]
      and "Tue 15 Dec (not recorded), Wed 16 Dec (not recorded)" in SENT[0][1] and "Why: Zerodha could not be reached." in SENT[0][1],
      "two missed days go in one message", (x1, SENT))
reset()
clean(MON)
grade(TUE, "partial", last=ts(TUE, 15, 41), final=ts(TUE, 15, 41))
ANSWER[0] = False
y1 = watch(WED, 8, 30)
y2 = watch(WED, 9, 0)
hy = RJ.health(ts(WED, 9, 0))
ANSWER[0] = True
y3 = watch(WED, 9, 31)
y4 = watch(WED, 11, 0)
check("TC-REC-0191", y1["told"] == [TUE.isoformat()] and y2["told"] == [] and hy["alert"]["sent"] is False and y3["told"] == [TUE.isoformat()] and y4["told"] == []
      and len(SENT) == 2 and alerted()[TUE.isoformat()]["sent"] is True,
      "a message that reached no chat is said so on the card and tried again after an hour, not sooner, and never again once it went out", (y1, y2, y3, y4, hy["alert"]))
clean(TUE)
z1 = watch(WED, 12, 0)
z2 = watch(WED, 12, 1)
check("TC-REC-0192", z1["back"] == [TUE.isoformat()] and z1["told"] == [] and SENT[-1][0] == "MARKET DATA RECORDED" and "recorded whole after all: Tue 15 Dec." in SENT[-1][1]
      and z2["back"] == [] and len(SENT) == 3 and TUE.isoformat() not in alerted(),
      "a reported day that is fetched whole after all gets one line saying so", (z1, z2, SENT[-1]))

print("The early warning")
reset(NOLOGIN)
clean(MON)
e1 = watch(TUE, 10, 0)
e2 = watch(TUE, 10, 30)
e3 = watch(TUE, 11, 30)
e4 = watch(TUE, 12, 31)
check("TC-REC-0193", e1["warned"] is None and e2["warned"] == TUE.isoformat() and e3["warned"] is None and e4["warned"] is None and len(SENT) == 1
      and SENT[0][0] == "MARKET DATA IS NOT BEING RECORDED" and "Nothing is stored for today (Tue 15 Dec): there is no Zerodha login." in SENT[0][1]
      and "after 15:30" in SENT[0][1],
      "from 10:30 a session with a failed try and nothing stored is told once that day, with what to do", (e1, e2, e3, e4, SENT))
reset(NOLOGIN)
clean(MON)
grade(TUE, "recording", last=ts(TUE, 10, 15))
f1 = watch(TUE, 10, 40)
f2 = watch(SAT, 11, 0)
RJ.STATE.last_error = None
grade(TUE)
f3 = watch(TUE, 11, 0)
check("TC-REC-0193", f1["warned"] is None and f2["warned"] is None and f3["warned"] is None and [t for t, _ in SENT if "NOT BEING" in t] == [],
      "no early warning while the candles are fresh, on a day the market is shut, or when no try has failed", (f1, f2, f3, SENT))

print("The switch")
reset()
clean(MON)
grade(TUE, "partial", last=ts(TUE, 15, 41), final=ts(TUE, 15, 41))


class Helper:
    def __init__(self):
        self.stopped = False

    def poll(self):
        return 0 if self.stopped else None

    def terminate(self):
        self.stopped = True


hp = RJ.STATE.awake = Helper()
RJ.STATE.last_error = NOLOGIN
del SAID[:]
s_off = RJ.set_enabled(False)
h_off = RJ.health(ts(WED, 11, 0))
q_off = watch(WED, 11, 0)
check("TC-REC-0194", s_off["enabled"] is False and RJ.enabled() is False and hp.stopped and RJ.STATE.awake is None and RJ.STATE.last_error is None
      and any("switched OFF" in m for m in SAID),
      "switching off is stored, stops the recorder's keep-awake helper and is written to the audit log", (s_off, hp.stopped, SAID))
check("TC-REC-0194", (h_off["on"], h_off["state"], h_off["code"], h_off["switch"], h_off["missed"]) == (False, "off", "off", "setting", [])
      and q_off == {"told": [], "warned": None, "back": []} and SENT == [],
      "while it is off the check says off, lists no missed day and no message is sent", (h_off, q_off, SENT))
spawned = []
_sp = RJ._spawn
RJ._spawn = lambda t, *a, **k: spawned.append(t)
RJ.recorder_driver_job()
n_off = len(spawned)
RP.now_ts = lambda: ts(WED, 11, 0)
s_on = RJ.set_enabled(True)
RJ.recorder_driver_job()
RJ._spawn = _sp
q_on = watch(WED, 11, 1)
grade(WED, "partial", last=ts(WED, 15, 41), final=ts(WED, 15, 41))
q_thu = watch(THU, 8, 30)
check("TC-REC-0195", n_off == 0 and s_on["enabled"] is True and s_on["on_since"] == WED.isoformat() and spawned == [RJ._driver_pass] and any("switched ON" in m for m in SAID)
      and q_on["told"] == [] and q_thu["told"] == [WED.isoformat()],
      "off: the driver starts nothing; on again: it runs the pass with the look for missed days; a day missed while it was off is not told, the next missed day is",
      (n_off, s_on, spawned, q_on, q_thu))
order = []
_rp, _wm = RJ.run_pass, RJ.watch_missed
RJ.run_pass = lambda *a, **k: order.append("pass")
RJ.watch_missed = lambda *a, **k: order.append("watch")
RJ._driver_pass()
RJ.run_pass, RJ.watch_missed = _rp, _wm
check("TC-REC-0195", order == ["pass", "watch"], "the look for missed days comes after the pass that tries to fetch them", order)
os.environ["SCALP_RECORDER"] = "off"
h_env = RJ.health(ts(WED, 11, 0))
try:
    RJ.set_enabled(True)
    refused = ""
except ValueError as ex:
    refused = str(ex)
try:
    RR.settings(RR.SettingsReq(enabled=True))
    code = 200
except Exception as ex:
    code = getattr(ex, "status_code", None)
os.environ.pop("SCALP_RECORDER")
os.environ["SCALP_SUPERVISED"] = "systemd"
RJ.settings_path().unlink()
h_vps = RJ.health(ts(WED, 11, 0))
os.environ.pop("SCALP_SUPERVISED")
check("TC-REC-0196", h_env["switch"] == "install" and h_env["on"] is False and "the switch cannot change it" in refused and code == 409
      and (h_vps["on"], h_vps["switch"], h_vps["supervised"]) == (False, "default", True),
      "when the install decides (SCALP_RECORDER) the switch is refused with the reason; a server is off by default and says so", (h_env, refused, code, h_vps))
RJ.is_admin = lambda: False
RJ._OFF_SAID[0] = False
h_std = RJ.health(ts(WED, 11, 0))
q_std = watch(WED, 11, 30)
RJ.is_admin = lambda: True
check("TC-REC-0196", h_std["code"] == "no_licence" and h_std["state"] == "off" and q_std["told"] == [], "without an admin licence nothing is recorded and no message is sent", (h_std, q_std))

print("The routes and the sender")
r_off = RR.settings(RR.SettingsReq(enabled=False))
st_off = RR.status()
r_on = RR.settings(RR.SettingsReq(enabled=True))
st_on = RR.status()
check("TC-REC-0197", r_off["health"]["on"] is False and st_off["enabled"] is False and st_off["health"]["code"] == "off"
      and r_on["health"]["on"] is True and st_on["enabled"] is True and st_on["health"]["switch"] == "setting" and "missed" in st_on["health"],
      "the card's status answer carries the check, and the switch's answer the new state", (r_off["health"], st_on["health"]))
import app.api.telegram_api as T                 # noqa: E402
GOT = []
_ns, _ls = T.notify_system_alert, T.last_alert_sent
T.notify_system_alert = lambda payload: GOT.append(payload)
T.last_alert_sent = lambda: True
sent_yes = RJ._tell_owner("MARKET DATA NOT RECORDED", "text")
T.last_alert_sent = lambda: False
sent_no = RJ._tell_owner("MARKET DATA NOT RECORDED", "text")


def boom(payload):
    raise RuntimeError("telegram down")


T.notify_system_alert = boom
sent_err = RJ._tell_owner("MARKET DATA NOT RECORDED", "text")
T.notify_system_alert, T.last_alert_sent = _ns, _ls
check("TC-REC-0198", GOT[0]["personal"] is True and GOT[0]["title"] == "MARKET DATA NOT RECORDED" and GOT[0]["message"] == "text" and sent_yes is True
      and sent_no is False and sent_err is False,
      "the message goes to the owner's own Telegram chats (personal alerts); it counts as sent only when a chat took it, and a Telegram fault never stops the recorder", (GOT[:1], sent_yes, sent_no, sent_err))
reset()
cn = RD.connect()
RD.set_meta(cn, RJ.ALERTED_KEY, json.dumps({"2026-10-01": {"at": 1, "why": "partial", "sent": True}, "2026-10-01#now": {"at": 1, "sent": True}}))
cn.commit()
cn.close()
clean(MON)
watch(TUE, 8, 30)
check("TC-REC-0198", alerted() == {}, "what was told long ago is forgotten, so the list does not grow", alerted())

shutil.rmtree(HOME, ignore_errors=True)
print(f"\n{OK[0]} passed, {len(FAILS)} failed" + (f": {', '.join(sorted(set(FAILS)))}" if FAILS else ""))
sys.exit(1 if FAILS else 0)
