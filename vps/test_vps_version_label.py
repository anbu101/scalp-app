# vps/test_vps_version_label.py
# ── VPS_VERSION_LABEL_20261208 ── (DEF-144) TC-VPS-0032…0035
# The status bar's version label read only the desktop shell's version (Tauri
# getVersion), so in a browser (a VPS, UI over Tailscale) it was hidden. It now
# falls back to the backend's /system/version. Bundles the real frontend module
# with esbuild and runs it under node; without node / esbuild it says SKIPPED.
#   python3 vps/test_vps_version_label.py      (from the repo root)
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"
OK, FAILS = [0], []


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:400]}]")


node = shutil.which("node")
esb = ROOT / "frontend" / "node_modules" / ".bin" / "esbuild"
esbuild = str(esb) if esb.exists() else shutil.which("esbuild")
if not (node and esbuild):
    print("  SKIPPED (node or esbuild not found)\n\n0 passed, 0 failed")
    sys.exit(0)

T = Path(tempfile.mkdtemp(prefix="vps_verlabel_"))
bundle = T / "appVersion.cjs"
subprocess.run([esbuild, str(SRC / "utils" / "appVersion.js"), "--bundle", "--format=cjs", "--platform=node",
                f"--outfile={bundle}", "--log-level=error"], check=True)
drv = T / "drv.js"
drv.write_text("""
const { resolveAppVersion } = require(process.argv[2]);
const calls = [];
const tauri = (mode) => () => {
  calls.push("tauri");
  if (mode === "throw") throw new TypeError("window.__TAURI_INTERNALS__ is undefined");
  if (mode === "reject") return Promise.reject(new Error("not in tauri"));
  return Promise.resolve(mode);
};
const backend = (mode) => () => {
  calls.push("backend");
  if (mode === "down") return Promise.reject(new Error("Failed to fetch"));
  return Promise.resolve(mode);
};
(async () => {
  const out = {};
  const run = async (k, t, b) => { calls.length = 0; out[k] = [await resolveAppVersion(tauri(t), backend(b)), [...calls]]; };
  await run("browser_throw", "throw", { current_version: "12.0.53", update_available: false });
  await run("browser_reject", "reject", { current_version: "v12.0.53" });
  await run("desktop", "12.0.55", { current_version: "12.0.40" });
  await run("none", "reject", "down");
  await run("null", "reject", { current_version: null });
  process.stdout.write(JSON.stringify(out));
})();
""")
r = subprocess.run([node, str(drv), str(bundle)], capture_output=True, text=True, timeout=60)
out = json.loads(r.stdout or "{}")

check("TC-VPS-0032 in a browser (VPS: no desktop shell, Tauri's call throws or rejects) the status bar shows the "
      "backend's version (v12.0.53) instead of nothing",
      out.get("browser_throw") == ["12.0.53", ["tauri", "backend"]]
      and out.get("browser_reject") == ["12.0.53", ["tauri", "backend"]], (out, r.stderr[-300:]))
check("TC-VPS-0033 in the desktop app the shell's own version is shown and the backend is not asked",
      out.get("desktop") == ["12.0.55", ["tauri"]], out)
check("TC-VPS-0034 neither answers (backend unreachable, or no version yet): no label and no error",
      out.get("none") == [None, ["tauri", "backend"]] and out.get("null") == [None, ["tauri", "backend"]], out)

sb = (SRC / "components" / "StatusBar.jsx").read_text()
entry = T / "entry.jsx"
entry.write_text(f'export {{ default }} from {json.dumps(str(SRC / "components" / "StatusBar.jsx"))};\n')
b = subprocess.run([esbuild, str(entry), "--bundle", "--format=cjs", "--platform=node", "--loader:.js=jsx",
                    "--loader:.jsx=jsx", "--loader:.css=empty", f"--outfile={T / 'sb.cjs'}", "--log-level=error"],
                   capture_output=True, text=True)
check("TC-VPS-0035 the status bar uses resolveAppVersion(getVersion, getSystemVersion) (not Tauri alone) and "
      "still bundles",
      "resolveAppVersion(getVersion, getSystemVersion).then(setAppVersion)" in sb
      and "getVersion().then(setAppVersion)" not in sb and b.returncode == 0, b.stderr[-400:])

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
