/* frontend/src/pages/backtest/bnfBackfillText.js — ── BNF_BACKFILL_20261225 ──
   The words of the BankNifty backfill card (no JSX, so node can test them:
   frontend/scripts/test_bnf_backfill.mjs). */
export const bnfNum = (v) => Number(v || 0).toLocaleString("en-IN");
const num = bnfNum;


/* the backend answers an error as {"detail": "..."}; show the words only */
export function bnfErrorText(e) {
  const raw = String((e && e.message) || e || "");
  try { const j = JSON.parse(raw); if (j && typeof j.detail === "string") return j.detail; } catch { /* plain text */ }
  return raw;
}

export function bnfTimeLeft(s) {
  if (s == null) return "";
  if (s < 90) return "about a minute left";
  if (s < 5400) return `about ${Math.round(s / 60)} min left`;
  return `about ${(s / 3600).toFixed(1)} hours left`;
}

/* BNF_TWO_DAY_20261226: Dhan gives two days of option candles a request, so a long range takes hours; say so before the start */
export function bnfPlanTime(plan) {
  const h = Number((plan && plan.est_hours) || 0);
  if (h < 0.1) return "";
  return h < 1 ? `, about ${Math.round(h * 60)} minutes` : `, about ${h} hours`;
}

/* BACKFILL_OUTAGE_20261227: while Dhan cannot be reached the run waits and asks again; say so in place of the time left */
export function bnfWaiting(p) {
  if (!p || p.waiting_s == null) return "";
  const min = Math.floor(Number(p.waiting_s) / 60);
  const max = Math.round(Number(p.wait_max_s || 0) / 60);
  if (min < 1) return "Dhan not reachable: trying again";
  return `Dhan not reachable for ${min}${max ? ` of ${max}` : ""} min: still trying`;
}

export function bnfProgressLabel(p, eta) {
  if (!p || !p.phase) return "starting…";
  if (p.phase === "check") return "checking the expiry dates…";
  const what = p.phase === "spot" ? "spot" : `${p.series || ""} options`;
  const left = bnfWaiting(p) || bnfTimeLeft(eta);
  return `${what} · ${num(p.done)} of ${num(p.planned)} requests · ${num(p.rows)} candles · ${p.chunk || ""}${left ? ` · ${left}` : ""}`;
}
