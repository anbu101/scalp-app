/**
 * ── IC_TRAIL_VIEW_20261222 ── (TD-319) the trailing SL of a condor's adjustment buy, as a line under its leg in ICPanel.
 * `leg.trail` comes from the engine (ICGroupManager.trail_view) with every 5-second refresh: `high` = the best 1-minute
 * close since entry, `sl` = the level that high gives (null until the trailing has started), `arm_at` = the high at
 * which it starts. Nothing is worked out here but the bar: red end = the stop in force, green end = the high (started)
 * or the level where it starts (not yet), the mark = the latest price.
 */
import { colors, alpha } from "../../tokens";

const px = (v) => (v === null || v === undefined ? "—" : Number(v).toFixed(2));

export function trailBar(leg) {
  const t = leg.trail;
  if (!t || leg.ltp === null || leg.ltp === undefined) return null;
  const lo = t.armed ? t.sl : (leg.sl || leg.entry_price), hi = t.armed ? t.high : t.arm_at;
  if (!(hi > lo)) return null;
  return Math.max(0, Math.min(1, (leg.ltp - lo) / (hi - lo)));
}

export default function TrailRow({ leg, colSpan }) {
  const t = leg.trail;
  if (!t || leg.state !== "OPEN") return null;
  const pos = trailBar(leg);
  const tint = t.armed ? colors.success : colors.text.muted;
  const fig = (label, v, color) => (
    <span style={{ whiteSpace: "nowrap" }}>{label} <b style={{ color: color || colors.text.primary, fontFamily: "monospace", fontSize: 12.5 }}>{px(v)}</b></span>);
  const gap = leg.ltp === null || leg.ltp === undefined ? null : t.armed ? leg.ltp - t.sl : t.arm_at - leg.ltp;
  return (
    <tr data-testid="ic-trail" data-armed={t.armed ? "1" : "0"}>
      <td colSpan={colSpan} style={{ padding: "0 8px 7px" }}>
        <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: "4px 14px", padding: "6px 10px", borderRadius: 6,
          fontSize: 11.5, color: colors.text.secondary, background: alpha(tint, 8), border: `1px solid ${alpha(tint, 28)}` }}>
          <b style={{ color: t.armed ? colors.success : colors.text.secondary }}>{t.armed ? "Trailing SL on" : "Trailing SL not started"}</b>
          {fig("High", t.high)}
          {t.armed ? fig("SL", t.sl, colors.success) : fig("Starts at", t.arm_at)}
          {pos !== null && (
            <div data-testid="ic-trail-bar" data-pos={pos} style={{ position: "relative", flex: "1 1 120px", minWidth: 100, maxWidth: 260, height: 6, borderRadius: 3,
              background: `linear-gradient(90deg, ${alpha(colors.danger, 60)} 0 35%, ${alpha(colors.text.muted, 30)} 35% 65%, ${alpha(colors.success, 55)} 65% 100%)` }}>
              <i style={{ position: "absolute", top: -4, left: `calc(${pos * 100}% - 1.5px)`, width: 3, height: 14, borderRadius: 2, background: colors.text.primary }} />
            </div>
          )}
          {gap !== null && (
            <span>{t.armed ? (gap > 0 ? `${px(gap)} pts above SL` : "at or past the SL") : (gap > 0 ? `${px(gap)} pts to go` : "starts if this minute closes here")}</span>)}
          <span style={{ color: colors.text.muted }}>
            {t.armed ? `sells when a 1-minute close is at or under the SL (${t.give_pct}% under the high)`
              : `starts at +${t.arm_pct}%, then follows ${t.give_pct}% under the high`}
          </span>
        </div>
      </td>
    </tr>
  );
}
