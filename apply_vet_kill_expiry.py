#!/usr/bin/env python3
# apply_vet_kill_expiry.py — fence VET_KILL_EXPIRY_20261223 (DEF-239, TD-326)
# 23 Dec 2026, Dhivakar's VPS, LIVE: Velvet skipped its 09:20 PE entry. The KILL of 22 Dec 14:03 (25350PE, on its own
# expiry day) had left a block on PE "until the trend changes", with no end date; the trend turned at 11:05.
# The block (DEF-097, 23 Nov) stands in for the trade Velvet would still be carrying. It now ends with that trade.
#   1. vet_manager.py: a KILL saves the killed option's expiry day (the kill day, when Velvet squares off daily) with the
#      block. After that day the next signal is traded. Before it nothing changes: the same side waits for a trend change.
#   2. vet_selection_loop.py: a blocked entry raises one alert a day (Telegram when LIVE), so it is not only in the log.
# A block saved by an older version has no date and waits for the trend change, as before.
# Tests: engine/vet/test_vet_manager.py TC-VET-0423..0427; the Velvet and kill-switch suites run as well.
# Run: python3 apply_vet_kill_expiry.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "VET_KILL_EXPIRY_20261223"
PARENTS = {"backend/app/engine/vet/vet_manager.py": "VET_MIN_PREMIUM_20261222",
           "backend/app/engine/vet/vet_selection_loop.py": "VET_MIN_PREMIUM_20261222",
           "backend/app/engine/vet/test_vet_manager.py": "VET_KILL_BLOCK_20261123"}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_vet_kill_expiry.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["backend/app/engine/vet", "backend/app/execution/test_kill_switch.py"]
