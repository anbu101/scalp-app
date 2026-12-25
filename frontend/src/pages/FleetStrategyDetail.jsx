/**
 * ── FLEET_STRAT_DETAIL_20261221 ── (TD-311) what a strategy's box on the Fleet page opens to, under its machine's row:
 * each open leg (BUY / SELL, strike, expiry, quantity, when it was entered, entry, the machine's latest price, P&L,
 * its target and stop, and a bar showing where the price stands between them), one bar for a strategy that exits on
 * its whole MTM, then today's closed legs with their exit reason. Every figure comes from the portal
 * (pages.strategy_detail, the website's own reading, sent as `detail` on each strategy of a machine): nothing is
 * worked out here but the formatting. `stacked` is the phone layout: a leg's figures under its name.
 * Texts from machines are plain text.
 */
import { colors, spacing, alpha, pnlColor } from "../tokens";
import { inr, num as px, hm, hms, small, mono, linkBtn, quietNote } from "./fleetKit";   // ── UI_FLEET_20261225 ── quietNote

/* The distance bar: green end = the left level (a target, or the entry), red end = the right one (the stop);
   the thick mark is the live figure, the thin one the entry (or ₹0). */
export function DistanceBar({ pos, mark }) {
  const p = Math.max(0, Math.min(1, Number(pos) || 0));
  return (
    <div data-testid="fleet-x-bar" data-pos={p} style={{ position: "relative", height: 6, borderRadius: 3, margin: "4px 0", minWidth: 110,
      background: `linear-gradient(90deg, ${alpha(colors.success, 55)} 0 35%, ${alpha(colors.text.muted, 30)} 35% 65%, ${alpha(colors.danger, 60)} 65% 100%)` }}>
      {mark !== null && mark !== undefined && (
        <i style={{ position: "absolute", top: -2, left: `${mark * 100}%`, width: 1, height: 10, background: colors.text.muted }} />)}
      <i style={{ position: "absolute", top: -4, left: `calc(${p * 100}% - 1.5px)`, width: 3, height: 14, borderRadius: 2,
        background: colors.text.primary }} />
    </div>
  );
}

function Side({ side }) {
  const c = side === "SELL" ? colors.danger : colors.success;
  return <span style={{ fontSize: 10.5, fontWeight: 700, borderRadius: 4, padding: "1px 5px", marginRight: 7, background: alpha(c, 18), color: c }}>{side}</span>;
}

const dim = { ...small, fontSize: 11 };
const th = { ...dim, fontWeight: 500, textAlign: "right", padding: "3px 8px", letterSpacing: ".03em", whiteSpace: "nowrap" };
const td = { padding: "7px 8px", borderTop: `1px solid ${colors.border.dark}`, fontSize: 13.5, textAlign: "right", whiteSpace: "nowrap",
  fontVariantNumeric: "tabular-nums", color: colors.text.primary, borderRadius: 0 };
const first = { textAlign: "left", paddingLeft: 2 };
const tdc = { ...td, padding: "5px 8px", fontSize: 12.5, color: colors.text.secondary };
const pairs = { display: "flex", flexWrap: "wrap", gap: "0 12px", lineHeight: 1.7 };   // a phone: the figures wrap under the leg's name
const pair = (label, value, color) => (
  <span style={{ whiteSpace: "nowrap" }}><span style={dim}>{label} </span>
    <span style={{ ...mono, color: color || colors.text.primary }}>{value}</span></span>);

function ends(open) {
  if (open.some((v) => v.bar && v.bar.left === "target" && v.bar.right === "stop")) return "TARGET ← PRICE → STOP";
  if (open.some((v) => v.bar && v.bar.right === "stop")) return "PRICE → STOP";
  return "TARGET ← PRICE";
}
/* ── IC_TRAIL_VIEW_20261222 ── (TD-319) a bought leg's trailing SL (the portal's `trail`): the high and the SL it gives, or where it starts */
function TrailNote({ t }) {
  const b = (v) => <b style={{ color: t.armed ? colors.success : colors.text.primary, fontVariantNumeric: "tabular-nums" }}>{px(v)}</b>;
  return (
    <div data-testid="fleet-x-trail" data-armed={t.armed ? "1" : "0"} style={{ ...dim, marginTop: 2 }}>
      {t.armed ? <>Trailing SL {b(t.sl)} · high {b(t.high)}</>
        : <>Trailing SL starts at {b(t.arm_at)}{t.arm_pct !== null && t.arm_pct !== undefined && ` (+${t.arm_pct}%)`} · high {b(t.high)}</>}
    </div>
  );
}
const barNote = (b) => `${b.left === "entry" ? "from entry · " : ""}${b.text}`;
/* ── FLEET_STRAT_ONE_20261221 ── (DEF-231) a leg entered on an earlier day carries that date (the portal's `entry_day`: "18 Dec") */
const entered = (v) => (v.entry_ts ? `${v.entry_day ? `${v.entry_day} ` : ""}${hm(v.entry_ts)}` : "—");
/* (DEF-230) why the legs have no price: the portal's `note` (the machine's app version and what to update to) */
const OLD_APP = "This machine's app does not send live prices, stops and targets yet: update it to the latest version";

