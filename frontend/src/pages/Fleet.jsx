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
 * ── FLEET_APP_VIEWS_20261216 ── (TD-263 part 1) and, in the app too, the website's Machine page (a card's Details),
 * Alerts (with Acknowledge), Trades (with the CSV) and Timeline: pages/FleetViews.jsx, picked by ?v= in the address
 * (#/fleet?v=alerts&device=…, the website's own filter names), so Back works. Support stays on the website (↗).
 * The shared formats, loader and frame are in pages/fleetKit.jsx.
 * ── FLEET_APP_DAY_20261216 ── (TD-263 part 2) the Day summary (a day, or a period with its seven analytics tabs) and
 * Health: pages/FleetDay.jsx (?v=day, ?v=health).
 * ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3) Support: the menu and a machine's Support page (Health · Logs ·
 * Settings · Actions · Audit): pages/FleetSupport.jsx (?v=support&key=…&tab=…&s=…). Every change there asks for a
 * fresh 6-digit code from the authenticator app; the app keeps none.
 */
import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useIsMobile } from "../hooks/useIsMobile";
import { colors, spacing, typography, alpha, pnlColor } from "../tokens";
import { inr, hm, hms, ago, api, useFleetData, box, small, mono, linkBtn, tag, h4, Spark, Kpi, KiteTag, STATUS_COLOR,
  Frame, Waiting } from "./fleetKit";
import { MachineView, AlertsView, TradesView, TimelineView } from "./FleetViews";
import { DayView, HealthView } from "./FleetDay";   // ── FLEET_APP_DAY_20261216 ── (TD-263 part 2)
import { SupportView } from "./FleetSupport";     // ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3)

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
          background: colors.primary, color: "#fff", opacity: busy ? 0.7 : 1 }}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </div>
  );
}

