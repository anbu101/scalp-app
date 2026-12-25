/* frontend/src/pages/FleetViews.jsx — ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1)
 *
 * The website's Machine, Alerts, Trades and Timeline pages inside the app's Fleet page (pages/Fleet.jsx picks one
 * by ?v= in the address). Each reads /api/fleet-view/view/<name> on the app's own backend, which asks the portal with
 * the kept sign-in (backend/app/monitor/fleet_view.py → GET /api/v1/app/<name>, monitor_server/app_fleet.py), with the
 * website's own filters, limits and numbers. Acknowledge goes the same way (POST /api/fleet-view/ack) and is the
 * website's: recorded under the Fleet Monitor account. ── FLEET_APP_SUPPORT_20261216 ── a machine's Support opens the
 * app's own Support page (pages/FleetSupport.jsx); it was the website's (↗).
 * Texts from machines are shown as plain text.
 */
import { useEffect, useState } from "react";
import { useIsMobile } from "../hooks/useIsMobile";
import { colors, spacing, typography, pnlColor } from "../tokens";
import { useAsk } from "../components/kit/ui";   // ── UI_FLEET_20261225 ──
import { stratName } from "../strategies/displayNames";   // ── UI_FLEET_20261225 ── code names only
import { fmtDay } from "../components/kit/format";   // ── UI_FLEET_20261225 ── a day in words
import { inr, num, hms, dt, entryWhen, ago, istParts, api, useFleetData, openExternal, box, small, mono, linkBtn, tag, h4,
  field, fieldLabel, warnBox, Spark, Kpi, KiteTag, KindChip, Table, Money, STATUS_COLOR, Frame, Waiting,
  oldSince, quietNote, OldLine, StopsHit } from "./fleetKit";   // ── UI_FLEET_20261225 ── the last line

const MACHINE_MS = 5000;     // the machine reports every 5 s in market hours
const ALERTS_MS = 10000;
const TIMELINE_MS = 5000;    // today only; another day does not change

/* the website's filter names, so the same query opens the same page there (Open in browser).
   ── FLEET_APP_DAY_20261216 ── query, useBadge, Filters and Stale are exported for pages/FleetDay.jsx */
export function query(sp, keys) {
  const q = new URLSearchParams();
  keys.forEach((k) => sp.getAll(k).forEach((v) => { if (v !== "") q.append(k, v); }));
  return q.toString();
}

export function useBadge(ctx, view) {
  const b = view?.data?.badge;
  const setBadge = ctx.setBadge;
  useEffect(() => { if (b !== undefined && b !== null) setBadge(b); }, [b, setBadge]);
}

/* ── UI_FLEET_20261225 ── (TD-358, finding 26) filters apply as they are changed. useKept: the last answer's lists stay on
   screen while the next one is on its way. useFilterForm: a half-typed date is kept but not asked for; a From after the To
   takes the To along, and the other way round, so the days can be picked in any order. */
export function useKept(v) {
  const [last, setLast] = useState(v);
  useEffect(() => { if (v) setLast(v); }, [v]);
  return v || last;
}
const isDay = (v) => /^20\d\d-\d\d-\d\d$/.test(v || "");
export function useFilterForm(shown, q, apply) {
  const [form, setForm] = useState(null);
  useEffect(() => { setForm(null); }, [q]);
  const f = form || shown;
  const change = (patch) => {
    const n = { ...f, ...patch };
    if (isDay(patch.from) && isDay(n.to) && n.to < n.from) n.to = n.from;
    if (isDay(patch.to) && isDay(n.from) && n.from > n.to) n.from = n.to;
    if (isDay(n.from) && isDay(n.to)) { setForm(null); apply(n); } else setForm(n);
  };
  return [f, change];
}

export function Filters({ children }) {
  return (
    <form onSubmit={(e) => e.preventDefault()}
      style={{ ...box, padding: spacing.md, display: "flex", flexWrap: "wrap", gap: spacing.md, alignItems: "flex-end",
        marginBottom: spacing.md }}>
      {children}
    </form>
  );
}

function MachineSelect({ machines, value, onChange }) {
  return (
    <label style={fieldLabel}>Machine
      <select style={field} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">All machines</option>
        {(machines || []).map((m) => <option key={m.key} value={m.key}>{m.label}</option>)}
      </select>
    </label>
  );
}

