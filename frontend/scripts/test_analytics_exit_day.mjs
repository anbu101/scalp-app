// frontend/scripts/test_analytics_exit_day.mjs — ── STATEMENT_20261224 ── (DEF-247) TC-STMT-0010…0014
// Analytics put a closed trade on the day it was ENTERED (equity curve, weekday, month, date filters); every other page
// uses the day it CLOSED. The page's own arithmetic runs here on a position carried overnight.
//   node frontend/scripts/test_analytics_exit_day.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src"), src = readFileSync(join(SRC, "pages", "Analytics.jsx"), "utf8");
// ── UI_TRADES_20261225 ── (TD-359) the arithmetic of the page stands in two plain modules now, so they run here as they are
const load = async (f) => import("data:text/javascript;base64," + Buffer.from(readFileSync(join(SRC, "components", "trades", f))).toString("base64"));
const { groupTrades, figures, tradeStats, moneyCurve, monthsOf, breakdownBy } = await load("groupTrades.js");
const { periodRange, istDay, weekdayOf, WEEKDAYS } = await load("period.js");
const book = (rows) => groupTrades(rows, { book: "LIVE" }).filter((x) => x.listed);
const months = (rows) => monthsOf(book(rows), (ts) => istDay(ts).slice(0, 7)), weekdays = (rows) => breakdownBy(book(rows), (x) => weekdayOf(x.closedTs), WEEKDAYS);
let fails = 0, passes = 0;
const check = (name, cond, detail = "") => {
  if (cond) { passes++; console.log("  PASS  " + name); }
  else { fails++; console.log("  FAIL  " + name + "  [" + (typeof detail === "string" ? detail : JSON.stringify(detail)) + "]"); }
};
const at = (s) => Date.parse(s.replace(" ", "T") + ":00+05:30") / 1000;
const leg = (id, gid, cls, pnl, ent, ext, more = {}) => ({
  trade_id: id, strategy_id: gid ? "IC_V2" : "BB_V1", group_id: gid, trade_class: cls, symbol: "NIFTY26D0126000CE",
  trade_direction: "LONG", qty: 65, entry_price: 100, exit_price: ext ? 100 + pnl / 65 : null, pnl_value: ext ? pnl : null,
  entry_time: at(ent), exit_time: ext ? at(ext) : null, state: ext ? "CLOSED" : "PROTECTED", in_range: true, ...more,
});

// a carried winner entered on the last Monday of November, closed on Tuesday 1 December; a loser of the Tuesday before it
const A = leg("a", null, "", 6500, "2026-11-30 10:00", "2026-12-01 15:10");
const B = leg("b", null, "", -1300, "2026-12-01 09:30", "2026-12-01 10:00");
const m = months([A, B]), wd = weekdays([A, B]), curve = moneyCurve(book([A, B]));
check("TC-STMT-0010 the month of a carried trade is the month it closed in", m.length === 1 && m[0].month === "2026-12" && m[0].pnl === 5200, m);
check("TC-STMT-0010 the weekday is the weekday it closed on", wd.length === 1 && wd[0].name === "Tuesday" && wd[0].trades === 2, wd);
check("TC-STMT-0011 the equity curve runs in the order trades closed, each point on its closing time",
  JSON.stringify(curve.points.map((p) => [p.ts, p.value])) === JSON.stringify([[B.exit_time, -1300], [A.exit_time, 5200]]) && curve.fall === 1300, curve);
const legs = book([A, B]).flatMap((x) => x.legs).sort((a, b) => a.n - b.n).map((l) => l.id);
check("TC-STMT-0011 the exported list keeps its order", legs.join() === "a,b" && src.includes("sort((a, b) => a.n - b.n)"), legs);

const late = leg("n", null, "", 65, "2026-12-31 15:00", "2027-01-01 01:00");   // 1 Jan IST, still 31 Dec in UTC
check("TC-STMT-0012 days are IST days whatever the computer's time zone (this run: TZ=" + (process.env.TZ || "local") + ")",
  months([late])[0].month === "2027-01" && weekdays([late])[0].name === "Friday", months([late]));
const now = at("2026-12-24 00:40");   // a Thursday, 40 minutes into the IST day
const r = (k) => periodRange(k, {}, now);
check("TC-STMT-0012 the quick ranges start at IST midnight",
  r("today").from === at("2026-12-24 00:00") && r("today").to === null
  && r("yesterday").from === at("2026-12-23 00:00") && r("yesterday").to === at("2026-12-24 00:00")
  && r("week").from === at("2026-12-23 00:00") && r("month").from === at("2026-12-01 00:00") && r("all").from === null,
  ["today", "yesterday", "week", "month"].map(r));
check("TC-STMT-0012 on a Sunday, This Week starts on the Wednesday before (the expiry week)",
  periodRange("week", {}, at("2026-12-27 12:00")).from === at("2026-12-23 00:00"));

// a condor closed over two days, seen on the first: one leg counts, the card keeps all four
const C = [leg("c1", "G", "L1", -3900, "2026-11-30 09:20", "2026-12-01 11:00"),
  leg("c2", "G", "L2", 4550, "2026-11-30 09:20", "2026-12-02 15:10", { in_range: false }),
  leg("c3", "G", "L3", -325, "2026-11-30 09:20", "2026-12-02 15:10", { in_range: false }),
  leg("c4", "G", "L4", -390, "2026-11-30 09:20", null, { in_range: false })];
const cd = book(C), mc = figures(cd, {}), ms = tradeStats(cd);
check("TC-STMT-0013 only the legs closed in the chosen days are counted", mc.gross === -3900 && ms.legs === 1, [mc.gross, ms.legs]);
check("TC-STMT-0013 nothing closed in the range = no figures", tradeStats(book(C.slice(1))).legs === 0 && moneyCurve(book(C.slice(1))).points.length === 0);
check("TC-STMT-0013 the position keeps all its legs and says how much of it closed on another day",
  cd.length === 1 && cd[0].legs.length === 4 && cd[0].gross === 325 && cd[0].away === 4225 && cd[0].open, cd.map((c) => [c.legs.length, c.gross, c.away]));
check("TC-STMT-0013 a position closed on one day has nothing elsewhere", book([C[0]])[0].away === null);

check("TC-STMT-0014 the page asks for closed trades by the day they closed", /p\.set\("day_by",\s*"exit"\)/.test(src));
check("TC-STMT-0014 single trades outside the range are not listed", book([{ ...A, in_range: false }, B]).map((x) => x.legs[0].id).join() === "b" && src.includes(".filter((t) => t.listed)"));

console.log(`\n${passes} passed, ${fails} failed`);
process.exit(fails ? 1 : 0);
