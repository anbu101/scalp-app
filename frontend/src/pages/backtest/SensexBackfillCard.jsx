/* frontend/src/pages/backtest/SensexBackfillCard.jsx — ── SENSEX_BACKFILL_20261227 ──
   Backtest → Backfill: the Sensex index 1m + expired weekly options from Dhan into
   corpus/SENSEX.db (TD-375). One button; the card says before the start how many
   requests, how long and how much disk the chosen range needs. A stopped run goes on
   where it stopped. No monthly options: they trade too little to backtest on.
   Card / Field / ProgressBar / inputStyle / apiCall come from Backtest.jsx; the
   buttons and message lines are the shared ones (docs/UI_STANDARD.md). */
import React, { useCallback, useEffect, useRef, useState } from "react";
import { colors, spacing, typography } from "../../tokens";
import { Button, Notice } from "../../components/kit/ui";

import { bnfErrorText, bnfNum as num, bnfPlanTime, bnfProgressLabel } from "./bnfBackfillText";
import { SENSEX_WEEKLY_FROM, sensexDay, sensexDoneText, sensexFailedText, sensexGb, sensexProgress, sensexRangeNote, sensexSuspectText } from "./sensexBackfillText";

const isoDay = (d) => d.toISOString().slice(0, 10);
const API = "/api/backtest/sensex-backfill";

