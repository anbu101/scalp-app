#!/usr/bin/env python3
# backend/app/execution/test_kill_unread.py — ── SETTINGS_KEPT_20270102 ── (TD-455; DEF-466, DEF-475) TC-KEPT-0001…0029, 0033
#
# KILL while the settings file of a strategy is there and cannot be read: nothing is saved over the user's own settings, everything is closed all the same, no new real
# trade begins before the strategy is on PAPER, and the app does that switch by itself as soon as the file can be read, also after a restart. The app's own loader with
# real files of which chosen readings fail, the real KILL, its real watch, notes and order gate, a real trade book. Once with the real fault: no file slots left.
# Throw-away HOME, no network, no broker, never a real order.
#
#   python3 backend/app/execution/test_kill_unread.py
import errno
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve()
CHILD = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].startswith("child-") else ""
TMP = Path(os.environ["KEPT_HOME"]) if CHILD else Path(tempfile.mkdtemp(prefix="kill_unread_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP)
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
sys.path.insert(0, str(HERE.parents[2]))

import app.config.strategy_loader as SL                                          # noqa: E402
from app.risk import test_account_guard as T                                     # noqa: E402  (its trade book, alerts and a broker that agrees with the book)
from app.execution import broker_truth as BT, kill_check as KC, kill_switch as KS, order_notes as ON, strategy_executor as SE  # noqa: E402
from app.utils.app_paths import STATE_DIR                                        # noqa: E402

assert str(SL.STRATEGY_DIR).startswith(str(TMP)) and str(STATE_DIR).startswith(str(TMP)), SL.STRATEGY_DIR      # (never the real settings: DEF-113)
SL.STRATEGY_DIR.mkdir(parents=True, exist_ok=True)
STATE_DIR.mkdir(parents=True, exist_ok=True)
FAILS, BELL, PHONE, LOG, THREADS = [], [], [], [], []
SEC = [0.0]                                                                      # KILL's clock: a wait takes no time here
SYM = "NIFTY2710524000CE"


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:1200]}" if note and not ok else ""), flush=True)
    if not ok:
        FAILS.append(tc)


READ = types.SimpleNamespace(n=0, bad=lambda n: False)


class File(type(Path())):
    def open(self, *a, **k):
        READ.n += 1
        if READ.bad(READ.n):
            raise OSError(24, "Too many open files", str(self))
        return super().open(*a, **k)


def pause(s):
    SEC[0] += s


SL._get_strategy_path = lambda sid: File(SL.STRATEGY_DIR / f"{sid}.json")
SL.write_audit_log = KS.write_audit_log = LOG.append
SE._db_path = lambda: T.CR._db_path()
KS.record_alert = lambda code, message, severity="warning", strategy_id="", symbol="", mode="live": BELL.append((severity, message))
T.TG.notify_critical = lambda d: PHONE.append((d.get("severity"), d["message"]))
if not CHILD:
    KS._clock = ON._clock = KC._clock = lambda: SEC[0]
    KS._sleep = KC._sleep = pause
    KS._spawn = THREADS.append
ADAPTERS, VERIFIERS, NOTE, SAVE = dict(KS._ADAPTERS), dict(KS._VERIFIERS), KS._hold_note, SL.save_strategy_config
ALL = list(KS.KILL_STRATEGIES)


def own(sid, mode="LIVE"):
    """The user's own settings: one lot where the built-in ones say more, every switch the other way round, and a word that only he can have written."""
    d = json.loads(json.dumps(SL.DEFAULT_STRATEGY_CONFIGS[sid]))
    for k, v in d.items():
        if isinstance(v, bool):
            d[k] = not v
    if isinstance(d.get("quantity"), dict):
        d["quantity"]["lots"] = 1
    if "lots" in d:
        d["lots"] = 1
    return {**d, "trade_execution_mode": mode, "my_note": "mine"}


