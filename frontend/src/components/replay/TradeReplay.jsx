// frontend/src/components/replay/TradeReplay.jsx — ── TRADE_REPLAY_20260928 ──
//
// Full-screen "Trade replay" for one backtest trade group. Data comes from
// GET /api/backtest/runs/{run}/replay/{trade}: 1m underlying + contract bars,
// the strategy's OWN indicators (built server-side by the runner's code), the
// legs, and SL/TP already placed on the pane they belong to (spot vs premium).
//
// Panes share one compressed session axis (09:15–15:30 per day, overnight
// gaps removed) and one crosshair:
//   Underlying  candles at the strategy's timeframe + its overlays
//   Premium     a leg's candles (Heikin Ashi for HA_V1) with its levels, or
//               the basket MTM for multi-leg groups
//   Oscillator  RSI where the strategy uses one
// Keys: ← / → previous / next trade, Esc closes. Theme tokens only; SVG
// colours via inline style so var() resolves on macOS WebKit too.
// ── TRADE_REPLAY_FIX1_20260928 ── entry/exit price tags on both panes, an
// exit-price level, level lines never narrower than a stub, right-axis
// labels de-overlapped, and the pane choices (timeframes, HA, which leg or
// basket) remembered per strategy across Next/Prev and re-opening.
// ── TRADE_REPLAY_ZOOM_20260929 ── horizontal zoom + pan shared by every pane:
// pinch or ⌘/Ctrl-scroll zooms at the cursor, drag / sideways swipe /
// Shift-scroll pans, a scrollbar under the axis, − + Trade Fit buttons,
// + - 0 keys, double-click toggles Trade ↔ Fit. Opens focused on the trade;
// the price axis re-fits to what is visible; time ticks adapt to the zoom.
// The zoom (Fit / Trade / N minutes wide) is remembered per strategy.
// ── TRADE_REPLAY_LIVE_20261017 ── also opened from the Trades and Analytics
// pages (admin only): `fetchUrl(key)` supplies the live payload URL, and
// `navKeys` (the page's own rows, oldest first) drives Prev/Next so they walk
// exactly the rows the page is showing. Backtest callers pass neither.
// ── TRADE_REPLAY_STREAM_20261017 ── LIVE: a page-opened replay asks with
// live=1; while the server says live.active (open trade, in session) it
// re-asks every live.poll_ms (2 s; paused while the window is hidden) and
// swaps the frame in WITHOUT touching zoom, timeframe or pane choices. The
// server sends the forming bar (from the app's own price feed), provisional
// indicator segments (drawn dotted: they move until the bar closes — the
// engines decide on the close), live price lines and live.legs (LTP, P/L,
// distance to SL/TP), shown in the live strip. If the live edge was on
// screen it stays on screen. `toNavKey` maps payload ids to navKeys
// (the Dashboard's composite keys).
// ── TRADE_REPLAY_WATCH_20261021 ── a WATCH payload (data.watch: the strategy's
// chart with no open position) draws the spot pane only — no lower pane, no
// legs table — titled "Strategy watch". `embedded` renders the same view as an
// inline card (the Dashboard's live chart): no overlay, no keyboard shortcuts
// (the page keeps its keys), close button only if onClose is given.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getApiBase } from "../../api/base";
import { alpha, colors, spacing, typography } from "../../tokens";
// ── LIVE_CHART_SYSTEM_20261117 ── presentation on the Dashboard system (components/fleet/dash.js):
// 4-pt spacing, type 11/13/15/20, ink/muted/line/up/down; inside the PLOT a calmer data palette
// (indicators), amber kept as the "near / stale" state colour. Behaviour unchanged.
import { SPACE, COLOR, TYPE, NUM, CAPS } from "../fleet/dash";

const OPEN = 555, CLOSE = 930, SEG = CLOSE - OPEN;
const MONO = "'JetBrains Mono', 'Fira Code', monospace";
const PAD = { l: 64, r: 108, t: 8, b: 6 };   // ── LIVE_CHART_SYSTEM_20261117 ── r: room for "live 23322.94" at 11 px
const SERIES = { a: "#d9a441", b: "#5fa8d3", c: "#a393eb", d: "#d58fb1", e: "#6cc1a0", f: "#e09a5a" };   // ── LIVE_CHART_SYSTEM_20261117 ── data palette: same hues, desaturated so candles lead
const TF_CHOICES = [1, 3, 5, 15];
const MIN_SPAN = 20;                       // narrowest window, minutes
const TICK_STEPS = [5, 10, 15, 30, 60, 120, 180];
const TIER_TEXT = {
  exact: "Exact — the strategy's own code on the run's inputs",
  converged: "Converged — own code, deep warm-up of a continuous indicator",
  copied: "Copied — runner-inline arithmetic reproduced verbatim",
  levels: "Levels — this strategy has no chart indicator; stored levels shown",
  none: "Generic replay only",
};

const PREF_KEY = (sid) => `scalp.replay.prefs.${sid || "any"}`;
function readPrefs(sid) {
  try { return JSON.parse(localStorage.getItem(PREF_KEY(sid))) || {}; } catch { return {}; }
}
function writePrefs(sid, patch) {
  try { localStorage.setItem(PREF_KEY(sid), JSON.stringify({ ...readPrefs(sid), ...patch })); } catch { /* storage unavailable */ }
}
// the remembered lower-pane choice is a ROLE, not a leg id: basket / the
// trade's main leg / the leg with the same tag (L1…) or side / the signal contract
function viewRole(d, key) {
  if (!d || !key) return null;
  if (key === "basket") return { kind: "basket" };
  if (key === d.default_view) return { kind: "default" };
  if (key.startsWith("sig:") || key.startsWith("sym:")) return { kind: "signal" };
  const leg = (d.group?.legs || []).find((l) => `leg:${l.id}` === key);
  if (!leg) return null;
  if (leg.id === d.group?.primary_id) return { kind: "primary" };
  return { kind: "leg", tag: leg.condition || null, short: !!leg.short, type: leg.instrument_type };
}
function resolveView(d, role) {
  const views = d.views || [];
  const has = (k) => views.some((v) => v.key === k);
  const legs = d.group?.legs || [];
  if (!role || role.kind === "default") return d.default_view;
  if (role.kind === "basket") return has("basket") ? "basket" : d.default_view;
  if (role.kind === "signal") return (views.find((v) => v.key.startsWith("sig:") || v.key.startsWith("sym:")) || {}).key || d.default_view;
  if (role.kind === "primary") return has(`leg:${d.group?.primary_id}`) ? `leg:${d.group.primary_id}` : d.default_view;
  const others = legs.filter((l) => l.id !== d.group?.primary_id);
  const hit = others.find((l) => role.tag && l.condition === role.tag)
    || others.find((l) => !!l.short === role.short) || others[0];
  return hit ? `leg:${hit.id}` : d.default_view;
}

function uIn(dayStarts, ts) {     // session-minute coordinate across the drawn days
  if (ts == null) return null;
  const k = dayStarts.findIndex((d) => ts >= d && ts < d + 86400 + 60);
  if (k < 0) return null;
  const m = (ts - dayStarts[k]) / 60;
  if (m < OPEN - 1 || m > CLOSE + 1) return null;
  return k * SEG + Math.min(SEG, Math.max(0, m - OPEN));
}
function clampWin(a, b, U) {
  const span = Math.min(U, Math.max(Math.min(MIN_SPAN, U), b - a));
  const s = Math.max(0, Math.min(U - span, a));
  return [s, s + span];
}
function tradeWin(d) {             // the trade with context: ≥ 2 h, 25% padding each side
  const ds = d?.window?.day_starts || [];
  const U = SEG * Math.max(1, ds.length);
  const ue0 = uIn(ds, d?.group?.entry_ts) ?? 0;
  const uf = uIn(ds, d?.window?.frame_from_ts);   // ── EMC_V1_FIX1_20261011 ── e.g. the arming signal before the entry
  const ue = uf != null && uf < ue0 ? uf : ue0;
  const ux = uIn(ds, d?.group?.exit_ts ?? d?.live?.now_ts ?? d?.group?.entry_ts) ?? ue0;   // ── TRADE_REPLAY_STREAM_20261017 ── open: through now
  const pad = Math.max(45, (ux - ue) * 0.25);
  let a = ue - pad, b = ux + pad;
  if (b - a < 120) { const c = (a + b) / 2; a = c - 60; b = c + 60; }
  return clampWin(a, b, U);
}
export function initialWin(d, z) {
  const ds = d?.window?.day_starts || [];
  const U = SEG * Math.max(1, ds.length);
  if (!z || z.mode === "trade") return tradeWin(d);
  if (z.mode === "fit") return [0, U];
  const span = Math.min(U, Math.max(MIN_SPAN, Number(z.minutes) || 120));
  const ue = uIn(ds, d?.group?.entry_ts) ?? 0;
  const ux = uIn(ds, d?.group?.exit_ts ?? d?.live?.now_ts ?? d?.group?.entry_ts) ?? ue;   // ── TRADE_REPLAY_STREAM_20261017 ──
  if (ux - ue + 20 > span) return clampWin(ue - span * 0.15, ue + span * 0.85, U);   // long hold: open at the entry
  const c = (ue + ux) / 2;
  return clampWin(c - span / 2, c + span / 2, U);
}

