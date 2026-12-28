// frontend/src/components/panel/closing.js — ── UI_ONE_LOOK_20261225 ── (TD-360, finding 10)
// Closing one trade by hand: which buttons there are, what each one asks, what is sent and what became of it. These buttons place real orders,
// so what is sent is exactly what the old panels and the old KILL bar send. One confirmed press is one call: while a strategy is being closed,
// nothing else is sent for it, from whichever place (the panel, the Dashboard card). What happened is kept here, not in the panel: it is still
// there when the user has looked at another strategy in between.
import { getApiBase } from "../../api/base";
import { loadStrategySettings, saveStrategyConfig, squareOffIC, squareOffTSGV1, squareOffTSGV2 } from "../../api";
import { count, fmtMoney } from "../kit/format";
import { killWords, runKill } from "../KillSwitch";
import { HAS_CLOSE } from "./models";
import { BY_HAND, KITE, listWords } from "./words";

/* the bare call of the panels of Outrider, Ember and Breaker; they threw the answer away, here it is read */
const bare = (path) => async () => {
  const r = await fetch(`${getApiBase()}${path}`, { method: "POST" });
  if (!r.ok) throw new Error((await r.text()) || String(r.status));
  return r.json();
};
const CLOSE = {
  IC_V1: () => squareOffIC("IC_V1"), IC_V2: () => squareOffIC("IC_V2"), IC_V4: () => squareOffIC("IC_V4"), TSG_V1: squareOffTSGV1, TSG_V2: squareOffTSGV2,
  ORB_V1: bare("/api/orb_v1/square_off"), EMC_V1: bare("/api/emc_v1/square_off"), BB_V3: bare("/api/bb_v3/square_off") /* ── BB3_PAPER_20261226 ── */, SNX_V1: bare("/api/snx/square_off") /* ── SNX_V1_20261228 ── */, BRK_V1: bare("/api/brk/square_off"),
};
export const canClose = (id) => !!CLOSE[id];

/** close: its own route, the strategy stays as it is · kill: close and go to paper · off: its own route, then off · paper: go to paper with nothing open.
 *  open: null = nobody knows (the panel's answer could not be read); legs: how many are open. */
export function choices({ id, eligible, mode, book, open, legs }) {
  const one = !!open && legs > 0 && HAS_CLOSE.has(id);
  return [one && "close", eligible && (open === false ? "paper" : "kill"), one && !eligible && mode === "PAPER" && book === "PAPER" && "off"].filter(Boolean);
}
export const LABEL = { close: "Close this trade", kill: "Close it and go to paper", off: "Close it and turn off", paper: "Go to paper" };

/* ── what is being closed, and what became of it ── */
const NONE = { busy: null, broken: false, result: null }, store = new Map(), told = new Set();
export const closingOf = (id) => store.get(id) || NONE;
export const onClosing = (fn) => { told.add(fn); return () => told.delete(fn); };
const put = (id, v) => { store.set(id, v); told.forEach((fn) => fn()); };
export const dismiss = (id) => { if (closingOf(id).result) put(id, { ...closingOf(id), result: null }); };
/** the result of a KILL that was started elsewhere: another device, or this page before it was loaded again */
export const arrived = (id, report) => { if (!closingOf(id).busy) put(id, { ...NONE, result: { what: "kill", keys: [], report, at: Date.now() } }); };
/** the trade it was about is gone: what is open from now on is another one */
export const markGone = (id) => { const c = closingOf(id); if (c.result && !c.result.gone) put(id, { ...c, result: { ...c.result, gone: true } }); };
/** the app itself has said after this KILL that the strategy is on paper: once it is LIVE again, the result speaks of the past */
export const markPaper = (id) => { const c = closingOf(id); if (c.result && !c.result.paper) put(id, { ...c, result: { ...c.result, paper: true } }); };
export const forget = () => { store.clear(); told.forEach((fn) => fn()); };

