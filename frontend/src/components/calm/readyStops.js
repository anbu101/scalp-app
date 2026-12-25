// frontend/src/components/calm/readyStops.js — ── READY_HEDGE_STOPS_20261130 ── (DEF-122)
// The "Carried stops at broker" row of the Ready panel: [state, text] from /api/fleet/ready's
// carried_stops. A carried BUY hedge wing (IC L3/L4: no SL, no TP, no GTT) needs no stop, so it
// is not counted against the stops: 2 stops armed + 2 wings is "2 of 2 armed · 2 hedges need
// none" (green), not "2 of 4 armed" (red). A SELL, or any leg with an SL / TP but no GTT, still
// counts as a stop that is missing. No imports: frontend/scripts/test_ready_stops.mjs runs it in node.
//   takenDown  the clock is past 09:14 (the stops are taken down for the 09:16 exit)
//   zOk        the Zerodha session is live (the Kite GTT list can be read)
//   plain      ── UI_SAY_IT_20261225 ── (TD-356) not the admin: which leg needs no stop and when the strategy exits are rules
export function stopsSummary(stops, { takenDown = false, zOk = false, plain = false } = {}) {
  const list = (stops || []).filter((c) => c && c.legs);
  if (!list.length) return null;
  if (takenDown) return ["idle", plain ? "taken down before the open" : "taken down at 09:14 for the 09:16 exit"];
  const legs = list.reduce((n, c) => n + (c.legs || 0), 0);
  const noStop = list.reduce((n, c) => n + Math.min(c.no_stop || 0, c.legs || 0), 0);
  const need = legs - noStop;
  const hedges = noStop && !plain ? ` · ${noStop} hedge${noStop === 1 ? "" : "s"} need${noStop === 1 ? "s" : ""} none` : "";
  if (need === 0) return ["ok", `none needed${hedges}`];
  if (list.some((c) => c.armed == null)) return ["warn", zOk ? "Kite list not readable yet" : "log in to Zerodha to check"];
  const armed = list.reduce((n, c) => n + (c.armed || 0), 0);
  return [armed >= need ? "ok" : "bad", `${armed} of ${need} armed${hedges}`];
}
