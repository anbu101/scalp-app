// frontend/src/components/kit/format.js — ── UI_SAY_IT_20261225 ── (TD-356)
// One way to write money, percentages, prices, days and times on every page.
//   money  +₹1,307 · −₹650 · ₹0 · — (missing). The minus (U+2212) stands before the ₹ and never at a line's end.
//   time   09:18, 24 hours, India time.   day  16 Nov · Mon 16 Nov (last six days) · 16 Nov 2025 (another year)
// Plain JS without imports: frontend/scripts/test_kit_format.mjs runs it in node.

const MINUS = "\u2212";
const missing = (v) => v === null || v === undefined || v === "" || Number.isNaN(Number(v));

const numberFormats = new Map();
function grouped(abs, dp) {
  let f = numberFormats.get(dp);
  if (!f) { f = new Intl.NumberFormat("en-IN", { minimumFractionDigits: dp, maximumFractionDigits: dp }); numberFormats.set(dp, f); }
  return f.format(abs);
}
const rounded = (v, dp) => { const p = 10 ** dp; return Math.round(Math.abs(Number(v)) * p) / p; };

/** sign: false leaves the plus out (charges, premiums); a minus always shows. */
export function fmtMoney(v, { sign = true, dp = 0 } = {}) {
  if (missing(v)) return "—";
  const a = rounded(v, dp);
  if (a === 0) return `₹${grouped(0, dp)}`;
  return `${Number(v) < 0 ? MINUS : sign ? "+" : ""}₹${grouped(a, dp)}`;
}

/** Short money for narrow places: ₹1.24L, ₹2.05Cr; below one lakh in full. */
export function fmtMoneyShort(v, { sign = true } = {}) {
  if (missing(v)) return "—";
  const a = Math.abs(Number(v));
  if (rounded(a, 0) < 100000) return fmtMoney(v, { sign });
  const [n, unit] = a >= 9995000 ? [a / 10000000, "Cr"] : [a / 100000, "L"];
  return `${Number(v) < 0 ? MINUS : sign ? "+" : ""}₹${n.toFixed(2)}${unit}`;
}

export function fmtPrice(v, dp = 2) {
  if (missing(v)) return "—";
  return `${Number(v) < 0 && rounded(v, dp) !== 0 ? MINUS : ""}${grouped(rounded(v, dp), dp)}`;
}

export function fmtPct(v, { sign = false, dp = 1 } = {}) {
  if (missing(v)) return "—";
  const a = rounded(v, dp);
  return `${a === 0 ? "" : Number(v) < 0 ? MINUS : sign ? "+" : ""}${a.toFixed(dp)}%`;
}

/** "3 lots", "1 lot" */
export const count = (n, one, many = `${one}s`) => `${n} ${Number(n) === 1 ? one : many}`;

/* ── days and times, always India time ──
   Accepts a Date, seconds or milliseconds, an ISO text, or the app's own "2026-11-17 09:18:05" / "2026-11-17"
   (both without a zone = India time). */
const IST_MS = 330 * 60000;
export function toMs(v) {
  if (v === null || v === undefined || v === "") return null;
  if (v instanceof Date) return Number.isNaN(v.getTime()) ? null : v.getTime();
  if (typeof v === "number") return Number.isFinite(v) ? (Math.abs(v) < 1e11 ? v * 1000 : v) : null;
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?)?$/.exec(String(v).trim());
  if (m) return Date.UTC(+m[1], +m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0), +(m[6] || 0)) - IST_MS;
  const t = Date.parse(v);
  return Number.isNaN(t) ? null : t;
}
const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const p2 = (n) => String(n).padStart(2, "0");
// India time read off a shifted UTC clock: no Intl time zone (it leaks on macOS 26, see utils/intlDateCache.js)
const ist = (ms) => { const d = new Date(ms + IST_MS); return { y: d.getUTCFullYear(), mo: d.getUTCMonth(), d: d.getUTCDate(), wd: d.getUTCDay(), h: d.getUTCHours(), mi: d.getUTCMinutes(), s: d.getUTCSeconds(), day: Math.floor((ms + IST_MS) / 86400000) }; };

export function fmtTime(v, { seconds = false } = {}) {
  const ms = toMs(v);
  if (ms === null) return "—";
  const t = ist(ms);
  return `${p2(t.h)}:${p2(t.mi)}${seconds ? `:${p2(t.s)}` : ""}`;
}

export function fmtDay(v, { now = Date.now(), weekday = true } = {}) {
  const ms = toMs(v);
  if (ms === null) return "—";
  const t = ist(ms), n = ist(toMs(now));
  const text = `${t.d} ${MONTHS[t.mo]}`;
  if (t.y !== n.y) return `${text} ${t.y}`;
  return weekday && n.day - t.day >= 0 && n.day - t.day < 7 ? `${DAYS[t.wd]} ${text}` : text;
}

/** the net of the Dashboard's week or month in words: "51 legs closed since Wed 23 Dec, after charges" */   // ── UI_CHECK_20261228 ── (DEF-357)
export const closedSince = (n, from) => `${count(n ?? 0, "leg")} closed since ${fmtDay(from)}, after charges`;

/** today "09:18"; earlier "Mon 16 Nov, 10:30" */
export function fmtWhen(v, { now = Date.now() } = {}) {
  const ms = toMs(v);
  if (ms === null) return "—";
  return ist(ms).day === ist(toMs(now)).day ? fmtTime(ms) : `${fmtDay(ms, { now })}, ${fmtTime(ms)}`;
}

/** a list over several years: always the day and the time, "16 Nov, 10:30", "16 Nov 2025, 10:30" */
export const fmtStamp = (v, { now = Date.now() } = {}) => (toMs(v) === null ? "—" : `${fmtDay(v, { now, weekday: false })}, ${fmtTime(v)}`);

/** the end of something that began at `from`: "15:15" on the same day, else day and time */
export const fmtUntil = (from, to, { now = Date.now() } = {}) => {
  const a = toMs(from), b = toMs(to);
  return b !== null && a !== null && ist(a).day === ist(b).day ? fmtTime(b) : fmtStamp(to, { now });
};

/** profit green, loss red, nothing grey: colours for money only */
export const toneOf = (v) => (Number(v) > 0 ? "var(--c-profit)" : Number(v) < 0 ? "var(--c-loss)" : "var(--c-text-secondary)");
