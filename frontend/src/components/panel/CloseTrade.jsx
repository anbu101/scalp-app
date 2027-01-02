// frontend/src/components/panel/CloseTrade.jsx — ── UI_ONE_LOOK_20261225 ── (TD-360, finding 10)
// The buttons that close one trade, their one question and what happened: under the legs of the one panel (useClose) and on the Dashboard's
// card (CloseOnCard). What they send and every answer in words: closing.js. Nothing is sent before the question is answered.
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import { useCarScreen } from "../../hooks/useCarScreen";
import { alpha, colors } from "../../tokens";
import { askKill, killWords, useKill } from "../KillSwitch";
import { Button, Notice, useAsk } from "../kit/ui";
import { AWAY, CHANGED, LABEL, arrived, busyWords, canClose, cannot, choices, closeNow, closingOf, dismiss, lineWords, markGone, markPaper, onClosing, question, resultWords } from "./closing";

const useClosing = (id) => useSyncExternalStore(onClosing, useCallback(() => closingOf(id), [id]));
/* the strategies that go in once a day: a trade of today is today's last one */
const ONCE = /^(IC|TSG)_/;

/** Asks, and gives the answer only while it still fits: sig says what is open. When that changes, or the page was in the background (a locked phone),
 *  the question makes room for one that explains it, and the answer is null. The next press asks again with the right words. */
function useAskAbout(sig) {
  const { ask, dialog } = useAsk(), now = useRef(sig), asked = useRef(null);
  useEffect(() => { now.current = sig; if (asked.current !== null && asked.current !== sig) { asked.current = null; ask(CHANGED); } }, [sig, ask]);
  useEffect(() => {
    const away = () => { if (document.hidden && asked.current !== null) { asked.current = null; ask(AWAY); } };
    document.addEventListener("visibilitychange", away);
    return () => document.removeEventListener("visibilitychange", away);
  }, [ask]);
  const askAbout = useCallback(async (q, about) => {
    if (now.current !== about) { ask(CHANGED); return null; }
    asked.current = about;
    const a = await ask(q);
    if (asked.current !== about) return null;     // it has made room
    asked.current = null;
    if (a && now.current !== about) { ask(CHANGED); return null; }
    return a;
  }, [ask]);
  return { ask, askAbout, dialog };
}

/** Watches one result: when its trade is gone it is over, and a good one makes room when a new trade opens. open: null = not known. The Dashboard's list and
 *  the panel are read at different times: a trade counts as new only after the panel itself has seen none. */
function useOutcome(id, result, left, open) {
  useEffect(() => { if (result && !result.gone && left === 0 && !result.report) markGone(id); }, [id, result, left]);
  const over = !!result?.gone, none = useRef(false);
  useEffect(() => { if (!over) none.current = false; else if (open === false) none.current = true; else if (open && none.current) dismiss(id); }, [id, over, open]);
}

function Result({ w, onDismiss, phone }) {
  return (
    <Notice data-testid="close-result" data-tone={w.tone} role={w.tone === "bad" ? "alert" : undefined} tone={w.tone === "bad" ? "bad" : w.tone === "warn" ? "warn" : "info"} title={w.title}
      text={<>{w.text}{w.lines.map((l) => <span key={l} style={{ display: "block", marginTop: 3 }}>{l}</span>)}</>} style={{ marginTop: 12, padding: "8px 14px", borderRadius: 10 }}>
      {w.tone === "info" || !onDismiss ? null : <Button big={phone} onClick={onDismiss}>Dismiss</Button>}
    </Notice>
  );
}