/** The user's own Settings page saves like this: all of the stored settings, here with only the mode changed. */
async function turnOff(id) {
  try {
    const cfg = await loadStrategySettings(id), r = await saveStrategyConfig(id, { ...cfg, trade_execution_mode: "OFF" });
    return r?.saved?.trade_execution_mode === "OFF" ? "done" : "failed";
  } catch { return "failed"; }
}
/** Called after the question has been answered. keys: the legs that are open now. */
export async function closeNow(id, what, keys) {
  if (closingOf(id).busy) return;
  put(id, { ...NONE, busy: what });
  const r = { what, keys };
  if (what === "kill" || what === "paper") r.report = await runKill(id, () => put(id, { ...NONE, busy: what, broken: true }));
  else {
    try { r.answer = await CLOSE[id](); } catch (e) { r.thrown = { refused: !!e?.controlRefused, text: String(e?.message || e) }; }
    if (what === "off" && r.answer?.ok && r.answer.closed > 0) r.off = await turnOff(id);
  }
  put(id, { ...NONE, result: { ...r, at: Date.now() } });
}

/* ── the words ── */
const stays = (name, mode, book) => (mode === "OFF" ? `${name} is off, so it opens no new trade` : `${name} stays ${(mode || book) === "LIVE" ? "LIVE" : "on PAPER"}`);
/** what the strategy does when only this trade is closed. done: it makes no more trades today; undefined = not known here */
const after = ({ name, mode, book, done }) => `${stays(name, mode, book)}${mode === "OFF" || done === undefined ? "" : done ? " and makes no new trade today" : " and may trade again today"}.`;
const NEXT = {
  close: after, kill: ({ name }) => `${name} is on PAPER afterwards: no more LIVE trades until you set it to LIVE in Settings.`,
  off: ({ name }) => `${name} is off afterwards: no new trades until you turn it on in Settings.`,
};
const SHORT = { close: after, kill: () => "no more LIVE trades until you set it to LIVE in Settings.", off: () => "no new trades until you turn it on in Settings." };

/** The one question. whats: the choices it offers; legs: their names (none on the Dashboard card); n: how many are open; pnl may be unknown. */
export function question(whats, { name, mode, book, done, legs = [], n, pnl, known = true, coming = false }) {
  if (whats[0] === "paper") return { title: `Put ${name} on paper now?`, text: `The app shows no open trade. If there is one after all, or an order is on its way, it is closed too, with real orders.\n\n${name} makes no more LIVE trades until you set it to LIVE in Settings.`, buttons: [["Go to paper", "paper", "danger"]] };
  const open = !known ? "The app cannot read right now what is open. Everything of this strategy is closed at the market price."
    : n ? `${count(n, "leg")} ${n === 1 ? "is" : "are"} open, ${pnl === null ? "its P&L is not known right now" : `${fmtMoney(pnl)} ${legs.length ? "before charges" : "right now"}`}${legs.length ? `:\n${listWords(legs)}.` : "."}`
    : coming ? "It is going in right now. Its orders are finished or taken back first, then everything is closed." : "";
  // book is PAPER only when every open part of the trade is on paper (models.js)
  const how = !known || book !== "PAPER" ? "This sends real orders at the market price." : whats.includes("kill") ? "It is a paper trade, so no order is sent for it. An order that is still on its way is cancelled." : "It is a paper trade, so no order is sent.", c = { name, mode, book, done };
  return { title: `Close ${name} now?`, cancel: "Stay in the trade", buttons: whats.map((w) => [LABEL[w], w, "danger"]),
    text: [[open, how].filter(Boolean).join(legs.length ? "\n" : " "), whats.length > 1 ? whats.map((w) => `${LABEL[w]}: ${SHORT[w](c)}`).join("\n") : NEXT[whats[0]](c)].join("\n\n") };
}
/** What was asked about is not what is open now: nothing is sent, and there is no button in this window that a finger could still hit. */
export const CHANGED = { title: "What is open has changed", text: "Nothing was sent. Look at the trade again, then press the button once more.", cancel: "OK" };
export const AWAY = { title: "The question was closed", text: "The app was in the background, and what is open may have changed. Nothing was sent. Look at the trade again, then press the button once more.", cancel: "OK" };
/** The card's button found nothing that could close it. told: the app answered that this strategy cannot be closed this way now. */
export const cannot = (name, told, mode) => ({ title: `Close ${name} now?`, cancel: "OK", text: told
  ? `${name} is ${mode === "OFF" ? "off" : "on PAPER"} now, so the app cannot close this LIVE trade from here. It goes on watching it.\n\nTo close it now, ${BY_HAND}.`
  : `The app cannot say right now whether it can close this trade. Nothing was sent. Try again in a moment, or ${BY_HAND}.` });
