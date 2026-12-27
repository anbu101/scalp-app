/* frontend/src/pages/backtest/CompactHistoryCard.jsx — ── COMPACT_CANDLES_20261225 ──
   Backtest → Backfill: keep the same candles in about a third of the room.
   One row per history file with its size now, its size after, and a button.
   The backend copies, checks every candle value for value, and only then removes
   the old copy; a stop before that leaves the file exactly as it was.
   ── REC_COMPACT_20261227 ── (TD-378) the recorder's own file is a row too: six steps, a copy kept first.
   Card / ProgressBar / btn / apiCall come from Backtest.jsx. */
import React, { useCallback, useEffect, useRef, useState } from "react";
import { colors, spacing, typography } from "../../tokens";

import { cmpDoneText, cmpErrorText, cmpFileName, cmpProgressLabel, cmpRow } from "./compactText";

export default function CompactHistoryCard({ Card, ProgressBar, btn, apiCall, busy, onDone }) {
  const [st, setSt] = useState(null);
  const [error, setError] = useState(null);
  const [cancelling, setCancelling] = useState(false);
  const [asking, setAsking] = useState(null);      // the file whose button was pressed once
  const poll = useRef(null);

  const load = useCallback(async () => {
    try { const s = await apiCall("/api/backtest/compact/status"); setSt(s); return s; } catch { return null; }
  }, [apiCall]);

  const startPolling = useCallback(() => {
    clearInterval(poll.current);
    poll.current = setInterval(async () => {
      const s = await load();
      if (s && !s.running) {
        clearInterval(poll.current);
        setError(s.error); setCancelling(false);
        if (onDone) onDone();
      }
    }, 1500);
  }, [load, onDone]);

  useEffect(() => {          // a run started before this page was opened
    let gone = false;
    (async () => {
      const s = await load();
      if (gone || !s) return;
      if (s.running) startPolling(); else if (s.error) setError(s.error);
    })();
    return () => { gone = true; clearInterval(poll.current); };
  }, []);   // once, when the card appears

  const start = useCallback(async (file, reclaim = false) => {
    setError(null); setAsking(null);
    try {
      await apiCall("/api/backtest/compact/start", { method: "POST", body: JSON.stringify({ file, reclaim }) });
      await load(); startPolling();
    } catch (e) { setError(cmpErrorText(e)); load(); }
  }, [apiCall, load, startPolling]);

  const cancel = useCallback(async () => {
    setCancelling(true);
    try { await apiCall("/api/backtest/compact/cancel", { method: "POST" }); } catch { /* ignore */ }
  }, [apiCall]);

  const files = st?.files || [];
  if (!files.length) return null;                  // older backend, or no history yet
  const running = !!st?.running;
  const blockedBy = st?.blocked_by || (busy ? "the backfill" : null);
  const cell = { fontSize: 12, color: colors.text.secondary };

  return (
    <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.xl }}>
      <div data-testid="compact-card">
        <div style={{ ...typography.label, color: colors.text.muted, marginBottom: 4 }}>Make history smaller</div>
        <div style={{ fontSize: 12, color: colors.text.secondary, maxWidth: 760, marginBottom: spacing.md }}>
          Keeps the same candles in about a third of the room. Every candle is copied, then checked value for value against the old one; the old copy is removed only when all of them match. Stopping before that leaves the file exactly as it was. Backtests give the same trades afterwards. Do not run a backtest or a backfill while it works. It cannot be turned back in the app, so keep a copy of the file somewhere else first if it is your only one.
        </div>
        {files.map((f) => {
          const row = cmpRow(f, running ? "the file being made smaller" : blockedBy);
          const mine = running && st.file === f.file;
          return (
            <div key={f.file} data-testid={`compact-row-${f.file}`} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: spacing.md, flexWrap: "wrap", padding: "6px 0", borderTop: `1px solid ${colors.border.dark}` }}>
              <div style={{ minWidth: 0, flex: "1 1 320px" }}>
                <div style={{ fontSize: 13, color: colors.text.primary }}>{cmpFileName(f.file)}</div>
                <div style={{ ...cell, color: row.short ? colors.warning : row.done ? colors.profit : colors.text.secondary }}>{row.text}</div>
              </div>
              {!row.done && !mine && asking !== f.file && (
                <button style={btn("default")} disabled={!row.can} onClick={() => setAsking(f.file)} data-testid={`compact-start-${f.file}`}>Make smaller</button>
              )}
              {row.reclaim && !running && (
                <button style={btn("default")} onClick={() => start(f.file, true)} data-testid={`compact-reclaim-${f.file}`}>Give room back</button>
              )}
              {asking === f.file && !running && (
                <span style={{ display: "flex", gap: spacing.sm, alignItems: "center" }}>
                  <span style={cell}>Start now?</span>
                  <button style={btn("default")} onClick={() => start(f.file)} data-testid="compact-yes">Yes, start</button>
                  <button style={btn("default")} onClick={() => setAsking(null)}>No</button>
                </span>
              )}
              {mine && (
                <button style={btn("danger")} onClick={cancel} disabled={cancelling || ["swap", "shrink", "days"].includes(st?.progress?.phase)} data-testid="compact-cancel">{cancelling ? "Stopping…" : "Stop"}</button>
              )}
            </div>
          );
        })}
        {running && <ProgressBar pct={st?.pct} label={`${cmpFileName(st.file)} · ${cmpProgressLabel(st?.progress, st.file)}`} />}
        {!running && st?.result && !error && (
          <div style={{ marginTop: spacing.md, fontSize: 12, color: colors.profit }} data-testid="compact-done">{cmpFileName(st.file)}: {cmpDoneText(st.result)}</div>
        )}
        {error && (
          <div style={{ marginTop: spacing.md, fontSize: 12, color: error === "cancelled" ? colors.warning : colors.loss }} data-testid="compact-error">
            {error === "cancelled" ? "Stopped. The file is exactly as it was." : error}
          </div>
        )}
      </div>
    </Card>
  );
}