export default function SensexBackfillCard({ Card, Field, ProgressBar, inputStyle, apiCall, credsSet, busy, onDone }) {
  const [from, setFrom] = useState(SENSEX_WEEKLY_FROM);
  const [to, setTo] = useState(() => isoDay(new Date()));
  const [doSpot, setDoSpot] = useState(true);
  const [doWeekly, setDoWeekly] = useState(true);
  const [plan, setPlan] = useState(null);
  const [status, setStatus] = useState(null);
  const [running, setRunning] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState(null);
  const poll = useRef(null);
  const nothing = !doSpot && !doWeekly;

  const startPolling = useCallback(() => {
    clearInterval(poll.current);
    poll.current = setInterval(async () => {
      try {
        const st = await apiCall(`${API}/status`);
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
        const st = await apiCall(`${API}/status`);
        if (gone) return;
        setStatus(st);
        if (st.running) { setRunning(true); startPolling(); } else if (st.error) setError(st.error);
      } catch { /* older backend: the card still shows */ }
    })();
    return () => { gone = true; clearInterval(poll.current); };
  }, []);   // once, when the card appears

  useEffect(() => {          // requests, hours and disk for the chosen range
    if (!from || !to || nothing) { setPlan(null); return undefined; }
    let gone = false;
    const t = setTimeout(async () => {
      try {
        const p = await apiCall(`${API}/plan?date_from=${from}&date_to=${to}&do_spot=${doSpot}&do_weekly=${doWeekly}`);
        if (!gone) setPlan(p);
      } catch { if (!gone) setPlan(null); }
    }, 300);
    return () => { gone = true; clearTimeout(t); };
  }, [from, to, doSpot, doWeekly, nothing, running, apiCall]);

  const start = useCallback(async () => {
    setError(null); setStatus(null); setRunning(true);
    try {
      await apiCall(`${API}/start`, { method: "POST", body: JSON.stringify({ date_from: from, date_to: to, do_spot: doSpot, do_weekly: doWeekly }) });
      startPolling();
    } catch (e) { setRunning(false); setError(bnfErrorText(e)); }
  }, [apiCall, from, to, doSpot, doWeekly, startPolling]);

  const cancel = useCallback(async () => {
    setCancelling(true);
    try { await apiCall(`${API}/cancel`, { method: "POST" }); } catch { /* ignore */ }
  }, [apiCall]);

  const res = status?.result;
  const weeklyFrom = plan?.weekly_from || SENSEX_WEEKLY_FROM;
  const rangeNote = sensexRangeNote(from, to, doWeekly, weeklyFrom);
  const failed = !running ? sensexFailedText(res?.options?.errors) : "";
  const suspect = !running ? sensexSuspectText(res?.label_check?.suspect) : "";
  const tick = { fontSize: 12, color: colors.text.secondary, display: "flex", alignItems: "center", gap: 4, minHeight: 34 };
  const line = { marginTop: spacing.sm, fontSize: 12, color: colors.text.muted };
  const note = { marginTop: spacing.md };

  return (
    <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.xl }}>
      <div data-testid="sensex-backfill-card">
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: spacing.md }}>
        <div>
          <div style={{ ...typography.label, color: colors.text.muted, marginBottom: 4 }}>Sensex backfill (index 1m + expired weekly options)</div>
          <div style={{ fontSize: 12, color: colors.text.secondary, maxWidth: 640 }}>
            Fills <b>~/.scalp-app/backtest/corpus/SENSEX.db</b> from Dhan: the Sensex index, and ten strikes each side of the money (about ±1,000 points), calls and puts, for the nearest weekly expiry. Weekly options start on {sensexDay(weeklyFrom)} and trade thinly until about June 2023. Monthly options trade too little and are left out. Uses the same Dhan credentials. You can stop it and press the button again later: it goes on where it stopped.
          </div>
        </div>
        <div style={{ display: "flex", gap: spacing.sm, alignItems: "flex-end", flexWrap: "wrap" }}>
          <Field label="From"><input type="date" style={inputStyle} value={from} onChange={(e) => setFrom(e.target.value)} data-testid="sensex-from" /></Field>
          <Field label="To"><input type="date" style={inputStyle} value={to} onChange={(e) => setTo(e.target.value)} data-testid="sensex-to" /></Field>
          <label style={tick}><input type="checkbox" checked={doSpot} onChange={(e) => setDoSpot(e.target.checked)} /> index</label>
          <label style={tick}><input type="checkbox" checked={doWeekly} onChange={(e) => setDoWeekly(e.target.checked)} /> weekly options</label>
          <Button busy={running} disabled={busy || !credsSet || nothing || !from || !to} onClick={start} data-testid="sensex-start">
            {running ? "Backfilling…" : "Backfill Sensex"}
          </Button>
          {running && <Button kind="danger" busy={cancelling} onClick={cancel}>{cancelling ? "Cancelling…" : "Cancel"}</Button>}
        </div>
      </div>
      {!credsSet && (
        <Notice tone="warn" title="Dhan is not connected." text="Add your Dhan client id and access token on the Connections page first." style={note} />
      )}
      {plan && !running && (
        <div style={line} data-testid="sensex-plan">
          A first run of this range: about {num(plan.requests)} requests and about {sensexGb(plan.est_gb)} GB{bnfPlanTime(plan)} (an estimate). Free on this disk: {plan.free_gb} GB.{rangeNote ? ` ${rangeNote}` : ""}
        </div>
      )}
      {plan && !running && !plan.enough && (
        <Notice tone="warn" title="Not enough room on this disk." data-testid="sensex-small-disk" style={note}
          text={`It stops by itself when ${plan.min_free_gb} GB is left and keeps what it has. Choose a shorter range, or free some space first.`} />
      )}
      {running && <ProgressBar pct={status?.pct} label={sensexProgress(bnfProgressLabel(status?.progress, status?.eta_s))} />}
      {!running && res && !error && (
        <div style={{ ...line, marginTop: spacing.md, color: colors.text.secondary }} data-testid="sensex-done">{sensexDoneText(res)}</div>
      )}
      {failed ? <Notice tone="warn" title="Some requests failed." text={failed} style={note} /> : null}
      {suspect ? <Notice tone="warn" title="Check before you backtest." text={suspect} data-testid="sensex-suspect" style={note} /> : null}
      {error === "cancelled" && (
        <Notice tone="info" title="Sensex backfill cancelled." text="What was downloaded is kept." data-testid="sensex-error" style={note} />
      )}
      {error && error !== "cancelled" && (
        <Notice tone="bad" title="The Sensex backfill stopped." text={error} data-testid="sensex-error" style={note} />
      )}
      </div>
    </Card>
  );
}