/* ── the dashboard ── */
function MachineCard({ m, now, go }) {
  const sc = STATUS_COLOR[m.status] || colors.text.muted;
  const sub = [
    `v${m.version || "?"}`,
    m.updated_at ? `updated ${ago(m.updated_at, now)}` : "no report yet",
    m.kite?.state === "ok" ? "Kite ✓" : null,
    m.has_numbers ? `booked ${inr(m.booked)}` : null,
    m.open_legs ? `${m.open_legs} open leg${m.open_legs === 1 ? "" : "s"}` : null,
    m.risk_to_stops !== null && m.risk_to_stops !== undefined && m.open_legs ? `risk to stops ${inr(m.risk_to_stops)}` : null,
  ].filter(Boolean).join(" · ");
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
          <div style={{ ...small, marginTop: 2 }}>{sub}</div>
        </div>
        <div style={{ textAlign: "right", flexShrink: 0 }}>
          <div style={{ ...mono, fontSize: 18, fontWeight: 700, color: m.has_numbers ? pnlColor(m.mtm) : colors.text.muted }}>
            {m.has_numbers ? inr(m.mtm) : "—"}
          </div>
          <button type="button" style={{ ...linkBtn, marginTop: 4, padding: "2px 8px", fontSize: 11 }}
            onClick={() => go("machine", { key: m.key })}>Details →</button>
        </div>
      </div>
      <div style={{ display: "flex", alignItems: "flex-end", gap: spacing.md, marginTop: spacing.sm }}>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6, flex: 1, minWidth: 0 }}>
          {(m.strategies || []).length === 0 && <span style={small}>No live trades today</span>}
          {(m.strategies || []).map((s) => (
            <span key={s.name} style={{ fontSize: 12, padding: "3px 8px", borderRadius: 6, background: colors.bg.tertiary,
              border: `1px solid ${colors.border.dark}`, color: colors.text.secondary, whiteSpace: "nowrap" }}>
              {s.name} <b style={{ ...mono, color: pnlColor(s.mtm) }}>{inr(s.mtm)}</b>
              {s.in_trade && <span style={{ color: colors.success, marginLeft: 4 }} title="in a trade now">●</span>}
              <span style={{ color: colors.text.muted, marginLeft: 4 }}>{s.closed_trades} tr{s.open_legs ? ` · ${s.open_legs} open` : ""}</span>
            </span>
          ))}
        </div>
        <Spark points={m.series} width={96} height={28} fill={false} />
      </div>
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
  const att = d.attention || [];
  return frame(
    <>
      {error && <div style={{ marginBottom: spacing.md, padding: "8px 12px", borderRadius: 8, fontSize: 13,
        background: colors.warningBg, color: colors.warning }} data-testid="fleet-stale">
        {error} Showing the numbers from {hms(view.fetched_at)} IST.</div>}

      <div style={{ display: "grid", gap: spacing.md, gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(6, minmax(0, 1fr))" }}>
        <Kpi wide label="Fleet MTM today · LIVE" value={inr(t.mtm)} valueColor={pnlColor(t.mtm)} sub="realised + open, before charges">
          {!isMobile && <Spark points={d.fleet_series} width={170} height={46} />}
        </Kpi>
        <Kpi label="Booked after charges" value={inr(t.booked)} valueColor={pnlColor(t.booked)} sub="closed trades" />
        <Kpi label="Open legs" value={String(t.open_legs ?? 0)}
          sub={t.risk_to_stops !== null && t.risk_to_stops !== undefined ? `risk to stops ${inr(t.risk_to_stops)}` : "across the fleet"} />
        <Kpi label="Machines online" value={`${t.online ?? 0} / ${t.machines ?? 0}`} sub={onlineSub}
          valueColor={t.online < t.machines ? colors.warning : undefined} />
        <Kpi label="Alerts to acknowledge" value={String(t.unacked ?? 0)} valueColor={t.unacked ? colors.danger : undefined}
          sub={t.oldest_unacked ? `oldest ${hm(t.oldest_unacked)}` : "none"}
          onClick={() => go("alerts", { unacked: "1", days: "7" })} />
      </div>

      {att.length > 0 && (
        <div style={{ ...box, marginTop: spacing.md, borderColor: alpha(colors.danger, 40) }} data-testid="fleet-attention">
          <div style={h4}><span>Needs attention · {att.length + (d.attention_more || 0)}</span></div>
          {att.map((a, i) => (
            <div key={`${a.kind}-${a.alert_id ?? a.key}-${i}`} style={{ display: "flex", alignItems: "center", gap: spacing.sm,
              padding: "7px 0", borderTop: i ? `1px solid ${colors.border.dark}` : "none", fontSize: 13 }}>
              <span style={{ width: 22, textAlign: "center" }}>{a.icon}</span>
              <span style={{ flex: 1, color: colors.text.secondary, minWidth: 0 }}>
                <b style={{ color: colors.text.primary }}>{a.machine}{a.codename ? ` · ${a.codename}` : ""}</b> — {a.text}
              </span>
              <span style={{ ...small, ...mono }}>{a.ts ? hm(a.ts) : ""}</span>
              <button type="button" style={linkBtn} onClick={() => (a.alert_id
                ? go("alerts", { device: a.key, unacked: "1", days: "7" })
                : go("machine", { key: a.key }))}>Open →</button>
            </div>
          ))}
          {d.attention_more > 0 && (
            <div style={{ marginTop: spacing.sm }}>
              <button type="button" style={{ ...linkBtn, border: "none", padding: 0, color: colors.primary }}
                onClick={() => go("alerts", { unacked: "1", days: "7" })}>
                +{d.attention_more} more unacknowledged → Alerts</button>
            </div>
          )}
        </div>
      )}

      <div style={{ display: "grid", gap: spacing.md, marginTop: spacing.md, alignItems: "start",
        gridTemplateColumns: isMobile ? "1fr" : "minmax(0, 2fr) minmax(280px, 1fr)" }}>
        <div>
          <div style={{ ...h4, marginTop: 4 }}><span>Machines · MTM today</span></div>
          {(d.machines || []).length === 0
            ? <div style={{ ...box, ...small }}>No machine is in the fleet yet.</div>
            : <div style={{ display: "grid", gap: spacing.md, gridTemplateColumns: isMobile ? "1fr" : "repeat(auto-fill, minmax(380px, 1fr))" }}>
                {d.machines.map((m) => <MachineCard key={m.key} m={m} now={d.now} go={go} />)}
              </div>}
          {(d.strategies || []).length > 0 && (
            <div style={{ ...box, marginTop: spacing.md, padding: spacing.md }} data-testid="fleet-strategies">
              <div style={h4}><span>Fleet by strategy</span>
                <button type="button" style={{ ...linkBtn, padding: "2px 8px", fontSize: 11 }}
                  onClick={() => go("day")}>Day summary →</button></div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: spacing.sm }}>
                {d.strategies.map((s) => (
                  <span key={s.name} style={{ fontSize: 13, padding: "4px 10px", borderRadius: 8, background: colors.bg.tertiary,
                    color: colors.text.secondary }}>
                    {s.name} <b style={{ ...mono, color: pnlColor(s.mtm) }}>{inr(s.mtm)}</b>
                    <span style={{ color: colors.text.muted }}> · {s.machines} mach.</span>
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
        <div style={{ ...box, padding: spacing.md }} data-testid="fleet-feed">
          <div style={h4}>
            <span>Live feed</span>
            <button type="button" style={{ ...linkBtn, padding: "2px 8px", fontSize: 11 }}
              onClick={() => go("timeline")}>Timeline →</button>
          </div>
          {(d.feed || []).length === 0 && <div style={small}>Nothing yet today.</div>}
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
  const go = useCallback((v, params = {}) => {
    const q = new URLSearchParams();
    if (v) q.set("v", v);
    Object.entries(params).forEach(([k, val]) => {
      (Array.isArray(val) ? val : [val]).forEach((x) => { if (x !== undefined && x !== null && String(x) !== "") q.append(k, String(x)); });
    });
    setSp(q);
    window.scrollTo?.(0, 0);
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
    health: HealthView, support: SupportView }[v] || DashboardView;   // ── FLEET_APP_SUPPORT_20261216 ── support
  return <View key={epoch} ctx={ctx} sp={sp} />;
}
