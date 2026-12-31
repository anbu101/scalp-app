/* frontend/src/pages/Fleet.jsx — ── FLEET_IN_APP_20261216 ── (TD-260)
 *
 * The Fleet Monitor's dashboard inside the app, for admin licences only (App.jsx: AdminOnlyFleet, the nav item and
 * the phone tab are shown to admins only; the backend answers 403 to anyone else).
 *
 * Sign-in is the website's own: username, password and the 6-digit authenticator code. The app's backend
 * (backend/app/monitor/fleet_view.py) sends them to the portal once and keeps only the session token, so the page
 * stays signed in as the website does (12 h idle, 7 days at most). Everything here comes from /api/fleet-view/* on
 * the app's own backend; the page never talks to the droplet itself. Texts from machines are shown as plain text.
 *
 * Shows: fleet MTM today with its line, booked after charges, open legs, machines online, alerts to acknowledge;
 * Needs attention; one card per machine (status, version, Kite, alerts, MTM, booked, its strategies); fleet by
 * strategy; the live feed.
 * ── FLEET_HERO_20261218 ── (TD-294) the top is pages/FleetHero.jsx now: the app Dashboard's hero for the fleet (big MTM,
 * Closed / Open / From high, NIFTY / BANKNIFTY, the fleet's line with the index, machines added to the chart on
 * request) and the four other figures in a strip under it. The five boxes are gone.
 * ── FLEET_DASH_LAYOUT_20261218 ── (TD-300) laid out as the website's Fleet page: the top, Needs attention and the
 * website's "Machines × strategies · MTM today" table (with a Booked after charges column) in the left column, the
 * live feed beside all of it from the top. On a phone the table is the machine cards, as on the website.
 * ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) and, in the app too, the website's Machine page (a card's Details),
 * Alerts (with Acknowledge), Trades (with the CSV) and Timeline: pages/FleetViews.jsx, picked by ?v= in the address
 * (#/fleet?v=alerts&device=…, the website's own filter names), so Back works. Support stays on the website (↗).
 * The shared formats, loader and frame are in pages/fleetKit.jsx.
 * ── FLEET_APP_DAY_20261216 ── (TD-263 part 2) the Day summary (a day, or a period with its seven analytics tabs) and
 * Health: pages/FleetDay.jsx (?v=day, ?v=health).
 * ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3) Support: the menu and a machine's Support page (Health · Logs ·
 * Settings · Actions · Audit): pages/FleetSupport.jsx (?v=support&key=…&tab=…&s=…). Every change there asks for a
 * fresh 6-digit code from the authenticator app; the app keeps none.
 * ── FLEET_STRAT_DETAIL_20261221 ── (TD-311) a strategy's box (a cell of the table, a chip on a phone's machine card) opens
 * its legs under that machine: pages/FleetStrategyDetail.jsx, drawn from the `detail` the portal sends with each
 * strategy. Which boxes are open is kept here (by machine + strategy), so the 5-second refresh leaves them open.
 */
import { Fragment, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useIsMobile } from "../hooks/useIsMobile";
import { colors, spacing, typography, alpha, pnlColor } from "../tokens";
import { inr, hm, hms, ago, api, useFleetData, box, small, mono, linkBtn, tag, h4, Spark, KiteTag, STATUS_COLOR,
  Frame, Waiting, oldSince, StopsHit } from "./fleetKit";   // ── UI_FLEET_20261225 ── the last two
import { MachineView, AlertsView, TradesView, TimelineView } from "./FleetViews";
import { ScreenerView } from "./FleetScreener";   // ── STOCK_SCREENER_20261231 ── (TD-434)
import { DayView, HealthView } from "./FleetDay";   // ── FLEET_APP_DAY_20261216 ── (TD-263 part 2)
import { SupportView } from "./FleetSupport";     // ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3)
import FleetHero from "./FleetHero";              // ── FLEET_HERO_20261218 ── (TD-294) the dashboard's top
import StrategyDetail from "./FleetStrategyDetail";   // ── FLEET_STRAT_DETAIL_20261221 ── (TD-311) a strategy box's legs

const POLL_MS = 5000;          // the machines report every 5 s in market hours; the backend keeps one answer 4 s

