/* frontend/src/pages/fleetKit.jsx — ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1)
 *
 * What the Fleet page's views share (pages/Fleet.jsx: sign-in + dashboard; pages/FleetViews.jsx: Machine, Alerts,
 * Trades, Timeline; pages/FleetDay.jsx: Day summary, Health; pages/FleetSupport.jsx: Support): the website's own number and time formats, the one call to the app's backend
 * (/api/fleet-view/*), the loader that polls it, the frame (title, tabs, "Open in browser", Sign out) and a table that
 * becomes stacked cards on a phone. Moved here from Fleet.jsx (FLEET_IN_APP_20261216, TD-260) unchanged in behaviour.
 * Texts from machines are shown as plain text; nothing here writes HTML.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { getApiBase } from "../api/base";
import { colors, spacing, typography, alpha, pnlColor } from "../tokens";
import { FleetSoundsButton } from "./FleetSounds";   // ── FLEET_SOUNDS_20261217 ── (TD-265) the header's ♪ Sounds

/* ── formatting: the website's own (monitor_server/pages.py inr / num / hm / hms / dt / entry_when / ago) ── */
export function inr(v, sign = true) {   // sign=false: pages.inr(v, False), "−" only (── FLEET_APP_DAY_20261216 ── chart labels)
  const n = Number(v);
  if (v === null || v === undefined || v === "" || !Number.isFinite(n)) return "—";
  // ── FLEET_ROUND_20261216 ── Python's round(), as the website (pages.inr) prints it: a .50 goes to the
  // even rupee (6,090.50 → 6,090; −4,791.50 → −4,792). Math.round sent every .50 up, ₹1 off the website (DEF-191).
  const f = Math.floor(n), d = n - f;
  const x = d > 0.5 ? f + 1 : d < 0.5 ? f : (f % 2 === 0 ? f : f + 1);
  let s = String(Math.abs(x));
  if (s.length > 3) {
    let h = s.slice(0, -3);
    const t = s.slice(-3);
    const g = [];
    while (h.length > 2) { g.unshift(h.slice(-2)); h = h.slice(0, -2); }
    if (h) g.unshift(h);
    s = `${g.join(",")},${t}`;
  }
  return `${x > 0 && sign ? "+" : x < 0 ? "−" : ""}₹${s}`;
}

/* pages.num: "1,234.50". The portal sends prices already rounded to paise (app_fleet._price), so toFixed(2) gives
   the website's digits; only the grouping is added here. */
export function num(v) {
  const n = Number(v);
  if (v === null || v === undefined || v === "" || typeof v === "boolean" || !Number.isFinite(n)) return "—";
  const s = n.toFixed(2);
  const neg = s.startsWith("-");
  const [i, frac] = (neg ? s.slice(1) : s).split(".");
  return `${neg ? "-" : ""}${i.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}.${frac}`;
}

export function istParts(ts) {
  const n = Number(ts);
  if (!ts || !Number.isFinite(n)) return null;
  const d = new Date((n + 19800) * 1000);
  const p = (k) => String(k).padStart(2, "0");
  return { h: p(d.getUTCHours()), m: p(d.getUTCMinutes()), s: p(d.getUTCSeconds()),
    day: `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())}`, dd: p(d.getUTCDate()),
    mon: ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][d.getUTCMonth()] };
}

export function hm(ts) {
  const p = istParts(ts);
  return p ? `${p.h}:${p.m}` : "—";
}

export function hms(ts) {
  const p = istParts(ts);
  return p ? `${p.h}:${p.m}:${p.s}` : "—";
}

export function dt(ts) {               // pages.dt: "16 Dec 09:35:09" (IST)
  const p = istParts(ts);
  return p ? `${p.dd} ${p.mon} ${p.h}:${p.m}:${p.s}` : "—";
}

export function entryWhen(ts, day) {   // pages.entry_when: the time, or the date too for a leg from an earlier day
  const p = istParts(ts);
  if (!p) return "—";
  return p.day === String(day) ? `${p.h}:${p.m}:${p.s}` : `${p.dd} ${p.mon} ${p.h}:${p.m}:${p.s}`;
}