export function Stale({ error, fetchedAt }) {
  if (!error) return null;
  return <div style={{ ...warnBox, marginBottom: spacing.md }} data-testid="fleet-stale">
    {error}{fetchedAt ? ` Showing what was read at ${hms(fetchedAt)} IST.` : ""}</div>;
}

/* ── UI_FLEET_20261225 ── (TD-358, finding 25) words where codes stood, the portal's own: "Sold 25,450 CE 24 Nov" (the exchange's code
   is its tooltip) and the code name. An older portal sends neither: side and code as before, and the name from the app's own list. */
const contractCell = (r) => <span title={r.symbol || undefined}>{r.contract || `${r.side} ${r.symbol}`}</span>;
const stratWord = (r) => r.name || stratName(r.strategy, false) || "—";

/* ── one machine: pages.machine_page ── */
export function MachineView({ ctx, sp }) {
  const isMobile = useIsMobile();
  const key = sp.get("key") || "";
  const { view, error, notFound } = useFleetData(`view/machine?${new URLSearchParams({ key })}`, MACHINE_MS, ctx.onSignedOut);
  useBadge(ctx, view);
  const d = view?.data;
  const frame = (body) => (
    <Frame ctx={ctx} tab="machine" username={view?.username} fetchedAt={view?.fetched_at} every="every 5 s"
      webPath={`/machine/${encodeURIComponent(key)}`} portal={view?.portal} isMobile={isMobile} testId="fleet-machine-page">
      {body}</Frame>);
  if (!d) return frame(<Waiting error={error} notFound={notFound} onBack={() => ctx.go("")} />);
  const m = d.machine, t = d.totals, sc = STATUS_COLOR[m.status] || colors.text.muted;
  const meta = [
    `seen ${ago(m.last_seen, d.now)}`, `v${m.version || "?"}`, m.tier || null,
    `${m.relay ? "sent to" : "not sent to"} ${m.channel}`, m.updated_at ? `numbers from ${hms(m.updated_at)} IST` : null,
  ].filter(Boolean).join(" · ");
  const has = d.has_numbers;
  const old = oldSince({ ...m, has_numbers: has }), pc = old ? () => colors.text.muted : pnlColor;   // ── UI_FLEET_20261225 ── (TD-358, finding 11)
  return frame(
    <>
      <Stale error={error} fetchedAt={view.fetched_at} />
      <div style={{ marginBottom: spacing.md }}>
        <button type="button" style={{ ...linkBtn, border: "none", padding: 0, color: colors.primary }} onClick={() => ctx.go("")}>← Fleet</button>
        <div style={{ ...typography.headingLarge, color: colors.text.primary, marginTop: 6, lineHeight: 1.5 }} data-testid="fleet-machine-title">
          <span style={{ display: "inline-block", width: 10, height: 10, borderRadius: "50%", background: sc, marginRight: 8,
            verticalAlign: "middle" }} title={m.status_text} />
          {m.label}
          <span style={tag(m.status === "ok" ? colors.success : m.status === "bad" ? colors.danger : colors.warning)}>{m.status_text}</span>
          <KiteTag kite={m.kite} />
          {m.update_to && <span style={tag(colors.warning)} title={`runs v${m.version}; Min App Ver is v${m.update_to}`}>Update available · v{m.update_to}</span>}
          {m.unacked > 0 && (
            <button type="button" style={{ ...tag(colors.danger), cursor: "pointer", fontFamily: "inherit", verticalAlign: "middle" }}
              onClick={() => ctx.go("alerts", { device: m.key, unacked: "1", days: "7" })}>{m.unacked} alert{m.unacked === 1 ? "" : "s"} waiting</button>
          )}
        </div>
        <div style={{ ...small, marginTop: 2 }}>
          {meta}{" · "}
          <button type="button" style={{ ...linkBtn, border: "none", padding: 0, color: colors.primary, fontSize: 12 }}
            onClick={() => ctx.go("support", { key: m.key })}>Support →</button>{/* ── FLEET_APP_SUPPORT_20261216 ── was the website's ↗ */}
        </div>
        {old > 0 && <OldLine text={quietNote(old)} />}   {/* ── UI_FLEET_20261225 ── */}
      </div>

      <div style={{ display: "grid", gap: spacing.md, gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(6, minmax(0, 1fr))" }}>
        <Kpi wide label="MTM today" value={has ? inr(t.mtm) : "—"} valueColor={has ? pc(t.mtm) : undefined}
          sub="realised + open, before charges">
          {!isMobile && <Spark points={d.series} width={170} height={46} old={old} />}
        </Kpi>
        <Kpi label="Booked after charges" value={has ? inr(t.booked) : "—"} valueColor={has ? pc(t.booked) : undefined} sub="realised − charges" />
        <Kpi label="Realised" value={has ? inr(t.realised) : "—"} valueColor={has ? pc(t.realised) : undefined} sub="closed today" />
        <Kpi label="Open P&L" value={has ? inr(t.unrealised) : "—"} valueColor={has ? pc(t.unrealised) : undefined} sub={`${t.open_legs} open legs`} />
        <Kpi label="Charges" value={t.charges ? inr(-t.charges) : "—"} valueColor={t.charges ? pc(-t.charges) : undefined}
          sub={<>{t.closed_trades} closed trades<StopsHit v={t.risk_to_stops} old={old} lead=" · if " /></>} />{/* ── UI_FLEET_20261225 ── (finding 25) was "risk to stops +₹…" */}
      </div>
      {(d.notes || []).map((n) => <div key={n} style={{ ...warnBox, marginTop: spacing.md }}>{n}</div>)}

      <div style={{ display: "grid", gap: spacing.md, marginTop: spacing.md, alignItems: "start",
        gridTemplateColumns: isMobile ? "1fr" : "minmax(0, 2fr) minmax(280px, 1fr)" }}>
        <div style={{ display: "grid", gap: spacing.md }}>
          <div style={{ ...box, padding: spacing.md }} data-testid="fleet-machine-strategies">
            <div style={h4}><span>Strategies today</span></div>
            <Table isMobile={isMobile} rows={d.strategies} rowKey={(r) => r.name} empty="No live trades today."
              cols={[
                { label: "Strategy", render: (r) => <b style={{ color: colors.text.primary }}>{r.name}</b> },
                { label: "State", render: (r) => <span style={{ ...tag(r.state === "OPEN" && !old ? colors.success : colors.text.muted), marginLeft: 0 }}>{r.state}</span> },
                { label: "Open legs", right: true, render: (r) => r.open_legs },
                { label: "Closed", right: true, render: (r) => r.closed_trades },
                { label: "Realised", right: true, render: (r) => <Money v={r.realised} old={old} /> },
                { label: "Open P&L", right: true, render: (r) => (r.open_legs ? <Money v={r.unrealised} old={old} /> : "—") },
                { label: "MTM", right: true, render: (r) => <Money v={r.mtm} old={old} /> },
              ]} />
          </div>
          <div style={{ ...box, padding: spacing.md }} data-testid="fleet-machine-positions">
            <div style={h4}><span>Open positions</span></div>
            <Table isMobile={isMobile} rows={d.positions} rowKey={(r, i) => `${r.symbol}-${i}`} empty="No open positions."
              cols={[
                { label: "Contract", render: contractCell },
                { label: "Qty", right: true, render: (r) => String(r.qty ?? "") },
                { label: "Entry", right: true, render: (r) => num(r.entry) },
                ...(d.prices ? [
                  { label: "Price now", right: true, render: (r) => <>{num(r.ltp)}{r.stale && <span style={small}> old</span>}</> },
                  { label: "P&L", right: true, render: (r) => (r.pnl === null || r.pnl === undefined ? "—" : <Money v={r.pnl} old={old} />) }] : []),
                { label: "Strategy", render: stratWord },
                { label: "Since", render: (r) => <span style={{ color: colors.text.muted }}>{entryWhen(r.entry_ts, d.day)}</span> },
              ]} />
            {d.prices_note && <p style={{ ...small, margin: `${spacing.sm}px 0 0` }}>{d.prices_note}</p>}
          </div>
        </div>
        <div style={{ ...box, padding: spacing.md }} data-testid="fleet-feed">
          <div style={h4}><span>Today on this machine</span>
            <button type="button" style={{ ...linkBtn, padding: "2px 8px", fontSize: 11 }}
              onClick={() => ctx.go("timeline", { device: m.key })}>Timeline →</button></div>
          {(d.feed || []).length === 0 && <div style={small}>Nothing yet today.</div>}
          {(d.feed || []).map((e, i) => (
            <div key={`${e.ts}-${i}`} style={{ display: "flex", gap: spacing.sm, padding: "5px 0", fontSize: 12,
              borderTop: i ? `1px solid ${colors.border.dark}` : "none", color: colors.text.secondary }}>
              <span style={{ ...mono, color: colors.text.muted }}>{hms(e.ts).slice(0, 5)}</span>
              <span>{e.icon}</span>
              <span style={{ minWidth: 0 }}>{e.text}</span>
            </div>
          ))}
        </div>
      </div>
    </>
  );
}

/* ── alerts: pages.alerts_page, with "Got it" (── UI_FLEET_20261225 ── the same words everywhere; was "Ack") ── */
function AckForm({ a, onDone, isMobile }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const send = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      const r = await api("ack", { method: "POST", body: JSON.stringify({ id: a.id, note }) });
      if (r.body.ok) { setNote(""); onDone(); }
      else setErr(r.body.error || "It did not work. Try again.");
    } catch {
      setErr("The app's backend did not answer.");
    }
    setBusy(false);
  };
  return (
    <form onSubmit={send} style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }} data-testid="fleet-ack">
      <input style={{ ...field, flex: "1 1 90px", width: 90, maxWidth: 220, minHeight: isMobile ? 44 : 30, padding: "5px 8px", fontSize: 12 }} placeholder="note (optional)" maxLength={300}
        value={note} onChange={(e) => setNote(e.target.value)} aria-label="Note" />
      <button type="submit" disabled={busy} style={{ ...linkBtn, fontSize: 13, minHeight: isMobile ? 44 : 30,
        cursor: busy ? "wait" : "pointer" }}>{busy ? "Sending…" : "Got it"}</button>
      {err && <span style={{ fontSize: 12, color: colors.danger, width: "100%" }}>{err}</span>}
    </form>
  );
}

