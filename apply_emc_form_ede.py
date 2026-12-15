#!/usr/bin/env python3
# apply_emc_form_ede.py — fence EMC_FORM_EDE_20261215 (parent EMC_BIBLE_EDE_20261212)
# Anbu 15 Dec 2026: "make the Backtest and Settings page fields for EMC default as per the latest EMC bible".
# Bible: EMC_V1_Ember_Bible_EdE_20261212.pdf (Edition E, data to 11 Dec 2026).
#   frontend/src/strategies/emc/emcFormDefaults.js (new)  Edition E form values + one-time move of an old saved form
#   frontend/src/pages/Backtest.jsx   Ember form starts on Edition E (EMA 7/20, SL 31 / TP 100, cutoff 14:00,
#        4 losing trades, no arming 09:30-11:00 and no entries in it, arm delay 0.0075 %, re-arm after TP,
#        expiry day SL 18 / no entries from 13:15). A form saved before this moves to Edition E ONCE, keeping
#        lots, lot size and DTE x lots; later edits are kept. Strategy list label EMA 7/20.
#   frontend/src/pages/Settings.jsx   Ember note: expectancy Rs 3,562/trade (Bible Ed E on data to 11 Dec; was 3,719)
#   frontend/scripts/test_emc_form_defaults.mjs (new)  TC-EMC-0051..0055
# Settings -> Ember (mode, lots, DTE x lots) and the backend defaults are already Edition E (v12.0.63): unchanged.
# Run: python3 apply_emc_form_ede.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, subprocess, sys, tempfile
FENCE, PARENT = "EMC_FORM_EDE_20261215", "EMC_BIBLE_EDE_20261212"
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
EDITS = {
 "frontend/src/pages/Backtest.jsx": [
  [
   "import { fmtIcSl } from \"./backtest/paramFormat\";\n",
   "import { fmtIcSl } from \"./backtest/paramFormat\";\nimport { emcFormFromSaved } from \"../strategies/emc/emcFormDefaults\";   // ── EMC_FORM_EDE_20261215 ──\n"
  ],
  [
   "  try { return JSON.parse(localStorage.getItem(EMC_LS_KEY)) || {}; } catch { return {}; }\n}\n// ── EMC_V1_20261011 END ──",
   "  // ── EMC_FORM_EDE_20261215 ── Edition E defaults; a form saved before 15 Dec 2026 moves to Edition E once (lots kept)\n  try { return emcFormFromSaved(JSON.parse(localStorage.getItem(EMC_LS_KEY))); } catch { return emcFormFromSaved(null); }\n}\n// ── EMC_V1_20261011 END ──"
  ],
  [
   "useState(emcSaved.fast ?? 9);",
   "useState(emcSaved.fast ?? 7);   // ── EMC_FORM_EDE_20261215 ── Bible Ed E"
  ],
  [
   "useState(emcSaved.slow ?? 21);",
   "useState(emcSaved.slow ?? 20);"
  ],
  [
   "useState(emcSaved.sl ?? 20);",
   "useState(emcSaved.sl ?? 31);"
  ],
  [
   "useState(emcSaved.tp ?? 40);",
   "useState(emcSaved.tp ?? 100);"
  ],
  [
   "useState(emcSaved.cutoff ?? \"14:30\");",
   "useState(emcSaved.cutoff ?? \"14:00\");"
  ],
  [
   "useState(emcSaved.maxLoss ?? 0);",
   "useState(emcSaved.maxLoss ?? 4);"
  ],
  [
   "useState(emcSaved.skipFrom ?? \"\");",
   "useState(emcSaved.skipFrom ?? \"09:30\");"
  ],
  [
   "useState(emcSaved.skipTo ?? \"\");",
   "useState(emcSaved.skipTo ?? \"11:00\");"
  ],
  [
   "useState(emcSaved.armHyst ?? 0);",
   "useState(emcSaved.armHyst ?? 0.0075);"
  ],
  [
   "useState(emcSaved.rearmTp ?? false);",
   "useState(emcSaved.rearmTp ?? true);"
  ],
  [
   "useState(emcSaved.blkNoEntry ?? false);",
   "useState(emcSaved.blkNoEntry ?? true);"
  ],
  [
   "useState(emcSaved.expSl ?? 0);",
   "useState(emcSaved.expSl ?? 18);"
  ],
  [
   "useState(emcSaved.expCutoff ?? \"\");",
   "useState(emcSaved.expCutoff ?? \"13:15\");"
  ],
  [
   "localStorage.setItem(EMC_LS_KEY, JSON.stringify({ spotTf: emcSpotTf,",
   "localStorage.setItem(EMC_LS_KEY, JSON.stringify({ ed: \"E\", spotTf: emcSpotTf,"
  ],
  [
   "ema_fast: Number(emcFast) || 9, ema_slow: Number(emcSlow) || 21,",
   "ema_fast: Number(emcFast) || 7, ema_slow: Number(emcSlow) || 20,   // ── EMC_FORM_EDE_20261215 ──"
  ],
  [
   "{ id: \"EMC_V1\", label: \"EMC V1\", sub: \"EMA 9/21 spot→option\" },",
   "{ id: \"EMC_V1\", label: \"EMC V1\", sub: \"EMA 7/20 spot→option\" },   // ── EMC_FORM_EDE_20261215 ──"
  ]
 ],
 "frontend/src/pages/Settings.jsx": [
  [
   "expectancy measured against the backtest's ₹3,719/trade (Edition E) before LIVE.",
   "expectancy measured against the backtest's ₹3,562/trade (Edition E, data to 11 Dec 2026){/* ── EMC_FORM_EDE_20261215 ── */} before LIVE."
  ]
 ]
}
NEW = {
 "frontend/src/strategies/emc/emcFormDefaults.js": "// ── EMC_FORM_EDE_20261215 ── Ember Backtest form defaults = Edition E (Bible EMC_V1_Ember_Bible_EdE_20261212.pdf).\n// The form remembers every field in localStorage (scalp_backtest_emc_v1). A form saved before this change\n// holds the old 2026-10-11 values, so it is moved to Edition E ONCE: the rules reset, lots / lot size /\n// DTE × lots stay. After that the stamp `ed: \"E\"` is saved with the form and later edits are kept.\nexport const EMC_FORM_EDITION = \"E\";\n\nexport const EMC_FORM_DEFAULTS = {\n  spotTf: 5, optTf: 5, fast: 7, slow: 20, optCheck: \"intrabar\", dir: \"BOTH\",\n  selMin: 150, selMax: 200, selPick: \"highest\", fill: \"next_open\", optMinBars: 0, optWarm: 3,\n  sl: 31, tp: 100, trailOn: false, trailTrig: 20, trailGap: 15, xover: true,\n  cutoff: \"14:00\", eod: \"15:15\", maxDay: 0, maxLoss: 4,\n  lots: 1, lotSize: 0, skipExpiry: false, dteMult: \"\", gapCross: true,\n  skipFrom: \"09:30\", skipTo: \"11:00\", carry: false,\n  armHyst: 0.0075, rearmTp: true, blkNoEntry: true, expSl: 18, expCutoff: \"13:15\",\n  leg: \"BUY\", hedgeOn: false, hedgeMax: 5, hedgeSynth: true,\n};\n\nconst KEEP = [\"lots\", \"lotSize\", \"dteMult\"];\n\n// saved = the parsed localStorage object (or anything else). Returns the full form values.\nexport function emcFormFromSaved(saved) {\n  const s = saved && typeof saved === \"object\" && !Array.isArray(saved) ? saved : {};\n  if (s.ed === EMC_FORM_EDITION) return { ...EMC_FORM_DEFAULTS, ...s };\n  const kept = {};\n  for (const k of KEEP) if (s[k] !== undefined && s[k] !== null) kept[k] = s[k];\n  return { ...EMC_FORM_DEFAULTS, ...kept, ed: EMC_FORM_EDITION };\n}\n",
 "frontend/scripts/test_emc_form_defaults.mjs": "// frontend/scripts/test_emc_form_defaults.mjs — ── EMC_FORM_EDE_20261215 ── TC-EMC-0051…0055\n// Ember's Backtest form starts with Edition E (Bible EMC_V1_Ember_Bible_EdE_20261212.pdf); a form saved\n// before the change moves to Edition E once, keeping lots, lot size and DTE × lots.\n//   node frontend/scripts/test_emc_form_defaults.mjs\nimport { readFileSync, writeFileSync, mkdtempSync, rmSync } from \"node:fs\";\nimport { tmpdir } from \"node:os\";\nimport { join, dirname } from \"node:path\";\nimport { fileURLToPath, pathToFileURL } from \"node:url\";\n\nconst HERE = dirname(fileURLToPath(import.meta.url));\nconst tmp = mkdtempSync(join(tmpdir(), \"emcform_\"));\nwriteFileSync(join(tmp, \"m.mjs\"), readFileSync(join(HERE, \"..\", \"src\", \"strategies\", \"emc\", \"emcFormDefaults.js\"), \"utf8\"));\nconst { emcFormFromSaved: F, EMC_FORM_DEFAULTS: D } = await import(pathToFileURL(join(tmp, \"m.mjs\")).href);\nrmSync(tmp, { recursive: true, force: true });\n\nlet fails = 0, ok = 0;\nconst check = (name, got, want) => {\n  const g = JSON.stringify(got), w = JSON.stringify(want);\n  if (g === w) { ok++; console.log(\"  PASS  \" + name); }\n  else { fails++; console.log(\"  FAIL  \" + name + \"  [got \" + g + \", want \" + w + \"]\"); }\n};\nconst pick = (o, ks) => ks.map((k) => o[k]);\nconst E = [\"fast\", \"slow\", \"sl\", \"tp\", \"cutoff\", \"eod\", \"maxLoss\", \"skipFrom\", \"skipTo\", \"blkNoEntry\", \"armHyst\", \"rearmTp\", \"expSl\", \"expCutoff\", \"selMin\", \"selMax\", \"selPick\", \"leg\"];\nconst BIBLE = [7, 20, 31, 100, \"14:00\", \"15:15\", 4, \"09:30\", \"11:00\", true, 0.0075, true, 18, \"13:15\", 150, 200, \"highest\", \"BUY\"];\n\ncheck(\"TC-EMC-0051 nothing saved → the Edition E form of the Bible (EMA 7/20, SL 31 / TP 100, cutoff 14:00, 4 losing trades, no arming 09:30–11:00 and no entries in it, arm delay 0.0075 %, re-arm after TP, expiry day SL 18 / 13:15)\",\n  pick(F(null), E), BIBLE);\ncheck(\"TC-EMC-0052 an old saved form (EMA 9/21, SL 20 / TP 40, 14:30, no blackout, 3 lots, DTE 0:0) → Edition E rules, lots 3 and DTE × lots kept\",\n  [...pick(F({ fast: 9, slow: 21, sl: 20, tp: 40, cutoff: \"14:30\", maxLoss: 0, skipFrom: \"\", skipTo: \"\", lots: 3, lotSize: 0, dteMult: \"0:0\" }), E), F({ lots: 3, dteMult: \"0:0\" }).lots, F({ lots: 3, dteMult: \"0:0\" }).dteMult],\n  [...BIBLE, 3, \"0:0\"]);\ncheck(\"TC-EMC-0053 a form already on Edition E keeps the user's later edits (SL 25, blackout off)\",\n  pick(F({ ...D, ed: \"E\", sl: 25, skipFrom: \"\", skipTo: \"\" }), [\"sl\", \"skipFrom\", \"skipTo\", \"tp\"]), [25, \"\", \"\", 100]);\ncheck(\"TC-EMC-0054 the moved form carries the stamp, so the move happens once\",\n  [F({}).ed, F({ sl: 20 }).ed, F(F({ sl: 20 })).sl], [\"E\", \"E\", 31]);\ncheck(\"TC-EMC-0055 junk in storage (array, string, number) → the Edition E form\",\n  [pick(F([1, 2]), E), pick(F(\"x\"), E), pick(F(7), E)], [BIBLE, BIBLE, BIBLE]);\n\nconsole.log(`\\n${ok} passed, ${fails} failed`);\nprocess.exit(fails ? 1 : 0);\n"
}
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if os.path.exists(p + ".bak-" + FENCE): shutil.copy2(p + ".bak-" + FENCE, p); os.remove(p + ".bak-" + FENCE); n += 1
    for rel in NEW:
        for p in copies(rel):
            if os.path.exists(p) and FENCE in open(p, encoding="utf-8").read(): os.remove(p); n += 1
    print(f"rolled back {n} file(s)"); sys.exit(0)
