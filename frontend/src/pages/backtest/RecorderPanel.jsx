/* frontend/src/pages/backtest/RecorderPanel.jsx — ── CHECKS_LAYOUT_20261029 ──
   Backtest → Backfill: the own NIFTY data recorder (DATA_RECORDER_20261029),
   moved here from the Dashboard at Anbu's request. GET /api/recorder/status
   (every 30 s while the tab is open): per-day grade, instruments, lost
   contracts, errors, spot bars, completeness, last pull; where the DB and the
   backups live (amber while backups stay on this Mac) with an inline folder
   field; "Pull now" runs one pass on the recorder's own worker. Hidden on
   403/404. Card / btn / inputStyle come from Backtest.jsx so it matches. */
import React, { useCallback, useEffect, useState } from "react";
import { getApiBase } from "../../api/base";
import { colors, spacing, typography } from "../../tokens";
import { fmtDay, fmtTime, fmtWhen } from "../../components/kit/format";   // ── UI_ONE_LOOK_20261225 ──
import { Segmented, useAsk } from "../../components/kit/ui";   // ── REC_SWITCH_20261226 ──
import { REC_OFF_ASK, recAlert, recCanSwitch, recIndexLine, recLine, recMissed, recTone } from "./recorderText";

const F = { fmtDay, fmtTime, fmtWhen };
const TONE = { good: "var(--c-success)", warn: "var(--c-warning)", off: "var(--c-text-secondary)", wait: "var(--c-text-secondary)" };

const GRADE = {
  clean: { c: "var(--c-success)", t: "clean" },
  partial: { c: "var(--c-warning)", t: "partial" },
  lost: { c: "var(--c-loss)", t: "lost" },
  recording: { c: "var(--c-text-secondary)", t: "recording" },
};

