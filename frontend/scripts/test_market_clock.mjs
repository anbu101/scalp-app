/* eslint-env node, es2020 */
// frontend/scripts/test_market_clock.mjs — ── MARKET_CLOCK_20261224 ── (DEF-251) TC-CLOCK-0025…0026
//
// The app's own "a restart is risky now" checks follow the 15:45 options close: the REAL functions of the Update banner,
// the Restart App button and the Dashboard's meters, bundled with esbuild and run on a fake clock (the button is also
// drawn and clicked in jsdom).
//   node frontend/scripts/test_market_clock.mjs
// Needs frontend/node_modules (react, react-dom, jsdom, esbuild).
import { createRequire } from "module";
import { readFileSync } from "fs";
import path from "path";
import { fileURLToPath } from "url";

const here = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.join(here, "..", "src");
const require = createRequire(path.join(here, "..", "package.json"));
const { JSDOM } = require("jsdom");
const esbuild = require("esbuild");

let fail = 0;
const tc = (id, name, ok, detail) => {
  if (!ok) fail++;
  console.log(`  ${ok ? "✓" : "✗"} ${id} ${name}${ok ? "" : `: ${JSON.stringify(detail)}`}`);
};

const built = await esbuild.build({
  stdin: { contents: `
import { createRoot } from "react-dom/client";
import { flushSync } from "react-dom";
import RestartAppButton from "./components/RestartAppButton.jsx";
export { inSession } from "./components/calm/calm";
export { isMarketHoursIST } from "./components/UpdateBanner.jsx?open";
export { marketOpenIST } from "./components/RestartAppButton.jsx?open";
export const mount = (el) => { const r = createRoot(el); flushSync(() => r.render(<RestartAppButton />)); return r; };
export { flushSync };`, resolveDir: SRC, loader: "jsx", sourcefile: "entry.jsx" },
  bundle: true, write: false, platform: "browser", format: "cjs", jsx: "automatic", loader: { ".js": "jsx" },
  define: { "process.env.NODE_ENV": '"production"' }, logLevel: "error",
  plugins: [{ name: "open", setup(b) {            // the same file, with its private function exported for this test
    b.onResolve({ filter: /\?open$/ }, (a) => ({ path: path.join(a.resolveDir, a.path.replace("?open", "")), namespace: "open" }));
    b.onLoad({ filter: /.*/, namespace: "open" }, (a) => {
      const fn = a.path.endsWith("UpdateBanner.jsx") ? "isMarketHoursIST" : "marketOpenIST";
      return { contents: `${readFileSync(a.path, "utf8")}\nexport { ${fn} };\n`, loader: "jsx", resolveDir: path.dirname(a.path) };
    });
  } }],
});

const dom = new JSDOM("<!doctype html><html><body></body></html>", { url: "http://127.0.0.1:47321/", pretendToBeVisual: true });
for (const k of ["window", "document", "navigator", "HTMLElement", "Node", "Event", "MouseEvent", "localStorage"]) {
  Object.defineProperty(globalThis, k, { value: k === "window" ? dom.window : dom.window[k], configurable: true, writable: true });
}
globalThis.fetch = dom.window.fetch = async () => ({ ok: true, status: 200, json: async () => ({}) });

const RealDate = Date;
let AT = 0;
class FakeDate extends RealDate {
  constructor(...a) { super(...(a.length ? a : [AT])); }
  static now() { return AT; }
}
const ist = (d, h, m) => RealDate.UTC(2026, 11, d, h, m) - 330 * 60000;      // Tue 22 Dec 2026; the 26th is a Saturday
const at = (t, fn) => { AT = t; globalThis.Date = FakeDate; try { return fn(); } finally { globalThis.Date = RealDate; } };

const mod = { exports: {} };
new Function("module", "exports", "require", built.outputFiles[0].text)(mod, mod.exports, require);
const A = mod.exports;
const on = (fn, times) => times.map(([d, h, m]) => at(ist(d, h, m), fn));

const upd = on(() => A.isMarketHoursIST(), [[22, 8, 59], [22, 9, 0], [22, 15, 31], [22, 15, 45], [22, 15, 46], [26, 11, 0]]);
const rst = on(() => A.marketOpenIST(), [[22, 9, 14], [22, 9, 15], [22, 15, 31], [22, 15, 44], [22, 15, 45], [26, 11, 0]]);
const mtr = [[22, 539], [22, 540], [22, 936], [22, 950], [22, 951], [26, 700]].map(([d, m]) => at(ist(d, 11, 0), () => A.inSession(m)));
tc("TC-CLOCK-0025", "the Update banner and the Restart App button call it market hours until the 15:45 options close (were 15:30), "
  + "and the Dashboard's meters refresh fast until 15:50; not before the open, not on a Saturday",
  JSON.stringify([upd, rst, mtr]) === JSON.stringify([[false, true, true, true, false, false],
    [false, true, true, true, false, false], [false, true, true, true, false, false]]), { upd, rst, mtr });

const words = (d, h, m) => at(ist(d, h, m), () => {
  const el = document.createElement("div");
  document.body.appendChild(el);
  const root = A.mount(el);
  A.flushSync(() => el.querySelector("button").dispatchEvent(new dom.window.MouseEvent("click", { bubbles: true })));
  const t = el.textContent;
  root.unmount();
  return t;
});
const w = [words(22, 15, 40), words(22, 15, 50)];
tc("TC-CLOCK-0026", "pressing Restart App at 15:40 warns that the market is open; at 15:50 it does not",
  /market is open/i.test(w[0]) && !/market is open/i.test(w[1]), w);

console.log(fail ? `\n${fail} FAILED` : "\nALL PASS");
process.exit(fail ? 1 : 0);
