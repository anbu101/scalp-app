# test_relay_calm.py — ── RELAY_CALM_20261226 ── (DEF-328, TD-374)
# "Orders cannot reach Zerodha" is said when the relay is really away, not after one slow answer.
# The real monitor step with a made-up relay, clock and network.
#   PYTHONPATH=backend python3 backend/app/services/test_relay_calm.py
import errno
import json
import os
import sys
import types
from pathlib import Path

ROOT = os.environ.get("SCALP_BACKEND") or str(Path(__file__).resolve().parents[2])
sys.path.insert(0, ROOT)
os.environ.setdefault("SCALP_TEST_MODE", "1")

import requests                                        # noqa: E402
from urllib3.exceptions import MaxRetryError, NewConnectionError   # noqa: E402
from app.event_bus import alert_words as AW            # noqa: E402
from app.event_bus import inapp_events as IE           # noqa: E402
from app.services import relay_deployer as R           # noqa: E402

PASSED, FAILS = [0], []
A, B = "http://10.0.0.1:8001", "http://10.0.0.2:8001"


def check(name, cond, detail=""):
    if cond:
        PASSED[0] += 1
        print(f"[ok  ] {name}")
    else:
        FAILS.append(name)
        print(f"[MISS] {name}\n         -> {detail}")


def slow():
    return requests.exceptions.ReadTimeout("Read timed out. (read timeout=5)")


def no_network(code=errno.ENETUNREACH):
    """What requests really raises: OSError inside NewConnectionError inside MaxRetryError inside ConnectionError."""
    try:
        try:
            raise OSError(code, os.strerror(code))
        except OSError as e:
            raise NewConnectionError(None, f"Failed to establish a new connection: {e}") from e
    except NewConnectionError as n:
        return requests.exceptions.ConnectionError(MaxRetryError(None, "/health", n))


class World:
    """answer(url, t) says what the relay does at second t: None = fine, else the exception to raise."""

    def __init__(self, relays=(A,), answer=lambda url, t: None):
        self.t, self.asleep = 0.0, 0.0                 # monotonic seconds, seconds slept
        self.asked, self.alerts, self.tg, self.log, self.repairs = [], [], [], [], []
        self.answer = answer
        self.windows = False                           # both clocks run on while the computer sleeps
        self.cfg = None
        self.nap_in_sleep = 0                          # the computer sleeps this long inside the next time.sleep
        self.cfg = cfg = {"enabled": True, "relays": [{"url": u, "host": u[7:15], "is_primary": i == 0} for i, u in enumerate(relays)]}
        R.RELAY_CONFIG_PATH = types.SimpleNamespace(exists=lambda: True, read_text=lambda: json.dumps(cfg))
        R._session = types.SimpleNamespace(get=self.get)
        R.time = types.SimpleNamespace(time=lambda: 1.8e9 + self.t + self.asleep, monotonic=lambda: self.t, sleep=self.sleep)
        R._send_relay_telegram = self.tg.append
        R.write_audit_log = self.log.append
        R._attempt_relay_recovery = lambda **k: self.repairs.append(self.t) or "RESTARTED"
        IE.reset_alert_keys()
        R.record_alert = lambda code, msg, severity="warning", **k: self.alerts.append((self.t, code, msg, severity))
        R.record_alert_once = self.once
        for d in ("_relay_states", "_last_unreachable_log", "_no_net_urls"):
            getattr(R, d, {}).clear()                  # the code before this change lacks the last one
        R._active_relay = R._clock_offset = R._woke_at = None
        R._relay_fail_count = R._no_net_count = 0
        R._net_said = False

    def once(self, key, code, msg, **k):
        if not IE.is_alert_active(key):
            IE._active_once.add(key)
            R.record_alert(code, msg, **k)
            return True
        return False

    def get(self, url, timeout):
        self.asked.append((self.t, url))
        e = self.answer(url[:-len("/health")], self.t)
        if e is None:
            return types.SimpleNamespace(status_code=200, json=lambda: {"relay": "scalp-terminal", "status": "ok"})
        if isinstance(e, int):
            return types.SimpleNamespace(status_code=e, json=lambda: {})
        self.t += timeout if isinstance(e, requests.exceptions.Timeout) else 0
        raise e

    def sleep(self, s):
        self.t += s
        self.nap(self.nap_in_sleep)
        self.nap_in_sleep = 0

    def nap(self, s):
        if self.windows:
            self.t += s
        else:
            self.asleep += s

    def run(self, seconds):
        """The monitor's own rhythm: one step, 30 seconds of rest."""
        end = self.t + seconds
        while self.t < end:
            R._run_one_relay_check()
            getattr(R, "_nap", self.sleep)(R.MONITOR_INTERVAL_S)

    @property
    def codes(self):
        return [a[1] for a in self.alerts]