file = lambda sid: SL.STRATEGY_DIR / f"{sid}.json"                               # noqa: E731
disk = lambda sid: json.loads(file(sid).read_text())                             # noqa: E731


def fresh(sid="SCALP_V1", mode="LIVE", known=True, closes=1):
    """A new process with a new day-book; the strategy's own settings on disk, read once before (known); its closing says what it has closed.
    -> the settings as the app reads them (it adds what is missing in the file)"""
    T.fresh()
    KS._ADAPTERS.clear(), KS._ADAPTERS.update(ADAPTERS)
    KS._VERIFIERS.clear(), KS._VERIFIERS.update(VERIFIERS)
    for x in (BELL, PHONE, LOG, THREADS):
        x.clear()
    KS._HOLD.clear(), KS._REPORTS.clear(), SL._LAST_MODE.clear()
    KS._hold_note, KS.save_strategy_config, SEC[0] = NOTE, SAVE, 1000.0
    for p in STATE_DIR.glob("kill_wait*"):
        shutil.rmtree(p)
    KS._ADAPTERS[sid] = lambda: {"closed": closes, "remaining": 0}
    reads()
    file(sid).write_text(json.dumps(own(sid, mode)))
    cfg = SL.load_strategy_config(sid)
    if not known:
        SL._LAST_MODE.clear()
    return cfg


def reads(bad=lambda n: False):
    READ.n, READ.bad = 0, bad


NEVER = lambda n: True                                                           # noqa: E731


def until(t):
    return lambda n: SEC[0] < t


def background():
    """The threads KILL has started run now, one after the other."""
    while THREADS:
        THREADS.pop(0)()


def refused(sid="SCALP_V1"):
    """Would an opening order of it be sent? The order gate every strategy goes through. -> "" or why not"""
    BT.LEDGER.clear()
    try:
        SE.guard_open(sid, "place_buy", (SYM,), {"qty": 65})
        return ""
    except BT.OpenRefused as e:
        return str(e)


def only_mode(was, now):
    """Is `now` the user's own settings, as the app read them before the fault, with nothing but the mode changed?"""
    return now == {**was, "trade_execution_mode": "PAPER"} and now.get("lots", 1) == 1 and (now.get("quantity") or {}).get("lots", 1) == 1


HOLDS = "is not on PAPER yet"
held = lambda sid="SCALP_V1": HOLDS in refused(sid)                              # noqa: E731  (the minute after any KILL has a refusal of its own)


