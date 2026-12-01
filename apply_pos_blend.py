#!/usr/bin/env python3
# =====================================================================
#  apply_pos_blend.py  —  fence POS_BLEND_20261201   (on main c7ca1390)   DEF-124, TD-143
#  1 Dec 2026, Dhivakar 10:31: header 'Today P&L' +8,192 vs Dashboard MTM
#  +11,349. TMA_V2 carried a short NIFTY 26000 PE sold at 198.80; IC_V2 sold
#  and bought back the same contract that morning (101.95 / 102.35). Kite keeps
#  one row per contract and blends the sells: average_price 150.375. The header
#  priced the open short at 150.375 and lost (198.80 - 150.375) x 65 = 3,148.
#  Only when two strategies trade one contract on a day one of them carries it.
#
#   backend/app/api/positions_routes.py          open leg priced from Kite's
#      `value` net of today's realised leg (pnl_avg); realised + unrealised =
#      value + qty x LTP on every row; average_price untouched (display)
#   frontend/src/context/positionPnl.js         livePnl() (new, pure): pnl_avg,
#      else average_price (older backend), else the backend pnl (no LTP)
#   frontend/src/context/MarketDataContext.jsx  the header's 500 ms re-price uses it
#   tests: backend/app/api/test_positions_blend.py   TC-POSPNL-0001…0006 (1 Dec rows)
#          frontend/scripts/test_position_pnl.mjs   TC-POSPNL-0007…0009 (node)
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_pos_blend.py
#  Options: --repo PATH  --skip-tests  --allow-dirty  --rollback
# =====================================================================
import base64, hashlib, json, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "POS_BLEND_20261201"
ITEMS = json.loads(r'''[{"path": "backend/app/api/positions_routes.py", "orig": "37fb6e5533157b22462939a1c29758ce0c371fa8d4ecfc371fb56ec02a4d2a6f", "new": "98e4396660ad8eb397bca68a3f717254d7b523f4470570f0f9a6008c962c9902", "blob": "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"}, {"path": "backend/app/api/test_positions_blend.py", "orig": null, "new": "3538dfea4cef537ff67cf91e8fcbab0a1343321fdb740c5f88b30fdb612b4976", "blob": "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"}, {"path": "frontend/src/context/positionPnl.js", "orig": null, "new": "3ee73541109e6f868221701eafb5ffe591e46eb26e62215cf2698256cdfa09e1", "blob": "eNp1Ustu00AU3ecrDl0EGzl+pA2kRqYCpWyIQiTYWxN7kgy1Z8zMJG2EkCoWfADqz/A7+RLuTBNIF0he2Peee865xzdJsNRKWi7rxOgqqdz7nU06ZYQVSs5lE38x2N8/YP9wTw/mHz+V76bXs0k5TIcvs2GaHTvB5Pr9IBtehL0kwVRsOeb9KdQSSnKojksstLrhGkfyCHzL9Q6jNEVrnJEWds0x/TxHy7oYcy0qXvuG4+xkU7LtCoEDecKGr54bqFuJzkGjR46/7k1iVc12YQSpLD4IywnNSJOteOkncsd7uyYqhoppLUjOrJW2YLKmmmEtHxAFtNpQwWrRUZ9p7pdyaWlW2chzY9FQjMatILT36xQMggwTXuXILsfxOPXEWZrFlyPsf/5CNkrj81ej0NfdYmvOagqpUcZi/+P3eZRdjGO8lVAN1R3vglU3pATj5aQ6BpM/3S0CM1jwpdI8xky5WHOvcJg/Jke/2LESQrQdrW7yk5uoaGNLOXJjy2OspRtp6Sz0RhoICyHJRc3jHgVCruWmRYFgG6J4Qz9r13E6gi2KosAZ9RZcn6HfxzNhZmzmYFfUzZGGr3s9fucsYLmRlZNCQ3dERxh0ERrbhfjWA8QSAX0QIUk1TQjN7UZLpxt0jrmLySGxAY+G3NEUOBg5gbjQwv/5OkFc/YOTzxOZJ3l7wYMV728AP/3idOLrhkkr7I7A33t/AKWOJrs="}, {"path": "frontend/src/context/MarketDataContext.jsx", "orig": "b4268e6542156650e0507e427611d4df42012019f1dd32ef627fe17e3134065e", "new": "a8c7f6c88cd5e36512a8f670f1b75081c6a6c2bda736c0d859b9fa2a56064029", "blob": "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"}, {"path": "frontend/scripts/test_position_pnl.mjs", "orig": null, "new": "a78eba59a31ccb76209125422f7fdedcef3f522106f6fb39b159f5dd59fd412d", "blob": "eNqNVd1u4kYUvs9THFmr1m7MYDsx4UdptV0SNS3Jog29qLYRO+DBzGJ73PEQghBS1Iuq16uV+gZ9h173TXiSnhmbAGkqVUIMM3N+vu+cMx/1OkykyBTLonoxljxXRV2xQg1zUXDFRTbMs4SkHwvYPH6GzedH/ED/7e3w297FTXcYeEHDDzx/e2N3Ly5rfnDqwOBNDc36N72a53lnm8c/cWkd1eswmDKYMhox+WUBAxHRJfS/6IFktVzyMStA5CyDkRQzJmGLogB2z+QSQs+DtNCQU1AYqDfoQ0pzogNfKUjnhYJ5wcydiZOwGNOIRQYmOthIZ0jvY8eFTCj4gSuG96ME+bMIKCahMRsaWx3T9qHLxi50p/yezqhsg99qkqYHx+B7PmmFsPntE/ihR07OQrfiBZtf/zpx/dMmjFgiFgZMlxbTkaAyguvBtWPwAiKI2P8s/xFPcyEVrLBQNLrkCbtdZghsIZHBbpvOIsXSXG9gXZbJ0lnak8Lq7GKoNI+4PLQQBxYfBc9cQKOMpuzQMKdqum86wew/vusNRB8vXNDXA3FZHh56zmWCjkdj7KeC7y7eXcD5NoV9EMUug5OUKUrQy3E6lRciR6c9mrZGapeEbOyqhZXTPba0z0F1nizRKNU1tdB8v5qlgcaFFoRY+F3IsV7GukUPyirDm8b0sS9lCGuuJk1rB3EFCb9neI/kz4EuKFdQ8rEPavMCHodMJZtgpKOEKZhQnhQYwnNBzPS6zTCesrE+sHXlXIiFwkGgmXLg/GtYHQGUZjGafH/79oYUSvIs5pOljaaIePHvC+PeQVc+ARsdz89h4SAVMTs+7ph4ImEkEbFtAfRf394CWPgINACnA2t0ZAm+u1UJ+gWfy9dXvZ0PLnj2HuGYo1jvSw5mv9D7O8tEXm9Zy0BTfjAkr7GQRIp5FtkP8BW+Rc+Bul62xkae0B5nXdIISRbLdCSSNlg3V5eDn4JG1/ODBmpS/wIT/zLHzFwt21Br4DM+kIH27nlX2lGJgNm3IWy0TmGtx1p3xbYOhc88fiMiIFEKqDKS5fs+CTyjHXYlKJvfP1XHDvz9h942QsR/HLoYvxSr48ANTxvkpGm5WG8Z2NWc2YasW7o72F8NSY/jC4CaQDMQiVapER3PUHdwisSWmWMgVaJ4UAUsCsokmwjJnmdfASGkgvBUIewMm/AMNXW9Bywo8f8HthayNOXhmSkbCrvBo39XYLdaniUdoJCILEbNjWIG1X/HPC/1hiuNPzZQ3z8rUzZPEsTy7PQJsBaFfXK72XhhNEIS7JHGnabrkUboOHcmd2i6V37XglZIzsI7p9LA7ev48HP2aiVma5TOomCRC69W5hWtzWNi0Qd0yKVAfgVhD1zZpTB8g3PVBg8v/wEMLHBs"}]''')
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = [["backend", "app/api/test_positions_blend.py"], ["root", "frontend/scripts/test_position_pnl.mjs"]]   # [where, path]: 'backend' = run from backend/, 'root' = from the repo root