def t_one_slow_answer():
    w = World(answer=lambda u, t: slow() if 60 <= t < 64 else None)
    w.run(600)
    check("TC-RLYCALM-0001 one check without an answer, the next one 5 s later is fine: no alert, no Telegram",
          not w.alerts and not w.tg and not w.repairs and any("second check is fine" in x for x in w.log),
          f"{w.codes} {w.tg}")
    n = [t for t, _ in w.asked]
    check("TC-RLYCALM-0002 … the second check comes 5 s after the first one gave up", any(b - a == 10 for a, b in zip(n, n[1:])), str(n[:8]))
    w = World(answer=lambda u, t: 503 if 60 <= t < 64 else None)
    w.run(300)
    check("TC-RLYCALM-0003 a relay that is too busy once (503): no alert", not w.alerts, str(w.codes))


def t_real_outage():
    w = World(answer=lambda u, t: slow() if 60 <= t < 300 else None)
    w.run(600)
    first = w.alerts[0] if w.alerts else (999, "", "", "")
    check("TC-RLYCALM-0004 a relay that is really away: one red alert, at most 15 s after the first failed check began",
          w.codes[:1] == ["RELAY_DOWN"] and first[3] == "error" and first[0] - 60 <= 15, str(w.alerts))
    check("TC-RLYCALM-0005 … and one message when it is back, nothing in between", w.codes == ["RELAY_DOWN", "RELAY_UP"], str(w.codes))
    check("TC-RLYCALM-0006 … Telegram says it too", len(w.tg) == 2 and "ALL RELAYS DOWN" in w.tg[0] and "Restored" in w.tg[1], str(w.tg))
    check("TC-RLYCALM-0007 … the repair starts with the third failed round, within 100 s", bool(w.repairs) and w.repairs[0] - 60 <= 100, str(w.repairs))
    w = World(answer=lambda u, t: slow())
    w.run(60)
    check("TC-RLYCALM-0008 away from the very start of the app: the red alert comes", w.codes == ["RELAY_DOWN"], str(w.codes))


    w = World(answer=lambda u, t: slow() if t >= 60 else None)
    R.time.time = lambda: 1.8e9 + w.t * 1.0001 + w.asleep
    w.run(300)
    check("TC-RLYCALM-0020 a wall clock that is corrected a little all the time is not a sleep: the red alert comes",
          w.codes == ["RELAY_DOWN"], str(w.codes))
    w = World(answer=lambda u, t: slow() if any(a <= t < a + 45 for a in (60, 600, 1200, 1800)) else None)
    w.run(2400)
    check("TC-RLYCALM-0021 four outages of 45 s: four red alerts, and they do not add up to a repair",
          w.codes.count("RELAY_DOWN") == 4 and not w.repairs, f"{w.codes} {w.repairs}")
    w = World(answer=lambda u, t: slow() if t >= 60 else None)
    R.time.sleep = lambda s: (w.sleep(s), s == R._RECHECK_AFTER_S and w.t < 100 and (
        w.cfg.update(enabled=False), IE.clear_alert_once(R._RELAY_DOWN_KEY)))
    w.run(400)
    check("TC-RLYCALM-0022 the relay is switched off between the two checks: no alert, and the next outage is not muted",
          not w.alerts and not w.tg and not IE.is_alert_active(R._RELAY_DOWN_KEY), f"{w.codes} {w.tg}")


    w = World(answer=lambda u, t: slow() if t >= 60 else None)
    R._send_relay_telegram = lambda m: w.cfg.update(enabled=False)       # switched off while the message goes out
    w.run(120)
    w.cfg["enabled"] = True
    n = w.codes.count("RELAY_DOWN")
    w.run(60)
    check("TC-RLYCALM-0034 switched off in the middle of the alert and on again: the next outage is said",
          w.codes.count("RELAY_DOWN") == n + 1, str(w.alerts))


