#!/usr/bin/env python3
# apply_min_ver_guard.py — fence MIN_VER_GUARD_20261219 (DEF-224, TD-302)
# 19 Dec 2026, asked by Anbu: Min App Ver had been saved as "12.100"; a remote update of Dhivakar's VPS (on 12.0.96)
# installed 12.0.97, and the Fleet page kept "Update available · v12.100" after the VPS reached 12.0.100.
#
# 1. Licence server (live with ./license_server/deploy-license-server.command):
#   edit license_server/server.py         POST /admin/set_min_version takes only X.Y.Z naming a published release (its
#                                         linux-x86_64 update manifest is read afresh); 0.0.0 still turns the nudge off
# 2. App (ships with the next release):
#   edit backend/app/api/vps_update_routes.py   an install asks the licence server afresh; a failed answer refuses it
#                                               with the server's reason instead of using an earlier cached version
#   edit backend/app/monitor/support.py         Support → Update to Min App Ver: the same (refused, never stale)
# 3. Fleet portal (live with ./monitor_server/deploy-monitor.command):
#   edit monitor_server/server.py         Min App Ver re-read once a minute (was 10 min)
# Tests: TC-PIN-0010, TC-VPS-0113, TC-SUP-0036 new; TC-MONSRV-0093 now expects the one-minute read.
# Run: python3 apply_min_ver_guard.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "MIN_VER_GUARD_20261219"
PARENTS = {'backend/app/api/test_vps_update_routes.py': 'VPS_UPDATER_20261208',
 'backend/app/api/vps_update_routes.py': 'UPDATE_PIN_20261208',
 'backend/app/monitor/support.py': 'REMOTE_UPDATE_20261216',
 'backend/app/monitor/test_monitor_support.py': 'REMOTE_UPDATE_20261216',
 'license_server/server.py': 'UPDATE_PIN_20261208',
 'license_server/test_update_pin.py': 'UPDATE_PIN_20261208',
 'monitor_server/server.py': 'REMOTE_UPDATE_20261216',
 'monitor_server/test_monitor_server.py': 'FLEET_OUTDATED_WIDE_20261130'}
