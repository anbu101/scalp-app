#!/usr/bin/env python3
# =====================================================================
#  apply_disk_hygiene.py  —  fence DISK_HYGIENE_20261212
#  (on top of TEST_HOME_GUARD_20261127 and ISOLATED_HOME_20261122; main b98fcf1c / v12.0.65)
#
#  TD-206 / DEF-162 / DEF-163: on 12 Dec 2026 the Mac's disk was 93 % full (1.1 GB
#  free) and most of it was this project's leftovers:
#     17 GB  test temp folders in the system temp folder — 5,500 entries, some 880 MB
#            each: every suite builds its packs and fake homes with tempfile.mkdtemp /
#            mkstemp and never removes them; parity packs of killed runs too
#    5.7 GB  Rust build output (target/debug, old bundles and resource copies)
#    690 MB  candle debug TSVs: housekeeping's 7-day rule looked in ~/.scalp-app/state,
#            the logger writes to app/state/logs/debug — it never matched a file
#    350 MB  apply-script backups (*.bak-<FENCE>), 5,700 of them back to September
#
#  What changes:
#   backend/app/__init__.py              _guard_tmp: on a test run every mkdtemp / mkstemp made
#                                        after `import app` is removed at exit (never when frozen;
#                                        SCALP_KEEP_TMP=1 keeps one run's files)
#   backend/app/utils/candle_debug_logger.py   DEBUG_DIR constant: the one folder the TSVs go to
#   backend/app/utils/housekeeping.py    sweeps the logger's folder (and STATE_DIR) for candle_debug_*.tsv
#                                        older than 7 days, and parity_*.db packs older than a day in the
#                                        system temp folder; returns the count
#   scripts/run_suites.py                every suite gets TMPDIR/TEMP/TMP inside its throw-away HOME
#                                        (deleted with it); stale leftovers of earlier runs swept first
#   scripts/disk_cleanup.py              NEW: report / remove stale temp leftovers (prefixes read from
#                                        the sources), old backups, and with --build the regenerable
#                                        build output; --report lists the biggest folders
#   CLAUDE.md                            the disk rule
#   tests: app/utils/test_housekeeping.py (TC-UTIL-0045…0048), app/utils/test_tmp_guard.py
#          (TC-UTIL-0049…0054), scripts/test_disk_cleanup.py (TC-DISK-0001…0008)
#  No trading effect. Backend: restart the app so housekeeping runs with the new paths.
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_disk_hygiene.py
#  Undo:                  python3 apply_disk_hygiene.py --rollback
# =====================================================================
import base64, hashlib, os, py_compile, shutil, subprocess, sys, tempfile, zlib

FENCE = "DISK_HYGIENE_20261212"
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
# (repo-relative suite, cwd relative to the repo)
TESTS = [("backend/app/utils/test_housekeeping.py", "backend"), ("backend/app/utils/test_tmp_guard.py", "backend"),
         ("backend/app/utils/test_test_home_guard.py", "backend"), ("scripts/test_disk_cleanup.py", "")]
PARENT_FENCES = {"backend/app/__init__.py": "TEST_HOME_GUARD_20261127", "scripts/run_suites.py": "ISOLATED_HOME_20261122"}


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

if "--rollback" not in args:
    for _rel, _pf in PARENT_FENCES.items():
        _p = os.path.join(repo, *_rel.split("/"))
        if not os.path.exists(_p) or _pf not in open(_p, encoding="utf-8").read():
            die(f"{_rel} lacks {_pf} — pull main first")

