// frontend/src/components/trades/period.js — ── UI_TRADES_20261225 ── (TD-359) the periods of Trades and Analytics, by India day
// whatever time zone the computer is in. Plain JS without imports: frontend/scripts/test_trades_period.mjs runs it in node.
export const PERIODS = [["today", "Today"], ["yesterday", "Yesterday"], ["week", "This week"], ["month", "This month"], ["all", "All"], ["dates", "Dates…"]];
const IST_S = 19800, DAY = 86400;
const midnight = (ymd) => (/^\d{4}-\d{2}-\d{2}$/.test(ymd || "") ? Date.parse(`${ymd}T00:00:00+05:30`) / 1000 : null);

/** the India day of a moment: "2026-11-17" */
export const istDay = (ts) => new Date((ts + IST_S) * 1000).toISOString().slice(0, 10);
export const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
export const weekdayOf = (ts) => WEEKDAYS[(new Date((ts + IST_S) * 1000).getUTCDay() + 6) % 7];

/** { from, to } in epoch seconds, `to` not included; null = no limit. dates: { from, to } as "2026-11-17", in either order */
export function periodRange(period, dates = {}, nowS = Date.now() / 1000) {
  const today = Math.floor((nowS + IST_S) / DAY) * DAY - IST_S, d = new Date((today + IST_S) * 1000);
  if (period === "yesterday") return { from: today - DAY, to: today };
  if (period === "week") return { from: today - ((d.getUTCDay() + 4) % 7) * DAY, to: null };   // ── UI_CHECK_20261228 ── (DEF-358) the expiry week, Wednesday to Tuesday, as on the Dashboard
  if (period === "month") return { from: today - (d.getUTCDate() - 1) * DAY, to: null };
  if (period === "all") return { from: null, to: null };
  if (period === "dates") {
    const a = midnight(dates.from), b = midnight(dates.to);
    return a && b && b < a ? { from: b, to: a + DAY } : { from: a, to: b ? b + DAY : null };
  }
  return { from: today, to: null };
}
/** "Closed today", "No trades yesterday" … */
export const periodWords = (period) => ({ today: "today", yesterday: "yesterday", week: "this week", month: "this month", dates: "on these dates" }[period] || "");