def t_two_relays():
    w = World((A, B), lambda u, t: slow() if u == A and 60 <= t < 64 else None)
    w.run(300)
    check("TC-RLYCALM-0009 two relays, the first one slow once: nothing is said", not w.alerts and not w.tg, f"{w.codes} {w.tg}")
    w = World((A, B), lambda u, t: slow() if u == A and 60 <= t < 200 else None)
    w.run(400)
    check("TC-RLYCALM-0010 the first one away, the second one fine: Telegram names the backup, no red alert, no repair",
          not w.alerts and not w.repairs and len(w.tg) == 2 and "10.0.0.2" in w.tg[0] and "Restored" in w.tg[1], f"{w.codes} {w.tg}")


    w = World((A, B), lambda u, t: None if t < 60 else no_network() if u == A else slow())
    w.run(100)
    check("TC-RLYCALM-0023 one relay 'no network', the other one no answer: the red alert is not put off", w.codes == ["RELAY_DOWN"], str(w.codes))


    w = World((A, B), lambda u, t: slow() if t >= 60 else None)
    w.run(100)
    check("TC-RLYCALM-0035 both relays die at once: Telegram says ALL RELAYS DOWN, not that a backup is used",
          len(w.tg) == 1 and "ALL RELAYS DOWN" in w.tg[0] and w.codes == ["RELAY_DOWN"], str(w.tg))


def t_sleep():
    w = World()
    w.run(120)
    w.answer = lambda u, t: no_network() if t % 2 else slow()
    for _ in range(12):                                # a night: awake for some seconds at a time, no network
        w.nap(900)
        R._run_one_relay_check()
        w.t += 7
    check("TC-RLYCALM-0011 a sleeping Mac that wakes for seconds without a network: nothing is said, nothing repaired",
          not w.alerts and not w.tg and not w.repairs, f"{w.codes} {w.tg}")
    w.nap(900)
    w.answer = lambda u, t: None
    w.run(120)
    check("TC-RLYCALM-0012 … and nothing when it is awake again and all is well", not w.alerts and not w.tg, f"{w.codes} {w.tg}")
    w = World()
    w.run(120)
    w.nap(900)
    w.answer = lambda u, t: slow()
    t0 = w.t
    w.run(300)
    check("TC-RLYCALM-0013 the computer wakes up and the relay stays away: the red alert comes within 2 minutes",
          w.codes == ["RELAY_DOWN"] and w.alerts[0][0] - t0 <= 120, str(w.alerts))
    w = World()
    w.run(120)
    w.answer, w.nap_in_sleep = (lambda u, t: slow()), 900
    R._run_one_relay_check()
    check("TC-RLYCALM-0014 the computer falls asleep between the first and the second check: not judged", not w.alerts and not w.tg, str(w.codes))


    w = World()
    w.run(120)
    w.nap(60)
    t0 = w.t
    w.answer = lambda u, t: slow() if t < t0 + 40 else None
    w.run(200)
    check("TC-RLYCALM-0024 a sleep of one minute counts as well", not w.alerts and not w.tg, str(w.alerts))
    w = World()
    w.run(120)
    w.nap(900)
    t1 = w.t
    w.answer = lambda u, t: no_network(errno.ECONNREFUSED) if t < t1 + 50 else None
    w.run(200)
    check("TC-RLYCALM-0025 the first minute after waking up is quiet, whatever the error", not w.alerts and not w.tg, str(w.alerts))
    w = World((A, B))
    w.run(120)
    w.nap(900)
    w.answer = lambda u, t: slow() if u == A else None
    R._run_one_relay_check()
    check("TC-RLYCALM-0026 two relays, just woken up, the first one slow: Telegram does not call it down", not w.tg, str(w.tg))
    w = World()
    w.windows = True
    w.run(120)
    w.nap_in_sleep = 3600
    w.run(1)
    t2 = w.t
    w.answer = lambda u, t: slow() if t < t2 + 20 else None
    w.run(200)
    check("TC-RLYCALM-0027 Windows, where both clocks run on in sleep: quiet after waking up too", not w.alerts and not w.tg, str(w.alerts))
    w.answer = lambda u, t: slow()
    w.run(100)
    check("TC-RLYCALM-0028 … and a real outage later is said", w.codes == ["RELAY_DOWN"], str(w.codes))


