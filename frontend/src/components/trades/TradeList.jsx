// frontend/src/components/trades/TradeList.jsx — ── UI_TRADES_20261225 ── (TD-359) the list of whole trades, the same on Trades and Analytics:
// a table on a computer, one card per trade on a narrow window. A press on a trade shows its legs in words. Open trades stand first; fifty
// trades are drawn, "Show 50 more" draws the next fifty, so ten thousand of them stay quick.
// admin (a licence confirmed as admin) also reads stops, targets, reasons in words, ids and the replay.
import React, { useMemo, useState } from "react";
import { colors, alpha } from "../../tokens";
import { stratColor } from "../../strategies/displayNames";
import { Money, Button, cardStyle } from "../kit/ui";
import { count, fmtMoney, fmtPct, fmtPrice, fmtTime, fmtWhen } from "../kit/format";
import { distances, endedWords, expiryName, heldFor, legName, levels, positionName, stopMoved, withPrices } from "./groupTrades";
import { istDay, periodWords } from "./period";
import { Arrow } from "./StrategyPick";

const STEP = 50;
const COLUMNS = [["name", "Strategy"], ["kind", "Position"], ["lots", "Lots", true], ["opened", "Opened"], ["closed", "Closed"], ["ended", "How it ended"], ["charges", "Charges", true], ["pnl", "P&L", true]];
const WORDS = new Set(["name", "kind", "ended"]);   // sorted from A first; every number and time from the largest first
const right = { textAlign: "right", fontVariantNumeric: "tabular-nums" };
const lotsOf = (t) => (t.lots == null ? "—" : `${Number(t.lots.toFixed(2))}${t.times > 1 ? ` × ${t.times}` : ""}`);
/** the P&L column: an open trade before charges with the prices of now, a closed one after its charges; null = not known */
const pnlOf = (t) => (t.open ? t.pnl : t.legs.some((l) => l.gross != null) ? t.net : null);
const groupOf = (t) => (t.open ? 0 : t.counts ? 1 : t.here.legs ? 2 : 3);
const closedLegs = (t) => t.legs.filter((l) => !l.open);
const closedAt = (t) => (!t.open && t.legs.some((l) => l.exitTs) ? t.closedTs : null);   // a row the app's own check closed later has no time of its own

/** a second line under the P&L, only where the figures at the top hold a part of it */
function partOf(t, words) {
  if (t.open) return t.live != null && closedLegs(t).length ? `open legs ${fmtMoney(t.live)}` : "";
  return t.away != null ? `${fmtMoney(t.here.gross - t.here.charges)} of it ${words || "in these dates"}` : t.unpriced && pnlOf(t) === null ? "no closing price" : "";
}

/** what there is to say about a leg beside its prices */
function notesOf(t, l, admin, live) {
  const out = [], moved = stopMoved(t, l), v = levels(l, moved), d = distances(l, l.now, moved), why = l.open ? "Closed" : endedWords(l.reason, admin);
  if (l.late) out.push(`added ${fmtWhen(l.entryTs)}`);
  if (!l.open) out.push(l.gross == null ? "closed without a price" : l.exitTs ? `closed ${fmtWhen(l.exitTs)}` : "closed");
  if (why !== "Closed") out.push(why);
  if (!admin) return out;
  if (l.sl !== null) out.push(`stop ${v.stop}${d.stop ? `, ${d.stop}` : ""}`);
  if (l.tp !== null) out.push(`target ${v.target}${d.target ? `, ${d.target}` : ""}`);
  if (l.open && !l.short && l.sl === null && t.legs.some((x) => x.short)) out.push("protection leg");
  if (live && l.open && l.atBroker) out.push(`order at the broker …${String(l.row.sl_order_id).slice(-4)}${l.row.order_sl ? ` at ${fmtPrice(l.row.order_sl)}` : ""}`);
  return out;
}

/** a sentence whose amounts stay in one piece: a browser may break a line between the + or − and the ₹ */
export const whole = (text) => String(text).split(/([+−≈]*₹[\d,]+)/).map((x, i) => (i % 2 ? <span key={i} style={{ whiteSpace: "nowrap" }}>{x}</span> : x));