def switch():
    print("The switch to PAPER, for each of the", len(ALL), "strategies")
    bad = {}
    for sid in ALL:
        for fails in (1, 4):
            was = fresh(sid)
            reads(lambda n, fails=fails: 2 <= n < 2 + fails)                     # (the first reading asks whether it is LIVE)
            r = KS.kill(sid)
            reads()
            if not (r["ok"] and r["mode_flipped"] and "mode_waits" not in r and only_mode(was, disk(sid)) and not THREADS and not PHONE and not held(sid)):
                bad[sid, fails] = (r, disk(sid).get("trade_execution_mode"), PHONE)
    check("TC-KEPT-0001", "the file cannot be read for an instant, once or four times in a row: read again, and only the mode is changed in the user's own settings", not bad, bad)
    bad = {}
    for sid in ALL:
        was, raw = fresh(sid), file(sid).read_bytes()
        reads(NEVER)
        r, why = KS.kill(sid), refused(sid)
        same = file(sid).read_bytes() == raw
        reads(until(SEC[0] + 42))
        n = len(THREADS)
        background()
        done = only_mode(was, disk(sid))
        reads()
        if not (r["ok"] and r["remaining"] == 0 and r["mode_flipped"] is False and r.get("mode_waits") is True and r["detail"][-1] == KS.PAPER_LATER and HOLDS in why
                and same and n == 1 and done and not held(sid) and not NOTE(sid).exists() and SL.load_strategy_config(sid)["trade_execution_mode"] == "PAPER"):
            bad[sid] = (r, why, same, n, done, refused(sid))
    check("TC-KEPT-0002", "it stays unreadable: closed, not one byte of the file is changed, no opening order is sent; as soon as it can be read, only the mode is changed", not bad, bad)

    fresh()
    reads(NEVER)
    KS.kill("SCALP_V1")
    a = ([b for b in BELL if "KILL" in b[1]], list(PHONE))
    reads(until(SEC[0] + 7200))
    LOG.clear()
    background()
    looked, looks = READ.n, [x for x in LOG if "HOLD" in x]
    check("TC-KEPT-0003", "two hours unreadable: said once on the bell and once on the phone, looked at every 5 seconds for half an hour and every 30 after it, nothing said meanwhile, and once when it is on PAPER",
          [s for s, _ in a[0]] == ["error", "warning"] and KS.PAPER_LATER in a[0][1][1] and [s for s, _ in a[1]] == ["warning"] and KS.PAPER_LATER in a[1][0][1]
          and [b for b in BELL if "KILL" in b[1]][2:] == [("info", "SCALP_V1 KILL: it was closed before, but its settings could not be read then. They can be read again: mode → PAPER.")]
          and [s for s, _ in PHONE] == ["warning", "info"] and 500 <= looked <= 620 and not looks, (a, BELL, PHONE, looked, looks))
    was = fresh(mode="PAPER_LIVE")
    reads(NEVER)
    r, why = KS.kill("SCALP_V1"), refused()
    reads()
    background()
    check("TC-KEPT-0004", "a strategy on LIVE and PAPER side by side: the same", r.get("mode_waits") and HOLDS in why and only_mode(was, disk("SCALP_V1")), (r, why))
    fresh()
    reads(NEVER)
    KS.kill("SCALP_V1")
    BT.LEDGER.clear()
    others = [s for s in ALL if s != "SCALP_V1" and ON.open_refused(s, None, lambda: True)]
    SEC[0] += 86400
    check("TC-KEPT-0005", "it holds as long as it takes, a day too, and only for this strategy", HOLDS in refused() and not others, (refused(), others))

    for name, text in (("cut off in the middle", '{"trade_execution_mode": "LIVE", "lots'), ("empty", ""), ("a list", "[]"), ("one word", '"LIVE"')):
        fresh()
        file("SCALP_V1").write_text(text)
        r, why = KS.kill("SCALP_V1"), refused()
        check("TC-KEPT-0006", f"the file is damaged ({name}): the same, it is left as it is", r.get("mode_waits") is True and r["ok"] and HOLDS in why and file("SCALP_V1").read_text() == text, (r, why, file("SCALP_V1").read_text()))


