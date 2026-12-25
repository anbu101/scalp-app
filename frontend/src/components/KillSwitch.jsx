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
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { getKillEligibility, killStrategy } from "../api";
import { alpha, colors } from "../tokens";

const C = {
  red:   colors.danger  ?? "#ef4444",
  green: colors.success ?? "#10b981",
  amber: colors.warning ?? "#f59e0b",
  text:  colors.text?.primary ?? "#f9fafb",
  muted: colors.text?.muted   ?? "#6b7280",
  surf:  colors.bg?.tertiary  ?? "#1f2937",
};

const POLL_MS  = 10000;
const WAIT_MS  = 2000;    // ── ACCOUNT_GUARD_20261224 ── while the answer of a KILL is awaited
const DISARM_MS = 5000;

export default function KillSwitch({ strategyId }) {
  const [elig, setElig] = useState(null);       // this strategy's slice
  const [armed, setArmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [report, setReport] = useState(null);   // last kill report
  const disarmT = useRef(null);
  // ── ACCOUNT_GUARD_20261224 BEGIN ── the answer of a KILL that cannot come to this page by itself
  const [broken, setBroken] = useState(false);  // our own request broke off
  const own = useRef(false);                    // our own request still waits for its answer
  const runs = useRef(null);                    // a KILL whose answer the poll has to bring: {id of the one before it}
  // ── ACCOUNT_GUARD_20261224 END ──

  // useCallback keyed on strategyId + honest dep array below: no lint
  // suppression needed (some ESLint setups error on unknown rule names in
  // disable comments), and the stale-closure rule is satisfied properly.
  const poll = useCallback(async () => {
    const all = await getKillEligibility();
    const e = all?.[strategyId] ?? null, r = runs.current;
    setElig(e);
    // ── ACCOUNT_GUARD_20261224 BEGIN ──
    if (own.current || !e) return;
    const show = (rep) => { runs.current = null; setBroken(false); setReport(rep); };
    if (e.in_flight) runs.current = { id: null };
    else if (r && e.last && e.last.id !== r.id) show(e.last);
    else if (r?.missed) show({ ok: false, lost: true });     // the app was restarted, or the KILL never reached it
    else if (r) r.missed = true;                             // it may have ended this very moment: ask once more
    // ── ACCOUNT_GUARD_20261224 END ──
  }, [strategyId]);
  const waiting = busy || broken || !!elig?.in_flight;       // ── ACCOUNT_GUARD_20261224 ──

  useEffect(() => {
    setElig(null); setArmed(false); setReport(null);
    poll();
    return () => { if (disarmT.current) clearTimeout(disarmT.current); };
  }, [poll]);
  useEffect(() => {
    const t = setInterval(poll, waiting ? WAIT_MS : POLL_MS);   // ── ACCOUNT_GUARD_20261224 ──
    return () => clearInterval(t);
  }, [poll, waiting]);

  const onTap = async () => {
    if (busy) return;
    if (!armed) {
      setArmed(true);
      disarmT.current = setTimeout(() => setArmed(false), DISARM_MS);
      return;
    }
    if (disarmT.current) clearTimeout(disarmT.current);
    setArmed(false);
    setBusy(true);
    setReport(null);
    own.current = true;                          // ── ACCOUNT_GUARD_20261224 ──
    const before = elig?.last?.id ?? null;
    runs.current = null;
    try {
      const res = await killStrategy(strategyId);
      setReport(res ?? { ok: false, error: "NO_RESPONSE" });
    } catch (e) {
      if (e instanceof TypeError) { runs.current = { id: before }; setBroken(true); }   // ── ACCOUNT_GUARD_20261224 ── no answer at all
      else setReport({ ok: false, refused: !!e?.controlRefused, error: e?.controlRefused ? e.message : String(e) });   // ── LOCAL_API_GUARD_20261224 ──
    }
    own.current = false;                         // ── ACCOUNT_GUARD_20261224 ──
    setBusy(false);
    poll();   // success → mode PAPER → bar hides on next render
  };

  // ── ACCOUNT_GUARD_20261224 ── closed and on PAPER, but not everything is gone at the broker
  const left = report?.mode_flipped && report.left?.length ? report.left : null;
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
        <strong>{strategyId}: its trades are closed and it is on PAPER, but look in Kite now.</strong>
        {left.map((d, i) => <div key={i} style={{ color: C.amber }}>• {d}</div>)}
      </div>
      {dismiss}
    </div>
  );
  const showBar = !!elig?.eligible || busy || broken || (report && !report.ok && !left);
  if (!showBar) {
    // keep a dismissible success note briefly visible after a clean kill
    if (left) return leftBox;
    if (report?.ok) {
      return (
        <div style={{
          marginBottom: 8, fontSize: 11, padding: "6px 10px", borderRadius: 6,
          color: C.green, background: `${C.green}14`, border: `1px solid ${C.green}44`,
          display: "flex", alignItems: "center", gap: 8,
        }}>
          <span>
            <strong>{strategyId} KILL complete.</strong>{" "}
            {report.closed} position(s)/engine(s) closed · flat verified ·
            mode → {report.mode_flipped ? "PAPER" : "UNCHANGED (flip failed — set PAPER in Settings)"}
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
        border: `1px solid ${C.red}55`, background: `${C.red}0d`,
      }}>
        <span style={{ fontSize: 11, color: C.muted }}>
          <strong style={{ color: C.red }}>LIVE</strong>
          {elig?.reason && elig.reason !== "LIVE mode" ? ` · ${elig.reason}` : ""}
        </span>
        <button
          onClick={onTap}
          disabled={waiting}
          style={{
            marginLeft: "auto", fontSize: 11, fontWeight: 800,
            letterSpacing: "0.5px", padding: "6px 14px", borderRadius: 6,
            cursor: waiting ? "wait" : "pointer",
            border: `1px solid ${C.red}`,
            background: armed ? C.red : `${C.red}22`,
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
      {report && !report.ok && !left && (
        <div style={{
          fontSize: 11, padding: "8px 10px", borderRadius: 6, lineHeight: 1.6,
          color: C.red, background: `${C.red}14`, border: `1px solid ${C.red}55`,
        }}>
          <strong>
            {report.refused ? "KILL NOT SENT — nothing was closed."   /* ── LOCAL_API_GUARD_20261224 ── this device may only look */
              : report.lost ? "The app answers again, but it has no result of this KILL."   /* ── ACCOUNT_GUARD_20261224 ── */
              : report.error === "IN_FLIGHT" ? "A kill is already running."
              : report.error === "NOT_LIVE" ? `Not killable — mode is ${report.mode}.`
              : `KILL INCOMPLETE — mode NOT flipped.`}
          </strong>
          {report.lost && (
            <div>Look which positions are open. If {strategyId} is still LIVE, press KILL again.</div>
          )}
          {report.remaining > 0 && (
            <div>{report.remaining} position(s) still open — {report.not_running ? "close them in Kite" : "check Kite, then retry"}.</div>   /* ── ACCOUNT_GUARD_20261224 ── */
          )}
          {report.remaining < 0 && (
            <div>Open-position count could not be verified — check Kite before anything else.</div>
          )}
          {[...(report.detail || []), ...(report.left || [])].map((d, i) => (
            <div key={i} style={{ color: C.amber }}>• {d}</div>
          ))}
          {report.error && !["IN_FLIGHT", "NOT_LIVE"].includes(report.error) && (
            <div style={{ color: C.muted }}>{String(report.error)}</div>
          )}
        </div>
      )}
    </div>
  );
}