// frontend/src/components/panel/StrategyPanel.jsx — ── UI_ONE_LOOK_20261225 ── (TD-360, findings 10, 16, 29 and 34)
// One panel for every strategy: it draws a model (models.js) and knows no strategy. From top to bottom: what it is and its P&L, what needs
// saying, a few facts, the progress bar, the legs in words, the buttons (children), a fold for the admin. Without a trade it is one line.
import { memo, useState } from "react";
import BrokerChip from "../BrokerChip";
import { ModeTag, Money, Notice, cardStyle } from "../kit/ui";
import { fmtPrice } from "../kit/format";
import { colors } from "../../tokens";
import { listWords } from "./words";
import { count } from "./parts";

const NUM = { fontVariantNumeric: "tabular-nums" };
const SMALL = { fontSize: 13, lineHeight: "19px", color: colors.text.tertiary };
const TONE = { good: colors.profit, bad: colors.loss };
const EASE = "width .4s ease, left .4s ease";

/** name, LIVE / PAPER / off, the account it trades in, one short text; the P&L (and what else there is) at the right end */
function Head({ id, idText, name, accent, mode, text, pnl, showPnl, pnlWord, phone, end }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: "4px 10px", flexWrap: "wrap" }}>
      <span aria-hidden="true" style={{ width: 9, height: 9, borderRadius: 5, background: accent || colors.border.light, flexShrink: 0 }} />
      <h3 style={{ margin: 0, fontSize: phone ? 17 : 19, fontWeight: 700, lineHeight: 1.35, color: colors.text.primary }}>{name}</h3>
      {idText && <span style={{ fontSize: 13, color: colors.text.muted, whiteSpace: "nowrap" }}>{idText}</span>}
      {mode === "OFF" ? <span data-mode="OFF" style={{ fontSize: 11, fontWeight: 700, letterSpacing: "0.06em", color: colors.text.muted }}>OFF</span> : <ModeTag mode={mode} />}
      <BrokerChip strategyId={id} />
      {text && <span data-testid="panel-text" style={{ ...SMALL, minWidth: 0 }}>{text}</span>}
      {(showPnl || end) && (
        <span style={{ marginLeft: "auto", display: "inline-flex", alignItems: "center", gap: 12, flexWrap: "wrap", justifyContent: "flex-end" }}>
          {showPnl && (
            <span style={{ display: "inline-flex", alignItems: "baseline", gap: 8, flexWrap: "wrap", justifyContent: "flex-end" }}>
              {pnlWord && <span data-testid="panel-pnl-word" style={{ fontSize: 12, color: colors.text.muted }}>{pnlWord}</span>}
              <Money v={pnl} data-testid="panel-pnl" style={{ fontSize: phone ? 20 : 24, fontWeight: 700, lineHeight: 1.25 }} />
            </span>
          )}
          {end}
        </span>
      )}
    </div>
  );
}

/** What needs saying: a box for what needs the user, one quiet line for the rest. */
function Notes({ notes }) {
  if (!notes.length) return null;
  return (
    <div data-testid="panel-notes" style={{ display: "flex", flexDirection: "column", gap: 8, marginTop: 12 }}>
      {notes.map((n) => (n.tone === "quiet"
        ? <div key={n.title} data-note="quiet" style={SMALL}>{n.title}{n.text ? ` ${n.text}` : ""}</div>
        : <Notice key={n.title} data-note={n.tone} tone={n.tone === "red" ? "bad" : "warn"} title={n.title} text={n.text} style={{ padding: "8px 14px", borderRadius: 10 }} />))}
    </div>
  );
}

/** The trade progress bar of Velvet and Timberwolf. The kit's look; it moves softly, keeps its height without a price, and can run from a stop to a profit. */
function Bar({ b }) {
  const c = b.tone === "good" ? colors.profit : colors.loss, two = b.zero !== undefined;
  return (
    <div data-bar={b.key} data-progress={b.pct === null ? "" : Math.round(b.pct)} style={{ ...NUM, minWidth: 0 }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, fontSize: 13, lineHeight: "18px", minHeight: 18, marginBottom: 5 }}>
        <span style={{ minWidth: 0, color: two ? colors.loss : colors.text.tertiary, fontWeight: two ? 600 : 400 }}>{two ? b.start : b.left}</span>
        <span style={{ whiteSpace: "nowrap", fontWeight: 600, color: two || b.key === "premium" ? colors.profit : c }}>{b.end}</span>
      </div>
      <div style={{ position: "relative", height: 10, borderRadius: 5, background: colors.bg.tertiary, overflow: "hidden" }}>
        <div style={{ position: "absolute", top: 0, bottom: 0, left: `${b.from || 0}%`, width: `${b.pct || 0}%`, borderRadius: two ? 0 : 5, background: c, transition: EASE }} />
        {two && <div style={{ position: "absolute", top: 0, bottom: 0, left: `${b.zero}%`, width: 2, marginLeft: -1, background: colors.text.tertiary }} />}
      </div>
      <div style={{ fontSize: 13, lineHeight: "18px", minHeight: 18, marginTop: 5, color: colors.text.secondary }}>{b.note}</div>
    </div>
  );
}

