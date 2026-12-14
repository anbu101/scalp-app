#!/usr/bin/env python3
# =====================================================================
#  apply_ic_adj_grid.py  —  fence IC_ADJ_GRID_20261214
#  (on top of IC4_ED2_20261213 / TD-208 — Icefield Edition 2 must be applied)
#
#  TD-215 / DEF-165 (14 Dec 2026, Anbu: "I'm not able to see the value in the settings page.
#  Need to re-work this design. And set the default settings for IC4 in my system.")
#
#  1  Settings → Iron Condor V2 / V4 → Adjustment: the eight-column grid squeezed the SL and
#     TP number boxes to nothing (the %/pts drop-down took a fixed 58 px, the box shrank to its
#     padding). The grid is turned sideways: one row per field (Lots, Prem ≤ ₹, SL, TP, Trail
#     arm %, Trail %), one column per side (L1·ADJ B·CE, L2·ADJ B·PE), the On box beside each
#     side's name, and every number box at least 56 px wide.
#  2  strategy_loader: the Edition 2 migration of an IC_V4.json (IC4_ED2_20261213) ran in memory
#     on every load and never saved the file, so the file kept Edition 1's values and the audit
#     log got the same line on every read (≈ 44,000 lines in a day). The decision is now saved
#     into the file once (only the adjustment / cutoff keys it decides; everything else as the
#     user saved it), so the next load reads Edition 2 straight from the file and logs nothing.
#     A failed save logs once per run and the in-memory migration still applies.
#
#   frontend/src/pages/Settings.jsx                 adjustment grid, sideways
#   backend/app/config/strategy_loader.py           the IC_V4 Edition 2 migration is saved once
#   backend/app/config/test_ic4_icefield_config.py  TC-IC4-0207 / 0208 (new)
#
#  Run ONLY this script:  cd ~/dev/scalp-app && python3 apply_ic_adj_grid.py
#  Undo:                  python3 apply_ic_adj_grid.py --rollback
#  Flags: --repo PATH, --skip-tests, --force
# =====================================================================
import os
import shutil
import subprocess
import sys
import tempfile

FENCE = "IC_ADJ_GRID_20261214"
PARENT = "IC4_ED2_20261213"
BUILD_COPIES = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
TESTS = ["app/config/test_ic4_icefield_config.py", "app/config/test_ic_split_invariants.py"]

args = sys.argv[1:]


def say(m):
    print(m, flush=True)


def die(m):
    say("✗ " + m)
    sys.exit(1)


repo = os.getcwd()
if "--repo" in args:
    repo = os.path.abspath(args[args.index("--repo") + 1])
if not os.path.isdir(os.path.join(repo, "backend", "app")):
    die(f"{repo} is not the scalp-app repo (no backend/app) — pass --repo PATH")
say(f"repo: {repo}\nfence: {FENCE}")

# ─────────────────────────────────────────────────────────────────────
# the edits: path → [(old, new, count)]  (old must occur exactly `count` times)
# ─────────────────────────────────────────────────────────────────────
EDITS = {}

EDITS["backend/app/config/strategy_loader.py"] = [
    (
        '''            write_audit_log("[CONFIG][IC_V4] Edition 2: adjustment buys cap 120/88, trailing target 75/25, "
                            "second condor by 14:30 (file was on Edition 1's values)")
        else:
            for _s in ("L1", "L2"):
                merged["adjust"][_s].update({"trail_arm": 0, "trail_pct": 0})
''',
        '''        else:
            for _s in ("L1", "L2"):
                merged["adjust"][_s].update({"trail_arm": 0, "trail_pct": 0})
        # ── IC_ADJ_GRID_20261214 ── save the decision into the file, once: only the keys
        # it decides (adjustment cap / TP / trail, second-condor cutoff); everything else
        # stays as the user saved it. The next load has trail_arm and skips this block,
        # so the line below is logged once, not on every read (DEF-165).
        _own = deepcopy(cfg)
        for _s in ("L1", "L2"):
            _own["adjust"][_s] = {**(_own["adjust"].get(_s) or {}),
                                  **{k: merged["adjust"][_s][k] for k in ("premium_max", "tp_val", "trail_arm", "trail_pct")
                                     if k in merged["adjust"][_s]}}
        if _ed1:
            _own["second_condor"] = {**(_own.get("second_condor") or {}), "cutoff": merged["second_condor"]["cutoff"]}
        try:
            save_strategy_config(strategy_id, _own)
            write_audit_log("[CONFIG][IC_V4] Edition 2: adjustment buys cap 120/88, trailing target 75/25, "
                            "second condor by 14:30 (file was on Edition 1's values; saved)" if _ed1 else
                            "[CONFIG][IC_V4] trail keys saved at 0 / 0 (hand-edited adjustment values kept)")
        except Exception as _e:
            if "IC_V4" not in _IC4_ED2_SAVE_WARNED:
                _IC4_ED2_SAVE_WARNED.add("IC_V4")
                write_audit_log(f"[CONFIG][IC_V4] Edition 2 migration applied in memory; the file could not be "
                                f"saved ({_e!r}) — it is retried on the next load")
''', 1),
    (
        '''def save_strategy_config(strategy_id: str, cfg: dict):''',
        '''_IC4_ED2_SAVE_WARNED = set()   # ── IC_ADJ_GRID_20261214 ── a failed migration save is logged once per run


def save_strategy_config(strategy_id: str, cfg: dict):''', 1),
]