def meanwhile():
    print("While the switch waits")
    fresh()
    reads(NEVER)
    KS.kill("SCALP_V1")
    mine = {**own("SCALP_V1", "PAPER"), "my_note": "changed by hand"}
    file("SCALP_V1").write_text(json.dumps(mine))
    reads()
    n = len(PHONE)
    background()
    check("TC-KEPT-0007", "the user sets PAPER himself: his file is not touched, nothing more is said, the hold is over", disk("SCALP_V1") == mine and len(PHONE) == n and not held() and not NOTE("SCALP_V1").exists(), (PHONE, refused()))
    was = fresh()
    reads(NEVER)
    KS.kill("SCALP_V1")
    again = KS.kill("SCALP_V1")
    one, n = len(THREADS), len(PHONE)
    reads()
    third = KS.kill("SCALP_V1")
    background()
    check("TC-KEPT-0008", "KILL pressed again while it waits: the same answer and no second watcher; once it can be read, the next KILL switches it itself and the watcher has nothing left to do",
          again.get("mode_waits") is True and one == 1 and third["mode_flipped"] is True and "mode_waits" not in third and only_mode(was, disk("SCALP_V1")) and len(PHONE) == n and not held(), (again, one, third, PHONE))
    was = fresh()
    left = [2]

    def no_slot(sid, cfg):                                                       # the slot that the reading had is taken when the file is to be written
        if left[0]:
            left[0] -= 1
            raise OSError(errno.EMFILE, "Too many open files")
        SAVE(sid, cfg)
    KS.save_strategy_config = no_slot
    r = KS.kill("SCALP_V1")
    a = r["mode_flipped"] and only_mode(was, disk("SCALP_V1"))
    was, left[0] = fresh(), 6
    KS.save_strategy_config = no_slot
    r, why = KS.kill("SCALP_V1"), refused()
    background()
    check("TC-KEPT-0009", "it can be read and not be saved, no file slot is left: tried again, then it waits as well", a and r.get("mode_waits") is True and HOLDS in why and only_mode(was, disk("SCALP_V1")), (a, r, why))

    def full(sid, cfg):
        raise OSError(errno.ENOSPC, "No space left on device")
    fresh()
    KS.save_strategy_config = full
    r = KS.kill("SCALP_V1")
    check("TC-KEPT-0010", "a full disk (it can be read, it cannot be saved) is told as before: set PAPER in Settings", r["ok"] and not r["mode_flipped"] and "mode_waits" not in r and "MODE FLIP FAILED" in r["detail"][-1]
          and [s for s, _ in PHONE] == ["error"], (r, PHONE))
    was = fresh()
    reads(NEVER)
    KS.kill("SCALP_V1")
    reads()
    free = SEC[0] + 900
    KS.save_strategy_config = lambda sid, cfg: SAVE(sid, cfg) if SEC[0] >= free else full(sid, cfg)
    PHONE.clear()
    background()
    check("TC-KEPT-0011", "the disk is full when the settings can be read again: said once, tried again until it works, and no new real trade before that",
          [s for s, _ in PHONE] == ["error", "info"] and "opens no new LIVE trade before that" in PHONE[0][1] and only_mode(was, disk("SCALP_V1")) and not held(), PHONE)
    fresh()
    real, KS._spawn = KS._spawn, lambda fn: (_ for _ in ()).throw(RuntimeError("can't start new thread"))
    reads(NEVER)
    r = KS.kill("SCALP_V1")
    KS._spawn = real
    why, second = refused(), KS.kill("SCALP_V1")
    check("TC-KEPT-0012", "the computer has no thread left for it: it holds all the same, and the next KILL finds one", r.get("mode_waits") is True and HOLDS in why and second.get("mode_waits") and len(THREADS) == 1, (r, why, THREADS))


def restart():
    print("A restart of the app")
    was = fresh()
    reads(NEVER)
    KS.kill("SCALP_V1")
    note = NOTE("SCALP_V1")
    (note / ".DS_Store").write_text("Finder was here")
    env = {**os.environ, "KEPT_HOME": str(TMP)}
    p = subprocess.run([sys.executable, str(HERE), "child-restart"], env=env, capture_output=True, text=True, timeout=120)
    got = json.loads(p.stdout.strip().splitlines()[-1]) if p.returncode == 0 and p.stdout.strip() else p.stderr[-900:]
    check("TC-KEPT-0013", "a new process, the file still unreadable: no opening order of this strategy from the start of the app on, the others trade; readable: PAPER, only the mode is changed, said once, and the note is gone",
          isinstance(got, dict) and got["before"] == "" and HOLDS in got["held"] and got["other"] == "" and got["after"] == "" and got["phone"] == 1 and only_mode(was, disk("SCALP_V1")) and not note.exists(), got)
    src = (HERE.parents[1] / "api_server.py").read_text(encoding="utf-8")
    check("TC-KEPT-0013", "…the app asks for it before it starts any strategy", 0 < src.index("kill_switch.take_up()") < src.index("# STRATEGY INIT") < src.index('with _boot_guard("recover_trades")'))
    fresh()
    KS._hold_note = lambda sid: Path("/dev/null/no") / sid
    reads(NEVER)
    r = KS.kill("SCALP_V1")
    check("TC-KEPT-0014", "not even the note for a restart can be written: it holds in this run, and the message says what a restart would forget", HOLDS in refused() and r["detail"][-1] == KS.PAPER_LATER + KS.NOT_KEPT
          and PHONE[0][1].endswith("If the app is restarted before that, set it to PAPER in Settings."), (r, PHONE))


