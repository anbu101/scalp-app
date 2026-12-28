// frontend/src/components/panel/usePanelState.js — ── UI_ONE_LOOK_20261225 ── (TD-360, finding 29)
// What the one panel reads: the same addresses as the old panels, at the same pace, and nothing else. The api.js getters are not used here:
// they answer a failed read with "off, nothing open". A read that fails keeps the last good answer, and the panel says from when it is.
import { useCallback, useEffect, useRef, useState } from "react";
import { getApiBase } from "../../api/base";

const GIVE_UP_MS = 10000;   // a read that hangs counts as failed
const SAY_MS = 10000;       // one missed read is not worth a line

async function get(path) {
  const stop = new AbortController(), t = setTimeout(() => stop.abort(), GIVE_UP_MS);
  try {
    const r = await fetch(`${getApiBase()}${path}`, { signal: stop.signal });
    if (!r.ok) throw new Error(String(r.status));
    const d = await r.json();
    if (d && d.error && !d.position) throw new Error("no answer");   // the routes answer 200 with "error" when they could not look
    return d;
  } finally { clearTimeout(t); }
}

/* id → [every ms, what it brings, the trade itself?]. One entry is one answer: it counts only when all of it has come. */
const state = (path, ms) => [[ms, () => get(path), true]];
const config = (id) => [15000, async () => ({ config: (await get(`/api/config?strategy_id=${id}`))?.config || {} })];
const spread = (k) => [[5000, async () => { const [t, status] = await Promise.all([get(`/api/${k}/trades?limit=100`), get(`/api/${k}/status`)]); return { trades: t.trades || [], status: status || {} }; }, true]];
const READS = {
  IC_V1: state("/api/ic/IC_V1/state", 5000), IC_V2: state("/api/ic/IC_V2/state", 5000), IC_V4: state("/api/ic/IC_V4/state", 5000),
  TSG_V1: state("/api/tsg_v1/state", 4000), TSG_V2: state("/api/tsg_v2/state", 4000), TMA_V1: spread("tma"), TMA_V2: spread("tma2"),
  VET_V1: state("/api/vet/state", 4000), ORB_V1: state("/api/orb_v1/state", 4000), EMC_V1: state("/api/emc_v1/state", 4000), BB_V3: state("/api/bb_v3/state", 4000) /* ── BB3_PAPER_20261226 ── */, SNX_V1: state("/api/snx/state", 4000) /* ── SNX_V1_20261228 ── */, BRK_V1: state("/api/brk/state", 4000),
  SCALP_V1: [[3000, async () => ({ slots: (await get("/api/scalp_v1/state")) || {} }), true], [3000, async () => ({ selection: await get("/selection/current?strategy_id=SCALP_V1") })], config("SCALP_V1"),
    [15000, async () => ({ side: (await get("/api/trade_side_mode?strategy_id=SCALP_V1"))?.mode || "BOTH" })]],
  SCALP_V3: [[3000, async () => ({ state: await get("/api/scalp_v3/state") }), true], config("SCALP_V3")], SCALP_V5: [[3000, async () => ({ state: await get("/api/scalp_v5/state") }), true], config("SCALP_V5")],
  HA_V1: [[3000, async () => ({ paper: await get("/paper_trades") }), true], [3000, async () => ({ live: await get("/api/ha/state") }), true], config("HA_V1"), [15000, async () => ({ selection: await get("/api/selection/current?strategy_id=HA_V1") })],
    [3000, async (have, admin) => {   // the last bar of the two contracts is for the admin's details only
      const out = {};
      for (const k of admin ? ["CE", "PE"] : []) { const s = have.selection?.[k]?.[0], sym = s?.symbol ?? s?.tradingsymbol; if (sym) out[k] = await get(`/api/ha_candles/latest?symbol=${sym}&timeframe=1m`).catch(() => null); }
      return { candles: out };
    }]],
};
export const canRead = (id) => !!READS[id];

/** { data, readAt, failed, reload }: data is null until everything that carries the trade has been read once. */
export function usePanelState(id, admin) {
  const [st, setSt] = useState({ data: null, readAt: null, failed: false });
  const who = useRef(admin), again = useRef(() => {});
  useEffect(() => { who.current = admin; }, [admin]);
  useEffect(() => {
    const reads = READS[id] || [], have = [], at = [], begun = Date.now();
    let on = true;
    const show = () => {
      if (!on) return;
      const main = reads.map((r, i) => (r[2] ? at[i] : undefined)).filter((_, i) => reads[i][2]), ready = main.length > 0 && main.every(Boolean), oldest = ready ? Math.min(...main) : begun;
      setSt({ data: ready ? Object.assign({}, ...have.filter(Boolean)) : null, readAt: ready ? oldest : null, failed: Date.now() - oldest > SAY_MS });
    };
    const run = async (i) => {
      const [, load, main] = reads[i];
      try { const d = await load(Object.assign({}, ...have.filter(Boolean)), who.current); if (!on) return; have[i] = d; at[i] = Date.now(); } catch { if (!main) return; }   // keep the last one
      show();
    };
    const all = () => reads.forEach((_, i) => run(i));
    again.current = () => reads.forEach((r, i) => { if (r[2]) run(i); });
    all();
    const timers = reads.map(([ms], i) => setInterval(() => run(i), ms));
    return () => { on = false; timers.forEach(clearInterval); };
  }, [id]);
  return { ...st, reload: useCallback(() => again.current(), []) };
}
