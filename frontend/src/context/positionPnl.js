// frontend/src/context/positionPnl.js — ── POS_BLEND_20261201 ── (DEF-124)
// Live P&L of one open broker position, every 500 ms from the LTP map. Priced from
// pnl_avg (the open leg's own price, from /positions/today), not Kite's average_price:
// when a carried short and a same-day round trip share one contract, Kite blends their
// prices (1 Dec: 198.80 and 101.95 → 150.375) and the header lost ₹3,148. An older
// backend sends no pnl_avg: average_price, as before. No LTP: the backend's own pnl.
// No imports: frontend/scripts/test_position_pnl.mjs runs it in node.
const num = (v) => (typeof v === "number" && !isNaN(v) ? v : 0);

export function livePnl(p, ltp) {
  if (ltp == null) return num(p && p.pnl);
  const avg = typeof (p && p.pnl_avg) === "number" && !isNaN(p.pnl_avg) ? p.pnl_avg : num(p && p.average_price);
  return (ltp - avg) * num(p && p.quantity);
}