/** ── CLOSED_LIKE_TRADES_20261230 ── also unfolds under a closed position on the Dashboard */
export function Legs({ t, admin, live, narrow, words, onReplay }) {
  const sizes = new Set(t.legs.map((l) => l.qty)), shut = closedLegs(t).filter((l) => l.gross != null), dim = { color: colors.text.tertiary };
  const facts = [sizes.size === 1 ? `Qty ${t.legs[0].qty}${t.legs.length > 1 ? " a leg" : ""}` : "", t.open ? `open for ${heldFor(t.openedTs, Date.now() / 1000)}` : closedAt(t) ? `held ${heldFor(t.openedTs, t.closedTs)}` : "",
    shut.length ? `${t.open ? "closed legs " : ""}${fmtMoney(t.gross)} before charges, ${live && t.est ? "≈" : ""}${fmtMoney(t.charges, { sign: false })} charges, ${fmtMoney(t.net)} after` : "",
    t.open && shut.length && t.live != null ? `open legs ${fmtMoney(t.live)} before charges` : ""];
  return (
    <div style={{ fontSize: 13, lineHeight: "19px", color: colors.text.secondary, fontVariantNumeric: "tabular-nums" }}>
      {t.legs.map((l) => {
        const move = l.open && l.now && l.entry ? <span style={dim}> {fmtPct(((l.now - l.entry) / l.entry) * 100, { sign: true })}</span> : null, notes = notesOf(t, l, admin, live);
        const noOrder = admin && live && l.open && l.sl !== null && !l.indexStop && !l.atBroker && l.row.order_known !== false;   // ── UI_CHECK_20261228 ── (DEF-354) nobody could ask: say nothing
        const prices = <span style={{ whiteSpace: "nowrap" }}>{fmtPrice(l.entry)} → {l.open ? (l.now ? <>{fmtPrice(l.now)}{move}</> : "no price yet") : l.exit ? fmtPrice(l.exit) : "—"}</span>;
        const name = <span title={admin ? [l.symbol, l.reason].filter(Boolean).join(" · ") : undefined} style={{ color: colors.text.primary }}>{legName(l)} <span style={dim}>{expiryName(l)}{sizes.size > 1 ? ` · ${l.qty}` : ""}</span></span>;
        const about = <>{notes.join(" · ")}{noOrder && <span style={{ color: colors.warning }}>{notes.length ? " · " : ""}no stop order at the broker</span>}</>;
        return narrow ? (
          <div key={l.id} style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) auto", gap: "2px 12px", padding: "8px 0", borderTop: `1px solid ${colors.border.dark}` }}>
            {name}<Money v={l.gross} />
            <span style={{ gridColumn: "1 / -1", color: colors.text.tertiary }}>{prices}{notes.length || noOrder ? " · " : ""}{about}</span>
          </div>
        ) : (
          <div key={l.id} style={{ display: "grid", gridTemplateColumns: "minmax(180px, 230px) 190px minmax(0, 1fr) auto", gap: 16, padding: "7px 0", borderTop: `1px solid ${colors.border.dark}` }}>
            {name}{prices}<span style={{ color: colors.text.tertiary }}>{about}</span><Money v={l.gross} style={{ textAlign: "right" }} />
          </div>
        );
      })}
      <div style={{ display: "flex", alignItems: "center", gap: "8px 16px", flexWrap: "wrap", padding: "8px 0 2px", borderTop: `1px solid ${colors.border.dark}`, color: colors.text.tertiary, fontSize: 12 }}>
        <span style={{ flex: "1 1 260px", minWidth: 0 }}>{whole(facts.filter(Boolean).join(" · "))}
          {t.away != null && <span style={{ display: "block" }}>{whole(fmtMoney(t.away))} of this closed on a day outside the chosen dates, not counted above</span>}
          {t.open && t.here.legs > 0 && <span style={{ display: "block" }}>{whole(fmtMoney(t.here.gross - t.here.charges))} of the closed legs counts in “Closed{words ? ` ${words}` : ""}”; the trade itself counts once its last leg is closed</span>}
          {admin && t.legs[0].row.group_id && <span style={{ display: "block", color: colors.text.tertiary }}>Group …{String(t.legs[0].row.group_id).slice(-8)}</span>}</span>
        {onReplay && <Button big={narrow} onClick={(e) => { e.stopPropagation(); onReplay(t); }} style={narrow ? null : { minHeight: 28, padding: "0 10px" }}>Replay this trade</Button>}
      </div>
    </div>
  );
}

/** "09:31 to 10:48", "since Mon 16 Nov, 10:30", "12 Nov, 09:31 to 10:48", "Mon 16 Nov, 09:18 to today 09:16" */
export function whenOf(t) {
  if (t.open) return `since ${fmtWhen(t.openedTs)}`;
  if (!closedAt(t)) return fmtWhen(t.openedTs);
  const same = istDay(t.openedTs) === istDay(t.closedTs), today = istDay(t.closedTs) === istDay(Date.now() / 1000);
  return `${fmtWhen(t.openedTs)} to ${same ? fmtTime(t.closedTs) : `${today ? "today " : ""}${fmtWhen(t.closedTs)}`}`;
}
const Name = ({ t, nameOf }) => {
  const n = nameOf(t.sid);
  return <><span aria-hidden="true" style={{ width: 8, height: 8, borderRadius: 4, flexShrink: 0, background: stratColor(t.sid) }} /><span style={{ fontWeight: 600 }}>{n.name}{n.tag && <span style={{ fontWeight: 400, color: colors.text.tertiary, marginLeft: 6, fontSize: 12 }}>{n.tag}</span>}</span></>;
};

