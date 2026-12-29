// frontend/src/pages/backtest/portfolioStats.js
//
// ── PF_LOTS_DIAL_20261219 ── (TD-303) more ways to read a composed portfolio on
// Backtest → Portfolio. Everything here is computed from the composed `pf`
// (composePortfolio's result: the same trades, the same basis, the same sizing
// the rest of the page shows), so these tables can never disagree with it.
//
//   periodTable      net per strategy and combined by day, week, month, quarter,
//                    calendar year, financial year or DTE (PF_DTE_PERIODS_20261219), with a scoreboard
//   drawdownEpisodes every fall of the combined curve from a high: how deep, how
//                    long to the low, how long to a new high, who dug it
//   rollingWindows   the worst / typical / best stretch of 1 week … 1 year
//   dayStreaks       red-day and green-day runs, the average red and green day
const IST_S = 19800;
const DAY_MS = 86400000;
const pad = (n) => String(n).padStart(2, "0");
export const istDayOf = (ts) => new Date((Number(ts) + IST_S) * 1000).toISOString().slice(0, 10);
const utc = (iso) => Date.parse(`${iso}T00:00:00Z`);
const isoOf = (ms) => new Date(ms).toISOString().slice(0, 10);
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WD = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
export const dayLabel = (iso) => `${iso.slice(8, 10)} ${MON[Number(iso.slice(5, 7)) - 1]} ${iso.slice(2, 4)}`;

export const PERIOD_UNITS = [
  ["day", "Day"], ["week", "Week"], ["month", "Month"], ["quarter", "Quarter"],
  ["year", "Year"], ["fy", "Financial year"], ["dte", "DTE"],   // ── PF_DTE_PERIODS_20261219 ── DTE in place of Weekday
];
const UNIT_NOUN = { day: "days", week: "weeks", month: "months", quarter: "quarters", year: "years", fy: "financial years", dte: "days to expiry" };
export const unitNoun = (u) => UNIT_NOUN[u] || "periods";

// The period a day (IST, "YYYY-MM-DD") belongs to. Keys sort in time order.
export function periodKeyOf(iso, unit, fyMonth = 4) {
  const y = Number(iso.slice(0, 4)), m = Number(iso.slice(5, 7));
  switch (unit) {
    case "day": return iso;
    case "week": {                                       // the week's Monday
      const t = utc(iso), wd = new Date(t).getUTCDay();
      return isoOf(t - ((wd + 6) % 7) * DAY_MS);
    }
    case "quarter": return `${y}-Q${Math.floor((m - 1) / 3) + 1}`;
    case "year": return String(y);
    case "fy": return String(m >= fyMonth ? y : y - 1);  // the year the FY starts in
    default: return iso.slice(0, 7);
  }
}
export function periodLabel(key, unit) {
  switch (unit) {
    case "day": return `${dayLabel(key)} · ${WD[new Date(utc(key)).getUTCDay()].slice(0, 3)}`;
    case "week": return `Week of ${dayLabel(key)}`;
    case "quarter": return `${key.slice(5)} ${key.slice(0, 4)}`;
    case "year": return key;
    case "fy": return `FY ${key}-${pad((Number(key) + 1) % 100)}`;
    case "dte": return key === DTE_UNKNOWN ? "Unknown" : key === "0" ? "0 DTE · expiry day" : `${key} DTE`;   // ── PF_DTE_PERIODS_20261219 ──
    default: return `${MON[Number(key.slice(5, 7)) - 1]} ${key.slice(0, 4)}`;
  }
}
// ── PF_DTE_PERIODS_20261219 ── a trade's DTE: trading sessions from the day it was ENTERED to its contract's
// expiry, 0 = expiry day. The backend attaches it to every trade of a run (GET /runs/{id}, trading_calendar
// attach_dte), the same figure as a run's own DTE breakdown. No figure (no expiry, no calendar) = Unknown.
export const DTE_UNKNOWN = "?";
export function dteKeyOf(dte) {
  const d = Number(dte);
  return dte != null && dte !== "" && Number.isFinite(d) && d >= 0 ? String(Math.floor(d)) : DTE_UNKNOWN;
}
// The key after `key` (calendar-continuous units only).
function nextKey(key, unit) {
  switch (unit) {
    case "week": return isoOf(utc(key) + 7 * DAY_MS);
    case "quarter": { const y = Number(key.slice(0, 4)), q = Number(key.slice(6)); return q >= 4 ? `${y + 1}-Q1` : `${y}-Q${q + 1}`; }
    case "year": case "fy": return String(Number(key) + 1);
    default: { const y = Number(key.slice(0, 4)), m = Number(key.slice(5, 7)); return m >= 12 ? `${y + 1}-01` : `${y}-${pad(m + 1)}`; }
  }
}

