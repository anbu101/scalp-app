// frontend/src/components/calm/PayoffCard.jsx — ── PAYOFF_20261224 ── (TD-346)
// The last block of the Dashboard: every open position as one payoff chart. The solid line is the P&L if NIFTY
// closes at a level on the nearest expiry, the dashed one the P&L if it moved there now. The red area is a loss.
// Tap or point anywhere: the row above the chart reads the two figures at that level (NIFTY's level now until then).
// Live and Paper have a chart each, never one together. GET /api/fleet/payoff, every 20 s while the card is on
// the screen; nothing is asked for while it is folded, scrolled away or the page is hidden.
import { Component, memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { getApiBase } from "../../api/base";
import { stratName } from "../../strategies/displayNames";
import { META } from "../StrategyHost";
import { bookLabel, fmtInr } from "../fleet/fleetFormat";
import { C, T, SP, RADIUS, tone } from "./calm";
import { booksToShow, breakEvenLabels, isFloor, payoffAt, roundTicks } from "./payoffView";

const POLL_MS = 20000;
const OPEN_KEY = "scalp.dashboard.payoffOpen";   // "0" = folded; absent = open
const level = (v) => Math.round(v).toLocaleString("en-IN");
const hhmm = (ts) => new Date(ts * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata" });
const price = (v) => (v == null ? "—" : v.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 }));

/* true while the element is on (or close to) the screen */
function useOnScreen() {
  const [el, ref] = useState(null);
  const [on, setOn] = useState(typeof IntersectionObserver === "undefined");
  useEffect(() => {
    if (!el || typeof IntersectionObserver === "undefined") return undefined;
    const io = new IntersectionObserver((es) => setOn(es[es.length - 1].isIntersecting), { rootMargin: "150px" });
    io.observe(el);
    return () => io.disconnect();
  }, [el]);
  return [ref, on];
}

function usePayoff(active, legs) {   // legs: a leg opened or closed → ask again at once
  const [s, setS] = useState({ data: null, failed: false });
  useEffect(() => {
    if (!active) return undefined;
    let dead = false, busy = false, t = null;
    const tick = async () => {
      if (busy) return;
      busy = true;
      if (!document.hidden) {
        try {
          const r = await fetch(`${getApiBase()}/api/fleet/payoff`);
          const j = await r.json();
          if (!r.ok || !j.ok) throw new Error();
          if (!dead) setS({ data: j, failed: false });
        } catch { if (!dead) setS((o) => ({ ...o, failed: true })); }
      }
      busy = false;
      if (!dead) t = setTimeout(tick, POLL_MS);
    };
    const back = () => { if (!document.hidden && !busy) { clearTimeout(t); tick(); } };
    tick();
    document.addEventListener("visibilitychange", back);
    return () => { dead = true; clearTimeout(t); document.removeEventListener("visibilitychange", back); };
  }, [active, legs]);
  return s;
}

function LineKey({ dashed = false }) {
  return <span aria-hidden="true" style={{ display: "inline-block", width: 18, borderTop: dashed ? `2px dashed ${C.accent}` : `2.5px solid ${C.ink}`, verticalAlign: "middle", marginRight: SP.sm - 2 }} />;
}

