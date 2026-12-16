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
 * strategy; the live feed. Anything else (Alerts, Trades, Timeline, Support) opens on the website ("Open ↗").
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { getApiBase } from "../api/base";
import { useIsMobile } from "../hooks/useIsMobile";
import { colors, spacing, typography, alpha, pnlColor } from "../tokens";

const POLL_MS = 5000;          // the machines report every 5 s in market hours; the backend keeps one answer 4 s

/* ── formatting: the website's own (monitor_server/pages.py inr / hm / hms / ago) ── */
function inr(v) {
  const n = Number(v);
  if (v === null || v === undefined || v === "" || !Number.isFinite(n)) return "—";
  // ── FLEET_ROUND_20261216 ── Python's round(), as the website (pages.inr) prints it: a .50 goes to the
  // even rupee (6,090.50 → 6,090; −4,791.50 → −4,792). Math.round sent every .50 up, ₹1 off the website (DEF-191).
  const f = Math.floor(n), d = n - f;
  const x = d > 0.5 ? f + 1 : d < 0.5 ? f : (f % 2 === 0 ? f : f + 1);
  let s = String(Math.abs(x));
  if (s.length > 3) {
    let h = s.slice(0, -3);
    const t = s.slice(-3);
    const g = [];
    while (h.length > 2) { g.unshift(h.slice(-2)); h = h.slice(0, -2); }
    if (h) g.unshift(h);
    s = `${g.join(",")},${t}`;
  }
  return `${x > 0 ? "+" : x < 0 ? "−" : ""}₹${s}`;
}

function istParts(ts) {
  const n = Number(ts);
  if (!ts || !Number.isFinite(n)) return null;
  const d = new Date((n + 19800) * 1000);
  const p = (k) => String(k).padStart(2, "0");
  return { h: p(d.getUTCHours()), m: p(d.getUTCMinutes()), s: p(d.getUTCSeconds()) };
}

function hm(ts) {
  const p = istParts(ts);
  return p ? `${p.h}:${p.m}` : "—";
}

function hms(ts) {
  const p = istParts(ts);
  return p ? `${p.h}:${p.m}:${p.s}` : "—";
}