EDITS["backend/app/config/test_ic4_icefield_config.py"] = [
    (
        '''def test_tc_ic4_0203_own_file_wins(sdir):''',
        '''# ── IC_ADJ_GRID_20261214 ── the migration is saved into the file once (DEF-165)
def _audit(monkeypatch):
    lines = []
    monkeypatch.setattr(L, "write_audit_log", lambda m, *a, **k: lines.append(m))
    return lines


def test_tc_ic4_0207_edition1_file_is_saved_as_edition2_once(sdir, monkeypatch):
    lines = _audit(monkeypatch)
    own = _ed1_file(sdir)
    own["rsi_hold"]["enabled"] = False                       # a user's own choice elsewhere in the file
    (sdir / "IC_V4.json").write_text(json.dumps(own))
    _load("IC_V4")
    f = json.loads((sdir / "IC_V4.json").read_text())
    assert f["adjust"]["L1"]["premium_max"] == 120 and f["adjust"]["L2"]["premium_max"] == 88
    for _s in ("L1", "L2"):
        assert f["adjust"][_s]["tp_val"] == 0
        assert f["adjust"][_s]["trail_arm"] == 75 and f["adjust"][_s]["trail_pct"] == 25
    assert f["second_condor"]["cutoff"] == "14:30"
    assert f["trade_execution_mode"] == "PAPER" and f["rsi_hold"]["enabled"] is False
    c = _load("IC_V4")
    assert c["adjust"]["L1"]["trail_arm"] == 75 and c["second_condor"]["cutoff"] == "14:30"
    assert sum("Edition 2" in m for m in lines) == 1, lines


def test_tc_ic4_0208_hand_edited_file_saves_trail_off_keeps_values(sdir, monkeypatch):
    lines = _audit(monkeypatch)
    _ed1_file(sdir, premium_max=95, tp_val=150)
    _load("IC_V4")
    f = json.loads((sdir / "IC_V4.json").read_text())
    assert f["adjust"]["L1"]["premium_max"] == 95 and f["adjust"]["L1"]["tp_val"] == 150
    assert f["adjust"]["L2"]["premium_max"] == 88 and f["adjust"]["L2"]["tp_val"] == 90
    for _s in ("L1", "L2"):
        assert f["adjust"][_s]["trail_arm"] == 0 and f["adjust"][_s]["trail_pct"] == 0
    assert f["second_condor"]["cutoff"] == "14:00"
    _load("IC_V4")
    assert len([m for m in lines if "[CONFIG][IC_V4]" in m]) == 1, lines


def test_tc_ic4_0203_own_file_wins(sdir):''', 1),
]