def note_goes():
    print("The note for a restart goes with the wait")
    bad, tree = {}, shutil.rmtree

    def no_slot(*a, **k):
        if not k.get("ignore_errors"):
            raise OSError(errno.EMFILE, "Too many open files")
    for how in ("one slot is free: enough for the settings, not to empty a folder", "the same, and Finder was there", "a try that works", "the disk is full in the end"):
        was = fresh()
        KS.shutil.rmtree = no_slot
        try:
            reads(NEVER if "slot" in how or "Finder" in how else lambda n: n == 2)
            if "disk" in how:
                KS.save_strategy_config = lambda sid, cfg: (_ for _ in ()).throw(OSError(errno.ENOSPC, "No space left on device"))
            seen = []
            real, KS._sleep = KS._sleep, lambda s: (seen.append(NOTE("SCALP_V1").is_dir()), pause(s))
            KS.kill("SCALP_V1")
            KS._sleep = real
            if "Finder" in how:
                (NOTE("SCALP_V1") / ".DS_Store").write_text("x")
            reads()
            background()
        finally:
            KS.shutil.rmtree = tree
        KS._HOLD.clear(), ON._HOLD.clear()                                       # the user trades LIVE again, and some day the app is started anew
        file("SCALP_V1").write_text(json.dumps(was))
        KS.take_up()
        background()
        if not seen or not all(seen) or NOTE("SCALP_V1").exists() or held() or disk("SCALP_V1")["trade_execution_mode"] != "LIVE":
            bad[how] = (seen, NOTE("SCALP_V1").exists(), held(), disk("SCALP_V1")["trade_execution_mode"])
    check("TC-KEPT-0027", "it is there from the first reading that fails (the app may be closed in the next second), and is gone once the strategy is on PAPER, however few file slots are left, and when the disk was full: a start of the app "
          "weeks later does not take the strategy off LIVE", not bad, bad)
    was = fresh()
    reads(NEVER)
    KS.kill("SCALP_V1")
    mode = KS._mode

    def other_kill(sid):
        """The watcher has just read "cannot be read"; before it goes on, another KILL can read the file, and switches."""
        KS._mode = mode
        reads()
        KS.kill(sid)
        return KS.UNREAD
    KS._mode = other_kill
    background()
    a = not NOTE("SCALP_V1").exists() and not held() and only_mode(was, disk("SCALP_V1")) and not THREADS
    was = fresh()
    reads(NEVER)
    KS.kill("SCALP_V1")
    first = THREADS.pop()
    reads()
    KS.kill("SCALP_V1")
    SL.save_strategy_config("SCALP_V1", was)
    reads(NEVER)
    KS.kill("SCALP_V1")
    reads()
    PHONE.clear()
    first(), background()
    b = ([s for s, _ in PHONE], held(), only_mode(was, disk("SCALP_V1")))
    check("TC-KEPT-0029", "another KILL switches it while the watcher looks: the note does not come back. KILL waits, a second one switches, the user sets LIVE, a third one waits: one watcher, and PAPER is said once", a and b == (["info"], False, True), (a, b))


