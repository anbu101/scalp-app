/**
 * KILL SWITCH — per-strategy emergency stop (2026-07-26)
 *
 * Intended path: src/components/KillSwitch.jsx
 *
 * Mounted ONCE by StrategyHost above the focused strategy panel — no
 * per-panel edits anywhere (BB panel untouched). Self-contained:
 *
 *   - Polls /api/kill/eligibility (10s). Renders NOTHING unless the
 *     strategy is killable: mode LIVE, or (IC) a LIVE group riding under a
 *     non-LIVE config. So the button simply never exists for paper-only
 *     strategies — no dead controls.
 *   - TWO-TAP arm/confirm with a 5s disarm timer + inline banners
 *     (window.confirm is silently blocked in Tauri's webview).
 *   - Fires POST /api/kill/{sid}; renders the report: closed count, and on
 *     an incomplete kill the per-item detail (stuck GTT ids, still-open
 *     rows) with "mode NOT flipped — retry" messaging. The backend never
 *     flips to PAPER unless verifiably flat, so a red result here means
 *     real exposure remains.
 *   - On success the next eligibility poll hides the bar (mode is PAPER).
 *   - ── ACCOUNT_GUARD_20261224 ── (DEF-265, DEF-266) the trades are closed, but the
 *     broker still has something of them (`left`): it is on PAPER already, and this
 *     says what to look at in Kite. `checked` false: the broker could not be asked.
 *   - ── ACCOUNT_GUARD_20261224 ── a KILL can take up to three minutes. When its answer
 *     cannot reach this page (a locked phone, another strategy opened meanwhile), the
 *     poll brings it: `last` is what the strategy's last KILL said, with a number.
 *   - ── UI_SAY_IT_20261225 ── (TD-356) the report's lines are the strategies' own notes: engines,
 *     legs by id, names of rules. Only the admin reads them as they are; everybody else gets the
 *     code name and, from the same report, what is still open and what to do (plainLines).
 *   - ── UI_ONE_LOOK_20261225 ── (TD-360, finding 10) the bar below stays for the old panels, as it
 *     was. The one panel (components/panel) uses the logic, useKill() and runKill(), and says every
 *     answer in the words of killWords(). An app that sends `last` with its answer to the poll (what
 *     the last KILL said, with a number) also brings the result of a KILL whose connection broke off.
 *   - ── SETTINGS_KEPT_20270102 ── (DEF-466) `mode_waits`: everything is closed, but the strategy's settings could
 *     not be read, so the switch to PAPER waits. The app does it by itself and opens no new LIVE trade before it.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { getKillEligibility, killStrategy } from "../api";
import { useEntitlements } from "../hooks/useEntitlements";
import { stratName } from "../strategies/displayNames";
import { count } from "./kit/format";                                   // ── UI_ONE_LOOK_20261225 ──
import { BY_HAND, contract, expiryWords, strikeWords } from "./panel/words";   // ── UI_ONE_LOOK_20261225 ──
import { alpha, colors } from "../tokens";   // ── UI_SAY_IT_20261225 ── (TD-356, DEF-283) alpha(): two hex digits after a theme variable are no colour, the browser drops them

const C = {
  red:   colors.danger  ?? "#ef4444",
  green: colors.success ?? "#10b981",
  amber: colors.warning ?? "#f59e0b",
  text:  colors.text?.primary ?? "#f9fafb",
  muted: colors.text?.muted   ?? "#6b7280",
  surf:  colors.bg?.tertiary  ?? "#1f2937",
};

const POLL_MS  = 10000;
const WAIT_MS  = 2000;    // ── UI_ONE_LOOK_20261225 ── while the app has to bring the result of a KILL
const DISARM_MS = 5000;

// ── UI_SAY_IT_20261225 ── a line that names a contract is about the user's own position and stays (without the leg's id);
// three others everybody needs, in words of their own; the rest is left out. How many positions are still open, and what to
// do about it, stands above these lines in any case. What is left at the broker (`left`) is said to everybody as it is.
const CONTRACT = /[A-Z]{3,}\w*\d[CP]E\b/, LEG_ID = /^\S+ (?=[A-Z]{3,}\w*\d[CP]E\b)/;
function plainLines(detail) {
  return detail.map(String).map((d) => {
    const gtt = d.match(/^GTT (\S+) on (\S+)/);
    if (gtt) return `An order for ${gtt[2]} (GTT ${gtt[1]}) is still active at the broker. Delete it in Kite, then press KILL again.`;
    if (d.startsWith("watching:")) return "It is switched to PAPER by itself once everything is closed.";
    if (d.startsWith("positions flat")) return "Everything is closed, but it is still in LIVE mode. Switch it to PAPER in Settings.";
    if (d.startsWith("The strategy is not running") || LATER.test(d)) return d;   // ── SETTINGS_KEPT_20270102 ──
    if (UNSETTLED.test(d)) return `Zerodha has not said yet how the order for ${d.match(UNSETTLED)[1]} ended. The app asks again, and sells at once what it still buys.`;   // ── SNX_LIVE_SAFE_20261228 ──
    if (UNSOLD.test(d)) return `The sale of ${d.match(UNSOLD)[1]} is not confirmed yet. The app asks Zerodha again, and sells by itself what is left.`;
    return CONTRACT.test(d) && !d.includes("ERROR") ? d.replace(LEG_ID, "") : null;
  }).filter(Boolean);
}
const plainError = (e) => /^(ADAPTER|UNKNOWN)/.test(e) ? "Something went wrong while closing. Look in Kite now."
  : "The app did not answer, so it is not sure what was closed. Look in Kite now.";

// ── UI_ONE_LOOK_20261225 BEGIN ── (TD-360, finding 10)
const sending = new Map(), known = new Map();   // the KILLs on their way; what the app said last about each strategy
export async function askKill(strategyId) {
  const e = (await getKillEligibility())?.[strategyId] ?? null;
  if (e) known.set(strategyId, e);
  return e;
}
/** An app that keeps `last` (what the strategy's last KILL said, with a number) can bring the result of a KILL whose own answer cannot reach
 *  this page. This is the ONE place where an answer of the poll becomes a result, and only for a KILL that is awaited.
 *  run.before: the number of the KILL before it. → the report, or null while there is none */