/* ── sign-in ── */
function SignIn({ note, onDone }) {
  const [f, setF] = useState({ username: "", password: "", code: "" });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const input = {
    width: "100%", padding: "10px 12px", borderRadius: 8, border: `1px solid ${colors.border.medium}`,
    background: colors.bg.input, color: colors.text.primary, fontSize: 15, boxSizing: "border-box",
  };
  const lab = { ...typography.bodySmall, color: colors.text.secondary, display: "block", marginTop: spacing.md, marginBottom: 4 };
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      const r = await api("login", { method: "POST", body: JSON.stringify(f) });
      if (r.body.ok) { setF({ username: "", password: "", code: "" }); onDone(); }
      else setErr(r.body.error || (r.status === 403 ? "This page is for admin licences only." : "Sign-in failed."));
    } catch {
      setErr("The app's backend did not answer. Try again.");
    }
    setF((x) => ({ ...x, code: "" }));
    setBusy(false);
  };
  return (
    <div style={{ maxWidth: 420, margin: "48px auto", padding: `0 ${spacing.lg}px` }} data-testid="fleet-signin">
      <form onSubmit={submit} style={box}>
        <div style={{ ...typography.headingLarge, color: colors.text.primary }}>🛰️ Sign in to the Fleet Monitor</div>
        <p style={{ ...typography.bodyMedium, color: colors.text.secondary, margin: `${spacing.sm}px 0 0` }}>
          Same username, password and 6-digit authenticator code as the Fleet Monitor website.
          You stay signed in as on the website (up to 7 days).
        </p>
        {note && <div style={{ marginTop: spacing.md, padding: "8px 10px", borderRadius: 8, fontSize: 13,
          background: colors.warningBg, color: colors.warning }}>{note}</div>}
        <label style={lab} htmlFor="fleet-user">Username</label>
        <input id="fleet-user" style={input} autoComplete="username" value={f.username} required autoFocus
          onChange={(e) => setF({ ...f, username: e.target.value })} />
        <label style={lab} htmlFor="fleet-pw">Password</label>
        <input id="fleet-pw" style={input} type="password" autoComplete="current-password" value={f.password} required
          onChange={(e) => setF({ ...f, password: e.target.value })} />
        <label style={lab} htmlFor="fleet-code">Authenticator code</label>
        <input id="fleet-code" style={{ ...input, ...mono, letterSpacing: 3 }} inputMode="numeric" autoComplete="one-time-code"
          pattern="[0-9 ]{6,7}" maxLength={7} value={f.code} required
          onChange={(e) => setF({ ...f, code: e.target.value.replace(/[^0-9 ]/g, "") })} />
        {err && <div style={{ marginTop: spacing.md, padding: "8px 10px", borderRadius: 8, fontSize: 13,
          background: colors.dangerBg, color: colors.danger }} data-testid="fleet-signin-error">{err}</div>}
        <button type="submit" disabled={busy} style={{ marginTop: spacing.lg, width: "100%", padding: "11px 16px",
          borderRadius: 10, border: "none", fontSize: 15, fontWeight: 600, cursor: busy ? "wait" : "pointer",
          background: colors.primary, color: colors.onPrimary, opacity: busy ? 0.7 : 1 }}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </div>
  );
}

/* ── the dashboard ── */
const boxBtn = { background: "transparent", border: 0, font: "inherit", color: "inherit", cursor: "pointer", textAlign: "inherit" };
/* ── FLEET_STRAT_ONE_20261221 ── (DEF-232) the open strategy box, kept in memory while the app is open (the page stores nothing in
   the browser, TC-FLEETAPP-0010): Trades → and Back, or another Fleet tab and back, finds the same box open. */
let openBox = "";

// ── UI_FLEET_20261225 ── (TD-358, finding 11) a strategy's sum over the fleet is grey when only machines that went quiet trade it.
const sumColor = (d, s) => ((d.machines || []).some((m) => !oldSince(m) && (m.strategies || []).some((x) => x.name === s.name)) ? pnlColor(s.mtm) : colors.text.muted);