/** For the panel. m: the strategy's model, null while nothing could be read. → { end: for its waiting line, row: for the place under the legs } */
export function useClose({ id, name, admin, m, phone, onDone }) {
  const { elig, poll, report, setReport } = useKill(id), { busy, broken, result } = useClosing(id), known = !!m && m.known !== false, legs = (m?.legs || []).filter((l) => l.open && !l.sim && !l.paper), running = busy || (elig?.in_flight ? "kill" : null);
  const sig = JSON.stringify([id, m?.mode, m?.book, known, m?.open, m?.stamp, legs.map((l) => [l.key, l.name, l.expiry, l.qty, l.entry])]), { askAbout, dialog } = useAskAbout(sig);
  const whats = choices({ id, eligible: !!elig?.eligible, mode: m?.mode, book: m?.book, open: known ? m.open : null, legs: legs.length }), ctx = { name, admin, mode: m?.mode, book: m?.book, done: m?.done };
  const left = !known ? null : result?.keys ? legs.filter((l) => result.keys.includes(l.key)).length : m.count ?? legs.length;   // null: nobody knows
  useOutcome(id, result, left, known ? !!m.open : null);
  useEffect(() => { if (report) { arrived(id, report); setReport(null); } }, [id, report, setReport]);
  // "… is on PAPER now" goes when the strategy is LIVE again. elig.asked: only an answer from after the KILL counts. What is left at the broker stays until it is dismissed.
  useEffect(() => {
    const p = result?.report;
    if (p?.mode_waits && !p.left?.length && elig?.asked > result.at && ["PAPER", "OFF"].includes(elig.mode)) { dismiss(id); return; }   // ── SETTINGS_KEPT_20270102 ── it is there now
    if (!p?.mode_flipped || p.left?.length || !elig || !(elig.asked > result.at)) return;
    if (!elig.eligible) markPaper(id); else if (result.paper) dismiss(id);
  }, [id, result, elig]);
  // a good result has been read when the user goes on to another strategy
  useEffect(() => () => { const r = closingOf(id).result; if (r && resultWords(r, { name: "", left: r.gone ? 0 : 1, now: Date.now() }).tone === "good") dismiss(id); }, [id]);
  const press = async (w) => {
    const a = await askAbout(question([w], { ...ctx, legs: legs.map((l) => l.name[0].toLowerCase() + l.name.slice(1)), n: legs.length || m?.count || 0, pnl: m?.pnl ?? null, known, coming: !!m?.open }), sig);
    if (a !== w) return;
    await closeNow(id, w, legs.map((l) => l.key));
    poll(); onDone?.();
  };
  const w = broken ? killWords({ broken }, ctx) : result && resultWords(result, { ...ctx, book: m?.book || result.book, left, now: Date.now() });
  const flat = whats[0] === "paper", key = (x) => <Button key={x} kind={x === "paper" ? "quiet" : "danger"} big={phone} disabled={!!running} onClick={() => press(x)} style={phone && x !== "paper" ? { flex: "1 1 100%" } : null}>{LABEL[x]}</Button>;
  return {
    end: flat && !running ? key("paper") : null,
    row: (
      <>
        {((whats.length > 0 && !flat) || running) && (
          <div data-testid="close-trade" style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: "8px 10px", marginTop: 14 }}>
            {!flat && whats.map(key)}
            <span style={{ fontSize: 13, lineHeight: "19px", color: colors.text.tertiary, marginLeft: phone ? 0 : 4 }}>{running ? busyWords(running) : lineWords(whats, ctx)}</span>
          </div>
        )}
        {w && <Result w={w} phone={phone} onDismiss={broken ? null : () => dismiss(id)} />}
        {dialog}
      </>
    ),
  };
}

