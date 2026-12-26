/* frontend/src/pages/backtest/BankNiftyBackfillCard.jsx — ── BNF_BACKFILL_20261225 ──
   Backtest → Backfill: BANKNIFTY spot 1m + expired options from Dhan into
   corpus/BANKNIFTY.db (TD-354). One button; the card says before the start how
   many requests and how much disk the chosen range needs, and what the disk
   has free. A stopped run goes on where it stopped.
   Card / Field / ProgressBar / btn / inputStyle / apiCall come from Backtest.jsx. */
import React, { useCallback, useEffect, useRef, useState } from "react";
import { colors, spacing, typography } from "../../tokens";

import { bnfErrorText, bnfNum as num, bnfPlanTime, bnfProgressLabel } from "./bnfBackfillText";

const isoDay = (d) => d.toISOString().slice(0, 10);

export default function BankNiftyBackfillCard({ Card, Field, ProgressBar, btn, inputStyle, apiCall, credsSet, busy, onDone }) {
  const [from, setFrom] = useState(() => { const d = new Date(); d.setFullYear(d.getFullYear() - 5); return isoDay(d); });
  const [to, setTo] = useState(() => isoDay(new Date()));
  const [doSpot, setDoSpot] = useState(true);
  const [doMonthly, setDoMonthly] = useState(true);
  const [doWeekly, setDoWeekly] = useState(true);
  const [plan, setPlan] = useState(null);
  const [status, setStatus] = useState(null);
  const [running, setRunning] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState(null);
  const poll = useRef(null);
  const nothing = !doSpot && !doMonthly && !doWeekly;

  const startPolling = useCallback(() => {
    clearInterval(poll.current);
    poll.current = setInterval(async () => {
      try {
        const st = await apiCall("/api/backtest/banknifty-backfill/status");
        setStatus(st); setRunning(st.running);
        if (!st.running) {
          clearInterval(poll.current);
          setError(st.error); setCancelling(false);
          if (onDone) onDone();
        }
      } catch { /* keep polling */ }
    }, 1500);
  }, [apiCall, onDone]);

  useEffect(() => {          // a run started before this page was opened
    let gone = false;
    (async () => {
      try {
        const st = await apiCall("/api/backtest/banknifty-backfill/status");
        if (gone) return;
        setStatus(st);
        if (st.running) { setRunning(true); startPolling(); } else if (st.error) setError(st.error);
      } catch { /* older backend: the card still shows */ }
    })();
    return () => { gone = true; clearInterval(poll.current); };
  }, []);   // once, when the card appears

  useEffect(() => {          // requests and disk for the chosen range
    if (!from || !to || nothing) { setPlan(null); return undefined; }
    let gone = false;
    const t = setTimeout(async () => {
      try {
        const q = `date_from=${from}&date_to=${to}&do_spot=${doSpot}&do_monthly=${doMonthly}&do_weekly=${doWeekly}`;
        const p = await apiCall(`/api/backtest/banknifty-backfill/plan?${q}`);
        if (!gone) setPlan(p);
      } catch { if (!gone) setPlan(null); }
    }, 300);
    return () => { gone = true; clearTimeout(t); };
  }, [from, to, doSpot, doMonthly, doWeekly, nothing, running, apiCall]);

  const start = useCallback(async () => {
    setError(null); setStatus(null); setRunning(true);
    try {
      await apiCall("/api/backtest/banknifty-backfill/start", {
        method: "POST",
        body: JSON.stringify({ date_from: from, date_to: to, do_spot: doSpot, do_monthly: doMonthly, do_weekly: doWeekly }),
      });
      startPolling();
    } catch (e) { setRunning(false); setError(bnfErrorText(e)); }
  }, [apiCall, from, to, doSpot, doMonthly, doWeekly, startPolling]);

  const cancel = useCallback(async () => {
    setCancelling(true);
    try { await apiCall("/api/backtest/banknifty-backfill/cancel", { method: "POST" }); } catch { /* ignore */ }
  }, [apiCall]);

  const res = status?.result;
  const opt = res?.options;
  const suspect = res?.label_check?.suspect || [];
  const tick = { fontSize: 12, color: colors.text.secondary, display: "flex", alignItems: "center", gap: 4 };

  return (
    <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.xl }}>
      <div data-testid="bnf-backfill-card">
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: spacing.md }}>
        <div>
          <div style={{ ...typography.label, color: colors.text.muted, marginBottom: 4 }}>BankNifty backfill (spot 1m + expired options)</div>
          <div style={{ fontSize: 12, color: colors.text.secondary, maxWidth: 640 }}>
            Fills <b>~/.scalp-app/backtest/corpus/BANKNIFTY.db</b> from Dhan: the index, and ten strikes each side of the money (about ±1,000 points), calls and puts, for the nearest monthly expiry and, up to November 2024, the nearest weekly expiry. Uses the same Dhan credentials. You can stop it and press the button again later: it goes on where it stopped.
          </div>
        </div>
        <div style={{ display: "flex", gap: spacing.sm, alignItems: "flex-end", flexWrap: "wrap" }}>
          <Field label="From"><input type="date" style={inputStyle} value={from} onChange={(e) => setFrom(e.target.value)} data-testid="bnf-from" /></Field>
          <Field label="To"><input type="date" style={inputStyle} value={to} onChange={(e) => setTo(e.target.value)} data-testid="bnf-to" /></Field>
          <label style={tick}><input type="checkbox" checked={doSpot} onChange={(e) => setDoSpot(e.target.checked)} /> spot</label>
          <label style={tick}><input type="checkbox" checked={doMonthly} onChange={(e) => setDoMonthly(e.target.checked)} /> monthly</label>
          <label style={tick} title="BankNifty weekly options were stopped in November 2024"><input type="checkbox" checked={doWeekly} onChange={(e) => setDoWeekly(e.target.checked)} /> weekly</label>
          <button style={btn("default")} disabled={running || busy || !credsSet || nothing || !from || !to} onClick={start} data-testid="bnf-start">
            {running ? "Backfilling…" : "Backfill BankNifty"}
          </button>
          {running && (
            <button style={btn("danger")} onClick={cancel} disabled={cancelling}>{cancelling ? "Cancelling…" : "Cancel"}</button>
          )}
        </div>
      </div>
      {!credsSet && (
        <div style={{ marginTop: spacing.sm, fontSize: 12, color: colors.warning }}>Add your Dhan client id and access token on the Connections page first.</div>
      )}
      {plan && !running && (
        <div style={{ marginTop: spacing.sm, fontSize: 12, color: plan.enough ? colors.text.muted : colors.warning }} data-testid="bnf-plan">
          A first run of this range: about {num(plan.requests)} requests and about {plan.est_gb} GB{bnfPlanTime(plan)} (an estimate). Free on this disk: {plan.free_gb} GB.
          {plan.enough ? "" : ` That is not enough room: it stops by itself when ${plan.min_free_gb} GB is left and keeps what it has. Choose a shorter range, or free some space first.`}
        </div>
      )}
      {running && <ProgressBar pct={status?.pct} label={bnfProgressLabel(status?.progress, status?.eta_s)} />}
      {!running && res && !error && (
        <div style={{ marginTop: spacing.md, fontSize: 12, color: colors.profit }} data-testid="bnf-done">
          Done
          {res.spot ? <> · spot {num(res.spot.rows_upserted)} candles</> : null}
          {opt ? <> · options {num(opt.rows_upserted)} candles / {opt.days_covered} days / {opt.expiries?.length || 0} expiries{opt.pieces_skipped_done ? ` / ${num(opt.pieces_skipped_done)} pieces already there` : ""}</> : null}
          {res.label_check ? <> · expiry dates checked on {res.label_check.checked} contracts{suspect.length ? "" : ", all fit"}</> : null}
        </div>
      )}
      {!running && opt?.errors?.length ? (
        <div style={{ marginTop: spacing.sm, fontSize: 12, color: colors.warning }}>
          {opt.errors.length} request{opt.errors.length === 1 ? "" : "s"} failed. Press the button again to fetch them. First: {opt.errors[0]}
        </div>
      ) : null}
      {!running && suspect.length ? (
        <div style={{ marginTop: spacing.sm, fontSize: 12, color: colors.warning }} data-testid="bnf-suspect">
          {suspect.length} expiry date{suspect.length === 1 ? "" : "s"} may be named wrongly, so do not trust a backtest across {suspect.length === 1 ? "it" : "them"} yet: {suspect.slice(0, 6).map((s) => `${s.expiry} (${s.why})`).join("; ")}{suspect.length > 6 ? " …" : ""}
        </div>
      ) : null}
      {error && (
        <div style={{ marginTop: spacing.md, fontSize: 12, color: error === "cancelled" ? colors.warning : colors.loss }} data-testid="bnf-error">
          {error === "cancelled" ? "BankNifty backfill cancelled. What was downloaded is kept." : error}
        </div>
      )}
      </div>
    </Card>
  );
}
