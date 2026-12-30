// frontend/src/components/trades/TradesView.jsx — ── UI_TRADES_20261225 ── (TD-359) the one look of Trades (paper only) and Analytics (live
// only): title, search, dates, strategies, four figures, tabs, the list. The pages read their rows and hand over whole trades (groupTrades.js).
// The search narrows everything under it: figures, list, the other tabs and the CSV file.
import React, { useCallback, useDeferredValue, useMemo, useState } from "react";
import { colors } from "../../tokens";
import { stratName } from "../../strategies/displayNames";
import { useIsMobile } from "../../hooks/useIsMobile";
import { useMarketData } from "../../context/MarketDataContext";
import { Button, Empty, ModeTag, Money, Notice, Segmented, cardStyle } from "../kit/ui";
import { count, fmtMoney, fmtPct, fmtPrice, fmtTime } from "../kit/format";
import { figures, finds, findText, moneyCurve, tradeStats } from "./groupTrades";
import { PERIODS, periodWords } from "./period";
import StrategyPick, { Drop, OneOf } from "./StrategyPick";
import TradeList from "./TradeList";

/** The name everybody reads is the code name; an admin also gets the strategy's own id in grey. */
export function useNames(admin) {
  return useCallback((sid) => { const code = stratName(sid, false, admin ? sid.replace(/_/g, " ") || "—" : "Legacy"); return { name: code, tag: admin && code !== sid.replace(/_/g, " ") ? sid.replace(/_/g, " ") : "" }; }, [admin]);
}
const remember = (k, v) => { try { if (v === undefined) return localStorage.getItem(k) === "1"; localStorage.setItem(k, v ? "1" : "0"); } catch { /* private window */ } return !!v; };

/** NIFTY, BANKNIFTY and SENSEX (SENSEX_TICKER_20261230) in quiet text; a part of its own because these prices change twice a second */
function IndexPrices() {
  const { indices } = useMarketData();
  const rows = ["NIFTY", "BANKNIFTY", "SENSEX"].map((k) => [k, indices?.[k]]).filter(([, d]) => typeof d?.ltp === "number");
  return rows.length ? <span data-testid="index-prices" style={{ marginLeft: "auto", fontSize: 13, color: colors.text.tertiary, fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }}>{rows.map(([k, d]) => (
    <span key={k} style={{ marginLeft: 14 }}>{k} <span style={{ color: colors.text.secondary }}>{fmtPrice(d.ltp)}</span>{d.prev_close > 0 && ` ${fmtPct(((d.ltp - d.prev_close) / d.prev_close) * 100, { sign: true, dp: 2 })}`}</span>))}</span> : null;
}

function Figure({ label, small, size, mob, children }) {
  return (
    <div data-figure={label} style={{ ...cardStyle, padding: mob ? "12px 14px" : "14px 18px", flex: "1 1 0", minWidth: mob ? "44%" : 0, boxSizing: "border-box" }}>
      <div style={{ fontSize: 13, color: colors.text.tertiary }}>{label}</div>
      <div style={{ fontSize: size || (mob ? 20 : 24), lineHeight: mob ? "27px" : "33px", fontWeight: 700, whiteSpace: "nowrap", marginTop: 2 }}>{children}</div>
      <div style={{ fontSize: 12, lineHeight: "17px", color: colors.text.tertiary }}>{small}</div>
    </div>
  );
}

