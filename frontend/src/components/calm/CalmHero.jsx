// frontend/src/components/calm/CalmHero.jsx — ── DASH_CALM_20261117 ──
// The top of the Dashboard: ONE big number (the hero book's MTM), the closed / open / from-high
// line under it, and the day's chart. Week / Month sit on the date line (WEEK_ON_DATELINE_20261120:
// click one to show that period's net in the big number; the old Today / This week / This month
// cards are gone). Live is the hero when it traded today, Paper otherwise; with both, the other
// book sits beside it, smaller — never summed.
// Phone: a Live | Paper switch picks the hero book.
import { useLayoutEffect, useRef, useState } from "react";
import { INDEX_KEYS } from "./useIndexPaths";   // ── INDEX_PATH_20261117 ──
import { C, T, SP, RADIUS, tone } from "./calm";
import { fmtInr } from "../fleet/fleetFormat";
import { closedSince } from "../kit/format";   // ── UI_CHECK_20261228 ──
import CalmChart from "./CalmChart";

const BOOK_NAME = { LIVE: "Live", PAPER: "Paper" };

function value(t, period) {
  if (!t) return 0;
  return period === "week" ? t.week_net ?? 0 : period === "month" ? t.month_net ?? 0 : t.gross ?? 0;
}

function sentence(book, t, period, both) {
  if (period !== "today") {
    return `${closedSince(t[`${period}_trades`], t[`${period}_from`])}.`;   // ── UI_CHECK_20261228 ── (DEF-357) was "51 trades exited since 2026-12-22"
  }
  const parts = [];
  if (t.peak != null) {
    const off = (t.peak ?? 0) - (t.gross ?? 0);
    parts.push(off > 0.5 ? `${BOOK_NAME[book]} is ₹${Math.round(off).toLocaleString("en-IN")} below today's high.` : `${BOOK_NAME[book]} is at today's high.`);
  }
  const r = Math.round(t.realised || 0), u = Math.round(t.unrealised || 0);
  const bits = [];
  if (r) bits.push(`closed trades ${r > 0 ? "made" : "lost"} ₹${Math.abs(r).toLocaleString("en-IN")}`);
  if (u) bits.push(`open positions are ${u > 0 ? "up" : "down"} ₹${Math.abs(u).toLocaleString("en-IN")}`);
  if (bits.length) { const s = bits.join("; "); parts.push(s[0].toUpperCase() + s.slice(1) + "."); }
  if (both) parts.push("Live and Paper are never added together.");
  return parts.join(" ");
}

