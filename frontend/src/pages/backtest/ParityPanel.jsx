/* frontend/src/pages/backtest/ParityPanel.jsx — ── PARITY_V1_20261030 ── ── PARITY_V3_20261030 ── ── PARITY_DAILY_20261030 ──
   Backtest → Parity: replay one recorded day through a strategy's real
   backtest runner (POST /api/parity/run) and line its trades up against the
   app's paper / live trades of that day. Rows: MATCHED · DIFF_STRIKE ·
   MISSED (backtest only) · EXTRA (app only) · HEDGE (app hedge buy beside a
   paired sell — Velvet folds its wing into the sell) · SYNTHETIC (backtest
   leg on a modelled contract, never paired). Admin only (hidden on 403/404).
   ── PARITY_OPEN_PAIR_20261102 ── a MATCHED row may be open on one side only
   (open_side "bt" | "app": e.g. the backtest still holds a wing the app's
   Dashboard square-off closed) — the Δ exit cell says which side is open.
   Card / btn / inputStyle / apiCall come from Backtest.jsx. */
import React, { useEffect, useRef, useState } from "react";
import { colors, spacing, typography, pnlStyle } from "../../tokens";
import { fmtMoney } from "../../components/kit/format";   // ── UI_ONE_LOOK_20261225 ──
import { Segmented } from "../../components/kit/ui";      // ── VPS_PARITY_20261229 ──

const STATUS = {
  MATCHED: { c: "var(--c-success)", t: "Matched" },
  DIFF_STRIKE: { c: "var(--c-warning)", t: "Different strike" },
  MISSED: { c: "var(--c-loss)", t: "Missed by app" },
  EXTRA: { c: "var(--c-loss)", t: "Extra in app" },
  HEDGE: { c: "var(--c-text-muted)", t: "Hedge (app)" },
  SYNTHETIC: { c: "var(--c-text-muted)", t: "Modelled (backtest)" },
};
const VERDICT = { "match": "var(--c-success)", "same trades, timing differs": "var(--c-warning)",
  "differs at a near-threshold bar": "var(--c-warning)",   /* ── VET_NEAR_OBS_20261106 ── */
  "stop near the line": "var(--c-warning)",                /* ── PARITY_STOP_NEAR_20261221 ── */
  "same trades, app exited manually": "var(--c-warning)",
  "same trades, different strikes": "var(--c-warning)", "trades differ": "var(--c-loss)", "no trades on either side": "var(--c-text-muted)" };