/** the rest of the figures, folded away until they are asked for */
function MoreFigures({ m, s, c, live, mob }) {
  const some = s.closed > 0, legs = s.legs > 0, off = "—", money = (v, ok = some) => (ok ? <Money v={v} /> : off);
  const rows = [
    ["Before charges", money(m.gross, legs)], ["Charges", legs ? `${live && m.est ? "≈" : ""}${fmtMoney(m.charges, { sign: false })}` : off], ["After charges", money(m.closed, legs)],
    ["Win rate", s.winRate === null ? off : fmtPct(s.winRate)], ["Legs", legs ? `${s.legsWon} up, ${s.legsLost} down` : off],
    live ? ["Trades", `${m.openTrades} open, ${s.closed} closed`] : ["Largest fall", legs ? fallOf(c) : off],
    ["Average win", money(s.avgWin, s.won > 0)], ["Average loss", money(s.avgLoss, s.lost > 0)], ["Average loss against average win", s.won && s.lost ? fmtPct(s.riskPerTrade, { dp: 0 }) : off],
    ["Best trade", money(s.best, s.won > 0)], ["Worst trade", money(s.worst, s.lost > 0)], ["Won money against lost money", s.lost ? s.profitFactor.toFixed(2) : off],
    ["Most won in a row", some ? s.bestWinStreak : off], ["Most lost in a row", some ? s.bestLossStreak : off],
  ];
  return (
    <div data-testid="more-figures" style={{ ...cardStyle, padding: mob ? "12px 14px" : "14px 18px" }}>
      <div style={{ display: "grid", gridTemplateColumns: `repeat(${mob ? 1 : 3}, minmax(0, 1fr))`, gap: mob ? 0 : "0 36px" }}>
        {rows.map(([k, v]) => (
          <div key={k} style={{ display: "flex", justifyContent: "space-between", gap: 12, padding: "6px 0", borderBottom: `1px solid ${colors.border.dark}`, fontSize: 13, lineHeight: "19px" }}>
            <span style={{ color: colors.text.tertiary }}>{k}</span><span style={{ fontWeight: 600, whiteSpace: "nowrap", fontVariantNumeric: "tabular-nums" }}>{v}</span></div>))}
      </div>
      <div style={{ fontSize: 12, lineHeight: "18px", color: colors.text.tertiary, marginTop: 10 }}>Wins, losses and averages count whole trades after charges, on the day the last leg closed. The largest fall runs leg by leg, before charges.
        {live ? (m.est ? " ≈ marks charges worked out with the Zerodha rates, for trades where the app did not store them." : "") : " Charges of paper trades are worked out with the Zerodha rates."}</div>
    </div>
  );
}
const fallOf = (c) => (c.fall > 0 ? <Money v={-c.fall} /> : "₹0");

/** props: book "PAPER" or "LIVE" · title, where (the line under it) · choice (useChoice) · data (useTradeRows) · trades: whole trades of the choice, null while they are read
 *  · prices (usePrices) · strategies, others: [{ sid, name, tag, count }] · admin · onCsv(trades) · onReplay(trade, trades) · tab, onTab
 *  · tabs [[id, label, own]]; own: the tab has dates and a file of its own
 *  · above(trades), below: what else stands on the first tab · children(trades): the other tabs */
