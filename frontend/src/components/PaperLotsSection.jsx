/**
 * ── PAPER_LOTS_20261030 ── paper-twin lot counts for PAPER+LIVE mode.
 *
 * Intended path: src/components/PaperLotsSection.jsx
 *
 * One paper value per lots field. Blank / 0 = same as live. Stored in the
 * strategy config as  paper_lots = { "<lots path, '.' → '/'>": n }  so the
 * backend whitelist (config/lots_whitelist.py friend_paths), the licence
 * max-lots clamp and the paper-twin sizer (trading/paper_lots.py) all key
 * off the same names. Used by the admin Settings page (one row per lots
 * field) and by LotsOnlySettings (one row per user-facing field; a field
 * covering several paths writes the same value to each).
 */

import { colors, alpha } from "../tokens";   // ── UI_SAY_IT_20261225 ── (TD-356, DEF-283) alpha(): two hex digits after a theme variable are no colour, the browser drops them
import { useIsMobile } from "../hooks/useIsMobile";
import { fieldStyle } from "./settings/form";   // ── UI_ONE_LOOK_20261225 ── (TD-360, finding 22)

export const paperKey = (path) => String(path).replace(/\./g, "/");

export const isPaperLive = (mode) =>
  String(mode || "").toUpperCase().replace(/[+\s-]/g, "_") === "PAPER_LIVE";

function pathGet(obj, dotted) {
  let cur = obj;
  for (const seg of String(dotted).split(".")) {
    if (cur == null) return undefined;
    cur = Array.isArray(cur) ? cur[Number(seg)] : cur[seg];
  }
  return cur;
}

/* Admin rows — one per lots field. Mirror of backend LOTS_PATHS. */
export function adminPaperRows(id, cfg) {
  const R = (path, label) => ({ label, paths: [path], live: pathGet(cfg, path) });
  switch (id) {
    case "SCALP_V1": case "SCALP_V3": case "SCALP_V5": case "HA_V1":
    case "VET_V1": case "BRK_V1":
      return [R("quantity.lots", "Lots")];
    case "ORB_V1": case "EMC_V1": case "SNX_V1": case "BB_V3":   // ── BB3_LIVE_20261229 ── ── SNX_V1_20261228 ──
      return [R("lots", "Lots")];
    case "BB_V1":
      return [R("lots", "Total lots")];
    case "BB_V2":
      return [R("ce_lots", "CE lots"), R("pe_lots", "PE lots")];
    case "TSG_V1": case "TSG_V2":   // ── TSG_V2_20261216 ──
      return [R("lots", "Lots"), R("expiry_lots", "Expiry-day lots")];
    case "TMA_V1":
      return [R("c1.sell.lots", "Sold option"), R("c1.buy.lots", "Hedge")];
    case "TMA_V2":
      return [R("s1.main.lots", "Sold option"), R("s1.hedge.lots", "Hedge")];
    case "IC_V1": case "IC_V2": case "IC_V4": {   // ── IC4_ICEFIELD_20261211 ──
      const legs = (Array.isArray(cfg?.legs) ? cfg.legs : []).slice(0, 4).map((leg, i) =>
        R(`legs.${i}.lots`, `${leg?.id || `L${i + 1}`} ${leg?.action === "SELL" ? "Sell" : "Buy"} ${leg?.opt_type || ""}`));
      if (id === "IC_V2" || id === "IC_V4") {
        legs.push(R("adjust.L1.lots", "After L1: buy CE"), R("adjust.L2.lots", "After L2: buy PE"));
      }
      return legs;
    }
    default:
      return [];
  }
}

/**
 * rows   [{ label, paths: [...], live }]
 * paper  current paper_lots object (may be undefined)
 * onSet  (nextPaperLotsObject) => void
 * maxLots  >0 clamps input (non-admin licence cap)
 */
export default function PaperLotsSection({ rows, paper, onSet, maxLots = 0 }) {
  const isMobile = useIsMobile();
  if (!rows || !rows.length) return null;
  const cur = paper && typeof paper === "object" ? paper : {};

  const setRow = (row, raw) => {
    let n = Math.max(0, Math.floor(Number(raw) || 0));
    if (maxLots > 0 && n > maxLots) n = maxLots;
    const next = { ...cur };
    for (const p of row.paths) next[paperKey(p)] = n;
    onSet(next);
  };

  // ── UI_ONE_LOOK_20261225 ── (TD-360, finding 22) one box on both Settings pages, in sentences; it fits a card on a phone
  return (
    <div style={{ margin: "10px 0", padding: "10px 14px 12px", borderRadius: 10, background: colors.bg.tertiary, border: `1px solid ${alpha(colors.warning, 33)}` }}>
      <div style={{ fontSize: 14, fontWeight: 600, lineHeight: "20px", color: colors.text.primary }}>Paper size</div>
      <div style={{ marginBottom: 8, fontSize: 13, lineHeight: 1.45, color: colors.text.secondary }}>
        In PAPER + LIVE the paper trade copies every live one at its real prices, with these lots. Empty = as in LIVE.
        {maxLots > 0 ? ` At most ${maxLots} lots.` : ""} Counts from the next trade.
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) 44px 84px 40px", gap: 8, alignItems: "center", fontSize: 13, color: colors.text.secondary, maxWidth: 460 }}>
        <span>Lots</span><span>LIVE</span><span>PAPER</span><span />
        {rows.map((row) => {
          const v = Number(cur[paperKey(row.paths[0])]) || 0;
          const live = Number(row.live) || 0;
          const note = v > 0 && live > 0 && v !== live
            ? `×${(v / live).toFixed(v % live === 0 ? 0 : 2)}`
            : "";
          return (
            <div key={row.paths.join("|")} style={{ display: "contents" }}>
              <span style={{ color: colors.text.primary }}>{row.label}</span>
              <span style={{ fontSize: 14, fontVariantNumeric: "tabular-nums" }}>{live > 0 ? live : "—"}</span>
              <input
                type="number" min={0} step={1} max={maxLots > 0 ? maxLots : undefined}
                placeholder="same" value={v > 0 ? v : ""}
                onChange={(e) => setRow(row, e.target.value)}
                aria-label={`Paper ${row.label}`}
                style={{ ...fieldStyle(isMobile), width: "100%" }}
              />
              <span style={{ color: colors.warning }}>{note}</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