function col(k) {
  if (!k) return colors.text.secondary;
  if (SERIES[k]) return SERIES[k];
  return { profit: colors.profit, loss: colors.loss, warning: colors.warning, primary: COLOR.ink,   // ── LIVE_CHART_SYSTEM_20261117 ── live price = ink
           muted: colors.text.muted }[k] || k;
}
const inr = (v) => (v == null ? "—" : `${v < 0 ? "−" : v > 0 ? "+" : ""}₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}`);
const px2 = (v) => (v == null ? "—" : Number(v).toFixed(2));
const modOf = (ts) => Math.floor(((ts + 19800) % 86400) / 60);
const hhmm = (ts) => { const m = modOf(ts); return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`; };
function dayLabel(iso) {
  const d = new Date(`${iso}T00:00:00+05:30`);
  return d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
}
function longDay(iso) {
  const d = new Date(`${iso}T00:00:00+05:30`);
  return d.toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" });
}

// session-anchored aggregation (09:15 grid) — same buckets the runners use
export function aggBars(bars, tf, dayStarts) {
  if (!bars || tf <= 1) return bars || [];
  const out = [];
  let cur = null;
  for (const b of bars) {
    const ds = dayStarts.find((d) => b[0] >= d && b[0] < d + 86400);
    if (ds == null) continue;
    const m = Math.floor((b[0] - ds) / 60);
    const bucket = ds + (OPEN + Math.floor((m - OPEN) / tf) * tf) * 60;
    if (!cur || cur[0] !== bucket) {
      if (cur) out.push(cur);
      cur = [bucket, b[1], b[2], b[3], b[4]];
    } else {
      cur[2] = Math.max(cur[2], b[2]); cur[3] = Math.min(cur[3], b[3]); cur[4] = b[4];
    }
  }
  if (cur) out.push(cur);
  return out;
}

function niceStep(span) {
  const raw = span / 6;
  const p = Math.pow(10, Math.floor(Math.log10(Math.max(raw, 1e-9))));
  return [1, 2, 2.5, 5, 10].map((k) => k * p).find((s) => s >= raw) || 10 * p;
}
function fmtTick(v, step) {
  const d = step >= 1 ? 0 : step >= 0.1 ? 1 : 2;
  return Math.abs(v) >= 10000 ? `${(v / 1000).toFixed(step >= 1000 ? 0 : 2)}k` : v.toFixed(d);
}
function lowerBound(arr, ts) {
  let lo = 0, hi = arr.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (arr[m][0] < ts) lo = m + 1; else hi = m; }
  return lo;
}

/* ───────────────────────── one pane ───────────────────────── */
function Pane({ y0, h, width, xOf, bars: allBars, tf, overlays, levels: allLevels, markers, vlines, line, zero, fixed, label,
                hidden, pxPerMin, crossTs, vis }) {
  const plotW = width - PAD.l - PAD.r;
  // only what is inside the visible window is drawn and scales the price axis
  const v0 = vis ? vis[0] : -Infinity, v1 = vis ? vis[1] : Infinity;
  const bars = useMemo(() => {
    if (!allBars || !vis) return allBars || [];
    const a = Math.max(0, lowerBound(allBars, v0 - tf * 60) - 1), b = lowerBound(allBars, v1 + 60);
    return allBars.slice(a, b + 1);
  }, [allBars, vis, v0, v1, tf]);
  const levels = useMemo(() => (allLevels || []).filter((l) => l.from_ts == null || l.to_ts == null
    || (l.to_ts >= v0 && l.from_ts <= v1)), [allLevels, v0, v1]);
  const { lo, hi } = useMemo(() => {
    if (fixed) return { lo: fixed[0], hi: fixed[1] };
    let lo = Infinity, hi = -Infinity;
    const inV = (ts) => ts >= v0 && ts <= v1;
    const take = (v) => { if (v == null || !isFinite(v)) return; if (v < lo) lo = v; if (v > hi) hi = v; };
    const takeP = (p) => { if (inV(p[0])) take(p[1]); };
    (bars || []).forEach((b) => { if (inV(b[0] + tf * 60 - 1) || inV(b[0])) { take(b[2]); take(b[3]); } });
    (line || []).forEach(takeP);
    (overlays || []).forEach((o) => {
      if (hidden[o.label]) return;
      if (o.type === "line" || o.type === "dots") o.points.forEach(takeP);
      if (o.type === "band") { o.upper.forEach(takeP); o.lower.forEach(takeP); }
      if (o.type === "box" && o.to_ts >= v0 && o.from_ts <= v1) { take(o.top); take(o.bottom); }
    });
    const base = [lo, hi];
    (levels || []).forEach((l) => { if (!hidden[l.label]) take(l.value); });
    (markers || []).forEach((m) => { if (inV(m.ts)) take(m.price); });
    if (zero) take(0);
    if (!isFinite(lo)) return { lo: 0, hi: 1 };
    // levels may widen the range, but never beyond 3× the bar span
    const span0 = (base[1] - base[0]) || Math.abs(base[0]) * 0.01 || 1;
    lo = Math.max(lo, base[0] - span0 * 3); hi = Math.min(hi, base[1] + span0 * 3);
    const pad = (hi - lo) * 0.06 || 1;
    return { lo: lo - pad, hi: hi + pad };
  }, [bars, line, overlays, levels, markers, hidden, zero, fixed, v0, v1, tf]);
  const y = (v) => y0 + PAD.t + (1 - (v - lo) / (hi - lo)) * (h - PAD.t - PAD.b);
  const step = niceStep(hi - lo);
  const ticks = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) ticks.push(v);
  const cw = Math.max(1, Math.min(18, pxPerMin * tf * 0.68));
  const clipId = `clip-${y0}`;
  const pathOf = (pts, tfp, stepLine) => {
    let d = "", pen = false;
    for (const p of pts) {
      if (p[1] == null) { pen = false; continue; }
      const xa = xOf(p[0]), xb = xOf(p[0] + (tfp || 1) * 60);
      if (xa == null) { pen = false; continue; }
      const yy = y(p[1]);
      if (stepLine) { d += `${pen ? "L" : "M"}${xa.toFixed(1)},${yy.toFixed(1)}L${(xb ?? xa).toFixed(1)},${yy.toFixed(1)}`; }
      else { const xc = (xa + (xb ?? xa)) / 2; d += `${pen ? "L" : "M"}${xc.toFixed(1)},${yy.toFixed(1)}`; }
      pen = true;
    }
    return d;
  };
  return (
    <g>
      <defs><clipPath id={clipId}><rect x={PAD.l} y={y0} width={plotW} height={h} /></clipPath></defs>
      <rect x={PAD.l} y={y0} width={plotW} height={h} style={{ fill: "transparent", stroke: COLOR.line, strokeOpacity: 0.6 }} />
      {ticks.map((v) => (
        <g key={v}>
          <line x1={PAD.l} x2={PAD.l + plotW} y1={y(v)} y2={y(v)} style={{ stroke: COLOR.line, strokeWidth: 1, opacity: 0.45 }} strokeDasharray="2 6" />
          <text x={PAD.l - SPACE.sm} y={y(v) + 4} textAnchor="end" style={{ fill: COLOR.muted, fontSize: 11, fontFamily: MONO }}>{fmtTick(v, step)}</text>
        </g>
      ))}
      {zero && lo < 0 && hi > 0 && (
        <line x1={PAD.l} x2={PAD.l + plotW} y1={y(0)} y2={y(0)} style={{ stroke: colors.text.muted, strokeWidth: 1 }} />
      )}
      <text x={PAD.l + SPACE.sm} y={y0 + 16} style={{ fill: COLOR.muted, fontSize: 11, letterSpacing: 0.3 }}>{label}</text>
      <g clipPath={`url(#${clipId})`}>
        {(overlays || []).filter((o) => !hidden[o.label]).map((o, i) => {
          if (o.type === "shade" || o.type === "box") {
            const xa = xOf(o.from_ts), xb = xOf(o.to_ts);
            if (xa == null || xb == null) return null;
            if (o.type === "shade") {
              return <rect key={i} x={xa} y={y0} width={Math.max(1, xb - xa)} height={h} style={{ fill: alpha(col(o.color), 12) }} />;
            }
            return (
              <rect key={i} x={xa} y={y(o.top)} width={Math.max(1, xb - xa)} height={Math.max(1, y(o.bottom) - y(o.top))}
                style={{ fill: o.fill ? alpha(col(o.color), o.strong ? 26 : 13) : "none", stroke: col(o.color),
                         strokeWidth: o.strong ? 2 : 1, strokeDasharray: o.dash ? "4 3" : undefined }} />
            );
          }
          if (o.type === "band") {
            const up = o.upper.map((p) => [xOf(p[0] + (o.tf || 1) * 30), y(p[1])]).filter((p) => p[0] != null);
            const lowr = o.lower.map((p) => [xOf(p[0] + (o.tf || 1) * 30), y(p[1])]).filter((p) => p[0] != null).reverse();
            if (up.length < 2) return null;
            const d = `M${up.map((p) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join("L")}L${lowr.map((p) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join("L")}Z`;
            return <path key={i} d={d} style={{ fill: alpha(col(o.color), 10), stroke: "none" }} />;
          }
          if (o.type === "regime") {
            return (
              <g key={i}>
                {o.points.map((p, k) => {
                  if (!p[2]) return null;
                  const xa = xOf(p[0]), xb = xOf(p[0] + (o.tf || 1) * 60);
                  if (xa == null || xb == null) return null;
                  return <rect key={k} x={xa} y={y0 + h - 5} width={Math.max(1, xb - xa)} height={4}
                    style={{ fill: p[2] > 0 ? colors.profit : colors.loss, opacity: 0.55 }} />;
                })}
              </g>
            );
          }
          return null;
        })}
        {(bars || []).map((b) => {
          const xa = xOf(b[0]), xb = xOf(b[0] + tf * 60);
          if (xa == null) return null;
          const xc = (xa + (xb ?? xa + pxPerMin * tf)) / 2;
          const up = b[4] >= b[1];
          const c = up ? colors.profit : colors.loss;
          const top = y(Math.max(b[1], b[4])), bot = y(Math.min(b[1], b[4]));
          return (
            <g key={b[0]}>
              <line x1={xc} x2={xc} y1={y(b[2])} y2={y(b[3])} style={{ stroke: c, strokeWidth: 1 }} />
              <rect x={xc - cw / 2} y={top} width={cw} height={Math.max(1, bot - top)} style={{ fill: c, opacity: up ? 0.85 : 0.9 }} />
            </g>
          );
        })}
        {line && line.length > 1 && (
          <path d={pathOf(line, 1, false)} style={{ fill: "none", stroke: COLOR.ink, strokeWidth: 1.8 }} />
        )}
        {(overlays || []).filter((o) => !hidden[o.label] && (o.type === "line" || o.type === "dots")).map((o, i) => (
          o.type === "line"
            ? <path key={`l${i}`} d={pathOf(o.points, o.tf, o.step)}
                style={{ fill: "none", stroke: col(o.color), strokeWidth: o.width || 1.5,
                         strokeDasharray: o.provisional ? "2 3" : o.dash ? "5 4" : undefined,   // ── TRADE_REPLAY_STREAM_20261017 ── forming-bar value
                         opacity: o.provisional ? 0.85 : 1 }} />
            : <g key={`d${i}`}>{o.points.map((p, k) => {
                const xa = xOf(p[0] + (o.tf || 1) * 30);
                if (xa == null) return null;
                return <circle key={k} cx={xa} cy={y(p[1])} r={3.2} style={{ fill: col(o.color) }}><title>{p[2] || o.label}</title></circle>;
              })}</g>
        ))}
        {(levels || []).filter((l) => !hidden[l.label]).map((l, i) => {
          const xa = l.from_ts != null ? xOf(l.from_ts) : PAD.l;
          const xb = l.to_ts != null ? xOf(l.to_ts) : PAD.l + plotW;
          if (xa == null || xb == null || l.value < lo || l.value > hi) return null;
          // a very short trade still gets a visible stub (never past the plot edge)
          // ── LIVE_CHART_SYSTEM_20261117 ── the live price is a quiet guide (thin, dashed), not a rule across the pane
          const isLive = l.kind === "live";
          return <line key={`v${i}`} x1={xa} x2={Math.min(PAD.l + plotW, Math.max(xb, xa + 56))} y1={y(l.value)} y2={y(l.value)}
            style={{ stroke: col(l.color), strokeWidth: isLive ? 1 : 1.3, opacity: isLive ? 0.7 : 1,
                     strokeDasharray: isLive ? "3 3" : l.dash === false ? undefined : "6 4" }} />;
        })}
        {(vlines || []).map((v, i) => {
          const xa = xOf(v.ts);
          if (xa == null) return null;
          return <line key={`x${i}`} x1={xa} x2={xa} y1={y0} y2={y0 + h}
            style={{ stroke: COLOR.muted, strokeWidth: 1, strokeDasharray: "2 4", opacity: 0.8 }} />;
        })}
        {(markers || []).map((m, i) => {   // price tags: entry to the left, exit to the right (flipped at the edges)
          const xa = xOf(m.ts);
          if (xa == null || m.price == null || !m.tag) return null;
          const text = m.kind === "exit"
            ? `exit ${px2(m.price)}${m.reason ? ` ${m.reason}` : ""} ${hhmm(m.ts)}`
            : `${m.onSpot ? "entry" : m.short ? "sell" : "buy"} ${px2(m.price)} ${hhmm(m.ts)}`;
          const w = text.length * 6.7 + 12;
          let x0 = m.kind === "exit" ? xa + 9 : xa - 9 - w;
          if (x0 < PAD.l + 2) x0 = xa + 9;
          if (x0 + w > PAD.l + plotW - 2) x0 = xa - 9 - w;
          const yy = Math.min(Math.max(y(m.price) + (m.kind === "exit" ? 12 : -12), y0 + 18), y0 + h - 10);
          // ── LIVE_CHART_SYSTEM_20261117 ── a tag is ink on the page background; only an exit's result is coloured
          const tone = m.kind === "exit" ? (m.win == null ? COLOR.ink : m.win ? colors.profit : colors.loss) : COLOR.ink;
          return (
            <g key={`tag${i}`} pointerEvents="none">
              <rect x={x0} y={yy - 9} width={w} height={18} rx={4}
                style={{ fill: "var(--c-bg-primary)", stroke: COLOR.line, strokeWidth: 1, opacity: 0.96 }} />
              <text x={x0 + 6} y={yy + 4} style={{ fill: tone, fontSize: 11, fontFamily: MONO }}>{text}</text>
            </g>
          );
        })}
        {(markers || []).map((m, i) => {
          const xa = xOf(m.ts);
          if (xa == null || m.price == null) return null;
          const yy = y(m.price);
          if (m.kind === "exit") {
            return (
              <g key={`m${i}`} style={{ stroke: colors.text.primary, strokeWidth: 2.4 }}>
                <line x1={xa - 5} x2={xa + 5} y1={yy - 5} y2={yy + 5} /><line x1={xa - 5} x2={xa + 5} y1={yy + 5} y2={yy - 5} />
                <title>{`exit ${hhmm(m.ts)} @ ${px2(m.price)}${m.reason ? ` · ${m.reason}` : ""}`}</title>
              </g>
            );
          }
          const upArrow = !m.short;
          const d = upArrow ? `M${xa},${yy - 1}L${xa - 6},${yy + 10}L${xa + 6},${yy + 10}Z` : `M${xa},${yy + 1}L${xa - 6},${yy - 10}L${xa + 6},${yy - 10}Z`;
          return <path key={`m${i}`} d={d} style={{ fill: COLOR.ink, stroke: "var(--c-bg-primary)", strokeWidth: 1 }}>
            <title>{`${m.short ? "sell" : "buy"} ${hhmm(m.ts)} @ ${px2(m.price)}`}</title></path>;
        })}
      </g>
      {(() => {   // right-axis labels, nudged apart so equal/near levels (SL = exit) stay readable
        const tags = (levels || []).filter((l) => !hidden[l.label] && l.value >= lo && l.value <= hi)
          .map((l) => ({ l, yy: y(l.value) + 3.5 })).sort((a, b) => a.yy - b.yy);
        for (let k = 1; k < tags.length; k++) if (tags[k].yy - tags[k - 1].yy < 14) tags[k].yy = tags[k - 1].yy + 14;
        return tags.map(({ l, yy }, i) => (
          <text key={`t${i}`} x={PAD.l + plotW + SPACE.sm} y={yy}
            style={{ fill: col(l.color), fontSize: 11, fontFamily: MONO }}>{String(l.tag || l.label).replace(/^signal /, "sig ").slice(0, 15)}</text>   /* ── TRADE_REPLAY_STREAM_20261017 ── tag: moving live price */
        ));
      })()}
      {crossTs != null && xOf(crossTs) != null && (
        <line x1={xOf(crossTs)} x2={xOf(crossTs)} y1={y0} y2={y0 + h} style={{ stroke: COLOR.ink, strokeWidth: 1, opacity: 0.35 }} />
      )}
    </g>
  );
}