ITEMS = [
{
"path": "backend/app/__init__.py",
"orig": "e9d10d93173922f78a654d44399454b4ffece54a49110f38442c545d6ea1c314",
"new": "c262965bc05acfc7e879a353c1834fdbdf47488e29d5d94318c6be73dc4ebad3",
"blob": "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"
},
{
"path": "backend/app/utils/candle_debug_logger.py",
"orig": "03adceecf1688568f0f8aa6abfb73d6a1c579e6ff2f92a4d6414a373c205e0f8",
"new": "9e602cf192c4a15bff91c0e19d5f025ec805930148232102770aefc23f0cf86f",
"blob": "eNqdVs1u2zgQvvspBgoMS4CjND4UCy9ySNdOY2ybLuK0QLEuBFmiZMKUKJB0HLcboM+wyL2nvlifYB9hh6RkSbWdTVYwLFLzw5nhNz+J4BkUoVowOgeaFVwo+AO3nUQT4lARRTNSUaq9papNQfO0oo1opPrwrlCU5yHrdI7gx8NX/MFoMv09uPz4ejK+GgeDF4OXp4PTQUV0R+OL49OXAw/UggDPCSScxUTorSRwM/0gIeWgeB8EYaGitwQ3mooHzMNoSfK4J2HNxVLbYoV/hQVfSbIkxBgo17iQQBXMNyhJJeRhRvzOaPzq/etgNLmGM+Oz64RFcSIVOnnCeCpPYjJfpY7X6XQiFkoJv4V5zMhIf33D05SIYQfwcRzHvM+LAq055jnbaMOBGR7f0N6+n97A1fjD+BoiEcqFcVeJMNYGkjylOfG3yszicnw+GmvTXLM1NNQYKDlTkTHELOUmm3OGb8bVTDk1L0djZuhtupgpxtcoxLgkLRaShb/MFP4PXgSGxS6tjJC0xRzxPA5ChkfNVxu94GsS47k0xeue5ZbTs7bHJIEgoDlVQeBKwpI+WDuHIJXADRprlt5we4ASm3qjHy3nWzGMgl3sYUBVmoyvTouqsYqECrJ+zteu5+OZid66TvfjcTc77sZ4vztKdUKgbA2QE0icMugGFMEXrffeV/LWQaEnYX3/MfgnSK78bBlT4dqNPLsRK9IHckelCvjSbL22ezSBHD2v9Rhm6XrtILbPWguqEDbkTplb8S3G6gCQu4gUCsbmhXnc1nUE/3x7+Bsuz69HcHE+eTM9vxjDj68PEFMZzhkpAQ8RzwpGFGGbg5G9wky3/hzB8bOfGmR4Yp0eBmjb3TZH6k+8Xi7qJWvI1Euax0Nb02rqgkRLab/+aXA855x9qhkaiTE0tJpk02S4rY9a/lMZCMvVuLiqoJiiMpecrXQwQYYJaRUVQ8835bWhXlgQQWytmROse6Ux/l7NOwmHkKrvCKuktm0XTYKolcjbYMTcwkA/mm2Xw+7bYXfq/ATjElNXXGQho59JfW3g0lzBX7pK4D+VvJ2nFZ/uTmfQcGuva6V7VNIc63seEbeGhzmoDwnjofL2pM/uaVsvdRvUC9SZFe5eSYslVZ/n7WU7EKuf2Qg76EW7mrZjPJm+wxI2egVbY0GuCt22n+st3kOi70od9nZr0/919PEqtGsgKmyGt90FsEgk7u2eyOzFSA1whJRGzG2VCBh6nEcS54vBidboD5J7Z/eG/tP41hltaxmOAa2OXz14rs2x+2ZPblAbETnE0uinj7NgKz3EkLjcQxq+F+Wble/IOyyDtdRPiXJ7euDoeU/ktEPJc9j14PI0fhxuAplxjlNY/IiErfhWpJp/en24CBELB4UaXeBgnE03AC6g17uvZqdthrQxsaZYjesWrsc6HFQdD0IJyWIXXknZ5l0NpoauJ/T27+WEWghehKmen3S3MROqEFy0E7rsA/8CeOdRjA=="
},
{
"path": "backend/app/utils/housekeeping.py",
"orig": "9dbd1ab8852de1d71882952e6f7defb114b1e20cdf15ad7a7e8c06077045d864",
"new": "325f2736c1eef4f9d5bba863c9941fead5856ab4d2ce1e29aead12779d35bce1",
"blob": "eNqVVlFu20YQ/ecpBvRHSUemJNd1UCUKYFuMY8SWBUstkC+aIlcSIYpL7C6t6KfIIfzfc/Q6OUGP0JldkhIlp3UNQ6R2dmfevH0zo5ngK8hDtUiTKSSrnAsFI/xqzcgQh4qpZMUqS/W9BfQZs1SFVmlSbJXPkpRZ5mSY516hklR6+BZQAFk5uRiNgk/3d/7+xijM4pQFMZsW8yDl8zkT1ZGBf/nbdTC4eYBQwtXFcHDrB/WaZR3BYJOFqyQCE8hZc7HEeBnE7AnewLQgzzG+JZlUYZoy4Vq398ZjvwYEbbAxrrSt8eRi4r9gxcOK2ZY+++BP/OHk5n4YDC6+jHHjeQcAjuD78zf8h+aW805w2jk973Z+7lYb1phKt9NDyCJRG5glWZxkcwlzpiBasGiJgNeMYR4pBhVWI+2D4G+JhdLz4Gb8Ofj05frGH/om7Gn3tDI6A//jSff81IUrzfeA6L41bK8RCUPelITJ+HcJiqNTvKC2zrtN3LT19bQBGcUDasFgGiLULP5JArGOKcCMp2R09i/KbaG7jD3RQQ41xy1YL5hg2tnbkzjcgChSBoVEAnBfyvmyh5hgFSrkJYaMqwWFQfjo7/zXDtxdAp+BRmaAOzxj8Ee3o02kSsgpqAiJYlTxxoVFGEOekCqK3AMfQW3QWwmdoJQKRFUaXghLIkGuWa4Qw9qz9vOjezhIurVNtNYXvWi09o7VpRu8qOTQBsEiLmIWIyMqxOVoCY4xBu8xgw/BsRdPSeMEVm4kFqAuwjIHF8GiQ8FW/AmTnG70tUZa/ES4OSeKDPDy5DsI9btahEorc5mkxE3KwietCHDOfkF3BEO24Mw7g+vLFvAMUFkDFgHJzPVgyLWbNJQYLCSme3hPYFjVORCFWILMsyb+3SgYXVx9xo/JxH8YIn12mSHlZu/sONB717KsmM0goJSDOBGOCycfdOvqWViHmLgqRKYXnKo3eVhb9K63u5WHCJPMCuOE+kdPH2pRL8G6y3qIV7RgyRhuCTcStZgpHQyfJpZt2w+aZ3gsDz1q1cmyTGh18QiVtpCQx9rd4zt9EREvMlXflmOqRISJZNL10L+Oo8TGBKS/ZEaVoDuex74mSLjjbq07FHT0IvsakXDvx74QXGw31pv0SlQoPpshv1Wn91DpRO224TuEul/jd0u2DfB+5agB1XDRhxRRaoq9ecqnTsmV674OoPbEhaln1L32ut3XiLhDkL74RAb03GdIp8wzlWQFaxhWeurt0ECzil5Qu6vc0T6pKTouPgJtcfeDGx/vS04PA2snRZYm2dJxD6wVo29I69ViyZGvHwnPmk7zUEqaQEY8kQjlourOmrgFx55KF4dNcLdGylBlPWD9Brs7nQOtj3Es5Vq1OBuw7/N1Rt1SUkfGjjFT6E1Io+usWE0RDLZnI4IyVi3pA+Ecwd9/Pv8FD2xepKHQfq09PhoVa22zV4t+OdRbu6uksb597KEre2uoBdw/HOZml9sAZKbl7pD5/u35VRN3O93SxpjFlVUt6pgUfTBQdqvgP9KvKYhb+2uGgMbPq2NPySe7uXPLyL/81NgeadIzMmNLzwds/OX40LMABfHjMfVaFv+HBnZGwqEODobOS4r40dypdPFC7fwDuW1+oQ=="
},
{
"path": "backend/app/utils/test_housekeeping.py",
"orig": None,
"new": "e40d5b13020eb03b777b3346a64928d114dff378330d264d218b7b4ea3676700",
"blob": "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"
},
{
"path": "backend/app/utils/test_tmp_guard.py",
"orig": None,
"new": "0530707e2ab9950945944671f8cee233727ce8dd6903572f00d7266947611986",
"blob": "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"
},
{
"path": "scripts/run_suites.py",
"orig": "dde6b903cb0e77ade5ace63db226f4b210ff08a17da62df4a849623657267b7c",
"new": "c42540a15504060ef36986d9a7398d24869cf28c51d65ba6fc5532bc94d97a87",
"blob": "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"
},
{
"path": "scripts/disk_cleanup.py",
"orig": None,
"new": "d5cf768433105395965cdbce61edff337cdf17bccf3eb5086712fc188db45977",
"blob": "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"
},
{
"path": "scripts/test_disk_cleanup.py",
"orig": None,
"new": "cefd0727948ede84e896be35b5a4684174608bd2d17f0c49fc3fb477b0e8be6d",
"blob": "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"
},
{
"path": "CLAUDE.md",
"orig": "f3256dd31c2a111dac9ab2f74ee0b07cc3c4543788ab0984d5b80c66fbfdc997",
"new": "69b170858844fb8b10aa3fb2e10e952ee507bc7add6f1d3b26ac30e661c93786",
"blob": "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"
}
]