export default function TradesView({ book, title, where, choice, data, trades, prices, strategies, others, total, admin, onCsv, onReplay, tabs, tab, onTab, above, below, note, children }) {
  const live = book === "LIVE", mob = useIsMobile(), tight = useIsMobile(1260), cards = useIsMobile(980), nameOf = useNames(admin);
  const [query, setQuery] = useState(""), [finding, setFinding] = useState(false), [more, setMore] = useState(() => remember("scalp.trades.more"));
  const { period, dates, picked, choose } = choice, words = periodWords(period), on = words ? ` ${words}` : "";

  const q = useDeferredValue(query.trim()), texts = useMemo(() => new WeakMap(), [admin]);
  const found = useMemo(() => {
    if (!trades || !q) return trades;
    const textOf = (t) => { let x = texts.get(t); if (!x) { x = findText(t, `${nameOf(t.sid).name} ${admin ? `${t.sid} ${t.sid.replace(/_/g, " ")} ${stratName(t.sid, true)}` : ""}`, admin); texts.set(t, x); } return x; };
    return trades.filter((t) => finds(textOf(t), q));
  }, [trades, q, texts, admin, nameOf]);
  const s = useMemo(() => found && tradeStats(found), [found]), c = useMemo(() => found && moneyCurve(found), [found]), m = useMemo(() => found && figures(found, prices.map), [found, prices.map]);

  const box = { font: "inherit", fontSize: mob ? 16 : 13, minHeight: mob ? 44 : 36, boxSizing: "border-box", padding: "0 12px", borderRadius: 8, border: `1px solid ${colors.border.light}`, background: colors.bg.secondary, color: colors.text.primary };   // 16 px: an iPhone zooms into anything smaller
  const search = <input type="search" autoFocus={mob} value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Find a strategy, strike or date" style={{ ...box, width: mob ? "100%" : 250 }} />;
  const save = <Button big={mob} disabled={!found?.length} onClick={() => onCsv(found)} style={mob ? { width: "100%" } : { minHeight: 36 }}>Download CSV</Button>;
  const pick = <StrategyPick list={strategies} others={others} picked={picked} total={total} big={mob} wide={mob} onPick={(p) => choose({ picked: p })} />;
  const day = (k, label) => <input type="date" aria-label={label} value={dates[k]} onChange={(e) => choose({ dates: { ...dates, [k]: e.target.value } })} style={{ ...box, cursor: "pointer", minWidth: 0, flex: mob ? 1 : undefined }} />;
  const days = period === "dates" && <span style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 13, color: colors.text.tertiary, width: mob ? "100%" : undefined }}>{day("from", "From")}to{day("to", "To")}</span>;
  const head = (
    <div>
      <span style={{ display: "inline-flex", alignItems: "center", gap: 10 }}><h1 style={{ margin: 0, fontSize: mob ? 24 : 28, lineHeight: 1.25, fontWeight: 700 }}>{title}</h1><ModeTag mode={book} size={mob ? 11 : 12} /></span>
      <div style={{ fontSize: 13, lineHeight: "19px", color: colors.text.tertiary, marginTop: 3 }}>{where}</div>
    </div>
  );

  const failed = data.failed && (data.at
    ? <Notice tone="warn" compact={mob} title={`Not updating since ${fmtTime(data.at)}.`} text="These are the last trades the app could read. Scalp tries again by itself." />
    : null);
  const who = picked.length === 1 ? `${nameOf(picked[0]).name} trades` : picked.length ? "trades of these strategies" : "trades";
  const openText = !m ? "" : m.openTrades === 0 ? "nothing open" : m.open === null ? "waiting for a price" : `before charges${prices.old ? `, prices from ${fmtTime(prices.old)}` : ""}`;
  const figs = (
    <div style={{ display: "flex", gap: 12, flexWrap: "wrap" }}>
      <Figure mob={mob} label="Open now" small={openText || "\u00a0"}>{m ? <Money v={m.open} style={{ fontWeight: 700 }} /> : "—"}</Figure>
      <Figure mob={mob} label={`Closed${on}`} small={!m ? "\u00a0" : s.legs ? `after ${live && m.est ? "≈" : ""}${fmtMoney(m.charges, { sign: false })} charges` : "nothing closed"}>{m ? <Money v={m.closed} style={{ fontWeight: 700 }} /> : "—"}</Figure>
      <Figure mob={mob} label="Won and lost" size={mob ? 17 : tight ? 20 : 24} small="whole trades, not legs">{s ? `${s.won} won, ${s.lost} lost` : "—"}</Figure>
      {live ? <Figure mob={mob} label={`Largest fall${on}`} small={!c ? "\u00a0" : !c.fall ? "never below its high" : ["today", "yesterday"].includes(period) ? "closed trades only" : `closed trades only${c.days ? `, ${count(c.days, "day")} to get back` : ""}`}>{c ? fallOf(c) : "—"}</Figure>
        : <Figure mob={mob} label="Trades" small={m ? `${m.openTrades} open, ${s.closed} closed` : "\u00a0"}>{m ? m.openTrades + s.closed : "—"}</Figure>}
    </div>
  );
  const moreButton = <button type="button" data-testid="more-open" aria-expanded={more} onClick={() => setMore(remember("scalp.trades.more", !more))} style={{ font: "inherit", fontSize: 13, fontWeight: 600, marginLeft: "auto", minHeight: mob ? 44 : 34, padding: "0 2px", border: 0, background: "none", color: colors.primary, cursor: "pointer", whiteSpace: "nowrap" }}>{more ? "Fewer figures" : "More figures"}</button>;
  const own = !!tabs.find(([id]) => id === tab)?.[2];
  const row = tabs.length > 1 && (
    <div style={{ display: "flex", gap: mob ? 18 : 26, borderBottom: `1px solid ${colors.border.light}`, overflowX: "auto", scrollbarWidth: "none" }}>
      {tabs.map(([id, label]) => <button key={id} type="button" data-tab={id} aria-pressed={tab === id} onClick={() => onTab(id)} style={{ font: "inherit", fontSize: 14, fontWeight: 600, position: "relative", minHeight: mob ? 44 : 0, padding: mob ? 0 : "6px 0 11px", border: 0,
        background: "none", cursor: "pointer", whiteSpace: "nowrap", color: tab === id ? colors.text.primary : colors.text.tertiary }}>
        {label}{tab === id && <span aria-hidden="true" style={{ position: "absolute", left: 0, right: 0, bottom: 0, height: 2, background: colors.primary }} />}</button>)}   {/* not the button's border: three themes round every button */}
      {!mob && moreButton}
    </div>
  );

  let list;
  if (!found) list = data.failed ? <Empty title={`${title === "Trades" ? "Trades" : "Live trades"} could not be loaded`} text="Scalp tries again by itself every few seconds." />
    : <Empty title={live ? "Reading the live trades…" : "Reading the paper trades…"} />;
  else if (!found.length && q) list = <Empty title={`Nothing found for “${q}”`} text="Try a name, a strike like 25050, or a day like 16 Nov."><div style={{ marginTop: 12 }}><Button big={mob} onClick={() => setQuery("")}>Clear the search</Button></div></Empty>;
  else if (!found.length) list = <Empty title={period === "all" ? `No ${who} yet` : `No ${who}${on}`} text={live ? "A live trade appears here as soon as a strategy opens one." : "A paper trade appears here as soon as a strategy opens one."}>
    {period !== "all" && <div style={{ marginTop: 12 }}><Button big={mob} onClick={() => choose({ period: "all" })}>Show all dates</Button></div>}</Empty>;
  else list = <TradeList key={`${period}|${dates.from}|${dates.to}|${picked.join()}|${q}`} trades={found} prices={prices.map} period={period} live={live} admin={admin} cards={cards} tight={tight} nameOf={nameOf} fresh={data.fresh} onReplay={onReplay && ((t) => onReplay(t, found))} />;

  return (
    <div data-page={book} style={{ padding: mob ? "16px 16px 84px" : tight ? "20px 20px 60px" : "24px 32px 60px", background: colors.bg.page, color: colors.text.primary, minHeight: "100vh", boxSizing: "border-box", display: "flex", flexDirection: "column", gap: mob ? 14 : 16, fontFamily: "var(--c-font-ui)" }}>
      {mob ? <>{head}
        <div style={{ position: "relative", display: "flex", gap: 8 }}>
          <Drop big wide data-testid="period-open" label={PERIODS.find(([k]) => k === period)[1]}>{(close) => <OneOf big options={PERIODS} value={period} onPick={(p) => { choose({ period: p }); close(); }} />}</Drop>
          {pick}{!own && <Button big onClick={() => { setFinding(!finding); if (finding) setQuery(""); }} style={{ marginLeft: "auto", padding: "0 12px" }}>{finding ? "Close" : "Find"}</Button>}
        </div>{days}{finding && !own && search}</>
        : <>
          <div style={{ display: "flex", alignItems: "flex-start", gap: 12, flexWrap: "wrap" }}><div style={{ marginRight: "auto" }}>{head}</div>{!own && search}{!own && save}</div>
          <div style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}><Segmented label="Dates" options={PERIODS} value={period} onChange={(p) => choose({ period: p })} />{days}{pick}<IndexPrices /></div></>}
      {failed}
      {q && found && (found.length > 0 || tab !== "trades") && <div style={{ display: "flex", alignItems: "center", gap: 10, fontSize: 13, color: colors.text.secondary }}>{found.length ? `${count(found.length, "trade")} of ${trades.length} for “${q}”. All figures below count only ${found.length === 1 ? "it" : "these"}.` : `Nothing found for “${q}”. The figures below count no trade.`}<Button onClick={() => setQuery("")} style={{ minHeight: mob ? 44 : 28, padding: "0 10px" }}>Clear</Button></div>}
      {figs}
      {(mob || tabs.length < 2) && <div style={{ display: "flex", margin: mob ? "-8px 0 -10px" : "-8px 0" }}>{moreButton}</div>}
      {more && m && <MoreFigures m={m} s={s} c={c} live={live} mob={mob} />}
      {row}
      {tab === "trades" ? <>
        {found && above?.(found)}
        {list}
        {mob && found?.length > 0 && save}
        {note && <div style={{ fontSize: 12, lineHeight: "18px", color: colors.text.tertiary }}>{note}</div>}
        {below}</> : own || found ? children(found) : list}
    </div>
  );
}