function Legend({ items: raw, hidden, toggle }) {
  const seen = new Set();
  const items = raw.filter((o) => (seen.has(o.label) ? false : seen.add(o.label)));   // one chip per label (toggles all)
  if (!items.length) return null;
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: `${SPACE.xs}px ${SPACE.lg}px`, alignItems: "center" }}>
      {items.map((o) => (
        <button key={o.label} type="button" onClick={() => toggle(o.label)} title={hidden[o.label] ? "show" : "hide"}
          style={{ display: "inline-flex", alignItems: "center", gap: SPACE.sm, padding: 0, border: 0, background: "transparent",
                   cursor: "pointer", color: COLOR.muted, ...TYPE.meta, opacity: hidden[o.label] ? 0.4 : 1,
                   textDecoration: hidden[o.label] ? "line-through" : "none" }}>
          <span style={{ width: SPACE.md, height: 0, opacity: o.kind === "live" ? 0.7 : 1,
                         borderTop: `${o.kind === "live" ? 1 : 2}px ${o.dash || o.type === "level" || o.kind === "live" ? "dashed" : "solid"} ${col(o.color)}` }} />{o.label}
        </button>
      ))}
    </div>
  );
}

// ── TRADE_REPLAY_STREAM_20261017 ── live strip: feed freshness, NIFTY, and per
// open leg its LTP, P/L and how close SL / TP are (amber ≥ 50 %, red ≥ 80 %
// of the way from entry to SL; green ≥ 80 % of the way to TP).
const legName = (sym) => { const m = String(sym || "").match(/(\d+(?:\.\d+)?)(CE|PE)$/); return m ? `${m[1]}${m[2]}` : String(sym || ""); };
export function LiveStrip({ live, okAt, nowMs, viewSym, underlying = "NIFTY", extra = null }) {   // ── REPLAY_OWN_INDEX_20261228 ── underlying: whose price it is ── TRADE_REPLAY_METER_20261030 ── extra = meter chip
  const box = { display: "flex", alignItems: "center", gap: `${SPACE.sm}px ${SPACE.xl}px`, flexWrap: "wrap", padding: `${SPACE.md}px ${SPACE.xl}px`,   // ── LIVE_CHART_SYSTEM_20261117 ──
                borderBottom: `1px solid ${COLOR.line}`, ...TYPE.body, ...NUM, color: COLOR.muted };
  if (!live.active) {
    if (live.watch) return <div style={box}><span style={{ color: colors.text.muted }}>Market closed — showing the last session; live updates resume at 09:15 IST</span>{extra}</div>;
    if (!live.open) return extra ? <div style={box}>{extra}</div> : null;
    return <div style={box}><span style={{ color: colors.text.muted }}>Open position · market closed — live updates resume at 09:15 IST</span>{extra}</div>;
  }
  const age = okAt ? Math.max(0, Math.round((nowMs - okAt) / 1000)) : null;
  const stale = !!live.stale || age == null || age > 6;
  const tone = stale ? colors.warning : colors.profit;
  const legs = [...(live.legs || [])].sort((a, b) => (b.symbol === viewSym) - (a.symbol === viewSym));
  const lvl = (l, k) => {
    if (!l[k]) return null;
    const used = l[`${k}_used`] || 0;
    // ── LIVE_CHART_SYSTEM_20261117 ── quiet until it matters: amber ≥ 50 % / red ≥ 80 % to SL, green ≥ 80 % to TP
    const c = k === "sl" ? (used >= 0.8 ? colors.loss : used >= 0.5 ? colors.warning : COLOR.muted)
      : (used >= 0.8 ? colors.profit : COLOR.muted);
    return (
      <span style={{ color: c, fontWeight: used >= 0.5 ? 600 : 400 }}
        title={`${Math.round(used * 100)}% of the way from entry to ${k.toUpperCase()} · ${Number(l[`${k}_pct`]).toFixed(1)}% away`}>
        {k.toUpperCase()} <span style={{ color: used >= 0.5 ? c : COLOR.ink }}>{px2(l[k])}</span>{l[`${k}_dist`] != null ? ` · ${px2(l[`${k}_dist`])} away` : ""}
      </span>
    );
  };
  return (
    <div style={box}>
      <span style={{ display: "inline-flex", alignItems: "center", gap: SPACE.sm, color: stale ? tone : COLOR.ink, fontWeight: 600 }}
        title={stale ? (live.no_feed?.length ? `no live price for ${live.no_feed.join(", ")}` : "the live feed has not updated recently") : "live"}>
        <i style={{ width: 7, height: 7, borderRadius: "50%", background: tone, display: "inline-block",
                    animation: stale ? "none" : "rpLivePulse 1.6s ease-in-out infinite" }} />
        LIVE <span style={{ fontWeight: 400, color: colors.text.muted }}>{age == null ? "" : `${age}s ago`}{live.max_age_s != null && live.max_age_s > 10 ? ` · feed ${Math.round(live.max_age_s)}s old` : ""}</span>
      </span>
      {live.spot_ltp != null && <span data-live-index>{underlying} <span style={{ color: COLOR.ink }}>{Number(live.spot_ltp).toFixed(2)}</span></span>}
      {!legs.length && !extra && <span style={{ color: colors.text.muted, fontFamily: "var(--c-font-ui)" }}>no open position · watching for an entry</span>}
      {legs.map((l) => (
        <span key={l.key} data-live-leg style={{ display: "inline-flex", alignItems: "baseline", gap: SPACE.md }}>
          <span style={{ color: COLOR.ink, fontWeight: 600, fontFamily: "var(--c-font-ui)",
                         boxShadow: l.symbol === viewSym ? `inset 0 -2px 0 ${COLOR.ink}` : "none" }} title={l.symbol}>
            <span style={{ ...TYPE.meta, color: COLOR.muted, fontWeight: 400, marginRight: SPACE.xs }}>{l.short ? "SELL" : "BUY"}</span>{l.label || legName(l.symbol)}</span>
          <span style={{ color: COLOR.ink }}>{l.ltp == null ? "no price" : px2(l.ltp)}</span>
          {l.pnl != null && <span style={{ fontWeight: 600, color: l.pnl > 0 ? colors.profit : l.pnl < 0 ? colors.loss : COLOR.ink }}>{inr(l.pnl)}</span>}
          {lvl(l, "sl")}
          {lvl(l, "tp")}
        </span>
      ))}
      {extra}
      <style>{`@keyframes rpLivePulse { 0%,100% { opacity: 1 } 50% { opacity: .35 } }`}</style>
    </div>
  );
}