def targets():
    out = []
    for it in ITEMS:
        out.append((it, os.path.join(repo, it["path"]), False))
        for a, b in BUILD_COPIES.items():
            if it["path"].startswith(a) and os.path.isdir(os.path.join(repo, b)):
                out.append((it, os.path.join(repo, b + it["path"][len(a):]), True))
    return out


# ── rollback mode ─────────────────────────────────────────────────────
if "--rollback" in args:
    later = []
    for it, p, build in targets():
        if build or not os.path.exists(p):
            continue
        if not os.path.exists(p + ".bak-" + FENCE) and it["orig"] is not None:
            continue
        with open(p, "rb") as f:
            if sha(f.read()) != it["new"]:
                later.append(os.path.relpath(p, repo))
    if later:
        die("cannot roll back — changed again after this script (by a later fix or a local edit): "
            + ", ".join(later) + ". Roll the later fixes back first, newest first.")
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
    say(f"rolled back {n} file(s)")
    sys.exit(0)

# ── 1. state of every target ──────────────────────────────────────────
plan, done, skipped, later = [], 0, [], []
_applied = False
for it, p, build in targets():
    if not build and os.path.exists(p) and it["orig"] is not None:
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
        later.append(rel)
        continue
    if it["orig"] is None:
        die(f"{rel} already exists and is not this script's version — move it away first")
    die(f"{rel} differs from main b98fcf1c and from this patch — local edits? "
        f"(commit/stash them or pull main, then re-run)")