EDITS = {'backend/app/api/test_vps_update_routes.py': [('# ── 0106: request written; second request refused '
                                                '───────────────────\n',
                                                '# ── 0106: request written; second request refused '
                                                '───────────────────\n'
                                                'V._fetch_manifest = manifest("12.0.51")   # ── MIN_VER_GUARD_20261219 '
                                                '── the licence server answers again (0104 left it failing)\n'),
                                               ('      (code_running, shown, stale, code_after))\n'
                                                '(VPS / "update-request.json").unlink()\n',
                                                '      (code_running, shown, stale, code_after))\n'
                                                '(VPS / "update-request.json").unlink()\n'
                                                '\n'
                                                '# ── 0113: MIN_VER_GUARD_20261219 (DEF-224) an install never falls '
                                                'back to an earlier answer ──\n'
                                                'reset_cache()\n'
                                                'V._fetch_manifest = manifest("12.0.97")\n'
                                                'V.latest_version()                                   # a good answer, '
                                                'cached\n'
                                                'V._fetch_manifest = manifest(RuntimeError("release v12.100 manifest '
                                                'unavailable (OSError: 404 Not Found)"))\n'
                                                'code113, body113 = V.request_install({"confirm": "UPDATE"})\n'
                                                'banner113 = V.latest_version()\n'
                                                'import app.license.license_client as _LC   # noqa: E402\n'
                                                '\n'
                                                '\n'
                                                'class _R503:\n'
                                                '    status_code = 503\n'
                                                '\n'
                                                '    def json(self):\n'
                                                '        return {"error": "release v12.100 manifest unavailable '
                                                '(OSError: 404 Not Found)"}\n'
                                                '\n'
                                                '\n'
                                                '_orig_lr = _LC.license_request\n'
                                                '_LC.license_request = lambda *a, **k: _R503()\n'
                                                'try:\n'
                                                '    V._default_fetch_manifest()\n'
                                                '    why113 = ""\n'
                                                'except Exception as e:\n'
                                                '    why113 = str(e)\n'
                                                '_LC.license_request = _orig_lr\n'
                                                'V._fetch_manifest = manifest("12.0.51")\n'
                                                'check("TC-VPS-0113 Update with no version named asks the licence '
                                                'server afresh; when it cannot answer (Min App Ver "\n'
                                                '      "names a release that does not exist) the install is refused '
                                                '(503) with the server\'s reason and writes nothing, "\n'
                                                '      "never installing an earlier answer (12.0.97); the banner still '
                                                'shows the last good one",\n'
                                                '      code113 == 503 and "12.100" in body113.get("error", "") and not '
                                                '(VPS / "update-request.json").exists()\n'
                                                '      and banner113 == "12.0.97" and "12.100" in why113, (code113, '
                                                'body113, banner113, why113))\n')],
 'backend/app/api/vps_update_routes.py': [('    if r.status_code in (204, 404):          # no update / a licence '
                                           'server from before the pin\n'
                                           '        return {}\n'
                                           '    r.raise_for_status()\n'
                                           '    return r.json()\n'
                                           '\n'
                                           '\n'
                                           'def latest_version(force: bool = False) -> Optional[str]:\n'
                                           '    now = time.time()\n'
                                           '    if not force and now - _latest["at"] < LATEST_TTL_S:\n'
                                           '        return _latest["version"]\n'
                                           '    fetch = _fetch_manifest or _default_fetch_manifest\n'
                                           '    try:\n'
                                           '        v = str(fetch().get("version") or "").lstrip("v") or None\n'
                                           '        _latest.update(at=now, version=v if _vtuple(v) else None, '
                                           'error=None)\n'
                                           '    except Exception as e:\n'
                                           '        _latest.update(at=now, error=str(e)[:200])     # keep the last '
                                           'good version\n'
                                           '    return _latest["version"]\n',
                                           '    if r.status_code in (204, 404):          # no update / a licence '
                                           'server from before the pin\n'
                                           '        return {}\n'
                                           '    if r.status_code >= 400:   # ── MIN_VER_GUARD_20261219 ── (DEF-224) '
                                           "the licence server's own reason\n"
                                           '        try:\n'
                                           '            why = str((r.json() or {}).get("error") or "")\n'
                                           '        except Exception:\n'
                                           '            why = ""\n'
                                           '        raise RuntimeError(why or f"licence server answered HTTP '
                                           '{r.status_code}")\n'
                                           '    return r.json()\n'
                                           '\n'
                                           '\n'
                                           'def latest_version(force: bool = False, strict: bool = False) -> '
                                           'Optional[str]:\n'
                                           '    """The version Min App Ver offers. Cached 15 min; a failed read keeps '
                                           'the last good one (the banner).\n'
                                           '    ── MIN_VER_GUARD_20261219 ── (DEF-224) strict = asked to INSTALL: '
                                           'always read afresh, and a failed read raises,\n'
                                           '    never handing back an earlier answer (19 Dec: Min App Ver "12.100" '
                                           'could not be read, and an update installed the\n'
                                           '    12.0.97 seen hours before)."""\n'
                                           '    now = time.time()\n'
                                           '    if not force and not strict and now - _latest["at"] < LATEST_TTL_S:\n'
                                           '        return _latest["version"]\n'
                                           '    fetch = _fetch_manifest or _default_fetch_manifest\n'
                                           '    try:\n'
                                           '        v = str(fetch().get("version") or "").lstrip("v") or None\n'
                                           '        _latest.update(at=now, version=v if _vtuple(v) else None, '
                                           'error=None)\n'
                                           '    except Exception as e:\n'
                                           '        _latest.update(at=now, error=str(e)[:200])     # keep the last '
                                           'good version\n'
                                           '        if strict:\n'
                                           '            raise RuntimeError(f"the licence server could not say which '
                                           'version to install ({str(e)[:200]})") from e\n'
                                           '    return _latest["version"]\n'),
                                          ('    if version is None:\n'
                                           '        version = latest_version()\n'
                                           '        if version is None:\n',
                                           '    if version is None:\n'
                                           '        try:   # ── MIN_VER_GUARD_20261219 ── (DEF-224) read afresh; never '
                                           'install an earlier answer\n'
                                           '            version = latest_version(strict=True)\n'
                                           '        except Exception as e:\n'
                                           '            return 503, {"success": False, "error": str(e)[:300]}\n'
                                           '        if version is None:\n')],
 'backend/app/monitor/support.py': [('    want = str(args.get("version") or "").strip().lstrip("vV") or '
                                     'VU.latest_version(force=True)\n',
                                     '    want = str(args.get("version") or "").strip().lstrip("vV")\n'
                                     '    if not want:   # ── MIN_VER_GUARD_20261219 ── (DEF-224) asked afresh; a '
                                     'failed read refuses, never an earlier answer\n'
                                     '        try:\n'
                                     '            want = VU.latest_version(force=True, strict=True)\n'
                                     '        except Exception as e:\n'
                                     '            raise ValueError(f"refused: {e}")\n')],
 'backend/app/monitor/test_monitor_support.py': [('VU.latest_version = lambda force=False: "12.0.79"\n',
                                                  '_real_latest = VU.latest_version   # ── MIN_VER_GUARD_20261219 ──\n'
                                                  'VU.latest_version = lambda force=False, strict=False: "12.0.79"\n'),
                                                 ('VU.latest_version = lambda force=False: None\n',
                                                  'VU.latest_version = lambda force=False, strict=False: None\n'),
                                                 ('VU.latest_version = lambda force=False: "12.0.78"\n'
                                                  'n2 = ask("update")\n'
                                                  'check("TC-SUP-0033 update: no version offered (Min App Ver not '
                                                  'above the running one) or the same version = refused",\n'
                                                  '      not n1["ok"] and "no update is offered" in n1["error"] and '
                                                  'not n2["ok"] and "already running" in n2["error"]\n'
                                                  '      and not reqf.exists(), (n1, n2))\n',
                                                  'VU.latest_version = lambda force=False, strict=False: "12.0.78"\n'
                                                  'n2 = ask("update")\n'
                                                  'check("TC-SUP-0033 update: no version offered (Min App Ver not '
                                                  'above the running one) or the same version = refused",\n'
                                                  '      not n1["ok"] and "no update is offered" in n1["error"] and '
                                                  'not n2["ok"] and "already running" in n2["error"]\n'
                                                  '      and not reqf.exists(), (n1, n2))\n'
                                                  '\n'
                                                  '# ── MIN_VER_GUARD_20261219 ── (DEF-224) the licence server cannot '
                                                  'answer: refused, never an earlier answer\n'
                                                  'VU.latest_version = _real_latest\n'
                                                  '_saved_fetch = VU._fetch_manifest\n'
                                                  'VU._latest.update(at=time.time(), version="12.0.97", error=None)   '
                                                  '# seen earlier, still cached\n'
                                                  '\n'
                                                  '\n'
                                                  'def _no_release():\n'
                                                  '    raise RuntimeError("release v12.100 manifest unavailable '
                                                  '(OSError: 404 Not Found)")\n'
                                                  '\n'
                                                  '\n'
                                                  'VU._fetch_manifest = _no_release\n'
                                                  's1 = ask("update")\n'
                                                  's1_req = reqf.exists()\n'
                                                  'VU._fetch_manifest = lambda: {"version": "12.0.80"}\n'
                                                  's2 = ask("update")\n'
                                                  'time.sleep(0.4)\n'
                                                  's2_body = json.loads(reqf.read_text()) if reqf.exists() else {}\n'
                                                  'if reqf.exists():\n'
                                                  '    reqf.unlink()\n'
                                                  'VU._fetch_manifest = _saved_fetch\n'
                                                  'VU.latest_version = lambda force=False, strict=False: "12.0.78"\n'
                                                  'check("TC-SUP-0036 update to Min App Ver when the licence server '
                                                  'cannot name the release (Min App Ver 12.100, no such "\n'
                                                  '      "release): refused with the reason and nothing asked of the '
                                                  'updater, never the 12.0.97 read earlier; when it "\n'
                                                  '      "answers again (12.0.80) that version is asked for",\n'
                                                  '      not s1["ok"] and "could not say which version" in s1["error"] '
                                                  'and "12.100" in s1["error"] and not s1_req\n'
                                                  '      and s2["ok"] and s2["data"]["to_version"] == "12.0.80" and '
                                                  's2_body.get("version") == "12.0.80",\n'
                                                  '      (s1, s1_req, s2, s2_body))\n')],
 'license_server/server.py': [('    Set it to a version you have actually published, never ahead of it."""\n'
                               '    _require_admin(x_admin_secret)\n'
                               '    server_meta.set_min_version(req.min_version.strip())\n'
                               '    return {"status": "ok", "min_version": server_meta.get_min_version()}\n',
                               '    Set it to a version you have actually published, never ahead of it.\n'
                               '    ── MIN_VER_GUARD_20261219 ── (DEF-224) only X.Y.Z, and only a release whose update '
                               'manifest can be read (0.0.0 turns\n'
                               '    the nudge off). "12.100" was once saved: every machine looked out of date and no '
                               'update could be had."""\n'
                               '    _require_admin(x_admin_secret)\n'
                               '    v = req.min_version.strip().lstrip("vV")\n'
                               '    if not re.fullmatch(r"\\d+\\.\\d+\\.\\d+", v):\n'
                               '        raise HTTPException(status_code=400, detail=f"not a version: {v!r} (write all '
                               'three numbers, e.g. 12.0.100)")\n'
                               '    if v != "0.0.0":\n'
                               "        try:   # read afresh (not update_pin's cache), so a release published a minute "
                               'ago is seen\n'
                               '            m = update_pin.fetch(update_pin.MANIFEST_URL.format(version=v, '
                               'target="linux", arch="x86_64"))\n'
                               '            if not isinstance(m, dict) or not m.get("platforms"):\n'
                               '                raise ValueError("no platforms in it")\n'
                               '        except Exception as e:\n'
                               '            raise HTTPException(status_code=400, detail=f"release v{v} is not '
                               'published (its update manifest cannot be "\n'
                               '                                                        f"read: {str(e)[:120]}); '
                               'nothing was changed")\n'
                               '    server_meta.set_min_version(v)\n'
                               '    return {"status": "ok", "min_version": server_meta.get_min_version()}\n')],
 'license_server/test_update_pin.py': [('src = (HERE / "deploy-license-server.command").read_text()\n',
                                        '# ── MIN_VER_GUARD_20261219 ── (DEF-224) Min App Ver is X.Y.Z and names a '
                                        'published release, or it is not saved\n'
                                        'from fastapi import HTTPException   # noqa: E402\n'
                                        '\n'
                                        '\n'
                                        'def set_mv(v):\n'
                                        '    try:\n'
                                        '        return '
                                        'server.admin_set_min_version(server.SetMinVersionRequest(min_version=v),\n'
                                        '                                            '
                                        'x_admin_secret="test-admin-secret")["min_version"]\n'
                                        '    except HTTPException as e:\n'
                                        '        return (e.status_code, str(e.detail))\n'
                                        '\n'
                                        '\n'
                                        'fresh()\n'
                                        'server_meta.set_min_version("12.0.53")\n'
                                        'bad = [set_mv(v) for v in ("12.100", "12.0", "12.0.x", "12.0.53.1", '
                                        '"12.0.60")]\n'
                                        'kept = server_meta.get_min_version()\n'
                                        'ok54, off = set_mv("v12.0.54"), set_mv("0.0.0")\n'
                                        'check("TC-PIN-0010 License Admin\'s Min App Ver takes only three numbers '
                                        '(12.100, 12.0, 12.0.x, 12.0.53.1 refused) "\n'
                                        '      "naming a published release (12.0.60, not on GitHub, refused) and '
                                        'changes nothing when it refuses; a published "\n'
                                        '      "one (v12.0.54, the v dropped) is saved, and 0.0.0 (nudge off) needs no '
                                        'release",\n'
                                        '      [b[0] if isinstance(b, tuple) else b for b in bad] == [400] * 5 and '
                                        '"not a version" in bad[0][1]\n'
                                        '      and "not published" in bad[4][1] and kept == "12.0.53" and ok54 == '
                                        '"12.0.54" and off == "0.0.0",\n'
                                        '      (bad, kept, ok54, off))\n'
                                        '\n'
                                        'src = (HERE / "deploy-license-server.command").read_text()\n')],
 'monitor_server/server.py': [('# Cached 10 min (1 min after a failed read, keeping the last good number); None = '
                               'unknown, and then no machine is\n',
                               '# Cached 1 min (MIN_VER_GUARD_20261219, DEF-224: was 10, so a corrected Min App Ver '
                               'showed late), keeping the last good\n'
                               '# number after a failed read; None = unknown, and then no machine is\n'),
                              ('    if now - _latest_cache["at"] < (600 if _latest_cache["ok"] else 60):\n',
                               '    if now - _latest_cache["at"] < 60:   # ── MIN_VER_GUARD_20261219 ── (DEF-224) once '
                               'a minute, from the local licence server\n')],
 'monitor_server/test_monitor_server.py': [('cached = server._min_version(5100.0)          # within 10 min: still the '
                                            'cached number\n'
                                            'fresh = server._min_version(5700.0)           # after 10 min: read '
                                            'again\n',
                                            'cached = server._min_version(5030.0)          # within a minute: still '
                                            'the cached number (MIN_VER_GUARD_20261219)\n'
                                            'fresh = server._min_version(5061.0)           # after a minute: read '
                                            'again\n'),
                                           ('      "the release manifest and the licence server\'s min_version, read '
                                            'at most every 10 min, keeping the last good one",\n',
                                            '      "the release manifest and the licence server\'s min_version, read '
                                            'at most once a minute, keeping the last good one",\n')]}
NEW = {}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_min_ver_guard.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ["license_server/test_update_pin.py", "backend/app/api/test_vps_update_routes.py", "backend/app/monitor/test_monitor_support.py", "monitor_server"]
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
done = []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    repo_map()
try:
    for p, cur, new in plan:
        if cur is not None: wr(p + ".bak-" + FENCE, cur)
        done.append((p, cur)); wr(p, new)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="min_ver_guard_")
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
print(f"ok {FENCE} applied. Commit the files listed above and this script. The app part ships with the next release; "
      "the licence server goes live with ./license_server/deploy-license-server.command, the portal with ./monitor_server/deploy-monitor.command.")
