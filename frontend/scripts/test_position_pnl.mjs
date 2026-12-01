// frontend/scripts/test_position_pnl.mjs — ── POS_BLEND_20261201 ── (DEF-124) TC-POSPNL-0007…0009
// The header's Today P&L re-prices open broker positions every 500 ms from the LTP map.
// It must use the open leg's own price (pnl_avg), not Kite's blended average_price
// (1 Dec, Dhivakar: 198.80 + 101.95 → 150.375, header ₹3,148 below the Dashboard MTM).
//   node frontend/scripts/test_position_pnl.mjs
import { readFileSync, writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const tmp = mkdtempSync(join(tmpdir(), "pospnl_"));
writeFileSync(join(tmp, "m.mjs"), readFileSync(join(HERE, "..", "src", "context", "positionPnl.js"), "utf8"));
const { livePnl } = await import(pathToFileURL(join(tmp, "m.mjs")).href);

let fails = 0, ok = 0;
const check = (name, got, want) => {
  const g = JSON.stringify(got), w = JSON.stringify(want);
  if (g === w) { ok++; console.log("  PASS  " + name); }
  else { fails++; console.log("  FAIL  " + name + "  [got " + g + ", want " + w + "]"); }
};
const r2 = (x) => Math.round(x * 100) / 100;
const BLEND = { tradingsymbol: "NIFTY26D0126000PE", quantity: -65, average_price: 150.375, pnl_avg: 198.8, pnl: 5694 };

check("TC-POSPNL-0007 the 1 Dec row at LTP 111.20 → (198.80 − 111.20) × −65 = +5,694, not +2,546.38",
  r2(livePnl(BLEND, 111.2)), 5694);
check("TC-POSPNL-0008 an older backend (no pnl_avg) → Kite's average_price, as before",
  r2(livePnl({ ...BLEND, pnl_avg: undefined }, 111.2)), 2546.38);
check("TC-POSPNL-0009 no LTP in the map → the backend's own pnl; a long hedge prices up from its avg",
  [livePnl(BLEND, null), livePnl(BLEND, undefined), r2(livePnl({ quantity: 65, average_price: 5.2, pnl_avg: 5.2 }, 0.65))],
  [5694, 5694, -295.75]);

console.log(`\n${ok} passed, ${fails} failed`);
process.exit(fails ? 1 : 0);