async function api(path, method = "GET", body) {
  const r = await fetch(`${getApiBase()}${path}`, { method, headers: { "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(j.detail || `HTTP ${r.status}`); e.status = r.status; throw e; }
  return j;
}

export default function RecorderPanel({ Card, btn, inputStyle }) {
  const [st, setSt] = useState(null);
  const [err, setErr] = useState("");
  const [folder, setFolder] = useState("");
  const [edit, setEdit] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [seam, setSeam] = useState(null);           // ── SEAM_CHECK_20261031 ──
  const [seamBusy, setSeamBusy] = useState(false);
  const { ask, dialog } = useAsk();                 // ── REC_SWITCH_20261226 ──

  const load = useCallback(async () => {
    try { setSt(await api("/api/recorder/status?days=10")); setErr(""); }
    catch (e) { if (e.status === 403 || e.status === 404) setSt(false); else setErr(e.message); }
  }, []);
  useEffect(() => { load(); const t = setInterval(load, 30000); return () => clearInterval(t); }, [load]);
  useEffect(() => { api("/api/recorder/seam").then((r) => setSeam(r.last || null)).catch(() => {}); }, []);
  const runSeam = async () => {
    setSeamBusy(true); setMsg("");
    try { const r = await api("/api/recorder/seam?days=5", "POST"); if (r.error) setMsg(`Seam check: ${r.error}`); else setSeam(r); }
    catch (e) { setMsg(`Seam check failed: ${e.message}`); } finally { setSeamBusy(false); }
  };

  if (st === false) return null;
  const off = st?.backup_off_machine;
  const days = st?.days || [];
  const lb = st?.last_backup;

  const pull = async () => {
    setBusy(true); setMsg("");
    try { await api("/api/recorder/pull", "POST", {}); setMsg("Pass started — the table refreshes as it lands."); setTimeout(load, 5000); }
    catch (e) { setMsg(`Not started: ${e.message}`); } finally { setBusy(false); }
  };
  /* ── REC_SWITCH_20261226 ── the switch: off asks first (a day not recorded cannot be downloaded whole again) */
  const setOn = async (want) => {
    if (busy || !st?.health || want === (st.health.on ? "on" : "off")) return;
    if (want === "off" && !(await ask(REC_OFF_ASK))) return;
    setBusy(true); setMsg("");
    try {
      await api("/api/recorder/settings", "POST", { enabled: want === "on" });
      setMsg(want === "on" ? "Recording is on. The first look runs within a minute." : "Recording is off.");
      await load();
    } catch (e) { setMsg(`Not changed: ${e.message}`); } finally { setBusy(false); }
  };
  const h = st?.health;
  const tone = recTone(h), missed = recMissed(h, F);

  const saveFolder = async () => {
    setBusy(true); setMsg("");
    try { await api("/api/recorder/settings", "POST", { backup_dir: folder.trim() }); setEdit(false); setMsg("Backup folder saved."); await load(); }
    catch (e) { setMsg(`Not saved: ${e.message}`); } finally { setBusy(false); }
  };

  const th = { padding: "6px 10px", borderBottom: `1px solid ${colors.border.dark}`, fontWeight: 600, whiteSpace: "nowrap", textAlign: "right" };
  const td = { padding: "6px 10px", textAlign: "right", whiteSpace: "nowrap" };
  return (
    <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.xl }}>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: spacing.md, flexWrap: "wrap", marginBottom: spacing.sm }}>
        <div style={{ ...typography.label, color: colors.text.muted }}>Own data recorder (Kite · NIFTY)</div>
        <div style={{ display: "flex", gap: spacing.sm }}>
          <button style={btn("default")} onClick={load} disabled={busy}>Check again</button>
          <button style={btn("default")} onClick={pull} disabled={busy || st?.busy}>{st?.busy ? "Recording…" : "Pull now"}</button>
        </div>
      </div>
      <div style={{ fontSize: 13, color: colors.text.secondary, lineHeight: 1.5, marginBottom: spacing.md }}>
        Exchange 1m candles from Kite for NIFTY spot and every strike within ±10 steps of the day's range, for the current-week,
        next-week and monthly expiries — pulled every 30 min from 09:45, finalised at 15:40 (15:32 on expiry day). Stored beside
        backtest.db; Dhan data is never touched. A backtest uses a recorded day once the seam check below has passed.
      </div>
      {/* ── REC_SWITCH_20261226 ── is it recording, the switch, the days missed */}
      {h && (
        <div data-testid="rec-check" data-state={h.state} style={{ display: "flex", alignItems: "center", gap: `${spacing.sm}px ${spacing.md}px`, flexWrap: "wrap",
              padding: `${spacing.sm}px ${spacing.md}px`, marginBottom: spacing.md, borderRadius: 10, background: colors.bg.tertiary }}>
          <span aria-hidden="true" style={{ width: 10, height: 10, borderRadius: 5, background: TONE[tone], flexShrink: 0 }} />
          <span data-testid="rec-line" style={{ flex: "1 1 320px", minWidth: 0, fontSize: 13, lineHeight: 1.5, color: colors.text.primary }}>{recLine(h, F)}</span>
          {recCanSwitch(h) && <Segmented label="Recording" options={[["on", "On"], ["off", "Off"]]} value={h.on ? "on" : "off"} onChange={setOn} />}
        </div>
      )}
      {missed && (
        <div data-testid="rec-missed" style={{ fontSize: 12.5, lineHeight: 1.5, color: colors.warning, marginBottom: spacing.md }}>
          {missed} {recAlert(h, F)}
        </div>
      )}
      {/* ── INDEX_RECORDER_20261229 ── Sensex and BankNifty, once an evening */}
      {h?.on && recIndexLine(st.index, F) && (
        <div data-testid="rec-index" style={{ fontSize: 13, lineHeight: 1.5, color: colors.text.secondary, marginBottom: spacing.md }}>{recIndexLine(st.index, F)}</div>
      )}
      {err && <div style={{ fontSize: 12, color: colors.loss, marginBottom: spacing.sm }}>{err}</div>}
      {st?.last_error && <div style={{ fontSize: 12, color: colors.warning, marginBottom: spacing.sm }}>Last pass stopped: {st.last_error}</div>}

      {st && !days.length && <div style={{ fontSize: 12, color: colors.text.muted }}>No day recorded yet — the first pass runs within a minute of the app starting (admin licence, Kite logged in).</div>}
      {days.length > 0 && (
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
            <thead>
              <tr style={{ color: colors.text.muted }}>
                <th style={{ ...th, textAlign: "left" }}>Day</th><th style={{ ...th, textAlign: "left" }}>Grade</th>
                <th style={th}>Recorded / band</th><th style={th}>Lost (expired)</th><th style={th}>Errors</th>
                <th style={th}>Spot bars</th><th style={th}>Completeness</th><th style={th}>Last pull</th>
              </tr>
            </thead>
            <tbody>
              {days.map((d, i) => {
                const g = GRADE[d.quality] || { c: colors.text.muted, t: d.quality || "—" };
                return (
                  <tr key={d.day} style={{ background: i % 2 ? "transparent" : colors.bg.secondary }}>
                    <td style={{ ...td, textAlign: "left", fontFamily: "monospace" }}>{d.day}</td>
                    <td style={{ ...td, textAlign: "left", color: g.c, fontWeight: 600 }}>{g.t}</td>
                    <td style={td}>{d.pulled_n} / {d.band_n}</td>
                    <td style={{ ...td, color: d.lost_n ? colors.warning : undefined }}>{d.lost_n || "—"}</td>
                    <td style={{ ...td, color: d.error_n ? colors.loss : undefined }}>{d.error_n || "—"}</td>
                    <td style={{ ...td, color: d.spot_bars < 375 && d.quality !== "recording" ? colors.warning : undefined }}>{d.spot_bars}</td>
                    <td style={td}>{d.completeness != null ? `${(d.completeness * 100).toFixed(1)}%` : "—"}</td>
                    <td style={td}>{fmtTime(d.last_pull_at || null)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {st && (
        <div style={{ marginTop: spacing.md, paddingTop: spacing.md, borderTop: `1px solid ${colors.border.dark}`,
                      display: "flex", alignItems: "center", gap: spacing.md, flexWrap: "wrap", fontSize: 12.5 }}>
          <span style={{ color: off ? colors.text.secondary : colors.warning, flex: "1 1 320px", minWidth: 0 }}>
            Backups: <span style={{ fontFamily: "monospace" }}>{st.backup_dir}</span>
            {off ? " (off this Mac)" : " — still on this Mac; a disk failure would lose recorded days that cannot be downloaded again."}
            {lb?.day ? ` Last copy ${lb.day}.` : ""} Keeps {st.keep}.
          </span>
          {!edit && <button style={btn("default")} onClick={() => { setFolder(off ? st.backup_dir : ""); setEdit(true); }}>{off ? "Change folder" : "Set backup folder"}</button>}
        </div>
      )}
      {edit && (
        <div style={{ marginTop: spacing.sm, display: "flex", gap: spacing.sm, flexWrap: "wrap", alignItems: "center" }}>
          <input aria-label="Backup folder" style={{ ...inputStyle, flex: "1 1 360px", minWidth: 0 }} value={folder} onChange={(e) => setFolder(e.target.value)}
            placeholder="~/Library/Mobile Documents/com~apple~CloudDocs/ScalpRecorder" />
          <button style={btn("primary")} onClick={saveFolder} disabled={busy || !folder.trim()}>Save folder</button>
          <button style={btn("default")} onClick={() => setEdit(false)} disabled={busy}>Cancel</button>
        </div>
      )}
      {/* ── SEAM_CHECK_20261031 ── Kite vs Dhan; a pass lets every backtest add recorded data (RECORDED_AUTO_20261216) */}
      <div style={{ marginTop: spacing.md, paddingTop: spacing.md, borderTop: `1px solid ${colors.border.dark}` }}>
        <div style={{ display: "flex", alignItems: "center", gap: spacing.md, flexWrap: "wrap" }}>
          <span style={{ fontSize: 12.5, fontWeight: 600, color: colors.text.primary }}>Seam check (Kite vs Dhan)</span>
          {seam && <span style={{ fontSize: 12.5, fontWeight: 700, color: seam.ok ? colors.success : colors.loss }}>{seam.ok ? "passed" : "failed"}</span>}
          {seam?.checked_at && <span style={{ fontSize: 12, color: colors.text.muted }}>{fmtWhen(seam.checked_at)}</span>}
          <span style={{ flex: 1 }} />
          <button style={btn("default")} onClick={runSeam} disabled={seamBusy}>{seamBusy ? "Comparing…" : "Run seam check"}</button>
        </div>
        <div style={{ fontSize: 12, color: colors.text.secondary, marginTop: spacing.xs }}>
          Pulls NIFTY 1m from Kite for 5 Dhan-era sessions and compares minute by minute ({seam?.rule || "≥370 common minutes, shift 0, mean |Δclose| ≤ 0.50"}).
          A pass lets backtests use recorded data after the Dhan chain ends.   {/* ── RECORDED_AUTO_20261216 ── */}
        </div>
        {seam?.days?.length > 0 && (
          <div style={{ overflowX: "auto", marginTop: spacing.sm }}>
            <table style={{ borderCollapse: "collapse", fontSize: 12 }}>
              <thead><tr style={{ color: colors.text.muted }}>
                <th style={{ ...th, textAlign: "left" }}>Day</th><th style={th}>Common min</th><th style={th}>Only Kite</th><th style={th}>Only Dhan</th>
                <th style={th}>Shift</th><th style={th}>Mean |Δclose|</th><th style={th}>Max |Δhigh/low|</th><th style={{ ...th, textAlign: "left" }}>Result</th>
              </tr></thead>
              <tbody>{seam.days.map((d) => (
                <tr key={d.day}>
                  <td style={{ ...td, textAlign: "left", fontFamily: "monospace" }}>{d.day}</td>
                  <td style={td}>{d.common ?? "—"}</td><td style={td}>{d.only_kite ?? "—"}</td><td style={td}>{d.only_corpus ?? "—"}</td>
                  <td style={td}>{d.shift_min == null ? "—" : `${d.shift_min} min`}</td>
                  <td style={td}>{d.mean_abs_close ?? "—"}</td>
                  <td style={td}>{d.max_abs_high == null ? "—" : `${d.max_abs_high} / ${d.max_abs_low}`}</td>
                  <td style={{ ...td, textAlign: "left", color: d.ok ? colors.success : colors.loss }}>{d.ok ? "ok" : (d.error || "differs")}</td>
                </tr>))}</tbody>
            </table>
          </div>
        )}
        {seam?.chain && (seam.chain.dhan || seam.chain.recorded) && (
          <div style={{ fontSize: 12, color: colors.text.secondary, marginTop: spacing.xs }}>
            Option chain shape — Dhan (last month): {seam.chain.dhan ? `${seam.chain.dhan.contracts_per_day} contracts/day, ${seam.chain.dhan.bars_per_contract_day} bars each` : "—"} ·
            recorded (clean days): {seam.chain.recorded ? `${seam.chain.recorded.contracts_per_day} contracts/day, ${seam.chain.recorded.bars_per_contract_day} bars each` : "—"}.
            Recorded days hold a wider strike set, so a backtest may pick strikes the Dhan era could not offer.
          </div>
        )}
      </div>
      {st?.db_path && <div style={{ marginTop: spacing.sm, fontSize: 11.5, color: colors.text.muted }}>DB: <span style={{ fontFamily: "monospace" }}>{st.db_path}</span>{st.size_mb != null ? ` · ${st.size_mb} MB` : ""}{st.session_config_days ? ` · strategy configs saved for ${st.session_config_days} day${st.session_config_days > 1 ? "s" : ""}` : ""}</div>}
      {msg && <div style={{ marginTop: spacing.sm, fontSize: 12, color: msg.startsWith("Not") ? colors.loss : colors.text.secondary }}>{msg}</div>}
      {dialog}
    </Card>
  );
}
