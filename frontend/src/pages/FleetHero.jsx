/* frontend/src/pages/FleetHero.jsx — ── FLEET_HERO_20261218 ── (TD-294)
 *
 * The top of the Fleet dashboard, laid out as the app's own Dashboard hero (components/calm/CalmHero.jsx): the fleet's
 * MTM as the one big number, Closed / Open / From high under it, the NIFTY / BANKNIFTY tickers, and the day's chart
 * (components/calm/CalmChart.jsx, the Dashboard's own): the fleet's line, all machines added up, with the picked index
 * dashed on the right-hand % scale. Under it, as one strip, the four figures the boxes used to show.
 *
 * Machines on the chart: with two or more machines a chip per machine sits above the chart. Picking one (or several)
 * adds that machine's own line, its name at the line's end and its figure in the hover box. None is picked at first;
 * the pick is remembered on this computer. With one machine its line IS the fleet's, so there is nothing to pick.
 *
 * Data: the answer the dashboard already loads (/api/fleet-view/data: totals, fleet_series, each machine's series)
 * plus the app's own index line (useIndexPaths → /api/fleet/indices on the app's backend, as on the Dashboard).
 * ── FLEET_DASH_LAYOUT_20261218 ── (TD-300) laid out as the website's top now, in a panel as wide as the machines table:
 * one row (the big number, Closed / Open / From high, the tickers), the machine chips, then the chart across the
 * panel's whole width, low enough that the table under it is on the first screen; the four figures in a thin strip.
 * Nothing here calls the Fleet Monitor itself. Closed / Open need totals.realised / totals.unrealised
 * (monitor_server/app_fleet.py, same fence); a portal that does not send them yet leaves those two out and the rest
 * still draws. Rupees round as the website does (fleetKit.inr). Machine names are shown as plain text.
 */
import { useState } from "react";
import { C, T, SP, tone, inSession } from "../components/calm/calm";
import CalmChart from "../components/calm/CalmChart";
import { IndexChips, INDEX_COLOR } from "../components/calm/CalmHero";
import { useIndexPaths } from "../components/calm/useIndexPaths";
import { nowMinIst } from "../components/fleet/fleetFormat";
import { colors } from "../tokens";
import { inr, hm, mono, box, oldSince, fleetScope, OldLine, StopsHit } from "./fleetKit";   // ── UI_FLEET_20261225 ── the last four

const OVERLAY_KEY = "scalp.fleet.indexOverlay";     // which index is drawn (the Dashboard keeps its own choice)
const MACHINES_KEY = "scalp.fleet.chartMachines";   // which machines' lines are drawn
/* five line colours that are none of profit, loss, NIFTY blue or BANKNIFTY amber; a sixth machine starts again */
export const MACHINE_COLORS = ["#9B8AFB", "#2DD4BF", "#FB923C", "#94A3B8", "#F472B6"];

function stored(key, fallback) {
  try {
    const v = JSON.parse(localStorage.getItem(key) || "null");
    return Array.isArray(v) ? v.filter((x) => typeof x === "string") : fallback;
  } catch { return fallback; }
}
function keep(key, v) { try { localStorage.setItem(key, JSON.stringify(v)); } catch {} }

const numOrNull = (v) => (v === null || v === undefined || !Number.isFinite(Number(v)) ? null : Number(v));
const rupees = (v) => inr(Math.abs(v), false);   // "₹14,890": the arrow beside it says which way

/* today's high of the fleet line (the number now counts too: it can be newer than the line's last minute) */
export function fleetPeak(series, mtm) {
  const vals = (series || []).map((p) => Number(p[1])).filter(Number.isFinite);
  if (!vals.length) return null;
  return Math.max(...vals, numOrNull(mtm) ?? -Infinity);
}

/* Closed ▼ ₹14,890 │ Open ▲ ₹9,664 │ From high ▼ ₹7,570 — the Dashboard's line (CalmHero HeroSplit), fleet figures */
function Split({ realised, unrealised, mtm, peak, compact }) {
  const size = compact ? 14 : 17;
  const lab = { fontSize: Math.round(size * 0.55), letterSpacing: "0.14em", textTransform: "uppercase", color: C.muted, fontWeight: 600 };
  const parts = [];
  const r = numOrNull(realised), u = numOrNull(unrealised);
  if (r !== null && Math.round(r)) parts.push({ id: "closed", k: "Closed", up: r > 0, v: rupees(r), title: `Closed trades ${r > 0 ? "made" : "lost"} ${rupees(r)}, before charges` });
  if (u !== null && Math.round(u)) parts.push({ id: "open", k: "Open", up: u > 0, v: rupees(u), title: `Open positions are ${u > 0 ? "up" : "down"} ${rupees(u)}` });
  if (peak !== null && numOrNull(mtm) !== null) {
    const off = peak - Number(mtm);
    parts.push(off > 0.5 ? { id: "high", k: "From high", grey: true, v: rupees(off), title: `${rupees(off)} below today's high` }
      : { id: "high", k: "At today's high", grey: true, v: null, title: "At today's high" });
  }
  if (!parts.length) return null;
  return (
    // every part carries a left divider; the row is pulled left by one divider's width and the outer box clips it,
    // so the part that starts a line (the first, or one after a wrap) shows none
    <div style={{ overflow: "hidden" }}>
      <div data-testid="fleet-hero-split" style={{ display: "flex", flexWrap: "wrap", alignItems: "baseline", rowGap: SP.xs,
        marginLeft: -(2 * SP.md - 3), fontSize: size, lineHeight: `${size + 8}px` }}>
        {parts.map((p) => {
          const col = p.grey ? C.muted : p.up ? C.up : C.down;
          return (
            <span key={p.id} data-part={p.id} title={p.title} style={{ display: "inline-flex", alignItems: "baseline", gap: 5, whiteSpace: "nowrap",
              marginLeft: SP.md - 2, paddingLeft: SP.md - 2, borderLeft: `1px solid ${C.line}` }}>
              <span style={lab}>{p.k}</span>
              {p.v !== null && <span aria-hidden="true" style={{ fontSize: Math.round(size * 0.75), color: col }}>{p.grey || !p.up ? "▼" : "▲"}</span>}
              {p.v !== null && <b style={{ fontWeight: 700, ...T.num, color: p.grey ? C.sub : col }}>{p.v}</b>}
            </span>
          );
        })}
      </div>
    </div>
  );
}

