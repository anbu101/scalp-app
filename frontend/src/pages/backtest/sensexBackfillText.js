/* frontend/src/pages/backtest/sensexBackfillText.js — ── SENSEX_BACKFILL_20261227 ──
   The words of the Sensex backfill card (no JSX and no imports, so node can test them:
   frontend/scripts/test_sensex_backfill.mjs). */
export const SENSEX_WEEKLY_FROM = "2023-05-15";     // the day BSE's weekly Sensex options started
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const num = (v) => Number(v || 0).toLocaleString("en-IN");
const many = (n, one, more = `${one}s`) => `${num(n)} ${Number(n) === 1 ? one : more}`;

/* "2023-05-15" → "15 May 2023" */
export function sensexDay(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso || ""));
  return m && MONTHS[Number(m[2]) - 1] ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]} ${m[1]}` : "";
}

/* what the chosen dates mean for the weekly options; "" when there is nothing to say */
export function sensexRangeNote(from, to, doWeekly, weeklyFrom = SENSEX_WEEKLY_FROM) {
  if (!doWeekly || !from || !to || from >= weeklyFrom) return "";
  const since = `Sensex weekly options exist from ${sensexDay(weeklyFrom)}`;
  return to < weeklyFrom ? `${since}: this range has none.` : `${since}: before that day only the index is fetched.`;
}

/* the page's shared progress line calls the index "spot"; this card calls it "index" throughout */
export const sensexProgress = (label) => String(label || "").replace(/^spot\b/, "index");
export const sensexGb = (gb) => (Number(gb) < 0.1 ? "under 0.1" : String(gb));

export function sensexDoneText(res) {
  if (!res) return "";
  const parts = ["Done"];
  const spot = res.spot;
  const opt = res.options;
  const check = res.label_check;
  if (spot) parts.push(`index ${many(spot.rows_upserted, "candle")}${spot.after_close_left_out ? ` (${num(spot.after_close_left_out)} outside 09:15 to 15:29 left out)` : ""}`);
  if (opt) {
    parts.push(`weekly options ${many(opt.rows_upserted, "candle")} / ${many(opt.days_covered, "day")} / ${many((opt.expiries || []).length, "expiry", "expiries")}`
      + (opt.pieces_skipped_done ? ` / ${many(opt.pieces_skipped_done, "piece")} already there` : ""));
  }
  if (check) parts.push(`expiry dates checked on ${many(check.checked, "contract")}${(check.suspect || []).length ? "" : ", all fit"}`);
  return parts.join(" · ");
}

export function sensexSuspectText(suspect) {
  const list = suspect || [];
  if (!list.length) return "";
  const one = list.length === 1;
  return `${many(list.length, "expiry date")} may be named wrongly, so do not trust a backtest across ${one ? "it" : "them"} yet: `
    + list.slice(0, 6).map((s) => `${sensexDay(s.expiry) || s.expiry} (${s.why})`).join("; ") + (list.length > 6 ? " …" : "");
}

export function sensexFailedText(errors) {
  const list = errors || [];
  return list.length ? `${many(list.length, "request")} failed. Press the button again to fetch ${list.length === 1 ? "it" : "them"}. First: ${list[0]}` : "";
}