// ── HERO_SPLIT_20261120 ── "today" under the big number: one line of labelled figures with
// arrows (Closed ▼ ₹30,062 │ Open ▲ ₹1,38,353 │ From high ▼ ₹7,248), 17 px (15 on a phone),
// instead of a sentence. Labels small caps, arrows and figures in the profit / loss colour,
// "from high" in grey. Each part appears only when it has a value. Week / month keep sentence().
const inrAbs = (v) => `₹${Math.abs(Math.round(v)).toLocaleString("en-IN")}`;
function HeroSplit({ t, both, compact, car = false }) {   // ── CAR_SCREEN_20261223 ── car: smaller, so the three figures share a line
  const size = car ? 13 : compact ? 15 : 17;
  const lab = { fontSize: Math.round(size * 0.55), letterSpacing: "0.14em", textTransform: "uppercase", color: C.muted, fontWeight: 600 };
  const arrow = { fontSize: Math.round(size * 0.75) };
  const r = Math.round(t.realised || 0), u = Math.round(t.unrealised || 0);
  const parts = [];
  if (r) parts.push({ id: "closed", k: "Closed", up: r > 0, v: inrAbs(r), title: `Closed trades ${r > 0 ? "made" : "lost"} ${inrAbs(r)}` });
  if (u) parts.push({ id: "open", k: "Open", up: u > 0, v: inrAbs(u), title: `Open positions are ${u > 0 ? "up" : "down"} ${inrAbs(u)}` });
  if (t.peak != null) {
    const off = (t.peak ?? 0) - (t.gross ?? 0);
    parts.push(off > 0.5 ? { id: "high", k: "From high", grey: true, v: inrAbs(off), title: `${inrAbs(off)} below today's high` }
                         : { id: "high", k: "At today's high", grey: true, v: null, title: "At today's high" });
  }
  if (!parts.length && !both) return null;
  return (
    <div data-testid="calm-hero-sentence" style={{ display: "flex", flexDirection: "column", gap: SP.xs, color: C.sub }}>
      {parts.length > 0 && (
        // every part carries a left divider; the wrapper is pulled left by one divider's width and the
        // outer box clips it, so the part that starts a line (first, or after a wrap) shows none
        <div style={{ overflow: "hidden" }}>
        <div data-testid="calm-hero-split" style={{ display: "flex", flexWrap: "wrap", alignItems: "baseline", rowGap: SP.xs, marginLeft: -(2 * SP.md - 3),
          fontSize: size, lineHeight: `${size + 8}px` }}>
          {parts.map((p) => {
            const col = p.grey ? C.muted : p.up ? C.up : C.down;
            return (
              <span key={p.id} data-part={p.id} title={p.title} style={{ display: "inline-flex", alignItems: "baseline", gap: 5, whiteSpace: "nowrap",
                marginLeft: SP.md - 2, paddingLeft: SP.md - 2, borderLeft: `1px solid ${C.line}` }}>
                <span style={lab}>{p.k}</span>
                {p.v != null && <span aria-hidden="true" style={{ ...arrow, color: col }}>{p.grey || !p.up ? "▼" : "▲"}</span>}
                {p.v != null && <b style={{ fontWeight: 700, ...T.num, color: p.grey ? C.sub : col }}>{p.v}</b>}
              </span>
            );
          })}
        </div>
        </div>
      )}
      {both && !car && <span style={{ ...T.meta, color: C.muted }}>Live and Paper are never added together.</span>}
    </div>
  );
}

// ── INDEX_PATH_20261117 ── NIFTY / BANKNIFTY / SENSEX boxes: price, % from yesterday's
// close. Tapping one draws it behind the MTM line (remembered).
export const INDEX_COLOR = { NIFTY: "#5FA8D3", BANKNIFTY: "#D9A441", SENSEX: "#C678DD" };   // ── SENSEX_TICKER_20261230 ── ui-ok: a line of its own on the chart, neither profit, loss nor one of the machines
const OVERLAY_KEY = "scalp.dashboard.indexOverlay";
const fmtPx = (v) => v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// ── TICKERS_UNDER_20261120 ── under: the desktop traded hero puts the chips under the Today /
// This week / This month cards, side by side, without the dash or the mini line, and with the
// cards' 16 px inner padding so their text lines up with the cards' (the chart's footer still
// names the dashed index; the selected chip is filled, no accent outline — DASH_TIDY_20261126)
// ── SENSEX_TICKER_20261230 ── (TD-429) with the Sensex there are three: equal boxes on one row at every width, the name over its price, where pills of
// one line would break into two and one. On a phone the % has a line of its own; the Fleet page's boxes are as wide as the widest needs.
export function IndexChips({ market, on, toggle, compact, start = false, under = false, dense = false }) {   // ── FLEET_DASH_LAYOUT_20261218 ── dense: the Fleet page's one-row top (smaller boxes, no swatch)
  //   // ── FLEET_HERO_20261218 ── exported: the Fleet page's top uses the same tickers   // ── INDEX_LEFT_20261118 ── start: the pre-open hero
  const known = INDEX_KEYS.filter((k) => market?.[k]?.ltp != null), phone = compact && !dense, swatch = !under && !dense;
  return (
    <div role="group" aria-label="Show an index on the chart" data-testid="calm-index-chips" data-place={under ? "under" : undefined}
      style={{ display: "grid", gridTemplateColumns: dense ? `repeat(${known.length}, 1fr)` : `repeat(${known.length}, minmax(0, ${phone ? "1fr" : "190px"}))`, gap: dense ? 6 : SP.sm, minWidth: 0, maxWidth: "100%" }}>
      {known.map((k) => {
        const m = market[k];
        const chg = m.prev ? ((m.ltp - m.prev) / m.prev) * 100 : null;
        const up = chg == null || chg >= 0;
        const sel = on.includes(k);
        return (
          <button key={k} type="button" aria-pressed={sel} data-index={k} onClick={() => toggle(k)}
            title={sel ? `Hide ${k} from the chart` : `Draw ${k}'s move behind your MTM line`}
            style={{ display: "grid", gridTemplateColumns: phone ? "auto" : "auto auto", justifyContent: "start", alignItems: "baseline", alignContent: "center", columnGap: 6, minWidth: 0, minHeight: phone ? 44 : 36, cursor: "pointer", font: "inherit", textAlign: "left", whiteSpace: "nowrap",
              ...T.meta, fontSize: dense ? 12.5 : 13, lineHeight: "17px", color: C.ink, borderRadius: RADIUS.inner, padding: phone ? "6px 8px" : dense ? `3px ${SP.sm + 2}px` : "6px 10px",
              background: sel ? C.surface : "transparent", border: `1px solid ${dense && sel ? INDEX_COLOR[k] : C.line}` }}>   {/* ── SELECT_ACCENT_20261117 ──   ── DASH_TIDY_20261126 ── selected = filled, no accent outline */}
            <span style={{ gridColumn: "1 / -1", display: "flex", alignItems: "center", gap: phone ? 4 : 6, minWidth: 0, fontSize: dense ? 11 : 12, color: C.muted }}>
              {swatch && <span aria-hidden="true" style={{ width: phone ? 9 : 14, flexShrink: 0, borderTop: `2px dashed ${sel ? INDEX_COLOR[k] : C.muted}` }} />}
              <b style={{ fontWeight: 600 }}>{k}</b>
            </span>
            <span style={{ ...T.num, fontWeight: 600 }}>{fmtPx(m.ltp)}</span>
            {chg != null && <span style={{ ...T.num, fontWeight: 600, color: up ? C.up : C.down }}>{chg >= 0 ? "+" : "−"}{Math.abs(chg).toFixed(2)}%</span>}
          </button>
        );
      })}
    </div>
  );
}

