// frontend/src/strategies/StandardPanel.jsx — ── UI_SAY_IT_20261225 ── (TD-356)
// Outrider, Ember, Breaker and Velvet for a licence that is not the admin's: is it running, the open position with its price
// now and P&L, what it closed, and the button that closes it where the strategy has one. The app's server sends such a licence
// no rule, stop, target, signal or time rule (backend/app/api/standard_view.py), so nothing here has an empty place for one.
// Each of the four panels shows this until the licence is read and says admin.
import { useCallback, useEffect, useRef, useState } from "react";
import { getApiBase } from "../api/base";
import { getStrategyConfig } from "../api";
import { colors } from "../tokens";
import { useIsMobile } from "../hooks/useIsMobile";
import { Button, Card, ModeTag, Money, Notice } from "../components/kit/ui";
import { count, fmtPrice, fmtTime, fmtWhen, toMs } from "../components/kit/format";
import { useToast } from "../components/ToastNotifications";
import { stratName } from "./displayNames";

const POLL_MS = 4000;            // as the admin's panels
const ARMED_MS = 4000;
const NOT_CHECKED_S = 120;       // a strategy that holds a trade looks at it every few seconds
const SMALL = { fontSize: 12, lineHeight: "18px", color: colors.text.tertiary };

const live = (m) => (m === "PAPER_LIVE" ? "LIVE" : m);
const symKey = (s) => String(s || "").replace(/\s+/g, "").toUpperCase();
const sold = (p) => p.direction === "SHORT" || p.direction === "SELL";
const what = (p) => `${sold(p) ? "Sold" : "Bought"} ${p.symbol}`;
const size = (p) => (p.lots ? `${count(p.lots, "lot")} (${p.qty})` : `qty ${p.qty}`);

/** One leg or one closed trade: what it is on the left, what it makes on the right. The same on every width: no table, no empty column. */
function Line({ title, sub, pnl, px, children }) {
  return (
    <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "8px 18px", padding: "10px 0", borderTop: `1px solid ${colors.border.light}` }}>
      <div style={{ flex: "1 1 140px", minWidth: 0 }}>
        <div style={{ fontSize: 14, lineHeight: "20px", fontWeight: 600, overflowWrap: "anywhere" }}>{title}</div>
        <div style={SMALL}>{sub}</div>
      </div>
      <div style={{ marginLeft: "auto", textAlign: "right", fontVariantNumeric: "tabular-nums" }}>
        <Money v={pnl} style={{ fontSize: 15 }} />
        <div style={SMALL}>{px}</div>
      </div>
      {children}
    </div>
  );
}

/**
 * url        the strategy's state route
 * closeUrl   its Square off route; none = the strategy has no such button
 * closedNet  the closed trades' figures are after charges
 */