if not plan:
    say(f"✓ already applied ({done} file(s) carry {FENCE}"
        + (f"; {len(later)} changed again by later fixes" if later else "") + ") — nothing to do")
    sys.exit(0)
if later:
    die("partly applied: " + ", ".join(later) + " changed after this script while other files are "
        "not patched — check the tree (git status) before going on.")

# ── 2. git status: an uncommitted change on a target is a stop sign ──
if "--allow-dirty" not in args:
    try:
        rels = [os.path.relpath(p, repo) for _, p, _, b in plan if not b]
        st = subprocess.run(["git", "status", "--porcelain", "--"] + rels, cwd=repo,
                            capture_output=True, text=True, timeout=30).stdout
        dirty = [l for l in st.splitlines() if l[:2].strip() and not l.startswith("??")]
        _ok = {os.path.relpath(p, repo) for it, p, _c, b in plan if not b and it["orig"] is not None}
        dirty = [l for l in dirty if l[3:].strip() not in _ok]
        if dirty:
            die("uncommitted changes on target files:\n  " + "\n  ".join(dirty)
                + "\n  (re-run with --allow-dirty to override)")
    except FileNotFoundError:
        say("  (git not found — skipping the status check)")

# ── 3. decode + compile every payload before writing anything ─────────
tmp = tempfile.mkdtemp(prefix="disk_hygiene_")
blobs = {}
for it in ITEMS:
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

# ── 4. write, all or nothing ──────────────────────────────────────────
written = []