/* the two figures at one NIFTY level; also the chart's legend */
function Readout({ at, spot, curve, picked, onReset, compact }) {   // onReset: a finger picked the level (a mouse just leaves)
  const [exp, now] = payoffAt(curve, at);
  const pct = ((at - spot) / spot) * 100;
  const fig = (label, v, dashed) => (
    <span style={{ whiteSpace: "nowrap" }}>
      <LineKey dashed={dashed} /><span style={{ ...T.meta, color: C.muted }}>{label} </span>
      <b data-payoff-figure={dashed ? "now" : "expiry"} style={{ ...T.num, fontSize: compact ? 17 : 20, fontWeight: 700, color: v == null ? C.muted : tone(Math.round(v)) }}>{v == null ? "—" : fmtInr(v)}</b>
    </span>
  );
  return (
    <div data-testid="payoff-readout" style={{ display: "flex", flexWrap: "wrap", alignItems: "baseline", gap: `${SP.xs}px ${SP.xl}px`, minHeight: compact ? 56 : 28 }}>
      <span style={{ ...T.body, color: C.sub, ...T.num, minWidth: compact ? "100%" : 250 }}>
        NIFTY at <b style={{ color: C.ink }}>{level(at)}</b>{picked ? ` · ${pct < 0 ? "−" : "+"}${Math.abs(pct).toFixed(1)}%` : " · now"}
        {onReset && <button type="button" data-testid="payoff-reset" onClick={onReset}
          style={{ background: "transparent", border: 0, padding: `0 ${SP.sm}px`, minHeight: 28, margin: "-4px 0", font: "inherit", ...T.meta, color: C.accent, cursor: "pointer" }}>Back to now</button>}
      </span>
      {fig("At expiry", exp, false)}
      {fig("Now", now, true)}
    </div>
  );
}