def t_no_network():
    w = World(answer=lambda u, t: no_network() if 60 <= t < 100 else None)
    w.run(400)
    check("TC-RLYCALM-0015 this computer's network is gone for 40 s: nothing is said", not w.alerts and not w.tg, f"{w.codes} {w.tg}")
    w = World(answer=lambda u, t: no_network() if 60 <= t < 500 else None)
    w.run(800)
    check("TC-RLYCALM-0016 gone for longer: one red alert within 2 minutes that names this computer's network, one when it is back",
          sum("this computer has no network (" in x for x in w.log) == 2 and
          w.codes == ["RELAY_NETWORK", "RELAY_UP"] and w.alerts[0][0] - 60 <= 120 and w.alerts[0][3] == "error", str(w.alerts))
    w = World(answer=lambda u, t: None if t < 60 else no_network() if t < 80 else slow())
    w.run(200)
    check("TC-RLYCALM-0017 no network once, then a relay that does not answer: the red alert is not put off",
          w.codes == ["RELAY_DOWN"] and w.alerts[0][0] <= 60 + 5 + 30 + 15, str(w.alerts))
    check("TC-RLYCALM-0018 a refused connection, 'no route to host' and a timeout are not this computer's network",
          not any(R._is_no_network(e) for e in (no_network(errno.ECONNREFUSED), no_network(errno.EHOSTUNREACH), slow()))
          and not R._is_no_network(no_network(errno.ETIMEDOUT))
          and all(R._is_no_network(no_network(e)) for e in (errno.ENETDOWN, errno.ENETUNREACH, errno.EADDRNOTAVAIL)), "")
    w = World(answer=lambda u, t: no_network() if any(a <= t < a + 36 for a in (60, 600, 1200, 1800)) else None)
    w.run(2400)
    check("TC-RLYCALM-0029 four short network gaps over the day do not add up to an alert",
          not w.alerts and not w.tg and sum("has no network (" in x for x in w.log) >= 4, str(w.codes))
    w = World(answer=lambda u, t: None if t < 60 else no_network() if t < 200 else slow() if t < 900 else None)
    w.run(1200)
    check("TC-RLYCALM-0030 the network comes back but the server is down: that is said as well, once, and on Telegram",
          w.codes == ["RELAY_NETWORK", "RELAY_DOWN", "RELAY_UP"] and w.alerts[1][0] - 200 <= 60 and "does not answer" in w.tg[1] and len(w.tg) == 3,
          f"{[a[:2] for a in w.alerts]} {w.tg}")
    once = [slow()]
    w = World(answer=lambda u, t: None if t < 60 else no_network() if t < 200 else once.pop() if once else slow() if t >= 600 else None)
    w.run(500)
    check("TC-RLYCALM-0031 the network comes back and the first answer is slow: the server is not blamed",
          not once and w.codes == ["RELAY_NETWORK", "RELAY_UP"], str(w.codes))
    n = len(w.tg)
    w.run(200)
    check("TC-RLYCALM-0033 … and an outage much later is told as a normal one, with one Telegram message",
          w.codes[2:] == ["RELAY_DOWN"] and len(w.tg) == n + 1, f"{w.codes} {w.tg}")


    w = World(answer=lambda u, t: no_network() if t >= 60 else None)
    w.run(200)
    w.cfg["enabled"] = False
    w.run(60)
    w.cfg["enabled"] = True
    n = len(w.alerts)
    w.run(50)
    check("TC-RLYCALM-0036 switched off and on without a network: the three checks are counted anew", n == 1 and len(w.alerts) == 1, str(w.alerts))


def t_words():
    sys.path.insert(0, str(Path(ROOT).parent / "monitor_server"))
    try:
        import known_causes
    except ImportError:
        known_causes = None                            # a build copy has no monitor_server beside it
    if known_causes:
        w = World(answer=lambda u, t: no_network())
        w.run(200)
        d = known_causes.diagnose("CRITICAL", {"title": w.alerts[0][1], "message": w.alerts[0][2]})
        check("TC-RLYCALM-0032 the Fleet Monitor still names cause and fix when a computer has no network", bool(d), str(w.alerts))
    text = str(AW.KINDS["relay_down"])
    check("TC-RLYCALM-0019 the bell no longer says that the server is being restarted at once",
          "is trying to restart it" not in text and "twice in a row" in text and "open positions" in text, text[:200])


if __name__ == "__main__":
    for t in (t_one_slow_answer, t_real_outage, t_two_relays, t_sleep, t_no_network, t_words):
        try:
            t()
        except Exception as e:
            FAILS.append(t.__name__)
            print(f"[ERROR] {t.__name__}: {e!r}")
    print(f"\n{PASSED[0]} passed, {len(FAILS)} failed")
    if FAILS:
        sys.exit(1)
    print("ALL RELAY CALM CHECKS PASSED")
