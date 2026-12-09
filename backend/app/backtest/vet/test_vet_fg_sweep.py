"""VET_FG_SWEEP_20261207 — Sweep-builder axes for the VET opening flip guard
(TD-164). The helpers live in frontend/src/pages/backtest/vetFlipGuardSweep.js;
this test bundles that file with esbuild, runs it under node, and checks it
against the backend's own window rule (vet_v1_engine.flip_guard_window_from_cfg).

  TC-VET-0364  window axis tokens: OFF, HH:MM-HH:MM (normalised), bad ones refused
  TC-VET-0365  start / end axis tokens: inside 09:15–15:30 only, normalised to HH:MM
  TC-VET-0366  apply(): window sets / clears the guard; start / end turn it on and
               keep the other end from the form (or the 09:25 / 11:00 default)
  TC-VET-0367  start × end grid: combos with start ≥ end are skipped and named,
               the rest kept in order
  TC-VET-0368  every config the sweep can queue is one the backend accepts, and
               the frontend refuses exactly the windows the backend refuses
  TC-VET-0369  SweepBuilder registers the three VET axes and drops bad combos

Needs node + esbuild (frontend/node_modules/.bin/esbuild); without them it says
SKIPPED and passes (the build gate parses the file anyway).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve()
ROOT = HERE.parents[4]
sys.path.insert(0, str(HERE.parents[3]))
from app.backtest.vet.vet_v1_engine import flip_guard_window_from_cfg  # noqa: E402

JS = ROOT / "frontend" / "src" / "pages" / "backtest" / "vetFlipGuardSweep.js"
SWEEP = ROOT / "frontend" / "src" / "pages" / "backtest" / "SweepBuilder.jsx"

fails = []


def chk(name, cond, detail=None):
    print(("  ok   " if cond else "  FAIL ") + name + ("" if cond else f"  → {detail!r}"))
    if not cond:
        fails.append(name)


# ── TC-VET-0369 ── static: SweepBuilder wires the helpers in ──
src = SWEEP.read_text(encoding="utf-8")
for key, fn in (("vet_fg_window", "parseFgWindow"), ("vet_fg_start", "applyFgStart"),
                ("vet_fg_end", "applyFgEnd")):
    chk(f"TC-VET-0369 SweepBuilder has axis {key} ({fn})",
        f'key: "{key}"' in src and fn in src)
chk("TC-VET-0369 SweepBuilder drops bad flip-guard combos before staging",
    "dropBadFgCombos(baseline, combos" in src and 'from "./vetFlipGuardSweep"' in src)

node = shutil.which("node")
esb = ROOT / "frontend" / "node_modules" / ".bin" / "esbuild"
esbuild = str(esb) if esb.exists() else shutil.which("esbuild")
if not (node and esbuild):
    print("  SKIPPED the node checks (node or esbuild not found)")
    if fails:
        print(f"\n{len(fails)} FAILED"); sys.exit(1)
    print("\nALL TESTS PASSED"); sys.exit(0)

tmp = tempfile.mkdtemp(prefix="vet_fg_sweep_")
bundle = os.path.join(tmp, "fg.cjs")
subprocess.run([esbuild, str(JS), "--bundle", "--format=cjs", "--platform=node",
                f"--outfile={bundle}", "--log-level=error"], check=True)

DRIVER = r"""
const fg = require(process.argv[2]);
const calls = JSON.parse(require("fs").readFileSync(0, "utf8"));
const out = calls.map(([fn, args]) => {
  if (fn === "apply") {                       // [axis, base, value]
    const [axis, base, v] = args; const c = JSON.parse(JSON.stringify(base));
    ({ window: fg.applyFgWindow, start: fg.applyFgStart, end: fg.applyFgEnd })[axis](c, v);
    return c;
  }
  if (fn === "grid") {                        // [base, starts, ends]
    const [base, starts, ends] = args;
    const S = { apply: fg.applyFgStart, fmt: fg.fmtFgStart }, E = { apply: fg.applyFgEnd, fmt: fg.fmtFgEnd };
    const combos = [];
    for (const s of starts) for (const e of ends) combos.push([[S, s], [E, e]]);
    const r = fg.dropBadFgCombos(base, combos, (ov) => ov.map(([a, v]) => a.fmt(v)).join(" · "));
    return { kept: r.kept.map((ov) => ov.map(([, v]) => v)), skipped: r.skipped,
             cfgs: r.kept.map((ov) => { const c = JSON.parse(JSON.stringify(base)); ov.forEach(([a, v]) => a.apply(c, v)); return c; }) };
  }
  return fg[fn](...args);
});
process.stdout.write(JSON.stringify(out));
"""
drv = os.path.join(tmp, "drv.js")
Path(drv).write_text(DRIVER, encoding="utf-8")


def js(calls):
    r = subprocess.run([node, drv, bundle], input=json.dumps(calls), capture_output=True,
                       text=True, timeout=60)
    if r.returncode:
        raise RuntimeError(r.stderr)
    return json.loads(r.stdout)


# ── TC-VET-0364 ── window tokens ──
toks = ["OFF", "off", "09:30-10:00", "9:30-10:00", "09:30 – 10:15", "09:15-15:30",
        "10:00-09:30", "09:30-09:30", "09:00-09:45", "15:00-15:45", "9.30-10", "abc", ""]
r = js([["parseFgWindow", [t]] for t in toks])
chk("TC-VET-0364 OFF / off → guard off", r[0] == {"v": {"on": False}} and r[1] == r[0], r[:2])
chk("TC-VET-0364 09:30-10:00 → on, 09:30–10:00",
    r[2] == {"v": {"on": True, "start": "09:30", "end": "10:00"}}, r[2])
chk("TC-VET-0364 9:30-10:00 normalised to 09:30", r[3] == r[2], r[3])
chk("TC-VET-0364 en dash and spaces accepted", r[4] == {"v": {"on": True, "start": "09:30", "end": "10:15"}}, r[4])
chk("TC-VET-0364 the whole session 09:15-15:30 accepted", r[5].get("v", {}).get("on") is True, r[5])
chk("TC-VET-0364 start after / equal to end, outside the session, or not a time → error",
    all("err" in x for x in r[6:]), r[6:])

# ── TC-VET-0365 ── time tokens ──
r = js([["parseFgTime", [t]] for t in ["9:15", "09:15", "15:30", "10:05", "09:14", "15:31", "24:00", "9", "x"]])
chk("TC-VET-0365 9:15 / 09:15 / 15:30 / 10:05 accepted and normalised",
    [x.get("v") for x in r[:4]] == ["09:15", "09:15", "15:30", "10:05"], r[:4])
chk("TC-VET-0365 09:14, 15:31, 24:00, 9, x refused", all("err" in x for x in r[4:]), r[4:])

# ── TC-VET-0366 ── apply ──
base_off = {"trend_len": 36, "flip_guard_enabled": False, "flip_guard_start": "09:30", "flip_guard_end": "10:00"}
bare = {"trend_len": 36}
r = js([["apply", ["window", base_off, {"on": True, "start": "09:20", "end": "10:15"}]],
        ["apply", ["window", {**base_off, "flip_guard_enabled": True}, {"on": False}]],
        ["apply", ["start", base_off, "09:45"]],
        ["apply", ["end", base_off, "10:30"]],
        ["apply", ["start", bare, "09:20"]],
        ["apply", ["end", bare, "11:00"]]])
chk("TC-VET-0366 window axis turns the guard on with its start / end",
    (r[0]["flip_guard_enabled"], r[0]["flip_guard_start"], r[0]["flip_guard_end"]) == (True, "09:20", "10:15"), r[0])
chk("TC-VET-0366 window OFF turns the guard off", r[1]["flip_guard_enabled"] is False, r[1])
chk("TC-VET-0366 start axis turns it on and keeps the form's end",
    (r[2]["flip_guard_enabled"], r[2]["flip_guard_start"], r[2]["flip_guard_end"]) == (True, "09:45", "10:00"), r[2])
chk("TC-VET-0366 end axis turns it on and keeps the form's start",
    (r[3]["flip_guard_enabled"], r[3]["flip_guard_start"], r[3]["flip_guard_end"]) == (True, "09:30", "10:30"), r[3])
chk("TC-VET-0366 no form values → the other end defaults to 11:00 / 09:25",   # ── VET_FG_LIVE_20261209 ──
    (r[4]["flip_guard_end"], r[5]["flip_guard_start"]) == ("11:00", "09:25"), (r[4], r[5]))
chk("TC-VET-0366 other keys untouched", r[0]["trend_len"] == 36 and r[4]["trend_len"] == 36)

# ── TC-VET-0367 ── grid drops start ≥ end ──
starts, ends = ["09:15", "09:30", "09:45", "10:00"], ["09:45", "10:00", "10:15"]
g = js([["grid", [base_off, starts, ends]]])[0]
want = [[s, e] for s in starts for e in ends if s < e]
chk("TC-VET-0367 kept = every start < end, in grid order", g["kept"] == want, g["kept"])
chk("TC-VET-0367 skipped = the 4 combos with start ≥ end, named",
    len(g["skipped"]) == len(starts) * len(ends) - len(want)
    and "FG from 09:45 · FG to 09:45" in g["skipped"] and "FG from 10:00 · FG to 10:00" in g["skipped"], g["skipped"])

# ── TC-VET-0368 ── frontend rule == backend rule ──
times = [f"{h:02d}:{m:02d}" for h in range(9, 16) for m in range(0, 60, 15)] + ["09:10", "15:30", "9:30", "bad"]
pairs = [(s, e) for s in times for e in times]
fe = js([["fgWindowError", [s, e]] for s, e in pairs])
mism = []
for (s, e), err in zip(pairs, fe):
    w, why = flip_guard_window_from_cfg({"flip_guard_enabled": True, "flip_guard_start": s, "flip_guard_end": e})
    if (err == "") != (w is not None):
        mism.append((s, e, err, w, why))
chk(f"TC-VET-0368 frontend and backend agree on all {len(pairs)} windows", not mism, mism[:5])
bad_cfgs = [c for c in g["cfgs"] if flip_guard_window_from_cfg(c)[0] is None]
chk("TC-VET-0368 every config the grid would queue is accepted by the backend",
    not bad_cfgs and len(g["cfgs"]) == len(want), bad_cfgs[:3])

shutil.rmtree(tmp, ignore_errors=True)
if fails:
    print(f"\n{len(fails)} FAILED")
    sys.exit(1)
print("\nALL TESTS PASSED")