const PayoffChart = memo(function PayoffChart({ book, spot, compact, height }) {
  const { curve } = book;
  const box = useRef(null);
  const [w, setW] = useState(0);
  const [at, setAt] = useState(null);
  const [held, setHeld] = useState(false);   // picked by a finger: it stays until "Back to now"
  const finger = useRef(false);              // the last press was a finger (Safari's click event does not say)
  const reset = () => { setAt(null); setHeld(false); };
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return undefined;
    const measure = () => setW(el.clientWidth);
    measure();
    if (typeof ResizeObserver === "undefined") { window.addEventListener("resize", measure); return () => window.removeEventListener("resize", measure); }
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const { lo, hi, yt } = useMemo(() => {
    let a = 0, b = 0;
    curve.forEach((p) => { a = Math.min(a, p[1], p[2] ?? 0); b = Math.max(b, p[1], p[2] ?? 0); });
    const pad = (b - a || 1000) * 0.06;
    return { lo: a - pad, hi: b + pad, yt: roundTicks(a - pad, b + pad, 5) };
  }, [curve]);
  const money = (v) => (v === 0 ? "₹0" : fmtInr(v));
  const gut = 10 + Math.max(...yt.map((v) => money(v).length)) * (compact ? 6.4 : 7);   // as wide as the longest rupee label
  const top = 22, bottom = 24;   // NIFTY's label above, the levels below
  const x0 = curve[0][0], x1 = curve[curve.length - 1][0], pw = Math.max(10, w - gut), ph = height - top - bottom;
  const X = (v) => gut + ((v - x0) / (x1 - x0)) * pw;
  const Y = (v) => top + (ph * (hi - v)) / (hi - lo);
  const line = (k) => curve.filter((p) => p[k] != null).map((p, i) => `${i ? "L" : "M"}${X(p[0]).toFixed(1)},${Y(p[k]).toFixed(1)}`).join("");
  const loss = `M${X(x0).toFixed(1)},${Y(0).toFixed(1)}${curve.map((p) => `L${X(p[0]).toFixed(1)},${Y(Math.min(0, p[1])).toFixed(1)}`).join("")}L${X(x1).toFixed(1)},${Y(0).toFixed(1)}Z`;
  const xt = roundTicks(x0, x1, compact ? 4 : Math.min(8, Math.max(3, Math.round(pw / 130)))).filter((v) => X(v) >= gut + 14 && X(v) <= gut + pw - 14);
  const shown = at == null ? spot : Math.max(x0, Math.min(x1, at));
  const point = (e) => {
    const r = box.current.getBoundingClientRect();
    const k = (r.width / box.current.clientWidth) || 1;   // the car display zooms the page
    setHeld(finger.current);
    setAt(Math.round(x0 + (((e.clientX - r.left) / k - gut) / pw) * (x1 - x0)));
  };
  const txt = { fontSize: compact ? 10.5 : 11.5, fill: C.muted, fontFamily: "inherit", ...T.num };
  const [exp, now] = payoffAt(curve, shown);
  const spotX = X(spot), marks = breakEvenLabels(book.break_even, curve, (v) => X(v) - gut, pw);

  return (
    <div>
      <Readout at={shown} spot={spot} curve={curve} picked={at != null} onReset={held ? reset : null} compact={compact} />
      <div ref={box} data-testid="payoff-chart" onPointerDown={(e) => { finger.current = e.pointerType !== "mouse"; }} onClick={point} onPointerMove={(e) => { if (e.pointerType === "mouse" || e.buttons) point(e); }}
        onPointerLeave={(e) => { if (e.pointerType === "mouse") reset(); }} onPointerCancel={reset}   // a finger that scrolls the page is not a pick
        style={{ position: "relative", height, marginTop: SP.sm, touchAction: "pan-y", cursor: "crosshair", userSelect: "none", WebkitUserSelect: "none" }}>
        {w > 0 && (
          <svg width={w} height={height} role="img" aria-label={book.summary} style={{ display: "block", overflow: "visible" }}>
            {yt.map((v) => (
              <g key={v}>
                <line x1={gut} x2={gut + pw} y1={Y(v)} y2={Y(v)} stroke={v === 0 ? C.muted : C.line} strokeWidth="1" strokeOpacity={v === 0 ? 1 : 0.6} />
                <text x={gut - 8} y={Y(v) + 4} textAnchor="end" style={txt}>{money(v)}</text>
              </g>
            ))}
            <path data-payoff="loss" d={loss} fill={C.down} fillOpacity="0.16" />
            <line data-payoff="spot" x1={spotX} x2={spotX} y1={top} y2={top + ph} stroke={C.sub} strokeWidth="1" strokeDasharray="2 3" />
            <path data-payoff="now" d={line(2)} fill="none" stroke={C.accent} strokeWidth="2" strokeDasharray="6 4" strokeLinejoin="round" />
            <path data-payoff="expiry" d={line(1)} fill="none" stroke={C.ink} strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round" />
            {marks.map((m) => (
              <g key={m.v} data-payoff-be={Math.round(m.v)}>
                <circle cx={gut + m.x} cy={Y(0)} r="4" fill={C.ink} stroke={C.surface} strokeWidth="2" />
                <text x={gut + m.left} y={Y(0) - 8 - m.row * 14} style={{ ...txt, fill: C.ink, fontWeight: 600, paintOrder: "stroke", stroke: C.surface, strokeWidth: 3 }}>{level(m.v)}</text>
              </g>
            ))}
            {at != null && <line x1={X(shown)} x2={X(shown)} y1={top} y2={top + ph} stroke={C.ink} strokeWidth="1" strokeOpacity="0.55" />}
            {now != null && <circle cx={X(shown)} cy={Y(now)} r="4.5" fill={C.accent} stroke={C.surface} strokeWidth="2" />}
            <circle cx={X(shown)} cy={Y(exp)} r="4.5" fill={C.ink} stroke={C.surface} strokeWidth="2" />
            <text x={Math.max(gut + 38, Math.min(gut + pw - 38, spotX))} y={13} textAnchor="middle" style={{ ...txt, fill: C.sub }}>NIFTY {level(spot)}</text>
            {xt.map((v) => <text key={v} x={X(v)} y={height - 5} textAnchor="middle" style={txt}>{level(v)}</text>)}
          </svg>
        )}
      </div>
    </div>
  );
});

const dayText = (c) => (c.days === 0 ? "today" : `${c.expiry_label} · ${c.days} day${c.days === 1 ? "" : "s"}`);
const qtyText = (q) => (q === 0 ? "0" : `${q < 0 ? "Sold" : "Bought"} ${Math.abs(q).toLocaleString("en-IN")}`);