function resultIn(e, run) {
  if (!e) return null;                                                // the app does not answer yet
  if (e.in_flight) { run.before = null; return null; }                // whatever comes after this one is new
  if (e.last && e.last.id !== run.before) return e.last;
  if (run.again) return { ok: false, lost: true };                    // the app was started again, or the KILL never reached it
  run.again = true;                                                   // it may have ended this very moment: ask once more
  return null;
}
/** One KILL per strategy at a time: a second press, from whichever place, gets the answer of the first one. Every way it can end is a report,
 *  never an exception. onBroken: the connection broke off, the result is awaited (not with an app that does not keep `last`). */
export function runKill(strategyId, onBroken) {
  if (!sending.has(strategyId)) {
    const was = known.get(strategyId);
    sending.set(strategyId, (async () => {
      try {
        const res = await killStrategy(strategyId);
        return res ?? { ok: false, error: "NO_RESPONSE" };
      } catch (e) {
        if (e instanceof TypeError && was && "last" in was) {          // no answer at all
          onBroken?.();
          for (const run = { before: was.last?.id ?? null }; ;) {
            await new Promise((r) => setTimeout(r, WAIT_MS));
            const res = resultIn(await askKill(strategyId), run);
            if (res) return res;
          }
        }
        return { ok: false, refused: !!e?.controlRefused, error: e?.controlRefused ? e.message : String(e) };   // ── LOCAL_API_GUARD_20261224 ──
      } finally {
        sending.delete(strategyId);
      }
    })());
  }
  return sending.get(strategyId);
}

