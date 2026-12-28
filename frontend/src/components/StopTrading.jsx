// frontend/src/components/StopTrading.jsx — ── ACCOUNT_GUARD_20261224 ── (TD-339)
//
// The one Stop button of the Dashboard (all three layouts mount it next to the broker status), its
// dialog, and the plain line that says what is on: "No new trades today, set at 11:42 by the loss limit".
//   choose   three choices: no new trades today / pause until I turn it on / close everything now
//   confirm  what will be closed: strategy, legs, P&L. Nothing is sent before the second press.
//   result   strategy by strategy, live while it runs; the backend keeps it for the rest of the day
//   allow    lifting "no new trades today"
// ── UI_ONE_LOOK_20261225 ── (TD-360, finding 20) the second choice is the Trading switch (it was a button of its own on
// Connections, and neither place spoke of the other); Connections shows this same button (place="row").
// LIVE only; the rules live in backend app/risk/account_guard.py. The dialog can be closed at any
// time: the backend finishes on its own, and the line on the Dashboard opens the result again.
import { Fragment, useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { allowNewTrades, closeEverything, getGuardOpen, getGuardStatus, guardError, stopNewTrades } from "../api";
import { tradeName } from "../strategies/displayNames";   // ── UI_CHECK_20261228 ── (DEF-361)
import { colors, alpha } from "../tokens";
import { fmtInr } from "./fleet/fleetFormat";
import { useTradingSwitch } from "../hooks/useTradingSwitch";   // ── UI_ONE_LOOK_20261225 ──

const IDLE_MS = 5000;
const BUSY_MS = 1000;

const STATE = {
  waiting:      { text: "waiting", color: colors.text.muted },
  closing:      { text: "closing…", color: colors.text.primary },
  closed:       { text: "closed", color: colors.profit },
  still_open:   { text: "STILL OPEN", color: colors.loss },
  nothing_open: { text: "nothing open", color: colors.text.muted },
  unknown:      { text: "not known", color: colors.loss },
};

const line = { fontSize: 13, lineHeight: 1.5, color: colors.text.secondary, margin: "6px 0 0" };
const btn = { padding: "8px 16px", borderRadius: 6, border: "1px solid transparent", fontSize: 13, fontWeight: 600, cursor: "pointer", minHeight: 36, fontFamily: "inherit" };
const quietBtn = { ...btn, background: colors.bg.tertiary, color: colors.text.secondary, borderColor: colors.border.medium };
const redBtn = { ...btn, background: colors.danger, color: "#fff" };
const redLine = { ...btn, background: "transparent", color: colors.loss, borderColor: colors.loss };
const link = { font: "inherit", padding: 0, border: 0, background: "transparent", color: colors.text.primary, cursor: "pointer", textDecoration: "underline", textUnderlineOffset: 3 };
const plural = (n, one) => `${n} ${one}${n === 1 ? "" : "s"}`;

function useGuardStatus() {
  const [st, setSt] = useState(null);
  const busy = !!st?.closing;
  const read = useCallback(() => getGuardStatus().then((s) => { if (s?.ok) setSt(s); }).catch(() => {}), []);   // a failed read keeps the last one
  useEffect(() => {
    read();
    const t = setInterval(read, busy ? BUSY_MS : IDLE_MS);
    return () => clearInterval(t);
  }, [read, busy]);
  return [st, setSt];
}

function Choice({ title, text, children }) {
  return (
    <div style={{ marginTop: 14, padding: 14, border: `1px solid ${colors.border.light}`, borderRadius: 8 }}>
      <div style={{ fontSize: 14, fontWeight: 600 }}>{title}</div>
      <p style={line}>{text}</p>
      <div style={{ marginTop: 12 }}>{children}</div>
    </div>
  );
}

function Row({ name, note, right, rightColor, detail }) {
  return (
    <div style={{ padding: "9px 0", borderTop: `1px solid ${colors.border.light}` }}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, fontSize: 13 }}>
        <span style={{ minWidth: 0 }}><b style={{ fontWeight: 600 }}>{name}</b>{note ? <span style={{ color: colors.text.muted }}> · {note}</span> : null}</span>
        <span style={{ color: rightColor, fontWeight: 600, whiteSpace: "nowrap", fontVariantNumeric: "tabular-nums" }}>{right}</span>
      </div>
      {detail ? <div style={{ fontSize: 12, lineHeight: 1.45, color: colors.text.muted, marginTop: 3, overflowWrap: "anywhere" }}>{detail}</div> : null}
    </div>
  );
}