// ── TRADE_REPLAY_WAIT_20261029 ── "waiting for": what the strategy needs for
// its next entry, from its own state code (server: replay/waiting.py) —
// headline, a ✓/✗ checklist with the live numbers, the forming bar's
// provisional effect, and today's signal events with what the gates did.
// ── TRADE_REPLAY_HOLD_20261030 ── the same panel for an OPEN position (mode
// "hold"): IN TRADE / EXIT NEAR / EXIT DUE with each exit condition, SL, TP.
// ── TRADE_REPLAY_METER_20261030 ── the sentiment meter (approved "A + C on the
// Dashboard"): a chip in the LIVE row — mini dial, side, number, 5-segment
// battery, level word, short reason — that opens the big dial + the full
// checklist. Numbers come from the server (waiting.meter_for), computed from
// the same checklist; starts collapsed, and collapses again on a strategy change.
const METER_BLUE = COLOR.muted;   // ── LIVE_CHART_SYSTEM_20261117 ── early entry readiness reads quiet
function meterTone(m) {
  if (!m || m.side === "none" || m.side === "timed") return colors.text.secondary;
  if (m.side === "entry") return m.word === "blocked" ? colors.warning : (m.level >= 2 ? COLOR.ink : METER_BLUE);
  if (m.score >= 90) return colors.loss;
  if (m.score >= 45) return colors.warning;
  return colors.profit;
}
const arcPt = (cx, cy, r, deg) => [cx + r * Math.cos((deg * Math.PI) / 180), cy - r * Math.sin((deg * Math.PI) / 180)];
const arcPath = (cx, cy, r, a0, a1) => {           // degrees: 180 = left end, 0 = right end
  const [x0, y0] = arcPt(cx, cy, r, a0), [x1, y1] = arcPt(cx, cy, r, a1);
  return `M ${x0.toFixed(1)} ${y0.toFixed(1)} A ${r} ${r} 0 0 1 ${x1.toFixed(1)} ${y1.toFixed(1)}`;
};
function needleDeg(m) {
  if (!m || m.score == null) return 90;
  if (m.side === "entry") return 180 - 1.8 * m.score;                     // fills left → right toward ENTRY
  const p = m.score / 100, t = (m.tp_pct || 0) / 100;
  return p >= 0.2 ? 90 + 90 * p : 90 - 81 * t;                            // EXIT ← HOLD → TP
}
function Dial({ m, size = 52, labels = false }) {
  const w = size, h = Math.round(size * 0.6), cx = w / 2, cy = h - 3, r = w / 2 - Math.max(3, size * 0.09);
  const sw = Math.max(4, size * 0.1), tone = meterTone(m);
  const nd = needleDeg(m), [nx, ny] = arcPt(cx, cy, r * 0.78, nd);
  const track = colors.border.dark;
  return (
    <svg width={w} height={h + (labels ? 12 : 0)} viewBox={`0 0 ${w} ${h + (labels ? 12 : 0)}`} aria-hidden={labels ? undefined : "true"}
      role={labels ? "img" : undefined} aria-label={labels ? `${m?.side === "entry" ? "entry readiness" : "exit pressure"} ${m?.score ?? "—"}` : undefined}>
      <path d={arcPath(cx, cy, r, 180, 0)} fill="none" stroke={track} strokeWidth={sw} strokeLinecap="round" />
      {m?.side === "entry" && m.score != null && (
        <path d={arcPath(cx, cy, r, 180, Math.max(0.5, 180 - 1.8 * m.score))} fill="none" stroke={tone} strokeWidth={sw} strokeLinecap="round" />
      )}
      {m && (m.side === "exit" || m.side === "hold") && (<>
        <path d={arcPath(cx, cy, r, 180, 135)} fill="none" stroke={colors.loss} strokeWidth={sw} strokeLinecap="round" opacity="0.9" />
        <path d={arcPath(cx, cy, r, 135, 112)} fill="none" stroke={colors.warning} strokeWidth={sw} opacity="0.9" />
        <path d={arcPath(cx, cy, r, 68, 0)} fill="none" stroke={colors.profit} strokeWidth={sw} strokeLinecap="round" opacity="0.9" />
      </>)}
      <line x1={cx} y1={cy} x2={nx.toFixed(1)} y2={ny.toFixed(1)} stroke={colors.text.primary} strokeWidth={Math.max(2, size * 0.04)} strokeLinecap="round" />
      <circle cx={cx} cy={cy} r={Math.max(2.5, size * 0.05)} fill={colors.text.primary} />
      {labels && m?.side === "entry" && (<>
        <text x="2" y={h + 11} fontSize="9" fill={colors.text.muted}>FAR</text>
        <text x={w - 30} y={h + 11} fontSize="9" fill={colors.text.muted}>ENTRY</text>
      </>)}
      {labels && m && m.side !== "entry" && (<>
        <text x="2" y={h + 11} fontSize="9" fill={colors.text.muted}>EXIT</text>
        <text x={w - 14} y={h + 11} fontSize="9" fill={colors.text.muted}>TP</text>
      </>)}
    </svg>
  );
}
export function MeterChip({ m, open, onToggle, compact = false }) {   // ── PHONE_METER_20261117 ── exported; compact = phone
  if (!m) return null;
  const tone = meterTone(m);
  const side = m.side === "entry" ? "ENTRY" : m.side === "exit" ? "EXIT" : m.side === "hold" ? "HOLD" : m.side === "timed" ? "TIMED" : "STATUS";
  const num = m.score == null ? null : (m.side === "hold" && m.tp_pct ? `TP ${m.tp_pct}%` : `${m.score}%`);
  const segs = m.level == null ? 0 : m.level + 1;
  return (
    <button type="button" onClick={onToggle} aria-expanded={open} data-testid="replay-meter"
      aria-label={`${side} ${num || ""} ${m.word}. ${open ? "Hide" : "Show"} conditions`}
      style={{ display: compact ? "flex" : "inline-flex", flexWrap: compact ? "wrap" : undefined, width: compact ? "100%" : undefined,
               textAlign: "left", rowGap: SPACE.xs, alignItems: "center", gap: SPACE.md, padding: `${SPACE.xs}px ${SPACE.md}px ${SPACE.xs}px ${SPACE.sm}px`, borderRadius: 8, cursor: "pointer",   // ── LIVE_CHART_SYSTEM_20261117 ──
               border: `1px solid ${COLOR.line}`, background: "transparent", color: COLOR.ink, font: "inherit" }}>
      {m.score != null && <Dial m={m} size={40} />}
      <span style={{ ...CAPS, fontWeight: 600, color: tone }}>{side}</span>
      {num && <span style={{ ...TYPE.body, ...NUM, fontWeight: 600, color: tone }}>{num}</span>}
      {m.level != null && (
        <span style={{ display: "inline-flex", gap: 2 }} aria-hidden="true">
          {[0, 1, 2, 3, 4].map((i) => (
            <span key={i} style={{ width: 10, height: 6, borderRadius: 1, background: i < segs ? tone : COLOR.line }} />
          ))}
        </span>
      )}
      <span style={{ ...TYPE.body, fontWeight: 600, color: tone }}>{m.word}</span>
      {m.reason && !compact && <span style={{ ...TYPE.meta, color: COLOR.muted, maxWidth: 360, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{m.reason}</span>}
      <svg width="11" height="11" viewBox="0 0 12 12" aria-hidden="true" style={compact ? { marginLeft: "auto" } : undefined}>
        <path d={open ? "M3 7.5 L6 4.5 L9 7.5" : "M3 4.5 L6 7.5 L9 4.5"} fill="none" stroke={colors.text.muted} strokeWidth="1.6" strokeLinecap="round" />
      </svg>
      {m.reason && compact && <span style={{ ...TYPE.meta, color: COLOR.muted, flexBasis: "100%" }}>{m.reason}</span>}   {/* ── PHONE_METER_20261117 ── own line */}
    </button>
  );
}

const WAIT_TONE = { waiting: "secondary", ready: "profit", blocked: "warning", warming: "muted", timed: "secondary", unknown: "muted",
                    holding: "profit", near: "warning", exit: "loss" };   // ── TRADE_REPLAY_HOLD_20261030 ── in-trade states
const WAIT_LABEL = { waiting: "WAITING", ready: "READY", blocked: "BLOCKED", warming: "WARMING UP", timed: "TIMED", unknown: "—",
                     holding: "IN TRADE", near: "EXIT NEAR", exit: "EXIT DUE" };
// ── LEG_BAR_20261120 ── one bar per open leg ("Tug from entry"): entry is the line in the
// middle, the bar grows red toward SL or green toward TP, the figure says how far it has gone.
// SL is always on the left and TP on the right, for buys and sells alike. The SL/TP items it
// replaces stay in the tooltip.
const fmtPx = (v) => (Math.abs(v) >= 1000 ? v.toLocaleString("en-IN", { maximumFractionDigits: 1 }) : v.toFixed(2));
export function legBarState(b) {
  const span = b.tp - b.sl;
  if (!span) return null;
  const raw = (x) => (x - b.sl) / span;
  const clamp = (x) => Math.max(0, Math.min(1, x));
  const e = clamp(raw(b.entry)), r = raw(b.ltp), p = clamp(r);
  const toSL = p < e;
  const room = toSL ? e : 1 - e;
  const frac = room > 0 ? Math.min(1, Math.abs(p - e) / room) : 0;
  return { e, p, toSL, frac, hitSL: r <= 0, hitTP: r >= 1 };
}

/* fold the SL/TP items that carry a bar into one row per leg; other items stay as they are */
export function foldLegBars(items) {
  const out = [], seen = new Map();
  (items || []).forEach((it) => {
    if (!it || !it.bar || !it.bar.leg || !legBarState(it.bar)) { out.push({ it }); return; }
    const k = it.bar.leg;
    if (seen.has(k)) { seen.get(k).tips.push(it); return; }
    const row = { bar: it.bar, tips: [it] };
    seen.set(k, row);
    out.push(row);
  });
  return out;
}

function LegBar({ bar, tips, compact }) {
  const st = legBarState(bar);
  const hue = st.toSL ? colors.loss : colors.profit;
  const fill = alpha(hue, Math.round(45 + 55 * st.frac));
  const left = Math.min(st.p, st.e) * 100, width = Math.max(Math.abs(st.p - st.e) * 100, 0.6);
  const word = st.hitSL ? "SL hit" : st.hitTP ? "TP hit" : `${st.toSL ? "SL" : "TP"} ${Math.round(st.frac * 100)}%`;
  const title = tips.map((t) => `${t.text}${t.value ? ` — ${t.value}` : ""}`).join("\n");
  return (
    <div data-testid="leg-bar" data-leg={bar.leg} data-side={st.toSL ? "sl" : "tp"} data-pct={Math.round(st.frac * 100)} title={title}
      style={{ flexBasis: "100%", display: "grid", alignItems: "center", columnGap: SPACE.md, rowGap: 2,
               gridTemplateColumns: compact ? "1fr auto" : "minmax(96px, max-content) 1fr 64px" }}>
      <span style={{ ...TYPE.body, color: COLOR.ink, fontWeight: 500, whiteSpace: "nowrap" }}>
        {bar.name}<span style={{ ...TYPE.meta, color: COLOR.muted, fontFamily: MONO, marginLeft: SPACE.sm }}>{fmtPx(bar.ltp)}</span>
      </span>
      <div style={{ gridColumn: compact ? "1 / -1" : "auto", gridRow: compact ? 2 : "auto", minWidth: 0 }}>
        <div style={{ position: "relative", height: 10, borderRadius: 5, background: alpha(colors.text.muted, 18) }}>
          <div style={{ position: "absolute", top: 0, bottom: 0, left: `${left}%`, width: `${width}%`, background: fill,
                        borderRadius: 5 }} />
          <div aria-hidden="true" style={{ position: "absolute", top: -3, bottom: -3, left: `${st.e * 100}%`, width: 2,
                        transform: "translateX(-1px)", background: COLOR.ink, opacity: 0.75, borderRadius: 1 }} />
        </div>
        <div style={{ display: "flex", justifyContent: "space-between", marginTop: 2, ...TYPE.meta, fontFamily: MONO, color: COLOR.muted }}>
          <span>SL {fmtPx(bar.sl)}</span>
          <span>{bar.tp_label === "TP" ? `TP ${fmtPx(bar.tp)}` : bar.tp_label === "0" ? "0" : `+1R ${fmtPx(bar.tp)}`}</span>
        </div>
      </div>
      <span data-testid="leg-bar-pct" style={{ ...TYPE.body, fontFamily: MONO, textAlign: "right", whiteSpace: "nowrap",
                    color: st.hitSL || st.toSL ? colors.loss : colors.profit, fontWeight: st.hitSL || st.hitTP ? 600 : 400 }}>{word}</span>
    </div>
  );
}

export function WaitingPanel({ w, compact = false }) {   // ── PHONE_METER_20261117 ── exported; compact = phone (stacked)
  if (!w || !w.headline) return null;
  const toneKey = WAIT_TONE[w.status] || "secondary";
  const tone = toneKey === "secondary" ? colors.text.secondary : toneKey === "muted" ? colors.text.muted : colors[toneKey];
  const m = w.meter;   // ── TRADE_REPLAY_METER_20261030 ── big dial beside the checklist
  return (
    <div data-testid="replay-waiting" style={compact
      ? { padding: `${SPACE.md}px 0 0`, display: "flex", flexDirection: "column", gap: SPACE.lg, alignItems: "stretch" }
      : { padding: `${SPACE.md}px ${SPACE.xl}px ${SPACE.lg}px`, borderBottom: `1px solid ${COLOR.line}`,
          display: "flex", gap: SPACE.xl, alignItems: "center" }}>
    {m && m.score != null && (
      <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 2, flexShrink: 0 }}>
        <Dial m={m} size={compact ? 128 : 150} labels />
        <span style={{ ...TYPE.figure, color: meterTone(m) }}>{m.side === "hold" && m.tp_pct ? `TP ${m.tp_pct}%` : `${m.score}%`}</span>
        <span style={{ ...TYPE.meta, color: COLOR.muted }}>{m.side === "entry" ? "entry readiness"
          : (m.side === "hold" && m.tp_pct ? `TP progress · exit pressure ${m.score}%` : "exit pressure")}</span>   {/* ── TRADE_REPLAY_METER_FIX1_20261030 ── */}
      </div>
    )}
    <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, flex: 1, minWidth: 0 }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: SPACE.md, ...TYPE.body, color: COLOR.ink }}>
        <span style={{ flexShrink: 0, ...CAPS, fontWeight: 600, color: tone }}>{WAIT_LABEL[w.status] || "—"}</span>
        <span>{w.headline}</span>
      </div>
      {(w.items || []).length > 0 && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: compact ? `${SPACE.sm}px 0` : `${SPACE.xs}px ${SPACE.lg}px` }}>
          {foldLegBars(w.items).map(({ it, bar, tips }, i) => {   // ── LEG_BAR_20261120 ──
            if (bar) return <LegBar key={`bar-${bar.leg}`} bar={bar} tips={tips} compact={compact} />;
            const c = it.ok === true ? colors.profit : it.ok === false ? colors.loss : COLOR.muted;
            return (
              compact ? (   /* ── PHONE_METER_20261117 ── one condition per row, its value under it */
                <span key={i} style={{ display: "grid", gridTemplateColumns: `${SPACE.md}px 1fr`, columnGap: SPACE.sm, ...TYPE.body, color: COLOR.muted, width: "100%" }}>
                  <b style={{ color: c }}>{it.ok === true ? "✓" : it.ok === false ? "✗" : "·"}</b>
                  <span>{it.text}</span>
                  {it.value ? <span style={{ gridColumn: 2, fontFamily: MONO, ...TYPE.meta, color: colors.text.primary }}>{it.value}</span> : null}
                </span>
              ) : (
              <span key={i} style={{ display: "inline-flex", alignItems: "baseline", gap: SPACE.sm, ...TYPE.body, color: COLOR.muted }}>
                <b style={{ color: c }}>{it.ok === true ? "✓" : it.ok === false ? "✗" : "·"}</b>
                {it.text}
                {it.value ? <span style={{ fontFamily: MONO, color: colors.text.primary }}>{it.value}</span> : null}
              </span>
              )
            );
          })}
        </div>
      )}
      {w.provisional && (
        <div style={{ ...TYPE.meta, color: COLOR.muted }}>
          <span style={{ fontFamily: MONO, color: COLOR.ink, marginRight: SPACE.sm }}>┄</span>{w.provisional}
        </div>
      )}
      {((w.events || []).length > 0 || w.action) && (
        <div style={{ ...TYPE.meta, color: COLOR.muted }}>
          {(w.events || []).length > 0 && <div>today: {w.events.slice(-3).join(" · ")}</div>}
          {w.action && <div>{w.mode === "hold" ? "holding " : ""}{w.action}{w.as_of_ts ? ` · as of the ${hhmm(w.as_of_ts)} close` : ""}</div>}
        </div>
      )}
    </div>
    </div>
  );
}