export const busyWords = (what) => (what === "kill" || what === "paper" ? "Closing… this can take a few seconds, and up to three minutes while an order is still on its way." : "Closing… this can take a few seconds.");
/** the line beside the buttons */
export function lineWords(whats, { mode, book, done }) {
  if (whats.length > 1) return `The first keeps the strategy ${(mode || book) === "LIVE" ? "live" : "on"}: ${done ? "it makes no new trade today" : "it may trade again today"}.`;
  return whats[0] === "kill" ? "The strategy is on paper afterwards, until you set it to LIVE in Settings." : whats[0] === "close" ? (mode === "OFF" ? "The strategy is off: it opens no new trade." : `The strategy stays on: ${done ? "it makes no new trade today" : "it may trade again today"}.`) : "";
}

/** What became of it: { tone good | info | warn | bad, title, text, lines }. left: how many of the legs that were open then are open now, null = not known. */
export function resultWords(r, { name, admin = false, mode, book, left, now, done }) {
  const say = (tone, title, text = "", lines = []) => ({ tone, title, text, lines }), live = book !== "PAPER", closed = r.gone || left === 0;
  if (r.report) return killWords(r.report, { name, admin });
  const still = r.what === "off" && r.off !== "done" ? ` ${name} is still on PAPER.` : "", raw = (t) => (admin && t ? [String(t)] : []);
  if (r.thrown?.refused) return say("bad", "Nothing was sent, and nothing was closed.", r.thrown.text);
  if (r.thrown) return closed ? say("good", "Closed.", `The app gave no answer, but the trade is no longer open here.${still}`) : say("bad", "The app did not answer.", `The trade may still be open. Look here${live ? ` and in ${KITE}` : ""} before you try again.${still}`, raw(r.thrown.text));
  const a = r.answer || {}, why = a.error || a.detail || a.reason;
  if (!a.ok) {
    if (/^runtime not/.test(String(why || ""))) return say("bad", "It was not closed: the strategy is not running.", `${live ? `C${BY_HAND.slice(1)}.` : "Try again when it runs."}${still}`);
    return say("bad", "It was not closed.", `Try again${live ? `, and look in ${KITE}` : ""}.${still}`, raw(why));
  }
  // ── SNX_LIVE_SAFE_20261228 ── sale: its sale has no end yet (Sphinx)
  if (!(a.closed > 0) && a.sale && !closed) return say("warn", "Its sale is not confirmed yet.", "The app asks Zerodha again, and sells by itself what is left. Do not sell it in Kite meanwhile, or it may be sold twice.");
  if (!(a.closed > 0)) return closed ? say("good", "It was already closed.", still.trim())
    : say("bad", "Nothing was closed.", `${live ? `An order may still be on its way, or the app could not read your positions at the broker just now. Try again in a minute, or ${BY_HAND}.` : "Try again in a minute."}${still}`);
  if (!closed && left === null) return now - r.at > 60000 ? say("bad", "The orders to close are out, but it is not known whether everything is closed.", `The app cannot read it right now.${live ? ` Look in ${KITE}.` : ""}`) : say("info", "The orders to close are out.", "The app reads what is still open.");
  if (!closed) return now - r.at > 60000 ? say("bad", `${count(left, "leg")} ${left === 1 ? "is" : "are"} still open after a minute.`, `The app keeps trying.${live ? ` Look in ${KITE} too.` : ""}`) : say("info", "The orders to close are out.", `Waiting for ${count(left, "leg")} to close.`);
  // ── SNX_LIVE_SAFE_20261228 ── waits: a real buy of this trade has no end yet (Sphinx)
  if (a.waits) return say("warn", "Closed, but its buy order is not confirmed yet.", `What it still buys is sold at once. If ${name} goes on waiting for it, look at Orders in Kite.`);
  if (r.what === "off") return r.off === "done" ? say("good", "Closed.", `${name} is off now. You can turn it on again in Settings.`) : say("bad", "Closed.", "The strategy is still on PAPER, turn it off in Settings.");
  return say("good", "Closed.", after({ name, mode, book, done }));
}