/** trades: whole trades of the chosen dates (groupTrades). nameOf(sid) → { name, tag }. fresh: ids of the rows that came in just now. */
export default function TradeList({ trades, prices, period, live, admin, cards, tight, nameOf, fresh, onReplay }) {
  const [sort, setSort] = useState(null), [shown, setShown] = useState(STEP);
  const groups = useMemo(() => {                      // open first, then what counts in these dates; each newest first
    const g = [[], [], [], []];
    for (const t of trades) g[groupOf(t)].push(t);
    for (const i of [1, 2, 3]) g[i].sort((a, b) => (b.closedTs || b.openedTs) - (a.closedTs || a.openedTs));
    return g;
  }, [trades]);
  const [unfolded, setUnfolded] = useState(() => new Set(groups[0].length ? [groups[0][0].id] : []));   // the newest open trade shows its legs at once
  const by = sort?.by;
  const sorted = useMemo(() => {
    if (!by) return groups;
    const val = (t) => { const x = by === "pnl" ? withPrices(t, prices) : t;
      return { name: nameOf(t.sid).name, kind: positionName(t, admin), lots: t.lots, opened: t.openedTs, closed: t.closedTs, ended: t.open ? "" : endedWords(t.reason, admin), charges: t.charges, pnl: pnlOf(x) }[by]; };
    const flip = (WORDS.has(by) ? 1 : -1) * (sort.back ? -1 : 1);
    return groups.map((g) => g.map((t) => [val(t), t]).sort(([a], [b]) => (a == null || b == null ? (a == null) - (b == null) : flip * (WORDS.has(by) ? a.localeCompare(b) : a - b))).map(([, t]) => t));
  }, [groups, by, sort?.back, admin, nameOf, by === "pnl" ? prices : null]);
  const press = (k) => { setShown(STEP); setSort((p) => (p?.by !== k ? { by: k } : p.back ? null : { by: k, back: true })); };
  const flip = (id) => setUnfolded((p) => { const n = new Set(p); if (!n.delete(id)) n.add(id); return n; });

  const words = periodWords(period), on = words ? ` ${words}` : "";
  const titles = ["Open now", `Closed${on}`, `Closed in part${on}`, "Closed without a price"], hints = ["", "", "counts on the day the last leg closed", ""];
  let left = shown;
  const blocks = sorted.map((g, i) => { const part = g.slice(0, Math.max(0, left)); left -= part.length; return { title: titles[i], hint: hints[i], all: g.length, part }; }).filter((b) => b.part.length);
  const rest = trades.length - shown, isNew = (t) => fresh?.size > 0 && t.legs.some((l) => fresh.has(l.id));
  const more = rest > 0 && (
    <div style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: 14, padding: "14px 0", fontSize: 13, color: colors.text.tertiary }}>
      <Button big={cards} onClick={() => setShown(shown + STEP)}>Show {Math.min(STEP, rest)} more</Button>{shown} of {count(trades.length, "trade")}
    </div>
  );
  const flash = <style>{`@keyframes tradeNew { from { background: ${alpha(colors.primary, 30)}; } } .trade-new { animation: tradeNew 1.5s ease-out; }`}</style>;
  const amount = (t, size) => { const v = pnlOf(t), part = partOf(t, words); return <><Money v={v} style={{ fontSize: size, ...(size > 14 ? { fontWeight: 700 } : null) }} />{part && <span style={{ display: "block", fontSize: 12, fontWeight: 400, color: colors.text.tertiary, whiteSpace: "nowrap" }}>{part}</span>}</>; };

  if (cards) return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>{flash}
      {blocks.map((b) => (
        <React.Fragment key={b.title}>
          <h2 style={{ margin: "4px 0 0", fontSize: 15, fontWeight: 600, color: colors.text.secondary }}>{b.title} · {b.all}{b.hint && <span style={{ fontSize: 12, fontWeight: 400, color: colors.text.tertiary }}> {b.hint}</span>}</h2>
          {b.part.map((raw) => { const t = withPrices(raw, prices), open = unfolded.has(t.id), why = t.open ? "" : endedWords(t.reason, admin); return (
            <div key={t.id} data-trade={t.id} aria-expanded={open} className={isNew(t) ? "trade-new" : undefined} onClick={() => flip(t.id)} style={{ ...cardStyle, padding: "13px 14px", cursor: "pointer" }}>
              <div style={{ display: "flex", alignItems: "flex-start", gap: 8, fontSize: 15 }}>
                <span style={{ display: "inline-flex", alignItems: "center", gap: 8, minWidth: 0, minHeight: 22 }}><Name t={t} nameOf={nameOf} /></span><span style={{ marginLeft: "auto", textAlign: "right" }}>{amount(t, 16)}</span></div>
              <div style={{ fontSize: 13, lineHeight: "19px", color: colors.text.tertiary, marginTop: 4 }}>{positionName(t, admin)} · {t.lots == null ? "lots not known" : t.times > 1 ? `${lotsOf(t)} lots` : count(Number(t.lots.toFixed(2)), "lot")} · {whenOf(t)}{why && why !== "Closed" ? ` · ${why}` : ""}</div>
              {open && <div style={{ marginTop: 9 }}><Legs t={t} admin={admin} live={live} narrow words={words} onReplay={onReplay} /></div>}
            </div>); })}
        </React.Fragment>
      ))}
      {more}
    </div>
  );

  const pad = tight ? "10px 9px" : "10px 14px", td = { padding: pad, fontSize: 13, lineHeight: "18px", whiteSpace: "nowrap", verticalAlign: "top" };
  return (
    <div style={{ ...cardStyle, overflowX: "auto", overflowY: "hidden" }}>{flash}
      <table style={{ width: "100%", borderCollapse: "collapse", color: colors.text.primary }}>
        <thead><tr>{COLUMNS.map(([k, label, num]) => (
          <th key={k} data-sort={k} onClick={() => press(k)} style={{ padding: pad, fontSize: 12, fontWeight: 600, whiteSpace: "nowrap", cursor: "pointer", color: by === k ? colors.text.primary : colors.text.tertiary, textAlign: num ? "right" : "left" }}>
            {label}{by === k && <Arrow to={(WORDS.has(k) ? !sort.back : sort.back) ? "up" : "down"} style={{ color: colors.text.primary, marginLeft: 4, verticalAlign: "-1px" }} />}</th>))}</tr></thead>
        <tbody>
          {blocks.map((b) => (
            <React.Fragment key={b.title}>
              <tr><td colSpan={8} style={{ padding: "7px 14px", fontSize: 12, fontWeight: 600, background: colors.bg.tertiary, color: colors.text.secondary }}>{b.title} · {b.all}{b.hint && <span style={{ fontWeight: 400, color: colors.text.tertiary }}> {b.hint}</span>}</td></tr>
              {b.part.map((raw) => { const t = withPrices(raw, prices), open = unfolded.has(t.id), bg = open ? alpha(colors.primary, 4) : undefined, shut = closedLegs(t), line = { borderTop: `1px solid ${colors.border.dark}` }; return (
                <React.Fragment key={t.id}>
                  <tr data-trade={t.id} aria-expanded={open} className={isNew(t) ? "trade-new" : undefined} onClick={() => flip(t.id)} style={{ cursor: "pointer", background: bg }}>
                    <td style={{ ...td, ...line }}><span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}><Arrow to={open ? "down" : "right"} /><Name t={t} nameOf={nameOf} /></span></td>
                    <td style={{ ...td, ...line, color: colors.text.secondary }}>{positionName(t, admin)}</td>
                    <td style={{ ...td, ...line, ...right }}>{lotsOf(t)}</td>
                    <td style={{ ...td, ...line, fontVariantNumeric: "tabular-nums" }}>{fmtWhen(t.openedTs)}</td>
                    <td style={{ ...td, ...line, fontVariantNumeric: "tabular-nums", ...(t.open ? { color: colors.text.tertiary } : null) }}>{t.open ? "open" : fmtWhen(closedAt(t))}</td>
                    <td style={{ ...td, ...line, color: colors.text.secondary }}>{t.open ? (shut.length ? `${shut.length} of ${t.legs.length} legs closed` : "") : endedWords(t.reason, admin)}</td>
                    <td style={{ ...td, ...line, ...right, color: colors.text.tertiary }}>{shut.some((l) => l.gross != null) ? `${live && t.est ? "≈" : ""}${fmtMoney(t.charges, { sign: false })}` : ""}</td>
                    <td style={{ ...td, ...line, ...right }}>{amount(t, 14)}</td>
                  </tr>
                  {open && <tr style={{ background: bg }}><td colSpan={8} style={{ padding: tight ? "0 9px 10px 45px" : "0 14px 10px 50px" }}><Legs t={t} admin={admin} live={live} words={words} onReplay={onReplay} /></td></tr>}
                </React.Fragment>); })}
            </React.Fragment>
          ))}
        </tbody>
      </table>
      {more}
    </div>
  );
}
