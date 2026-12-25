// frontend/scripts/test_ready_stops.mjs — ── READY_HEDGE_STOPS_20261130 ── (DEF-122) TC-RDY-0024…0030
// The "Carried stops at broker" row: IC hedge wings that carry no stop by design are not counted
// as missing stops (Dhivakar 30 Nov 07:5x: "2 of 4 armed" in red, both stops live at Kite).
//   node frontend/scripts/test_ready_stops.mjs
import { readFileSync, writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const tmp = mkdtempSync(join(tmpdir(), "readystops_"));
writeFileSync(join(tmp, "m.mjs"), readFileSync(join(HERE, "..", "src", "components", "calm", "readyStops.js"), "utf8"));
const { stopsSummary: S } = await import(pathToFileURL(join(tmp, "m.mjs")).href);

let fails = 0, ok = 0;
const check = (name, got, want) => {
  const g = JSON.stringify(got), w = JSON.stringify(want);
  if (g === w) { ok++; console.log("  PASS  " + name); }
  else { fails++; console.log("  FAIL  " + name + "  [got " + g + ", want " + w + "]"); }
};
const IC = (o) => [{ id: "IC_V2", legs: 4, with_stop: 2, no_stop: 2, armed: 2, ...o }];

check("TC-RDY-0024 Dhivakar's carry: 2 stops armed + 2 hedge wings → green '2 of 2 armed · 2 hedges need none'",
  S(IC(), { zOk: true }), ["ok", "2 of 2 armed · 2 hedges need none"]);
check("TC-RDY-0025 one of the 2 stops gone at Kite → red '1 of 2 armed'",
  S(IC({ armed: 1 }), { zOk: true }), ["bad", "1 of 2 armed · 2 hedges need none"]);
check("TC-RDY-0026 a missing stop on a SELL still counts (no_stop 0: 1 of 2 armed is red)",
  S([{ id: "IC_V2", legs: 2, with_stop: 1, no_stop: 0, armed: 1 }], { zOk: true }), ["bad", "1 of 2 armed"]);
check("TC-RDY-0027 before the Kite login → amber 'log in to Zerodha to check'; after it, not readable → 'Kite list not readable yet'",
  [S(IC({ armed: null })), S(IC({ armed: null }), { zOk: true })],
  [["warn", "log in to Zerodha to check"], ["warn", "Kite list not readable yet"]]);
check("TC-RDY-0028 only hedge wings carried → green 'none needed', one wing is singular",
  [S([{ id: "IC_V2", legs: 2, with_stop: 0, no_stop: 2, armed: 0 }]), S([{ id: "IC_V2", legs: 2, with_stop: 1, no_stop: 1, armed: 1 }])],
  [["ok", "none needed · 2 hedges need none"], ["ok", "1 of 1 armed · 1 hedge needs none"]]);
check("TC-RDY-0029 an older backend (no no_stop field) reads as before: '2 of 2 armed'; after 09:14 'taken down'",
  [S([{ id: "IC_V2", legs: 2, with_stop: 2, armed: 2 }]), S(IC(), { takenDown: true })],
  [["ok", "2 of 2 armed"], ["idle", "taken down at 09:14 for the 09:16 exit"]]);
check("TC-RDY-0030 nothing carried, or an instance that errored (legs null) only → no row",
  [S([]), S(null), S([{ id: "IC_V1", legs: null, armed: null, error: true }])], [null, null, null]);

// ── UI_SAY_IT_20261225 ── (TD-356)
check("TC-UIRUL-0043 not the admin: how many stops are in place, no word on hedges and no time of an exit",
  [S(IC(), { zOk: true, plain: true }), S(IC({ armed: 1 }), { zOk: true, plain: true }), S(IC(), { takenDown: true, plain: true }), S([{ id: "IC_V2", legs: 2, with_stop: 0, no_stop: 2, armed: 0 }], { plain: true })],
  [["ok", "2 of 2 armed"], ["bad", "1 of 2 armed"], ["idle", "taken down before the open"], ["ok", "none needed"]]);

console.log(`\n${fails ? "FAIL" : "OK"}: ${ok}/${ok + fails} checks`);
process.exit(fails ? 1 : 0);