EDITS = {
 'backend/app/engine/vet/vet_manager.py': [('        self.kill_block_side: Optional[str] = None\n        self.kill_block_path: Optional[str] = None\n', '        self.kill_block_side: Optional[str] = None\n        self.kill_block_path: Optional[str] = None\n        self.kill_block_until: Optional[str] = None   # ── VET_KILL_EXPIRY_20261223 ── last day the killed trade could have run\n'), ('        side = self.pos["side"] if self.pos else None      # ── VET_KILL_BLOCK_20261123 ──\n        ts = ts or now_ts()\n        out = self.close_position(R_KILL, ts=ts)\n        if side:\n            self.set_kill_block(side, ts)\n        return out\n', '        side = self.pos["side"] if self.pos else None      # ── VET_KILL_BLOCK_20261123 ──\n        ts = ts or now_ts()\n        # ── VET_KILL_EXPIRY_20261223 ── how long the trade could still have run\n        if side and self.cfg.get("eod_square", True):\n            until = self._ist_day(ts)\n        else:\n            until = str(((self.pos or {}).get("main") or {}).get("expiry") or "")[:10] or None\n        out = self.close_position(R_KILL, ts=ts)\n        if side:\n            self.set_kill_block(side, ts, until)\n        return out\n'), ('    # mode and across days. A trend change while the app is closed is not\n    # seen: the first bar the app sees on another side clears it.\n    def set_kill_block(self, side: str, ts: Optional[int] = None) -> None:\n        self.kill_block_side = side\n        self._save_kill_block(ts)\n        write_audit_log(f"[VET][KILL_BLOCK] set: no new {side} entry until "\n                        f"the trend changes")\n', '    # mode and across days. A trend change while the app is closed is not\n    # seen: the first bar the app sees on another side clears it.\n    # ── VET_KILL_EXPIRY_20261223 ── (DEF-239) the block stands in for the trade\n    # VET would still be carrying, so it ends with that trade: after the killed\n    # option\'s expiry day (or the kill day, when VET squares off daily) VET\n    # would have been flat and entered anew. 22 Dec: 25350PE killed on its own\n    # expiry day; on 23 Dec LIVE skipped the 09:20 PE entry it owed. A block\n    # saved without a date (older version) waits for the trend change only.\n    @staticmethod\n    def _ist_day(ts: int) -> str:\n        from datetime import datetime, timedelta, timezone\n        return datetime.fromtimestamp(int(ts), timezone(timedelta(hours=5, minutes=30))).date().isoformat()\n\n    def kill_block_text(self) -> str:\n        return "until the trend changes" + (\n            f" or {self.kill_block_until} has passed" if self.kill_block_until else "")\n\n    def set_kill_block(self, side: str, ts: Optional[int] = None,\n                       until: Optional[str] = None) -> None:\n        self.kill_block_side = side\n        self.kill_block_until = until\n        self._save_kill_block(ts)\n        write_audit_log(f"[VET][KILL_BLOCK] set: no new {side} entry "\n                        f"{self.kill_block_text()}")\n'), ('                json.dump({"side": self.kill_block_side,\n                           "since_ts": int(ts or now_ts())}, f)\n', '                json.dump({"side": self.kill_block_side,\n                           "since_ts": int(ts or now_ts()),\n                           "until": self.kill_block_until}, f)   # ── VET_KILL_EXPIRY_20261223 ──\n'), ('            with open(p, encoding="utf-8") as f:\n                side = str((json.load(f) or {}).get("side") or "").upper()\n', '            with open(p, encoding="utf-8") as f:\n                saved = json.load(f) or {}\n            side = str(saved.get("side") or "").upper()\n'), ('            self.kill_block_side = side\n            write_audit_log(f"[VET][KILL_BLOCK] restored: no new {side} entry "\n                            f"until the trend changes (killed earlier)")\n', '            self.kill_block_side = side\n            self.kill_block_until = str(saved.get("until") or "")[:10] or None   # ── VET_KILL_EXPIRY_20261223 ──\n            write_audit_log(f"[VET][KILL_BLOCK] restored: no new {side} entry "\n                            f"{self.kill_block_text()} (killed earlier)")\n'), ('        want = decision.get("side") if decision.get("action") == ENTER else None\n        if want == blocked:\n            return False\n        write_audit_log(f"[VET][KILL_BLOCK] trend changed (now "\n                        f"{want or \'neutral\'}) — block on {blocked} cleared")\n        self.kill_block_side = None\n', '        want = decision.get("side") if decision.get("action") == ENTER else None\n        # ── VET_KILL_EXPIRY_20261223 ──\n        over = bool(self.kill_block_until and decision.get("bar_ts")\n                    and self._ist_day(decision["bar_ts"]) > self.kill_block_until)\n        if want == blocked and not over:\n            return False\n        write_audit_log(f"[VET][KILL_BLOCK] " + (\n            f"the killed trade would have ended by {self.kill_block_until}" if over\n            else f"trend changed (now {want or \'neutral\'})") + f" — block on {blocked} cleared")\n        self.kill_block_side = self.kill_block_until = None\n')],
 'backend/app/engine/vet/vet_selection_loop.py': [('             "kill_blocked": 0}   # ── VET_KILL_BLOCK_20261123 ──\n', '             "kill_blocked": 0,   # ── VET_KILL_BLOCK_20261123 ──\n             "kill_told": None}   # ── VET_KILL_EXPIRY_20261223 ──\n'), ('                            f"blocked — trend unchanged since the KILL")\n            return\n        action = decision.get("action", HOLD)\n', '                            f"blocked — trend unchanged since the KILL")\n            # ── VET_KILL_EXPIRY_20261223 ── say it once a day and book: on\n            # 23 Dec only the log knew why a LIVE Velvet did not trade\n            if state["kill_told"] != manager.mode:\n                state["kill_told"] = manager.mode\n                _alert(f"VET_V1 is not taking the {decision.get(\'side\')} trade: it was killed on that side, "\n                       f"so it waits {manager.kill_block_text()}.", "warning")\n            return\n        action = decision.get("action", HOLD)\n')],
 'backend/app/engine/vet/test_vet_manager.py': [('print("\\n── 9. Settings mode followed at each entry', '# ── VET_KILL_EXPIRY_20261223 (DEF-239) ── the block ends with the killed trade\nfrom datetime import datetime as _dt, timezone as _tz, timedelta as _td\n\n\ndef _at(s):\n    return int(_dt.fromisoformat(s).replace(tzinfo=_tz(_td(hours=5, minutes=30))).timestamp())\n\n\ndef _killed(name, at, **cfg):\n    """A PE killed at `at` (chain expiry 2026-08-27), then the next process\'s manager."""\n    p = os.path.join(tmpdir, "state", name + ".json")\n    a = mk({"leg_action": "SELL", **cfg}, db=os.path.join(tmpdir, name + ".db"))\n    a.kill_block_path = p\n    a.open_position("PE", ts=_at(at) - 300, bar_ts=_at(at) - 300, condition=1)\n    a.kill(ts=_at(at))\n    b = mk({"leg_action": "SELL", **cfg}, db=os.path.join(tmpdir, name + ".db"))\n    b.kill_block_path = p\n    b.load_kill_block()\n    return b, p\n\n\ndef _pe(at):\n    return {"action": ENTER, "side": "PE", "bar_ts": _at(at), "condition": 1}\n\n\nkx, kp = _killed("kx", "2026-08-27T14:03:16", eod_square=False)\nchk("TC-VET-0423 killed on its expiry day: no PE again that day",\n    kx.kill_block_until == "2026-08-27" and kx.kill_gate(_pe("2026-08-27T14:25:00")) is False)\nchk("TC-VET-0423 ...and the next morning, same trend, the PE entry is taken and the file is gone",\n    kx.kill_gate(_pe("2026-08-28T09:15:00")) is True and kx.kill_block_side is None and not os.path.exists(kp)\n    and kx.open_position("PE", ts=_at("2026-08-28T09:20:00"), bar_ts=_at("2026-08-28T09:15:00"), condition=1) is not None)\nkc, _ = _killed("kc", "2026-08-21T15:10:00", eod_square=False)\nchk("TC-VET-0424 killed on Friday with days left (20 Nov): Monday, same trend, still no entry",\n    kc.kill_gate(_pe("2026-08-24T09:15:00")) is False\n    and kc.open_position("PE", ts=_at("2026-08-24T09:20:00"), bar_ts=_at("2026-08-24T09:15:00"), condition=1) is None)\nchk("TC-VET-0424 ...still none on the expiry day, and free the day after",\n    kc.kill_gate(_pe("2026-08-27T14:25:00")) is False and kc.kill_gate(_pe("2026-08-28T09:15:00")) is True)\nkd, _ = _killed("kd", "2026-08-24T11:00:00", eod_square=True)\nchk("TC-VET-0425 with daily square-off the block ends with the kill day",\n    kd.kill_gate(_pe("2026-08-24T11:05:00")) is False and kd.kill_gate(_pe("2026-08-25T09:15:00")) is True)\nko = mk({"leg_action": "SELL"}, db=os.path.join(tmpdir, "ko.db"))\nko.kill_block_path = os.path.join(tmpdir, "state", "ko.json")\nwith open(ko.kill_block_path, "w") as _f:\n    _f.write(\'{"side": "PE", "since_ts": 1}\')\nko.load_kill_block()\nchk("TC-VET-0426 a block saved by an older version (no date) waits for the trend change, as before",\n    ko.kill_block_side == "PE" and ko.kill_block_until is None and ko.kill_gate(_pe("2026-12-23T09:15:00")) is False)\n_i_told = _loop.find(\'if state["kill_told"] != manager.mode:\')\nchk("TC-VET-0427 loop: a blocked entry raises one alert per day and book, before returning",\n    0 < _i_gate < _i_told < _i_act and "manager.kill_block_text()" in _loop[_i_told:_i_told + 420])\n\nprint("\\n── 9. Settings mode followed at each entry')],
}
NEW = {}
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s): open(p, "w", encoding="utf-8").write(s)
def repo_map():
    for gen, a_ in (("scripts/gen_repo_map.py", []), ("scripts/regression/master_suite.py", ["refresh"])):
        g = os.path.join(repo, gen)
        if os.path.exists(g):
            r = subprocess.run([sys.executable, g] + a_, cwd=repo, capture_output=True, text=True)
            if r.returncode: print(f"  !! {gen} {' '.join(a_)} failed - pre-commit will refresh it")
