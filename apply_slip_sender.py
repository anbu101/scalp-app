#!/usr/bin/env python3
# apply_slip_sender.py — fence SLIP_SENDER_20261229 (TD-425; DEF-411, DEF-412)
# 29 Dec 2026: the slippage report of the evening and of the week. 1) Only the Mac whose ~/.scalp-app/trust/settings.json says
# "sender": true sends it; every other admin's Mac works it out for its own Trust page and sends nothing. 2) Its second line names the
# machine that traded, it says that all days are taken together, and a strategy without a trade on the last day says when its last one was.
# 3) A report the app did not get to send because it was restarted goes out at the next try of the same evening.
# No figure and no order code changes.
# Run: python3 apply_slip_sender.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = 'SLIP_SENDER_20261229'
PARENTS = {'backend/app/trust/trust_words.py': 'SLIP_WORDS_20261229', 'backend/app/trust/trust_job.py': 'SLIP_REPORT_20261229'}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_slip_sender.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['backend/app/trust/test_trust_plain.py', 'backend/app/trust/test_trust_bridge.py', 'backend/app/trust/test_trust_view.py', 'backend/app/trust/test_trust_widen.py', 'backend/app/event_bus/test_alert_words.py']
EDITS = {
    'backend/app/trust/test_trust_bridge.py': [
        ('TJ._notify = lambda text: sent.append(text)\nTJ._recorder = lambda: REC\n',
         'TJ._notify = lambda text: sent.append(text)\nSET = TM.settings_path()\nSET.parent.mkdir(parents=True, exist_ok=True)\nSET.write_text(json.dumps({"sender": True}))               # ── SLIP_SENDER_20261229 ──\nTJ._recorder = lambda: REC\n'),
        ('check("TC-TRUST-0077", "the report names the strategy, the slippage of an order and the result of a day, never the machine",\n      "VPS test" not in sent[0] and "Timberwolf" in sent[0] and "Slippage per order: ₹23. Our limit is ₹32, so ₹9 under it" in sent[0] and "Result of a day: " in sent[0], sent[0])\n',
         'check("TC-TRUST-0077", "the report names the strategy, the slippage of an order and the result of a day, and on which machine the trades were",\n      "\\nReal-money trades on: VPS test\\n" in sent[0] and "Timberwolf" in sent[0] and "Slippage per order: ₹23. Our limit is ₹32, so ₹9 under it" in sent[0] and "Result of a day: " in sent[0], sent[0])\n'),
        ('TJ._notify = lambda text: sent.append(text)\nmeta_f.write_text(json.dumps({"id": SRC, "label": "VPS test", "latest_at": MIRROR_AT}))\n',
         'TJ._notify = lambda text: sent.append(text)\n# ── SLIP_SENDER_20261229 ── one Mac sends; a restart in between\ndel sent[1:]\nfor i, cfg in enumerate(({}, {"sender": False}, {"sender": True, "telegram": False})):\n    SET.write_text(json.dumps(cfg))\n    meta_f.write_text(json.dumps({"id": SRC, "label": "VPS test", "latest_at": MIRROR_AT + 180 + i}))\n    r = TJ.run(now=NOW + 4300 + i, replay=stub_replay)\n    check("TC-TRUST-0131", f"a Mac that is not the sender ({cfg}) works the report out and sends nothing",\n          r["state"] == "ok" and len(sent) == 1 and TS.last_run(SRC)["mirror_at"] == MIRROR_AT + 180 + i, (r, len(sent)))\nSET.write_text(json.dumps({"sender": True}))\nmeta_f.write_text(json.dumps({"id": SRC, "label": "VPS test", "latest_at": MIRROR_AT + 200}))\n\n\ndef closing(*a, **k):\n    raise ImportError("the app was swapped")\n\n\n_line = TJ.line_for\nTJ.line_for = closing\nr = TJ.run(now=NOW + 4400, replay=stub_replay)\nTJ.line_for = _line\nr2 = TJ.run(now=NOW + 4500, replay=stub_replay)\nr3 = TJ.run(now=NOW + 4600, replay=stub_replay)\ncheck("TC-TRUST-0132", "the app is restarted before the report is sent: the next try of the evening sends it, once",\n      r["state"] == "failed" and r2["state"] == r3["state"] == "current" and len(sent) == 2 and "Real-money trades on: VPS test" in sent[1]\n      and "Timberwolf" in sent[1], (r, r2, r3, len(sent)))\nmeta_f.write_text(json.dumps({"id": SRC, "label": "VPS test", "latest_at": MIRROR_AT}))\n'),
    ],
    'backend/app/trust/test_trust_plain.py': [
        ('      and "backtest\'s" not in t)      # ── SLIP_WORDS_20261229 ──\ncheck("TC-TRUST-0124", "Sphinx: the day is not compared yet, orders without a price are counted; Beacon LIVE without a trade is named",\n',
         '      and "backtest\'s" not in t)      # ── SLIP_WORDS_20261229 ──\nt2 = TW.evening({**summ, "last_day": {"VET_V1": "2026-12-28", "SNX_V1": D}}, TJ._codename, "Dhivakar VPS")   # ── SLIP_SENDER_20261229 ──\ncheck("TC-TRUST-0133", "whose trades and which days; a strategy that did not trade on the last day says when it did",\n      t2.split("\\n")[1] == "Real-money trades on: Dhivakar VPS" and "all these days together" in t2.split("\\n")[2]\n      and "Velvet\\nNo trade on 29 Dec, the last one was on 28 Dec\\n✅ Good" in t2 and t2.count("No trade on") == 1, t2)\ncheck("TC-TRUST-0124", "Sphinx: the day is not compared yet, orders without a price are counted; Beacon LIVE without a trade is named",\n'),
    ],
    'backend/app/trust/test_trust_view.py': [
        ('sent.clear()\nt1 = TJ.friday_job(now=FRI)\n',
         'sent.clear()\nfrom app.trust import trust_mirror as TMI  # noqa: E402\nTMI.settings_path().parent.mkdir(parents=True, exist_ok=True)\ncheck("TC-TRUST-0131", "the week\'s report: a Mac that is not the sender sends nothing", TJ.friday_job(now=FRI) is None and sent == [])\nTMI.settings_path().write_text(\'{"sender": true}\')         # ── SLIP_SENDER_20261229 ──\nt1 = TJ.friday_job(now=FRI)\n'),
        ('      t1 and "VPS" not in t1 and "Velvet" in t1 and t2 is None and len(sent) == 1, (t1, t2))\n',
         '      t1 and "\\nReal-money trades on: " in t1 and "Velvet" in t1 and t2 is None and len(sent) == 1, (t1, t2))\n'),
    ],
    'backend/app/trust/trust_job.py': [
        ('#     "telegram": true            the evening line\n',
         '#     "sender": true              ── SLIP_SENDER_20261229 ── this Mac sends the reports. Without it a Mac works them out for its own Trust\n#                                 page and sends nothing: every admin\'s Mac runs this job, and the channel wants one report, not two\n#     "telegram": true            false = the sender sends nothing for now\n'),
        ('    s["checks"] = check_rows(out["fills"], fills, recorder, prices)\n    s["live_now"] = sorted({sid for (d, sid), row in cal.items() if d == max(k[0] for k in cal)\n',
         '    s["checks"] = check_rows(out["fills"], fills, recorder, prices)\n    s["last_day"] = {}                                     # ── SLIP_SENDER_20261229 ── the last day each strategy really traded\n    for x in out["fills"]:\n        s["last_day"][x["strategy"]] = max(x["day"], s["last_day"].get(x["strategy"], ""))\n    s["live_now"] = sorted({sid for (d, sid), row in cal.items() if d == max(k[0] for k in cal)\n'),
        ('    """── SLIP_REPORT_20261229 ── The evening report (trust_words.py). The machine\'s label is not in it: a channel reads it."""\n',
         '    """── SLIP_REPORT_20261229 ── The evening report (trust_words.py); its second line names the machine that traded (── SLIP_SENDER_20261229 ──)."""\n'),
        ('    return trust_words.evening(summary, _codename)\n',
         '    return trust_words.evening(summary, _codename, label)\n'),
        ('    """── LIVE_DAY1_20261229 ── The copy (its time) whose report the channel got last; 0 = the last one did not get there; None = not known. value: remember it."""\n',
         '    """── LIVE_DAY1_20261229 ── The copy (its time) whose report the channel got last; 0 = the last one did not get there; -1 = the app stopped before it was sent (── SLIP_SENDER_20261229 ──); None = not known. value: remember it."""\n'),
        ('    return d.get(sid)\n\n',
         '    return d.get(sid)\n\n\ndef _sends() -> bool:\n    """── SLIP_SENDER_20261229 ── (TD-425) Is this the one Mac that sends the reports?"""\n    st = _settings()\n    return st.get("sender") is True and st.get("telegram", True) is not False\n\n'),
        ('        if last and not force and last.get("mirror_at") == mirror_at:\n            return {"state": "current", "id": sid, "run_id": last["id"]}\n',
         '        if last and not force and last.get("mirror_at") == mirror_at:\n            if notify and _sends() and _sent(sid) == -1:   # ── SLIP_SENDER_20261229 ── (DEF-412) worked out, then the app was closed\n                _sent(sid, 0 if _notify(line_for(last.get("summary") or {}, label)) is False else int(mirror_at or 0))\n            return {"state": "current", "id": sid, "run_id": last["id"]}\n'),
        ('        summary, notes = res["summary"], res["notes"]\n        rid = TS.save_run(sid, label, d_from.isoformat(), d_to.isoformat(), mirror_at, "ok", time.time() - t0,\n',
         '        summary, notes = res["summary"], res["notes"]\n        had = _sent(sid)\n        if had is None and last:\n            had = last.get("mirror_at")\n        send = notify and _sends() and (mirror_at is None or had != mirror_at)\n        if send:\n            _sent(sid, -1)                                 # ── SLIP_SENDER_20261229 ── before the run is stored: a later try of the evening sends it\n        rid = TS.save_run(sid, label, d_from.isoformat(), d_to.isoformat(), mirror_at, "ok", time.time() - t0,\n'),
        ('        # ── LIVE_DAY1_20261229 ── the channel gets the report of a copy once: "Run now" works it out again, and sends only what did not get there\n        had = _sent(sid)\n        if had is None and last:\n            had = last.get("mirror_at")\n        if notify and st.get("telegram", True) and (mirror_at is None or had != mirror_at):\n            _sent(sid, 0 if _notify(text) is False else int(mirror_at or 0))\n',
         '        # ── LIVE_DAY1_20261229 ── the channel gets the report of a copy once: "Run now" works it out again, and sends only what did not get there\n        if send:\n            _sent(sid, 0 if _notify(text) is False else int(mirror_at or 0))\n'),
        ('    return trust_words.week(run.get("summary") or {}, day_rows, today, _codename)\n',
         '    return trust_words.week(run.get("summary") or {}, day_rows, today, _codename, str(run.get("label") or ""))\n'),
        ('        if on_vps() or not is_admin() or _settings().get("telegram", True) is False:\n',
         '        if on_vps() or not is_admin() or not _sends():\n'),
    ],
    'backend/app/trust/trust_words.py': [
        ('def evening(summary: dict, name: Callable[[str], str]) -> str:\n',
         'def whose(label: str) -> str:\n    """── SLIP_SENDER_20261229 ── (DEF-411) whose trades: they are not those of the Mac whose bot sends the message."""\n    return f"Real-money trades on: {label}\\n" if label else ""\n\n\ndef evening(summary: dict, name: Callable[[str], str], label: str = "") -> str:\n'),
        ('    head = [f"📊 {TITLE}", f"{span}. All amounts are for 1 lot."]\n',
         '    head = [f"📊 {TITLE}", f"{whose(label)}{span}, all these days together. All amounts are for 1 lot."]\n'),
        ('            out.append("Result of a day: not compared yet, only the price is")\n        if out:\n',
         '            out.append("Result of a day: not compared yet, only the price is")\n        day = (summary.get("last_day") or {}).get(sid)\n        if out and day and last and day < last:            # ── SLIP_SENDER_20261229 ── it is in the report by its earlier trades\n            out.insert(0, f"No trade on {_day(last)}, the last one was on {_day(day)}")\n        if out:\n'),
        ('        return "\\n".join(head[:1] + [f"{span}. No real trades to compare yet."])\n',
         '        return "\\n".join(head[:1] + [f"{whose(label)}{span}. No real trades to compare yet."])\n'),
        ('def week(summary: dict, day_rows: List[dict], today: date, name: Callable[[str], str]) -> str:\n',
         'def week(summary: dict, day_rows: List[dict], today: date, name: Callable[[str], str], label: str = "") -> str:\n'),
        ('    head = f"📊 {TITLE}: the week\\n{_day(mon.isoformat())} to {_day(today.isoformat(), True)}. All amounts are for 1 lot."\n',
         '    head = f"📊 {TITLE}: the week\\n{whose(label)}{_day(mon.isoformat())} to {_day(today.isoformat(), True)}. All amounts are for 1 lot."\n'),
    ],
}
NEW = {
}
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
    home = tempfile.mkdtemp(prefix="apply_home_")
    env = dict(os.environ, HOME=home, TMPDIR=home)
    try:
        from concurrent.futures import ThreadPoolExecutor
        one = lambda s: subprocess.run([sys.executable, rs, s], cwd=repo, env=env, capture_output=True, text=True)
        with ThreadPoolExecutor(3) as ex: rs_ = list(ex.map(one, TESTS))      # side by side, three at a time
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    bad = [(s, r) for s, r in zip(TESTS, rs_) if r.returncode or "no such file" in r.stdout.lower()]
    skipped = [s for s, r in zip(TESTS, rs_) if "1 not runnable here" in r.stdout]
    print(f"  {len(TESTS) - len(bad) - len(skipped)} of {len(TESTS)} suites pass" + (f"; not runnable with this Python: {', '.join(skipped)}" if skipped else ""))
    if bad:
        for s, r in bad: print(f"--- {s}\n" + (r.stdout + r.stderr)[-2500:])
        undo(); die("suites failed - restored")
print(f"ok {FENCE} applied: only the Mac set as sender sends the slippage report, and it names whose trades they are. Commit the changed files and this script.")