function ago(ts, now) {
  const s = Math.floor(Number(now) - Number(ts));
  if (!ts || !Number.isFinite(s)) return "never";
  if (s < 90) return `${Math.max(s, 0)} s ago`;
  if (s < 5400) return `${Math.floor(s / 60)} min ago`;
  if (s < 172800) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} days ago`;
}

function portalLink(portal, path) {
  return `${String(portal || "").replace(/\/+$/, "")}${path}`;
}

function openExternal(url) {
  if (window.__TAURI__?.shell?.open) return window.__TAURI__.shell.open(url);
  window.open(url, "_blank", "noopener");
  return undefined;
}

async function api(path, opts = {}) {
  const r = await fetch(`${getApiBase()}/api/fleet-view/${path}`, {
    ...opts, headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
  });
  let j = {};
  try { j = await r.json(); } catch { j = {}; }
  return { status: r.status, body: j && typeof j === "object" ? j : {} };
}

/* ── look ── */
const STATUS_COLOR = { ok: colors.success, warn: colors.warning, bad: colors.danger, idle: colors.text.muted, paused: colors.text.muted };
const box = { background: colors.bg.secondary, border: `1px solid ${colors.border.light}`, borderRadius: 12, padding: spacing.lg };
const small = { ...typography.bodySmall, color: colors.text.muted };
const mono = typography.mono;
const linkBtn = {
  background: "transparent", border: `1px solid ${colors.border.medium}`, color: colors.text.secondary, borderRadius: 6,
  padding: "4px 10px", fontSize: 12, fontWeight: 600, cursor: "pointer", whiteSpace: "nowrap",
};
const tag = (c) => ({
  display: "inline-block", fontSize: 11, fontWeight: 700, padding: "1px 7px", borderRadius: 999, marginLeft: 6,
  color: c, background: alpha(c, 14), border: `1px solid ${alpha(c, 35)}`, whiteSpace: "nowrap",
});
const h4 = { ...typography.label, color: colors.text.muted, margin: 0, marginBottom: spacing.md, display: "flex",
  alignItems: "center", justifyContent: "space-between", gap: spacing.sm };

function Spark({ points, width = 160, height = 40, fill = true }) {
  const vals = (points || []).map((p) => Number(Array.isArray(p) ? p[1] : p)).filter(Number.isFinite).slice(-400);
  if (vals.length < 2) return null;
  const lo = Math.min(0, ...vals), hi = Math.max(0, ...vals), rng = hi - lo || 1;
  const xy = vals.map((v, i) => [(i / (vals.length - 1)) * width, height - ((v - lo) / rng) * (height - 4) - 2]);
  const d = `M${xy.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" L")}`;
  const z = height - ((0 - lo) / rng) * (height - 4) - 2;
  const c = vals[vals.length - 1] < 0 ? colors.loss : colors.profit;
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" aria-hidden="true"
      style={{ display: "block", flexShrink: 0 }}>
      {fill && <path d={`${d} L${width},${height} L0,${height} Z`} fill={c} fillOpacity="0.12" />}
      <line x1="0" x2={width} y1={z.toFixed(1)} y2={z.toFixed(1)} stroke={c} strokeOpacity="0.25" strokeDasharray="2 3" />
      <path d={d} fill="none" stroke={c} strokeWidth="2" strokeLinejoin="round" />
    </svg>
  );
}

function Kpi({ label, value, sub, valueColor, children, wide }) {
  return (
    <div style={{ ...box, padding: spacing.md, gridColumn: wide ? "span 2" : undefined, display: "flex",
      alignItems: "center", justifyContent: "space-between", gap: spacing.md, minWidth: 0 }}>
      <div style={{ minWidth: 0 }}>
        <div style={{ ...typography.label, color: colors.text.muted }}>{label}</div>
        <div style={{ ...mono, fontSize: wide ? 26 : 20, fontWeight: 700, color: valueColor || colors.text.primary, marginTop: 4 }}>{value}</div>
        {sub && <div style={{ ...small, marginTop: 2, overflow: "hidden", textOverflow: "ellipsis" }}>{sub}</div>}
      </div>
      {children}
    </div>
  );
}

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
function KiteTag({ kite }) {
  if (!kite || kite.state === "ok") return null;
  return kite.state === "off"
    ? <span style={tag(colors.warning)} title={`checked ${hms(kite.checked_at)} IST`}>Kite: trading off</span>
    : <span style={tag(colors.danger)} title={`checked ${hms(kite.checked_at)} IST`}>Kite: NOT logged in</span>;
}

function MachineCard({ m, now, portal }) {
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
            onClick={() => openExternal(portalLink(portal, `/machine/${encodeURIComponent(m.key)}`))}>Open ↗</button>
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

function Dashboard({ d, view, onSignOut, signingOut }) {
  const isMobile = useIsMobile();
  const portal = view.portal;
  const t = d.totals || {};
  const notRep = (t.not_reporting || []);
  const onlineSub = [
    notRep.length ? `${notRep.slice(0, 3).join(", ")} not reporting` : "all reporting",
    t.out_of_date ? `${t.out_of_date} out of date` : null,
  ].filter(Boolean).join(" · ");
  const att = d.attention || [];
  return (
    <div style={{ maxWidth: 1400, margin: "0 auto", padding: isMobile ? `${spacing.md}px ${spacing.md}px 140px` : `${spacing.lg}px ${spacing.xxl}px 60px` }}
      data-testid="fleet-dashboard">
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: spacing.md, flexWrap: "wrap",
        marginBottom: spacing.md }}>
        <div>
          <div style={{ ...typography.headingLarge, color: colors.text.primary }}>🛰️ Fleet</div>
          <div style={small}>
            {d.user?.username || view.username} · updated {hms(view.fetched_at)} IST · LIVE only · every 5 s
          </div>
        </div>
        <div style={{ display: "flex", gap: spacing.sm }}>
          <button type="button" style={linkBtn} onClick={() => openExternal(portalLink(portal, "/"))}>Open in browser ↗</button>
          <button type="button" style={linkBtn} disabled={signingOut} onClick={onSignOut}>Sign out</button>
        </div>
      </div>
      {view.error && <div style={{ marginBottom: spacing.md, padding: "8px 12px", borderRadius: 8, fontSize: 13,
        background: colors.warningBg, color: colors.warning }} data-testid="fleet-stale">
        {view.error} Showing the numbers from {hms(view.fetched_at)} IST.</div>}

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
          sub={t.oldest_unacked ? `oldest ${hm(t.oldest_unacked)}` : "none"} />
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
              <button type="button" style={linkBtn} onClick={() => openExternal(a.alert_id
                ? portalLink(portal, `/alerts?device=${encodeURIComponent(a.key)}&unacked=1&days=7`)
                : portalLink(portal, `/machine/${encodeURIComponent(a.key)}`))}>Open ↗</button>
            </div>
          ))}
          {d.attention_more > 0 && (
            <div style={{ marginTop: spacing.sm }}>
              <button type="button" style={{ ...linkBtn, border: "none", padding: 0, color: colors.primary }}
                onClick={() => openExternal(portalLink(portal, "/alerts?unacked=1&days=7"))}>
                +{d.attention_more} more unacknowledged → Alerts ↗</button>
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
                {d.machines.map((m) => <MachineCard key={m.key} m={m} now={d.now} portal={portal} />)}
              </div>}
          {(d.strategies || []).length > 0 && (
            <div style={{ ...box, marginTop: spacing.md, padding: spacing.md }} data-testid="fleet-strategies">
              <div style={h4}><span>Fleet by strategy</span></div>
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
              onClick={() => openExternal(portalLink(portal, "/timeline"))}>Timeline ↗</button>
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
    </div>
  );
}

export default function Fleet() {
  const [view, setView] = useState(null);     // the last /data answer (kept while the droplet is unreachable)
  const [signIn, setSignIn] = useState(null); // null · {note} when the sign-in form shows
  const [signingOut, setSigningOut] = useState(false);
  const timer = useRef(null);
  const alive = useRef(true);

  const load = useCallback(async () => {
    try {
      const r = await api("data");
      if (!alive.current) return;
      const b = r.body;
      if (r.status === 403) { setSignIn({ note: "This page is for admin licences only." }); return; }
      if (b.signed_in === false) { setSignIn({ note: b.ended ? b.error : "" }); return; }
      setSignIn(null);
      if (b.ok) setView(b);
      else setView((v) => (v ? { ...v, error: b.error } : { ...b, data: null }));
    } catch {
      if (alive.current) setView((v) => (v ? { ...v, error: "The app's backend did not answer." } : v));
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    const tick = async () => {
      if (document.visibilityState !== "hidden") await load();
      if (alive.current) timer.current = setTimeout(tick, POLL_MS);
    };
    tick();
    return () => { alive.current = false; clearTimeout(timer.current); };
  }, [load]);

  const signOut = async () => {
    setSigningOut(true);
    try { await api("logout", { method: "POST" }); } catch { /* the backend forgets the token either way */ }
    setSigningOut(false);
    setView(null);
    setSignIn({ note: "" });
  };

  if (signIn) return <SignIn note={signIn.note} onDone={() => { setSignIn(null); load(); }} />;
  if (!view) return <div style={{ ...small, textAlign: "center", padding: 48 }}>Loading the fleet…</div>;
  if (!view.data) {
    return (
      <div style={{ maxWidth: 520, margin: "48px auto", ...box, ...small }} data-testid="fleet-stale">
        {view.error || "The Fleet Monitor cannot be reached right now."}
      </div>
    );
  }
  return <Dashboard d={view.data} view={view} onSignOut={signOut} signingOut={signingOut} />;
}