/* one chip per machine: its line colour, name and MTM; pressed = its line is on the chart */
function MachineChips({ machines, picked, toggle, compact }) {
  return (
    <div role="group" aria-label="Show a machine's own line on the chart" data-testid="fleet-hero-machines"
      style={{ display: "flex", gap: SP.sm, flexWrap: "wrap", alignItems: "center", justifyContent: "flex-start", minWidth: 0 }}>
      <span style={{ ...T.meta, color: C.muted }}>Add a machine</span>
      {machines.map((m) => {
        const sel = picked.includes(m.key);
        const none = m.series.length < 2;
        return (
          <button key={m.key} type="button" aria-pressed={sel} data-machine={m.key} disabled={none} onClick={() => toggle(m.key)}
            title={none ? `${m.label} has no line yet today` : sel ? `Take ${m.label} off the chart` : `Add ${m.label}'s own line to the chart`}
            style={{ display: "inline-flex", alignItems: "center", gap: 6, minHeight: 30, maxWidth: "100%", cursor: none ? "default" : "pointer", font: "inherit",
              ...T.meta, fontSize: 13, color: C.ink, borderRadius: 999, padding: `${SP.xs}px ${SP.md + 2}px`, opacity: none ? 0.5 : 1,
              background: sel ? C.surface : "transparent", border: `1px solid ${C.line}` }}>
            <span aria-hidden="true" style={{ width: 14, flexShrink: 0, borderTop: `2px solid ${sel ? m.color : C.muted}` }} />
            <b style={{ fontWeight: 600, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{m.label}</b>
            {m.has_numbers && <span style={{ ...T.num, fontWeight: 600, color: oldSince(m) ? C.muted : tone(m.mtm),   /* ── UI_FLEET_20261225 ── */
              whiteSpace: "nowrap" }}>{inr(m.mtm)}</span>}
          </button>
        );
      })}
    </div>
  );
}

function Stat({ label, value, sub, valueColor, onClick, first, compact }) {
  const Tag = onClick ? "button" : "div";
  return (
    <Tag type={onClick ? "button" : undefined} onClick={onClick}
      style={{ flex: compact ? "1 1 40%" : "1 1 150px", minWidth: 0, textAlign: "left", font: "inherit", color: "inherit", background: "transparent",
        border: 0, borderLeft: first ? "1px solid transparent" : `1px solid ${C.line}`, borderRadius: 0, margin: 0,
        padding: `0 ${SP.md}px 0 ${SP.lg}px`, cursor: onClick ? "pointer" : undefined }}>
      <div style={{ fontSize: 11, fontWeight: 500, lineHeight: 1.3, letterSpacing: "0.5px", textTransform: "uppercase", color: C.muted }}>{label}</div>
      <div style={{ display: "flex", flexWrap: compact ? "wrap" : "nowrap", alignItems: "baseline", columnGap: SP.sm, minWidth: 0 }}>
        <span style={{ ...mono, fontSize: 17, fontWeight: 700, whiteSpace: "nowrap", color: valueColor || C.ink }}>{value}</span>
        {sub && <span style={{ ...T.meta, color: C.muted, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis",
          whiteSpace: typeof sub === "string" ? "nowrap" : "normal" }}>{sub}</span>}{/* ── UI_FLEET_20261225 ── the stops line may take two lines: its money is never cut */}
      </div>
    </Tag>
  );
}

export default function FleetHero({ d, isMobile, go, onlineSub }) {
  const compact = !!isMobile;
  const t = d.totals || {};
  const nowMin = nowMinIst();   // the page draws again with every poll (5 s), so this keeps up
  const market = useIndexPaths(nowMin, inSession(nowMin));
  const [on, setOn] = useState(() => stored(OVERLAY_KEY, ["NIFTY"]));
  const [picked, setPicked] = useState(() => stored(MACHINES_KEY, []));
  const flip = (set, key) => (k) => set((o) => { const n = o.includes(k) ? o.filter((x) => x !== k) : [...o, k]; keep(key, n); return n; });
  const toggleIndex = flip(setOn, OVERLAY_KEY), toggleMachine = flip(setPicked, MACHINES_KEY);

  // a machine keeps its colour all day: by name, not by the dashboard's order (problem first, then MTM), which moves
  const machines = [...(d.machines || [])]
    .sort((a, b) => String(a.label).toLowerCase().localeCompare(String(b.label).toLowerCase()) || String(a.key).localeCompare(String(b.key)))
    .map((m, i) => ({ ...m, series: Array.isArray(m.series) ? m.series : [], color: MACHINE_COLORS[i % MACHINE_COLORS.length] }));
  const canPick = machines.length > 1;
  const series = Array.isArray(d.fleet_series) ? d.fleet_series : [];
  const mtm = numOrNull(t.mtm);
  const lines = [{ key: "fleet", label: "Fleet", path: series, primary: true, color: tone(mtm ?? 0) }]
    .concat(canPick ? machines.filter((m) => picked.includes(m.key) && m.series.length > 1)
      .map((m) => ({ key: `m:${m.key}`, label: m.label, path: m.series, color: m.color, labelColor: m.color, primary: false })) : []);
  const overlays = on.filter((k) => market?.[k]?.prev && (market[k].path || []).length > 1)
    .map((k) => ({ key: k, label: k, color: INDEX_COLOR[k], prev: market[k].prev, path: market[k].path }));
  const bigStyle = compact ? T.heroSm : { ...T.hero, fontSize: 40, lineHeight: "44px" };
  const scope = fleetScope(d);   // ── UI_FLEET_20261225 ── (TD-358, finding 11) "5 of 6 machines reporting" and whose old figures are in the total

  return (
    <div data-testid="fleet-hero" style={{ ...box, padding: `${SP.md}px ${SP.lg}px`, display: "flex", flexDirection: "column", gap: SP.sm }}>
      <section aria-label="Fleet today" style={{ display: "flex", flexDirection: "column", gap: SP.sm, minWidth: 0 }}>
        <div style={{ display: "flex", alignItems: "center", gap: SP.sm, ...T.meta, color: C.muted }}>
          <span style={{ ...T.meta, fontWeight: 600, letterSpacing: "0.06em", color: C.ink, border: `1px solid ${C.ink}`, borderRadius: 4, padding: `0 ${SP.xs}px` }}>LIVE</span>
          <span title="realised + open, before charges">Fleet MTM today · {scope.text}</span>
        </div>
        <div data-testid="fleet-hero-row" style={{ display: "flex", flexWrap: "wrap", alignItems: "center", columnGap: SP.md, rowGap: SP.sm, minWidth: 0 }}>
          <div data-testid="fleet-hero-figure" style={{ ...bigStyle, color: scope.allOld ? C.muted : tone(mtm ?? 0), whiteSpace: "nowrap" }}>{inr(t.mtm)}</div>
          <Split realised={t.realised} unrealised={t.unrealised} mtm={t.mtm} peak={fleetPeak(series, t.mtm)} compact />
          <div style={{ marginLeft: compact ? 0 : "auto", minWidth: 0 }}><IndexChips market={market} on={on} toggle={toggleIndex} compact dense={!compact} /></div>
        </div>
        <OldLine text={scope.includes} testId="fleet-hero-old" />
        {canPick && <MachineChips machines={machines} picked={picked} toggle={toggleMachine} compact={compact} />}
        <CalmChart lines={lines} overlays={overlays} nowMin={nowMin} height={compact ? 120 : 170} compact={compact} note={false} />
      </section>
      <div style={{ overflow: "hidden", borderTop: `1px solid ${C.line}` }}>
        <div data-testid="fleet-hero-strip" style={{ display: "flex", flexWrap: "wrap", rowGap: SP.sm, paddingTop: SP.sm, marginLeft: -(SP.lg + 1) }}>
          <Stat first compact={compact} label="Booked after charges" value={inr(t.booked)} valueColor={tone(numOrNull(t.booked) ?? 0)} sub="closed trades" />
          <Stat compact={compact} label="Open legs" value={String(t.open_legs ?? 0)}
            sub={t.risk_to_stops !== null && t.risk_to_stops !== undefined ? <StopsHit v={t.risk_to_stops} old={scope.allOld} /> : "across the fleet"} />
          <Stat compact={compact} label="Machines online" value={`${t.online ?? 0} / ${t.machines ?? 0}`} sub={onlineSub}
            valueColor={t.online < t.machines ? colors.warning : undefined} />
          <Stat compact={compact} label="Alerts waiting" value={String(t.unacked ?? 0)} valueColor={t.unacked ? colors.danger : undefined}
            sub={t.oldest_unacked ? `oldest ${hm(t.oldest_unacked)}` : "none"} onClick={() => go("alerts", { unacked: "1", days: "7" })} />
        </div>
      </div>
    </div>
  );
}