def restore():
    for p, old in reversed(written):
        try:
            if old is None:
                os.remove(p)
            else:
                open(p, "wb").write(old)
            bak = p + ".bak-" + FENCE
            if os.path.exists(bak):
                os.remove(bak)
        except Exception as e:
            say(f"  !! could not restore {p}: {e}")


try:
    for it, p, cur, build in plan:
        if cur is not None:
            open(p + ".bak-" + FENCE, "wb").write(cur)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        t = p + ".tmp-" + FENCE
        open(t, "wb").write(blobs[it["path"]])
        os.replace(t, p)
        written.append((p, cur))
        say(f"  wrote {os.path.relpath(p, repo)}{'  (build copy)' if build else ''}")
except Exception as e:
    restore()
    die(f"write failed ({e!r}) — everything restored")
for s_ in skipped:
    say(f"  skipped stale build copy {s_} (the next build re-syncs it)")

# ── 5. tests (throw-away HOME and TMPDIR: a suite never sees ~/.scalp-app, and leaves nothing behind) ──
backend = os.path.join(repo, "backend")
py = next((c for c in (os.path.join(backend, "venv", "bin", "python"), os.path.join(backend, ".venv", "bin", "python"),
                       os.path.join(repo, "venv", "bin", "python"), os.path.join(repo, ".venv", "bin", "python"))
           if os.path.exists(c)), sys.executable)
if "--skip-tests" in args:
    say("tests skipped (--skip-tests)")
else:
    say(f"running tests with {py}")
    env = dict(os.environ, PYTHONPATH=backend, SCALP_TEST_MODE="1")
    env["HOME"] = env["USERPROFILE"] = tempfile.mkdtemp(prefix="disk_hygiene_home_")
    env["TMPDIR"] = env["TEMP"] = env["TMP"] = os.path.join(env["HOME"], "tmp")
    os.makedirs(env["TMPDIR"], exist_ok=True)
    for k in ("SCALP_APP_HOME", "DB_PATH", "SCALP_DATA_DIR", "SCALP_LOG_DIR", "SCALP_STATE_DIR", "SCALP_CONFIG_DIR",
              "SCALP_ZERODHA_DIR", "SCALP_KEEP_TMP"):
        env.pop(k, None)
    failed, envmiss = [], []
    for t, cwd_rel in TESTS:
        full = os.path.join(repo, *t.split("/"))
        if not os.path.exists(full):
            continue
        cwd = os.path.join(repo, cwd_rel) if cwd_rel else repo
        for _py in dict.fromkeys([py, sys.executable]):
            try:
                r = subprocess.run([_py, os.path.relpath(full, cwd)], cwd=cwd, env=env, capture_output=True, text=True,
                                   timeout=900)
                outp = (r.stdout or "") + (r.stderr or "")
            except subprocess.TimeoutExpired:
                r, outp = None, "timeout"
            if not ("ModuleNotFoundError" in outp and "No module named 'app" not in outp):
                break
        last = (outp.strip().splitlines() or [""])[-1]
        if r is not None and r.returncode == 0:
            say(f"  ✓ {t}  {last}")
        elif "ModuleNotFoundError" in outp and "No module named 'app" not in outp:
            envmiss.append(t)
            say(f"  ? {t}  could not run here: {last}")
        else:
            failed.append(t)
            say(f"  ✗ {t}\n" + "\n".join("      " + l for l in outp.strip().splitlines()[-25:]))
    shutil.rmtree(env["HOME"], ignore_errors=True)
    if failed:
        restore()
        die("tests failed: " + ", ".join(failed) + " — every file restored")
    if envmiss:
        say("  note: some suites need the backend's Python packages; re-run them with that Python")

shutil.rmtree(tmp, ignore_errors=True)
say(f"\n✓ {FENCE} applied ({len(written)} file(s)).")
say("  Test runs now remove their own temp files; housekeeping sweeps the candle debug TSVs where they")
say("  really are (restart the backend once so it runs); run_suites gives each suite its own TMPDIR.")
say("  Take back what is already on the disk:  python3 scripts/disk_cleanup.py        (lists it)")
say("                                           python3 scripts/disk_cleanup.py --yes  (removes it; --build too)")
say("  Undo: python3 apply_disk_hygiene.py --rollback")