def applied(cur, rel): return all(nw in cur for _, nw in EDITS[rel])
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if not os.path.exists(p): continue
            cur, bak = rd(p), p + ".bak-" + FENCE
            if not applied(cur, rel):
                if os.path.exists(bak): print("  not applied here, backup left:", os.path.relpath(bak, repo))
                continue
            back = cur                     # take out exactly what was put in: a later edit elsewhere in the file stays
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw, old)
            wr(p, back); n += 1
            if os.path.exists(bak): os.remove(bak)
    for rel, body in NEW.items():
        for p in copies(rel):
            if not os.path.exists(p): continue
            if rd(p) != body: print("  changed since apply, left as is:", os.path.relpath(p, repo)); continue
            os.remove(p); n += 1
            d = os.path.dirname(p)
            if os.path.isdir(os.path.join(d, "__pycache__")) and not [x for x in os.listdir(d) if x != "__pycache__"]:
                shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
            if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
plan = []
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{os.path.relpath(p, repo)} missing")
        cur = rd(p)
        if applied(cur, rel): print("  already applied:", os.path.relpath(p, repo)); continue
        if FENCE in cur: die(f"{os.path.relpath(p, repo)} carries {FENCE} but not this change: half applied or edited; --rollback first")
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old) != 1: die(f"{os.path.relpath(p, repo)}: expected 1 match, found {new.count(old)}: {old[:80]!r}")
            new = new.replace(old, nw)
        plan.append((p, cur, new))
for rel, body in NEW.items():
    for p in copies(rel):
        if os.path.exists(p) and rd(p) == body: print("  already applied:", os.path.relpath(p, repo)); continue
        if os.path.exists(p): die(f"{os.path.relpath(p, repo)} exists with other content")
        plan.append((p, None, body))
if not plan: print("ok already applied"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [os.path.relpath(p, repo) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
def _term(*_): raise KeyboardInterrupt   # a kill (SIGTERM) restores like Ctrl-C
signal.signal(signal.SIGTERM, _term)
done, made = [], []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    for d in reversed(made):
        shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
        if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map()
try:
    for p, cur, new in plan:
        d = os.path.dirname(p)
        if not os.path.isdir(d): os.makedirs(d); made.append(d)
        if cur is not None: wr(p + ".bak-" + FENCE, cur)
        done.append((p, cur)); wr(p, new)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="vet_kill_expiry_")
    env = dict(os.environ, HOME=home, TMPDIR=home)
    try:
        r = subprocess.run([sys.executable, rs] + TESTS, cwd=repo, env=env, capture_output=True, text=True)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode or "No such file" in r.stdout:
        print(r.stdout[-3000:])
        undo(); die("suites failed - restored")
print(f"ok {FENCE} applied. A KILL blocks re-entry only while the killed trade could still have run. Commit the changed files and this script.")
