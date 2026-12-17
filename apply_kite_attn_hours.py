#!/usr/bin/env python3
# apply_kite_attn_hours.py — fence KITE_ATTN_HOURS_20261218 (parents: FLEET_SOUNDS_20261217, FLEET_APP_VIEWS_20261216, REMOTE_UPDATE_20261216)
# 18 Dec 2026 (TD-283, DEF-220): "Kite not logged in; it cannot take trades" sat on the Fleet Monitor's Needs attention
# at 04:30 IST (Dhivakar VPS). Kite ends every session overnight, so that is normal until the morning login.
#   * Fleet Monitor (website Fleet page and the app's Fleet page): the Kite item goes on Needs attention only from
#     08:30 IST on a trading day. The machine card's Kite chip still shows the state at any hour.
#   * Trading day = the app's own NSE calendar (utils/market_hours.is_trading_day), now sent in its snapshot as
#     `trading_day`. A machine on an older app that does not send it → Monday to Friday.
# Tests: TC-MONSRV-0174 (the gate), TC-MON-0038 (the snapshot field); TC-MONSRV-0085 / 0151 pinned to the gate open.
# Run: python3 apply_kite_attn_hours.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "KITE_ATTN_HOURS_20261218"
PARENTS = {"monitor_server/pages.py": "FLEET_SOUNDS_20261217",
           "monitor_server/app_fleet.py": "FLEET_APP_VIEWS_20261216",
           "backend/app/monitor/snapshot.py": "REMOTE_UPDATE_20261216"}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_kite_attn_hours.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["monitor_server", "backend/app/monitor"]