/** the same bar for one leg: "Way to the stop" */
function Way({ l, width }) {
  if (l.way === null) return <span style={{ color: l.wayBad ? colors.loss : colors.text.muted, fontWeight: l.wayBad ? 600 : 400 }}>{l.wayNote}</span>;
  return (
    <span data-progress={Math.round(l.way)} style={{ display: "inline-flex", alignItems: "center", justifyContent: "flex-end", gap: 8, width: "100%", maxWidth: width, ...NUM }}>
      <span style={{ flex: "1 1 auto", minWidth: 24, height: 6, borderRadius: 3, background: colors.bg.tertiary, overflow: "hidden" }}>
        <span style={{ display: "block", height: "100%", width: `${l.way}%`, borderRadius: 3, background: colors.loss, transition: EASE }} /></span>
      <span style={{ minWidth: 34, textAlign: "right", color: l.wayBad ? colors.loss : undefined, fontWeight: l.wayBad ? 700 : undefined }}>{Math.round(l.way)}%</span>
    </span>
  );
}

/** the trailing stop of a repair leg: where the price stands between the stop and the best price so far */
function Trail({ t }) {
  return (
    <div data-testid="panel-trail" data-on={t.on ? "1" : "0"} style={{ display: "flex", alignItems: "center", gap: "3px 14px", flexWrap: "wrap", ...NUM, fontSize: 13, lineHeight: "18px", color: colors.text.tertiary }}>
      <span style={{ fontWeight: 600, color: t.on ? colors.text.primary : colors.text.tertiary }}>{t.title}</span>
      <span style={{ position: "relative", flex: "0 1 140px", minWidth: 60, height: 6, borderRadius: 3, background: colors.bg.tertiary }}>
        {t.pos !== null && <span style={{ position: "absolute", top: -3, left: `${t.pos * 100}%`, width: 3, height: 12, marginLeft: -1, borderRadius: 2, background: t.on ? colors.profit : colors.text.tertiary, transition: "left .4s ease" }} />}</span>
      {t.gap && <span style={{ color: colors.text.secondary }}>{t.gap}</span>}<span>{t.level}</span><span>{t.high}</span><span>{t.rule}</span>
    </div>
  );
}

const under = (l, lots) => [!l.done && l.lots !== null && lots !== null && l.lots !== lots && count(l.lots, "lot"), l.old && `price from ${l.old}`, l.waits && l.ended, ...l.tags].filter(Boolean).join(", ");
const same = (a, b) => Object.keys(a).every((k) => a[k] === b[k] || (typeof a[k] === "object" && JSON.stringify(a[k]) === JSON.stringify(b[k])));
const sameRow = (a, b) => a.stops === b.stops && a.lots === b.lots && a.expiry === b.expiry && same(a.l, b.l);
const line = `1px solid ${colors.border.dark}`, cell = { padding: "10px 0 10px 12px", borderBottom: line, fontSize: 14, lineHeight: "18px", verticalAlign: "top" }, right = { textAlign: "right", ...NUM, whiteSpace: "nowrap" };

const LegRow = memo(function LegRow({ l, stops, lots }) {
  const more = under(l, lots), dim = l.done || l.sim ? { opacity: 0.62 } : null, end = l.trail ? { borderBottom: 0, paddingBottom: 4 } : null;
  return (
    <>
      <tr data-testid="panel-leg" data-state={l.done ? "closed" : l.open ? "open" : "waiting"} style={dim}>
        <td style={{ ...cell, ...end, paddingLeft: 0, color: colors.text.primary }}>{l.name}{l.done && <span style={{ color: colors.text.tertiary }}>, {l.ended}</span>}{more && <div style={{ fontSize: 12, lineHeight: "17px", color: colors.text.tertiary }}>{more}</div>}</td>
        <td style={{ ...cell, ...end, color: colors.text.tertiary, whiteSpace: "nowrap" }}>{l.expiry}</td>
        <td style={{ ...cell, ...end, ...right }}>{l.entry === null ? "" : fmtPrice(l.entry)}</td>
        <td style={{ ...cell, ...end, ...right, color: l.old ? colors.text.tertiary : undefined }}>{l.open ? fmtPrice(l.now) : ""}</td>
        {stops && <td style={{ ...cell, ...end, ...right, whiteSpace: "normal" }}>{l.stopText}</td>}
        {stops && <td style={{ ...cell, ...end, textAlign: "right" }}>{l.open && <Way l={l} width={156} />}</td>}
        <td style={{ ...cell, ...end, ...right }}>{l.waits || (l.done && l.pnl === null) ? "" : <Money v={l.pnl} />}</td>
      </tr>
      {l.trail && <tr><td colSpan={stops ? 7 : 5} style={{ ...cell, paddingLeft: 0, paddingTop: 0 }}><Trail t={l.trail} /></td></tr>}
    </>
  );
}, sameRow);