// ── READY_PANEL_20261118 ── nothing traded yet today: this week's and this month's net still
// show (Live when it has trades this month, else Paper; never added together)
function PeriodChips({ totals, compact }) {
  const book = ["LIVE", "PAPER"].find((b) => (totals?.[b]?.month_trades || 0) > 0 || (totals?.[b]?.week_trades || 0) > 0);
  if (!book) return null;
  const t = totals[book];
  return (
    <div data-testid="calm-period-chips" data-book={book} style={{ display: "flex", gap: SP.sm, flexWrap: "wrap" }}>
      {[["week", "This week"], ["month", "This month"]].map(([id, label]) => {
        const v = value(t, id);
        return (
          <div key={id} data-period={id} title={closedSince(t[id + "_trades"], t[id + "_from"])}
            style={{ minWidth: compact ? 0 : 150, flex: compact ? 1 : "0 0 auto", border: `1px solid ${C.line}`, borderRadius: RADIUS.inner, padding: `${SP.sm}px ${SP.lg}px` }}>
            <span style={{ display: "block", ...T.meta, color: C.muted }}>{label} · {BOOK_NAME[book]}</span>
            <span style={{ display: "block", ...T.body, fontWeight: 600, ...T.num, color: tone(v) }}>{fmtInr(v)}{t[id + "_approx"] ? " ≈" : ""}</span>
          </div>
        );
      })}
    </div>
  );
}

function LiveTag() {
  return <span style={{ ...T.meta, fontWeight: 600, letterSpacing: "0.06em", color: C.ink, border: `1px solid ${C.ink}`, borderRadius: 4, padding: `0 ${SP.xs}px` }}>LIVE</span>;
}

