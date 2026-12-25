// frontend/src/components/trades/useTradeData.js — ── UI_TRADES_20261225 ── (TD-359) how Trades and Analytics read their rows,
// the prices of now and the chosen dates. A failed read never empties the page: the last good answer stays, with its time.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getApiBase } from "../../api/base";
import { istDay, periodRange } from "./period";

const NONE = new Set();
const EMPTY = { key: null, rows: null, at: null, failed: false, fresh: NONE };
const idOf = (r) => String(r.paper_trade_id ?? r.trade_id ?? `${r.entry_time}_${r.symbol}`);

/** The rows of one choice, asked again every `everyMs` and as soon as the app reports a trade.
 *  key: names the choice (dates and strategies). read(): asks for its rows.
 *  rows: null until the first answer to this choice; a late answer to an earlier choice is dropped.
 *  failed: the newest try failed; at: then the time of the last good answer; fresh: ids of the rows that came in just now. */
export function useTradeRows(key, read, everyMs) {
  const [s, setS] = useState(EMPTY);
  const now = useRef({}), asked = useRef(0), taken = useRef(0), good = useRef({});
  now.current = { key, read, live: now.current.live };
  const load = useCallback(async () => {
    const n = ++asked.current, mine = () => now.current.live && now.current.key === key && n > taken.current;
    try {
      const rows = await now.current.read();
      if (!mine()) return;
      taken.current = n;
      const text = `${key}\n${JSON.stringify(rows)}`, changed = text !== good.current.text;
      good.current = { text, at: Date.now() };
      setS((p) => {
        if (p.key !== key || !p.rows) return { ...EMPTY, key, rows };
        if (!changed) return p.failed ? { ...p, failed: false } : p;   // most answers are the last one again: nothing to draw then
        const had = new Set(p.rows.map(idOf));
        return { ...EMPTY, key, rows, fresh: new Set(rows.map(idOf).filter((id) => !had.has(id))) };
      });
    } catch {
      if (mine()) setS((p) => (p.key === key ? { ...p, failed: true, at: p.rows ? good.current.at : null } : { ...EMPTY, key, failed: true }));
    }
  }, [key]);
  useEffect(() => { now.current.live = true; return () => { now.current.live = false; }; }, []);   // nothing is written after the page is gone
  useEffect(() => {
    load();
    const t = setInterval(load, everyMs);
    window.addEventListener("scalp:trade", load);   // sent by NotificationProvider on an entry or an exit
    return () => { clearInterval(t); window.removeEventListener("scalp:trade", load); };
  }, [load, everyMs]);
  useEffect(() => {
    if (!s.fresh.size) return undefined;
    const t = setTimeout(() => setS((p) => ({ ...p, fresh: NONE })), 1500);
    return () => clearTimeout(t);
  }, [s.fresh]);
  return s.key === key ? s : EMPTY;
}

/** Prices by contract name. old: the time of the last answer once the app has not sent any for a while, else null. */
export function usePrices(everyMs) {
  const [s, setS] = useState({ map: {}, old: null });
  useEffect(() => {
    let live = true, at = Date.now(), missed = 0;
    const read = async () => {
      try {
        const r = await fetch(`${getApiBase()}/ltp_snapshot`);
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const data = (await r.json()) || {}, keys = Object.keys(data);
        if (!live) return;
        at = Date.now(); missed = 0;
        const map = {};
        for (const k of keys) map[k.replace(/\s+/g, "").toUpperCase()] = data[k];
        setS((p) => (!p.old && keys.length === Object.keys(p.map).length && Object.keys(map).every((k) => map[k] === p.map[k]) ? p : { map, old: null }));
      } catch {
        if (live && ++missed === 5) setS((p) => ({ ...p, old: at }));
      }
    };
    read();
    const t = setInterval(read, everyMs);
    return () => { live = false; clearInterval(t); };
  }, [everyMs]);
  return s;
}

/** What is chosen above the list: a period, its dates, the strategies (none = all). range follows the day, also on a page left open overnight. */
export function useChoice() {
  const day = () => istDay(Date.now() / 1000);
  const [c, setC] = useState({ period: "today", dates: { from: "", to: "" }, picked: [] }), [today, setToday] = useState(day);
  useEffect(() => { const t = setInterval(() => setToday(day()), 20_000); return () => clearInterval(t); }, []);
  const choose = useCallback((patch) => setC((p) => ({ ...p, ...patch,
    ...(patch.period === "dates" && !p.dates.from && !p.dates.to ? { dates: { from: day(), to: day() } } : null) })), []);
  const range = useMemo(() => periodRange(c.period, c.dates), [c.period, c.dates, today]);
  return { ...c, range, choose };
}