/** Can it be killed (asked every 10 seconds), the KILL itself, and the result of one that was started elsewhere (an app that keeps `last`). */
export function useKill(strategyId) {
  const [elig, setElig] = useState(null);       // this strategy's slice
  const [busy, setBusy] = useState(false);
  const [broken, setBroken] = useState(false);  // our own KILL: the connection broke off, its result is awaited
  const [report, setReport] = useState(null);   // last kill report
  const other = useRef(null);                   // a KILL that was started elsewhere, its result is awaited

  // useCallback keyed on strategyId + honest dep array below: no lint
  // suppression needed (some ESLint setups error on unknown rule names in
  // disable comments), and the stale-closure rule is satisfied properly.
  const poll = useCallback(async () => {
    const asked = Date.now(), own = sending.has(strategyId), e = await askKill(strategyId);
    setElig(e && { ...e, asked });
    if (own || sending.has(strategyId) || !e || !("last" in e)) return;   // our own KILL brings its result itself
    if (e.in_flight) other.current = other.current || {};
    const res = other.current && resultIn(e, other.current);
    if (res) { other.current = null; setReport(res); }
  }, [strategyId]);
  const quick = (busy || !!elig?.in_flight) && !!elig && "last" in elig;

  useEffect(() => {
    setElig(null); setReport(null);
    other.current = null;
    poll();
  }, [poll]);
  useEffect(() => {
    const t = setInterval(poll, quick ? WAIT_MS : POLL_MS);
    return () => clearInterval(t);
  }, [poll, quick]);

  const run = async () => {
    setBusy(true);
    setReport(null);
    setReport(await runKill(strategyId, () => setBroken(true)));
    setBusy(false);
    setBroken(false);
    poll();   // success → mode PAPER → bar hides on next render
  };
  return { elig, busy, broken, report, setReport, run, poll };
}
// ── UI_ONE_LOOK_20261225 END ──