def sha(b):
    return hashlib.sha256(b).hexdigest()


def say(m):
    print(m, flush=True)


def die(m):
    say(f"\n✗ ABORTED — {m}\n  Nothing was changed.")
    sys.exit(1)


args = sys.argv[1:]
repo = os.path.abspath(os.path.expanduser(args[args.index("--repo") + 1])) if "--repo" in args else os.getcwd()
if not os.path.isdir(os.path.join(repo, "backend", "app")):
    alt = os.path.expanduser("~/dev/scalp-app")
    if os.path.isdir(os.path.join(alt, "backend", "app")):
        repo = alt
    else:
        die(f"{repo} is not the scalp-app repo (no backend/app) — pass --repo PATH")
say(f"repo: {repo}\nfence: {FENCE}")

# ── parent fences: the code this patches ─────────────────────────────
PARENTS = {"backend/app/api/positions_routes.py": ["POS_DECOMP"],
           "frontend/src/context/MarketDataContext.jsx": ["SPOT_IN_LTPMAP"]}
if "--rollback" not in args:
    for _rel, _fs in PARENTS.items():
        _pf = os.path.join(repo, _rel)
        _txt = open(_pf, encoding="utf-8").read() if os.path.exists(_pf) else ""
        _miss = [f for f in _fs if f not in _txt]
        if _miss:
            die(f"{_rel} lacks {', '.join(_miss)} — pull the latest main first")