EDITS["frontend/src/pages/Settings.jsx"] = [
    (
        '''                <div style={{ display: "grid", gridTemplateColumns: "72px 62px 1fr 1fr 1fr 1fr 1fr 1fr", gap: 6, alignItems: "center", fontSize: 11, opacity: icV1Config.adjust_on_sl ? 1 : 0.45 }}>
                  <span style={{ color: colors.text.muted }}>Source</span>
                  <span style={{ color: colors.text.muted }}>On</span>
                  <span style={{ color: colors.text.muted }}>Lots</span>
                  <span style={{ color: colors.text.muted }}>Prem ≤ ₹</span>
                  <span style={{ color: colors.text.muted }}>SL</span>
                  <span style={{ color: colors.text.muted }}>TP</span>
                  <span style={{ color: colors.text.muted }} title="Trailing target arms once the buy is this % above its entry (0 = off)">Trail arm %</span>
                  <span style={{ color: colors.text.muted }} title="Armed, the buy closes at the first minute close this % under its best close">Trail %</span>
                  {["L1", "L2"].map((side) => {
                    const a = (icV1Config.adjust || {})[side] || {};
                    const dis = !icV1Config.adjust_on_sl || !a.enabled;
                    return (<Fragment key={side}>
                      <span style={{ fontWeight: 700, color: colors.text.primary }}>
                        {side}·ADJ <span style={{ color: "#10b981", fontWeight: 600 }}>B·{side === "L1" ? "CE" : "PE"}</span>
                      </span>
                      <input type="checkbox" checked={!!a.enabled}
                        disabled={!icV1Config.adjust_on_sl}
                        onChange={(e) => updateICAdjust(side, "enabled", e.target.checked)} />
                      <Input type="number" min="0" disabled={dis} value={a.lots ?? 24}
                        onChange={(e) => updateICAdjust(side, "lots", Math.max(0, Number(e.target.value)))} />
                      <Input type="number" min="0" step="0.5" disabled={dis} value={a.premium_max ?? 85}
                        onChange={(e) => updateICAdjust(side, "premium_max", Math.max(0, Number(e.target.value)))} />
                      <div style={{ display: "flex", gap: 3 }}>
                        <Input type="number" min="0" disabled={dis} value={a.sl_val ?? 25}
                          onChange={(e) => updateICAdjust(side, "sl_val", Math.max(0, Number(e.target.value)))} />
                        <Select value={a.sl_mode || "pct"} disabled={dis}
                          onChange={(e) => updateICAdjust(side, "sl_mode", e.target.value)} style={{ width: 58 }}>
                          <option value="pct">%</option><option value="pts">pts</option>
                        </Select>
                      </div>
                      <div style={{ display: "flex", gap: 3 }}>
                        <Input type="number" min="0" disabled={dis} value={a.tp_val ?? 0}
                          onChange={(e) => updateICAdjust(side, "tp_val", Math.max(0, Number(e.target.value)))} />
                        <Select value={a.tp_mode || "pct"} disabled={dis}
                          onChange={(e) => updateICAdjust(side, "tp_mode", e.target.value)} style={{ width: 58 }}>
                          <option value="pct">%</option><option value="pts">pts</option>
                        </Select>
                      </div>
                      {/* ── IC4_ED2_20261213 ── T */}
                      <Input type="number" min="0" disabled={dis} value={a.trail_arm ?? 0}
                        onChange={(e) => updateICAdjust(side, "trail_arm", Math.max(0, Number(e.target.value)))} />
                      <Input type="number" min="0" disabled={dis} value={a.trail_pct ?? 0}
                        onChange={(e) => updateICAdjust(side, "trail_pct", Math.max(0, Number(e.target.value)))} />
                    </Fragment>);
                  })}
                </div>''',
        '''                {/* ── IC_ADJ_GRID_20261214 ── one row per field, one column per side: every box keeps
                    its width (the 8-column grid squeezed SL / TP to nothing, DEF-165) */}
                <div style={{ display: "grid", gridTemplateColumns: "minmax(64px, 0.7fr) minmax(116px, 1fr) minmax(116px, 1fr)", columnGap: 8, rowGap: 6, alignItems: "center", fontSize: 11, opacity: icV1Config.adjust_on_sl ? 1 : 0.45 }}>
                  <span style={{ color: colors.text.muted }}>Adjustment buy</span>
                  {["L1", "L2"].map((side) => {
                    const a = (icV1Config.adjust || {})[side] || {};
                    return (
                      <label key={side} style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 700, color: colors.text.primary, cursor: icV1Config.adjust_on_sl ? "pointer" : "default" }}>
                        <input type="checkbox" checked={!!a.enabled}
                          disabled={!icV1Config.adjust_on_sl}
                          onChange={(e) => updateICAdjust(side, "enabled", e.target.checked)} />
                        {side}·ADJ <span style={{ color: "#10b981", fontWeight: 600 }}>B·{side === "L1" ? "CE" : "PE"}</span>
                        <span style={{ color: colors.text.muted, fontWeight: 400 }}>{a.enabled ? "on" : "off"}</span>
                      </label>
                    );
                  })}
                  {[
                    { key: "lots", label: "Lots", def: 24, step: "1" },
                    { key: "premium_max", label: "Prem ≤ ₹", def: 85, step: "0.5", title: "Buy the richest premium at or under this" },
                    { key: "sl_val", label: "SL", def: 25, step: "1", mode: "sl_mode" },
                    { key: "tp_val", label: "TP", def: 0, step: "1", mode: "tp_mode", title: "Fixed target; 0 = none (run on the trail alone)" },
                    { key: "trail_arm", label: "Trail arm %", def: 0, step: "1", title: "Trailing target arms once the buy's minute close is this % above its entry (0 = off)" },
                    { key: "trail_pct", label: "Trail %", def: 0, step: "1", title: "Armed, the buy closes at the first minute close this % under its best close" },
                  ].map((row) => (
                    <Fragment key={row.key}>
                      <span style={{ color: colors.text.muted }} title={row.title}>{row.label}</span>
                      {["L1", "L2"].map((side) => {
                        const a = (icV1Config.adjust || {})[side] || {};
                        const dis = !icV1Config.adjust_on_sl || !a.enabled;
                        const num = (
                          <Input type="number" min="0" step={row.step} disabled={dis} value={a[row.key] ?? row.def}
                            onChange={(e) => updateICAdjust(side, row.key, Math.max(0, Number(e.target.value)))}
                            style={{ flex: "1 1 auto", minWidth: 56, width: 0 }} />
                        );
                        return (
                          <div key={side} style={{ display: "flex", gap: 4, minWidth: 0 }}>
                            {num}
                            {row.mode && (
                              <Select value={a[row.mode] || "pct"} disabled={dis}
                                onChange={(e) => updateICAdjust(side, row.mode, e.target.value)} style={{ flex: "0 0 56px", padding: "5px 4px" }}>
                                <option value="pct">%</option><option value="pts">pts</option>
                              </Select>
                            )}
                          </div>
                        );
                      })}
                    </Fragment>
                  ))}
                </div>''', 1),
]