export default function KillSwitch({ strategyId }) {
  const { elig, busy, broken, report, setReport, run } = useKill(strategyId);   // ── UI_ONE_LOOK_20261225 ── WAS: the same lines, here
  const waiting = busy || broken || !!elig?.in_flight;                    // ── ACCOUNT_GUARD_20261224 ──
  const { isAdminUi } = useEntitlements();
  const name = isAdminUi ? strategyId : stratName(strategyId, false);
  const [armed, setArmed] = useState(false);
  const disarmT = useRef(null);
  useEffect(() => {
    let here = true;
    setArmed(false);
    sending.get(strategyId)?.then((res) => { if (here) setReport(res); });   // a KILL of this page that is still on its way: this bar is a new one, it takes the answer
    return () => { here = false; if (disarmT.current) clearTimeout(disarmT.current); };
  }, [strategyId, setReport]);

  const since = elig?.mode;      // ── SETTINGS_KEPT_20270102 ── the switch has been made since: said once, also when it is LIVE again later
  useEffect(() => {
    if (!report?.mode_waits) return;
    if (since === "PAPER") setReport({ ...report, mode_waits: false, mode_flipped: true });
    else if (since === "OFF" && !report.left?.length) setReport(null);
  }, [since, report, setReport]);

  const onTap = async () => {
    if (busy) return;
    if (!armed) {
      setArmed(true);
      disarmT.current = setTimeout(() => setArmed(false), DISARM_MS);
      return;
    }
    if (disarmT.current) clearTimeout(disarmT.current);
    setArmed(false);
    run();
  };

  // ── ACCOUNT_GUARD_20261224 ── closed and on PAPER, but not everything is gone at the broker
  // ── SETTINGS_KEPT_20270102 ── later: … and it goes to PAPER as soon as its settings can be read. Once the poll says PAPER, it is there
  const paper = report?.mode_flipped;
  const later = report?.mode_waits && !paper ? (report.detail || []).map(String).find((d) => LATER.test(d)) || "It goes to PAPER as soon as its settings can be read." : null;
  const left = (paper || later) && report.left?.length ? report.left : null;
  const dismiss = (
    <button onClick={() => setReport(null)} style={{
      marginLeft: "auto", fontSize: 10, cursor: "pointer",
      background: "transparent", border: "none", color: C.muted,
    }}>dismiss</button>
  );
  const leftBox = left && (
    <div data-testid="kill-left" role="alert" style={{
      marginBottom: 8, fontSize: 11, padding: "8px 10px", borderRadius: 6, lineHeight: 1.6,
      color: C.red, background: alpha(C.red, 8), border: `1px solid ${alpha(C.red, 33)}`,
      display: "flex", alignItems: "flex-start", gap: 8,
    }}>
      <div>
        <strong>{name}: its trades are closed{later ? "" : " and it is on PAPER"}, but look in Kite now.</strong>
        {[...left, ...(later ? [later] : [])].map((d, i) => <div key={i} style={{ color: C.amber }}>• {d}</div>)}
      </div>
      {dismiss}
    </div>
  );
  const laterBox = later && !left && (   /* ── SETTINGS_KEPT_20270102 ── */
    <div data-testid="kill-later" role="status" style={{
      marginBottom: 8, fontSize: 11, padding: "8px 10px", borderRadius: 6, lineHeight: 1.6,
      color: C.amber, background: alpha(C.amber, 8), border: `1px solid ${alpha(C.amber, 33)}`,
      display: "flex", alignItems: "flex-start", gap: 8,
    }}>
      <div>
        <strong>{name}: everything is closed.</strong> {later}
        {report.checked === false && " The app could not check at the broker whether anything is left. Look there yourself."}
      </div>
      {dismiss}
    </div>
  );
  const showBar = !!elig?.eligible || busy || broken || (report && !report.ok && !left);
  if (!showBar) {
    // keep a dismissible success note briefly visible after a clean kill
    if (left) return leftBox;
    if (laterBox) return laterBox;
    if (report?.ok) {
      return (
        <div style={{
          marginBottom: 8, fontSize: 11, padding: "6px 10px", borderRadius: 6,
          color: C.green, background: `${alpha(C.green, 8)}`, border: `1px solid ${alpha(C.green, 27)}`,
          display: "flex", alignItems: "center", gap: 8,
        }}>
          <span>
            <strong>{name} KILL complete.</strong>{" "}
            {isAdminUi ? <>{report.closed} position(s)/engine(s) closed · flat verified ·
            mode → {paper ? "PAPER" : "UNCHANGED (flip failed — set PAPER in Settings)"}</>
              : paper ? "Everything is closed, and it is on PAPER now." : "Everything is closed, but it is still in LIVE mode. Switch it to PAPER in Settings."}
            {report.checked === false && (
              <span style={{ color: C.amber }}> · The app could not check at the broker whether anything is left. Look there yourself.</span>
            )}
          </span>
          {dismiss}
        </div>
      );
    }
    return null;
  }

  return (
    <div style={{ marginBottom: 8, display: "flex", flexDirection: "column", gap: 6 }}>
      <div style={{
        display: "flex", alignItems: "center", gap: 10,
        padding: "6px 10px", borderRadius: 8,
        border: `1px solid ${alpha(C.red, 33)}`, background: `${alpha(C.red, 5)}`,
      }}>
        <span style={{ fontSize: 11, color: C.muted }}>
          <strong style={{ color: C.red }}>LIVE</strong>
          {elig?.reason && elig.reason !== "LIVE mode" ? (isAdminUi ? ` · ${elig.reason}` : ", a LIVE trade is still open") : ""}
        </span>
        <button
          onClick={onTap}
          disabled={waiting}
          style={{
            marginLeft: "auto", fontSize: 11, fontWeight: 800,
            letterSpacing: "0.5px", padding: "6px 14px", borderRadius: 6,
            cursor: waiting ? "wait" : "pointer",
            border: `1px solid ${C.red}`,
            background: armed ? C.red : `${alpha(C.red, 13)}`,
            color: armed ? "#fff" : C.red,
            transition: "all 0.15s ease",
          }}
        >
          {waiting ? "KILLING…"
            : armed ? "CONFIRM KILL — close all & go PAPER"
            : "KILL"}
        </button>
      </div>

      {waiting && (                                       /* ── ACCOUNT_GUARD_20261224 ── */
        <div style={{ fontSize: 11, color: broken ? C.amber : C.muted, padding: "0 10px" }}>
          {broken
            ? "The connection to the app broke off. A KILL that has reached the app goes on there, and its result appears here as soon as the app answers. If that takes long, look in Kite."
            : "This takes a few seconds. While an order of this strategy is still on its way, it can take up to three minutes."}
        </div>
      )}
      {leftBox}
      {laterBox}
      {report && !report.ok && !left && (
        <div style={{
          fontSize: 11, padding: "8px 10px", borderRadius: 6, lineHeight: 1.6,
          color: C.red, background: `${alpha(C.red, 8)}`, border: `1px solid ${alpha(C.red, 33)}`,
        }}>
          <strong>
            {report.refused ? "KILL NOT SENT — nothing was closed."   /* ── LOCAL_API_GUARD_20261224 ── this device may only look */
              : report.lost ? "The app answers again, but it has no result of this KILL."   /* ── ACCOUNT_GUARD_20261224 ── */
              : report.error === "IN_FLIGHT" ? "A kill is already running."
              : report.error === "NOT_LIVE" && report.mode === "UNKNOWN" ? "Nothing was sent — its settings cannot be read now, and the app has no open LIVE trade of it."   /* ── SETTINGS_KEPT_20270102 ── */
              : report.error === "NOT_LIVE" ? `Not killable — mode is ${report.mode}.`
              : `KILL INCOMPLETE — mode NOT flipped.`}
          </strong>
          {report.lost && (
            <div>Look which positions are open. If {name} is still LIVE, press KILL again.</div>
          )}
          {report.remaining > 0 && (report.detail || []).some((d) => UNSETTLED.test(d) || UNSOLD.test(d)) ? (
            <div>It waits for one order that Zerodha has not answered. The app does the rest by itself: look at Orders in Kite, and sell nothing there meanwhile.</div>   /* ── SNX_LIVE_SAFE_20261228 ── */
          ) : report.remaining > 0 && (
            <div>{report.remaining} position(s) still open — {report.not_running ? "close them in Kite" : "check Kite, then retry"}.</div>   /* ── ACCOUNT_GUARD_20261224 ── */
          )}
          {report.remaining < 0 && (
            <div>Open-position count could not be verified — check Kite before anything else.</div>
          )}
          {[...(isAdminUi ? report.detail || [] : plainLines(report.detail || [])), ...(report.left || [])].map((d, i) => (
            <div key={i} style={{ color: C.amber }}>• {d}</div>
          ))}
          {report.error && !["IN_FLIGHT", "NOT_LIVE"].includes(report.error) && (
            <div style={{ color: C.muted }}>{isAdminUi || report.refused ? String(report.error) : plainError(String(report.error))}</div>
          )}
        </div>
      )}
    </div>
  );
}

