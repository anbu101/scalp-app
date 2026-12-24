// frontend/scripts/test_analytics_exit_day.mjs — ── STATEMENT_20261224 ── (DEF-247) TC-STMT-0010…0014
// Analytics put a closed trade on the day it was ENTERED (equity curve, weekday, month, date filters); every other page
// uses the day it CLOSED. The page's own functions, taken from its source, run here on a position carried overnight.
//   node frontend/scripts/test_analytics_exit_day.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const src = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "..", "src", "pages", "Analytics.jsx"), "utf8");
let fails = 0, passes = 0;
const check = (name, cond, detail = "") => {
  if (cond) { passes++; console.log("  PASS  " + name); }
  else { fails++; console.log("  FAIL  " + name + "  [" + (typeof detail === "string" ? detail : JSON.stringify(detail)) + "]"); }
};
const tops = (re) => [...src.matchAll(re)].map((x) => x[0]).join("\n");
// every plain top-level function and one-line const the pure code needs (no JSX in them)
const NAMES = ["safeNum", "isShortTrade", "extractInstrument", "extractSide", "computePnl", "computeUnrealisedPnl", "legRank",
  "legIsOpen", "buildCondors", "getPresetRange", "computeMetrics"];
const fnSrc = (n) => (src.match(new RegExp(`^(?:function ${n}\\([\\s\\S]*?\\n\\}|function ${n}\\(.*\\}$|const ${n} = .*;.*$)`, "m")) || [""])[0];
const consts = tops(/^const (?:DAY_NAMES|IST_S|istDate|istMidnight|closedTs)\s*=.*$/gm)
  + "\n" + tops(/^const (?:SHORT_STRATEGIES|IC_LEG_ORDER|LEG_ORDER|IC_LEG_LABELS)\s*=[\s\S]*?;$/gm);
const M = new Function(`${consts}\n${NAMES.map(fnSrc).join("\n")}\nreturn { getPresetRange, computeMetrics, buildCondors };`)();

const at = (s) => Date.parse(s.replace(" ", "T") + ":00+05:30") / 1000;
const leg = (id, gid, cls, pnl, ent, ext, more = {}) => ({
  trade_id: id, strategy_id: gid ? "IC_V2" : "BB_V1", group_id: gid, trade_class: cls, symbol: "NIFTY26D0126000CE",
  trade_direction: "LONG", qty: 65, entry_price: 100, exit_price: ext ? 100 + pnl / 65 : null, pnl_value: ext ? pnl : null,
  entry_time: at(ent), exit_time: ext ? at(ext) : null, state: ext ? "CLOSED" : "PROTECTED", in_range: true, ...more,
});

// a carried winner entered on the last Monday of November, closed on Tuesday 1 December; a loser of the Tuesday before it
const A = leg("a", null, "", 6500, "2026-11-30 10:00", "2026-12-01 15:10");
const B = leg("b", null, "", -1300, "2026-12-01 09:30", "2026-12-01 10:00");
const m = M.computeMetrics([A, B]);
check("TC-STMT-0010 the month of a carried trade is the month it closed in",
  m.monthlyPnL.length === 1 && m.monthlyPnL[0].month === "2026-12" && m.monthlyPnL[0].pnl === 5200, m.monthlyPnL);
check("TC-STMT-0010 the weekday is the weekday it closed on",
  m.dayBreakdown.length === 1 && m.dayBreakdown[0].name === "Tuesday" && m.dayBreakdown[0].trades === 2, m.dayBreakdown);
check("TC-STMT-0011 the equity curve runs in the order trades closed, each point on its closing time",
  JSON.stringify(m.equityCurve.map((p) => [p.ts, p.value])) === JSON.stringify([[B.exit_time, -1300], [A.exit_time, 5200]])
  && m.maxDrawdown === 1300, m.equityCurve);
check("TC-STMT-0011 the exported list keeps its order", m.closedTrades.map((t) => t.trade_id).join() === "a,b", m.closedTrades.map((t) => t.trade_id));

const late = leg("n", null, "", 65, "2026-12-31 15:00", "2027-01-01 01:00");   // 1 Jan IST, still 31 Dec in UTC
check("TC-STMT-0012 days are IST days whatever the computer's time zone (this run: TZ=" + (process.env.TZ || "local") + ")",
  M.computeMetrics([late]).monthlyPnL[0].month === "2027-01" && M.computeMetrics([late]).dayBreakdown[0].name === "Friday",
  M.computeMetrics([late]).monthlyPnL);
const now = at("2026-12-24 00:40");   // a Thursday, 40 minutes into the IST day
const r = (k) => M.getPresetRange(k, now);
check("TC-STMT-0012 the quick ranges start at IST midnight",
  r("today").from === at("2026-12-24 00:00") && r("today").to === null
  && r("yesterday").from === at("2026-12-23 00:00") && r("yesterday").to === at("2026-12-24 00:00")
  && r("week").from === at("2026-12-21 00:00") && r("month").from === at("2026-12-01 00:00") && r("all").from === null,
  ["today", "yesterday", "week", "month"].map(r));
check("TC-STMT-0012 on a Sunday, This Week still starts on the Monday before",
  M.getPresetRange("week", at("2026-12-27 12:00")).from === at("2026-12-21 00:00"));

// a condor closed over two days, seen on the first: one leg counts, the card keeps all four
const C = [leg("c1", "G", "L1", -3900, "2026-11-30 09:20", "2026-12-01 11:00"),
  leg("c2", "G", "L2", 4550, "2026-11-30 09:20", "2026-12-02 15:10", { in_range: false }),
  leg("c3", "G", "L3", -325, "2026-11-30 09:20", "2026-12-02 15:10", { in_range: false }),
  leg("c4", "G", "L4", -390, "2026-11-30 09:20", null, { in_range: false })];
const mc = M.computeMetrics(C);
check("TC-STMT-0013 only the legs closed in the chosen days are counted", mc.totalPnL === -3900 && mc.totalTrades === 1, [mc.totalPnL, mc.totalTrades]);
check("TC-STMT-0013 nothing closed in the range = no figures", M.computeMetrics(C.slice(1)) === null);
const cd = M.buildCondors(C, {});
check("TC-STMT-0013 the position keeps all its legs and says how much of it closed on another day",
  cd.length === 1 && cd[0].legs.length === 4 && cd[0].realized === 325 && cd[0].elsewhere === 4225 && !cd[0].isFullyClosed,
  cd.map((c) => [c.legs.length, c.realized, c.elsewhere]));
check("TC-STMT-0013 a position closed on one day has nothing elsewhere", M.buildCondors([C[0]], {})[0].elsewhere === null);

check("TC-STMT-0014 the page asks for closed trades by the day they closed", /p\.set\("day_by",\s*"exit"\)/.test(src));
check("TC-STMT-0014 single trades outside the range are not listed", (src.match(/t\.in_range !== false && !isICRow\(t\)/g) || []).length === 2);

console.log(`\n${passes} passed, ${fails} failed`);
process.exit(fails ? 1 : 0);
