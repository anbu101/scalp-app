/* frontend/src/context/positionsRead.js — ── UI_SAY_IT_20261225 ── (TD-356)
 *
 * What the app knows about today's live positions after one answer of /positions/today.
 *
 * With Zerodha signed out, or its answer missing, the backend sends empty lists and zeros
 * (accounts.zerodha.ok = false), so the header, the phone's line and the bottom bar said "+₹0"
 * while trades were open. An answer that could not be read is now not taken for "no trades":
 * the last good one stays for a minute, then `known` is false and the pages show a dash.
 * No imports: frontend/scripts/test_kit_state.mjs runs it in node. */
export const KEEP_MS = 60000;   // four polls

const num = (v) => (typeof v === "number" && !isNaN(v) ? v : 0);

export const NOTHING_READ = { open: [], closed: [], realisedPnl: 0, partial: false, readAt: null, known: false };

/** `answer`: the backend's, or null when it did not answer. `now`: ms. */
export function nextPositions(prev, answer, now) {
  const signedOut = answer?.accounts?.zerodha?.ok === false;
  if (!answer || signedOut) {
    if (prev.known && now - prev.readAt <= KEEP_MS) return prev;
    return signedOut ? NOTHING_READ : prev.known ? { ...prev, known: false } : prev;
  }
  const open = answer.open || [];
  const closed = answer.closed || [];
  return { open, closed, realisedPnl: closed.reduce((s, x) => s + num(x.pnl), 0),
           partial: answer.partial === true, readAt: now, known: true };
}