def pressed():
    print("KILL pressed while the file cannot be read")
    closed = []

    def press(**k):
        sid = k.pop("sid", "SCALP_V1")
        book, way, blind = k.pop("book", False), k.pop("way", False), k.pop("blind", False)
        fresh(sid, **k)
        closed.clear()
        KS._ADAPTERS[sid] = lambda: (closed.append(sid), {"closed": 1, "remaining": 0})[1]
        if book:
            T.live(sid, SYM, "LONG", 100.0, int(T.CLOCK[0].timestamp()) - 60)
        real = KS._entry_on_way, SE._db_path
        if way:
            KS._entry_on_way = lambda s: s == sid
        if blind:
            SE._db_path = lambda: str(T.TMP / "not" / "there.db")
        reads(NEVER)
        e = KS.eligibility()[sid]
        r = KS.kill(sid)
        KS._entry_on_way, SE._db_path = real
        reads()
        return e, r, list(closed)
    bad = {}
    for sid in ALL:
        e, r, c = press(sid=sid)
        if not (e["eligible"] and e["mode"] == "LIVE" and c == [sid] and r["ok"] and r.get("mode_waits")):
            bad[sid] = (e, r, c)
    check("TC-KEPT-0015", "the settings said LIVE when they could be read last: the button stays, and KILL closes, for every strategy", not bad, bad)
    e, r, c = press(known=False, book=True)
    check("TC-KEPT-0016", "they have never been read since the start of the app, and the app has a real position of it: KILL closes", e["eligible"] and c == ["SCALP_V1"] and (r["remaining"] != 0 or r.get("mode_waits")), (e, r, c))
    e, r, c = press(known=False, way=True)
    check("TC-KEPT-0016", "…or a real order on its way", e["eligible"] and c, (e, r, c))
    e, r, c = press(known=False, blind=True)
    check("TC-KEPT-0016", "…or the trade book cannot be read either: nobody knows, so KILL may look", e["eligible"] and c, (e, r, c))
    bad = {}
    for sid in ALL:
        for mode in ("PAPER", "OFF"):
            e, r, c = press(sid=sid, mode=mode, blind=True)
            if e["eligible"] or c or r.get("error") != "NOT_LIVE" or r.get("mode") != mode:
                bad[sid, mode] = (e, r, c)
    check("TC-KEPT-0028", "PAPER or OFF at the last reading, and the trade book cannot be read either (no file slot left): refused as before, for every strategy. No paper trade is closed by it", not bad, bad)
    e, r, c = press(known=False)
    check("TC-KEPT-0017", "never read, and no real position or order: refused, nothing is sent, and it does not say PAPER", not e["eligible"] and not c and r == {"ok": False, "error": "NOT_LIVE", "strategy_id": "SCALP_V1", "mode": "UNKNOWN"}, (e, r, c))
    for mode in ("PAPER", "OFF"):
        e, r, c = press(mode=mode)
        check("TC-KEPT-0017", f"{mode} at the last reading, nothing open: refused as before", not e["eligible"] and not c and r["error"] == "NOT_LIVE" and r["mode"] == mode, (e, r, c))
    e, r, c = press(mode="PAPER", book=True)
    check("TC-KEPT-0018", "PAPER at the last reading, and a real position is still open: KILL closes it", e["eligible"] and c, (e, r, c))
    fresh("VET_V1", "PAPER", known=False)
    fresh(mode="LIVE")
    SL._BT_CONFIG_OVERRIDE.set({"SCALP_V1": {"trade_execution_mode": "PAPER"}})
    SL.load_strategy_config("SCALP_V1")
    SL._BT_CONFIG_OVERRIDE.set(None)
    SL.load_strategy_config("VET_V1")
    check("TC-KEPT-0019", "a backtest reads its own settings meanwhile: they are not taken for the real ones", SL.last_mode("SCALP_V1") == "LIVE" and SL.last_mode("VET_V1") == "PAPER" and SL.last_mode("IC_V2") == "", SL._LAST_MODE)
    fresh()
    file("SCALP_V1").unlink()
    r = KS.kill("SCALP_V1")
    check("TC-KEPT-0019", "no file at all is a first start, not a fault: PAPER, refused as before", r["error"] == "NOT_LIVE" and r["mode"] == "PAPER", r)


