/* frontend/src/components/analytics/TrustPanel.jsx — ── TRUST_VIEW_20261217 ── (TD-279)
   Analytics → Trust: how far LIVE sits from the backtest. Per source (the VPS mirror, the Mac month) and
   strategy: slippage per unit per fill against the backtest's own price (S), split into delay and spread,
   the same for wings (W), and LIVE net − replay net per lot-session (G) with the lines that make it up.
   Three views: all sessions, without kill-button sessions, clean sessions only. Admin only: the tab is shown
   to an admin licence and the panel hides itself on 403 / 404. */
import React, { useCallback, useEffect, useState } from "react";
import { getApiBase } from "../../api/base";
import { colors, spacing } from "../../tokens";
import { count, fmtDay, fmtMoney, fmtWhen, toneOf } from "../kit/format";   // ── UI_ONE_LOOK_20261225 ── (TD-360, findings 30, 31) the amounts, days and times of every other page
import { tradeName } from "../../strategies/displayNames";   // ── UI_CHECK_20261228 ── (DEF-361)

async function api(path, method = "GET", body) {
  const r = await fetch(`${getApiBase()}${path}`, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(j.detail || `HTTP ${r.status}`); e.status = r.status; throw e; }
  return j;
}
const nameOf = (sid) => tradeName(sid, true);   // admin page
const MEASURED = ["VET_V1", "IC_V2", "IC_V4", "TMA_V2", "TSG_V2", "BB_V3", "SNX_V1", "EMC_V1"];   // ── TRUST_TSG2_20261218 ──, SLIP_REPORT_20261229, EMBER_F_20270101
const VIEWS = [["CLEAN", "Clean sessions"], ["EXCL_KILL", "Without kill-button sessions"], ["ALL", "All sessions"]];
const LINES = [["missed", "Missed"], ["extra", "Extra"], ["contract", "Other strike"], ["timing", "Timing"], ["human", "By hand"], ["ops", "Operations"],
  ["entry_px", "Entry price"], ["exit_px", "Exit price"], ["trigger_px", "Stop / target price"], ["path", "Other exit"], ["wing", "Wing"], ["charges", "Charges"]];