function Contracts({ rows, isAdminUi, compact }) {
  const who = (c) => c.strategies.map((s) => stratName(s, isAdminUi, META[s]?.name)).join(", ");
  const cell = { padding: `${SP.xs + 2}px ${SP.md}px ${SP.xs + 2}px 0`, borderTop: `1px solid ${C.line}`, textAlign: "left", verticalAlign: "top" };
  const num = { ...cell, textAlign: "right", ...T.num };
  if (compact) {
    return rows.map((c) => (
      <div key={c.symbol} style={{ borderTop: `1px solid ${C.line}`, padding: `${SP.sm}px 0`, ...T.num }}>
        <div style={{ display: "flex", justifyContent: "space-between", gap: SP.sm, color: C.ink }}><b style={{ fontWeight: 600 }}>{c.strike} {c.type}</b><span>{qtyText(c.qty)}</span></div>
        <div style={{ display: "flex", justifyContent: "space-between", gap: SP.sm, ...T.meta, color: C.muted }}><span>{dayText(c)}</span><span>entry {price(c.entry)} · last {price(c.px)}</span></div>
        <div style={{ ...T.meta, color: C.muted }}>{who(c)}</div>
      </div>
    ));
  }
  return (
    <table style={{ borderCollapse: "collapse", width: "100%", maxWidth: 860, ...T.body, fontSize: 13, color: C.sub }}>
      <thead><tr style={{ color: C.muted }}>
        {["Contract", "Expires", "Quantity", "Entry", "Last", "Held by"].map((h, i) => <th key={h} style={{ ...(i > 1 && i < 5 ? num : cell), ...(i === 5 ? { paddingLeft: SP.md } : null), borderTop: 0, fontWeight: 400, ...T.meta }}>{h}</th>)}
      </tr></thead>
      <tbody>{rows.map((c) => (
        <tr key={c.symbol}>
          <td style={{ ...cell, color: C.ink, fontWeight: 600, ...T.num }}>{c.strike} {c.type}</td><td style={cell}>{dayText(c)}</td>
          <td style={num}>{qtyText(c.qty)}</td><td style={num}>{price(c.entry)}</td><td style={num}>{price(c.px)}</td><td style={{ ...cell, paddingLeft: SP.md }}>{who(c)}</td>
        </tr>
      ))}</tbody>
    </table>
  );
}

function Body({ book, spot, isAdminUi, compact, height }) {
  const [list, setList] = useState(false);
  const w = book.worst;
  const notes = [...book.notes, ...(book.not_included?.length ? [`Not included (only NIFTY options are): ${book.not_included.join(", ")}.`] : [])];
  return (
    <>
      <p data-testid="payoff-summary" style={{ margin: 0, ...(compact ? T.body : T.lead), color: C.ink }}>{book.summary || book.error}</p>
      {book.curve.length > 0 && <PayoffChart book={book} spot={spot} compact={compact} height={height} />}
      {w && (
        <div data-testid="payoff-worst" style={{ ...T.body, fontSize: 13, color: C.sub, ...T.num }}>
          {isFloor(book) ? <>Most it can lose at that expiry: <b style={{ color: C.down }}>₹{level(-w.value)}</b></>
            : <>Lowest at that expiry in this range: <b style={{ color: tone(Math.round(w.value)) }}>{fmtInr(w.value)}</b> at {level(w.at)}</>}
        </div>
      )}
      {notes.length > 0 && (
        <ul data-testid="payoff-notes" style={{ margin: 0, padding: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: SP.xs, ...T.body, fontSize: 13, color: C.sub }}>
          {notes.map((n) => (
            <li key={n} style={{ display: "flex", gap: SP.sm, overflowWrap: "anywhere" }}>
              <span aria-hidden="true" style={{ width: 7, height: 7, borderRadius: 4, background: C.warn, flexShrink: 0, marginTop: 7 }} />{n}
            </li>
          ))}
        </ul>
      )}
      {book.contracts.length > 0 && (
        <div>
          <button type="button" aria-expanded={list} data-testid="payoff-legs" onClick={() => setList((o) => !o)}
            style={{ background: "transparent", border: 0, padding: `${SP.xs}px 0`, minHeight: 32, font: "inherit", ...T.body, fontSize: 13, color: C.sub, cursor: "pointer" }}>
            <span aria-hidden="true" style={{ color: C.muted }}>{list ? "▾" : "▸"}</span> Contracts in this chart ({book.contracts.length})
          </button>
          {list && <Contracts rows={book.contracts} isAdminUi={isAdminUi} compact={compact} />}
        </div>
      )}
      <div style={{ ...T.meta, color: C.muted }}>
        Open legs only, from their entry prices, before charges. The dashed line keeps each leg's volatility as it is now.
      </div>
    </>
  );
}

