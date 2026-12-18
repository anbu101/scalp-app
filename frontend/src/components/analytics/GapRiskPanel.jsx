/* frontend/src/components/analytics/GapRiskPanel.jsx — ── GAP_RISK_20261218 ── (TD-289)
   Analytics → Gap risk: what the account loses or gains if NIFTY opens far away tomorrow, from the legs that
   are open now and will be carried, across every strategy. The same figures go out at 15:20 as a Telegram
   message (admin licence) and to the Fleet Monitor. Admin only: the tab is shown to an admin licence and the
   panel hides itself on 403 / 404. */
import React, { useCallback, useEffect, useState } from "react";
import { getApiBase } from "../../api/base";
import { colors, spacing } from "../../tokens";

async function api(path, method = "GET", body) {
  const r = await fetch(`${getApiBase()}${path}`, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(j.detail || `HTTP ${r.status}`); e.status = r.status; throw e; }
  return j;
}
const num = (v, d = 0) => Number(v).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d });
const rs = (v) => (v == null ? "—" : `${v < 0 ? "−" : v > 0 ? "+" : ""}₹${num(Math.abs(v))}`);
const tone = (v) => (v == null ? colors.text.muted : v < 0 ? colors.loss : colors.success);
const when = (t) => (t ? new Date(t * 1000).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }) : "—");