export function ago(ts, now) {
  const s = Math.floor(Number(now) - Number(ts));
  if (!ts || !Number.isFinite(s)) return "never";
  if (s < 90) return `${Math.max(s, 0)} s ago`;
  if (s < 5400) return `${Math.floor(s / 60)} min ago`;
  if (s < 172800) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} days ago`;
}

/* ── UI_FLEET_20261225 ── (TD-358, finding 11) a machine that went quiet keeps its figures, in grey. The time they are from (0 = current):
   the portal says it (`as_of`, pages.old_since); one that was not updated yet does not, then the machine's status and its last report do
   (a report made after the close is the whole day). */
export function oldSince(m) {
  if (!m) return 0;
  if (m.as_of !== undefined) return m.as_of || 0;
  const p = (m.status === "bad" || m.status === "warn") && m.has_numbers ? istParts(m.updated_at) : null;
  return p && `${p.h}:${p.m}` < "15:45" ? m.updated_at : 0;
}
export const quietNote = (ts) => `Not reporting since ${hm(ts)}. These are its last figures.`;   // pages._quiet_note

/* the words beside the fleet's total and the line under it: the portal's own (pages.fleet_scope), or from the machines when it sends none */
export function fleetScope(d) {
  const t = d.totals || {}, ms = d.machines || [], n = t.machines ?? ms.length;
  if (t.scope) return { text: t.scope, includes: t.includes || "", allOld: !!t.all_old };
  const old = ms.filter((m) => oldSince(m));
  if (!old.length) return { text: n === 1 ? "1 machine" : `all ${n} machines`, includes: "", allOld: false };
  return { text: n === 1 ? "1 machine, not reporting" : `${n - old.length} of ${n} machines reporting`,
    includes: `Includes ${old.map((m) => `${m.label} as it was at ${hm(oldSince(m))} (${inr(m.mtm)})`).join(", ")}. Not reporting.`,
    allOld: old.length === ms.filter((m) => m.has_numbers).length };
}

export function portalLink(portal, path) {
  return `${String(portal || "").replace(/\/+$/, "")}${path}`;
}

export function openExternal(url) {
  if (window.__TAURI__?.shell?.open) return window.__TAURI__.shell.open(url);
  window.open(url, "_blank", "noopener");
  return undefined;
}

/* the one call: the app's own backend, never the droplet */
export async function api(path, opts = {}) {
  const r = await fetch(`${getApiBase()}/api/fleet-view/${path}`, {
    ...opts, headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
  });
  let j = {};
  try { j = await r.json(); } catch { j = {}; }
  return { status: r.status, body: j && typeof j === "object" ? j : {} };
}

/* Polls one backend path every `everyMs` (0 = once) while the window is visible. Keeps the last good answer when a
   later one fails (`error` says why); a signed-out or ended answer goes to onSignedOut (the page shows the sign-in). */
export function useFleetData(path, everyMs, onSignedOut) {
  const [st, setSt] = useState({ view: null, error: "", notFound: false, path });
  const seq = useRef(0);
  const load = useCallback(async (stopped) => {
    if (!path) return;
    const my = ++seq.current;
    try {
      const r = await api(path);
      if ((stopped && stopped()) || my !== seq.current) return;
      const b = r.body;
      if (r.status === 403) { onSignedOut("This page is for admin licences only."); return; }
      if (b.signed_in === false) { onSignedOut(b.ended ? b.error : ""); return; }
      if (b.ok) setSt({ view: b, error: "", notFound: false, path });
      else setSt((s) => ({ view: s.path === path ? s.view : null, error: b.error || "Something went wrong.",
        notFound: !!b.not_found, path }));
    } catch {
      if ((stopped && stopped()) || my !== seq.current) return;
      setSt((s) => ({ ...s, error: "The app's backend did not answer.", path }));
    }
  }, [path, onSignedOut]);
  useEffect(() => {
    let stop = false;
    let t = null;
    const tick = async () => {
      if (document.visibilityState !== "hidden") await load(() => stop);
      if (!stop && everyMs) t = setTimeout(tick, everyMs);
    };
    tick();
    return () => { stop = true; clearTimeout(t); };
  }, [load, everyMs]);
  const fresh = st.path === path;
  return { view: fresh ? st.view : null, error: fresh ? st.error : "", notFound: fresh && st.notFound,
    reload: () => load() };
}

/* ── look ── */
export const STATUS_COLOR = { ok: colors.success, warn: colors.warning, bad: colors.danger, idle: colors.text.muted, paused: colors.text.muted };
export const box = { background: colors.bg.secondary, border: `1px solid ${colors.border.light}`, borderRadius: 12, padding: spacing.lg };
export const small = { ...typography.bodySmall, color: colors.text.muted };
export const mono = typography.mono;
export const linkBtn = {
  background: "transparent", border: `1px solid ${colors.border.medium}`, color: colors.text.secondary, borderRadius: 6,
  padding: "4px 10px", fontSize: 12, fontWeight: 600, cursor: "pointer", whiteSpace: "nowrap",
};
export const tag = (c) => ({
  display: "inline-block", fontSize: 11, fontWeight: 700, padding: "1px 7px", borderRadius: 999, marginLeft: 6,
  color: c, background: alpha(c, 14), border: `1px solid ${alpha(c, 35)}`, whiteSpace: "nowrap",
});
export const h4 = { ...typography.label, color: colors.text.muted, margin: 0, marginBottom: spacing.md, display: "flex",
  alignItems: "center", justifyContent: "space-between", gap: spacing.sm };
export const field = {
  padding: "7px 10px", borderRadius: 8, border: `1px solid ${colors.border.medium}`, background: colors.bg.input,
  color: colors.text.primary, fontSize: 13, boxSizing: "border-box", maxWidth: "100%",
};
export const fieldLabel = { ...typography.bodySmall, color: colors.text.secondary, display: "flex", flexDirection: "column", gap: 4 };
export const primaryBtn = { ...linkBtn, background: colors.primary, color: colors.onPrimary, border: "none", padding: "8px 14px", fontSize: 13 };
export const warnBox = { padding: "8px 12px", borderRadius: 8, fontSize: 13, background: colors.warningBg, color: colors.warning };

const KIND_COLOR = { CRITICAL: colors.danger, ORDER_REJECTED: colors.danger, SYSTEM_ALERT: colors.warning,
  TRADE_ENTRY: colors.success, GROUP_ENTRY: colors.success, TRADE_EXIT: colors.primary, GROUP_EXIT: colors.primary };

export function KindChip({ kind }) {
  const c = KIND_COLOR[kind] || colors.text.muted;
  return <span style={{ ...tag(c), marginLeft: 0 }}>{String(kind || "").replace(/_/g, " ")}</span>;
}

export function Spark({ points, width = 160, height = 40, fill = true, old }) {   // ── UI_FLEET_20261225 ── old: grey
  const vals = (points || []).map((p) => Number(Array.isArray(p) ? p[1] : p)).filter(Number.isFinite).slice(-400);
  if (vals.length < 2) return null;
  const lo = Math.min(0, ...vals), hi = Math.max(0, ...vals), rng = hi - lo || 1;
  const xy = vals.map((v, i) => [(i / (vals.length - 1)) * width, height - ((v - lo) / rng) * (height - 4) - 2]);
  const d = `M${xy.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" L")}`;
  const z = height - ((0 - lo) / rng) * (height - 4) - 2;
  const c = old ? colors.text.muted : vals[vals.length - 1] < 0 ? colors.loss : colors.profit;
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" aria-hidden="true"
      style={{ display: "block", flexShrink: 0 }}>
      {fill && <path d={`${d} L${width},${height} L0,${height} Z`} fill={c} fillOpacity="0.12" />}
      <line x1="0" x2={width} y1={z.toFixed(1)} y2={z.toFixed(1)} stroke={c} strokeOpacity="0.25" strokeDasharray="2 3" />
      <path d={d} fill="none" stroke={c} strokeWidth="2" strokeLinejoin="round" />
    </svg>
  );
}

export function Kpi({ label, value, sub, valueColor, children, wide, onClick }) {
  const Tag = onClick ? "button" : "div";
  return (
    <Tag type={onClick ? "button" : undefined} onClick={onClick}
      style={{ ...box, padding: spacing.md, gridColumn: wide ? "span 2" : undefined, display: "flex", textAlign: "left",
        alignItems: "center", justifyContent: "space-between", gap: spacing.md, minWidth: 0, fontFamily: "inherit",
        cursor: onClick ? "pointer" : undefined, width: "100%" }}>
      <div style={{ minWidth: 0 }}>
        <div style={{ ...typography.label, color: colors.text.muted }}>{label}</div>
        <div style={{ ...mono, fontSize: wide ? 26 : 20, fontWeight: 700, color: valueColor || colors.text.primary, marginTop: 4,
          whiteSpace: "nowrap" }}>{value}</div>
        {sub && <div style={{ ...small, marginTop: 2, overflow: "hidden", textOverflow: "ellipsis" }}>{sub}</div>}
      </div>
      {children && <div style={{ flex: "0 1 auto", minWidth: 0, overflow: "hidden" }}>{children}</div>}
    </Tag>
  );
}

export function KiteTag({ kite }) {
  if (!kite || kite.state === "ok") return null;
  return kite.state === "off"
    ? <span style={tag(colors.warning)} title={`checked ${hms(kite.checked_at)} IST`}>Kite: trading off</span>
    : <span style={tag(colors.danger)} title={`checked ${hms(kite.checked_at)} IST`}>Kite: NOT logged in</span>;
}

/* cols: [{ label, right, render(row) }]. A table on a wide window; one card per row on a phone. */
export function Table({ cols, rows, rowKey, empty, isMobile, testId }) {
  if (!rows || rows.length === 0) return <div style={{ ...small, padding: `${spacing.sm}px 0` }}>{empty}</div>;
  if (isMobile) {
    return (
      <div data-testid={testId}>
        {rows.map((r, i) => (
          <div key={rowKey(r, i)} style={{ padding: "10px 0", borderTop: i ? `1px solid ${colors.border.dark}` : "none",
            display: "grid", gridTemplateColumns: "minmax(84px, 34%) 1fr", gap: "3px 10px", fontSize: 13 }}>
            {cols.map((c) => (
              <div key={c.label} style={{ display: "contents" }}>
                <span style={{ color: colors.text.muted, fontSize: 12 }}>{c.label}</span>
                <span style={{ color: colors.text.primary, minWidth: 0, overflowWrap: "anywhere" }}>{c.render(r)}</span>
              </div>
            ))}
          </div>
        ))}
      </div>
    );
  }
  const th = { ...typography.label, color: colors.text.muted, padding: "8px 10px", borderBottom: `1px solid ${colors.border.medium}`,
    textAlign: "left", whiteSpace: "nowrap", position: "sticky", top: 0, background: colors.bg.secondary };
  const td = { padding: "7px 10px", borderBottom: `1px solid ${colors.border.dark}`, fontSize: 13, color: colors.text.secondary,
    verticalAlign: "top" };
  return (
    <div style={{ overflowX: "auto" }} data-testid={testId}>
      <table style={{ width: "100%", borderCollapse: "collapse" }}>
        <thead><tr>{cols.map((c) => <th key={c.label} style={{ ...th, textAlign: c.right ? "right" : "left" }}>{c.label}</th>)}</tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={rowKey(r, i)}>
              {cols.map((c) => <td key={c.label} style={{ ...td, textAlign: c.right ? "right" : "left",
                ...(c.right ? mono : {}), whiteSpace: c.wrap ? "normal" : "nowrap" }}>{c.render(r)}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Money({ v, old }) {   // ── UI_FLEET_20261225 ── old: the same figure, grey
  return <b style={{ ...mono, color: old ? colors.text.muted : pnlColor(v) }}>{inr(v)}</b>;
}

/* ── UI_FLEET_20261225 ── (TD-358, finding 25) pages.stops_hit: "If every stop is hit −₹87,709". The portal sends what the stops can
   cost from here as a plus figure; it is money you would lose, so it is written as a loss. Nothing when no stop is known. */
export function StopsHit({ v, old, lead = "If " }) {
  if (v === null || v === undefined) return null;
  return <>{lead}every stop is hit <span style={{ whiteSpace: "nowrap", color: old ? colors.text.muted : pnlColor(-v) }}>{inr(-v)}</span></>;
}

/* ── UI_FLEET_20261225 ── (TD-358, finding 11) the amber line that names a machine whose figures are old */
export function OldLine({ text, testId = "fleet-old" }) {
  return text ? <div data-testid={testId} style={{ ...typography.bodyMedium, color: colors.warning, overflowWrap: "anywhere" }}>{text}</div> : null;
}

/* ── the frame every view sits in: title, who / when, the tabs, Open in browser, Sign out ── */
const TABS = [["", "Dashboard"], ["alerts", "Alerts"], ["trades", "Trades"], ["timeline", "Timeline"],
  ["day", "Day summary"], ["support", "Support"],   // ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3) the website's order
  ["screener", "Screener"],   // ── STOCK_SCREENER_20261231 ── (TD-434)
  ["health", "Health"]];   // ── FLEET_APP_DAY_20261216 ── (TD-263 part 2) Day summary, Health

export function Frame({ ctx, tab, username, fetchedAt, every, webPath, portal, isMobile, children, testId }) {
  return (
    <div style={{ maxWidth: 1400, margin: "0 auto", padding: isMobile ? `${spacing.md}px ${spacing.md}px 140px` : `${spacing.lg}px ${spacing.xxl}px 60px` }}
      data-testid={testId}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: spacing.md, flexWrap: "wrap",
        marginBottom: spacing.sm, paddingRight: isMobile ? 40 : 0 /* ── CAR_SCREEN_20261223 ── (DEF-240) the bell sat on Sign out */ }}>
        <div>
          <div style={{ ...typography.headingLarge, color: colors.text.primary }}>🛰️ Fleet</div>
          <div style={small}>
            {[username, fetchedAt ? `updated ${hms(fetchedAt)} IST` : null, "LIVE only", every].filter(Boolean).join(" · ")}
          </div>
        </div>
        <div style={{ display: "flex", gap: spacing.sm }}>
          <FleetSoundsButton />   {/* ── FLEET_SOUNDS_20261217 ── */}
          {portal && <button type="button" style={linkBtn} onClick={() => openExternal(portalLink(portal, webPath || "/"))}>Open in browser ↗</button>}
          <button type="button" style={linkBtn} disabled={ctx.signingOut} onClick={ctx.onSignOut}>Sign out</button>
        </div>
      </div>
      <div role="tablist" style={{ display: "flex", gap: 4, borderBottom: `1px solid ${colors.border.light}`, marginBottom: spacing.md,
        overflowX: "auto" }} data-testid="fleet-tabs">
        {TABS.map(([v, label]) => {
          const on = tab === v;
          return (
            <button key={v || "dash"} type="button" role="tab" aria-selected={on} onClick={() => ctx.go(v)}
              style={{ background: "transparent", border: "none", borderBottom: `2px solid ${on ? colors.primary : "transparent"}`,
                color: on ? colors.text.primary : colors.text.secondary, fontWeight: on ? 700 : 500, fontSize: 14,
                padding: "8px 12px", cursor: "pointer", whiteSpace: "nowrap" }}>
              {label}
              {v === "alerts" && ctx.badge > 0 && <span style={tag(colors.danger)}>{ctx.badge}</span>}
            </button>
          );
        })}
      </div>
      {children}
    </div>
  );
}

/* "Loading…", "not found" or "cannot be reached" in the frame, when a view has no answer to show yet */
export function Waiting({ error, notFound, onBack }) {
  return (
    <div style={{ ...box, ...small, maxWidth: 560 }} data-testid={error ? "fleet-stale" : "fleet-loading"}>
      {error || "Loading…"}
      {notFound && onBack && <div style={{ marginTop: spacing.sm }}>
        <button type="button" style={linkBtn} onClick={onBack}>← Fleet</button></div>}
    </div>
  );
}
