#!/usr/bin/env python3
# backend/app/license/test_override_unread.py — ── SETTINGS_KEPT_20270102 ── (TD-455; DEF-466, DEF-477) TC-KEPT-0080…0089, 0091
#
# The licence changes a strategy's settings (force to PAPER, a new value) while the settings file cannot be read or saved: nothing is saved, and the next pass does it, in the
# user's own settings. The app's own loader and the real pass of the licence on real files, for every strategy. Throw-away HOME, no network, no licence server.
#
#   python3 backend/app/license/test_override_unread.py
import json
import os
import resource
import shutil
import sys
import tempfile
import types
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="override_unread_"))
os.environ["HOME"] = os.environ["USERPROFILE"] = str(TMP)
for _v in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR"):
    os.environ.pop(_v, None)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import app.config.strategy_loader as SL                                          # noqa: E402
import app.license.config_override_applier as A                                  # noqa: E402
from app.license import license_state as L                                       # noqa: E402

assert str(SL.STRATEGY_DIR).startswith(str(TMP)) and str(A.STATE_FILE).startswith(str(TMP)), (SL.STRATEGY_DIR, A.STATE_FILE)        # (never the real ones: DEF-113)
FAILS, LOG, READ = [], [], types.SimpleNamespace(bad=lambda sid: False)
SIDS, SAVE, STATE = sorted(SL.DEFAULT_STRATEGY_CONFIGS), SL.save_strategy_config, A.STATE_FILE
full = lambda e=28: OSError(e, os.strerror(e))                                   # noqa: E731