function MachineCard({ m, now, go, open, toggle }) {
  const sc = STATUS_COLOR[m.status] || colors.text.muted;
  const old = oldSince(m), pc = old ? () => colors.text.muted : pnlColor;   // ── UI_FLEET_20261225 ── (TD-358, finding 11) grey: old figures
  const shown = (m.strategies || []).filter((s) => s.detail && open[`${m.key}|${s.id}`]);   // ── FLEET_STRAT_DETAIL_20261221 ──
  const sub = [
    `v${m.version || "?"}`,
    m.updated_at ? `updated ${ago(m.updated_at, now)}` : "no report yet",
    m.kite?.state === "ok" ? "Kite ✓" : null,
    m.has_numbers ? `booked ${inr(m.booked)}` : null,
    m.open_legs ? `${m.open_legs} open leg${m.open_legs === 1 ? "" : "s"}` : null,
  ].filter(Boolean).map((x, i) => <Fragment key={x}>{i ? " · " : ""}<span style={{ whiteSpace: "nowrap" }}>{x}</span></Fragment>);   // ── UI_FLEET_20261225 ── an amount never breaks at its sign
  return (
    <div style={{ ...box, padding: spacing.md, borderColor: m.problem ? alpha(sc, 45) : colors.border.light }}
      data-testid="fleet-machine">
      <div style={{ display: "flex", alignItems: "flex-start", gap: spacing.sm }}>
        <span style={{ width: 9, height: 9, borderRadius: "50%", background: sc, marginTop: 6, flexShrink: 0,
          boxShadow: m.status === "ok" ? `0 0 6px ${alpha(sc, 60)}` : "none" }} title={m.status_text} />
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ ...typography.headingSmall, color: colors.text.primary, lineHeight: 1.6 }}>
            {m.label}
            {m.status !== "ok" && <span style={tag(m.status === "bad" ? colors.danger : colors.warning)}>{m.status_text}</span>}
            {m.update_to && <span style={tag(colors.warning)} title={`runs v${m.version}; Min App Ver is v${m.update_to}`}>Update available · v{m.update_to}</span>}
            {m.unacked > 0 && <span style={tag(colors.danger)}>{m.unacked} alert{m.unacked === 1 ? "" : "s"}</span>}
            <KiteTag kite={m.kite} />
            {m.error && <span style={tag(colors.warning)}>numbers not built</span>}
          </div>
          <div style={{ ...small, marginTop: 2 }}>{sub}{m.open_legs ? <StopsHit v={m.risk_to_stops} old={old} lead=" · if " /> : null}</div>{/* ── UI_FLEET_20261225 ── (finding 25) */}
        </div>
        <div style={{ textAlign: "right", flexShrink: 0 }}>
          <div style={{ ...mono, fontSize: 18, fontWeight: 700, color: m.has_numbers ? pc(m.mtm) : colors.text.muted }}>
            {m.has_numbers ? inr(m.mtm) : "—"}
          </div>
          <button type="button" style={{ ...linkBtn, marginTop: 4, padding: "2px 8px", fontSize: 11 }}
            onClick={() => go("machine", { key: m.key })}>Details →</button>
        </div>
      </div>
      <div style={{ display: "flex", alignItems: "flex-end", gap: spacing.md, marginTop: spacing.sm }}>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6, flex: 1, minWidth: 0 }}>
          {(m.strategies || []).length === 0 && <span style={small}>No live trades today</span>}
          {(m.strategies || []).map((s) => {
            const on = !!(s.detail && open[`${m.key}|${s.id}`]);
            const chip = { fontSize: 12, padding: "3px 8px", borderRadius: 6, background: colors.bg.tertiary,
              border: `1px solid ${on ? colors.text.primary : colors.border.dark}`, color: colors.text.secondary, whiteSpace: "nowrap" };
            const inner = (<>
              {s.name} <b style={{ ...mono, color: pc(s.mtm) }}>{inr(s.mtm)}</b>
              {s.in_trade && !old && <span style={{ color: colors.success, marginLeft: 4 }} title="in a trade now">●</span>}
              <span style={{ color: colors.text.muted, marginLeft: 4 }}>{s.closed_trades} tr{s.open_legs ? ` · ${s.open_legs} open` : ""}</span>
            </>);
            return s.detail   /* ── FLEET_STRAT_DETAIL_20261221 ── the chip opens its legs under the card */
              ? <button type="button" key={s.name} data-testid="fleet-x-box" aria-expanded={on} style={{ ...boxBtn, ...chip }}
                  onClick={() => toggle(`${m.key}|${s.id}`)}>{inner}</button>
              : <span key={s.name} style={chip}>{inner}</span>;
          })}
        </div>
        <Spark points={m.series} width={96} height={28} fill={false} old={old} />
      </div>
      {shown.map((s) => <StrategyDetail key={s.id} d={s.detail} old={old} go={go} stacked onClose={() => toggle(`${m.key}|${s.id}`)} />)}
    </div>
  );
}

