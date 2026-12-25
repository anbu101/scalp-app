/* frontend/src/components/LiveConfirm.jsx — ── LIVE_CONFIRM_20261224 ── (TD-340)
 *
 * The question before a save that puts more real money at risk (what asks: liveConfirmRules.js). Used by every page that
 * can save a mode or lots: Settings, the standard users' lots page, Setup and Fleet Support.
 *
 *   const { askSave, ask, dialog } = useLiveConfirm();      // and render {dialog} once on the page
 *   if (!(await askSave(id, form))) return;                 // Cancel: the form stays as typed, nothing is saved
 *
 * askSave reads the strategy's saved settings from the app at that moment, so a mode the KILL switch has set back to
 * PAPER since the page was opened counts as PAPER. ask takes the saved settings as given (Fleet Support). Both answer
 * true straight away when there is nothing to ask. The lines on the login and the trading switch use what the app
 * already knows; nothing is asked of the broker.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { getStrategyConfig, getZerodhaStatus, getGlobalConfig } from "../api";
import { getApiBase } from "../api/base";
import { stratName } from "../strategies/displayNames";
import { colors, alpha } from "../tokens";
import { liveChange, lineText, lotsProblem, modeText } from "./liveConfirmRules";

const READ_MS = 5000;   // a read that takes longer counts as not read (LIVE then asks)

const read = (promise) => Promise.race([promise.catch(() => null), new Promise((r) => { setTimeout(() => r(null), READ_MS); })]);
const acc2 = (what) => read(fetch(`${getApiBase()}/api/acc2/${what}`).then((r) => (r.ok ? r.json() : null)));

export function useLiveConfirm() {
  const [question, setQuestion] = useState(null);
  const busy = useRef(false);   // one question at a time: a second press of Save while it is open does nothing

  const show = useCallback((q) => new Promise((resolve) => {
    setQuestion({ ...q, answer: (yes) => { setQuestion(null); resolve(yes); } });
  }), []);

  /** saved = the settings now, or null when they could not be read; where = " on <machine>"; tradeOn = that machine's switch. */
  const ask = useCallback(async ({ id, saved, next, where = "", tradeOn, broker = "ZERODHA", account }) => {
    const name = stratName(id, false);
    const problem = saved ? lotsProblem(id, saved, next) : "";
    if (problem) { await show({ name, where, problem }); return false; }
    const change = liveChange(id, saved, next);
    return change ? show({ name, where, tradeOn, broker, account, change }) : true;
  }, [show]);

  /** account = the broker that is picked in the form and saved after a yes (UI_SAY_IT_20261225): the question names it. */
  const askSave = useCallback(async (id, next, account) => {
    if (busy.current) return false;
    busy.current = true;
    try {
      const saved = await read(getStrategyConfig(id));
      const acc = !account && liveChange(id, saved, next) && await acc2("bindings");   // only for a question: other saves do not wait for it
      return await ask({ id, saved, next, account, broker: account || acc?.bindings?.[id] });
    } finally { busy.current = false; }
  }, [ask]);

  return { askSave, ask, dialog: question && <LiveConfirmDialog q={question} /> };
}

/** The broker's login and the trading switch, as [good, text] lines; what is not known is left out. */
function useReady({ change, where, tradeOn, broker }) {
  const [ready, setReady] = useState([]);
  useEffect(() => {
    if (!change) return undefined;
    let gone = false;
    const angel = broker === "ANGELONE";
    const name = angel ? "Angel One" : "Zerodha";
    (async () => {
      const [login, cfg] = where ? [null, { trade_on: tradeOn }]
        : await Promise.all([angel ? acc2("status") : read(getZerodhaStatus()), read(getGlobalConfig())]);
      if (gone) return;
      setReady([
        // ── UI_SAY_IT_20261225 ── (TD-356) the same words as the header and the Dashboard
        typeof login?.connected === "boolean" && [login.connected, login.connected ? `${name} is signed in.` : `${name} is signed out: log in before the market opens.`],
        typeof cfg?.trade_on === "boolean" && [cfg.trade_on, cfg.trade_on ? "Trading is on." : "Trading is paused: no new live trades until it is turned on."],
      ].filter(Boolean));
    })();
    return () => { gone = true; };
  }, [change, where, tradeOn, broker]);
  return ready;
}

const button = { padding: "8px 16px", borderRadius: 6, border: "none", fontSize: 13, fontWeight: 600, cursor: "pointer", minHeight: 36 };
const para = { fontSize: 13, lineHeight: 1.5, color: colors.text.secondary, margin: "12px 0 0" };