def watch():
    print("The watch after a KILL that did not get everything closed")
    def stuck(opens, bad):
        was = fresh()
        KS._ADAPTERS["SCALP_V1"] = lambda: {"closed": 0, "remaining": 1, "no_settle": True}
        KS._VERIFIERS["SCALP_V1"] = lambda: 1 if SEC[0] < opens else 0
        r = KS.kill("SCALP_V1")
        reads(bad)
        background()
        reads()
        return was, r
    was, r = stuck(1060, lambda n: n in (1, 3, 4))
    check("TC-KEPT-0020", "single readings fail while it waits for the last position: it goes on watching, and switches to PAPER when that is closed", r["ok"] is False and r["watching"] and only_mode(was, disk("SCALP_V1")) and BELL[-1] == ("info", "SCALP_V1: now flat — mode → PAPER"), (r, BELL))
    was, r = stuck(1060, until(2600))
    texts = [m for _, m in BELL]
    check("TC-KEPT-0021", "the file stays unreadable and the last position closes meanwhile: said, held, and on PAPER as soon as it can be read", only_mode(was, disk("SCALP_V1"))
          and texts[-2] == f"SCALP_V1 KILL: now flat. {KS.PAPER_LATER}" and texts[-1].endswith("mode → PAPER.") and [s for s, _ in PHONE] == ["error", "warning", "info"] and not held(), (BELL, PHONE))
    was, r = stuck(1e9, NEVER)
    check("TC-KEPT-0022", "it never gets closed, and the file is never readable: after 30 minutes the watch says so as before, and the file is untouched", "still not flat after 30 min" in PHONE[-1][1] and disk("SCALP_V1") == was and THREADS == [], PHONE)


class Sphinx:
    """What KILL asks of the manager of Sphinx, Beacon and Ember: it keeps a KILL in mind by itself (their real one: engine/snx_v1/test_sphinx_orders_chain.py)."""
    def __init__(self):
        self.killed, self.day_stats = None, {"exits": {}}
    open_left = live_left = lambda self: 0
    kill_waits = lambda self: ""                                                 # noqa: E731

    def kill_pressed(self, on=True):
        self.killed = SEC[0] if on else None


def like_sphinx():
    print("Sphinx, Beacon and Ember")
    real, runs = KS._runtime_mgr, {}
    KS._runtime_mgr = lambda module, attr="_MANAGER": runs.get(module)
    for sid, name in (("SNX_V1", "Sphinx"), ("BB_V3", "Beacon"), ("EMC_V1", "Ember")):
        was, m = fresh(sid), Sphinx()
        runs[KS._SNX_LIKE[sid]] = m
        reads(NEVER)
        r = KS.kill(sid)
        on = m.killed is not None
        n = len(PHONE)
        KS.now_flat(sid)                                                         # after a restart its own check comes here too
        quiet, still = len(PHONE) == n, m.killed is not None
        reads()
        background()
        check("TC-KEPT-0023", f"{name}: its manager keeps the KILL in mind until it is on PAPER, nothing is said twice, then it forgets it",
              r.get("mode_waits") is True and on and quiet and still and m.killed is None and only_mode(was, disk(sid)) and [s for s, _ in PHONE] == ["warning", "info"], (r, on, quiet, still, m.killed, PHONE))
        was = fresh(sid)
        runs[KS._SNX_LIKE[sid]] = m = Sphinx()
        KS._HOLD[sid] = True
        m.kill_pressed()
        KS.now_flat(sid)
        check("TC-KEPT-0024", "…and when its own check is the first to find the file readable, it switches, says so once, and the hold is over", only_mode(was, disk(sid)) and m.killed is None and sid not in KS._HOLD
              and [x for _, x in PHONE] == [f"{sid} KILL: it was closed before, but its settings could not be read then. They can be read again: mode → PAPER."], (PHONE, m.killed))
    KS._runtime_mgr = real