/* ── FLEET_DASH_LAYOUT_20261218 ── (TD-300) the website's "Machines × strategies · MTM today" table (pages.fleet_page):
 * a row per machine, a cell per strategy tinted by how much it made or lost (pages._heat's steps), the machine's MTM,
 * its Booked after charges (closed trades minus charges: the day's actual P&L so far); the fleet's sums in the last
 * row. ── FLEET_FEED_SCROLL_20261218 ── the Today line column is gone (Anbu: the table looked cramped). Texts from machines are plain text. */
export function heat(v) {
  const x = Number(v) || 0, a = Math.abs(x);
  if (Math.round(x) === 0) return colors.bg.tertiary;
  const lvl = a < 1000 ? 0 : a < 3000 ? 1 : a < 7000 ? 2 : 3;
  return x > 0 ? alpha(colors.success, [10, 18, 28, 42][lvl]) : alpha(colors.danger, [12, 22, 34, 50][lvl]);
}
function MachinesTable({ d, go, open, toggle }) {
  const t = d.totals || {};
  const cols = (d.strategies || []).map((s) => s.name);
  const th = { ...small, fontWeight: 500, textAlign: "right", padding: "4px 7px", whiteSpace: "nowrap", verticalAlign: "bottom" };
  const td = { padding: "7px 7px", borderRadius: 9, textAlign: "right", whiteSpace: "nowrap", verticalAlign: "middle", fontSize: 14,
    fontVariantNumeric: "tabular-nums", color: colors.text.primary };
  const sub = { display: "block", fontSize: 11, fontWeight: 400, color: colors.text.secondary, whiteSpace: "nowrap" };
  const tot = { ...td, fontWeight: 700, fontSize: 15 };
  const money = (v, has = true, old = 0) => (has ? <span style={{ color: old ? colors.text.muted : pnlColor(v) }}>{inr(v)}</span> : "—");
  const anyOld = d.machines.some((m) => oldSince(m));   // ── UI_FLEET_20261225 ── (TD-358, finding 11) a quiet machine's boxes and totals are grey
  const fleetTd = { ...td, borderTop: `1px solid ${colors.border.light}`, borderRadius: 0, color: colors.text.secondary };
  return (
    <div style={{ ...box, padding: spacing.md }} data-testid="fleet-matrix">
      <div style={h4}><span>Machines × strategies · MTM today</span>
        <button type="button" style={{ ...linkBtn, padding: "2px 8px", fontSize: 11 }} onClick={() => go("day")}>Day summary →</button></div>
      <div style={{ overflowX: "auto" }}>
        <table style={{ borderCollapse: "separate", borderSpacing: 3, width: "100%" }}>
          <thead><tr>
            <th style={{ ...th, textAlign: "left" }}>Machine</th>
            {cols.map((c) => <th key={c} style={th}>{c}</th>)}
            <th style={th}>MTM today</th>
            <th style={{ ...th, whiteSpace: "normal", lineHeight: 1.25, minWidth: 84 }} title="Closed trades after charges: the actual P&L of the day so far">Booked after charges</th>
          </tr></thead>
          <tbody>
            {d.machines.map((m) => {
              const sc = STATUS_COLOR[m.status] || colors.text.muted;
              const by = Object.fromEntries((m.strategies || []).map((s) => [s.name, s]));
              const old = oldSince(m);   // ── UI_FLEET_20261225 ──
              const line = [`v${m.version || "?"}`, m.updated_at ? `updated ${ago(m.updated_at, d.now)}` : "no report yet",
                m.kite?.state === "ok" ? "Kite ✓" : null].filter(Boolean).join(" · ");
              const shown = cols.map((c) => by[c]).filter((s) => s && s.detail && open[`${m.key}|${s.id}`]);   // ── FLEET_STRAT_DETAIL_20261221 ──
              return (
                <Fragment key={m.key}>
                <tr data-testid="fleet-machine">
                  <td style={{ ...td, textAlign: "left" }}>
                    <span style={{ display: "inline-block", width: 9, height: 9, borderRadius: "50%", background: sc, marginRight: 8,
                      boxShadow: m.status === "ok" ? `0 0 6px ${alpha(sc, 60)}` : "none" }} title={m.status_text} />
                    <button type="button" onClick={() => go("machine", { key: m.key })} title="Open this machine's positions"
                      style={{ background: "transparent", border: 0, padding: 0, cursor: "pointer", font: "inherit", fontSize: 15, fontWeight: 650,
                        color: colors.text.primary }}>{m.label}</button>
                    {m.status !== "ok" && <span style={tag(m.status === "bad" ? colors.danger : colors.warning)}>{m.status_text}</span>}
                    {m.update_to && <span style={tag(colors.warning)} title={`runs v${m.version}; Min App Ver is v${m.update_to}`}>Update available · v{m.update_to}</span>}
                    {m.unacked > 0 && <span style={tag(colors.danger)}>{m.unacked} alert{m.unacked === 1 ? "" : "s"}</span>}
                    <KiteTag kite={m.kite} />
                    {m.error && <span style={tag(colors.warning)}>numbers not built</span>}
                    <span style={{ ...sub, color: colors.text.muted, whiteSpace: "normal" }}>{line}</span>
                  </td>
                  {cols.map((c) => {
                    const s = by[c];
                    if (!s) return <td key={c} style={{ ...td, color: colors.border.light }}>·</td>;
                    const on = !!(s.detail && open[`${m.key}|${s.id}`]);
                    const inner = (<>
                      {inr(s.mtm)}{s.in_trade && !old && <span style={{ color: colors.success, marginLeft: 4 }} title="in a trade now">●</span>}
                      <span style={old ? { ...sub, color: "inherit" } : sub}>{s.closed_trades} tr{s.open_legs ? ` · ${s.open_legs} legs open` : ""}</span>
                    </>);
                    return (   /* ── FLEET_STRAT_DETAIL_20261221 ── the box opens its legs under the row; the open box is outlined */
                      <td key={c} style={{ ...td, background: old ? colors.bg.tertiary : heat(s.mtm), position: "relative", padding: 0,
                        color: old ? colors.text.muted : td.color,   /* ── UI_FLEET_20261225 ── */
                        outline: on ? `2px solid ${colors.text.primary}` : "none", outlineOffset: -1 }}>
                        {s.detail
                          ? <button type="button" data-testid="fleet-x-box" aria-expanded={on} title={`${on ? "Close" : "Show"} ${c}'s legs`}
                              style={{ ...boxBtn, display: "block", width: "100%", padding: td.padding, fontSize: td.fontSize,
                                fontVariantNumeric: "tabular-nums", borderRadius: 9 }}
                              onClick={() => toggle(`${m.key}|${s.id}`)}>{inner}</button>
                          : <div style={{ padding: td.padding }}>{inner}</div>}
                        {on && <i style={{ position: "absolute", left: "50%", bottom: -9, marginLeft: -7, width: 0, height: 0,
                          border: "7px solid transparent", borderTopColor: colors.text.primary, borderBottom: 0 }} />}
                      </td>
                    );
                  })}
                  <td style={tot}>{money(m.mtm, m.has_numbers, old)}</td>
                  <td style={tot} data-col="booked">{money(m.booked, m.has_numbers, old)}</td>   {/* ── FLEET_FEED_SCROLL_20261218 ── no Today column */}
                </tr>
                {shown.length > 0 && (
                  <tr data-testid="fleet-x-row"><td colSpan={cols.length + 3} style={{ padding: "4px 0 2px" }}>
                    {shown.map((s) => <StrategyDetail key={s.id} d={s.detail} old={old} go={go} onClose={() => toggle(`${m.key}|${s.id}`)} />)}
                  </td></tr>
                )}
                </Fragment>
              );
            })}
            <tr data-testid="fleet-matrix-total">
              <td style={{ ...fleetTd, textAlign: "left" }}>Fleet</td>
              {(d.strategies || []).map((s) => (
                <td key={s.name} style={fleetTd}><b style={{ color: sumColor(d, s) }}>{inr(s.mtm)}</b><span style={sub}>{s.machines} mach.</span></td>
              ))}
              <td style={{ ...fleetTd, fontWeight: 700, fontSize: 15 }}>{money(t.mtm)}</td>
              <td style={{ ...fleetTd, fontWeight: 700, fontSize: 15 }} data-col="booked">{money(t.booked)}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div style={{ ...small, display: "flex", flexWrap: "wrap", gap: spacing.md, marginTop: spacing.sm, alignItems: "center" }}>
        <span><i style={{ display: "inline-block", width: 14, height: 9, borderRadius: 2, background: heat(5000), marginRight: 5 }} />profit</span>
        <span><i style={{ display: "inline-block", width: 14, height: 9, borderRadius: 2, background: heat(-5000), marginRight: 5 }} />loss</span>
        <span><b style={{ color: colors.success }}>●</b> in a trade now</span>
        <span>· = not traded today</span>
        {anyOld && <span><i style={{ display: "inline-block", width: 14, height: 9, borderRadius: 2, background: colors.bg.tertiary,   /* ── UI_FLEET_20261225 ── */
          border: `1px solid ${colors.border.medium}`, marginRight: 5 }} />as it was when the machine stopped reporting</span>}
        <span>Click a strategy box for its legs · a machine for its page</span>
      </div>
    </div>
  );
}