// Green / red counts, % green, best / worst, average, the longest red run.
// A period the column did not trade is idle: not a colour, and it ends a red run.
export function columnStats(keys, vals, traded) {
  let green = 0, red = 0, flat = 0, idle = 0, worst = null, best = null, sum = 0, sumG = 0, sumR = 0;
  let run = 0, runFrom = null, maxRun = 0, maxFrom = null, maxTo = null;
  keys.forEach((k, i) => {
    if (!traded[i]) { idle++; run = 0; return; }
    const v = vals[i];
    sum += v;
    if (v > 0) { green++; sumG += v; } else if (v < 0) { red++; sumR += v; } else flat++;
    if (worst == null || v < worst.v) worst = { v, k };
    if (best == null || v > best.v) best = { v, k };
    if (v < 0) {
      if (run === 0) runFrom = k;
      run++;
      if (run > maxRun) { maxRun = run; maxFrom = runFrom; maxTo = k; }
    } else run = 0;
  });
  const n = green + red + flat;
  return {
    green, red, flat, idle, worst, best, maxRedRun: maxRun, redRunFrom: maxFrom, redRunTo: maxTo,
    pctGreen: green + red ? (green / (green + red)) * 100 : null,
    avg: n ? sum / n : null, avgGreen: green ? sumG / green : null, avgRed: red ? sumR / red : null,
  };
}

// Net per strategy and combined, by period. Week, month, quarter, year and FY
// are calendar-continuous (a period nobody traded is shown, so red runs are real
// consecutive periods); day lists the days somebody entered a trade; dte
// is Monday…Friday (plus a weekend day if a special session traded).
export function periodTable(pf, unit = "month", fyMonth = 4) {
  const k = pf.perStrat.length;
  const map = new Map();
  const rowOf = (key) => {
    let r = map.get(key);
    if (!r) { r = { key, label: periodLabel(key, unit), per: Array(k).fill(0), n: Array(k).fill(0), total: 0 }; map.set(key, r); }
    return r;
  };
  // ── PF_DTE_PERIODS_20261219 ── dte unit: a trade goes to the DTE it was entered at; the combined net of the
  // trades entered on one day at one DTE makes that day's figure (Days, Green days, Average a day).
  const isDte = unit === "dte";
  const dayTot = new Map();                              // dte unit: "<key>|<entry day>" -> combined net
  pf.perStrat.forEach((s, i) => {
    for (const e of s.events) {
      const d = istDayOf(unit === "fy" ? e.ts : e.ets || e.ts);   // ── BOUGHT_DAY_20261229 ── the day it was entered; the financial year goes by the exit, as the tax does
      const key = isDte ? dteKeyOf(e.dte) : periodKeyOf(d, unit, fyMonth);
      const r = rowOf(key);
      r.per[i] += e.net; r.n[i] += 1; r.total += e.net;
      if (isDte) {
        const dk = `${key}|${istDayOf(e.ets || e.ts)}`;
        dayTot.set(dk, (dayTot.get(dk) || 0) + e.net);
        r.greenTrades = (r.greenTrades || 0) + (e.net > 0 ? 1 : 0);
      }
    }
  });
  let keys = [...map.keys()].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  if (keys.length && unit !== "day" && !isDte) {
    const last = keys[keys.length - 1];
    for (let key = keys[0], guard = 0; key < last && guard < 5000; key = nextKey(key, unit), guard++) rowOf(key);
    keys = [...map.keys()].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
  }
  if (isDte) {                                           // 0 DTE first, Unknown last
    const ord = (k) => (k === DTE_UNKNOWN ? Infinity : Number(k));
    keys = keys.sort((a, b) => ord(a) - ord(b));
    for (const key of keys) { const r = map.get(key); r.days = 0; r.greenDays = 0; r.redDays = 0; r.greenTrades = r.greenTrades || 0; }
    for (const [dk, v] of dayTot) {
      const r = map.get(dk.slice(0, dk.indexOf("|")));
      r.days += 1; if (v > 0) r.greenDays += 1; else if (v < 0) r.redDays += 1;
    }
  }
  const rows = keys.map((key) => { const r = map.get(key); return { ...r, traded: r.n.some((x) => x > 0) }; });
  const ks = rows.map((r) => r.key);
  const stats = {
    per: pf.perStrat.map((_, i) => columnStats(ks, rows.map((r) => r.per[i]), rows.map((r) => r.n[i] > 0))),
    combined: columnStats(ks, rows.map((r) => r.total), rows.map((r) => r.traded)),
  };
  return { unit, rows, stats };
}

const daysBetween = (a, b) => Math.max(0, Math.round((utc(istDayOf(b)) - utc(istDayOf(a))) / DAY_MS));