# ─────────────────────────────────────────────────────────────────────
def targets():
    out = []
    for rel in EDITS:
        out.append((rel, os.path.join(repo, rel), False))
        for a, b in BUILD_COPIES.items():
            if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
                out.append((rel, os.path.join(repo, b + rel[len(a):]), True))
    return out


def apply_edits(rel, text):
    for old, new, cnt in EDITS[rel]:
        n = text.count(old)
        if n != cnt:
            return None, f"expected {cnt} match(es), found {n}: {old.strip().splitlines()[0][:90]!r}"
        text = text.replace(old, new)
    return text, None


# ── rollback ──────────────────────────────────────────────────────────
if "--rollback" in args:
    n = 0
    for rel, p, _b in targets():
        bak = p + ".bak-" + FENCE
        if os.path.exists(bak):
            shutil.copy2(bak, p)
            os.remove(bak)
            n += 1
    say(f"rolled back {n} file(s)")
    sys.exit(0)

# ── 1. parent fence ───────────────────────────────────────────────────
_lp = os.path.join(repo, "backend", "app", "config", "strategy_loader.py")
if PARENT not in open(_lp, encoding="utf-8").read():
    die(f"strategy_loader.py lacks {PARENT} — run apply_ic4_edition2.py first")

# ── 2. git status: an uncommitted change on a target is a stop sign ──
try:
    st = subprocess.run(["git", "status", "--porcelain", "--"] + list(EDITS), cwd=repo,
                        capture_output=True, text=True, timeout=60).stdout
except Exception:
    st = ""
dirty = [l for l in st.splitlines() if l.strip() and not l.endswith(".bak-" + FENCE)]
if dirty and "--force" not in args:
    die("uncommitted changes on a target (commit or stash first, or --force):\n  " + "\n  ".join(dirty))

# ── 3. plan: every edit must match before anything is written ─────────
plan, skipped, done = [], [], []
for rel, p, build in targets():
    if not os.path.exists(p):
        if build:
            skipped.append(os.path.relpath(p, repo))
            continue
        die(f"missing target {rel}")
    cur = open(p, encoding="utf-8").read()
    if FENCE in cur:
        done.append(os.path.relpath(p, repo))
        continue
    new, err = apply_edits(rel, cur)
    if new is None:
        if build:
            skipped.append(f"{os.path.relpath(p, repo)} ({err})")
            continue
        die(f"{rel}: {err}")
    if rel.endswith(".py"):
        try:
            compile(new, rel, "exec")
        except SyntaxError as e:
            die(f"{rel} would not compile after the edit: {e}")
    plan.append((rel, p, cur, new, build))
for d in done:
    say(f"  already applied: {d}")
if not plan:
    say(f"✓ {FENCE} already applied everywhere — nothing to do")
    sys.exit(0)

# ── 4. write, all or nothing ──────────────────────────────────────────
written = []