/* ── UI_FLEET_20261225 ── (TD-358, findings 24 and 26) what needs you, one line and one button each: "Got it" for an alert (through the
   app's own backend, as on the Alerts tab), "Open" for a machine. A pressed line goes at once; the next poll brings the rest up to date. */
function Attention({ d, go, isMobile }) {
  const [got, setGot] = useState({});   // alert id → true (sent) or the reason it was not
  const att = (d.attention || []).filter((a) => !a.alert_id || got[a.alert_id] !== true);
  const more = d.attention_more || 0;
  if (!att.length && !more) {
    return (d.machines || []).length > 0 && <div style={{ ...small, fontSize: 13 }} data-testid="fleet-quiet">Nothing needs you</div>;
  }
  const send = async (id) => {
    setGot((g) => ({ ...g, [id]: "" }));
    let why = "The app's backend did not answer.";
    try {
      const r = await api("ack", { method: "POST", body: JSON.stringify({ id, note: "" }) });
      why = r.body.ok ? true : r.body.error || "It did not work. Try again.";
    } catch { /* why says it */ }
    setGot((g) => ({ ...g, [id]: why }));
  };
  const btnStyle = { ...linkBtn, fontSize: 13, minHeight: isMobile ? 44 : 30, minWidth: 64 };
  return (
    <div style={{ ...box, borderColor: alpha(colors.danger, 40) }} data-testid="fleet-attention">
      <div style={h4}><span>Needs attention · {att.length + more}</span></div>
      {att.map((a, i) => {
        const st = a.alert_id ? got[a.alert_id] : undefined;
        const time = <span style={{ ...small, ...mono, minWidth: 36 }}>{a.ts ? hm(a.ts) : ""}</span>;
        return (
          <div key={`${a.kind}-${a.alert_id ?? a.key}-${i}`} data-testid="fleet-attention-row" style={{ display: "flex",
            alignItems: isMobile ? "flex-start" : "center", gap: spacing.sm, padding: "7px 0",
            borderTop: i ? `1px solid ${colors.border.dark}` : "none", fontSize: 13 }}>
            {isMobile ? time : <span style={{ width: 22, textAlign: "center" }}>{a.icon}</span>}
            <span style={{ flex: 1, color: colors.text.secondary, minWidth: 0, overflowWrap: "anywhere" }}>
              <b style={{ color: colors.text.primary }}>{a.machine}{a.codename ? ` · ${a.codename}` : ""}</b> — {a.text}
              {st && st !== true && <span style={{ display: "block", color: colors.danger, marginTop: 2 }}>{st}</span>}
            </span>
            {!isMobile && time}
            {a.alert_id
              ? <button type="button" style={btnStyle} disabled={st === ""} onClick={() => send(a.alert_id)}>{st === "" ? "Sending…" : "Got it"}</button>
              : <button type="button" style={btnStyle} onClick={() => go("machine", { key: a.key })}>Open</button>}
          </div>
        );
      })}
      {more > 0 && (
        <div style={{ marginTop: spacing.sm }}>
          <button type="button" style={{ ...linkBtn, border: "none", padding: 0, color: colors.primary }}
            onClick={() => go("alerts", { unacked: "1", days: "7" })}>
            +{more} more waiting → Alerts</button>
        </div>
      )}
    </div>
  );
}