// Every fall of the combined curve from a high, deepest first. An episode opens
// when the curve drops below its high and closes when it reaches a new high (or
// the run ends: "not yet"). `per` is each strategy's net from the high to the low.
// The curve starts at ₹0, so a loss before the first profit is a fall from the start.
export function drawdownEpisodes(pf, top = 10) {
  const curve = pf.combined || [];
  const eps = [];
  let peak = 0, peakTs = curve.length ? curve[0].ts : null, fromStart = true, cur = null;
  let lastTs = null;
  for (const p of curve) {
    lastTs = p.ts;
    if (p.value >= peak) {
      if (cur) { cur.recoverTs = p.ts; eps.push(cur); cur = null; }
      if (p.value > peak || fromStart) { peak = p.value; peakTs = p.ts; fromStart = false; }
      continue;
    }
    if (!cur) cur = { peakTs, peakValue: peak, fromStart, troughTs: p.ts, troughValue: p.value, depth: peak - p.value, recoverTs: null };
    else if (peak - p.value > cur.depth) { cur.troughTs = p.ts; cur.troughValue = p.value; cur.depth = peak - p.value; }
  }
  if (cur) eps.push(cur);
  const out = eps.map((e) => {
    const from = e.fromStart ? -Infinity : e.peakTs;
    return {
      ...e, ongoing: e.recoverTs == null,
      daysToLow: daysBetween(e.peakTs, e.troughTs),
      daysToRecover: e.recoverTs == null ? null : daysBetween(e.troughTs, e.recoverTs),
      daysUnder: daysBetween(e.peakTs, e.recoverTs == null ? lastTs : e.recoverTs),
      per: pf.perStrat.map((s) => s.events.reduce((a, ev) => (ev.ts > from && ev.ts <= e.troughTs ? a + ev.net : a), 0)),
    };
  });
  const longest = out.reduce((m, e) => (m == null || e.daysUnder > m.daysUnder ? e : m), null);
  const last = curve.length ? curve[curve.length - 1].value : 0;
  const episodes = [...out].sort((a, b) => b.depth - a.depth).slice(0, top);
  const under = episodes.map((e) => e.daysUnder).sort((a, b) => a - b);   // of the deepest falls: the middle time below the high
  const typicalUnder = under.length ? (under.length % 2 ? under[(under.length - 1) / 2] : Math.round((under[under.length / 2 - 1] + under[under.length / 2]) / 2)) : null;
  return {
    count: out.length, episodes, longest, typicalUnder,
    currentDD: Math.max(0, peak - last), currentSince: peak - last > 0 ? peakTs : null,
  };
}

// The worst, middle and best stretch of N calendar days in a row, from the
// portfolio's day totals (days nobody traded count as ₹0).
export const WINDOW_SPANS = [[7, "1 week"], [30, "1 month"], [90, "3 months"], [180, "6 months"], [365, "1 year"]];
export function rollingWindows(days, spans = WINDOW_SPANS) {
  if (!days || !days.length) return [];
  const t0 = utc(days[0].day), n = Math.round((utc(days[days.length - 1].day) - t0) / DAY_MS) + 1;
  const pre = new Float64Array(n + 1);
  const dense = new Float64Array(n);
  for (const d of days) dense[Math.round((utc(d.day) - t0) / DAY_MS)] += d.total;
  for (let i = 0; i < n; i++) pre[i + 1] = pre[i] + dense[i];
  return spans.map(([w, label]) => {
    if (n < w) return { span: w, label, count: 0 };
    const sums = new Float64Array(n - w + 1);
    let worst = 0, best = 0, pos = 0;
    for (let i = 0; i + w <= n; i++) {
      const v = pre[i + w] - pre[i];
      sums[i] = v;
      if (v < sums[worst]) worst = i;
      if (v > sums[best]) best = i;
      if (v > 0) pos++;
    }
    const sorted = Float64Array.from(sums).sort();
    const mid = sorted.length % 2 ? sorted[(sorted.length - 1) / 2] : (sorted[sorted.length / 2 - 1] + sorted[sorted.length / 2]) / 2;
    const at = (i) => ({ v: sums[i], from: isoOf(t0 + i * DAY_MS), to: isoOf(t0 + (i + w - 1) * DAY_MS) });
    return { span: w, label, count: sums.length, worst: at(worst), best: at(best), median: mid, pctPositive: (pos / sums.length) * 100 };
  });
}

// Runs of red and green days on the combined day totals, and the average day.
export function dayStreaks(days) {
  let red = 0, green = 0, maxRed = 0, maxGreen = 0, redFrom = null, redTo = null, runFrom = null, redSum = 0, maxRedSum = 0;
  let nG = 0, nR = 0, sG = 0, sR = 0;
  for (const d of days || []) {
    if (d.total < 0) {
      if (red === 0) { runFrom = d.day; redSum = 0; }
      red++; redSum += d.total; green = 0; nR++; sR += d.total;
      if (red > maxRed) { maxRed = red; redFrom = runFrom; redTo = d.day; maxRedSum = redSum; }
    } else if (d.total > 0) {
      green++; red = 0; nG++; sG += d.total;
      if (green > maxGreen) maxGreen = green;
    } else { red = 0; green = 0; }
  }
  return { maxRed, redFrom, redTo, maxRedSum, maxGreen, avgGreen: nG ? sG / nG : null, avgRed: nR ? sR / nR : null,
           payoff: nG && nR && sR < 0 ? (sG / nG) / (-sR / nR) : null };
}