/* ── UI_FLEET_20261225 ── (TD-358, finding 26) "Got it, all": asks once, then marks the waiting alerts of this list one after
   another through the same door as the single button (so it works with an older portal too), and stops at the first that fails. */
function AckAll({ rows, onDone, isMobile }) {
  const { ask, dialog } = useAsk();
  const [run, setRun] = useState(null);   // { done, of, error }
  const wait = rows.filter((r) => r.can_ack);
  const busy = !!run && !run.error;
  const all = async () => {
    const yes = await ask({ title: `Mark all ${wait.length} waiting alerts as seen?`, text: "These are the alerts in this list as you see it now.",
      buttons: [[`Yes, all ${wait.length}`, "all"]] });
    if (!yes) return;
    let done = 0, error = "";
    for (const r of wait) {
      setRun({ done, of: wait.length });
      try {
        const x = await api("ack", { method: "POST", body: JSON.stringify({ id: r.id, note: "" }) });
        if (!x.body.ok) error = x.body.error || "It did not work. Try again.";
      } catch {
        error = "The app's backend did not answer.";
      }
      if (error) break;
      done += 1;
    }
    setRun(error ? { done, of: wait.length, error } : null);
    onDone();
  };
  if (wait.length < 2 && !run) return dialog;
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: spacing.sm, alignItems: "center", marginBottom: spacing.md }}>
      {(wait.length > 1 || busy) && <button type="button" disabled={busy} onClick={all}
        style={{ ...linkBtn, fontSize: 13, minHeight: isMobile ? 44 : 32, cursor: busy ? "wait" : "pointer" }}>
        {busy ? `Marking ${run.done + 1} of ${run.of}…` : "Got it, all"}</button>}
      {run?.error && <span style={{ fontSize: 13, color: colors.danger }}>{run.done} of {run.of} marked. {run.error}</span>}
      {dialog}
    </div>
  );
}