const rs = (v, d = 0) => fmtMoney(v, { sign: false, dp: d });
const cost = (v) => toneOf(v == null ? null : -v);       // slippage: + is a cost
const gain = toneOf;                                     // gap: − is LIVE behind
const day = (d) => fmtDay(d, { weekday: false });
/* ── ENTRY_ON_TIME_20270101 ── (TD-298) the legs on another strike: {n, rs, ties, ties_rs, blocked, blocked_rs} */
function otherStrike(o) {
  const left = o.n - o.ties - o.blocked;
  return `${count(o.n, "leg")}: ${[[o.ties, count(o.ties, "tie at the cap", "ties at the cap"), o.ties_rs], [o.blocked, `${o.blocked} because the backtest's strike was not free on the account`, o.blocked_rs],
    [left, `${left} not explained`, o.rs - o.ties_rs - o.blocked_rs]].filter(([k]) => k > 0).map(([, t, v]) => `${t} (${rs(v)})`).join(", ")}`;
}

export default function TrustPanel({ card }) {
  const [data, setData] = useState(null);
  const [src, setSrc] = useState("");
  const [view, setView] = useState("CLEAN");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [notes, setNotes] = useState({ marks: [], calendar: [] });
  const [form, setForm] = useState({ day: "", strategy: "VET_V1", clean: "N", note: "" });
  const [kit, setKit] = useState({ folder: "", d_from: "", d_to: "", label: "" });   // ── TRUST_WIDEN_20261217 ──

  const load = useCallback(async () => {
    try {
      const [s, m] = await Promise.all([api("/api/trust/summary"), api("/api/trust/marks")]);
      setData(s); setNotes(m);
      setSrc((cur) => (cur && (s.sources || []).some((x) => x.source === cur) ? cur : ((s.sources || [])[0] || {}).source || ""));
    } catch (e) { if (e.status === 403 || e.status === 404) setData(false); else setMsg(e.message); }
  }, []);
  useEffect(() => { load(); }, [load]);
  if (data === false) return null;

  const runNow = async () => {
    setBusy(true); setMsg("");
    try { const r = await api("/api/trust/run", "POST"); setMsg(r.started ? "Working it out again; this takes a few minutes. Reload to see the result." : "A run is already going."); }
    catch (e) { setMsg(e.message); } finally { setBusy(false); }
  };
  const importKit = async () => {   // ── TRUST_WIDEN_20261217 ──
    setMsg("");
    try { const r = await api("/api/trust/import_kit", "POST", kit); setMsg(r.started ? "Reading the copy and replaying its sessions; this takes a few minutes. Reload to see it." : "A run is already going; try again when it ends."); }
    catch (e) { setMsg(e.message); }
  };
  const saveDay = async () => {
    setMsg("");
    try { await api("/api/trust/calendar", "POST", form); setMsg("Saved. It counts from the next run."); await load(); }
    catch (e) { setMsg(e.message); }
  };

  const box = card || { background: colors.bg.secondary, border: `1px solid ${colors.border.light}`, borderRadius: 8, padding: spacing.lg };
  const th = { padding: "6px 10px", borderBottom: `1px solid ${colors.border.dark}`, fontWeight: 600, textAlign: "right", whiteSpace: "nowrap", color: colors.text.muted, fontSize: 12 };
  const td = { padding: "6px 10px", textAlign: "right", whiteSpace: "nowrap", fontSize: 12, color: colors.text.primary };
  const inp = { padding: "6px 8px", borderRadius: 6, border: `1px solid ${colors.border.light}`, background: colors.bg.input, color: colors.text.primary, fontSize: 12 };
  const btnS = { padding: "6px 12px", borderRadius: 6, border: `1px solid ${colors.border.light}`, background: colors.bg.tertiary, color: colors.text.primary, fontSize: 12, fontWeight: 600, cursor: "pointer" };
  const sources = (data && data.sources) || [];
  const cur = sources.find((x) => x.source === src);
  const sum = (cur && cur.summary) || {};
  const sids = Array.from(new Set([...Object.keys(sum.S || {}), ...Object.keys(sum.G || {})])).sort();
  const told = sids.filter((sid) => { const o = ((sum.other_strike || {})[sid] || {})[view]; return o && o.ties + o.blocked > 0; });   // ── ENTRY_ON_TIME_20270101 ──

  return (
    <div style={box}>
      <div style={{ display: "flex", alignItems: "center", gap: spacing.md, flexWrap: "wrap", marginBottom: spacing.sm }}>
        <div style={{ fontSize: 14, fontWeight: 700, color: colors.text.primary }}>Backtest trust</div>
        <div style={{ fontSize: 12, color: colors.text.secondary, flex: "1 1 320px" }}>
          What LIVE paid per unit against the backtest's own price, and how far LIVE's net is from a replay of the same sessions. A cost is shown in red.
        </div>
        {sources.length > 1 && (
          <select aria-label="Source" value={src} onChange={(e) => setSrc(e.target.value)} style={inp}>
            {sources.map((x) => <option key={x.source} value={x.source}>{x.label || x.source}</option>)}
          </select>
        )}
        <select aria-label="View" value={view} onChange={(e) => setView(e.target.value)} style={inp}>
          {VIEWS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <button type="button" onClick={runNow} disabled={busy || (data && data.running)} style={btnS}>{data && data.running ? "Running…" : "Run now"}</button>
      </div>
      {msg && <div style={{ fontSize: 12, color: colors.text.secondary, marginBottom: spacing.sm }}>{msg}</div>}
      {!data ? <div style={{ fontSize: 12, color: colors.text.muted }}>Loading…</div> : !cur ? (
        <div style={{ fontSize: 12, color: colors.text.muted }}>
          Nothing measured yet. The first result appears after the evening run (17:10 on a trading day) once the VPS's copy can be read.
        </div>
      ) : (
        <>
          <div style={{ fontSize: 12, color: colors.text.muted, marginBottom: spacing.sm }}>
            {cur.label || cur.source} · sessions {day(cur.d_from)} to {day(cur.d_to)} · worked out {fmtWhen(cur.ran_at)}
          </div>
          <div style={{ overflowX: "auto" }}>
            <table style={{ borderCollapse: "collapse", width: "100%" }}>
              <thead><tr>
                <th style={{ ...th, textAlign: "left" }}>Strategy</th><th style={th}>Slippage / unit</th><th style={th}>80% range</th><th style={th}>Fills</th>
                <th style={{ ...th, textAlign: "left" }}>Reading</th><th style={th}>Delay</th><th style={th}>Spread</th><th style={th}>Wings / unit</th>
                <th style={th}>Live − backtest / lot-session</th><th style={th}>80% range</th><th style={th}>Sessions</th>
              </tr></thead>
              <tbody>
                {sids.map((sid) => {
                  const S = (((sum.S || {})[sid] || {})[view] || {}).S || {};
                  const W = (((sum.S || {})[sid] || {})[view] || {}).W || {};
                  const G = ((sum.G || {})[sid] || {})[view] || {};
                  const sp = (sum.S_split || {})[sid] || {};
                  return (
                    <tr key={sid}>
                      <td style={{ ...td, textAlign: "left", fontWeight: 600 }}>{nameOf(sid)}</td>
                      <td style={{ ...td, color: cost(S.value), fontWeight: 600 }}>{rs(S.value, 2)}</td>
                      <td style={td}>{S.lo == null ? "—" : `${rs(S.lo, 2)} to ${rs(S.hi, 2)}`}</td>
                      <td style={td}>{S.n ?? "—"}</td>
                      <td style={{ ...td, textAlign: "left", color: colors.text.secondary }}>{S.read || "—"}</td>
                      <td style={{ ...td, color: cost(sp.S_delay) }}>{rs(sp.S_delay, 2)}</td>
                      <td style={{ ...td, color: cost(sp.S_spread) }}>{rs(sp.S_spread, 2)}</td>
                      <td style={{ ...td, color: cost(W.value) }}>{rs(W.value, 2)}</td>
                      <td style={{ ...td, color: gain(G.G_per_lot_session), fontWeight: 600 }}>{rs(G.G_per_lot_session)}</td>
                      <td style={td}>{G.G_lo == null ? "—" : `${rs(G.G_lo)} to ${rs(G.G_hi)}`}</td>
                      <td style={td}>{G.sessions ?? "—"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div style={{ fontSize: 11, color: colors.text.muted, margin: `${spacing.xs}px 0 ${spacing.md}px` }}>
            Delay and spread cover all sessions and only fills whose order was stamped. A reading needs 30 fills over 10 sessions.
          </div>
          <div style={{ fontSize: 13, fontWeight: 700, color: colors.text.primary, marginBottom: spacing.xs }}>Where the gap comes from (₹, {VIEWS.find(([k]) => k === view)[1].toLowerCase()})</div>
          <div style={{ overflowX: "auto" }}>
            <table style={{ borderCollapse: "collapse", width: "100%" }}>
              <thead><tr><th style={{ ...th, textAlign: "left" }}>Strategy</th><th style={th}>Live net</th><th style={th}>Backtest net</th><th style={th}>Gap</th>
                {LINES.map(([k, l]) => <th key={k} style={th}>{l}</th>)}</tr></thead>
              <tbody>
                {sids.filter((sid) => ((sum.G || {})[sid] || {})[view]).map((sid) => {
                  const G = sum.G[sid][view];
                  return (
                    <tr key={sid}><td style={{ ...td, textAlign: "left", fontWeight: 600 }}>{nameOf(sid)}</td>
                      <td style={{ ...td, color: gain(G.live_net) }}>{rs(G.live_net)}</td><td style={{ ...td, color: gain(G.bt_net) }}>{rs(G.bt_net)}</td>
                      <td style={{ ...td, color: gain(G.G), fontWeight: 600 }}>{rs(G.G)}</td>
                      {LINES.map(([k]) => <td key={k} style={{ ...td, color: G[k] ? gain(G[k]) : colors.text.muted }}>{G[k] ? rs(G[k]) : "—"}</td>)}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {/* ── ENTRY_ON_TIME_20270101 ── */}
          {told.length > 0 && (
            <div style={{ fontSize: 11, color: colors.text.muted, marginTop: spacing.xs }}>
              Other strike. {told.map((sid) => `${nameOf(sid)}, ${otherStrike(sum.other_strike[sid][view])}.`).join(" ")}
              {" "}A tie at the cap: LIVE and the backtest read the price of one strike at different moments; for one of them it was within the premium cap, for the other over it.
            </div>
          )}
          {/* ── TRUST_EDITION_20261218 ── the same sessions through the backtest at the app's current default settings */}
          {sids.some((sid) => (((sum.edition || {})[sid] || {}).views || {})[view]) && (
            <>
              <div style={{ fontSize: 13, fontWeight: 700, color: colors.text.primary, margin: `${spacing.md}px 0 ${spacing.xs}px` }}>Backtest at today's Edition settings (₹ a session at one lot, {VIEWS.find(([k]) => k === view)[1].toLowerCase()})</div>
              <div style={{ overflowX: "auto" }}>
                <table style={{ borderCollapse: "collapse", width: "100%" }}>
                  <thead><tr><th style={{ ...th, textAlign: "left" }}>Strategy</th><th style={th}>Sessions</th><th style={th}>Backtest as it ran</th><th style={th}>Backtest at the Edition</th><th style={th}>Difference</th><th style={{ ...th, textAlign: "left" }}>Note</th></tr></thead>
                  <tbody>
                    {sids.filter((sid) => (((sum.edition || {})[sid] || {}).views || {})[view]).map((sid) => {
                      const E = sum.edition[sid];
                      const v = E.views[view];
                      const open = (E.open || {}).as_run || (E.open || {}).edition;
                      return (
                        <tr key={sid}><td style={{ ...td, textAlign: "left", fontWeight: 600 }}>{nameOf(sid)}</td>
                          <td style={td}>{v.sessions}</td>
                          <td style={{ ...td, color: gain(v.as_run_per_session) }}>{rs(v.as_run_per_session)}</td>
                          <td style={{ ...td, color: gain(v.edition_per_session) }}>{rs(v.edition_per_session)}</td>
                          <td style={{ ...td, color: E.same ? colors.text.muted : gain(v.diff_per_session), fontWeight: 600 }}>{E.same ? "—" : rs(v.diff_per_session)}</td>
                          <td style={{ ...td, textAlign: "left", color: colors.text.muted, whiteSpace: "normal" }}>{E.note}{open ? `${E.note ? "; " : ""}trades still open at the end are left out` : ""}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <div style={{ fontSize: 11, color: colors.text.muted, marginTop: spacing.xs }}>
                The Edition is the app's current default settings. A trade counts on the session it was entered. No slippage figure is used here.
              </div>
            </>
          )}
          <div style={{ fontSize: 13, fontWeight: 700, color: colors.text.primary, margin: `${spacing.md}px 0 ${spacing.xs}px` }}>Checks</div>
          <div style={{ fontSize: 12, color: colors.text.secondary }}>
            {sids.filter((sid) => (sum.checks || {})[sid]).map((sid) => {
              const c = sum.checks[sid];
              return <div key={sid}>{nameOf(sid)}: {c.sides} sides · {c.unlinked} without a broker fill · {c.booking_diff} booked at another price ({rs(c.booking_rs)}) · {c.odd_print} outside the minute's range · {c.no_ref} without price data</div>;
            })}
            {Object.keys(sum.uncovered || {}).length > 0 && (
              <div style={{ color: colors.loss }}>Traded LIVE and not measured here yet: {Object.entries(sum.uncovered).map(([sid, n]) => `${nameOf(sid)} ${count(n, "leg")}`).join(", ")}. Their fills are on the Slippage tab.</div>
            )}
            {(sum.kill_days || []).length > 0 && <div>Kill-button or hand-close sessions: {sum.kill_days.map(day).join(", ")}</div>}
            {(cur.notes || []).map((n, i) => <div key={i} style={{ color: colors.text.muted }}>{n}</div>)}
          </div>
        </>
      )}
      <div style={{ fontSize: 13, fontWeight: 700, color: colors.text.primary, margin: `${spacing.md}px 0 ${spacing.xs}px` }}>Mark a session</div>
      <div style={{ display: "flex", gap: spacing.sm, flexWrap: "wrap", alignItems: "center" }}>
        <input aria-label="Day" type="text" placeholder="YYYY-MM-DD" value={form.day} onChange={(e) => setForm({ ...form, day: e.target.value })} style={{ ...inp, width: 110 }} />
        <select aria-label="Strategy" value={form.strategy} onChange={(e) => setForm({ ...form, strategy: e.target.value })} style={inp}>
          {MEASURED.map((k) => <option key={k} value={k}>{nameOf(k)}</option>)}
        </select>
        <select aria-label="Clean" value={form.clean} onChange={(e) => setForm({ ...form, clean: e.target.value })} style={inp}>
          <option value="N">Not clean (a defect or a hand intervention)</option><option value="Y">Clean</option><option value="">Remove my mark</option>
        </select>
        <input aria-label="Note" type="text" placeholder="Why (optional)" value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} style={{ ...inp, flex: "1 1 200px" }} />
        <button type="button" onClick={saveDay} style={btnS}>Save</button>
      </div>
      {(notes.calendar || []).length > 0 && (
        <div style={{ fontSize: 12, color: colors.text.muted, marginTop: spacing.xs }}>
          Your marks: {notes.calendar.map((r) => `${day(r.day)} ${nameOf(r.strategy)} ${r.clean === "Y" ? "clean" : "not clean"}${r.note ? ` (${r.note})` : ""}`).join(" · ")}
        </div>
      )}
      {/* ── TRUST_WIDEN_20261217 ── another machine that traded LIVE: its rescue kit, unpacked on this computer */}
      <div style={{ fontSize: 13, fontWeight: 700, color: colors.text.primary, margin: `${spacing.md}px 0 ${spacing.xs}px` }}>Add a machine's copy</div>
      <div style={{ display: "flex", gap: spacing.sm, flexWrap: "wrap", alignItems: "center" }}>
        <input aria-label="Kit folder" type="text" placeholder="Folder of the unpacked rescue kit" value={kit.folder} onChange={(e) => setKit({ ...kit, folder: e.target.value })} style={{ ...inp, flex: "2 1 240px" }} />
        <input aria-label="From day" type="text" placeholder="From YYYY-MM-DD" value={kit.d_from} onChange={(e) => setKit({ ...kit, d_from: e.target.value })} style={inp} />
        <input aria-label="To day" type="text" placeholder="To YYYY-MM-DD" value={kit.d_to} onChange={(e) => setKit({ ...kit, d_to: e.target.value })} style={inp} />
        <input aria-label="Name" type="text" placeholder="Name, e.g. Mac January" value={kit.label} onChange={(e) => setKit({ ...kit, label: e.target.value })} style={inp} />
        <button type="button" onClick={importKit} style={btnS}>Import</button>
      </div>
    </div>
  );
}