/** What happened, in a window of its own: the card has no room, and must not grow. It follows the trade while it is open. */
function ResultWindow({ w, onClose }) {
  useEffect(() => {
    const esc = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [onClose]);
  return createPortal(
    <div role="dialog" aria-modal="true" aria-label={w.title} data-testid="close-window" onClick={(e) => e.target === e.currentTarget && onClose()}
      style={{ position: "fixed", inset: 0, zIndex: 10000, background: alpha("#000000", 60), display: "flex", alignItems: "center", justifyContent: "center", padding: 16, fontFamily: "var(--c-font-ui)" }}>
      <div style={{ width: "100%", maxWidth: 440, maxHeight: "100%", overflowY: "auto", boxSizing: "border-box", background: colors.bg.secondary, border: `1px solid ${w.tone === "bad" ? colors.loss : colors.border.medium}`, borderRadius: 14, padding: 20, color: colors.text.primary, boxShadow: "0 12px 40px var(--c-shadow)" }}>
        <h3 style={{ margin: 0, fontSize: 17, fontWeight: 700, lineHeight: 1.35 }}>{w.title}</h3>
        {[w.text, ...w.lines].filter(Boolean).map((t) => <div key={t} style={{ fontSize: 14, lineHeight: "21px", color: colors.text.secondary, marginTop: 10 }}>{t}</div>)}
        <div style={{ display: "flex", justifyContent: "flex-end", marginTop: 18 }}><Button autoFocus onClick={onClose}>OK</Button></div>
      </div>
    </div>, document.body);
}

/** "Close…" at the end of the last line of a card in a trade. It asks the app what is possible only when it is pressed. */
export function CloseOnCard({ id, name, row, twin, compact }) {
  const car = useCarScreen(), { busy, broken, result } = useClosing(id), [mine, setMine] = useState(false), [read, setRead] = useState(false), [asking, setAsking] = useState(false), alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  const open = row.state === "OPEN" && row.open_legs > 0, left = mine && mine !== row.book ? null : open ? row.open_legs : 0, mode = row.mode === "PAPER_LIVE" ? "LIVE" : row.mode, done = ONCE.test(id) ? !row.carried : false;
  // the paper copy of an open LIVE trade has no button: the strategy holds one trade, the LIVE one, and that is what would be closed
  const none = row.book === "PAPER" && (!canClose(id) || (twin?.book === "LIVE" && twin.state === "OPEN"));
  const sig = JSON.stringify([id, mode, row.book, open, none, row.open_legs, row.first_entry_ts, row.last_event?.ts]), last = useRef(null), { ask, askAbout, dialog } = useAskAbout(sig);
  useEffect(() => { last.current = { row, mode, done, sig, there: open && !none }; });
  useOutcome(id, mine ? result : null, left, null);     // what the panel did is the panel's to follow
  const close = useCallback(() => { if (broken) { setRead(true); return; } setMine(false); if (closingOf(id).result && resultWords(closingOf(id).result, { name: "", left: closingOf(id).result.gone ? 0 : 1, now: Date.now() }).tone === "good") dismiss(id); }, [id, broken]);
  if (car || ((!open || none) && !mine && !dialog)) return null;
  const press = async () => {
    if (asking || busy) return;
    setAsking(true);
    const e = await askKill(id);
    if (!alive.current) return;
    setAsking(false);
    const { row: r, mode: md, done: dn, sig: about, there } = last.current;     // the card may have changed while the app was asked
    if (!there) { ask(CHANGED); return; }
    const whats = choices({ id, eligible: !!e?.eligible && r.book === "LIVE", mode: md, book: r.book, open: true, legs: r.open_legs });
    if (!whats.length) { ask(cannot(name, !!e && !e.eligible && e.mode !== "UNKNOWN", e?.mode || md)); return; }   // ── SETTINGS_KEPT_20270102 ── UNKNOWN: its settings cannot be read
    const a = await askAbout(question(whats, { name, mode: md, book: r.book, done: dn, n: r.open_legs, pnl: r.ltp_missing ? null : r.unrealised ?? null }), about);
    if (!a) return;
    setMine(last.current.row.book); setRead(false);
    await closeNow(id, a);
  };
  const w = mine && (broken ? !read && killWords({ broken }, { name }) : result && resultWords(result, { name, mode, book: mine, left, now: Date.now(), done }));
  return (
    <>
      {open && !none && (
        <button type="button" data-testid="card-close" disabled={!!busy || asking} onClick={press} title={`Close ${name}'s trade`}
          style={{ font: "inherit", border: 0, background: "transparent", cursor: busy ? "progress" : "pointer", padding: "0 0 0 12px", minHeight: compact ? 44 : 32, margin: compact ? "-14px 0" : "-8px 0", flexShrink: 0, color: colors.text.secondary }}>
          <span style={{ display: "inline-block", fontSize: 12, fontWeight: 600, lineHeight: "20px", padding: "0 10px", borderRadius: 6, border: `1px solid ${colors.border.light}`, opacity: busy || asking ? 0.6 : 1 }}>{busy ? "Closing…" : "Close…"}</span>
        </button>
      )}
      {dialog}
      {w && <ResultWindow w={w} onClose={close} />}
    </>
  );
}