const UNREAD = "open positions could not be read at the end, check Kite";
const NOT_LIVE = "Not in LIVE mode, so this does not close it. Set it to LIVE first, or close it in Kite and delete its stop order (GTT) there too.";

const pnlColor = (v) => (v == null || v === 0 ? colors.text.secondary : v > 0 ? colors.profit : colors.loss);

export default function StopTrading({ isAdminUi, short = false, place = "header", big = false, before = null }) {   // short: a phone's first header line has room for "Stop" only
  const { on: tradingOn, setOn } = useTradingSwitch();   // ── UI_ONE_LOOK_20261225 ──
  const [read, setSt] = useGuardStatus();
  const [stage, setStage] = useState(null);         // null | choose | confirm | result | allow
  const [list, setList] = useState(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");

  if (!read && place !== "row") return null;        // an older or starting backend: nothing to press (Connections still pauses)
  const st = read || {};
  const job = st.job;
  const nameOf = (id) => tradeName(id, isAdminUi);
  const open = (next) => { setError(""); setStage(next); };
  const send = async (call, next) => {
    setSending(true);
    setError("");
    try {
      setSt(await call());
      setStage(next);
    } catch (e) {
      setError((call === closeEverything && e?.controlRefused ? "Nothing was closed. " : "") + guardError(e));
    }
    setSending(false);
  };
  const turn = async (v) => {   // ── UI_ONE_LOOK_20261225 ── the Trading switch: stays as it is set until someone changes it
    setSending(true);
    setError("");
    try { await setOn(v); setStage(null); } catch (e) { setError(`${v ? "Trading was not turned on" : "Trading was not paused"}. ${guardError(e)}`); }
    setSending(false);
  };
  const toConfirm = async () => {
    setList(null);
    open("confirm");
    try {
      const r = await getGuardOpen();
      if (r.known === false && !r.rows.length) setError("Open positions could not be read. Check Kite.");
      else setList(r.rows);
    } catch (e) {
      setError(guardError(e));
    }
  };

  const rows = job?.rows || [];
  const names = (which) => rows.filter(which).map((r) => nameOf(r.id)).join(", ");
  const open_ = names((r) => r.state === "still_open"), look = names((r) => r.state === "unknown" || r.unchecked);
  const done = rows.filter((r) => r.state !== "waiting" && r.state !== "closing").length;
  const unread = !st.closing && job?.known === false;     // the last look at the open positions failed: nothing is called closed
  const cut = job?.state === "interrupted";               // the app restarted in the middle: nobody has looked at everything at the end
  const trouble = [open_ && `${open_} still open`, look && `check ${look} in Kite`, unread && UNREAD].filter(Boolean).join("; ");
  const run = `Close everything at ${job?.at}${cut ? " was interrupted by an app restart" : ""}`;
  const jobLine = !job ? null
    : st.closing ? `Closing everything: ${done} of ${rows.length} done`
    : trouble ? `${run}: ${trouble}`
    : cut ? `${run}. Its strategies are closed by now`
    : `Everything was closed at ${job.at}`;

  const Row1 = place === "row" ? "span" : Fragment;   // ── UI_ONE_LOOK_20261225 ── Connections: one group of buttons at the right of its row
  return (
    <>
      <Row1 {...(place === "row" ? { style: { display: "flex", flexWrap: "wrap", gap: 8, marginLeft: "auto" } } : null)}>
      {before}
      <button type="button" data-testid="stop-trading" aria-label="Stop trading" aria-haspopup="dialog" onClick={() => open(st.closing ? "result" : "choose")}
        style={{ font: "inherit", fontSize: 12, fontWeight: 600, lineHeight: "16px", padding: short ? "4px 10px" : "4px 12px", margin: "-5px 0", borderRadius: 999, cursor: "pointer",
          color: colors.loss, background: "transparent", border: `1px solid ${colors.loss}`,
          ...(place === "row" ? { fontSize: 13, lineHeight: "18px", padding: "0 14px", minHeight: big ? 44 : 34, margin: 0, borderRadius: 8 } : null) }}>
        {short ? "Stop" : "Stop trading"}
      </button>
      </Row1>
      {st.stopped || jobLine ? (
        <div data-testid="stop-state" role="status" style={{ flex: "1 1 100%", order: 9 /* under the header line, whatever stands in it */, display: "flex", flexWrap: "wrap", gap: "2px 16px", fontSize: 13, lineHeight: "20px", color: colors.text.primary }}>
          {st.stopped ? <span>{st.text}. <button type="button" style={link} onClick={() => open("allow")}>Allow again</button></span> : null}
          {jobLine ? <span style={{ color: !st.closing && trouble ? colors.loss : undefined }}>{jobLine}. <button type="button" style={link} onClick={() => open("result")}>Details</button></span> : null}
        </div>
      ) : null}

      {stage ? createPortal(
        <div role="dialog" aria-modal="true" aria-labelledby="stop-trading-title" data-testid="stop-dialog"
          onClick={(e) => e.target === e.currentTarget && setStage(null)}
          onKeyDown={(e) => e.key === "Escape" && setStage(null)}
          style={{ position: "fixed", inset: 0, zIndex: 10000, background: alpha("#000000", 60), display: "flex", alignItems: "center", justifyContent: "center", padding: 16, fontFamily: "var(--c-font-ui)" }}>
          <div style={{ width: "100%", maxWidth: 480, maxHeight: "100%", overflowY: "auto", boxSizing: "border-box", background: colors.bg.secondary, border: `1px solid ${colors.border.medium}`,
            borderRadius: 10, padding: 20, color: colors.text.primary, boxShadow: "0 12px 40px rgba(0,0,0,0.45)" }}>
            <h3 id="stop-trading-title" style={{ margin: 0, fontSize: 17, fontWeight: 700 }}>
              {stage === "choose" ? "Stop trading" : stage === "confirm" ? "Close everything now?" : stage === "allow" ? "Allow new trades again?"
                : st.closing ? "Closing everything" : "Close everything: result"}
            </h3>

            {stage === "choose" ? (
              <>
                <Choice title="No new trades today" text="No new LIVE trades. Open trades keep their stops and exits. Ends by itself at the start of the next trading day. PAPER trading goes on.">
                  {st.stopped
                    ? <span style={{ fontSize: 13, color: colors.text.muted }}>Already on: {st.text.replace("No new trades today, ", "")}.</span>
                    : <button type="button" autoFocus disabled={sending || !read} style={quietBtn} onClick={() => send(stopNewTrades, null)}>No new trades today</button>}
                </Choice>
                {/* ── UI_ONE_LOOK_20261225 ── (finding 20) */}
                <Choice title="Pause until I turn it on" text="No new LIVE trades, today or later, until you turn trading on again. Open trades keep their stops and exits. Some strategies pause their PAPER trades too.">
                  {tradingOn === false
                    ? <span style={{ fontSize: 13, color: colors.text.muted }}>Trading is paused. <button type="button" disabled={sending} style={link} onClick={() => turn(true)}>Turn it on</button></span>
                    : <button type="button" disabled={sending || tradingOn === null} style={quietBtn} onClick={() => turn(false)}>Pause trading</button>}
                </Choice>
                <Choice title="Close everything now" text="Exits every open LIVE position and takes no new trades today. Each strategy is switched to PAPER once it is flat.">
                  <button type="button" disabled={sending || !read} style={redLine} onClick={toConfirm}>Close everything…</button>
                </Choice>
              </>
            ) : null}

            {stage === "confirm" ? (
              <>
                <p style={line}>This closes these LIVE strategies now. Each strategy is switched to PAPER once it is flat. Switch it back to LIVE yourself for the next day.</p>
                <div style={{ marginTop: 14 }}>
                  {list ? list.map((r) => (
                    <Row key={r.id} name={nameOf(r.id)} note={r.legs.length ? plural(r.legs.length, "leg") : r.known === false ? "open positions could not be read" : "nothing open"}
                      right={!r.legs.length ? "" : r.pnl == null ? "P&L not known" : fmtInr(r.pnl)} rightColor={pnlColor(r.pnl)}
                      detail={[r.legs.map((l) => `${l.side} ${l.qty} ${l.symbol}`).join(", "), r.can_close ? "" : NOT_LIVE].filter(Boolean).join(". ")} />
                  )) : error ? null : <p style={line}>Reading open positions…</p>}
                  {list && !list.length ? <p style={line}>No strategy is in LIVE mode, and no LIVE position is open.</p> : null}
                  {list?.some((r) => r.legs.length) ? <p style={{ ...line, fontSize: 12, color: colors.text.muted }}>P&L since entry, before charges.</p> : null}
                </div>
              </>
            ) : null}

            {stage === "result" && job ? (
              <div style={{ marginTop: 14 }}>
                {job.rows.map((r) => {
                  const s = STATE[r.state] || STATE.unknown;
                  return <Row key={r.id} name={nameOf(r.id)} note={r.legs ? plural(r.legs, "leg") : ""} right={s.text} rightColor={s.color} detail={r.detail} />;
                })}
                {unread ? <p role="alert" style={{ ...line, color: colors.loss }}>Open positions could not be read at the end. Check Kite.</p> : null}
                {!job.rows.length ? <p style={line}>No strategy was in LIVE mode, so there was nothing to close.</p> : null}
                <p style={{ ...line, fontSize: 12, color: colors.text.muted }}>
                  {st.closing ? "You can close this window. It goes on by itself." : `Started at ${job.at}${job.ended ? `, finished at ${job.ended}` : cut ? ", interrupted by an app restart" : ""}.`}
                </p>
              </div>
            ) : null}

            {stage === "allow" ? (
              <p style={line}>
                Strategies may open LIVE trades again from now on. One whose entry time has passed today trades again on the next trading day.
                {st.by === "loss" ? " The loss limit does not stop trading a second time today, unless you change its amount." : ""}
                {st.limits?.close && !(st.fired || []).includes("close") ? ` It still closes everything at a loss of ₹${Number(st.limits.close).toLocaleString("en-IN")}.` : ""}
              </p>
            ) : null}

            {error ? <p role="alert" style={{ ...line, color: colors.loss }}>{error}</p> : null}

            <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", marginTop: 18, flexWrap: "wrap" }}>
              <button type="button" style={quietBtn} onClick={() => (stage === "confirm" ? open("choose") : setStage(null))}>
                {stage === "confirm" ? "Back" : stage === "result" ? "Close window" : "Cancel"}
              </button>
              {stage === "confirm" && list?.length ? <button type="button" disabled={sending} style={redBtn} onClick={() => send(closeEverything, "result")}>Close everything</button> : null}
              {stage === "result" && !st.closing && rows.some((r) => r.state === "still_open" || r.state === "unknown") ? <button type="button" style={redLine} onClick={toConfirm}>Try again…</button> : null}
              {stage === "allow" ? <button type="button" autoFocus disabled={sending} style={quietBtn} onClick={() => send(allowNewTrades, null)}>Allow new trades</button> : null}
            </div>
          </div>
        </div>, document.body) : null}
    </>
  );
}