def check(tc, name, ok, note=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {tc} {name}" + (f"  — {str(note)[:1100]}" if note and not ok else ""), flush=True)
    if not ok:
        FAILS.append(tc)


class File(type(Path())):
    def open(self, *a, **k):
        if READ.bad(self.stem):
            raise full(24)
        return super().open(*a, **k)


SL._get_strategy_path = lambda sid: File(SL.STRATEGY_DIR / f"{sid}.json")
L.is_usable, L.ui_level, L.license_allows_strategy = (lambda: True), (lambda: "standard"), (lambda sid: True)
A.write_audit_log = LOG.append
raw = lambda sid: (SL.STRATEGY_DIR / f"{sid}.json").read_bytes()                 # noqa: E731
state = lambda: json.loads(STATE.read_text()) if STATE.exists() else {}          # noqa: E731


def mine(sid, mode="LIVE", **cfg):
    """The user's own settings: on LIVE with 1 lot."""
    c = {**SL.DEFAULT_STRATEGY_CONFIGS[sid], "trade_execution_mode": mode}
    for path in A._owned_lots_paths(sid):
        if A._path_get(c, path) is not None:
            c = json.loads(json.dumps(c))
            A._path_set(c, path, 1)
    c.update(cfg)
    (SL.STRATEGY_DIR / f"{sid}.json").write_text(json.dumps(c))
    return SL.load_strategy_config(sid)


def licence(live=True, **overrides):
    """One pass of the licence with these changes in it."""
    L.ENTITLEMENTS = {"config_overrides": overrides, "live_trading": live}
    A.apply_config_overrides()


def fresh():
    READ.bad, SL.save_strategy_config, A.STATE_FILE = (lambda sid: False), SAVE, STATE
    STATE.unlink(missing_ok=True)
    LOG.clear()


PAPER, never = {"trade_execution_mode": "PAPER"}, lambda sid: False


def part_all():
    print(f"The licence sets a strategy to PAPER or OFF, for each of the {len(SIDS)} strategies")
    wrong = []
    for sid in SIDS:
        for patch in (PAPER, {"trade_execution_mode": "OFF"}):
            fresh()
            was, kept = mine(sid), raw(sid)
            READ.bad = lambda s: True
            for _ in range(20):
                licence(**{sid: patch})
            a = (raw(sid) == kept, state().get("pending"), state().get("applied_strategies"))
            READ.bad = never
            licence(**{sid: patch})
            now = SL.load_strategy_config(sid)
            licence(**{sid: patch})
            if a != (True, [sid], []) or now != {**was, **patch} or "pending" in state() or sum("applied override keys" in x for x in LOG) != 1:
                wrong.append((sid, patch, a, {k: (was.get(k), now.get(k)) for k in set(was) | set(now) if was.get(k) != now.get(k)}, state()))
    check("TC-KEPT-0080", "its settings cannot be read at twenty passes: not one byte of the file is changed, and the change is noted as still to do; the next pass that can read them changes the mode and nothing else (the user's lot stays 1), once",
          not wrong, wrong[:3])


def part_two():
    print("Two strategies in one licence")
    fresh()
    mine("VET_V1"), mine("SNX_V1")
    READ.bad = lambda s: s == "SNX_V1"
    both = {"VET_V1": {"trade_execution_mode": "PAPER", "premium_min": 40}, "SNX_V1": PAPER}
    licence(**both)
    a = (SL.load_strategy_config("VET_V1")["trade_execution_mode"], state()["applied_strategies"], state().get("pending"))
    mine("VET_V1", "LIVE", premium_min=55)                                       # the user changes the first one again by hand
    b_was = raw("VET_V1")
    licence(**both)
    READ.bad = never
    licence(**both)
    b = (raw("VET_V1") == b_was, SL.load_strategy_config("SNX_V1")["trade_execution_mode"], state()["applied_strategies"], state().get("pending"))
    check("TC-KEPT-0081", "the one that can be read is changed at once. The next passes do only the other one: what the user has changed by hand since stays", a == ("PAPER", ["VET_V1"], ["SNX_V1"]) and b == (True, "PAPER", ["SNX_V1"], None), (a, b))
    fresh()
    was = mine("BB_V3")
    kept = raw("BB_V3")
    SL.save_strategy_config = lambda sid, cfg: (_ for _ in ()).throw(full())
    licence(BB_V3=PAPER)
    a = (raw("BB_V3") == kept, state().get("pending"))
    SL.save_strategy_config = SAVE
    licence(BB_V3=PAPER)
    check("TC-KEPT-0082", "it can be read and not be saved (the disk is full): the same, done at the next pass", a == (True, ["BB_V3"]) and SL.load_strategy_config("BB_V3") == {**was, **PAPER} and "pending" not in state(), (a, state()))


def part_changed():
    print("The licence changes while something is still to do")
    got = {}
    for what, later in (("another value", {"VET_V1": {"premium_min": 45}}), ("withdrawn", {}), ("another strategy", {"EMC_V1": PAPER})):
        fresh()
        was = mine("VET_V1", premium_min=30)
        mine("EMC_V1")
        READ.bad = lambda s: s == "VET_V1"
        licence(VET_V1={"trade_execution_mode": "PAPER", "premium_min": 60})
        READ.bad = never
        licence(**later)
        licence(**later)
        now = SL.load_strategy_config("VET_V1")
        got[what] = ({k: now[k] for k in now if now[k] != was[k]}, state().get("pending"))
    check("TC-KEPT-0083", "what counts is the licence of the moment: a new value instead of the old one; withdrawn, or only another strategy in it: nothing is done any more", got == {"another value": ({"premium_min": 45}, None), "withdrawn": ({}, None), "another strategy": ({}, None)}, got)
    fresh()
    was = mine("VET_V1")
    licence(VET_V1=PAPER)
    mine("VET_V1", "LIVE", premium_min=55)                                       # set to LIVE again by the user, which the licence allows
    kept = raw("VET_V1")

    class NoState(type(Path())):
        def open(self, *a, **k):
            raise full(24)
    A.STATE_FILE = NoState(STATE)
    licence(VET_V1=PAPER)
    A.STATE_FILE = STATE
    a = raw("VET_V1") == kept
    licence(VET_V1=PAPER)
    check("TC-KEPT-0084", "the licence's own note of what it has done cannot be read: the pass does nothing. (Before: everything was done again, over what the user had changed since)", a and raw("VET_V1") == kept and any("nothing is done" in x for x in LOG), (a, LOG[-3:]))


def part_rules():
    print("What stays as it was")
    fresh()
    was, seven, eight = mine("VET_V1", "PAPER"), {"quantity": {"lots": 7}}, {"quantity": {"lots": 8}}
    READ.bad = lambda s: True
    licence(live=False, VET_V1={"trade_execution_mode": "LIVE", **seven})
    READ.bad = never
    licence(live=False, VET_V1={"trade_execution_mode": "LIVE", **seven})
    a = SL.load_strategy_config("VET_V1") == was
    licence(live=True, VET_V1={"trade_execution_mode": "LIVE", **eight})
    b = SL.load_strategy_config("VET_V1") == {**was, "trade_execution_mode": "LIVE"}
    wrong = []
    for sid in SIDS:
        for live in ("LIVE", "PAPER_LIVE"):
            fresh()
            mine(sid)
            new = {"trade_execution_mode": live, "my_test": 5, **({"edition": "F"} if sid == "EMC_V1" else {})}
            READ.bad = lambda s: True
            licence(**{sid: new})
            READ.bad = never
            was = mine(sid, "PAPER")                                             # a KILL, or the user himself
            licence(**{sid: new})
            now = SL.load_strategy_config(sid)
            if now["trade_execution_mode"] != "PAPER" or state().get("pending") or (sid != "EMC_V1" and now != {**was, "my_test": 5}):
                wrong.append((sid, live, now.get("trade_execution_mode"), state()))
    check("TC-KEPT-0091", "the licence sets LIVE while the settings cannot be read, and a KILL or the user sets PAPER before its next pass: it stays on PAPER, the rest of the change is made, and nothing waits any more", not wrong, wrong)
    check("TC-KEPT-0085", "after the wait the same rules: LIVE only with a licence for it, and the lots are the user's", a and b, (a, b))
    fresh()
    mine("VET_V1")
    L.license_allows_strategy, READ.bad = (lambda sid: False), (lambda s: True)
    licence(VET_V1=PAPER)
    a = state().get("pending")
    L.license_allows_strategy, L.ui_level = (lambda sid: True), (lambda: "admin")
    STATE.unlink()
    licence(VET_V1=PAPER)
    b = STATE.exists()
    L.ui_level = lambda: "standard"
    licence(VET_V1="PAPER", TMA_V2={}, NOPE={"x": 1})
    check("TC-KEPT-0086", "a strategy that is not in the licence is not waited for; an admin's computer is never touched; an entry without a change in it does nothing", a is None and not b and "VET_V1" not in (state().get("pending") or []) and "TMA_V2" not in (state().get("pending") or []), (a, b, state()))


def part_damaged():
    print("A damaged file, and the real fault")
    wrong = []
    for what, text in (("cut off in the middle", None), ("empty", ""), ("a list", "[1, 2]"), ("one word", '"PAPER"')):
        fresh()
        mine("SNX_V1")
        p = SL.STRATEGY_DIR / "SNX_V1.json"
        p.write_text(p.read_text()[:60] if text is None else text)
        kept = raw("SNX_V1")
        licence(SNX_V1=PAPER)
        a = (raw("SNX_V1") == kept, state().get("pending"))
        was = mine("SNX_V1")                                                     # the user saves his settings again
        licence(SNX_V1=PAPER)
        if a != (True, ["SNX_V1"]) or SL.load_strategy_config("SNX_V1") != {**was, **PAPER}:
            wrong.append((what, a, state()))
    check("TC-KEPT-0087", "the file is damaged (cut off, empty, a list, one word): it is left as it is, and the change comes when the user has saved his settings again", not wrong, wrong)
    fresh()
    (SL.STRATEGY_DIR / "SNX_V1.json").unlink()
    licence(SNX_V1={"lots": 3, "evening_on": False})
    now = SL.load_strategy_config("SNX_V1")
    check("TC-KEPT-0088", "no file at all is a first start, not a fault: the built-in settings with the change, as before", now["evening_on"] is False and now["lots"] == SL.DEFAULT_STRATEGY_CONFIGS["SNX_V1"]["lots"] and "pending" not in state(), (now.get("evening_on"), now.get("lots"), state()))
    fresh()
    SL._get_strategy_path = lambda sid: SL.STRATEGY_DIR / f"{sid}.json"          # no pretended fault: the computer really has no open file left
    was = mine("TMA_V2")
    kept = raw("TMA_V2")
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    held = []
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (120, hard))
        try:
            while True:
                held.append(os.open(os.devnull, os.O_RDONLY))
        except OSError:
            pass
        try:
            licence(TMA_V2=PAPER)
            how = "came back"
        except Exception as e:
            how = repr(e)
    finally:
        for h in held:
            os.close(h)
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
    a = raw("TMA_V2") == kept
    licence(TMA_V2=PAPER)
    check("TC-KEPT-0089", "the computer really has no open file left (6 Jul 2026): the file keeps every byte; the next pass changes the mode and nothing else", a and SL.load_strategy_config("TMA_V2") == {**was, **PAPER} and "pending" not in state(), (a, how, state()))


if __name__ == "__main__":
    SL.STRATEGY_DIR.mkdir(parents=True, exist_ok=True)
    try:
        for part in (part_all, part_two, part_changed, part_rules, part_damaged):
            part()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"\n{'FAILED: ' + ', '.join(sorted(set(FAILS))) if FAILS else 'all passed'}")
    sys.exit(1 if FAILS else 0)
