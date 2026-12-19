// frontend/src/pages/backtest/tsgBankPerLot.js
// ── TSG2_BANK_PER_LOT_20261219 ── (DEF-225, TD-304) Tigris / Tigris 2 backtest: the profit bank is entered
// PER LOT, as live's Settings field is (mtm_bank_per_lot × the day's lots). It was one rupee figure for the
// whole run: ₹35,000 was right at the Edition's 10 lots and 5× too far at 2 lots. Pure helpers, no React:
// the Backtest form and the run chips use them, and node tests them (frontend/scripts/test_tsg_bank_per_lot.mjs).

export const TSG2_BANK_PER_LOT = 3500;      // Tigris 2 Edition: ₹3,500 a lot (= live's default)
const TSG2_EDITION_TOTALS = [35000];        // the run total the old form filled in for Tigris 2, whatever the lots

/** The lots the per-lot figures multiply by: the largest SELL leg (the runner's _tsg_sell_lots). */
export function tsgSellLots(legs) {
  return Math.max(0, ...(Array.isArray(legs) ? legs : [])
    .filter((l) => l && l.action === "SELL").map((l) => Number(l.lots) || 0));
}

/**
 * The form's "Bank target ₹ per lot" from what the browser saved.
 *   saved.bankPerLot present → that.
 *   saved.bankTarget (a form saved before this change, a run total):
 *     Tigris 2's untouched Edition figure (₹35,000) → ₹3,500 a lot at ANY saved lots: the user never chose
 *       ₹17,500 a lot for a 2-lot run, the form's default simply did not follow the lots (DEF-225);
 *     any other figure → total ÷ the saved SELL lots (₹7,000 typed for 2 lots → ₹3,500), whole rupees.
 *   neither → `fallback` (the strategy's form default).
 */
export function tsgBankLotFromSaved(saved, sid, fallbackLegs, fallback = 0) {
  const s = saved && typeof saved === "object" && !Array.isArray(saved) ? saved : {};
  if (s.bankPerLot != null && s.bankPerLot !== "") return Math.abs(Number(s.bankPerLot)) || 0;
  if (s.bankTarget == null || s.bankTarget === "") return fallback;
  const total = Math.abs(Number(s.bankTarget)) || 0;
  if (total === 0) return 0;
  if (sid === "TSG_V2" && TSG2_EDITION_TOTALS.includes(total)) return TSG2_BANK_PER_LOT;
  const n = tsgSellLots(Array.isArray(s.legs) && s.legs.length === 4 ? s.legs : fallbackLegs);
  return n > 0 ? Math.round(total / n) : 0;
}

/** "₹3500/lot" for a run that carries the bank per lot, "₹35000" for an older run's total, null when off. */
export function tsgBankText(cfg) {
  const c = cfg || {};
  const pl = c.mtm_bank_per_lot;
  if (pl != null && pl !== "") return Number(pl) > 0 ? `₹${pl}/lot` : null;   // per lot wins, 0 = off (the runner's rule)
  return Number(c.mtm_bank_target) > 0 ? `₹${c.mtm_bank_target}` : null;
}

/** The form's field label: the total the per-lot figure comes to at the legs' SELL lots. */
export function tsgBankFieldLabel(perLot, legs) {
  const pl = Math.abs(Number(perLot) || 0);
  const n = tsgSellLots(legs);
  return `Bank target ₹ per lot (0 = off)${pl > 0 && n > 0 ? ` → ₹${(pl * n).toLocaleString("en-IN")} @ ${n}L` : ""}`;
}