export function AlertsView({ ctx, sp }) {
  const isMobile = useIsMobile();
  const stack = useIsMobile(1000);   // six columns with long messages: one card per alert below 1000 px
  const q = query(sp, ["device", "unacked", "days", "strategy"]);
  const { view, error, reload } = useFleetData(`view/alerts?${q}`, ALERTS_MS, ctx.onSignedOut);
  useBadge(ctx, view);
  const d = view?.data;
  const f = d?.filters || { device: sp.get("device") || "", unacked: sp.get("unacked") === "1", days: Number(sp.get("days") || 1),
    strategy: sp.get("strategy") || "" };
  const set = (patch) => {
    const n = { device: f.device, unacked: f.unacked ? "1" : "", days: String(f.days), strategy: f.strategy, ...patch };
    ctx.go("alerts", n, true);
  };
  const machines = useKept(d?.machines), names = useKept(d?.strategies);   // ── UI_FLEET_20261225 ── the lists stay while it reads
  return (
    <Frame ctx={ctx} tab="alerts" username={view?.username} fetchedAt={view?.fetched_at} every="every 10 s"
      webPath={`/alerts${q ? `?${q}` : ""}`} portal={view?.portal} isMobile={isMobile} testId="fleet-alerts">
      <Filters>
        <MachineSelect machines={machines} value={f.device} onChange={(v) => set({ device: v })} />
        <label style={fieldLabel}>Period
          <select style={field} value={String(f.days)} onChange={(e) => set({ days: e.target.value })}>
            {[1, 7, 30, 90].map((n) => <option key={n} value={n}>{n} day{n > 1 ? "s" : ""}</option>)}
          </select>
        </label>
        <label style={fieldLabel}>Strategy
          <select style={field} value={f.strategy} onChange={(e) => set({ strategy: e.target.value })}>
            <option value="">All strategies</option>
            {(names || []).map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
        <label style={{ ...fieldLabel, flexDirection: "row", alignItems: "center", gap: 6, paddingBottom: 8 }}>
          <input type="checkbox" checked={!!f.unacked} onChange={(e) => set({ unacked: e.target.checked ? "1" : "" })} />
          waiting only
        </label>
      </Filters>
      {!d ? <Waiting error={error} /> : (
        <>
          <Stale error={error} fetchedAt={view.fetched_at} />
          <AckAll rows={d.alerts} onDone={reload} isMobile={isMobile} />
          <div style={{ ...box, padding: spacing.md }}>
            <Table isMobile={stack} rows={d.alerts} rowKey={(r) => r.id} empty="No alerts in this period." testId="fleet-alert-rows"
              cols={[
                { label: "Time (IST)", render: (r) => <span style={{ color: colors.text.muted }}>{dt(r.ts)}</span> },
                { label: "Machine", render: (r) => (
                  <button type="button" style={{ ...linkBtn, border: "none", padding: 0, color: colors.text.primary, fontSize: 13 }}
                    onClick={() => ctx.go("machine", { key: r.key })}><b>{r.machine}</b></button>) },
                { label: "Kind", render: (r) => <KindChip kind={r.kind} /> },
                { label: "Strategy", render: (r) => r.codename || "" },
                { label: "Message", wrap: true, render: (r) => (
                  <div style={{ minWidth: stack ? 0 : 220 }}>
                    <div style={{ color: colors.text.primary }}>{r.text}</div>
                    {r.cause && <div style={{ ...small, marginTop: 3 }}>💡 Likely cause: {r.cause}</div>}
                    {r.fix && <div style={{ ...small }}>🔧 Fix: {r.fix}</div>}
                    {r.debug_url && (r.is_error ?? r.kind !== "SYSTEM_ALERT")   /* ── UI_FLEET_20261225 ── errors only; an older portal does not say */
                      && <button type="button" style={{ ...linkBtn, marginTop: 4, padding: "2px 8px", fontSize: 11 }}
                      onClick={() => openExternal(r.debug_url)}>🛠 Debug with Claude ↗</button>}
                  </div>) },
                { label: "Seen by", wrap: true, render: (r) => (r.ack
                  ? <span><b style={{ color: colors.success }}>✓ {r.ack.user}</b> <span style={small}>{dt(r.ack.ts)}</span>
                      {r.ack.note && <div style={small}>{r.ack.note}</div>}</span>
                  : r.can_ack ? <AckForm a={r} onDone={reload} isMobile={isMobile} /> : <span style={small}>—</span>) },
              ]} />
          </div>
        </>
      )}
    </Frame>
  );
}

/* ── trades: pages.trades_page, with the website's CSV ── */
function saveCsv(text, filename) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8;" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function TradesView({ ctx, sp }) {
  const isMobile = useIsMobile();
  const q = query(sp, ["device", "strategy", "from", "to"]);
  const { view, error } = useFleetData(`view/trades?${q}`, 0, ctx.onSignedOut);
  useBadge(ctx, view);
  const d = view?.data;
  const [csvMsg, setCsvMsg] = useState(null);
  const [csvBusy, setCsvBusy] = useState(false);
  useEffect(() => { setCsvMsg(null); }, [q]);
  const machines = useKept(d?.machines), names = useKept(d?.strategies);
  const shown = d?.filters
    ? { device: [...d.filters.device], strategy: d.filters.strategy, from: d.filters.from, to: d.filters.to }
    : { device: sp.getAll("device"), strategy: sp.get("strategy") || "", from: sp.get("from") || "", to: sp.get("to") || "" };
  // ── UI_FLEET_20261225 ── (TD-358, finding 26) every change applies at once (was: with Show)
  const [f, change] = useFilterForm(shown, q, (n) => ctx.go("trades", { device: n.device, strategy: n.strategy, from: n.from, to: n.to }, true));
  const tick = (key, on) => change({ device: on ? [...f.device, key] : f.device.filter((k) => k !== key) });
  // the strategies with trades on the portal, by code name; an older portal sends no list: those of the trades shown and the picked one
  const picks = names || [...new Set([...(d?.legs || []).map((r) => r.strategy), f.strategy].filter(Boolean))].map((id) => ({ id, name: stratName(id, false) }));
  const download = async () => {
    setCsvBusy(true);
    setCsvMsg(null);
    try {
      const r = await api(`view/trades?${q}${q ? "&" : ""}csv=1`);
      const b = r.body;
      if (b.signed_in === false) { ctx.onSignedOut(b.ended ? b.error : ""); return; }
      if (b.ok && typeof b.data?.csv === "string") {
        saveCsv(b.data.csv, b.data.filename || "fleet-trades.csv");
        setCsvMsg({ ok: true, text: `Saved ${b.data.filename} (${b.data.rows} leg${b.data.rows === 1 ? "" : "s"})` });
      } else setCsvMsg({ ok: false, text: b.error || "The CSV could not be made." });
    } catch {
      setCsvMsg({ ok: false, text: "The app's backend did not answer." });
    }
    setCsvBusy(false);
  };
  const tot = d?.totals;
  return (
    <Frame ctx={ctx} tab="trades" username={view?.username} fetchedAt={view?.fetched_at} every="read when a filter changes"
      webPath={`/trades${q ? `?${q}` : ""}`} portal={view?.portal} isMobile={isMobile} testId="fleet-trades">
      <Filters>
        <div style={{ ...fieldLabel, flexBasis: "100%" }}>Machines <span style={small}>(none ticked = all)</span>
          <div style={{ display: "flex", flexWrap: "wrap", gap: "4px 14px" }}>
            {(machines || []).map((m) => (
              <label key={m.key} style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 13, color: colors.text.primary }}>
                <input type="checkbox" checked={f.device.includes(m.key)} onChange={(e) => tick(m.key, e.target.checked)} />{m.label}
              </label>
            ))}
          </div>
        </div>
        <label style={fieldLabel}>Strategy
          <select style={field} value={f.strategy} onChange={(e) => change({ strategy: e.target.value })}>
            <option value="">All strategies</option>
            {picks.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
        </label>
        <label style={fieldLabel}>From
          <input style={field} type="date" value={f.from} onChange={(e) => change({ from: e.target.value })} />
        </label>
        <label style={fieldLabel}>To
          <input style={field} type="date" value={f.to} onChange={(e) => change({ to: e.target.value })} />
        </label>
        <button type="button" style={{ ...linkBtn, padding: "8px 12px" }} disabled={csvBusy || !d} onClick={download}
          data-testid="fleet-trades-csv">{csvBusy ? "Making the CSV…" : "⬇ Download CSV"}</button>
        {csvMsg && <span style={{ fontSize: 12, color: csvMsg.ok ? colors.success : colors.danger }}>{csvMsg.text}</span>}
      </Filters>
      {!d ? <Waiting error={error} /> : (
        <>
          <Stale error={error} fetchedAt={view.fetched_at} />
          <div style={{ display: "grid", gap: spacing.md, gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(3, minmax(0, 220px))",
            marginBottom: spacing.md }}>
            <Kpi label="Legs" value={String(tot.legs)} />
            <Kpi label="Open" value={String(tot.open)} />
            <Kpi label="Net of closed legs" value={inr(tot.net)} valueColor={pnlColor(tot.net)} />
          </div>
          <div style={{ ...box, padding: spacing.md }}>
            <Table isMobile={isMobile} rows={d.legs} rowKey={(r, i) => `${r.key}-${r.entry_ts}-${r.symbol}-${i}`}
              empty="No live trades for these filters." testId="fleet-trade-rows"
              cols={[
                { label: "Day", render: (r) => <span style={{ color: colors.text.muted }}>{fmtDay(r.day, { now: d.now })}</span> },   // ── UI_FLEET_20261225 ── was 2026-11-17
                { label: "In", render: (r) => entryWhen(r.entry_ts, r.day) },
                { label: "Out", render: (r) => (r.exit_ts ? hms(r.exit_ts) : "open") },
                { label: "Machine", render: (r) => <b style={{ color: colors.text.primary }}>{r.machine}</b> },
                { label: "Strategy", render: stratWord },   // ── UI_FLEET_20261225 ── (finding 25) the code name, and the contract in words
                { label: "Contract", render: contractCell },
                { label: "Qty", right: true, render: (r) => String(r.qty ?? "") },
                { label: "Entry", right: true, render: (r) => num(r.entry) },
                { label: "Exit", right: true, render: (r) => (r.exit !== null && r.exit !== undefined ? num(r.exit) : "—") },
                { label: "Net", right: true, render: (r) => (r.open ? <span style={small}>open</span> : <Money v={r.net} />) },
                { label: "Reason", wrap: true, render: (r) => <span style={{ color: colors.text.muted }}>{r.reason}</span> },
              ]} />
          </div>
          <p style={{ ...small, marginTop: spacing.sm }}>Read from each machine's trade tables (the same numbers as its
            Dashboard); net is after charges where the machine has them. In the order entered, oldest first.</p>
        </>
      )}
    </Frame>
  );
}