export default function StandardPanel({ strategyId, url, closeUrl, closedNet = false, ltpMap = {} }) {
  const name = stratName(strategyId, false);
  const isMobile = useIsMobile();
  const toast = useToast();
  const [st, setSt] = useState(null);
  const [readAt, setReadAt] = useState(null);
  const [failed, setFailed] = useState(false);
  const [cfgMode, setCfgMode] = useState(null);
  const [press, setPress] = useState("");            // "" | "armed" | "sent"
  const [problem, setProblem] = useState(null);      // why the last press closed nothing
  const alive = useRef(true);
  const timer = useRef(null);

  const read = useCallback(async () => {
    try {
      const r = await fetch(`${getApiBase()}${url}`);
      const d = await r.json();
      if (!r.ok || (d.error && !d.position)) throw new Error("not read");   // "no position" may only mean that it could not be read
      if (alive.current) { setSt(d); setReadAt(Date.now()); setFailed(false); }
    } catch { if (alive.current) setFailed(true); }   // the last answer stays, with its time
  }, [url]);
  useEffect(() => {
    alive.current = true;
    read();
    const t = setInterval(read, POLL_MS);
    return () => { alive.current = false; clearInterval(t); clearTimeout(timer.current); };
  }, [read]);

  const modeUnsaid = !!st && !st.mode;                // Breaker's answer names a mode only with a position
  useEffect(() => {
    if (modeUnsaid) getStrategyConfig(strategyId).then((c) => { if (alive.current) setCfgMode(c?.trade_execution_mode); }).catch(() => {});
  }, [modeUnsaid, strategyId]);

  const pos = st?.position || null;
  const isOpenRow = (t) => pos && t.exit_price == null && t.symbol === pos.symbol;
  const since = pos && (pos.entry_ts ?? st.trades?.find(isOpenRow)?.entry_time);
  const mode = live(pos?.mode || st?.mode || cfgMode);

  // Two presses, as in the admin's panels. The second one goes out at once, and the button is back after 15 s at the latest.
  const close = async () => {
    clearTimeout(timer.current);
    setProblem(null);
    if (press !== "armed") {
      setPress("armed");
      timer.current = setTimeout(() => setPress(""), ARMED_MS);
      return;
    }
    setPress("sent");
    timer.current = setTimeout(() => setPress(""), 15000);
    let why = null;
    try {
      const r = await fetch(`${getApiBase()}${closeUrl}`, { method: "POST" });
      const d = await r.json();
      if (!d.ok) why = "The app could not close it.";
      else if (!d.closed) why = "Nothing was closed.";
      else toast.success(`${name}: trade closed`);
    } catch (e) {
      why = e?.controlRefused ? e.message : "The app did not answer, so it is not sure that the trade is closed.";
    }
    if (!alive.current) return;
    clearTimeout(timer.current);
    setPress("");
    setProblem(why);
    read();
  };

  // The price now ticks between two reads, but only where the server says the ticks are fresh (Velvet says it in mark_src).
  const now = (leg) => {
    const tick = ltpMap[symKey(leg.symbol)];
    const ticks = !("mark_src" in leg) || leg.mark_src === "LTP";
    const px = ticks && typeof tick === "number" && tick > 0 ? tick : leg.mark ?? null;
    return { ...leg, px, minuteOld: !ticks && px != null, pnl: px == null ? null : (px - leg.entry) * leg.qty * (sold(leg) ? -1 : 1) };
  };
  const legs = pos ? [pos, pos.second_leg].filter(Boolean).map(now) : [];

  // What it closed: today's trades (Outrider, Ember, Breaker) or whole positions, today's and earlier ones (Velvet).
  const rows = st?.closed
    ? st.closed.map((g) => ({ ...g, key: g.group_id, mode: live(g.book), when: `closed ${fmtWhen(g.exit_ts)}`, pnl: g.net, more: g.second_leg }))
    : (st?.trades || []).filter((t) => !isOpenRow(t)).map((t, i) => ({
        key: `${i}-${t.symbol}`, symbol: t.symbol, qty: t.qty, mode: live(t.trade_mode), entry: t.entry_price, exit: t.exit_price, today: t.exit_price != null,
        when: `${t.exit_price == null ? "open since " : ""}${fmtTime(t.entry_time)}${t.exit_time ? ` to ${fmtTime(t.exit_time)}` : ""}`,
        pnl: t.exit_price == null ? null : t.net_pnl ?? (t.exit_price - t.entry_price) * t.qty }));
  const closedToday = rows.filter((r) => r.today);

  const paused = !!st && (st.frozen || st.phase === "PAUSED");
  const unwatched = !!pos && (st.position_source === "DB" || !st.running);
  const checked = toMs(st?.heartbeat_ts);
  const silent = !!pos && !unwatched && checked != null && Date.now() - checked > NOT_CHECKED_S * 1000;
  const words = !st ? (failed ? "" : `Reading ${name}…`)
    : pos ? `In a trade${since ? ` since ${fmtWhen(since)}` : ""}, P&L before charges`
    : !st.running ? "Not running: it is switched off in Settings, or the app is still starting or waits for the Zerodha login."
    : paused ? "" : "No open trade, waiting for the next one";
  const atBroker = mode === "LIVE" ? "Look at it in Kite (or Angel One)." : null;
  const notes = [
    failed && <Notice key="old" compact={isMobile} title={`${name} cannot be read right now.`} text={st ? `These figures are from ${fmtTime(readAt)}.` : "The app tries again every few seconds."} />,
    unwatched && <Notice key="unwatched" compact={isMobile} tone="bad" title="Nothing is watching this open trade." text={[`${name} is not running, so it does not close by itself.`, atBroker].filter(Boolean).join(" ")} />,
    silent && <Notice key="silent" compact={isMobile} title={`This trade was last checked at ${fmtTime(checked)}.`} text={atBroker} />,
    mode === "LIVE" && pos?.guarded === false && <Notice key="guard" compact={isMobile} title="No order at the broker guards this trade." text="Only the app closes it, so keep the app running." />,
    paused && <Notice key="paused" compact={isMobile} title="Paused: no new trades for now." text={pos ? "The open trade still closes by itself." : null} />,
    problem && <Notice key="problem" compact={isMobile} tone="bad" title={problem} text={pos ? atBroker || "Try again." : null} />,
  ].filter(Boolean);

  return (
    <Card data-testid="std-panel" style={{ color: colors.text.primary, marginBottom: 12, display: "grid", gap: 12 }}>
      <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "4px 10px" }}>
        <span style={{ fontSize: 16, fontWeight: 700 }}>{name}</span>
        <ModeTag mode={mode} />
        <span style={{ fontSize: 13, color: colors.text.tertiary }}>{words}</span>
        {closedToday.length > 0 && (
          <span style={{ marginLeft: "auto", fontSize: 13, color: colors.text.tertiary }}>
            Closed today <Money v={st.today_net ?? closedToday.reduce((a, r) => a + r.pnl, 0)} style={{ fontSize: 14 }} /> {closedNet ? "after" : "before"} charges
          </span>
        )}
      </div>
      {notes}
      {legs.length > 0 && (
        <div>
          {legs.map((leg, i) => (
            <Line key={leg.symbol} title={what(leg)} sub={[size(leg), i === 0 && pos.carried && "held overnight"].filter(Boolean).join(", ")} pnl={leg.pnl}
              px={`${fmtPrice(leg.entry)}, ${leg.px == null ? "no price yet" : `now ${fmtPrice(leg.px)}${leg.minuteOld ? " (last minute)" : ""}`}`}>
              {i === 0 && closeUrl && (
                <Button kind="danger" big={isMobile} busy={press === "sent"} onClick={close} data-testid="std-close"
                  style={{ ...(press === "armed" ? { background: colors.loss, color: colors.bg.primary } : null), ...(isMobile ? { flex: "1 1 100%" } : null) }}>
                  {press === "sent" ? "Closing…" : press === "armed" ? "Press again to close it" : "Close this trade"}
                </Button>
              )}
            </Line>
          ))}
          {legs.length > 1 && legs[0].pnl != null && <div style={{ ...SMALL, textAlign: "right" }}>together <Money v={legs.reduce((a, l) => a + (l.pnl || 0), 0)} /></div>}
        </div>
      )}
      {rows.length > 0 && (
        <div>
          <div style={{ fontSize: 13, fontWeight: 600, color: colors.text.secondary, paddingBottom: 8 }}>{st.closed ? "Closed today and before" : "Today"}</div>
          {rows.map((r) => (
            <Line key={r.key} title={<>{what(r)} {r.mode && r.mode !== mode ? <ModeTag mode={r.mode} size={10} /> : null}</>}
              sub={[size(r), r.when, r.more && "with a second contract"].filter(Boolean).join(", ")} pnl={r.pnl} px={r.exit == null ? fmtPrice(r.entry) : `${fmtPrice(r.entry)} → ${fmtPrice(r.exit)}`} />
          ))}
        </div>
      )}
    </Card>
  );
}
