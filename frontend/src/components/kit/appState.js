// frontend/src/components/kit/appState.js — ── UI_SAY_IT_20261225 ── (TD-356)
// One set of words for three questions, the same in the header, the bottom bar, the phone and the Dashboard:
//   Is trading on?            Trading on · Trading paused · No new trades today
//   Is the broker signed in?  Zerodha · Zerodha signed out · Zerodha not set up      (Angel One the same)
//   Is the market open?       Market open · Market closed
// h = the health App.jsx reads every 5 s; trading = the Trading switch (useTradingSwitch): true, false or null (not read yet);
// session = the market is open now. Every broker login ends at night, so a signed-out broker is red only while the market is open.
// tone: good · warn (needs you) · bad (something does not work) · idle (nothing to say yet).
// Plain JS without imports: frontend/scripts/test_kit_state.mjs runs it in node.

export function brokerWord(name, configured, connected, session = true) {
  if (connected) return { word: name, tone: "good" };
  return configured === false ? { word: `${name} not set up`, tone: "warn" } : { word: `${name} signed out`, tone: session ? "bad" : "warn" };
}

export function tradingWord(h, trading) {
  if (trading === false) return { word: "Trading paused", tone: "warn" };
  if (h.stoppedToday) return { word: "No new trades today", tone: "warn" };   // the Stop button or the loss limit
  return trading ? { word: "Trading on", tone: "good" } : { word: "Trading …", tone: "idle" };
}

/** The one word of the header and of the phone's tab bar: the worst of what is known. */
export function headWord(h, trading, session = true) {
  if (!h.loaded) return { word: "Starting …", tone: "idle" };
  if (!h.backendUp) return { word: "No connection", tone: "bad" };
  const z = brokerWord("Zerodha", h.zerodhaConfigured, h.zerodhaConnected, session);
  if (z.tone !== "good") return z;
  if (h.angelConfigured && !h.angelConnected) return brokerWord("Angel", true, false, session);
  return tradingWord(h, trading);
}

/** The lines on the Dashboard, one for each thing that is off, each with the button that fixes it.
    before: a trading day before 09:15; panel: "Ready for the open" is on this page and carries these rows and buttons until then.
    After the close, at the weekend and on a holiday a signed-out broker is not news. paperToo: see pausesPaper. */
export function offLines(h, trading, { session = false, before = false, panel = false, paperToo = false } = {}) {
  if (!h.loaded || !h.backendUp || (before && panel)) return [];
  const out = [];
  const signedOut = (id, title, text, action) => {
    if (session || before) out.push({ id, tone: session ? "bad" : "warn", title, text: session ? text : "Log in before the market opens at 09:15.", action });
  };
  if (h.zerodhaConfigured && !h.zerodhaConnected) signedOut("zerodha", "Zerodha is signed out.", "Live orders cannot be placed or closed until you log in.", "Log in to Zerodha");
  if (h.angelConfigured && !h.angelConnected) signedOut("angel", "Angel One is signed out.", "Live orders there cannot be placed or closed until it is logged in again.", "Log in to Angel One");
  if (trading === false && h.zerodhaConfigured) {
    out.push({ id: "trading", tone: "warn", title: "Trading is paused.", text: `No new live trades. Open trades keep their stops and still exit.${paperToo ? " Some strategies pause their paper trades too." : ""}`, action: "Turn trading on" });
  }
  return out;
}

/** These read the switch before a PAPER entry too (paper_trade_recorder.py, signal_router.py, ic_group_manager.py, scalp_v3_manager.py,
    scalpv5_manager.py, ha_tick_engine.py); in all others paper trades go on while trading is paused. */
const PAPER_PAUSES = new Set(["SCALP_V1", "SCALP_V3", "SCALP_V5", "IC_V1", "IC_V2", "IC_V4", "HA_V1", "BB_V1", "BB_V2"]);
/** Is one of them on paper now? fleet = the answer of /api/fleet/today. */
export const pausesPaper = (fleet) => [...(fleet?.strategies || []), ...(fleet?.idle || [])].some((r) => PAPER_PAUSES.has(r.id) && /PAPER/.test(r.mode || ""));

/** A login reads "signed out" for a moment while its token is renewed: only the second such answer in a row counts. → [signed in, answers in a row] */
const login = (was, outs = 0, now) => (now === null ? [was, outs] : now ? [true, 0] : [was === true && outs === 0, outs + 1]);

/** The next health from one round of reads. A read that failed keeps the last answer: one slow call must not say "signed out". */
export function nextHealth(prev, { status, zerodha, balance, angel, angelFunds, guard }) {
  const up = status?.backend === "UP";
  const [zIn, zOuts] = login(prev.zerodhaConnected, prev.zOuts, zerodha ? zerodha.connected === true && zerodha.session_expired !== true : null);
  const [aIn, aOuts] = login(prev.angelConnected, prev.aOuts, angel ? angel.connected === true : null);
  return {
    loaded: true,
    backendUp: up,
    engineRunning: status?.engine === "RUNNING",
    zerodhaConfigured: zerodha ? zerodha.configured !== false : prev.zerodhaConfigured,
    zerodhaConnected: zIn, zOuts,
    accountBalance: typeof balance?.net === "number" ? balance.net : null,
    angelConfigured: angel ? angel.configured === true && angel.enabled !== false : prev.angelConfigured,
    angelConnected: aIn, aOuts,
    angelBalance: typeof angelFunds?.available === "number" ? angelFunds.available : null,
    stoppedToday: guard ? guard.stopped === true : prev.stoppedToday,
  };
}