/** on the phone a leg is two lines, not a row of a table */
const LegLines = memo(function LegLines({ l, stops, lots, expiry }) {
  const more = under(l, lots);
  return (
    <div data-testid="panel-leg" data-state={l.done ? "closed" : l.open ? "open" : "waiting"} style={{ borderTop: line, padding: "9px 0", fontSize: 14, lineHeight: "20px", ...NUM, opacity: l.done || l.sim ? 0.62 : 1 }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12 }}><span style={{ color: colors.text.primary }}>{l.name}</span>{l.waits || (l.done && l.pnl === null) ? null : <Money v={l.pnl} />}</div>
      <div style={{ ...SMALL, display: "flex", alignItems: "center", justifyContent: "space-between", gap: "2px 12px", flexWrap: "wrap" }}>
        <span>{expiry ? `${l.expiry} · ` : ""}{l.done ? `${l.entry === null ? "" : `${fmtPrice(l.entry)}, `}${l.ended}` : l.waits ? "" : `${fmtPrice(l.entry)} → ${fmtPrice(l.now)}${stops && l.stopText ? `, stop ${l.stopText}` : ""}`}</span>
        {stops && l.open && (l.way !== null || l.wayNote) && <span style={{ marginLeft: "auto", flex: l.way === null ? "0 1 auto" : "0 0 104px" }}><Way l={l} width={104} /></span>}
      </div>
      {more && <div style={{ fontSize: 12, lineHeight: "17px", color: colors.text.tertiary }}>{more}</div>}
      {l.trail && <div style={{ marginTop: 4 }}><Trail t={l.trail} /></div>}
    </div>
  );
}, sameRow);

/** bars: the stop has a bar of its own above, so the legs do not say it again */
function Legs({ legs, lots, phone, bars = [] }) {
  if (!legs.length) return null;
  const stops = !bars.some((b) => b.key === "stop") && legs.some((l) => l.open && (l.stopText || l.way !== null || l.wayBad)), days = new Set(legs.map((l) => l.expiry));   // a column nobody would fill is not drawn
  if (phone) return <div data-testid="panel-legs" style={{ marginTop: 6 }}>{legs.map((l) => <LegLines key={l.key} l={l} stops={stops} lots={lots} expiry={days.size > 1} />)}</div>;
  const heads = [["Leg", stops ? "31%" : "36%"], ["Expiry", stops ? "9%" : "16%"], ["Entry", stops ? "11%" : "16%"], ["Now", stops ? "11%" : "16%"], ...(stops ? [["Stop", "13%"], ["Way to the stop", "14%"]] : []), ["P&L", stops ? "11%" : "16%"]];
  return (
    <table data-testid="panel-legs" style={{ width: "100%", borderCollapse: "collapse", tableLayout: "fixed", marginTop: 4, color: colors.text.primary }}>
      <colgroup>{heads.map(([h, w]) => <col key={h} style={{ width: w }} />)}</colgroup>
      <thead><tr>{heads.map(([h], i) => <th key={h} style={{ padding: i ? "8px 0 8px 12px" : "8px 0", borderBottom: line, fontSize: 12, lineHeight: "16px", fontWeight: 600, color: colors.text.tertiary, textAlign: i > 1 ? "right" : "left", verticalAlign: "bottom" }}>{h}</th>)}</tr></thead>
      <tbody>{legs.map((l) => <LegRow key={l.key} l={l} stops={stops} lots={lots} />)}</tbody>
    </table>
  );
}

