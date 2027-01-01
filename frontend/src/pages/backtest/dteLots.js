// frontend/src/pages/backtest/dteLots.js
//
// "DTE × lots": what is typed ("0:1.5, 1:0, 4:2") to what the runner reads, and back to a chip. The same reading for every strategy that has
// the field. ── EMBER_F_20270101 ── (TD-438) moved here as it was, out of Backtest.jsx, so that a strategy's own file can use it too.

// ── DTE_LOT_MULT_20260911 ── "0:1.5, 1:0, 4:2" → {0:1.5, 1:0, 4:2}; junk ignored
export function parseDteLotMult(s) {
  const out = {};
  String(s || "").replace(/;/g, ",").split(",").forEach((part) => {
    const m = part.match(/^\s*(\d+)\s*(?:DTE)?\s*:\s*([0-9]*\.?[0-9]+)\s*$/i);
    if (m) out[Number(m[1])] = Math.max(0, Number(m[2]));
  });
  return out;
}
export const dteMultChip = (cfg) => {
  const m = cfg && cfg.dte_lot_mult && typeof cfg.dte_lot_mult === "object" ? cfg.dte_lot_mult : null;
  if (!m) return null;
  const parts = Object.keys(m).sort((a, b) => Number(a) - Number(b)).map((k) => `${k}DTE×${Number(m[k])}`);
  return parts.length ? parts.join(" ") : null;
};