def restore():
    for p, old in reversed(written):
        try:
            open(p, "w", encoding="utf-8").write(old)
            bak = p + ".bak-" + FENCE
            if os.path.exists(bak):
                os.remove(bak)
        except Exception as e:
            say(f"  !! could not restore {p}: {e}")


try:
    for rel, p, cur, new, build in plan:
        open(p + ".bak-" + FENCE, "w", encoding="utf-8").write(cur)
        t = p + ".tmp-" + FENCE
        open(t, "w", encoding="utf-8").write(new)
        os.replace(t, p)
        written.append((p, cur))
        say(f"  wrote {os.path.relpath(p, repo)}{'  (build copy)' if build else ''}")
except Exception as e:
    restore()
    die(f"write failed ({e!r}) — everything restored")
for s_ in skipped:
    say(f"  skipped stale build copy {s_} (the next build re-syncs it)")

# ── 5. tests (throw-away HOME: a suite never sees ~/.scalp-app) ─────────
backend = os.path.join(repo, "backend")
py = next((c for c in (os.path.join(backend, "venv", "bin", "python"), os.path.join(backend, ".venv", "bin", "python"),
                       os.path.join(repo, "venv", "bin", "python"), os.path.join(repo, ".venv", "bin", "python"))
           if os.path.exists(c)), sys.executable)
if "--skip-tests" in args:
    say("tests skipped (--skip-tests)")
else:
    say(f"running tests with {py}")
    env = dict(os.environ, PYTHONPATH=backend, SCALP_TEST_MODE="1")
    env["HOME"] = tempfile.mkdtemp(prefix="ic_adj_grid_home_")
    env["TMPDIR"] = env["HOME"]
    failed, envmiss = [], []
    for t in TESTS:
        if not os.path.exists(os.path.join(backend, t)):
            continue
        try:
            _pyt = t.startswith(("app/engine/ic/", "app/config/"))
            if _pyt:
                _pp = next((c for c in (py, shutil.which("python3") or "") if c and subprocess.run(
                    [c, "-c", "import pytest"], capture_output=True).returncode == 0), None)
                if _pp is None:
                    envmiss.append(t)
                    say(f"  ? {t}  no Python with pytest here — run: python3 scripts/run_suites.py backend/{t}")
                    continue
                _cwd = backend if t.startswith("app/config/") else os.path.join(backend, os.path.dirname(t))
                _arg = t if _cwd == backend else os.path.basename(t)
                r = subprocess.run([_pp, "-m", "pytest", "-q", "-p", "no:cacheprovider", _arg],
                                   cwd=_cwd, env=env, capture_output=True, text=True, timeout=900)
            else:
                r = subprocess.run([py, t], cwd=backend, env=env, capture_output=True, text=True, timeout=900)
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
            say(f"  ✗ {t}\n" + "\n".join("      " + l for l in outp.strip().splitlines()[-30:]))
    shutil.rmtree(env["HOME"], ignore_errors=True)
    if failed:
        restore()
        die("tests failed: " + ", ".join(failed) + " — every file restored")
    if envmiss:
        say("  note: some suites need the backend's Python packages; re-run them with that Python")

# ── 5b. JSX parse gate (esbuild from frontend/node_modules, if installed) ──
_esb = os.path.join(repo, "frontend", "node_modules", ".bin", "esbuild")
if os.path.exists(_esb) and "--skip-tests" not in args:
    bad = []
    for rel in EDITS:
        if rel.startswith("frontend/src/") and rel.endswith((".jsx", ".js")):
            r = subprocess.run([_esb, os.path.join(repo, rel), "--loader:.js=jsx", "--loader:.jsx=jsx",
                                "--log-level=error"], capture_output=True, text=True)
            if r.returncode != 0:
                bad.append(rel + ": " + (r.stderr or "").strip()[:300])
    if bad:
        restore()
        die("JSX does not parse — every file restored:\n  " + "\n  ".join(bad))
    say("  ✓ esbuild parsed the changed frontend files")
else:
    say("  (esbuild not installed — the build will compile the frontend)")

say(f"\n✓ {FENCE} applied ({len(written)} file(s)). Next: ./desktop/build-scalp.sh both, then restart the app.")
say("  Settings → Iron Condor V2 / V4 → Adjustment is now one row per field and one column per side,")
say("  so every value (SL and TP included) is readable. An IC_V4.json still on Edition 1's values is")
say("  saved as Edition 2 on its next load (once); a hand-edited one is saved with the trail at 0 / 0.")