function Fold({ label, line: rule, children }) {
  const [open, setOpen] = useState(false);
  return (
    <div data-testid="panel-details" style={{ marginTop: rule ? 12 : 4, borderTop: rule ? line : 0, paddingTop: rule ? 8 : 0 }}>
      <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)} style={{ font: "inherit", fontSize: 13, fontWeight: 600, lineHeight: "20px", minHeight: 28, padding: "0 6px 0 0", border: 0, background: "transparent", color: colors.text.tertiary, cursor: "pointer" }}>
        <span aria-hidden="true" style={{ display: "inline-block", width: 14, transform: open ? "rotate(90deg)" : "none", transition: "transform .15s ease" }}>›</span>{label}</button>
      {open && children}
    </div>
  );
}

/** m: a model of models.js, or null while nothing has been read (then `wait` says which: still loading, or it cannot be read).
 *  end: a button for the end of the first line; extra: what stands under the details; children: the buttons. */
export default function StrategyPanel({ id, idText, name, accent, mode, m, wait, phone, end, extra, children }) {
  const open = !!m?.open, ends = m && !open && m.legs.length > 0, sum = open && m.legs.length > 0;
  const days = m ? new Set(m.legs.map((l) => l.expiry).filter(Boolean)) : new Set(), size = open ? [m.kind, m.lots ? count(m.lots, "lot") : m.qty ? `quantity ${m.qty}` : "", phone && days.size === 1 ? [...days][0] : ""].filter(Boolean).join(" · ") : "";
  const watching = (m?.watching || []).map((w) => `${w.name}${w.now === null ? "" : ` at ${fmtPrice(w.now)}`}`);
  return (
    <section data-testid="strategy-panel" data-strategy={id} data-open={open ? "1" : "0"} style={{ ...(open ? { ...cardStyle, padding: phone ? 14 : "18px 20px 16px" } : { padding: "2px 0" }), color: colors.text.primary, minWidth: 0, fontFamily: "var(--c-font-ui)" }}>
      <Head id={id} idText={idText} name={name} accent={accent} mode={m?.book || m?.mode || mode} phone={phone} text={m ? (open ? size : m.waiting) : wait} pnl={m?.pnl ?? null} showPnl={open || (m && m.pnl !== null)} pnlWord={m?.pnlWord} end={end} />
      {m && <Notes notes={m.notes} />}
      {open && (m.facts.length > 0 || sum) && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: phone ? "8px 20px" : "8px 34px", margin: "12px 0" }}>
          {m.facts.map(([k, v, tone]) => (
            <div key={k} style={{ fontSize: 13, lineHeight: "18px", minWidth: 0 }}><span style={{ color: colors.text.tertiary }}>{k}</span>
              <div style={{ fontSize: 14, lineHeight: "20px", fontWeight: 600, ...NUM, color: TONE[tone] || colors.text.primary }}>{v}</div></div>
          ))}
          {sum && <span style={{ marginLeft: "auto", fontSize: 12, lineHeight: "18px", color: colors.text.muted }}>before charges</span>}
        </div>
      )}
      {open && m.bars.length > 0 && (
        <div data-testid="progress" style={{ display: "grid", gridTemplateColumns: phone || m.bars.length < 2 ? "minmax(0, 1fr)" : "minmax(0, 1fr) minmax(0, 1fr)", gap: phone ? 14 : "14px 28px", margin: "4px 0 12px" }}>
          {m.bars.map((b, i) => <div key={b.key} style={{ minWidth: 0, gridColumn: !phone && m.bars.length === 3 && i === 0 ? "1 / -1" : undefined }}><Bar b={b} /></div>)}
        </div>
      )}
      {open && <Legs legs={m.legs} lots={m.lots} phone={phone} bars={m.bars} />}
      {watching.length > 0 && <div data-testid="panel-watching" style={{ ...SMALL, ...NUM, marginTop: open ? 12 : 8 }}>{open ? "Also watching" : "Watching"} {listWords(watching)}</div>}
      {children}
      {(m?.details.length > 0 || ends || (m && extra)) && (
        <Fold label={m.details.length ? "Details" : "Legs of the last trade"} line={open}>
          {ends && <Legs legs={m.legs} lots={m.lots} phone={phone} />}
          {m.details.length > 0 && (
            <dl style={{ margin: "6px 0 0", display: "grid", gridTemplateColumns: phone ? "minmax(0, 1fr)" : "minmax(110px, max-content) minmax(0, 1fr)", gap: phone ? "0" : "5px 18px", fontSize: 13, lineHeight: "19px", ...NUM }}>
              {m.details.map(([k, v], i) => [<dt key={`k${i}`} style={{ color: colors.text.tertiary }}>{k}</dt>, <dd key={`v${i}`} style={{ margin: phone ? "0 0 7px" : 0, color: colors.text.secondary, overflowWrap: "anywhere" }}>{v}</dd>])}
            </dl>
          )}
          {extra}
        </Fold>
      )}
    </section>
  );
}