def refresh_master():
    """MASTER_SUITE.md and REPO_MAP.md follow the suites on disk (a new uitest file)."""
    for gen, a_, name in (("scripts/regression/master_suite.py", ["refresh"], "MASTER_SUITE.md"),
                          ("scripts/gen_repo_map.py", [], "REPO_MAP.md")):
        g = os.path.join(repo, gen)
        if not os.path.exists(g):
            continue
        r = subprocess.run([sys.executable, g] + a_, cwd=repo, capture_output=True, text=True, timeout=300)
        msg = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()
        say("  " + (msg[-1] if msg else f"{name} refreshed") if r.returncode == 0
            else f"  !! {name} refresh failed — pre-commit will refresh it")


def targets():
    """(item, absolute path, is_build_copy)"""
    out = []
    for it in ITEMS:
        out.append((it, os.path.join(repo, it["path"]), False))
        for a, b in BUILD_COPIES.items():
            if it["path"].startswith(a):
                p = os.path.join(repo, b + it["path"][len(a):])
                if os.path.isdir(os.path.join(repo, b)):        # the build tree exists: new folders too
                    out.append((it, p, True))
    return out


# ── rollback mode ────────────────────────────────────────────────────
if "--rollback" in args:
    later = []
    for it, p, build in targets():
        if build or not os.path.exists(p) or not os.path.exists(p + ".bak-" + FENCE):
            continue
        with open(p, "rb") as f:
            if sha(f.read()) != it["new"]:
                later.append(os.path.relpath(p, repo))
    if later:
        die("cannot roll back — changed again after this script (by a later fix or a local edit): "
            + ", ".join(later) + ". Roll the later fixes back first, newest first. Nothing was changed.")
    n = 0
    for it, p, _ in targets():
        bak = p + ".bak-" + FENCE
        if os.path.exists(bak):
            shutil.copy2(bak, p)
            os.remove(bak)
            n += 1
        elif it["orig"] is None and os.path.exists(p):
            with open(p, "rb") as f:
                if sha(f.read()) == it["new"]:
                    os.remove(p)
                    n += 1
    refresh_master()
    say(f"rolled back {n} file(s)")
    sys.exit(0)

# ── 1. state of every target ─────────────────────────────────────────
plan, done, skipped, later = [], 0, [], []
_applied = False                         # this script's marker is in the tree → it was applied
for it, p, build in targets():
    if not build and os.path.exists(p):
        with open(p, "rb") as f:
            if FENCE.encode() in f.read():
                _applied = True