function LiveConfirmDialog({ q }) {
  const { name, where, problem, change, answer } = q;
  const [typed, setTyped] = useState("");
  const ready = useReady(q);
  useEffect(() => {
    const esc = (e) => { if (e.key === "Escape") answer(false); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [answer]);

  const need = change?.type;
  const matches = !need || typed.trim() === String(need);
  const row = (label, value) => (
    <div key={label} style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: "2px 12px", padding: "6px 0" }}>
      <span style={{ fontSize: 12, color: colors.text.muted }}>{label}</span>
      <span style={{ fontSize: 13, fontWeight: 600, color: colors.text.primary, fontVariantNumeric: "tabular-nums" }}>{value}</span>
    </div>
  );
  return (
    <div role="dialog" aria-modal="true" aria-labelledby="live-confirm-title" data-testid="live-confirm"
      onClick={(e) => e.target === e.currentTarget && answer(false)}
      style={{ position: "fixed", inset: 0, zIndex: 10000, background: alpha("#000000", 60), display: "flex", alignItems: "center",
        justifyContent: "center", padding: 16 }}>
      <form onSubmit={(e) => { e.preventDefault(); if (change && matches) answer(true); }}
        style={{ width: "100%", maxWidth: 440, maxHeight: "100%", overflowY: "auto", background: colors.bg.secondary, border: `1px solid ${colors.border.medium}`,
          borderRadius: 10, padding: 20, color: colors.text.primary, boxShadow: "0 12px 40px rgba(0,0,0,0.45)" }}>
        <h3 id="live-confirm-title" style={{ margin: 0, fontSize: 17, fontWeight: 700 }}>
          {problem ? `${name}${where}: not saved` : change.turnsLive ? `Turn LIVE on for ${name}${where}?`
            : `More LIVE ${change.lines.some((l) => l.from !== l.to) ? "lots" : "quantity"} for ${name}${where}?`}
        </h3>
        {problem ? <p style={para}>{problem}</p> : (
          <>
            <div style={{ marginTop: 12, padding: "4px 12px", borderRadius: 6, background: colors.bg.tertiary }}>
              {row("Mode", change.turnsLive && change.was ? `${modeText(change.was)} → ${modeText(change.now)}` : modeText(change.now))}
              {change.lines.map((l) => row(l.label, lineText(l, change)))}
            </div>
            <p style={{ ...para, color: colors.text.primary }}>
              {change.turnsLive ? `Real orders will be sent to ${where ? "that machine's broker" : q.broker === "ANGELONE" ? "Angel One" : "Zerodha"} from the next entry.`
                : `Real orders use the new size from the next entry${q.account ? `, and then go to ${q.account === "ANGELONE" ? "Angel One" : "Zerodha"}` : ""}.`}
            </p>
            {ready.map(([good, text]) => (
              <div key={text} style={{ fontSize: 12, lineHeight: 1.5, marginTop: 4, color: good ? colors.text.secondary : colors.warning }}>
                {good ? "✓" : "!"} {text}
              </div>
            ))}
            {need && (
              <label style={{ display: "block", ...para }}>
                Type <b style={{ color: colors.text.primary }}>{need}</b>, the {change.highest ? "highest new " : "new "}number of lots, to confirm:
                <input data-testid="live-confirm-typed" value={typed} onChange={(e) => setTyped(e.target.value)} autoFocus inputMode="numeric" autoComplete="off"
                  style={{ display: "block", width: 120, marginTop: 6, padding: "8px 10px", borderRadius: 6, fontSize: 16, background: colors.bg.input,
                    color: colors.text.primary, border: `1px solid ${colors.border.light}` }} />
                {typed.trim() !== "" && !matches && (
                  <span style={{ display: "block", fontSize: 12, marginTop: 4, color: colors.warning }}>Does not match: the new number is {need}.</span>
                )}
              </label>
            )}
          </>
        )}
        <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", marginTop: 18, flexWrap: "wrap" }}>
          <button type="button" onClick={() => answer(false)} autoFocus={!need} data-testid="live-confirm-cancel"
            style={{ ...button, background: colors.bg.tertiary, color: colors.text.secondary, border: `1px solid ${colors.border.medium}` }}>{problem ? "Close" : "Cancel"}</button>
          {!problem && (
            <button type="submit" disabled={!matches} data-testid="live-confirm-ok"
              style={{ ...button, background: colors.danger, color: "#fff", ...(matches ? {} : { opacity: 0.45, cursor: "not-allowed" }) }}>Confirm</button>
          )}
        </div>
      </form>
    </div>
  );
}
