/* frontend/src/pages/backtest/compactText.js — ── COMPACT_CANDLES_20261225 ──
   The words of the "Make history smaller" card (no JSX, so node can test them:
   frontend/scripts/test_compact_history.mjs). */
export const cmpNum = (v) => Number(v || 0).toLocaleString("en-IN");

/* the backend answers an error as {"detail": "..."}; show the words only */
export function cmpErrorText(e) {
  const raw = String((e && e.message) || e || "");
  try { const j = JSON.parse(raw); if (j && typeof j.detail === "string") return j.detail; } catch { /* plain text */ }
  return raw;
}

export function cmpFileName(file) {
  if (file === "backtest.db") return "Main history (backtest.db)";
  return String(file || "").replace(/^corpus\//, "").replace(/\.db$/, "");
}

export function cmpProgressLabel(p) {
  if (!p || !p.phase) return "starting…";
  if (p.phase === "copy") return `step 1 of 4 · copying ${cmpNum(p.done)} of ${cmpNum(p.planned)} candles (the old ones are untouched)`;
  if (p.phase === "check") return `step 2 of 4 · checking ${cmpNum(p.done)} of ${cmpNum(p.planned)} candles, value for value`;
  if (p.phase === "swap") return "step 3 of 4 · every candle matched, removing the old copy";
  return "step 4 of 4 · giving the freed room back to the disk";
}

/* what one row of the list says, and whether its button can be pressed */
export function cmpRow(f, blockedBy) {
  if (!f) return { text: "", can: false };
  if (f.error) return { text: `could not be read: ${f.error}`, can: false };
  if (f.format === "compact") {
    const back = f.reclaim_gb >= 0.2;       // freed room still inside the file
    const room = f.free_gb >= f.reclaim_need_gb;
    const tail = !back ? "" : room ? ` · ${f.reclaim_gb} GB of it is freed room that can go back to the disk` : ` · ${f.reclaim_gb} GB of it is freed room; giving it back needs ${f.reclaim_need_gb} GB free (${f.free_gb} GB is free), and new candles use it meanwhile`;
    return { text: `${f.size_gb} GB · ${cmpNum(f.candles)} candles · already in the smaller format${tail}`, can: false, done: true, reclaim: back && room && !blockedBy };
  }
  const base = `${f.size_gb} GB · ${cmpNum(f.candles)} candles · would be about ${f.est_after_gb} GB`;
  if (f.free_gb < f.need_gb) return { text: `${base}. Needs ${f.need_gb} GB free while it runs; ${f.free_gb} GB is free.`, can: false, short: true };
  if (blockedBy) return { text: `${base}. Wait until ${blockedBy} has finished.`, can: false };
  const later = f.free_gb < f.need_shrink_gb ? ` The last step (giving the room back to the disk) needs ${f.need_shrink_gb} GB free; with less, it is left for later and the file stays its old size until then.` : "";
  return { text: `${base}.${later}`, can: true };
}

export function cmpDoneText(r) {
  if (!r) return "";
  if (r.already) return "This file is already in the smaller format.";
  const took = r.seconds >= 90 ? `${Math.round(r.seconds / 60)} min` : `${r.seconds} s`;
  if (r.shrunk_only) return `Done: ${r.before_gb} GB is now ${r.after_gb} GB.`;
  const size = r.shrunk ? `${r.before_gb} GB is now ${r.after_gb} GB` : "the file keeps its old size for now, because the disk was too full for the last step; the freed room is used by new candles, and the button to give it back appears when there is room";
  return `Done in ${took}: all ${cmpNum(r.candles)} candles checked identical, ${size}.`;
}