for it, p, build in targets():
    cur = open(p, "rb").read() if os.path.exists(p) else None
    cs = sha(cur) if cur is not None else None
    rel = os.path.relpath(p, repo)
    if cs == it["new"]:
        done += 1
        continue
    if cs == it["orig"]:
        plan.append((it, p, cur, build))
        continue
    if build:
        skipped.append(rel)              # a stale build copy — the build re-syncs it
        continue
    if cur is None:
        die(f"{rel} is missing")
    if _applied:
        later.append(rel)                # applied, then changed by a later fix
        continue
    die(f"{rel} differs from GitHub main and from the patched version — local edits? "
        f"(commit/stash them or pull main, then re-run)")
if not plan:
    say(f"✓ already applied ({done} file(s) carry {FENCE}"
        + (f"; {len(later)} changed again by later fixes" if later else "") + ") — nothing to do")
    sys.exit(0)
if later:
    die("partly applied: " + ", ".join(later) + " changed after this script while other files are "
        "not patched — check the tree (git status) before going on. Nothing was changed.")

# ── 2. git status: an uncommitted change on a target is a stop sign ──
if "--allow-dirty" not in args:
    try:
        rels = [os.path.relpath(p, repo) for _, p, _, b in plan if not b]
        st = subprocess.run(["git", "status", "--porcelain", "--"] + rels, cwd=repo,
                            capture_output=True, text=True, timeout=30).stdout
        dirty = [l for l in st.splitlines() if l[:2].strip() and not l.startswith("??")]
        # a planned file was just proven byte-identical to its expected base (sha == orig): only other drift stops us.
        _ok = {os.path.relpath(p, repo) for it, p, _c, b in plan if not b and it["orig"] is not None}
        dirty = [l for l in dirty if l[3:].strip() not in _ok]
        if dirty:
            die("uncommitted changes on target files:\n  " + "\n  ".join(dirty) + "\n  (re-run with --allow-dirty to override)")
    except FileNotFoundError:
        say("  (git not found — skipping the status check)")

# ── 3. decode + compile every payload before writing anything ───────
tmp = tempfile.mkdtemp(prefix="pos_blend_")
blobs = {}
for it in ITEMS:
    if it["new"] is None:                # a deletion: nothing to decode
        continue
    b = zlib.decompress(base64.b64decode(it["blob"]))
    if sha(b) != it["new"]:
        die(f"payload for {it['path']} is corrupt")
    blobs[it["path"]] = b
    if it["path"].endswith(".py"):
        f = os.path.join(tmp, it["path"].replace("/", "_"))
        open(f, "wb").write(b)
        try:
            py_compile.compile(f, doraise=True)
        except py_compile.PyCompileError as e:
            die(f"payload {it['path']} does not compile: {e}")
say(f"payloads verified and compiled ({len(ITEMS)} files)")

# ── 4. write, all or nothing ─────────────────────────────────────────
written = []


def restore():
    for p, old in reversed(written):
        try:
            bak = p + ".bak-" + FENCE
            if old is None:
                os.remove(p)
            elif os.path.exists(bak):
                shutil.copy2(bak, p)                 # bytes + mode back (also for a deleted file)
            else:
                open(p, "wb").write(old)
            if os.path.exists(bak):
                os.remove(bak)
        except Exception as e:
            say(f"  !! could not restore {p}: {e}")


try:
    for it, p, cur, build in plan:
        _mode = os.stat(p).st_mode if cur is not None else None
        if cur is not None:
            shutil.copy2(p, p + ".bak-" + FENCE)            # keeps the mode for --rollback
        if it["new"] is None:                # a deletion: backed up above, then removed
            os.remove(p)
            written.append((p, cur))
            say(f"  deleted {os.path.relpath(p, repo)}{'  (build copy)' if build else ''}")
            continue
        t = p + ".tmp-" + FENCE
        os.makedirs(os.path.dirname(p), exist_ok=True)   # a new file may need a new folder
        open(t, "wb").write(blobs[it["path"]])
        if _mode is not None:
            os.chmod(t, _mode)
        os.replace(t, p)
        written.append((p, cur))
        say(f"  wrote {os.path.relpath(p, repo)}{'  (build copy)' if build else ''}")