if PARENT not in open(os.path.join(repo, "frontend/src/pages/Settings.jsx"), encoding="utf-8").read(): die(f"parent fence {PARENT} missing")
plan = []
for rel in EDITS:
    for p in copies(rel):
        cur = open(p, encoding="utf-8").read()
        if FENCE in cur: print("  already applied:", os.path.relpath(p, repo)); continue
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old) != 1: die(f"{os.path.relpath(p, repo)}: expected 1 match, found {new.count(old)}: {old[:60]!r}")
            new = new.replace(old, nw)
        plan.append((p, cur, new))
for rel, body in NEW.items():
    for p in copies(rel):
        if os.path.exists(p) and open(p, encoding="utf-8").read() == body: print("  already applied:", os.path.relpath(p, repo)); continue
        if os.path.exists(p): die(f"{os.path.relpath(p, repo)} exists with other content")
        plan.append((p, None, body))
if not plan: print("ok already applied"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [os.path.relpath(p, repo) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
done = []
def undo():
    for p, cur in done:
        if cur is None: os.remove(p)
        else: open(p, "w", encoding="utf-8").write(cur); os.remove(p + ".bak-" + FENCE)
try:
    for p, cur, new in plan:
        if cur is not None: open(p + ".bak-" + FENCE, "w", encoding="utf-8").write(cur)
        open(p, "w", encoding="utf-8").write(new); done.append((p, cur)); print("  wrote", os.path.relpath(p, repo))
except Exception as e:
    undo(); die(f"write failed {e!r} - restored")
if "--skip-tests" not in args:
    bad = []
    home = tempfile.mkdtemp(prefix="emcform_")
    env = dict(os.environ, HOME=home, TMPDIR=home)
    r = subprocess.run(["node", "frontend/scripts/test_emc_form_defaults.mjs"], cwd=repo, env=env, capture_output=True, text=True)
    print(r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr.strip()[-300:]); bad += [] if r.returncode == 0 else ["test_emc_form_defaults.mjs"]
    shutil.rmtree(home, ignore_errors=True)
    esb = os.path.join(repo, "frontend", "node_modules", ".bin", "esbuild")
    if os.path.exists(esb):
        for rel in list(EDITS) + ["frontend/src/strategies/emc/emcFormDefaults.js"]:
            r = subprocess.run([esb, os.path.join(repo, rel), "--loader:.jsx=jsx", "--loader:.js=jsx", "--log-level=error"], capture_output=True, text=True)
            if r.returncode: bad.append(rel); print(r.stderr[-400:])
        print("  esbuild parse: " + ("ok" if not bad else "FAILED"))
    else: print("  esbuild not found - JSX parse check skipped")
    if bad:
        undo(); die("failed: " + ", ".join(bad) + " - restored")
print(f"ok {FENCE} applied. Next: ./desktop/build-scalp.sh both (frontend), restart the app.")