/* A fault while drawing stays inside this card: without this, React would take the whole window off the screen, menu
   and all. The next answer is tried afresh. */
class Guard extends Component {
  constructor(props) { super(props); this.state = { broken: false }; }
  static getDerivedStateFromError() { return { broken: true }; }
  componentDidUpdate(old) { if (this.state.broken && old.data !== this.props.data) this.setState({ broken: false }); }
  render() {
    return this.state.broken ? <div role="status" style={{ ...T.meta, color: C.warn }}>The payoff could not be drawn. Trying again.</div> : this.props.children;
  }
}

export default memo(function PayoffCard({ live = 0, paper = 0, filter = "ALL", isAdminUi = false, compact = false, car = false }) {
  const [open, setOpen] = useState(() => { try { return localStorage.getItem(OPEN_KEY) !== "0"; } catch { return true; } });
  const [pick, setPick] = useState("LIVE");
  const [ref, onScreen] = useOnScreen();
  const books = booksToShow(filter, live, paper);
  const { data, failed } = usePayoff(open && onScreen && books.length > 0, `${live}:${paper}`);
  const flip = useCallback(() => setOpen((o) => { try { localStorage.setItem(OPEN_KEY, o ? "0" : "1"); } catch {} return !o; }), []);
  if (!books.length) return null;
  const shown = books.includes(pick) ? pick : books[0];
  const book = data?.books?.[shown];
  const n = book ? book.counted : shown === "LIVE" ? live : paper;   // what the chart really adds up
  const pill = (sel) => ({ background: sel ? C.surface : "transparent", border: `1px solid ${sel ? C.accent : "transparent"}`, borderRadius: RADIUS.pill,
    padding: `${SP.xs + 2}px ${SP.md + 2}px`, color: sel ? C.ink : C.muted, font: "inherit", fontSize: 13, cursor: "pointer", minHeight: 32 });
  return (
    <section ref={ref} aria-label="Payoff" data-testid="payoff-card" data-book={shown} style={{ minWidth: 0 }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: SP.md, flexWrap: "wrap", marginBottom: open ? (car ? SP.sm : SP.lg) : 0 }}>
        <h2 style={{ margin: 0, ...(compact ? { ...T.title, fontSize: 17 } : T.h2) }}>Payoff</h2>
        <span style={{ ...T.body, fontSize: 13, color: C.muted }}>{bookLabel(shown)}{n > 0 ? ` · ${n} open leg${n === 1 ? "" : "s"}${n > 1 ? " together" : ""}` : ""}</span>
        <div style={{ marginLeft: "auto", display: "flex", gap: SP.xs }}>
          {books.length > 1 && books.map((b) => (
            <button key={b} type="button" aria-pressed={shown === b} data-payoff-book={b} onClick={() => setPick(b)} style={pill(shown === b)}>{bookLabel(b)}</button>
          ))}
          <button type="button" aria-expanded={open} data-testid="payoff-toggle" onClick={flip} style={pill(false)}>{open ? "Hide" : "Show"}</button>
        </div>
      </div>
      {open && (
        <div style={{ background: C.surface, borderRadius: RADIUS.card, padding: compact ? SP.lg : `${SP.xl}px ${SP.xl + 4}px`, display: "flex", flexDirection: "column", gap: SP.md, minHeight: 120 }}>
          {failed && <div role="status" style={{ ...T.meta, color: C.warn }}>{data ? `Not updating: last read at ${hhmm(data.server_ts)}.` : "The payoff could not be read. Trying again."}</div>}
          {book ? <Guard key={shown} data={data}><Body book={book} spot={data.spot} isAdminUi={isAdminUi} compact={compact} height={car ? 200 : compact ? 250 : 320} /></Guard>
            : !failed && <div style={{ ...T.body, color: C.muted }}>{data ? "No open position to show." : "Working out the payoff…"}</div>}
        </div>
      )}
    </section>
  );
});