function Chip({ on, children, onClick, title }) {
  return (
    // ── LIVE_CHART_SYSTEM_20261117 ── a word, not a box: selected = ink + 2 px underline
    <button type="button" onClick={onClick} title={title} aria-pressed={on ? "true" : "false"}
      style={{ padding: `${SPACE.xs}px ${SPACE.xs}px`, border: 0, borderRadius: 0, cursor: "pointer", background: "transparent",
               ...TYPE.body, fontWeight: on ? 600 : 400, color: on ? COLOR.ink : COLOR.muted,
               boxShadow: on ? `inset 0 -2px 0 ${COLOR.ink}` : "none" }}>{children}</button>
  );
}

/* ───────────────────────── modal ───────────────────────── */
export default function TradeReplay({ runId, tradeId, onClose, fetchUrl = null, navKeys = null, sourceLabel = null,
                                      toNavKey = null, embedded = false,
                                      heroOverride = null, hideMeter = false }) {   // ── CHART_SAME_MTM_20261117 ──   // ── TRADE_REPLAY_STREAM_20261017 ── toNavKey ── TRADE_REPLAY_WATCH_20261021 ── embedded   // ── TRADE_REPLAY_LIVE_20261017 ── fetchUrl/navKeys/sourceLabel
  const [tid, setTid] = useState(tradeId);
  const [data, setData] = useState(null);
  const [err, setErr] = useState(null);
  const [loading, setLoading] = useState(false);
  const [spotTf, setSpotTf] = useState(null);
  const [premTf, setPremTf] = useState(null);
  const [view, setView] = useState(null);
  const [useHa, setUseHa] = useState(true);
  const [hidden, setHidden] = useState({});
  const [cross, setCross] = useState(null);
  const [width, setWidth] = useState(1100);
  const [win, setWin] = useState(null);          // visible [u0, u1] in session minutes
  const [dragging, setDragging] = useState(false);
  const [showNotes, setShowNotes] = useState(false);   // ── LIVE_CHART_SYSTEM_20261117 ── provenance notes folded
  const hostRef = useRef(null);
  const svgRef = useRef(null);
  const winRef = useRef(null);
  const geomRef = useRef({});
  const cache = useRef({});
  const zoomAtRef = useRef(null);   // keyboard handler is bound before the zoom helpers exist
  const fitRef = useRef(null);
  const fetchUrlRef = useRef(fetchUrl);   // ── TRADE_REPLAY_LIVE_20261017 ── pages pass a fresh closure each render
  fetchUrlRef.current = fetchUrl;
  // ── TRADE_REPLAY_STREAM_20261017 ── live polling state
  const withLive = (u) => `${u}${u.includes("?") ? "&" : "?"}live=1`;
  const dataRef = useRef(null);
  dataRef.current = data;
  const [liveOkAt, setLiveOkAt] = useState(null);
  // ── TRADE_REPLAY_METER_20261030 ── checklist collapsed behind the meter chip
  // ── TRADE_REPLAY_METER_FIX1_20261030 ── always starts collapsed and collapses again
  // whenever the strategy changes (no longer remembered across strategies / reloads)
  const [meterOpen, setMeterOpen] = useState(false);
  const toggleMeter = () => setMeterOpen((o) => !o);
  const meterSid = data?.strategy_id || null;
  const meterSidRef = useRef(meterSid);
  useEffect(() => {
    if (meterSid && meterSidRef.current && meterSidRef.current !== meterSid) setMeterOpen(false);
    if (meterSid) meterSidRef.current = meterSid;
  }, [meterSid]);
  const [clock, setClock] = useState(() => Date.now());

  useEffect(() => { setTid(tradeId); }, [tradeId]);
  useEffect(() => {
    let dead = false;
    const key = `${runId}:${tid}`;
    const done = (d) => {
      if (dead) return;
      setData(d); setErr(null); setLoading(false);
      const p = readPrefs(d.strategy_id);   // ── TRADE_REPLAY_FIX1_20260928 ── remembered choices win
      setSpotTf(p.spotTf || d.spot?.tf || 1); setPremTf(p.premTf || d.premium?.tf || 1);
      setUseHa(p.ha !== undefined ? !!p.ha : true);
      setView(resolveView(d, p.view)); setCross(null);
      setWin(initialWin(d, p.zoom));
    };
    if (cache.current[key]) { done(cache.current[key]); return undefined; }
    setLoading(true);
    fetch(fetchUrlRef.current ? withLive(fetchUrlRef.current(tid)) : `${getApiBase()}/api/backtest/runs/${runId}/replay/${tid}`)   // ── TRADE_REPLAY_LIVE_20261017 ── ── TRADE_REPLAY_STREAM_20261017 ── live=1
      .then(async (r) => { if (!r.ok) throw new Error((await r.text()) || `HTTP ${r.status}`); return r.json(); })
      .then((d) => {   // cache under every leg id of the group: Prev/Next land on its first leg
        (d.group?.ids || [tid]).forEach((i) => { cache.current[`${runId}:${i}`] = d; });
        cache.current[key] = d; done(d);
      })
      .catch((e) => { if (!dead) { setErr(String(e.message || e)); setLoading(false); } });
    return () => { dead = true; };
  }, [runId, tid]);

  // ── TRADE_REPLAY_STREAM_20261017 ── live polling: same URL + live=1 every
  // poll_ms while the server says live.active; the frame swaps in place.
  const liveActive = !!data?.live?.active;
  useEffect(() => {
    if (!liveActive || !fetchUrlRef.current) return undefined;
    let dead = false, timer = null;
    const period = Math.max(1000, Number(dataRef.current?.live?.poll_ms) || 2000);
    setLiveOkAt(Date.now());
    const clockT = setInterval(() => setClock(Date.now()), 1000);
    const tick = async () => {
      if (dead) return;
      if (!(typeof document !== "undefined" && document.hidden)) {
        try {
          const r = await fetch(withLive(fetchUrlRef.current(tid)));
          if (r.ok) {
            const d = await r.json();
            if (!dead && d && d.ok) {
              const prev = dataRef.current;
              const ds = d.window?.day_starts || [];
              const w = winRef.current;
              // keep the live edge on screen if it was on screen
              if (w && prev && (prev.window?.day_starts || []).length === ds.length) {
                const uOld = uIn(ds, prev.live?.now_ts), uNew = uIn(ds, d.live?.now_ts);
                if (uOld != null && uNew != null && uOld >= w[0] && uOld <= w[1] + 1 && uNew > w[1] - 4) {
                  const sh = uNew - w[1] + 10;
                  const nw = clampWin(w[0] + sh, w[1] + sh, SEG * Math.max(1, ds.length));
                  winRef.current = nw;
                  setWin(nw);
                }
              }
              cache.current[`${runId}:${tid}`] = d;
              setData(d);
              setLiveOkAt(Date.now());
            }
          }
        } catch { /* keep the last good frame; the strip turns amber */ }
      }
      if (!dead) timer = setTimeout(tick, period);
    };
    timer = setTimeout(tick, period);
    return () => { dead = true; clearTimeout(timer); clearInterval(clockT); };
  }, [liveActive, tid, runId]);

  // ── TRADE_REPLAY_LIVE_20261017 ── page-driven Prev/Next: step past every
  // row of the open group to the neighbouring row the page is showing.
  const nav = useMemo(() => {
    if (!data) return null;
    if (!Array.isArray(navKeys) || !navKeys.length) return data.nav;
    const keys = navKeys.map(String);
    const own = new Set((data.group?.ids || [tid]).map((i) => String(toNavKey ? toNavKey(data, i) : i)));   // ── TRADE_REPLAY_STREAM_20261017 ──
    const pos = keys.map((k, i) => (own.has(k) ? i : -1)).filter((i) => i >= 0);
    if (!pos.length) return { index: 0, count: keys.length, prev_trade_id: null, next_trade_id: null };
    const lo = Math.min(...pos), hi = Math.max(...pos);
    let p = lo - 1; while (p >= 0 && own.has(keys[p])) p -= 1;
    let n = hi + 1; while (n < keys.length && own.has(keys[n])) n += 1;
    return { index: lo, count: keys.length, prev_trade_id: p >= 0 ? keys[p] : null,
             next_trade_id: n < keys.length ? keys[n] : null };
  }, [data, navKeys, tid, toNavKey]);

  const go = useCallback((which) => {
    const n = nav?.[which === "prev" ? "prev_trade_id" : "next_trade_id"];
    if (n != null) setTid(n);
  }, [nav]);
  useEffect(() => {
    if (embedded) return undefined;   // ── TRADE_REPLAY_WATCH_20261021 ── an inline card leaves the page's keys alone
    const onKey = (e) => {
      if (e.key === "Escape") onClose && onClose();
      else if (e.key === "ArrowLeft") go("prev");
      else if (e.key === "ArrowRight") go("next");
      else if (e.key === "+" || e.key === "=") zoomAtRef.current && zoomAtRef.current(0.7);
      else if (e.key === "-" || e.key === "_") zoomAtRef.current && zoomAtRef.current(1 / 0.7);
      else if (e.key === "0") fitRef.current && fitRef.current();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, onClose, embedded]);
  useEffect(() => {
    const el = hostRef.current;
    if (!el) return undefined;
    const measure = () => setWidth(Math.max(640, el.clientWidth || 1100));
    measure();
    if (typeof ResizeObserver === "undefined") { window.addEventListener("resize", measure); return () => window.removeEventListener("resize", measure); }
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [data]);

  const dayStarts = useMemo(() => data?.window?.day_starts || [], [data]);
  const nDays = dayStarts.length || 1;
  const plotW = width - PAD.l - PAD.r;
  const U = SEG * nDays;
  const w0 = win ? Math.max(0, win[0]) : 0;
  const w1 = win ? Math.min(U, win[1]) : U;
  const pxPerMin = plotW / Math.max(1, w1 - w0);
  const tsOfU = useCallback((u) => {
    const k = Math.min(nDays - 1, Math.max(0, Math.floor(u / SEG)));
    const m = Math.min(CLOSE - 1, Math.max(OPEN, OPEN + Math.floor(u - k * SEG)));
    return (dayStarts[k] ?? 0) + m * 60;
  }, [dayStarts, nDays]);
  const xOf = useCallback((ts) => {
    const u = uIn(dayStarts, ts);
    return u == null ? null : PAD.l + (u - w0) * pxPerMin;
  }, [dayStarts, w0, pxPerMin]);
  const tsOfX = useCallback((x) => tsOfU(w0 + (x - PAD.l) / pxPerMin), [tsOfU, w0, pxPerMin]);
  const vis = useMemo(() => [tsOfU(Math.max(0, w0 - 1)), tsOfU(Math.min(U - 0.01, w1 + 1)) + 60], [tsOfU, w0, w1, U]);
  winRef.current = [w0, w1];      // render-time sync; applyWin also writes it synchronously
  geomRef.current = { U, pxPerMin, plotW, sid: data?.strategy_id, data };

  // ── zoom / pan (TRADE_REPLAY_ZOOM_20260929) ──
  const applyWin = useCallback((nw, remember) => {
    const g = geomRef.current;
    const cw = clampWin(nw[0], nw[1], g.U);
    winRef.current = cw;          // events faster than renders (pinch, trackpad) compose on the latest window
    setWin(cw);
    if (remember) writePrefs(g.sid, { zoom: cw[1] - cw[0] >= g.U - 0.5 ? { mode: "fit" } : { mode: "span", minutes: Math.round(cw[1] - cw[0]) } });
  }, []);
  const zoomAt = useCallback((factor, anchorX) => {
    const [a, b] = winRef.current;
    const px = geomRef.current.plotW / Math.max(1, b - a);
    const au = anchorX == null ? (a + b) / 2 : a + (anchorX - PAD.l) / px;
    const na = au - (au - a) * factor;
    applyWin([na, na + (b - a) * factor], true);
  }, [applyWin]);
  const panBy = useCallback((dPx) => {
    const [a, b] = winRef.current;
    const du = dPx * (b - a) / Math.max(1, geomRef.current.plotW);
    applyWin([a + du, b + du], false);
  }, [applyWin]);
  const focusTrade = useCallback(() => {
    const g = geomRef.current;
    if (!g.data) return;
    const tw = tradeWin(g.data);
    winRef.current = tw; setWin(tw); writePrefs(g.sid, { zoom: { mode: "trade" } });
  }, []);
  const fitAll = useCallback(() => {
    const g = geomRef.current;
    winRef.current = [0, g.U]; setWin([0, g.U]); writePrefs(g.sid, { zoom: { mode: "fit" } });
  }, []);
  useEffect(() => {   // native listeners: wheel must be non-passive to stop the page scrolling/zooming
    const el = svgRef.current;
    if (!el) return undefined;
    let lastX = null, g0 = 1;
    const localX = (e) => { const r = el.getBoundingClientRect(); return (e.clientX ?? r.left + r.width / 2) - r.left; };
    const onWheel = (e) => {
      if (e.ctrlKey || e.metaKey) {                       // trackpad pinch (Chromium) / ⌘-scroll / Ctrl-scroll
        e.preventDefault();
        zoomAt(Math.exp(Math.max(-60, Math.min(60, e.deltaY)) * 0.01), localX(e));
      } else if (Math.abs(e.deltaX) > Math.abs(e.deltaY) || e.shiftKey) {   // sideways swipe / Shift-scroll
        e.preventDefault();
        panBy(Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY);
      }                                                    // plain vertical scroll: leave it to the page
    };
    const onMove = (e) => { lastX = localX(e); };
    const onGStart = (e) => { e.preventDefault(); g0 = e.scale || 1; };      // WebKit (macOS app) pinch
    const onGChange = (e) => {
      e.preventDefault();
      const sc = e.scale || 1;
      zoomAt(g0 / sc, e.clientX != null ? localX(e) : lastX);
      g0 = sc;
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    el.addEventListener("mousemove", onMove);
    el.addEventListener("gesturestart", onGStart, { passive: false });
    el.addEventListener("gesturechange", onGChange, { passive: false });
    return () => {
      el.removeEventListener("wheel", onWheel);
      el.removeEventListener("mousemove", onMove);
      el.removeEventListener("gesturestart", onGStart);
      el.removeEventListener("gesturechange", onGChange);
    };
  }, [data, zoomAt, panBy]);
  const startDrag = (e) => {
    if (e.button !== 0) return;
    const x0 = e.clientX;
    let last = x0;
    const move = (ev) => { panBy(last - ev.clientX); last = ev.clientX; };
    const up = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); setDragging(false); };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
    setDragging(true);
  };
  const startThumb = (e) => {   // scrollbar thumb: pixels along the track map onto the whole window
    e.stopPropagation();
    e.preventDefault();
    let last = e.clientX;
    const perPx = U / plotW;
    const move = (ev) => { const [a, b] = winRef.current; const du = (ev.clientX - last) * perPx; last = ev.clientX; applyWin([a + du, b + du], false); };
    const up = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  };
  const tickStep = TICK_STEPS.find((st) => st * pxPerMin >= 70) || 240;
  const spanTxt = (() => { const m = Math.round(w1 - w0); return m >= 60 ? `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m` : `${m}m`; })();
  const isFit = w1 - w0 >= U - 0.5;
  zoomAtRef.current = (f) => zoomAt(f, null);
  fitRef.current = fitAll;

  // ── derived per view ──
  const legs = data?.group?.legs || [];
  const viewObj = (data?.views || []).find((v) => v.key === view) || null;
  const isBasket = view === "basket";
  const vSym = viewObj?.symbol || null;
  const spotBars = useMemo(() => aggBars(data?.spot?.bars, spotTf || 1, dayStarts), [data, spotTf, dayStarts]);
  const haBars = data?.premium?.ha?.[vSym];
  const premBars = useMemo(() => {
    if (!vSym || isBasket) return [];
    if (haBars && useHa) return haBars;
    return aggBars(data?.legs_bars?.[vSym], premTf || 1, dayStarts);
  }, [data, vSym, isBasket, premTf, dayStarts, haBars, useHa]);
  const premTfEff = haBars && useHa ? 1 : (premTf || 1);
  const premOverlays = isBasket ? [] : (data?.premium?.overlays?.[vSym] || []);
  const premLevels = isBasket ? (data?.mtm?.levels || []) : (data?.premium?.levels?.[vSym] || []);
  const spotOverlays = (data?.spot?.overlays || []).filter((o) => o.type !== "level");
  const spotLevels = (data?.spot?.overlays || []).filter((o) => o.type === "level");
  const legWin = (id) => { const l = legs.find((x) => x.id === id); return l && l.net != null ? l.net > 0 : null; };
  const premMarkers = isBasket ? [] : (data?.markers || []).filter((m) => m.symbol === vSym)
    .map((m) => ({ ...m, tag: true, win: legWin(m.leg) }));
  // on the underlying the arrow shows the trade's VIEW: long CE / short PE = up, long PE / short CE = down
  const primLeg = legs.find((l) => l.id === data?.group?.primary_id);
  const bullish = primLeg ? ((primLeg.instrument_type === "PE") === !!primLeg.short) : true;
  const spotMarkers = (data?.markers || []).filter((m) => m.leg === data?.group?.primary_id && m.spot != null)
    .map((m) => ({ ...m, price: m.spot, short: !bullish, tag: true, reason: null, onSpot: true,
                   win: m.kind === "exit" ? legWin(m.leg) : null }));
  const vlines = (data?.markers || []).filter((m) => m.leg === data?.group?.primary_id).map((m) => ({ ts: m.ts, kind: m.kind }));
  const osc = data?.osc;
  const oscOverlays = osc ? (osc.overlays || osc.by_symbol?.[vSym] || osc.by_symbol?.[osc.default_symbol] || []) : [];
  const hasOsc = oscOverlays.some((o) => o.points && o.points.length);

  const noLower = !!data && !(data.views || []).length;   // ── TRADE_REPLAY_WATCH_20261021 ── watch: spot pane only
  const H_SPOT = embedded && noLower ? 340 : 300, H_PREM = noLower ? 0 : 250, H_OSC = hasOsc ? 90 : 0, GAP = 10, H_AX = 34;
  const yPrem = H_SPOT + (noLower ? 0 : GAP), yOsc = yPrem + H_PREM + GAP;
  const totalH = yOsc + (hasOsc ? H_OSC + GAP : 0) + H_AX;
  const toggle = (label) => setHidden((h) => ({ ...h, [label]: !h[label] }));
  const sid = data?.strategy_id;
  const pickSpotTf = (t) => { setSpotTf(t); writePrefs(sid, { spotTf: t }); };
  const pickPremTf = (t) => { setPremTf(t); writePrefs(sid, { premTf: t }); };
  const pickView = (k) => { setView(k); writePrefs(sid, { view: viewRole(data, k) }); };
  const flipHa = () => setUseHa((u) => { writePrefs(sid, { ha: !u }); return !u; });

  const tooltip = useMemo(() => {
    if (cross == null || !data) return null;
    const pick = (arr) => { if (!arr || !arr.length) return null; const i = lowerBound(arr, cross + 1) - 1; return i >= 0 ? arr[i] : null; };
    const sb = pick(spotBars), pb = isBasket ? null : pick(premBars);
    const mt = isBasket ? pick(data.mtm?.path || []) : null;
    return { ts: cross, sb, pb, mt };
  }, [cross, data, spotBars, premBars, isBasket]);

  const g = data?.group;
  const firstDay = data?.window?.days?.[0];
  const card = { background: "transparent", border: `1px solid ${COLOR.line}`, borderRadius: 8 };   // ── LIVE_CHART_SYSTEM_20261117 ──

  return (
    <div role={embedded ? "region" : "dialog"} aria-modal={embedded ? undefined : "true"}
      aria-label={embedded ? "Live chart" : "Trade replay"}
      onMouseDown={embedded ? undefined : (e) => { if (e.target === e.currentTarget && onClose) onClose(); }}
      style={embedded ? { position: "relative", width: "100%" }   /* ── TRADE_REPLAY_WATCH_20261021 ── inline card */
        : { position: "fixed", inset: 0, zIndex: 1200, background: "rgba(2,6,23,0.62)",
            display: "flex", alignItems: "center", justifyContent: "center", padding: "2vh 2vw" }}>
      <div style={embedded ? { ...card, width: "100%", display: "flex", flexDirection: "column", overflow: "hidden" }
        : { ...card, width: "min(1500px, 96vw)", height: "96vh", display: "flex", flexDirection: "column",
            background: "var(--c-bg-primary)", overflow: "hidden" }}>
        {/* header — ── LIVE_CHART_SYSTEM_20261117 ── one hero figure (open P&L at LTP, else the trade's net),
            one muted context line; the title only in full screen (the Dashboard card titles itself) */}
        {(() => {
          const openPnl = g && g.open_legs > 0 && (data.live?.legs || []).some((l) => l.pnl != null)
            ? data.live.legs.reduce((a, l) => a + (l.pnl || 0), 0) : null;
          // ── CHART_SAME_MTM_20261117 ── on the Dashboard, today's trade shows the Dashboard's own
          // MTM-today figure (the card above), not a second number; older trades keep their own
          const ov = heroOverride && tid === heroOverride.key ? heroOverride : null;
          const hero = ov ? ov : !g || g.watch ? null : openPnl != null ? { v: openPnl, label: "open P&L at LTP · gross" } : { v: g.net, label: "net" };
          const ctx = [];
          if (g && !g.watch && firstDay) ctx.push(`${longDay(firstDay)}${data.window.days.length > 1 ? ` → ${dayLabel(data.window.days[data.window.days.length - 1])}` : ""}`);
          if (g && g.watch && firstDay) ctx.push(`${longDay(data.window.days[data.window.days.length - 1])}${data.waiting?.mode === "hold" ? " · open position" : ` · no open position${data.waiting ? "" : " — watching for the next entry"}`}`);
          if (g && !g.watch) {
            if (g.dte != null) ctx.push(`DTE ${g.dte}`);
            ctx.push(`${legs.length} leg${legs.length > 1 ? "s" : ""}`);
            if (g.exit_reasons?.length) ctx.push(g.exit_reasons.join(", "));
            if (openPnl != null && !ov) ctx.push(`realised ${inr(g.net)} net`);
          }
          const tier = data ? `indicators ${data.parity?.tier}` : null;
          return (
            <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: SPACE.lg,
                          padding: `${SPACE.lg}px ${SPACE.xl}px`, borderBottom: `1px solid ${COLOR.line}` }}>
              <div style={{ minWidth: 0, display: "flex", flexDirection: "column", gap: SPACE.xs }}>
                {!embedded && (
                  <div style={{ display: "flex", alignItems: "baseline", gap: SPACE.md, flexWrap: "wrap" }}>
                    <span style={{ ...TYPE.title, color: COLOR.ink }}>{data?.watch ? "Strategy watch" : "Trade replay"}</span>
                    {data && <span style={{ ...TYPE.meta, color: COLOR.muted }}>{data.strategy_id} · {data.underlying}{sourceLabel ? ` · from ${sourceLabel}` : ""}</span>}
                  </div>
                )}
                {hero && (
                  <div style={{ display: "flex", alignItems: "baseline", gap: SPACE.md, flexWrap: "wrap" }} data-testid="replay-hero">
                    <span style={{ ...TYPE.figure, color: hero.v > 0 ? colors.profit : hero.v < 0 ? colors.loss : COLOR.ink }}>{inr(hero.v)}</span>
                    <span style={{ ...TYPE.meta, color: COLOR.muted }}>{hero.label}</span>
                    {hero.sub ? <span data-testid="replay-hero-sub" style={{ ...TYPE.meta, color: COLOR.muted }}>{hero.sub}</span> : null}
                  </div>
                )}
                {data && (
                  <div style={{ ...TYPE.meta, color: COLOR.muted }}>
                    {embedded ? `${data.strategy_id} · ${data.underlying} · ` : ""}{ctx.join(" · ")}{ctx.length ? " · " : ""}
                    <span title={`${TIER_TEXT[data.parity?.tier] || ""}\n${data.parity?.detail || ""}`} style={{ textDecoration: "underline dotted", textUnderlineOffset: 3 }}>{tier}</span>
                    {data.config_brief ? ` · ${data.config_brief}` : ""}
                  </div>
                )}
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: SPACE.md, flexShrink: 0 }}>
                <button type="button" onClick={() => go("prev")} disabled={nav?.prev_trade_id == null} style={navBtn(nav?.prev_trade_id == null)}>‹ Prev</button>
                <span style={{ ...TYPE.meta, ...NUM, color: COLOR.muted, minWidth: 40, textAlign: "center" }}>
                  {nav ? `${nav.index + 1} / ${nav.count}` : "…"}
                </span>
                <button type="button" onClick={() => go("next")} disabled={nav?.next_trade_id == null} style={navBtn(nav?.next_trade_id == null)}>Next ›</button>
                {onClose && (   /* ── TRADE_REPLAY_WATCH_20261021 ── an inline card has no close */
                  <button type="button" onClick={onClose} aria-label="Close" title="Close (Esc)"
                    style={{ ...navBtn(false), ...TYPE.title, marginLeft: SPACE.sm }}>✕</button>
                )}
              </div>
            </div>
          );
        })()}

        {/* ── TRADE_REPLAY_STREAM_20261017 ── live strip */}
        {/* ── TRADE_REPLAY_METER_20261030 ── meter chip in the LIVE row; checklist only when opened */}
        {(() => {
          // ── CHART_SAME_MTM_20261117 ── hideMeter: the Dashboard card above already shows the meter
          const chip = data?.waiting?.meter && !hideMeter ? <MeterChip m={data.waiting.meter} open={meterOpen} onToggle={toggleMeter} /> : null;
          const stripShows = !!data?.live && (data.live.active || data.live.open || data.live.watch || chip);
          return (<>
            {data?.live && <LiveStrip live={data.live} okAt={liveOkAt} nowMs={clock} viewSym={vSym} underlying={data.underlying} extra={chip} />}
            {chip && !stripShows && (
              <div style={{ padding: `${SPACE.md}px ${SPACE.xl}px`, borderBottom: `1px solid ${COLOR.line}` }}>{chip}</div>
            )}
            {data?.waiting && (hideMeter ? !data.waiting.meter : (meterOpen || !data.waiting.meter)) && <WaitingPanel w={data.waiting} />}
          </>);
        })()}

        {/* body */}
        <div style={{ flex: embedded ? "none" : 1, overflow: "auto", padding: `${SPACE.md}px ${SPACE.xl}px ${SPACE.lg}px` }}>
          {err && <div style={{ ...card, padding: SPACE.lg, color: colors.loss, ...TYPE.body }}>Replay unavailable: {err}</div>}
          {!data && !err && <div style={{ padding: SPACE.xxl, textAlign: "center", color: COLOR.muted, ...TYPE.body }}>Loading replay…</div>}
          {data && (
            <>
              <div data-testid="replay-toolbar" style={{ display: "flex", alignItems: "center", gap: `${SPACE.sm}px ${SPACE.lg}px`, flexWrap: "wrap", marginBottom: SPACE.sm }}>
                <span style={CAPS}>{data.spot.label}</span>
                <div style={{ display: "flex", gap: SPACE.sm }}>
                  {TF_CHOICES.map((t) => <Chip key={t} on={spotTf === t} onClick={() => pickSpotTf(t)}>{t}m</Chip>)}
                </div>
                {!noLower && <span style={{ width: 1, height: 16, background: COLOR.line }} />}
                {!noLower && <span style={CAPS}>Lower pane</span>}
                {!noLower && (
                <div style={{ display: "flex", gap: SPACE.sm, flexWrap: "wrap" }}>
                  {(data.views || []).map((v) => (
                    <Chip key={v.key} on={view === v.key} onClick={() => pickView(v.key)}
                      title={v.synthetic ? "model-priced leg — no candles" : v.symbol || ""}>{v.label}</Chip>
                  ))}
                </div>
                )}
                {!isBasket && !noLower && (
                  <div style={{ display: "flex", gap: SPACE.sm }}>
                    {haBars && <Chip on={useHa} onClick={flipHa} title="Heikin Ashi candles (HA_V1)">HA</Chip>}
                    {(!haBars || !useHa) && TF_CHOICES.map((t) => <Chip key={t} on={premTf === t} onClick={() => pickPremTf(t)}>{t}m</Chip>)}
                  </div>
                )}
                {loading && <span style={{ ...TYPE.meta, color: COLOR.muted }}>loading…</span>}
                <span style={{ width: 1, height: 16, background: COLOR.line }} />
                <span style={CAPS}>Zoom</span>
                <div style={{ display: "flex", gap: SPACE.sm, alignItems: "center" }} data-testid="replay-zoom">
                  <Chip onClick={() => zoomAt(1 / 0.7, null)} title="Zoom out ( - )">−</Chip>
                  <Chip onClick={() => zoomAt(0.7, null)} title="Zoom in ( + )">+</Chip>
                  <Chip onClick={focusTrade} title={data.watch ? "Frame the last 2½ hours" : "Frame the trade (double-click the chart)"}>{data.watch ? "Now" : "Trade"}</Chip>
                  <Chip on={isFit} onClick={fitAll} title="Whole window ( 0 )">Fit</Chip>
                  <span style={{ ...TYPE.meta, ...NUM, color: COLOR.muted, marginLeft: SPACE.xs }}>{spanTxt}</span>
                </div>
              </div>

              <div ref={hostRef} style={{ position: "relative", width: "100%" }}>
                <svg ref={svgRef} width={width} height={totalH}
                  style={{ display: "block", userSelect: "none", cursor: dragging ? "grabbing" : "crosshair", touchAction: "pan-y" }}
                  onMouseDown={startDrag}
                  onDoubleClick={() => (isFit ? focusTrade() : fitAll())}
                  onMouseMove={(e) => {
                    const r = e.currentTarget.getBoundingClientRect();
                    const x = e.clientX - r.left;
                    setCross(x < PAD.l || x > PAD.l + plotW ? null : tsOfX(x));
                  }}
                  onMouseLeave={() => setCross(null)}>
                  <Pane y0={0} h={H_SPOT} width={width} xOf={xOf} bars={spotBars} tf={spotTf || 1}
                    overlays={spotOverlays} levels={spotLevels} markers={spotMarkers} vlines={vlines}
                    label={`${data.spot.label} · ${spotTf}m`} hidden={hidden} pxPerMin={pxPerMin} crossTs={cross} vis={vis} />
                  {noLower ? null : isBasket ? (
                    <Pane y0={yPrem} h={H_PREM} width={width} xOf={xOf} bars={[]} tf={1} line={data.mtm?.path || []} zero
                      overlays={[]} levels={premLevels} markers={[]} vlines={vlines}
                      label={`basket MTM · ${data.mtm?.note || ""}`} hidden={hidden} pxPerMin={pxPerMin} crossTs={cross} vis={vis} />
                  ) : (
                    <Pane y0={yPrem} h={H_PREM} width={width} xOf={xOf} bars={premBars} tf={premTfEff}
                      overlays={premOverlays} levels={premLevels} markers={premMarkers} vlines={vlines}
                      label={`${vSym || ""} · ${haBars && useHa ? "Heikin Ashi 1m" : `${premTfEff}m`}${viewObj?.synthetic ? " · synthetic (no candles)" : ""}`}
                      hidden={hidden} pxPerMin={pxPerMin} crossTs={cross} vis={vis} />
                  )}
                  {hasOsc && (
                    <Pane y0={yOsc} h={H_OSC} width={width} xOf={xOf} bars={[]} tf={1} overlays={oscOverlays}
                      levels={(osc.guides || []).map((v) => ({ type: "level", label: String(v), value: v, color: "muted", dash: true }))}
                      markers={[]} vlines={vlines} fixed={osc.range || [0, 100]} label={osc.label || ""}
                      hidden={hidden} pxPerMin={pxPerMin} crossTs={cross} vis={vis} />
                  )}
                  {/* x axis: day separators, adaptive time ticks, day labels (sticky for the first visible day) */}
                  <g>
                    {dayStarts.map((ds, k) => {
                      if ((k + 1) * SEG < w0 || k * SEG > w1) return null;
                      const xd = xOf(ds + OPEN * 60);
                      const inPlot = (xx) => xx != null && xx >= PAD.l && xx <= PAD.l + plotW;
                      const ticks = [];
                      for (let m = Math.ceil((OPEN + 1) / tickStep) * tickStep; m < CLOSE; m += tickStep) {
                        const xx = xOf(ds + m * 60);
                        if (xx != null && xx >= PAD.l + 14 && xx <= PAD.l + plotW - 14) ticks.push([m, xx]);
                      }
                      const firstVisible = k === Math.floor(w0 / SEG);
                      let lblX = inPlot(xd) ? xd + 4 : (firstVisible ? PAD.l + 4 : null);
                      // ── TRADE_REPLAY_WAIT_FIX1_20261029 ── a sticky label for a day that is only a
                      // sliver at the left edge would print over the next day's label — drop it
                      if (lblX != null && !inPlot(xd) && k + 1 < dayStarts.length) {
                        const nx = xOf(dayStarts[k + 1] + OPEN * 60);
                        if (nx != null && nx - PAD.l < 130) lblX = null;
                      }
                      return (
                        <g key={ds}>
                          {k > 0 && inPlot(xd) && <line x1={xd} x2={xd} y1={0} y2={totalH - H_AX}
                            style={{ stroke: COLOR.line, strokeWidth: 1 }} />}
                          {ticks.map(([m, xx]) => (
                            <text key={m} x={xx} y={totalH - H_AX + 13} textAnchor="middle"
                              style={{ fill: COLOR.muted, fontSize: 11, fontFamily: MONO }}>
                              {`${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`}</text>
                          ))}
                          {lblX != null && (
                            <text x={lblX} y={totalH - 4} style={{ fill: COLOR.ink, fontSize: 11, fontWeight: 600 }}>
                              {dayLabel(data.window.days[k])}</text>
                          )}
                        </g>
                      );
                    })}
                  </g>
                </svg>
                {!isFit && (
                  <div data-testid="replay-scrollbar" title="drag to scroll · click to jump"
                    onMouseDown={(e) => {   // click on the track: centre the window there
                      const r = e.currentTarget.getBoundingClientRect();
                      const u = ((e.clientX - r.left) / r.width) * U;
                      const [a, b] = winRef.current;
                      applyWin([u - (b - a) / 2, u + (b - a) / 2], false);
                    }}
                    style={{ position: "relative", marginLeft: PAD.l, width: plotW, height: 10, marginTop: 2,
                             borderRadius: 4, background: alpha(colors.text.muted, 14), cursor: "pointer" }}>
                    <div data-testid="replay-thumb" onMouseDown={startThumb}
                      style={{ position: "absolute", top: 1, height: 8, borderRadius: 4, cursor: "grab",
                               left: `${(w0 / U) * 100}%`, width: `max(18px, ${((w1 - w0) / U) * 100}%)`,
                               background: alpha(colors.text.muted, 55) }} />
                  </div>
                )}
                {tooltip && (
                  <div style={{ position: "absolute", top: 6, right: PAD.r + 8, pointerEvents: "none", ...card,
                                background: "var(--c-bg-primary)", padding: `${SPACE.sm}px ${SPACE.md}px`, ...TYPE.meta, ...NUM,
                                color: COLOR.muted, minWidth: 170 }}>
                    <div style={{ color: COLOR.ink, fontWeight: 600 }}>{hhmm(tooltip.ts)}</div>
                    {tooltip.sb && <div>spot O {px2(tooltip.sb[1])} H {px2(tooltip.sb[2])}<br />L {px2(tooltip.sb[3])} C {px2(tooltip.sb[4])}</div>}
                    {tooltip.pb && <div style={{ marginTop: 3 }}>prem O {px2(tooltip.pb[1])} H {px2(tooltip.pb[2])}<br />L {px2(tooltip.pb[3])} C {px2(tooltip.pb[4])}</div>}
                    {tooltip.mt && <div style={{ marginTop: 3 }}>MTM {inr(tooltip.mt[1])}</div>}
                  </div>
                )}
              </div>

              <div style={{ display: "flex", flexDirection: "column", gap: SPACE.sm, margin: `${SPACE.sm}px 0 ${SPACE.lg}px` }}>
                <Legend items={[...spotOverlays.filter((o) => o.label && o.type !== "regime"), ...spotLevels]} hidden={hidden} toggle={toggle} />
                <Legend items={[...premOverlays.filter((o) => o.label), ...premLevels]} hidden={hidden} toggle={toggle} />
              </div>

              {/* legs */}
              {legs.length > 0 && (   /* ── TRADE_REPLAY_WATCH_20261021 ── a watch has none */
              <div style={{ overflowX: "auto" }}>   {/* ── LIVE_CHART_SYSTEM_20261117 ── same table as Traded today */}
                <table data-testid="replay-legs" style={{ width: "100%", borderCollapse: "collapse", ...TYPE.body }}>
                  <thead>
                    <tr>
                      {["Leg", "Side", "Qty", "In", "Out", "Entry", "Exit", "SL", "TP", "Reason", "MAE", "Net ₹"].map((h) => (
                        <th key={h} style={{ padding: `0 ${SPACE.md}px ${SPACE.sm}px`, textAlign: h === "Leg" || h === "Reason" || h === "Side" ? "left" : "right",
                                             ...CAPS, fontWeight: 400, whiteSpace: "nowrap", borderBottom: `1px solid ${COLOR.line}` }}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {legs.map((l) => {
                      // ── LEGS_TABLE_OPEN_20261030 ── an OPEN leg showed "–" / ₹0: its live LTP goes in
                      // Exit, its open P&L (gross, at LTP) in Net, and SL / TP read "off" when the
                      // strategy runs without one (VET) instead of an empty dash
                      const open = !l.exit_ts;
                      const lv = open ? (data.live?.legs || []).find((x) => x.symbol === l.tradingsymbol) : null;
                      const sl = l.sl ?? lv?.sl ?? null, tp = l.tp ?? lv?.tp ?? null;
                      const net = open ? (lv?.pnl ?? null) : l.net;
                      const off = <span style={{ color: COLOR.muted, fontFamily: "var(--c-font-ui)", ...TYPE.meta }}>off</span>;
                      return (
                      <tr key={l.id} onClick={() => pickView(`leg:${l.id}`)} style={{ cursor: "pointer", borderBottom: `1px solid ${COLOR.line}`,
                        boxShadow: view === `leg:${l.id}` ? `inset 2px 0 0 ${COLOR.ink}` : "none" }}>
                        <td style={{ ...num, textAlign: "left", color: COLOR.ink }}>
                          {l.tradingsymbol}{l.synthetic ? <span style={{ color: colors.warning }}> · synthetic</span> : null}
                          {l.condition ? <span style={{ color: COLOR.muted, ...TYPE.meta }}> · {String(l.condition).slice(0, 40)}</span> : null}
                        </td>
                        <td style={{ ...num, textAlign: "left", fontFamily: "var(--c-font-ui)", color: COLOR.ink }}>{l.short ? "Sell" : "Buy"} {l.instrument_type}</td>
                        <td style={num}>{l.qty}</td>
                        <td style={num}>{l.entry_ts ? hhmm(l.entry_ts) : "—"}</td>
                        <td style={num}>{l.exit_ts ? hhmm(l.exit_ts) : "open"}</td>
                        <td style={num}>{px2(l.entry_price)}</td>
                        <td style={num}>{open
                          ? (lv?.ltp != null ? <span title="live LTP — the leg is still open"><span style={{ color: COLOR.muted, ...TYPE.meta }}>LTP </span>{px2(lv.ltp)}</span> : "—")
                          : px2(l.exit_price)}</td>
                        <td style={{ ...num, color: colors.loss }}>{sl != null ? px2(sl) : (open ? off : "—")}{sl != null && data.sl_basis === "spot" ? "ˢ" : ""}</td>
                        <td style={{ ...num, color: colors.profit }}>{tp != null ? px2(tp) : (open ? off : "—")}{tp != null && data.tp_basis === "spot" ? "ˢ" : ""}</td>
                        <td style={{ ...num, textAlign: "left", fontFamily: "var(--c-font-ui)" }}>{l.exit_reason || (open ? <span style={{ color: COLOR.muted }}>open</span> : "—")}{l.ambiguous ? " ⚠️" : ""}</td>
                        <td style={num}>{px2(l.max_adverse)}</td>
                        <td style={{ ...num, fontWeight: 600, color: net > 0 ? colors.profit : net < 0 ? colors.loss : COLOR.ink }}
                            title={open ? "open P&L at the live LTP, gross (before charges)" : undefined}>
                          {net == null ? "—" : inr(net)}{open && net != null ? <span style={{ fontWeight: 400, color: COLOR.muted, ...TYPE.meta }}> open</span> : null}
                        </td>
                      </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              )}
              {/* ── LIVE_CHART_SYSTEM_20261117 ── provenance + help folded under one line */}
              <div style={{ marginTop: SPACE.md, ...TYPE.meta, color: COLOR.muted }}>
                <button type="button" data-testid="replay-notes-toggle" aria-expanded={showNotes} onClick={() => setShowNotes((o) => !o)}
                  style={{ border: 0, background: "transparent", padding: 0, cursor: "pointer", font: "inherit", ...TYPE.meta, color: COLOR.muted }}>
                  <span style={{ display: "inline-block", width: SPACE.md, transform: showNotes ? "rotate(90deg)" : "none", transition: "transform .15s ease" }}>▸</span>
                  Data notes{(data.notes || []).length ? ` · ${data.notes.length}` : ""} and controls
                </button>
                {showNotes && (
                  <div data-testid="replay-notes" style={{ marginTop: SPACE.sm, paddingLeft: SPACE.md, display: "flex", flexDirection: "column", gap: SPACE.xs }}>
                    {(data.sl_basis === "spot" || data.tp_basis === "spot") && <div>ˢ level on the underlying (drawn on the upper pane)</div>}
                    <div>{TIER_TEXT[data.parity?.tier] || ""}{data.parity?.detail ? ` · ${data.parity.detail}` : ""}</div>
                    {(data.notes || []).map((n, i) => <div key={i}>• {n}</div>)}
                    {!embedded && <div>← / → previous / next trade · Esc closes · click a legend entry to hide a line</div>}
                    <div>zoom: pinch, ⌘/Ctrl-scroll, + / − keys · pan: drag, swipe sideways, Shift-scroll, the scrollbar · double-click: Trade ↔ Fit · 0: Fit</div>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}

const num = { height: 40, padding: `0 ${SPACE.md}px`, textAlign: "right", ...NUM, whiteSpace: "nowrap" };   // ── LIVE_CHART_SYSTEM_20261117 ──
function navBtn(disabled) {
  return { padding: `${SPACE.xs}px ${SPACE.xs}px`, borderRadius: 0, border: 0, ...TYPE.body,
           background: "transparent", color: disabled ? COLOR.muted : COLOR.ink,
           cursor: disabled ? "default" : "pointer", opacity: disabled ? 0.5 : 1, fontWeight: 600 };
}