/* ── timeline: pages.timeline_page ── */
export function TimelineView({ ctx, sp }) {
  const isMobile = useIsMobile();
  const q = query(sp, ["day", "device"]);
  const [live, setLive] = useState(() => !sp.get("day") || sp.get("day") === istParts(Date.now() / 1000).day);   // today polls
  const { view, error } = useFleetData(`view/timeline?${q}`, live ? TIMELINE_MS : 0, ctx.onSignedOut);
  useBadge(ctx, view);
  const d = view?.data;
  useEffect(() => { if (d) setLive(!!d.live); }, [d]);
  const f = d?.filters || { day: sp.get("day") || "", device: sp.get("device") || "" };
  const set = (patch) => ctx.go("timeline", { day: f.day, device: f.device, ...patch }, true);
  const machines = useKept(d?.machines);   // ── UI_FLEET_20261225 ──
  return (
    <Frame ctx={ctx} tab="timeline" username={view?.username} fetchedAt={view?.fetched_at} every={d && !d.live ? "a past day" : "every 5 s"}
      webPath={`/timeline${q ? `?${q}` : ""}`} portal={view?.portal} isMobile={isMobile} testId="fleet-timeline">
      <Filters>
        <MachineSelect machines={machines} value={f.device} onChange={(v) => set({ device: v })} />
        <label style={fieldLabel}>Day
          <input style={field} type="date" value={f.day} max={d?.today} onChange={(e) => isDay(e.target.value) && set({ day: e.target.value })} />
        </label>
        {d && !d.live && <button type="button" style={{ ...linkBtn, padding: "8px 12px" }} onClick={() => set({ day: "" })}>Today</button>}
      </Filters>
      {!d ? <Waiting error={error} /> : (
        <>
          <Stale error={error} fetchedAt={view.fetched_at} />
          <div style={{ ...box, padding: spacing.md }}>
            <Table isMobile={isMobile} rows={d.events} rowKey={(r, i) => `${r.ts}-${r.key}-${i}`} empty="No events on this day."
              testId="fleet-timeline-rows"
              cols={[
                { label: "On machine", render: (r) => hms(r.ts) },
                { label: "Received", render: (r) => <span style={{ color: colors.text.muted }}>{hms(r.received_at)}</span> },
                { label: "Machine", render: (r) => (
                  <button type="button" style={{ ...linkBtn, border: "none", padding: 0, color: colors.text.primary, fontSize: 13 }}
                    onClick={() => ctx.go("machine", { key: r.key })}><b>{r.machine}</b></button>) },
                { label: "Event", render: (r) => <span>{r.icon} <KindChip kind={r.kind} /></span> },
                { label: "Detail", wrap: true, render: (r) => r.text },
              ]} />
          </div>
        </>
      )}
    </Frame>
  );
}