function DashboardView({ ctx }) {   // ── FLEET_APP_VIEWS_20261216 ── was Dashboard({ d, view, … }); now loads its own data
  const isMobile = useIsMobile();
  const { view, error } = useFleetData("data", POLL_MS, ctx.onSignedOut);
  const d = view?.data;
  const go = ctx.go;
  const t = d?.totals || {};
  const setBadge = ctx.setBadge;
  // ── FLEET_STRAT_DETAIL_20261221 ── the open strategy box: { "<machine key>|<strategy id>": true }
  // ── FLEET_STRAT_ONE_20261221 ── (TD-312) one at a time: opening a box closes the one that was open; `openBox` remembers it
  const [open, setOpen] = useState(() => (openBox ? { [openBox]: true } : {}));
  const toggle = useCallback((k) => setOpen((o) => { openBox = o[k] ? "" : k; return openBox ? { [openBox]: true } : {}; }), []);
  useEffect(() => { if (d) setBadge(t.unacked ?? 0); }, [d, t.unacked, setBadge]);
  const frame = (body) => (
    <Frame ctx={ctx} tab="" username={d?.user?.username || view?.username} fetchedAt={view?.fetched_at}
      every="every 5 s" webPath="/" portal={view?.portal} isMobile={isMobile} testId="fleet-dashboard">{body}</Frame>);
  if (!d) return frame(<Waiting error={error} />);
  const notRep = (t.not_reporting || []);
  const onlineSub = [
    notRep.length ? `${notRep.slice(0, 3).join(", ")} not reporting` : "all reporting",
    t.out_of_date ? `${t.out_of_date} out of date` : null,
  ].filter(Boolean).join(" · ");
  const attention = <Attention d={d} go={go} isMobile={isMobile} />;   // ── UI_FLEET_20261225 ── (finding 24) first on the phone
  return frame(
    <>
      {error && <div style={{ marginBottom: spacing.md, padding: "8px 12px", borderRadius: 8, fontSize: 13,
        background: colors.warningBg, color: colors.warning }} data-testid="fleet-stale">
        {error} Showing the numbers from {hms(view.fetched_at)} IST.</div>}

      {/* ── FLEET_DASH_LAYOUT_20261218 ── (TD-300) the website's layout: the top, Needs attention and the table in the left
          column; the live feed beside all of it, from the top */}
      <div style={{ display: "grid", gap: spacing.md, alignItems: "stretch",
        gridTemplateColumns: isMobile ? "1fr" : "minmax(0, 3fr) minmax(260px, 1fr)" }} data-testid="fleet-columns">
        <div style={{ display: "flex", flexDirection: "column", gap: spacing.md, minWidth: 0 }}>
          {isMobile && attention}
          <FleetHero d={d} isMobile={isMobile} go={go} onlineSub={onlineSub} />   {/* ── FLEET_HERO_20261218 ── (TD-294) */}
          {!isMobile && attention}

          {(d.machines || []).length === 0
            ? <div style={{ ...box, ...small }}>No machine is in the fleet yet.</div>
            : !isMobile ? <MachinesTable d={d} go={go} open={open} toggle={toggle} />
            : <div style={{ display: "grid", gap: spacing.md, gridTemplateColumns: "1fr" }}>
                {d.machines.map((m) => <MachineCard key={m.key} m={m} now={d.now} go={go} open={open} toggle={toggle} />)}
              </div>}
          {isMobile && (d.strategies || []).length > 0 && (
            <div style={{ ...box, padding: spacing.md }} data-testid="fleet-strategies">
              <div style={h4}><span>Fleet by strategy</span>
                <button type="button" style={{ ...linkBtn, padding: "2px 8px", fontSize: 11 }}
                  onClick={() => go("day")}>Day summary →</button></div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: spacing.sm }}>
                {d.strategies.map((s) => (
                  <span key={s.name} style={{ fontSize: 13, padding: "4px 10px", borderRadius: 8, background: colors.bg.tertiary,
                    color: colors.text.secondary }}>
                    {s.name} <b style={{ ...mono, color: sumColor(d, s) }}>{inr(s.mtm)}</b>
                    <span style={{ color: colors.text.muted }}> · {s.machines} mach.</span>
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
        {/* ── FLEET_FEED_SCROLL_20261218 ── the feed is as tall as the left column and scrolls on its own (its bar shows on
            hover only: index.css .fleet-feed-scroll); a phone, one column, caps it instead */}
        <div style={{ ...box, padding: spacing.md, display: "flex", flexDirection: "column", minHeight: 320 }} data-testid="fleet-feed">
          <div style={h4}>
            <span>Live feed</span>
            <button type="button" style={{ ...linkBtn, padding: "2px 8px", fontSize: 11 }}
              onClick={() => go("timeline")}>Timeline →</button>
          </div>
          {(d.feed || []).length === 0 && <div style={small}>Nothing yet today.</div>}
          <div className="fleet-feed-scroll" data-testid="fleet-feed-list" style={isMobile ? { maxHeight: 480, overflowY: "auto" }
            : { flex: "1 1 0", minHeight: 0, contain: "size", overflowY: "auto", marginRight: -spacing.sm, paddingRight: spacing.sm }}>
          {(d.feed || []).map((e, i) => (
            <div key={`${e.ts}-${i}`} style={{ display: "flex", gap: spacing.sm, padding: "5px 0", fontSize: 12,
              borderTop: i ? `1px solid ${colors.border.dark}` : "none", color: colors.text.secondary }}>
              <span style={{ ...mono, color: colors.text.muted }}>{hm(e.ts)}</span>
              <span>{e.icon}</span>
              <span style={{ minWidth: 0 }}><b style={{ color: colors.text.primary }}>{e.machine}</b> {e.text}</span>
            </div>
          ))}
          </div>
        </div>
      </div>
    </>
  );
}

export default function Fleet() {
  const [sp, setSp] = useSearchParams();
  const [signIn, setSignIn] = useState(null); // null · {note} when the sign-in form shows
  const [signingOut, setSigningOut] = useState(false);
  const [badge, setBadge] = useState(0);
  const [epoch, setEpoch] = useState(0);      // a new sign-in starts the view afresh

  const onSignedOut = useCallback((note) => { setSignIn({ note: note || "" }); }, []);
  // ── FLEET_APP_VIEWS_20261216 ── a view and its filters live in the address: #/fleet?v=alerts&device=…
  const go = useCallback((v, params = {}, stay = false) => {   // ── UI_FLEET_20261225 ── stay: a filter changed, keep the place on the page
    const q = new URLSearchParams();
    if (v) q.set("v", v);
    Object.entries(params).forEach(([k, val]) => {
      (Array.isArray(val) ? val : [val]).forEach((x) => { if (x !== undefined && x !== null && String(x) !== "") q.append(k, String(x)); });
    });
    setSp(q);
    if (!stay) window.scrollTo?.(0, 0);
  }, [setSp]);

  const signOut = async () => {
    setSigningOut(true);
    try { await api("logout", { method: "POST" }); } catch { /* the backend forgets the token either way */ }
    setSigningOut(false);
    setSignIn({ note: "" });
  };

  if (signIn) return <SignIn note={signIn.note} onDone={() => { setSignIn(null); setEpoch((e) => e + 1); }} />;
  const ctx = { go, badge, setBadge, onSignedOut, onSignOut: signOut, signingOut };
  const v = sp.get("v") || "";
  const View = { machine: MachineView, alerts: AlertsView, trades: TradesView, timeline: TimelineView, day: DayView,
    health: HealthView, support: SupportView, screener: ScreenerView }[v] || DashboardView;   // ── FLEET_APP_SUPPORT_20261216 ── support
  return <View key={epoch} ctx={ctx} sp={sp} />;
}