export default function StrategyDetail({ d, go, onClose, stacked = false, old = 0 }) {   // ── UI_FLEET_20261225 ── old: the time these figures are from
  const pc = old ? () => colors.text.muted : pnlColor;   // (TD-358, finding 11) a quiet machine's figures are grey
  const open = d.open || [], closed = d.closed || [];
  const counts = [open.length ? `${open.length} leg${open.length === 1 ? "" : "s"} open` : "",
    closed.length ? `${closed.length} closed today` : ""].filter(Boolean).join(" · ") || "no legs today";
  const fig = (label, v) => (
    <span style={{ fontSize: 12.5, color: colors.text.muted }}>{label} <b style={{ fontSize: 13.5, color: pc(v) }}>{inr(v)}</b></span>);
  const bars = open.some((v) => v.bar || v.trail);
  const w = d.whole;
  return (
    <div data-testid="fleet-x-panel" data-x={`${d.key}|${d.id}`} style={{ background: colors.bg.tertiary, border: `1px solid ${colors.border.light}`,
      borderRadius: 10, padding: stacked ? "10px 10px 8px" : "12px 14px 10px", margin: stacked ? "10px 0 0" : "4px 0 6px",
      textAlign: "left", whiteSpace: "normal" }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: "6px 14px", flexWrap: "wrap", marginBottom: 8 }}>
        <b style={{ fontSize: 15, color: colors.text.primary }}>{d.name}</b>
        {fig("MTM", d.mtm)}{fig("closed", d.realised)}{open.length > 0 && fig("open", d.unrealised)}
        <span style={{ fontSize: 12.5, color: colors.text.muted }}>{counts}</span>
        <span style={{ marginLeft: "auto", display: "flex", gap: 8 }}>
          <button type="button" style={{ ...linkBtn, padding: "2px 8px", fontSize: 11 }}
            onClick={() => go("trades", { device: d.key, strategy: d.id })}>Trades →</button>
          <button type="button" style={{ ...linkBtn, padding: "2px 8px", fontSize: 11 }} onClick={onClose} data-testid="fleet-x-close">Close ✕</button>
        </span>
      </div>

      {old > 0 && <div data-testid="fleet-x-old" style={{ fontSize: 13, color: colors.warning, margin: "0 0 10px" }}>{quietNote(old)}</div>}   {/* ── UI_FLEET_20261225 ── */}
      {open.length > 0 && !d.prices && (   /* ── FLEET_STRAT_ONE_20261221 ── (DEF-230) above the legs, so "—" does not read as a stopped feed */
        <div data-testid="fleet-x-note" style={{ fontSize: 12.5, color: colors.warning, background: alpha(colors.warning, 8),
          border: `1px solid ${alpha(colors.warning, 28)}`, borderRadius: 8, padding: "7px 10px", margin: "0 0 10px" }}>
          {d.note || OLD_APP}
        </div>
      )}

      {w && (
        <div data-testid="fleet-x-whole" style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: "6px 12px", fontSize: 12.5,
          color: colors.text.secondary, margin: "0 0 10px", padding: "8px 10px", background: alpha(colors.text.muted, 8), borderRadius: 8 }}>
          <span>Whole strategy{w.target !== null && w.target !== undefined && <>: {w.kind} at <b style={{ color: colors.success }}>{inr(w.target)}</b></>}</span>
          <div style={{ flex: "1 1 160px", minWidth: 120 }}><DistanceBar pos={w.pos} mark={w.mark} /></div>
          {w.stop !== null && w.stop !== undefined && <span>stop at <b style={{ color: colors.danger }}>{inr(w.stop)}</b></span>}
          <span>{w.text}</span>
        </div>
      )}

      {open.length > 0 && !stacked && (
        <table style={{ borderCollapse: "collapse", width: "100%" }} data-testid="fleet-x-open">
          <thead><tr>
            <th style={{ ...th, ...first }}>OPEN LEGS</th><th style={th}>ENTERED</th><th style={th}>ENTRY</th><th style={th}>LTP</th>
            <th style={th}>P&amp;L</th><th style={th}>TARGET</th><th style={th}>STOP</th>
            {bars && <th style={{ ...th, textAlign: "left", paddingLeft: 18, width: "30%" }}>{ends(open)}</th>}
          </tr></thead>
          <tbody>
            {open.map((v) => (
              <tr key={v.id} data-testid="fleet-x-leg">
                <td style={{ ...td, ...first }}><Side side={v.side} /><b>{v.name}</b>
                  <span style={{ ...dim, marginLeft: 6 }}>{[v.expiry, `${v.qty} qty`].filter(Boolean).join(" · ")}</span></td>
                <td style={td}>{entered(v)}</td>
                <td style={td}>{px(v.entry)}</td>
                <td style={td}><b>{px(v.ltp)}</b>{v.stale && <span style={{ ...dim, marginLeft: 6 }}>old</span>}</td>
                <td style={{ ...td, color: pc(v.pnl) }}><b>{v.pnl === null || v.pnl === undefined ? "—" : inr(v.pnl)}</b></td>
                <td style={td}>{px(v.tp)}</td>
                <td style={td}>{px(v.sl)}</td>
                {bars && <td style={{ ...td, textAlign: "left", paddingLeft: 18, whiteSpace: "normal" }}>
                  {v.bar && <><DistanceBar pos={v.bar.pos} mark={v.bar.mark} /><span style={dim}>{barNote(v.bar)}</span></>}
                  {v.trail && <TrailNote t={v.trail} />}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {open.length > 0 && stacked && (
        <div data-testid="fleet-x-open">
          {open.map((v) => (
            <div key={v.id} data-testid="fleet-x-leg" style={{ borderTop: `1px solid ${colors.border.dark}`, padding: "6px 0", fontSize: 13 }}>
              <div><Side side={v.side} /><b style={{ color: colors.text.primary }}>{v.name}</b>
                <span style={{ ...dim, marginLeft: 6 }}>{[v.expiry, `${v.qty} qty`].filter(Boolean).join(" · ")}</span></div>
              <div style={{ ...pairs, marginTop: 2 }}>
                {pair("Entered", entered(v))}{pair("Entry", px(v.entry))}
                {pair("LTP", `${px(v.ltp)}${v.stale ? " (old)" : ""}`)}
                {pair("P&L", v.pnl === null || v.pnl === undefined ? "—" : inr(v.pnl), pc(v.pnl))}
                {v.tp !== null && v.tp !== undefined && pair("Target", px(v.tp))}
                {v.sl !== null && v.sl !== undefined && pair("Stop", px(v.sl))}
              </div>
              {v.bar && <><DistanceBar pos={v.bar.pos} mark={v.bar.mark} /><div style={dim}>{barNote(v.bar)}</div></>}
              {v.trail && <TrailNote t={v.trail} />}
            </div>
          ))}
        </div>
      )}

      {closed.length > 0 && (
        <div style={{ marginTop: open.length ? 10 : 0 }} data-testid="fleet-x-closed">
          <div style={{ ...dim, letterSpacing: ".06em", marginBottom: 2 }}>CLOSED TODAY</div>
          {stacked ? closed.map((v) => (
            <div key={v.id} data-testid="fleet-x-closed-leg" style={{ borderTop: `1px solid ${colors.border.dark}`, padding: "5px 0", fontSize: 12.5,
              color: colors.text.secondary }}>
              <div><Side side={v.side} />{v.name}<span style={{ ...dim, marginLeft: 6 }}>{v.qty} qty</span></div>
              <div style={pairs}>
                {pair("In → out", `${entered(v)} → ${v.exit_ts ? hm(v.exit_ts) : "—"}`)}
                {pair("Price", `${px(v.entry)} → ${px(v.exit)}`)}{pair("Exit", v.reason || "—")}
                {pair("P&L", v.pnl === null || v.pnl === undefined ? "—" : inr(v.pnl), pc(v.pnl))}
              </div>
            </div>
          )) : (
            <table style={{ borderCollapse: "collapse", width: "100%" }}><tbody>
              {closed.map((v) => (
                <tr key={v.id} data-testid="fleet-x-closed-leg">
                  <td style={{ ...tdc, ...first }}><Side side={v.side} />{v.name}<span style={{ ...dim, marginLeft: 6 }}>{v.qty} qty</span></td>
                  <td style={tdc}>{entered(v)} → {v.exit_ts ? hm(v.exit_ts) : "—"}</td>
                  <td style={tdc}>{px(v.entry)} → {px(v.exit)}</td>
                  <td style={tdc}>{v.reason || "—"}</td>
                  <td style={{ ...tdc, color: pc(v.pnl) }}>{v.pnl === null || v.pnl === undefined ? "—" : inr(v.pnl)}</td>
                </tr>
              ))}
            </tbody></table>
          )}
        </div>
      )}

      {open.length === 0 && closed.length === 0 && <div style={dim}>No legs of today reported for this strategy yet.</div>}
      {open.length > 0 && d.prices && (
        <div style={{ ...dim, marginTop: spacing.sm }} data-testid="fleet-x-foot">
          {`Prices as this machine reported them at ${d.asof ? hms(d.asof) : "—"} · sent every 5 s in market hours`}
        </div>
      )}
    </div>
  );
}
