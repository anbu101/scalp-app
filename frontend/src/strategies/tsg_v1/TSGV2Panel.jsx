/**
 * ── TSG_V2_20261216 ── TSG_V2 "Tigris 2" panel = the TSG_V1 panel on
 * /api/tsg_v2/state, plus a strip with the V2 rules: the profit bank
 * (₹/lot, cutoff, banks today) and the CE adjustment buy (cap, when, trail,
 * anything queued for the next minute). Legs added during the day show in
 * the same table: "L1#1" = a short re-entered by the bank, "L1ADJ2" = an
 * adjustment buy.
 * ── TSG_V2_ED11_20261216 ── Edition 1.1: the strip names the start time of the post-SL buy.
 * ── TSG_V2_ED2_20261217 ── Edition 2: the strip names the expiry-day rules and the noon buy with today's status.
 */
import TSGV1Panel from "./TSGV1Panel.jsx";
import { getTSGV2State, squareOffTSGV2 } from "../../api";
import { colors } from "../../tokens";

const ACCENT2 = "#a855f7";
const muted = colors.text?.muted ?? "#6b7280";

function rules(st) {
  const b = st?.bank || {};
  const a = st?.adj || {};
  const lots = Number(st?.lots) || 0;
  const bank = Number(b.per_lot) > 0
    ? `bank ₹${Number(b.per_lot).toLocaleString("en-IN")}/lot (₹${(Number(b.per_lot) * lots).toLocaleString("en-IN")}) → re-strike ≤${b.cutoff}${b.banks != null ? ` · ${b.banks} today` : ""}`
    : "bank off";
  const when = [a.after_iv ? "IV stop" : null, a.after_sl ? `basket SL${a.sl_from ? ` (from ${a.sl_from}` : ""}${a.sl_expiry_only ? `${a.sl_from ? ", " : " ("}expiry day only` : ""}${(a.sl_from || a.sl_expiry_only) ? ")" : ""}` : null].filter(Boolean).join(" + ");   // ── TSG_V2_ED2_20261217 ──
  const n = st?.noon || {};
  const noon = n.on
    ? `noon buy ${n.time} ±${n.move_pct}% ≤₹${n.cap} · stop −${n.stop_pct}% · BE +${n.be_pct}% · check ${n.check || "—"}${n.status ? ` · today: ${n.status}` : ""}`
    : "noon buy off";
  const wings = Number(st?.wing_max_away) > 0 ? `wings ≤₹${st.wing_max_away} away from expiry${st?.is_expiry ? " · today is expiry day" : ""}` : null;
  const buy = (Number(a.ce_max) > 0 || Number(a.pe_max) > 0)
    ? `buy ${Number(a.ce_max) > 0 ? `CE ≤₹${a.ce_max}` : ""}${Number(a.pe_max) > 0 ? ` PE ≤₹${a.pe_max}` : ""} after ${when || "—"} · trail +${a.trail_arm_pct}% / −${a.trail_giveback_pct}%`
    : "adjustment buy off";
  const q = (a.pending || []).map((p) => `${p.kind === "BANK" ? "re-sell" : "buy"} ${p.opt_type} ≤₹${p.cap}`).join(", ");
  return (
    <div style={{ marginTop: 8, fontSize: 11, color: muted, display: "flex", gap: 14, flexWrap: "wrap" }}>
      <span>{bank}</span>
      <span>{buy}</span>
      <span>{noon}</span>
      {wings ? <span>{wings}</span> : null}
      {a.post_sl ? <span style={{ color: ACCENT2 }}>basket stopped · buy runs on</span> : null}
      {q ? <span style={{ color: ACCENT2 }}>next minute: {q}</span> : null}
    </div>
  );
}

export default function TSGV2Panel(props) {
  return (
    <TSGV1Panel {...props} sid="TSG_V2" fetchState={getTSGV2State}
      doSquareOff={squareOffTSGV2} title="TSG V2 · Tigris 2" accent={ACCENT2} extra={rules} />
  );
}