except Exception as e:
    restore()
    die(f"write failed ({e!r}) — everything restored")
for s_ in skipped:
    say(f"  skipped stale build copy {s_} (the next build re-syncs it)")
refresh_master()

# ── 5. tests ─────────────────────────────────────────────────────────
backend = os.path.join(repo, "backend")
py = next((c for c in (os.path.join(backend, "venv", "bin", "python"), os.path.join(backend, ".venv", "bin", "python"),
                       os.path.join(repo, "venv", "bin", "python"), os.path.join(repo, ".venv", "bin", "python"))
           if os.path.exists(c)), sys.executable)
if "--skip-tests" in args:
    say("tests skipped (--skip-tests)")
else:
    say(f"running tests with {py}")
    env = dict(os.environ, PYTHONPATH=backend, SCALP_TEST_MODE="1")
    env["HOME"] = tempfile.mkdtemp(prefix="apply_home_")   # DEF-113: tests never get the real HOME (CL-22)
    failed, envmiss = [], []
    for where, t in TESTS:
        cwd = backend if where == "backend" else repo
        if not os.path.exists(os.path.join(cwd, t)):
            continue
        try:
            r = subprocess.run(["node" if t.endswith(".mjs") else py, t], cwd=cwd, env=env, capture_output=True, text=True, timeout=900)
            outp = (r.stdout or "") + (r.stderr or "")
        except FileNotFoundError:
            r, outp = None, "ModuleNotFoundError: node is not installed"
        except subprocess.TimeoutExpired:
            r, outp = None, "timeout"
        # the project venv can lag requirements.txt (PyJWT): retry such a suite with this Python
        if (r is not None and r.returncode != 0 and "ModuleNotFoundError" in outp
                and "No module named 'app" not in outp and os.path.abspath(sys.executable) != os.path.abspath(py)):
            try:
                r = subprocess.run([sys.executable, t], cwd=cwd, env=env, capture_output=True, text=True, timeout=900)
                outp = (r.stdout or "") + (r.stderr or "")
            except subprocess.TimeoutExpired:
                r, outp = None, "timeout"
        last = (outp.strip().splitlines() or [""])[-1]
        if r is not None and r.returncode == 0:
            say(f"  ✓ {t}  {last}")
        elif "ModuleNotFoundError" in outp and "No module named 'app" not in outp:
            envmiss.append(t)
            say(f"  ? {t}  could not run here: {last}")
        else:
            failed.append(t)
            say(f"  ✗ {t}\n" + "\n".join("      " + l for l in outp.strip().splitlines()[-25:]))
    if failed:
        restore()
        refresh_master()
        die("tests failed: " + ", ".join(failed) + " — every file restored")
    if envmiss:
        say("  note: some suites need the backend's Python packages; re-run them with that Python")

# ── 5b. JSX parse gate (esbuild from frontend/node_modules, if installed) ──
_esb = os.path.join(repo, "frontend", "node_modules", ".bin", "esbuild")
if os.path.exists(_esb) and "--skip-tests" not in args:
    bad = []
    for it in ITEMS:
        if it["new"] is not None and it["path"].startswith("frontend/src/") and it["path"].endswith((".jsx", ".js")):
            r = subprocess.run([_esb, os.path.join(repo, it["path"]), "--loader:.js=jsx", "--loader:.jsx=jsx",
                                "--log-level=error"], capture_output=True, text=True)
            if r.returncode != 0:
                bad.append(it["path"] + ": " + (r.stderr or "").strip()[:300])
    if bad:
        restore()
        refresh_master()
        die("JSX does not parse — every file restored:\n  " + "\n  ".join(bad))
    say("  ✓ esbuild parsed the changed frontend files")
else:
    say("  (esbuild not installed — the build will compile the frontend)")

shutil.rmtree(tmp, ignore_errors=True)
say(f"\n✓ {FENCE} applied ({len(written)} file(s)).")
say("  App change (backend + header): commit, then release so the machines get it.")
say("  Undo: python3 apply_pos_blend.py --rollback")