export default function CalmHero({ wait = null, totals, paths, nowMin, armed = 0, carried = 0, compact = false, car = false, dateLine, market = null, aside = null }) {   // ── CAR_SCREEN_20261223 ── car: compact, and tighter still
    // ── READY_PANEL_20261118 ── aside      ── UI_SAY_IT_20261225 ── wait: "loading" | "error" while no figures have been read yet: a dash, never ₹0
  const traded = ["LIVE", "PAPER"].filter((b) => totals?.[b]?.rows > 0);
  const [period, setPeriod] = useState("today");
  const [pick, setPick] = useState(null);
  const [on, setOn] = useState(() => { try { const v = JSON.parse(localStorage.getItem(OVERLAY_KEY) || '["NIFTY"]'); return Array.isArray(v) ? v : ["NIFTY"]; } catch { return ["NIFTY"]; } });
  // ── HERO_FIT_20261120 ── the chart's plot is as tall as the left column (MTM, closed / open line,
  // tickers), so the tickers' bottom sits level with the chart's baseline. Only when the two columns
  // are side by side on desktop; otherwise (phone, narrow window, the Ready panel beside it) 268 px.
  const leftRef = useRef(null), rightRef = useRef(null);
  const [fitH, setFitH] = useState(null);
  // ── HERO_FIT2_20261120 ── the Dashboard always passes the Ready panel as `aside`, even when it draws
  // nothing (it returns null outside its hours), so "aside → off" kept the fit off in the real app.
  // Now: off only while the panel actually shows (has height); the plot's height is measured from
  // where the plot really starts, so any gap above it is allowed for.
  useLayoutEffect(() => {
    const l = leftRef.current, r = rightRef.current;
    if (!l || !r || compact) { setFitH(null); return undefined; }
    const measure = () => {
      const L = l.getBoundingClientRect(), R = r.getBoundingClientRect();
      const side = R.left >= L.right - 1;
      const panel = r.querySelector("[data-hero-aside]");
      const plot = r.querySelector("[data-testid=calm-chart] > div");
      if (!side || !plot || (panel && panel.getBoundingClientRect().height > 0)) { setFitH(null); return; }
      setFitH(Math.max(180, Math.min(360, Math.round(L.bottom - plot.getBoundingClientRect().top))));
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(l); ro.observe(r);
    return () => ro.disconnect();
  }, [compact, traded.length > 0]);   // the refs exist only in the traded hero; ResizeObserver handles the rest (panel shown / hidden too)
  const toggle = (k) => setOn((o) => { const n = o.includes(k) ? o.filter((x) => x !== k) : [...o, k]; try { localStorage.setItem(OVERLAY_KEY, JSON.stringify(n)); } catch {} return n; });
  const overlays = on.filter((k) => market?.[k]?.prev && (market[k].path || []).length > 1)
    .map((k) => ({ key: k, label: k, color: INDEX_COLOR[k], prev: market[k].prev, path: market[k].path }));
  const chips = market ? <IndexChips market={market} on={on} toggle={toggle} compact={compact} /> : null;
  const heroBook = traded.includes(pick) ? pick : traded[0] || null;
  const other = traded.find((b) => b !== heroBook) || null;
  const both = !!other;
  const t = heroBook ? totals[heroBook] : null;
  const big = t ? value(t, period) : 0;

  const lines = traded.map((b) => ({
    key: b, label: BOOK_NAME[b], path: paths?.[b] || [], primary: b === heroBook,
    color: b === heroBook ? tone(totals[b].gross) : C.muted, dash: b !== heroBook,
  }));

  // ── HERO_FIT_20261120 ── desktop: the MTM at 80 px (phone keeps T.heroSm)
  const bigStyle = compact ? T.heroSm : { ...T.hero, fontSize: 80, lineHeight: "84px" };
  // ── WEEK_ON_DATELINE_20261120 ── the Today / This week / This month cards are gone: the big number
  // already is today, and Week / Month sit on the date line as text. Clicking one shows that period's
  // net in the big number (accent underline); clicking it again goes back to today.
  const dl = (links) => (typeof dateLine === "function" ? dateLine(links) : dateLine);
  const periodLinks = t ? (
    <span data-testid="calm-period-links" style={{ display: "inline-flex", alignItems: "baseline", gap: compact && !car ? `9px ${SP.sm}px` /* ── UI_CHECK2_20261228 ── a lakh in both fits 360 px; 9 = the two tap areas, should it break */ : `0 ${SP.md}px`, whiteSpace: "nowrap", flexWrap: compact ? "wrap" : undefined }}>
      {!compact && <span aria-hidden="true">·</span>}
      {[...(period === "today" ? [] : [["today", "Today"]]), ["week", "Week"], ["month", "Month"]].map(([id, label]) => {   /* ── UI_CHECK_20261228 ── (DEF-357) today, with its figure, while a period is shown */
        const on = period === id, v = value(t, id);
        const finger = compact && !car, bare = finger && id === "today";   // ── UI_CHECK2_20261228 ── (DEF-375) on a phone the way back without its figure: with it the line broke in two
        return (
          <button key={id} type="button" data-period={id} aria-pressed={on} onClick={() => setPeriod(on ? "today" : id)}
            title={on || id === "today" ? "Back to today" : `Show ${label.toLowerCase()}'s net in the big number`}
            style={{ background: "transparent", border: 0, borderRadius: 0, padding: finger ? "3px 0 12px" : 0, margin: finger ? "-3px 0 -6px" : 0,   /* ── UI_CHECK2_20261228 ── room for a finger, mostly below: 3 px above it the Stop button begins */
              font: "inherit", cursor: "pointer", color: on ? C.ink : C.muted }}>
            <span style={{ display: "inline-block", borderBottom: `2px solid ${on ? C.accent : "transparent"}`, paddingBottom: 1 }}>
              {label}{!bare && <> <b style={{ fontWeight: 600, ...T.num, color: tone(v) }}>{fmtInr(v)}</b></>}
            </span>
          </button>
        );
      })}
    </span>
  ) : null;
  // ── WEEK_ON_DATELINE_20261120 ── (the Today / This week / This month tabs were here)

  if (!heroBook) {
    return (
      <section aria-label="Today" data-testid="calm-hero" data-book="none" style={{ display: "flex", flexDirection: compact ? "column" : "row", flexWrap: "wrap", alignItems: "flex-start", gap: car ? SP.sm : compact ? SP.lg : SP.xxxl }}>
        <div style={{ flex: compact ? "1 1 auto" : "1 1 460px", minWidth: 0, display: "flex", flexDirection: "column", gap: car ? SP.sm : SP.lg }}>   {/* ── READY_PANEL_20261118 ── left column; the panel sits beside it */}
        {dl(null)}
        <div data-testid="calm-hero-none" style={{ ...bigStyle, color: C.muted }}>{wait ? "—" : "₹0"}</div>
        <p style={{ margin: 0, ...T.lead, color: C.sub, maxWidth: 520 }}>
          {wait === "loading" ? "Reading today's trades…" : wait ? "Today's trades cannot be read right now. Scalp tries again every five seconds." : "No trades yet today."}{armed ? ` ${armed} strateg${armed === 1 ? "y is" : "ies are"} armed.` : ""}{carried ? ` ${carried} carried position${carried === 1 ? "" : "s"} from earlier sessions.` : ""}
        </p>
        <PeriodChips totals={totals} compact={compact} />
        {market ? <IndexChips market={market} on={on} toggle={toggle} compact={compact} start /> : null}
        {overlays.length > 0 && <CalmChart lines={[]} overlays={overlays} nowMin={nowMin} height={compact ? 120 : 180} compact={compact} />}
        </div>
        {aside}
      </section>
    );
  }

  const left = (
    <div ref={leftRef} style={{ alignSelf: compact ? undefined : "flex-start", flex: compact ? "1 1 auto" : "1 1 460px", minWidth: compact ? 0 : 300, maxWidth: compact ? undefined : 620, display: "flex", flexDirection: "column", gap: car ? SP.sm : compact ? SP.md : SP.lg }}>
      {compact ? dl(periodLinks) : null}   {/* desktop: the date line spans the hero, above both columns */}
      {compact && both && (
        <div role="group" aria-label="Book" style={{ display: "flex", gap: SP.sm }}>
          {traded.map((b) => (
            <button key={b} type="button" aria-pressed={b === heroBook} onClick={() => setPick(b)}
              style={{ flex: 1, minHeight: car ? 34 : 44, textAlign: "left", font: "inherit", cursor: "pointer", borderRadius: RADIUS.inner, padding: car ? `${SP.xs}px ${SP.md}px` : `${SP.sm}px ${SP.md}px`,
                ...(car ? { display: "flex", alignItems: "center", justifyContent: "space-between", gap: SP.sm } : null),   /* ── CAR_SCREEN_20261223 ── name and figure on one line */
                background: b === heroBook ? C.surface : "transparent", border: `1px solid ${b === heroBook ? C.accent : C.line}`, boxShadow: b === heroBook ? `inset 0 0 0 1px ${C.accent}` : "none", color: C.ink }}>   {/* ── SELECT_ACCENT_20261117 ── */}
              <span style={{ display: "block", ...T.meta, color: C.muted }}>{BOOK_NAME[b]}</span>
              <span style={{ ...T.body, fontWeight: 600, color: tone(value(totals[b], period)), ...T.num }}>{fmtInr(value(totals[b], period))}</span>   {/* ── UI_CHECK2_20261228 ── (DEF-377) of the chosen period, as on a computer; was always today's */}
            </button>
          ))}
        </div>
      )}
      <div style={{ display: "flex", alignItems: "flex-end", gap: SP.xxl, flexWrap: "wrap" }}>
        <div>
          <div style={{ display: "flex", alignItems: "center", gap: SP.sm, ...T.meta, color: C.muted }}>
            {heroBook === "LIVE" ? <LiveTag /> : <span>Paper</span>}
            <span>{period === "today" ? "MTM today" : period === "week" ? "this week, net" : "this month, net"}</span>
            {t.approx ? <span title="some legs are priced at their last seen mark">≈</span> : null}
          </div>
          <div data-testid="calm-hero-figure" style={{ ...bigStyle, color: tone(big), whiteSpace: "nowrap" }}>{fmtInr(big)}</div>
        </div>
        {both && !compact && (
          <button type="button" onClick={() => setPick(other)} title={`Make ${BOOK_NAME[other]} the big number`} data-testid="calm-hero-other"
            style={{ background: "transparent", border: 0, padding: `0 0 ${SP.xs}px`, textAlign: "left", cursor: "pointer", font: "inherit", color: C.ink }}>
            <span style={{ display: "block", ...T.meta, color: C.muted }}>{BOOK_NAME[other]}</span>
            <span style={{ ...T.second, color: C.sub }}>{fmtInr(value(totals[other], period))}</span>
          </button>
        )}
      </div>
      {period === "today" ? <HeroSplit t={t} both={both} compact={compact} car={car} />   /* ── HERO_SPLIT_20261120 ── */
        : <p data-testid="calm-hero-sentence" style={{ margin: 0, ...(compact ? T.body : T.lead), color: C.sub, maxWidth: 480 }}>{sentence(heroBook, t, period, both)}</p>}
      {!compact && market ? <IndexChips market={market} on={on} toggle={toggle} under /> : null}   {/* ── TICKERS_UNDER_20261120 ── */}
    </div>
  );

  return (
    <section aria-label="Today" data-testid="calm-hero" data-book={heroBook} style={{ display: "flex", flexDirection: compact ? "column" : "row", flexWrap: "wrap", rowGap: SP.lg, columnGap: compact ? SP.lg : SP.xxxl }}>
      {/* ── WEEK_ON_DATELINE_20261120 ── full width on desktop, so "closes in …  · Week … Month …  Broker check …" fits one line */}
      {!compact && <div style={{ flexBasis: "100%", minWidth: 0 }}>{dl(periodLinks)}</div>}
      {left}
      <div ref={rightRef} style={{ flex: compact ? "1 1 auto" : "999 1 480px", minWidth: 0, display: "flex", flexDirection: "column", justifyContent: aside ? "flex-start" : "flex-end", gap: SP.md }}>
        {aside ? <div data-hero-aside="" style={{ display: "flex" }}>{aside}</div> : null}   {/* ── READY_HERO_FIT_20261119 ── row wrapper: the panel's flex size is a width, not a height */}
        {compact ? chips : null}   {/* ── TICKERS_UNDER_20261120 ── desktop: under the period cards; the chart takes their old row (220 → 268 px) */}
        {aside && !lines.some((l) => l.path.length > 1) && !overlays.length ? null : <CalmChart lines={lines} overlays={overlays} nowMin={nowMin} height={compact ? 120 : (fitH || 268)} compact={compact} />}
      </div>
    </section>
  );
}