const signed = (v) => (v == null ? "—" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v)}`);
const signedRs = (v) => fmtMoney(v, { dp: 2 });

/* ── VET_NEAR_OBS_20261106 ── a row's label: an exit the app did not take is not "Matched";
   a Velvet difference on a bar within a few points of the trend test is
   "Near-threshold" (amber), not a red miss — live and recorded candles differ
   by about that much. */
function rowLabel(r) {
  const base = STATUS[r.status] || { c: "var(--c-text-muted)", t: r.status };
  if (r.near) return { c: "var(--c-warning)", t: "Near-threshold", was: r.exit_missed ? "exit missed by app" : base.t.toLowerCase() };
  /* ── PARITY_STOP_NEAR_20261221 ── a stop only one side took: its entry put the stop on the other side of the bar's high / low */
  if (r.stop_near && r.stop_near.near) return { c: "var(--c-warning)", t: /* ── PARITY_STOP_NEAR2_20261222 ── */
    r.stop_near.kind === "trail" ? "Trailing exit near the line" : r.stop_near.kind === "mtm" ? "MTM stop near the line" : "Stop near the line" };
  if (r.stop_follow) return { c: "var(--c-warning)", t: "Adjustment · stop near the line" };
  if (r.exit_missed) return { c: "var(--c-loss)", t: "Exit missed by app" };
  /* ── PICK_RECORD_20261218 ── a different strike that was only a tie at the premium cap */
  if (r.status === "DIFF_STRIKE" && r.cap_tie && (r.cap_tie.tie === "yes" || r.cap_tie.tie === "likely")) return { ...base, t: "Different strike · tie at the cap" };
  /* ── ENTRY_ON_TIME_20270101 ── (DEF-445) the account guard left the backtest's strike out */
  if (r.status === "DIFF_STRIKE" && r.cap_tie && r.cap_tie.tie === "blocked") return { ...base, t: "Different strike · not free" };
  return base;
}

function NearNote({ r }) {
  if (r.near_pts == null) return null;
  const d = r.near_detail || {};
  const lv = r.near_live;
  return (
    <div style={{ fontWeight: 500, color: colors.text.muted, whiteSpace: "normal", maxWidth: 240, marginTop: 2 }}>
      {r.near_pts} pts from the trend test · {r.near_bar} bar{r.was ? ` · ${r.was}` : ""}
      <br />recorded O {d.open?.toFixed(2)} C {d.close?.toFixed(2)} · channel {d.ch_bot?.toFixed(2)}/{d.ch_top?.toFixed(2)} · EMA gap {d.ema_gap}
      {lv ? <><br />live O {lv.open.toFixed(2)} C {lv.close.toFixed(2)}</> : null}
    </div>
  );
}

/* ── VET_FEED_PARITY_20261109 ── a one-bar timing difference, measured on the bar where one side
   acted first: amber when within a few points of the trend test. */
function TimingNote({ r, which }) {
  if (r.tnear_pts == null || r.tnear_which !== which) return null;
  const lv = r.tnear_live;
  return (
    <div style={{ color: r.tnear ? "var(--c-warning)" : colors.text.muted, fontWeight: r.tnear ? 600 : 400, whiteSpace: "normal", maxWidth: 170, marginTop: 2 }}>
      {r.tnear ? "near-threshold" : "clear bar"} · {r.tnear_pts} pts · {r.tnear_bar} bar · {r.tnear_first} first
      {lv ? <><br />live O {lv.open.toFixed(2)} C {lv.close.toFixed(2)}</> : null}
    </div>
  );
}

function Leg({ l, pnl, day, scaled }) {
  if (!l) return <span style={{ color: colors.text.muted }}>—</span>;
  const carried = l.entry_day && day && l.entry_day !== day;   // ── PARITY_V2_20261030 ──
  return (
    <div style={{ lineHeight: 1.45 }}>
      <div style={{ fontFamily: "monospace", fontWeight: 600 }}>{l.symbol}</div>
      <div style={{ color: colors.text.secondary }}>
        {carried ? `${l.entry_day.slice(5)} ` : ""}{l.entry_hhmm} @ {l.entry?.toFixed(2)} → {l.exit_hhmm ? `${l.exit_hhmm} @ ${l.exit != null ? l.exit.toFixed(2) : "—"}` : "still open"}
        {l.reason ? ` · ${l.reason}` : ""}{l.wing_modelled ? " · wing modelled" : ""}{l.qty ? ` · qty ${l.qty}` : ""}
      </div>
      {pnl != null && <div style={pnlStyle(pnl)}>{fmtMoney(pnl)}
        {scaled != null && <span style={{ color: colors.text.muted, fontWeight: 500 }}> · at app size {fmtMoney(scaled)}</span>}</div>}
    </div>
  );
}

export default function ParityPanel({ Card, btn, inputStyle, apiCall }) {
  const [meta, setMeta] = useState(null);
  const [day, setDay] = useState("");
  const [sid, setSid] = useState("TSG_V1");
  const [book, setBook] = useState("PAPER");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const [err, setErr] = useState("");
  const [hist, setHist] = useState(null);           // ── PARITY_DAILY_20261030 ──
  /* ── VPS_PARITY_20261229 ── "" = this Mac; else the id of the computer whose nightly copy is held here */
  const [machine, setMachine] = useState("");
  const [machines, setMachines] = useState([]);
  const of = machine ? `&machine=${encodeURIComponent(machine)}` : "";
  const other = machines.find((m) => m.id === machine)?.label;
  const app = other || "App";
  const now = useRef("");                           // the answer for a computer that is no longer chosen is dropped
  const loadHist = () => apiCall(`/api/parity/history?days=10${of}`).then((h) => { if (now.current === machine) { setHist(h); setMachines(h.machines || []); } })
    .catch(() => { if (now.current === machine) setHist(null); });
  useEffect(() => { loadHist(); }, [apiCall, machine]);      // apiCall is stable; loadHist only wraps it  ── PARITY_DAILY_FIX1_20261030 ──
  const choose = (m) => { now.current = m; setMachine(m); setRes(null); setErr(""); setHist(null); setDay(""); setBook(m ? "LIVE" : "PAPER"); };
  const openStored = async (d, sidX, bookX) => {
    setDay(d); setSid(sidX); setBook(bookX); setErr(""); setBusy(true);
    try { const r = await apiCall(`/api/parity/result?day=${d}&strategy_id=${sidX}&book=${bookX}${of}`); if (now.current === machine) setRes(r); }
    catch (e) { if (now.current === machine) setErr(e.message); } finally { setBusy(false); }
  };

  useEffect(() => {
    apiCall(`/api/parity/days?limit=20${of}`).then((m) => { if (now.current !== machine) return; setMeta(m); if (m.days?.length) setDay(m.days[0].day); })
      .catch((e) => setMeta(/HTTP 40[34]|Forbidden|Not Found/i.test(String(e.message)) ? false : { strategies: [], days: [], error: e.message }));
  }, [apiCall, machine]);

  if (meta === false) return null;
  const run = async () => {
    setBusy(true); setErr(""); setRes(null);
    const body = machine ? { day, strategy_id: sid, book, machine } : { day, strategy_id: sid, book };
    try { const r = await apiCall("/api/parity/run", { method: "POST", body: JSON.stringify(body) }); if (now.current === machine) { setRes(r); loadHist(); } }
    catch (e) { if (now.current === machine) setErr(e.message); } finally { setBusy(false); }
  };
  const s = res?.summary;
  const th = { padding: "6px 10px", borderBottom: `1px solid ${colors.border.dark}`, fontWeight: 600, textAlign: "left", whiteSpace: "nowrap" };
  const td = { padding: "8px 10px", verticalAlign: "top", fontSize: 12 };
  return (
    <Card elevated style={{ padding: spacing.lg, marginBottom: spacing.xl }}>
      <div style={{ ...typography.label, color: colors.text.muted, marginBottom: spacing.sm }}>Backtest vs app — parity</div>
      <div style={{ fontSize: 13, color: colors.text.secondary, lineHeight: 1.5, marginBottom: spacing.md }}>
        Replays a recorded day through the strategy's own backtest runner, with the config it ran with that morning, and lines
        its trades up against the app's trades of that day — legs that closed that day (also positions carried in) and legs still
        open at the close (entry only).
      </div>
      {/* ── VPS_PARITY_20261229 ── */ machines.length > 0 && (
        <div style={{ marginBottom: spacing.md }}>
          <Segmented label="Whose trades" value={machine} onChange={choose} options={[["", "This Mac"], ...machines.map((m) => [m.id, m.label])]} />
        </div>
      )}
      {hist?.days?.length > 0 && (
        <div style={{ marginBottom: spacing.lg }}>
          <div style={{ fontSize: 12, color: colors.text.muted, marginBottom: spacing.xs }}>
            {other ? `Daily results of ${other}, made in the evening (from 17:10) when the copy of its trades has come; click one to open it`
              : "Daily results — run automatically at 15:50 after the recorder's final pull; click one to open it"}
          </div>
          <div style={{ overflowX: "auto" }}>
            <table style={{ borderCollapse: "collapse", fontSize: 12 }}>
              <thead><tr style={{ color: colors.text.muted }}>
                <th style={{ ...th, paddingLeft: 0 }}>Day</th>
                {(hist.strategies || []).map((x) => <th key={x.id} style={th}>{x.name}</th>)}
              </tr></thead>
              <tbody>
                {hist.days.map((d) => (
                  <tr key={d.day} style={{ borderTop: `1px solid ${colors.border.light}` }}>
                    <td style={{ ...td, paddingLeft: 0, fontFamily: "monospace", whiteSpace: "nowrap" }}>{d.day}</td>
                    {(hist.strategies || []).map((x) => {
                      const rs = d.results.filter((r) => r.strategy_id === x.id);
                      return (
                        <td key={x.id} style={{ ...td, whiteSpace: "nowrap" }}>
                          {rs.length ? rs.map((r) => {
                            const sym = (r.line || "").match(/ (✓|⚠|✗|—|!) /);
                            const col = r.pending || sym?.[1] === "—" ? colors.text.muted : !r.ok || sym?.[1] === "✗" || sym?.[1] === "!" ? colors.loss
                              : sym?.[1] === "⚠" ? colors.warning : sym?.[1] === "✓" ? colors.success : colors.text.muted;
                            return (
                              <button key={r.book} type="button" onClick={() => openStored(d.day, x.id, r.book)} title={r.line}
                                style={{ display: "block", background: "none", border: "none", padding: "1px 0", cursor: "pointer",
                                         color: col, fontSize: 12, textAlign: "left", fontFamily: "inherit" }}>
                                {(r.line || "").replace(`${x.name} `, "").replace(`${x.name}`, "")}
                              </button>
                            );
                          }) : <span style={{ color: colors.text.muted }}>·</span>}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      <div style={{ display: "flex", gap: spacing.md, flexWrap: "wrap", alignItems: "flex-end" }}>
        <label style={{ fontSize: 12, color: colors.text.muted }}>Day<br />
          <select aria-label="Day" style={{ ...inputStyle, minWidth: 190 }} value={day} onChange={(e) => setDay(e.target.value)}>
            {(meta?.days || []).map((d) => <option key={d.day} value={d.day}>{d.day} · {d.quality || "—"}{d.configs ? "" : " · no config"}</option>)}
          </select>
        </label>
        <label style={{ fontSize: 12, color: colors.text.muted }}>Strategy<br />
          <select aria-label="Strategy" style={{ ...inputStyle, minWidth: 150 }} value={sid} onChange={(e) => setSid(e.target.value)}>
            {(meta?.strategies || []).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
          </select>
        </label>
        <label style={{ fontSize: 12, color: colors.text.muted }}>Book<br />
          <select aria-label="Book" style={{ ...inputStyle, minWidth: 110 }} value={book} onChange={(e) => setBook(e.target.value)}>
            <option value="PAPER">Paper</option><option value="LIVE">Live</option>
          </select>
        </label>
        <button style={btn("primary")} onClick={run} disabled={busy || !day}>{busy ? "Replaying…" : "Compare"}</button>
      </div>
      {meta?.error && <div style={{ marginTop: spacing.sm, fontSize: 12, color: colors.loss }}>{meta.error}</div>}
      {err && <div style={{ marginTop: spacing.sm, fontSize: 12, color: colors.loss }}>{err}</div>}
      {res && !res.ok && <div style={{ marginTop: spacing.md, fontSize: 13, color: res.pending ? colors.warning : colors.loss }}>{res.error}{res.pending ? ". It is compared by itself when they are here." : ""}</div>}
      {res?.ok && (
        <div style={{ marginTop: spacing.lg }}>
          <div style={{ display: "flex", gap: spacing.md, flexWrap: "wrap", alignItems: "baseline", marginBottom: spacing.sm }}>
            <span style={{ fontSize: 15, fontWeight: 700, color: VERDICT[s.verdict] || colors.text.primary }}>{res.name} · {res.day} · {s.verdict}</span>
            <span style={{ fontSize: 12.5, color: colors.text.secondary }}>
              {s.matched} matched · {s.diff_strike} different strike · {s.missed} missed · {s.extra} extra
              {s.hedge ? ` · ${s.hedge} hedge` : ""}{s.synthetic ? ` · ${s.synthetic} modelled` : ""}{s.open ? ` · ${s.open} still open` : ""}{s.manual_exits ? ` · ${s.manual_exits} manual exit${s.manual_exits > 1 ? "s" : ""}` : ""}{s.exit_missed ? ` · ${s.exit_missed} exit missed` : ""}{s.near_threshold ? ` · ${s.near_threshold} near-threshold` : ""}{s.cap_ties ? ` · ${s.cap_ties} tie at the cap` : ""}{s.cap_blocked ? ` · ${s.cap_blocked} strike${s.cap_blocked > 1 ? "s" : ""} not free` : ""}{/* ── PARITY_STOP_NEAR_20261221 ── */ s.stop_near ? ` · ${s.stop_near} stop near the line` : ""}{/* ── PARITY_POLISH_20261107 ── entries and exits counted apart */ s.entry_same_minute == null
                ? ` · ${s.same_minute}/${s.paired} same minute`
                : ` · ${s.entry_same_minute}/${s.paired} entered same minute${s.exit_compared ? ` · ${s.exit_same_minute}/${s.exit_compared} exited same minute` : ""}`}
              {res.replayed_from && res.replayed_from !== res.day ? ` · replayed from ${res.replayed_from}` : ""}
            </span>
          </div>
          <div style={{ fontSize: 12.5, color: colors.text.secondary, marginBottom: spacing.md }}>
            P/L before charges — backtest{s.size_differs ? " (at app size)" : ""} <b style={pnlStyle(s.bt_pnl)}>{fmtMoney(s.bt_pnl)}</b> ·{" "}
            {other || "app"}{s.hedge ? " (excl. hedges)" : ""} <b style={pnlStyle(s.app_pnl)}>{fmtMoney(s.app_pnl)}</b>
            {s.hedge && s.hedge_pnl ? <> · hedges <b style={pnlStyle(s.hedge_pnl)}>{fmtMoney(s.hedge_pnl)}</b></> : null} · replayed in {res.took_s}s
          </div>
          {res.notes?.length > 0 && (
            <ul style={{ margin: `0 0 ${spacing.md}px`, paddingLeft: 18, fontSize: 12, color: colors.text.muted }}>
              {res.notes.map((n, i) => <li key={i}>{n}</li>)}
            </ul>
          )}
          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
              <thead><tr style={{ color: colors.text.muted }}>
                <th style={th}>Status</th><th style={th}>Leg</th><th style={th}>Backtest</th><th style={th}>{app} ({res.book.toLowerCase()})</th>
                <th style={th}>Δ entry</th><th style={th}>Δ exit</th>
              </tr></thead>
              <tbody>
                {res.rows.map((r, i) => {
                  const st = rowLabel(r);                 /* ── VET_NEAR_OBS_20261106 ── */
                  const x = r.bt || r.app;
                  return (
                    <tr key={i} style={{ borderTop: `1px solid ${colors.border.light}` }}>
                      <td style={{ ...td, color: st.c, fontWeight: 700, whiteSpace: "nowrap" }}>{/* ── VPS_PARITY_20261229 ── */ other ? st.t.replace(/\bapp\b/, other) : st.t}{r.open ? <div style={{ fontWeight: 500, color: colors.text.muted }}>open · entry only</div> : null}{r.near ? <NearNote r={{ ...r, was: st.was }} /> : null}{/* ── PICK_RECORD_20261218 ── */ r.cap_tie && r.cap_tie.text ? <div style={{ fontWeight: 500, color: colors.text.muted, whiteSpace: "normal", maxWidth: 240, marginTop: 2 }}>{r.cap_tie.text}</div> : null}{/* ── PARITY_STOP_NEAR_20261221 ── */ (r.stop_near || r.stop_follow) && (r.stop_near || r.stop_follow).text ? <div style={{ fontWeight: 500, color: colors.text.muted, whiteSpace: "normal", maxWidth: 240, marginTop: 2 }}>{(r.stop_near || r.stop_follow).text}</div> : null}{r.carried_in ? <div style={{ fontWeight: 500, color: colors.text.muted }}>carried in · entered {(r.app || r.bt || {}).entry_day || "earlier"}</div> : null}</td>
                      <td style={{ ...td, whiteSpace: "nowrap" }}>{x.side} {x.type}</td>
                      <td style={td}><Leg l={r.bt} pnl={r.bt_pnl} day={res.day} scaled={r.bt_pnl_at_app_qty} /></td>
                      <td style={td}><Leg l={r.app} pnl={r.app_pnl} day={res.day} /></td>
                      <td style={{ ...td, whiteSpace: "nowrap" }}>{r.entry_delta_min != null ? <>{signed(r.entry_delta_min)} min<br />{signedRs(r.entry_px_diff)}</> : "—"}<TimingNote r={r} which="entry" /></td>
                      <td style={{ ...td, whiteSpace: "nowrap" }}>{r.exit_delta_min != null ? <>{signed(r.exit_delta_min)} min<br />{signedRs(r.exit_px_diff)}</> : "—"}<TimingNote r={r} which="exit" />{r.open_side ? <div style={{ color: colors.text.muted }}>{r.open_side === "bt" ? "backtest still open" : `${other || "app"} still open`}</div>
                        : r.same_reason === false ? <div style={{ color: colors.warning }}>other reason</div> : null}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {!res.rows.length && <div style={{ fontSize: 12, color: colors.text.muted }}>Neither side traded.</div>}
        </div>
      )}
    </Card>
  );
}