def everything():
    print("Close everything")
    AG = T.AG
    fresh()
    real, AG._page = AG._page, lambda m, *a, **k: None
    KS._ic_live_group_open = lambda sid: False
    reads(NEVER)
    AG.start_close_all("button")
    T.finish(20)
    rows = {r["id"]: r for r in AG.status()["job"]["rows"]}
    reads()
    AG._page = real
    row = rows.get("SCALP_V1") or {}
    check("TC-KEPT-0025", "\"Close everything\" takes a strategy along whose settings cannot be read and said LIVE before, and tells that PAPER follows, not that the user has to switch it", row.get("state") in ("closed", "nothing_open") and row.get("detail") == f"Flat. {KS.PAPER_LATER}" and "VET_V1" not in rows, rows)
    background()
    a, b = ({r["id"]: r for r in AG.status()["job"]["rows"]}["SCALP_V1"] for _ in range(2))
    check("TC-KEPT-0033", "…and once it is on PAPER, its line no longer says that it waits", a["detail"] == b["detail"] == "Flat. It is not LIVE any more." and a["state"] == row["state"], (a, b))


def real_fault():
    print("The real fault: no file slots left (6 Jul 2026)")
    was = fresh()
    p = subprocess.run([sys.executable, str(HERE), "child-emfile"], env={**os.environ, "KEPT_HOME": str(TMP)}, capture_output=True, text=True, timeout=120)
    got = json.loads(p.stdout.strip().splitlines()[-1]) if p.returncode == 0 and p.stdout.strip() else p.stderr[-900:]
    check("TC-KEPT-0026", "KILL closes, the file keeps every byte, the note for a restart is there, no opening order; with slots again: PAPER, the user's own settings", isinstance(got, dict) and got["errno"] == errno.EMFILE and got["waits"] is True
          and got["same"] and got["note"] and HOLDS in got["held"] and HOLDS not in got["after"] and only_mode(was, disk("SCALP_V1")) and not NOTE("SCALP_V1").exists(), got)


def child(what):
    """In a process of its own, with real threads and the real clock."""
    KS.WATCH_POLL, out = 0.1, {}
    T.fresh()
    if what == "child-restart":
        reads(NEVER)
        out["before"] = refused()
        KS.take_up()
        out["held"], out["other"] = refused(), refused("VET_V1")
        reads()
    else:
        import resource
        KS._ADAPTERS["SCALP_V1"] = lambda: {"closed": 1, "remaining": 0}
        KS.FLIP_PAUSE = 0.01
        SL.load_strategy_config("SCALP_V1")
        raw = file("SCALP_V1").read_bytes()
        resource.setrlimit(resource.RLIMIT_NOFILE, (128, resource.getrlimit(resource.RLIMIT_NOFILE)[1]))
        full = []
        try:
            while True:
                full.append(os.open(os.devnull, os.O_RDONLY))
        except OSError as e:
            out["errno"] = e.errno
        r = KS.kill("SCALP_V1")
        out.update(waits=r.get("mode_waits"), note=NOTE("SCALP_V1").is_dir(), held=refused())
        time.sleep(0.4)
        for fd in full:
            os.close(fd)
        out["same"] = True if file("SCALP_V1").read_bytes() == raw or disk("SCALP_V1")["my_note"] == "mine" else False
    t0 = time.monotonic()
    while "SCALP_V1" in KS._HOLD and time.monotonic() - t0 < 30:
        time.sleep(0.05)
    out.update(after=refused(), phone=len(PHONE))
    print(json.dumps(out))


if __name__ == "__main__":
    if CHILD:
        child(CHILD)
        sys.exit(0)
    for part in (switch, meanwhile, restart, note_goes, pressed, watch, like_sphinx, everything, real_fault):
        part()
    print("ALL PASSED" if not FAILS else f"FAILED: {sorted(set(FAILS))}")
    sys.exit(1 if FAILS else 0)