export default function GapRiskPanel({ card }) {
  const [data, setData] = useState(null);
  const [book, setBook] = useState("LIVE");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState(null);

  const load = useCallback(async (b) => {
    try {
      const j = await api(`/api/gap-risk/now?book=${b}`);
      setData(j);
      setForm((f) => f || { limit: String(j.settings.limit || 0), moves: (j.settings.moves || []).join(", "), telegram: !!j.settings.telegram, enabled: !!j.settings.enabled });
    } catch (e) { if (e.status === 403 || e.status === 404) setData(false); else setMsg(e.message); }
  }, []);
  useEffect(() => { load(book); }, [load, book]);
  if (data === false) return null;

  const save = async () => {
    setBusy(true); setMsg("");
    try {
      const j = await api("/api/gap-risk/settings", "POST", { limit: Number(form.limit) || 0, moves: form.moves, telegram: form.telegram, enabled: form.enabled });
      setForm({ limit: String(j.settings.limit || 0), moves: (j.settings.moves || []).join(", "), telegram: !!j.settings.telegram, enabled: !!j.settings.enabled });
      setMsg("Saved."); await load(book);
    } catch (e) { setMsg(e.message); } finally { setBusy(false); }
  };
  const sendNow = async () => {
    setBusy(true); setMsg("");
    try { const j = await api("/api/gap-risk/send", "POST"); setMsg(j.sent ? "Sent." : `Not sent: ${j.why || "nothing to send"}.`); await load(book); }
    catch (e) { setMsg(e.message); } finally { setBusy(false); }
  };

  const box = card || { background: colors.bg.secondary, border: `1px solid ${colors.border.light}`, borderRadius: 8, padding: spacing.lg };
  const th = { padding: "6px 10px", borderBottom: `1px solid ${colors.border.dark}`, fontWeight: 600, textAlign: "right", whiteSpace: "nowrap", color: colors.text.muted, fontSize: 12 };
  const td = { padding: "6px 10px", textAlign: "right", whiteSpace: "nowrap", fontSize: 12, color: colors.text.primary };
  const inp = { padding: "6px 8px", borderRadius: 6, border: `1px solid ${colors.border.light}`, background: colors.bg.input, color: colors.text.primary, fontSize: 12 };
  const btnS = { padding: "6px 12px", borderRadius: 6, border: `1px solid ${colors.border.light}`, background: colors.bg.tertiary, color: colors.text.primary, fontSize: 12, fontWeight: 600, cursor: "pointer" };
  const head = { fontSize: 13, fontWeight: 700, color: colors.text.primary, margin: `${spacing.md}px 0 ${spacing.xs}px` };
  const r = (data && data.result) || {};
  const strats = r.strategies || [];
  const sc = r.scenarios || [];

  return (
    <div style={box}>
      <div style={{ display: "flex", alignItems: "center", gap: spacing.md, flexWrap: "wrap", marginBottom: spacing.sm }}>
        <div style={{ fontSize: 14, fontWeight: 700, color: colors.text.primary }}>Overnight gap risk</div>
        <div style={{ fontSize: 12, color: colors.text.secondary, flex: "1 1 320px" }}>
          What the open positions lose or gain if NIFTY opens far away tomorrow. Stops do not help on a gap; the bought wings and the size do.
        </div>
        <select aria-label="Book" value={book} onChange={(e) => setBook(e.target.value)} style={inp}>
          <option value="LIVE">LIVE positions</option>
          <option value="PAPER">Paper positions</option>
        </select>
        <button type="button" onClick={() => load(book)} disabled={busy} style={btnS}>Refresh</button>
      </div>
      {msg && <div style={{ fontSize: 12, color: colors.text.secondary, marginBottom: spacing.sm }}>{msg}</div>}
      {!data ? <div style={{ fontSize: 12, color: colors.text.muted }}>Loading…</div> : (
        <>
          {!r.ok ? (
            <div style={{ fontSize: 12, color: colors.loss }}>{r.error || "The positions could not be valued."}</div>
          ) : !(r.legs || []).length ? (
            <div style={{ fontSize: 12, color: colors.text.muted }}>No {book === "LIVE" ? "LIVE" : "paper"} position is open that would be carried tonight.</div>
          ) : (
            <>
              <div style={{ fontSize: 12, color: colors.text.muted, marginBottom: spacing.sm }}>
                {when(r.ts)} · NIFTY {num(r.spot)} · {strats.map((s) => `${s.name} ${s.lots == null ? "" : `${s.lots} lot${s.lots === 1 ? "" : "s"}`}`).join(" · ")}
              </div>
              <div style={{ overflowX: "auto" }}>
                <table style={{ borderCollapse: "collapse", width: "100%" }}>
                  <thead><tr>
                    <th style={{ ...th, textAlign: "left" }}>If NIFTY opens</th>
                    {strats.map((s) => <th key={s.id} style={th}>{s.name}</th>)}
                    <th style={th}>All together</th>
                  </tr></thead>
                  <tbody>
                    {sc.map((x) => (
                      <tr key={x.move}>
                        <td style={{ ...td, textAlign: "left", fontWeight: 600 }}>{num(Math.abs(x.move))} points {x.move > 0 ? "up" : "down"}</td>
                        {strats.map((s) => <td key={s.id} style={{ ...td, color: tone((x.by_strategy || {})[s.id]) }}>{rs((x.by_strategy || {})[s.id])}</td>)}
                        <td style={{ ...td, color: tone(x.total), fontWeight: 700 }}>{rs(x.total)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div style={{ fontSize: 12, color: r.over ? colors.loss : colors.text.secondary, marginTop: spacing.xs, fontWeight: r.over ? 700 : 400 }}>
                {r.worst && r.worst.total < 0
                  ? `Worst case ${rs(r.worst.total)} (${num(Math.abs(r.worst.move))} ${r.worst.move > 0 ? "up" : "down"})${r.limit > 0 ? (r.over ? `: over your limit of ₹${num(r.limit)}` : `: inside your limit of ₹${num(r.limit)}`) : ""}.`
                  : "No loss in any of these cases."}
              </div>
              <div style={head}>Positions counted</div>
              <div style={{ overflowX: "auto" }}>
                <table style={{ borderCollapse: "collapse", width: "100%" }}>
                  <thead><tr>
                    <th style={{ ...th, textAlign: "left" }}>Strategy</th><th style={{ ...th, textAlign: "left" }}>Contract</th><th style={{ ...th, textAlign: "left" }}>Side</th>
                    <th style={th}>Units</th><th style={th}>Last price</th>
                  </tr></thead>
                  <tbody>
                    {(r.legs || []).map((l, i) => (
                      <tr key={`${l.symbol}-${i}`}>
                        <td style={{ ...td, textAlign: "left" }}>{(strats.find((s) => s.id === l.strategy_id) || {}).name || l.strategy_id}</td>
                        <td style={{ ...td, textAlign: "left" }}>{l.symbol}</td>
                        <td style={{ ...td, textAlign: "left", color: l.short ? colors.loss : colors.success }}>{l.short ? "Sold" : "Bought"}</td>
                        <td style={td}>{num(l.qty)}</td>
                        <td style={td}>₹{num(l.px, 2)}{l.approx ? " (entry price)" : ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          {[...(r.notes || []), ...((r.skipped || []).map((x) => `${x.symbol}: ${x.why}, not counted`))].map((n) => (
            <div key={n} style={{ fontSize: 11, color: colors.text.muted, marginTop: 2 }}>{n}</div>
          ))}
          <div style={{ fontSize: 11, color: colors.text.muted, marginTop: spacing.xs }}>
            Each option is valued at its intrinsic value after the gap, against its last price now. A real open can be worse: prices are wide and time value is left out.
          </div>

          <div style={head}>Evening message ({data.job_time} on a trading day)</div>
          {form && (
            <div style={{ display: "flex", alignItems: "center", gap: spacing.md, flexWrap: "wrap" }}>
              <label style={{ fontSize: 12, color: colors.text.secondary }}>Alert when the worst case is over ₹{" "}
                <input aria-label="Limit in rupees" type="number" min="0" step="10000" value={form.limit} onChange={(e) => setForm({ ...form, limit: e.target.value })} style={{ ...inp, width: 120 }} />
              </label>
              <label style={{ fontSize: 12, color: colors.text.secondary }}>Gap sizes in NIFTY points{" "}
                <input aria-label="Gap sizes" type="text" value={form.moves} onChange={(e) => setForm({ ...form, moves: e.target.value })} style={{ ...inp, width: 120 }} />
              </label>
              <label style={{ fontSize: 12, color: colors.text.secondary }}>
                <input type="checkbox" checked={form.enabled} onChange={(e) => setForm({ ...form, enabled: e.target.checked })} /> Send it every evening
              </label>
              <label style={{ fontSize: 12, color: colors.text.secondary }}>
                <input type="checkbox" checked={form.telegram} onChange={(e) => setForm({ ...form, telegram: e.target.checked })} /> Telegram on this machine
              </label>
              <button type="button" onClick={save} disabled={busy} style={btnS}>Save</button>
              <button type="button" onClick={sendNow} disabled={busy} style={btnS}>Send now</button>
            </div>
          )}
          <div style={{ fontSize: 11, color: colors.text.muted, marginTop: spacing.xs }}>
            A limit of 0 sends the figures without an alert. The message covers LIVE positions only and also goes to the Fleet Monitor.
            {data.last && data.last.ts ? ` Last sent ${when(data.last.ts)}.` : ""}
          </div>
        </>
      )}
    </div>
  );
}
