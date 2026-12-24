// frontend/src/components/calm/payoffView.js — ── PAYOFF_20261224 ── (TD-346)
// The Payoff card's arithmetic, without React: which book is shown, the value at a NIFTY level, whether the lowest
// value is the most it can lose, round axis ticks, where the break-even labels go. Checked by frontend/scripts/test_payoff_view.mjs.

/* the books the card may show: only those with an open leg, inside the page's All / Live / Paper choice */
export const booksToShow = (filter, live, paper) =>
  [["LIVE", live], ["PAPER", paper]].filter(([b, n]) => n > 0 && (filter === "ALL" || !filter || filter === b)).map(([b]) => b);

/* [P&L at expiry, P&L now] at a NIFTY level, on the straight line between the two nearest points */
export function payoffAt(curve, x) {
  if (!curve?.length) return [null, null];
  if (x <= curve[0][0]) return [curve[0][1], curve[0][2]];
  let lo = 0, hi = curve.length - 1;
  if (x >= curve[hi][0]) return [curve[hi][1], curve[hi][2]];
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (curve[m][0] <= x) lo = m; else hi = m; }
  const [x0, e0, n0] = curve[lo], [x1, e1, n1] = curve[hi], t = (x - x0) / (x1 - x0);
  return [e0 + (e1 - e0) * t, n0 == null || n1 == null ? null : n0 + (n1 - n0) * t];
}

/* true when the lowest value of the chart is the most the book can lose: every leg is in it, nothing grows past an
   edge, and all of it expires on one day (a later leg reaches its cap only far outside the chart) */
export const isFloor = (b) => b.worst.value < 0 && b.counted === b.legs && !b.loss_grows.up && !b.loss_grows.down
  && b.contracts.every((c) => c.expiry === b.expiry);

/* about n round steps inside [lo, hi]: 1, 2, 2.5 or 5 times a power of ten */
export function roundTicks(lo, hi, n) {
  const span = hi - lo;
  if (!(span > 0)) return [lo];
  const raw = span / Math.max(1, n), p = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((k) => k * p).find((s) => s >= raw * 0.999);
  const out = [];
  for (let i = Math.ceil(lo / step); i * step <= hi + step * 1e-9; i++) out.push(i === 0 ? 0 : i * step);
  return out;
}

/* Break-even labels above the zero line, on the side where the expiry line is under it (the empty side).
   A label that would sit on the previous one goes a row higher. -> [{ v, x, left, row }] in pixels */
export function breakEvenLabels(levels, curve, X, width, labelW = 44) {
  let edge = -Infinity, row = 0;
  return (levels || []).map((v) => {
    const lossRight = payoffAt(curve, v + 5)[0] < 0;
    const x = X(v), left = Math.max(0, Math.min(width - labelW, lossRight ? x + 5 : x - labelW - 5));
    row = left < edge + 4 ? row + 1 : 0;
    edge = Math.max(edge, left + labelW);
    return { v, x, left, row };
  });
}