EDITS = {
 "monitor_server/pages.py": [
  [
   "\ndef fleet_page(user, devs, snaps, unacked, now, today, channel: str = \"Telegram\",   # ── FLEET_SWITCH_LABEL_20261127 ── channel\n",
   "\nKITE_ATTN_FROM = 8 * 60 + 30   # ── KITE_ATTN_HOURS_20261218 ── IST minute of day\n\n\ndef kite_attention_due(data, now: float) -> bool:\n    \"\"\"── KITE_ATTN_HOURS_20261218 ── (TD-283, DEF-220) \"Kite not logged in / trading off\" goes on Needs attention only\n    from 08:30 IST on a trading day: Kite ends every session overnight, so before that it is normal, not a\n    problem (Anbu, 18 Dec: the item showed at 04:30). Trading day = the app's own NSE calendar, sent in its\n    snapshot as `trading_day`; an app too old to send it → Monday to Friday. The machine card's Kite chip\n    still shows the state at any hour.\"\"\"\n    d = datetime.fromtimestamp(float(now), IST)\n    if d.hour * 60 + d.minute < KITE_ATTN_FROM:\n        return False\n    td = (data or {}).get(\"trading_day\")\n    return d.weekday() < 5 if td is None else bool(td)\n\n\ndef fleet_page(user, devs, snaps, unacked, now, today, channel: str = \"Telegram\",   # ── FLEET_SWITCH_LABEL_20261127 ── channel\n"
  ],
  [
   "                                f'{ago(d.get(\"last_seen\"), now).replace(\" ago\", \"\")}{legs_txt}', d.get(\"last_seen\"), d[\"key\"], None))\n        if kite_bad:\n            what = \"Kite trading is off\" if broker.get(\"logged_in\") else \"Kite not logged in; it cannot take trades\"\n",
   "                                f'{ago(d.get(\"last_seen\"), now).replace(\" ago\", \"\")}{legs_txt}', d.get(\"last_seen\"), d[\"key\"], None))\n        if kite_bad and kite_attention_due(data, now):   # ── KITE_ATTN_HOURS_20261218 ──\n            what = \"Kite trading is off\" if broker.get(\"logged_in\") else \"Kite not logged in; it cannot take trades\"\n"
  ]
 ],
 "monitor_server/app_fleet.py": [
  [
   "                          \"ts\": d.get(\"last_seen\")})\n        if kite_bad:\n            what = \"Kite trading is off\" if broker.get(\"logged_in\") else \"Kite not logged in; it cannot take trades\"\n",
   "                          \"ts\": d.get(\"last_seen\")})\n        if kite_bad and pages.kite_attention_due(data, now):   # ── KITE_ATTN_HOURS_20261218 ── (pages.fleet_page's rule)\n            what = \"Kite trading is off\" if broker.get(\"logged_in\") else \"Kite not logged in; it cannot take trades\"\n"
  ]
 ],
 "monitor_server/test_monitor_server.py": [
  [
   "vcs3 = auth.session(vw.cookies.get(auth.COOKIE))[\"csrf\"]\natt_before = f'action=\"/alerts/{eid_live}/ack\"' in fp\n",
   "vcs3 = auth.session(vw.cookies.get(auth.COOKIE))[\"csrf\"]\n_kite_due = pages.kite_attention_due\npages.kite_attention_due = lambda data, now: True   # ── KITE_ATTN_HOURS_20261218 ── the hour gate is TC-MONSRV-0174\nfp = vw.get(\"/\").text\natt_before = f'action=\"/alerts/{eid_live}/ack\"' in fp\n"
  ],
  [
   "      and \"Kite not logged in; it cannot take trades\" in fp and \"NEEDS ATTENTION\" not in empty, (att_before, ack_r.headers))\n\n",
   "      and \"Kite not logged in; it cannot take trades\" in fp and \"NEEDS ATTENTION\" not in empty, (att_before, ack_r.headers))\npages.kite_attention_due = _kite_due\n\n# ── KITE_ATTN_HOURS_20261218 ── the Kite item waits for 08:30 IST on a trading day\nimport app_fleet   # noqa: E402\n\n\ndef _ist_ts(day, hm):\n    return _dt.fromisoformat(f\"{day}T{hm}:00\").replace(tzinfo=store.IST).timestamp()\n\n\ndef _kite_page(day, hm, td):\n    now_k = _ist_ts(day, hm)\n    data = {\"totals\": {\"gross\": 0}, \"rows\": [], \"broker\": {\"logged_in\": False, \"trade_ready\": False, \"checked_at\": now_k}}\n    if td is not None:\n        data[\"trading_day\"] = td\n    dv = {\"key\": \"K\", \"label\": \"Kilo\", \"enabled\": 1, \"relay\": 1, \"last_seen\": now_k}\n    html = pages.fleet_page({\"role\": \"viewer\", \"csrf\": \"x\", \"username\": \"u\"}, [dv],\n                            {\"K\": {\"day\": day, \"ts\": now_k, \"market_open\": 0, \"data\": data}}, {}, now_k, day)\n    att = app_fleet.facts({\"username\": \"u\", \"role\": \"viewer\"}, [dv],\n                          {\"K\": {\"day\": day, \"ts\": now_k, \"market_open\": 0, \"data\": data}}, {}, now_k, day)[\"attention\"]\n    return (\"Kite not logged in; it cannot take trades\" in html, any(a[\"kind\"] == \"KITE\" for a in att),\n            \"Kite: NOT logged in\" in html)\n\n\nk_cases = {\"Fri 04:30\": _kite_page(\"2026-12-18\", \"04:30\", True), \"Fri 08:29\": _kite_page(\"2026-12-18\", \"08:29\", True),\n           \"Fri 08:30\": _kite_page(\"2026-12-18\", \"08:30\", True), \"Fri 14:00\": _kite_page(\"2026-12-18\", \"14:00\", True),\n           \"Sat 10:00\": _kite_page(\"2026-12-19\", \"10:00\", None), \"Sat 10:00 app says yes\": _kite_page(\"2026-12-19\", \"10:00\", True),\n           \"holiday 10:00\": _kite_page(\"2026-12-25\", \"10:00\", False), \"Fri 10:00 old app\": _kite_page(\"2026-12-18\", \"10:00\", None)}\ncheck(\"TC-MONSRV-0174 Kite not logged in is on Needs attention (website and app) only from 08:30 IST on a trading day: \"\n      \"not at 04:30 or 08:29, yes at 08:30 and 14:00; not on a holiday the app's calendar names; an app too old to say \"\n      \"→ Monday to Friday; the machine card's Kite chip still shows NOT logged in at any hour\",\n      [k_cases[k][:2] for k in k_cases] == [(False, False), (False, False), (True, True), (True, True), (False, False),\n                                            (True, True), (False, False), (True, True)]\n      and all(v[2] for v in k_cases.values()), k_cases)\n\n"
  ]
 ],
 "monitor_server/test_app_fleet.py": [
  [
   "user = {\"username\": \"anbu\", \"role\": \"admin\", \"csrf\": \"x\"}\nhtml = pages.fleet_page(user, devs, snaps, un, now, today, \"Telegram\", attention=att, series=ser, feed=feed, min_version=\"12.0.81\")\n",
   "user = {\"username\": \"anbu\", \"role\": \"admin\", \"csrf\": \"x\"}\n_kite_due = pages.kite_attention_due\npages.kite_attention_due = lambda data, now: True   # ── KITE_ATTN_HOURS_20261218 ── the hour gate is TC-MONSRV-0174\nhtml = pages.fleet_page(user, devs, snaps, un, now, today, \"Telegram\", attention=att, series=ser, feed=feed, min_version=\"12.0.81\")\n"
  ],
  [
   "f = app_fleet.facts(user, devs, snaps, un, now, today, attention=att, series=ser, feed=feed, min_version=\"12.0.81\")\nt = f[\"totals\"]\n",
   "f = app_fleet.facts(user, devs, snaps, un, now, today, attention=att, series=ser, feed=feed, min_version=\"12.0.81\")\npages.kite_attention_due = _kite_due\nt = f[\"totals\"]\n"
  ]
 ],
 "backend/app/monitor/snapshot.py": [
  [
   "BROKER_FRESH_S = 600        # ── KITE_STATUS_PORTAL_20261127 ── older than this → not reported (job outside its window)\n\n",
   "BROKER_FRESH_S = 600        # ── KITE_STATUS_PORTAL_20261127 ── older than this → not reported (job outside its window)\n\n\ndef _trading_day() -> bool | None:\n    \"\"\"── KITE_ATTN_HOURS_20261218 ── today (IST) is an NSE session by the app's calendar (weekday, not a\n    holiday). The portal shows \"Kite not logged in\" on Needs attention only on such a day. None = unknown.\"\"\"\n    try:\n        from app.utils.market_hours import is_trading_day\n        return bool(is_trading_day())\n    except Exception:\n        return None\n\n"
  ],
  [
   "                \"market_open\": bool((feed.get(\"session\") or {}).get(\"market_open\")),\n                \"totals\": _pick((feed.get(\"totals\") or {}).get(\"LIVE\") or {}, TOTAL_KEYS),\n",
   "                \"market_open\": bool((feed.get(\"session\") or {}).get(\"market_open\")),\n                \"trading_day\": _trading_day(),   # ── KITE_ATTN_HOURS_20261218 ──\n                \"totals\": _pick((feed.get(\"totals\") or {}).get(\"LIVE\") or {}, TOTAL_KEYS),\n"
  ]
 ],
 "backend/app/monitor/test_monitor_ship.py": [
  [
   "      and \"99\" not in json.dumps(snap[\"totals\"]), snap)\nF.get_fleet_today = lambda: (_ for _ in ()).throw(RuntimeError(\"db gone\"))\n",
   "      and \"99\" not in json.dumps(snap[\"totals\"]), snap)\n# ── KITE_ATTN_HOURS_20261218 ── the app's own NSE calendar goes with the snapshot\nimport app.utils.market_hours as MH   # noqa: E402\n_real_td = MH.is_trading_day\nMH.is_trading_day = lambda d=None: False\ntd_holiday = snapshot.build().get(\"trading_day\")\nMH.is_trading_day = lambda d=None: (_ for _ in ()).throw(RuntimeError(\"calendar gone\"))\ntd_broken = snapshot.build()\nMH.is_trading_day = _real_td\ncheck(\"TC-MON-0038 snapshot carries trading_day from the app's NSE calendar (today's answer; a holiday → False); \"\n      \"a calendar that fails → None and the snapshot is still built\",\n      snap.get(\"trading_day\") is _real_td() and td_holiday is False\n      and td_broken.get(\"trading_day\") is None and \"rows\" in td_broken, (snap.get(\"trading_day\"), td_holiday, td_broken))\nF.get_fleet_today = lambda: (_ for _ in ()).throw(RuntimeError(\"db gone\"))\n"
  ]
 ]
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
    home = tempfile.mkdtemp(prefix="kite_attn_")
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
print(f"ok {FENCE} applied. Commit monitor_server/ and backend/app/monitor/ (with the build copy); then deploy the Fleet Monitor (monitor_server/deploy-monitor.command) and release the app.")