// ── UI_ONE_LOOK_20261225 ── (TD-360, finding 10) every answer of a KILL in plain words, for the one panel and the Dashboard card:
//   { tone: "good" | "warn" | "bad", title, text, lines }. The technical text of a failure is for the admin only.
const KITE = "Kite (or Angel One)";
export { BY_HAND };
const legWords = (t) => t.replace(/(BUY|SELL) (\d+) (\S+?)(?=[,.:]| \(|$)/g, (_, way, qty, sym) => `${way === "BUY" ? "bought" : "sold"} ${strikeWords(sym)} ${expiryWords(contract(sym).expiry)} (${qty})`.replace("  ", " "));
const plain = (t) => t.replace(/, then press KILL again/g, ", then try again").replace(/press KILL again/g, "close it again").replace(/ \(GTT\)/g, "").replace(/\bKILL\b/g, "closing");
/* kill_check.closed_text: nothing of the trade is open at the broker any more, and the app's own book still has it. Closing it once more would open a new position */
const UNSETTLED = /^a buy order is not settled: (\S+)$/;   // ── SNX_LIVE_SAFE_20261228 ── (TD-392) Sphinx: its buy has no clear answer yet
const UNSOLD = /^its sale is not settled: (\S+)$/;   // ── SNX_LIVE_SAFE_20261228 ── nor has its sale
const CLOSED_THERE = /^(.*): closed at the broker, and the app has not written that down yet/;
const LATER = /^Its settings cannot be read now/;   // ── SETTINGS_KEPT_20270102 ── kill_switch.PAPER_LATER
/* what a line of "detail" means; "" = nothing worth saying (it went well, or the title says it); null = not known here */
const DETAIL = [
  [/squareoff ok$|^manager (not running|frozen)|^last exit filled|MODE FLIP FAILED|^The strategy is not running|closed \d+$/, ""],
  [/^GTT (\S+) on (\S+)/, (m) => `The stop order for ${strikeWords(m[2])} is still active at the broker, so nothing was sent for it. Delete it in Kite, then try again.`],
  [/^(\d+) open \w+ row\(s\)/, (m) => `The app's own book still shows ${count(Number(m[1]), "open leg")}.`],
  [/^group still open/, "The app takes its stop order at the broker out first, then closes the trade. Try again in a minute."],
  [/^weekend kicker/, `The second position is still open: its sell order is being repeated. Try again, or sell it in ${KITE}.`],
  [CLOSED_THERE, (m) => `${legWords(m[1]).replace(/^./, (c) => c.toUpperCase())}: closed at the broker, and the app has not written that down yet. Look in ${KITE}, and do not close it a second time.`],
  [/^Still open: (.*)$/, (m) => `Still open: ${legWords(m[1])}`],
  [/^still open: (\S+)$/, (m) => `Still open: ${strikeWords(m[1])}.`],
  [/^(\S+) (\S+) is still open$/, (m) => `${strikeWords(m[2])} is still open.`],
  [UNSETTLED, (m) => `Zerodha has not said yet how the order for ${strikeWords(m[1])} ended. The app asks again, and sells at once what it still buys.`],
  [UNSOLD, (m) => `The sale of ${strikeWords(m[1])} is not confirmed yet. The app asks Zerodha again, and sells by itself what is left.`],
  [/^watching: /, "The app goes on watching: once everything is closed, it goes to paper by itself (for up to 30 minutes)."],
  [LATER, (m) => (/ If the app is restarted .*$/.exec(m.input)?.[0] || "").trim()],   // ── SETTINGS_KEPT_20270102 ── (the rest of it says the title)
  [/^The entry order /, (m) => plain(m.input)],
  [/its entry order was on its way/, "An entry order was on its way when the app restarted, and is not checked yet."],
  [/ is open in the trade book | is still at the broker |^the broker cannot be read|^the trade book cannot/, (m) => `${m.input[0].toUpperCase()}${m.input.slice(1)}.`],
  [/ERROR/, "One part of it could not be closed."],
];
function detailLines(rep, admin) {
  const out = [];
  for (const d of rep.detail || []) {
    const t = String(d), hit = DETAIL.find(([re]) => re.test(t)), say = !hit ? (admin ? t : "") : typeof hit[1] === "function" ? hit[1](hit[0].exec(t)) : hit[1];
    if (say) out.push(admin && /ERROR/.test(t) ? `${say} ${t}` : say);
  }
  return [...new Set([...out, ...(rep.left || []).map((t) => plain(String(t)))])];
}
export function killWords(rep, { name, admin = false } = {}) {
  const lines = detailLines(rep, admin), say = (tone, title, text = "", l = lines) => ({ tone, title, text, lines: l });
  const unsure = rep.checked === false ? "The app could not check at the broker whether anything is left. Look there yourself." : "", raw = admin && rep.error ? [String(rep.error)] : [];
  if (rep.broken) return say("warn", "The connection to the app broke off.", `If the app got the order to close, it goes on there. Its result appears here as soon as the app answers. If that takes long, look in ${KITE}.`, []);
  if (rep.lost) return say("bad", "It is not known whether anything was closed.", `The app answers again, but it has no result. Look which positions are open, here and in ${KITE}. If ${name} is still LIVE, close it again.`, []);
  if (rep.refused) return say("bad", "Nothing was sent, and nothing was closed.", String(rep.error || ""), []);
  if (rep.error === "IN_FLIGHT") return say("warn", `${name} is already being closed.`, "This can take up to three minutes while an order is still on its way.");
  if (rep.error === "NOT_LIVE" && rep.mode === "UNKNOWN") return say("warn", `Nothing was sent: the settings of ${name} cannot be read right now.`, `The app has no open LIVE trade of it. If you see one in ${KITE}, close it there.`);   // ── SETTINGS_KEPT_20270102 ──
  if (rep.error === "NOT_LIVE") return say("warn", `Nothing was sent: ${name} is ${rep.mode === "OFF" ? "off" : "on PAPER"} already.`);
  if (rep.error === "UNKNOWN_STRATEGY") return say("bad", `Nothing was closed: ${name} is not running.`, `The app cannot close it now: ${BY_HAND}.`);
  if (String(rep.error || "").startsWith("ADAPTER_ERROR")) return say("bad", `Closing failed, and ${name} is still LIVE.`, `Look in ${KITE} what is still open, then try again.`, raw);
  if (rep.error) return say("bad", "The app did not answer.", `It may still be closing it. Look here and in ${KITE} before you try again.`, raw);
  if (rep.remaining === 0) {
    if (rep.mode_waits) {   // ── SETTINGS_KEPT_20270102 ── (DEF-466) the app does it by itself, and trades nothing LIVE before it
      const none = !rep.closed && !rep.held ? "Nothing was open. " : "", why = `${none}Its settings cannot be read at the moment, so nothing was changed in them. It opens no new LIVE trade`;
      if (rep.left?.length) return say("bad", `The trades of ${name} are closed, but look in Kite now.`, `${why}, and goes to PAPER as soon as they can be read.`);
      return say("warn", `${none ? "" : "Closed. "}${name} goes to PAPER a little later.`, [`${why}. As soon as they can be read, the app sets it to PAPER by itself and tells you.`, unsure].filter(Boolean).join(" "));
    }
    if (!rep.mode_flipped) return say("bad", `Closed, but ${name} is still LIVE.`, ["Switching it to paper did not work: set it to PAPER in Settings, or it trades again.", unsure].filter(Boolean).join(" "));
    if (rep.left?.length) return say("bad", `The trades of ${name} are closed and it is on PAPER, but look in Kite now.`);
    const none = !rep.closed && !rep.held;
    return say(unsure ? "warn" : "good", `${none ? "" : "Closed. "}${name} is on PAPER now.`, [none ? "Nothing was open." : "", unsure].filter(Boolean).join(" "));
  }
  if ((rep.detail || []).some((d) => CLOSED_THERE.test(d))) return say("bad", `${name} is still LIVE: the app has not written down yet that its trade is closed.`);
  // ── SNX_LIVE_SAFE_20261228 ── (Sphinx) one order without an end: the app does the rest by itself
  const has = (re) => (rep.detail || []).some((d) => re.test(d)), still = rep.mode === "PAPER" || rep.mode === "OFF" ? "" : `, and ${name} is still LIVE`;
  if (rep.remaining > 0 && has(UNSOLD)) return say("bad", `Not everything is closed${still}.`, "Its sale is on the way. Do not sell it in Kite meanwhile, or it may be sold twice.");
  if (rep.remaining > 0 && has(UNSETTLED) && !has(/^still open: /)) return say("bad", `One buy order has no end yet${still}.`, `No trade is open. Look at Orders in Kite; you need not close it again.`);
  if (rep.remaining > 0) return say("bad", `Not everything is closed, and ${name} is still LIVE.`, `${count(rep.remaining, "position")} ${rep.remaining === 1 ? "is" : "are"} still open. ${rep.not_running ? `The strategy is not running, so the app cannot close it: ${BY_HAND}.` : `Look in ${KITE}, then try again.`}`);
  return say("bad", `It is not known whether everything is closed, and ${name} is still LIVE.`, `Look in ${KITE} before anything else.${rep.not_running ? ` The strategy is not running, so the app cannot close what is still open: ${BY_HAND}.` : ""}`);
}
