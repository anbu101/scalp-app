/* frontend/src/pages/FleetSupport.jsx — ── FLEET_APP_SUPPORT_20261216 ── (TD-263 part 3)
 *
 * The website's Support inside the app's Fleet page (?v=support): the Support menu, and a machine's Support page with
 * the website's tabs — Health · Logs · Settings · Actions · Audit (a viewer account gets Health only). Everything is
 * read from /api/fleet-view/view/support on the app's own backend, which asks the portal with the kept sign-in
 * (backend/app/monitor/fleet_view.py → GET /api/v1/app/support[/<key>], monitor_server/app_fleet.py); the answers
 * read as the website's (pages._support_result's words).
 *
 * Reading needs nothing more: a health check, a log, the settings, the audit. Every change — a strategy's Save, the
 * global trading switch, Restart, Update, Roll back — asks for a fresh 6-digit code from the authenticator app, which
 * goes to the portal once with that one request (POST /api/fleet-view/support/{ask|save}) and is kept nowhere: the
 * app's backend listens on the network and is gated by the admin licence only, so a kept sign-in alone must never
 * change a machine. Support tokens, Telegram link codes, the change-by-path form and Kill stay on the website.
 *
 * Settings is the website's mirror of the app's Settings page: the rail, one strategy's groups, the same fields shown,
 * hidden or disabled on the same conditions, judged live as the website's app.js does; Save sends only the fields
 * changed. A new read of the settings keeps what the user typed and takes the machine's new value for every field
 * left alone, so a Save never puts back a value the machine has since changed.
 * Texts from machines are shown as plain text.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { useIsMobile } from "../hooks/useIsMobile";
import { colors, spacing, typography, alpha } from "../tokens";
import { hms, dt, ago, api, useFleetData, box, small, mono, linkBtn, tag, h4, field, fieldLabel, primaryBtn, warnBox, Table,
  Frame, Waiting } from "./fleetKit";
import { useBadge, Stale } from "./FleetViews";
import { useLiveConfirm } from "../components/LiveConfirm";   // ── LIVE_CONFIRM_20261224 ── (TD-340)
import { turnsLive } from "../components/liveConfirmRules";

const BUSY_MS = 4000;     // a request waits for the machine (it calls in every 5–30 s)
const IDLE_MS = 15000;
export const CODE_KINDS = ["set", "restart", "update", "rollback"];

const okBox = { ...warnBox, background: colors.successBg, color: colors.success };
const badBox = { ...warnBox, background: colors.dangerBg, color: colors.danger };
const dangerBtn = { ...primaryBtn, background: colors.danger };
const pillBtn = { ...linkBtn, padding: "6px 12px", fontSize: 13 };
const muted = { color: colors.text.muted };
const chk = { display: "inline-flex", alignItems: "center", gap: 5, fontSize: 12, color: colors.text.secondary, cursor: "pointer" };
const summ = { cursor: "pointer", fontSize: 13, padding: "8px 4px", color: colors.text.secondary };
const ctlField = { ...field, padding: "5px 8px", fontSize: 12, minWidth: 0 };
const logPre = { ...mono, fontSize: 12, lineHeight: 1.45, margin: 0, marginTop: 6, padding: 10, borderRadius: 8, maxHeight: 460,
  overflow: "auto", background: colors.bg.primary, border: `1px solid ${colors.border.dark}`, color: colors.text.secondary,
  whiteSpace: "pre-wrap", overflowWrap: "anywhere" };
const row = { display: "flex", flexWrap: "wrap", gap: spacing.md, alignItems: "center", marginTop: spacing.sm };
const commas = (n) => Number(n || 0).toLocaleString("en-US");
const MODE_COLOR = { live: colors.success, paper: "#7c6cf0", off: colors.text.muted };

/* ── the loader: like useFleetData, with the website's "opened" on a page's first read (the Settings tab reads a
   stale copy again on opening) and a pace the page sets (fast while a request waits for the machine) ── */
function useSupport(q, onSignedOut) {
  const [st, setSt] = useState({ view: null, error: "", notFound: false, q: "" });
  const seq = useRef(0);
  const everyRef = useRef(IDLE_MS);
  const load = useCallback(async (opened) => {
    const my = ++seq.current;
    try {
      const r = await api(`view/support?${q}${opened ? "&opened=1" : ""}`);
      if (my !== seq.current) return;
      const b = r.body;
      if (r.status === 403) { onSignedOut("This page is for admin licences only."); return; }
      if (b.signed_in === false) { onSignedOut(b.ended ? b.error : ""); return; }
      if (b.ok) setSt({ view: b, error: "", notFound: false, q });
      else setSt((s) => ({ view: s.q === q ? s.view : null, error: b.error || "Something went wrong.", notFound: !!b.not_found, q }));
    } catch {
      if (my !== seq.current) return;
      setSt((s) => ({ view: s.q === q ? s.view : null, error: "The app's backend did not answer.", notFound: false, q }));
    }
  }, [q, onSignedOut]);
  useEffect(() => {
    let stop = false;
    let t = null;
    const tick = async (first) => {
      if (first || document.visibilityState !== "hidden") await load(first);
      if (!stop) t = setTimeout(() => tick(false), everyRef.current);
    };
    tick(true);
    return () => { stop = true; clearTimeout(t); seq.current += 1; };
  }, [load]);
  const fresh = st.q === q;
  return { view: fresh ? st.view : null, error: fresh ? st.error : "", notFound: fresh && st.notFound,
    reload: () => load(false), everyRef };
}

/* ── one request and its answer: pages._support_result ── */
function LogLines({ d }) {
  const ref = useRef(null);
  useEffect(() => { if (ref.current) ref.current.scrollTop = ref.current.scrollHeight; }, [d]);
  const lines = d.lines || [];
  const meta = `${d.file} · ${commas(d.matched)} of ${commas(d.total)} lines`
    + (d.truncated ? ` · the last ${lines.length} shown` : "") + (d.missing ? " · no such file" : "");
  return (
    <>
      <div style={small}>{meta} · newest at the bottom</div>
      <pre ref={ref} style={logPre} data-testid="sup-log">
        {lines.length ? lines.map(([t, err], i) => (err
          ? <b key={i} style={{ color: colors.danger }}>{t}{"\n"}</b>
          : <span key={i}>{t}{"\n"}</span>)) : "(no lines)"}
      </pre>
    </>
  );
}

export function Answer({ r, now }) {
  if (r.status === "pending") {
    return <div style={warnBox} data-testid="sup-pending">⏳ <b>{r.summary}</b> · asked {ago(r.created, now)} by {r.who} · waiting
      for the machine (it calls in every 5–30 s)</div>;
  }
  if (r.status === "expired") {
    return <div style={badBox} data-testid="sup-expired">⌛ <b>{r.summary}</b> · asked {hms(r.created)} by {r.who} · the machine did not
      answer within 10 minutes (off? remote support switched off?)</div>;
  }
  const head = (
    <div style={{ marginBottom: 6, fontSize: 13 }}>
      <b style={{ color: colors.text.primary }}>{r.summary}</b><span style={muted}> · {hms(r.result_at)} IST · by {r.who}</span>
    </div>
  );
  if (!r.ok) {
    return (
      <div data-testid="sup-refused">{head}
        <div style={badBox}>✗ {r.error}{r.hint && <div style={{ ...small, marginTop: 4 }}>{r.hint}</div>}</div>
      </div>
    );
  }
  const d = r.data || {};
  const k = r.kind;
  let body;
  if (k === "logs" && d.days) {
    body = <Table rows={d.days} rowKey={(x) => x[0]} empty="(no log files)"
      cols={[{ label: "Log file", render: (x) => x[0] }, { label: "Bytes", right: true, render: (x) => commas(x[1]) }]} />;
  } else if (k === "logs") {
    body = <LogLines d={d} />;
  } else if (k === "health") {
    const kv = (
      <div style={{ display: "grid", gridTemplateColumns: "minmax(120px, max-content) minmax(0, 1fr)", gap: "3px 14px", fontSize: 12 }}>
        {(d.kv || []).map(([kk, v]) => (
          <div key={kk} style={{ display: "contents" }}>
            <b style={{ color: colors.text.primary }}>{kk}</b><span style={{ ...mono, overflowWrap: "anywhere" }}>{v}</span>
          </div>
        ))}
      </div>
    );
    const errs = d.errors || [], points = d.points || [];
    // ── UI_FLEET_20261225 ── (TD-358, finding 25) the website's list of green and red points, the raw data folded away; an older portal sends no points
    body = points.length > 0 ? (
      <>
        <ul style={{ listStyle: "none", margin: "2px 0 8px", padding: 0, display: "grid", gap: 7 }} data-testid="sup-points">
          {points.map(([fine, t], i) => (
            <li key={i} style={{ display: "flex", gap: 10, fontSize: 14, lineHeight: "20px", color: fine ? colors.text.secondary : colors.text.primary }}>
              <b style={{ flex: "none", width: 14, textAlign: "center", color: fine ? colors.success : colors.danger }}>{fine ? "✓" : "✗"}</b>
              <span style={{ minWidth: 0, overflowWrap: "anywhere" }}>{t}</span>
            </li>
          ))}
        </ul>
        {errs.length > 0 && <details><summary style={summ}>The error lines ({errs.length})</summary><pre style={logPre}>{errs.join("\n")}</pre></details>}
        <details><summary style={summ}>Everything the machine sent</summary>{kv}</details>
      </>
    ) : (
      <>
        {kv}
        {errs.length > 0 && (
          <><div style={{ ...small, marginTop: 8 }}>last error lines</div><pre style={logPre}>{errs.join("\n")}</pre></>
        )}
      </>
    );
  } else if (k === "set") {
    body = <div style={okBox}>✓ {d.setting}: {d.before} → <b>{d.after}</b>{d.clamped ? " · clamped to the licence cap" : ""}
      {d.backup ? ` · backup ${d.backup}` : ""}</div>;
  } else if (k === "restart") {
    body = <div style={okBox}>✓ restarting · boot {d.boot_id} exits in {d.exits_in_s} s · open LIVE legs: {d.open_live_legs} · {d.supervised}</div>;
  } else if (k === "update" || k === "rollback") {
    body = <div style={okBox}>✓ {k === "update" ? "update" : "roll-back"} v{d.from_version} → <b>v{d.to_version}</b> asked · the
      updater starts in {d.starts_in_s} s, then the app restarts (a few minutes); the version on the Fleet page changes when it
      is back · open LIVE legs: {d.open_live_legs}</div>;
  } else {
    body = <pre style={logPre}>{d.pre}</pre>;
  }
  return <div data-testid={`sup-answer-${k}`}>{head}{body}</div>;
}

/* pages._results_box: the newest request in full, the earlier ones folded away, one line each */
function Results({ reqs, now, empty }) {
  if (!reqs || reqs.length === 0) return <div style={{ ...box, ...small }} data-testid="sup-results">{empty}</div>;
  const [newest, ...older] = reqs;
  return (
    <div style={{ ...box, display: "grid", gap: spacing.sm }} data-testid="sup-results">
      <div data-req={newest.id}><Answer r={newest} now={now} /></div>
      {older.length > 0 && (
        <details data-testid="sup-earlier">
          <summary style={summ}>Earlier requests ({older.length})</summary>
          {older.map((r) => (
            <details key={r.id} style={{ borderTop: `1px solid ${colors.border.dark}` }}>
              <summary style={summ}>{r.mark} {r.summary}<span style={muted}> · {hms(r.result_at || r.created)} IST · {r.who}</span></summary>
              <div style={{ padding: "4px 8px 10px" }} data-req={r.id}><Answer r={r} now={now} /></div>
            </details>
          ))}
        </details>
      )}
    </div>
  );
}

/* ── the code every change asks for: typed each time, sent once with that one request, kept nowhere ── */
function CodePrompt({ p, onClose }) {
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const submit = async (e) => {
    e.preventDefault();
    const c = code.replace(/\D/g, "");
    if (c.length !== 6) { setErr("Type the 6 digits your authenticator app shows now."); return; }
    setBusy(true);
    setErr("");
    const r = await p.run(c);
    setBusy(false);
    if (r === true) onClose();
    else { setErr(String(r || "Not sent.")); setCode(""); }
  };
  return (
    <div role="dialog" aria-modal="true" aria-label={p.title} data-testid="sup-code"
      onKeyDown={(e) => { if (e.key === "Escape" && !busy) onClose(); }}
      style={{ position: "fixed", inset: 0, zIndex: 10000, background: "rgba(0,0,0,.55)", display: "flex", alignItems: "center",
        justifyContent: "center", padding: spacing.md }}>
      <form onSubmit={submit} style={{ ...box, maxWidth: 460, width: "100%", display: "grid", gap: spacing.sm,
        boxShadow: "0 12px 40px rgba(0,0,0,.45)" }}>
        <div style={{ fontSize: 16, fontWeight: 700, color: colors.text.primary }}>{p.title}</div>
        {(p.lines || []).length > 0 && (
          <ul style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: colors.text.secondary, maxHeight: 180, overflow: "auto" }}>
            {p.lines.map((l) => <li key={l} style={{ ...(p.mono ? mono : {}), overflowWrap: "anywhere" }}>{l}</li>)}
          </ul>
        )}
        <label style={fieldLabel}>Code from your authenticator app
          <input autoFocus style={{ ...field, ...mono, fontSize: 20, letterSpacing: 4, width: 170 }} inputMode="numeric"
            autoComplete="one-time-code" maxLength={7} value={code} onChange={(e) => setCode(e.target.value)}
            aria-label="6-digit code" data-testid="sup-code-input" />
        </label>
        <div style={small}>Every change asks for a new code; the app keeps none. After 5 wrong codes the account waits 15 minutes.</div>
        {err && <div style={{ fontSize: 13, color: colors.danger }} data-testid="sup-code-error">{err}</div>}
        <div style={{ display: "flex", gap: spacing.sm, justifyContent: "flex-end" }}>
          <button type="button" style={pillBtn} onClick={onClose} disabled={busy}>Cancel</button>
          <button type="submit" style={p.danger ? dangerBtn : primaryBtn} disabled={busy} data-testid="sup-code-send">
            {busy ? "Sending…" : p.button || "Confirm"}</button>
        </div>
      </form>
    </div>
  );
}

/* ── Settings: the website's live show / disable rules (app.js ok()), judged on the form's values ── */
function truthy(v) {
  return v === true || (v !== false && v !== null && v !== "" && v !== "false" && v !== "0");
}

export function condOk(fv, c) {
  if (c === true) return true;
  for (const a of c || []) {
    if (a[0] === "or") {
      if (!a[1].some((alt) => condOk(fv, alt))) return false;
      continue;
    }
    let v = fv(a[0]);
    if (v === null) continue;            // not a field of this form: the website skips it too
    if (a.length > 3 && v === "") v = a[3];
    const n = parseFloat(v);
    let r = true;
    switch (a[1]) {
      case "truthy": r = truthy(v); break;
      case "falsy": r = !truthy(v); break;
      case "eq": r = String(v) === String(a[2]); break;
      case "ne": r = String(v) !== String(a[2]); break;
      case "gt": r = n > a[2]; break;
      case "ge": r = n >= a[2]; break;
      case "lt": r = n < a[2]; break;
      case "le": r = n <= a[2]; break;
      default: r = true;
    }
    if (!r) return false;
  }
  return true;
}

const optVal = (o) => String(Array.isArray(o) ? o[0] : o);
const pyList = (xs) => `[${xs.map((x) => JSON.stringify(x)).join(", ")}]`;   // json.dumps' spacing, as the portal sends it
function parseList(v) {
  try { const x = JSON.parse(v); return Array.isArray(x) ? x.map(String) : []; } catch { return []; }
}

function walkCtls(groups, fn) {
  for (const g of groups || []) {
    for (const it of g.items || []) {
      if (it.kind === "field") (it.ctls || []).forEach((c) => fn(c, null));
      else if (it.kind === "grid") {
        (it.rows || []).forEach((r) => (r.cells || []).forEach((c) => {
          if ("text" in c) return;
          fn(c, null);
          if (c.unit) fn({ ctl: "select", path: c.unit.path, options: c.unit.options }, c);
        }));
      }
    }
  }
}

const rawOf = (values) => Object.fromEntries(Object.entries(values || {}).map(([p, v]) => [p, v[0]]));

function StrategyForm({ s, machine, modeText, onSave, oneCol, isMobile }) {
  const { ask, dialog: confirmDialog } = useLiveConfirm();   // ── LIVE_CONFIRM_20261224 ── (TD-340)
  const st = s.strategy;
  const start = st.values || {};
  const fk = `${st.sid}|${s.result_at}`;
  const [f, setF] = useState(() => ({ key: fk, base: rawOf(start), vals: rawOf(start), confirm: false }));
  const [msg, setMsg] = useState("");
  // a new read: what the user typed stays; every field left alone takes the machine's new value
  useEffect(() => {
    setF((x) => {
      if (x.key === fk) return x;
      const nb = rawOf(start);
      const vals = {};
      Object.keys(nb).forEach((p) => { vals[p] = p in x.vals && x.vals[p] !== x.base[p] ? x.vals[p] : nb[p]; });
      return { key: fk, base: nb, vals, confirm: x.confirm };
    });
  }, [fk, start]);
  const info = {};
  walkCtls(st.groups, (c, parent) => { info[c.path] = { ctl: c.ctl, options: c.options || [], dis: (parent || c).dis }; });
  const fv = (p) => {
    if (!(p in f.vals)) return null;
    const i = info[p];
    const v = f.vals[p];
    if (i && i.ctl === "bool") return v === "true";
    if (i && (i.ctl === "mode" || i.ctl === "seg")) return i.options.some((o) => optVal(o) === v) ? v : "";
    return v;
  };
  const isDis = (p) => {
    const d = info[p] && info[p].dis;
    return d === true || (d !== undefined && d !== null && condOk(fv, d));
  };
  const changed = Object.keys(start).filter((p) => f.vals[p] !== start[p][0] && f.vals[p] !== "" && !isDis(p));
  const set = (p, v) => { setMsg(""); setF((x) => ({ ...x, vals: { ...x.vals, [p]: v } })); };

  const ctl = (c) => {
    const p = c.path;
    const v = f.vals[p] ?? "";
    const off = isDis(p);
    const vt = start[p] ? start[p][1] : "str";
    let h;
    if (c.ctl === "mode" || c.ctl === "seg") {
      const opts = c.ctl === "mode" ? (c.options || []).map((m) => [m, modeText[m] || m]) : (c.options || []);
      h = (
        <span role="radiogroup" aria-label={p} style={{ display: "inline-flex", flexWrap: "wrap", gap: 3, padding: 3, borderRadius: 6,
          border: `1px solid ${colors.border.light}`, background: alpha(colors.text.primary, 4) }}>
          {opts.map(([ov, ol]) => {
            const on = String(ov) === v;
            const sel = c.ctl === "mode" ? ({ LIVE: "#1f9d55", PAPER_LIVE: "#b8860b", OFF: "#8f7fc2" }[ov] || "#7c6cf0") : "#7c6cf0";
            return (
              <button key={String(ov)} type="button" role="radio" aria-checked={on} disabled={off} onClick={() => set(p, String(ov))}
                style={{ padding: "4px 12px", borderRadius: 4, border: "none", fontSize: 11, fontWeight: 600, letterSpacing: ".3px",
                  textTransform: "uppercase", cursor: off ? "not-allowed" : "pointer", opacity: off ? 0.45 : 1,
                  background: on ? sel : "transparent", color: on ? (ov === "OFF" ? "#15102a" : "#fff") : colors.text.muted }}>
                {ol}</button>
            );
          })}
        </span>
      );
    } else if (c.ctl === "select") {
      h = (
        <select style={{ ...ctlField, maxWidth: 170 }} value={v} disabled={off} aria-label={p} onChange={(e) => set(p, e.target.value)}>
          {(c.options || []).map(([ov, ol]) => <option key={String(ov)} value={String(ov)}>{ol}</option>)}
        </select>
      );
    } else if (c.ctl === "number") {
      h = <input type="number" style={{ ...ctlField, width: 92 }} value={v} min={c.min} max={c.max}
        step={c.step !== undefined ? c.step : vt === "float" ? "any" : undefined} disabled={off} aria-label={p}
        onChange={(e) => set(p, e.target.value)} />;
    } else if (c.ctl === "bool") {
      h = <input type="checkbox" checked={v === "true"} disabled={off} aria-label={p} onChange={(e) => set(p, e.target.checked ? "true" : "false")} />;
      if (c.text) h = <label style={chk}>{h} {c.text}</label>;
    } else if (c.ctl === "multi") {
      const sel = parseList(v);
      const all = (c.options || []).map((o) => optVal(o));
      h = (
        <span style={{ display: "inline-flex", flexWrap: "wrap", gap: 3, padding: 3, borderRadius: 6, border: `1px solid ${colors.border.light}` }}>
          {(c.options || []).map(([ov, ol]) => {
            const on = sel.includes(String(ov));
            return (
              <button key={String(ov)} type="button" aria-pressed={on} disabled={off}
                onClick={() => {
                  const next = new Set(sel);
                  if (on) next.delete(String(ov)); else next.add(String(ov));
                  const list = all.filter((x) => next.has(x));
                  set(p, pyList(list.length ? list : all.slice(0, 1)));   // one stays picked, as the website's form keeps it
                }}
                style={{ padding: "4px 10px", borderRadius: 4, border: "none", fontSize: 11, fontWeight: 600, cursor: "pointer",
                  background: on ? "#7c6cf0" : "transparent", color: on ? "#fff" : colors.text.muted }}>{ol}</button>
            );
          })}
        </span>
      );
    } else if (c.ctl === "json") {
      h = <input type="text" style={{ ...ctlField, ...mono, fontSize: 11, width: "100%" }} value={v} placeholder={c.hint || ""}
        disabled={off} aria-label={p} onChange={(e) => set(p, e.target.value)} />;
    } else {   // text, time
      h = <input type="text" style={{ ...ctlField, width: c.ctl === "time" ? 82 : 150 }} value={v} disabled={off} aria-label={p}
        onChange={(e) => set(p, e.target.value)} />;
    }
    const sfx = (st.suffix || {})[p];
    return <span key={p} style={{ display: "inline-flex", alignItems: "center", gap: 4, maxWidth: "100%" }}>{h}{sfx && <span style={small}>{sfx}</span>}</span>;
  };

  const fieldRow = (it, i) => {
    if (it.when && !condOk(fv, it.when)) return null;
    const cs = it.ctls || [];
    let ctls = cs.length === 2 && cs.every((c) => c.ctl === "time")
      ? <>{ctl(cs[0])}<span style={small}>to</span>{ctl(cs[1])}</>
      : cs.map((c) => ctl(c));
    if (!cs.length && it.text) ctls = <span style={small}>{it.text}</span>;
    const hasMode = cs.some((c) => c.ctl === "mode");
    return (
      <div key={i} data-field={it.label} style={{ display: "grid", gridTemplateColumns: isMobile ? "minmax(0, 1fr)" : "minmax(140px, 45%) minmax(0, 1fr)",
        gap: isMobile ? 6 : 10, padding: "7px 0", paddingLeft: it.indent ? 16 : 0, borderTop: i ? `1px solid ${colors.border.dark}` : "none" }}>
        <div>
          <b style={{ fontSize: 12, color: colors.text.primary }}>{it.label}</b>
          {it.helper && <div style={{ fontSize: 11, color: colors.text.muted, marginTop: 3, lineHeight: 1.35 }}>{it.helper}</div>}
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center", minWidth: 0 }}>
          {ctls}
          {hasMode && <label style={chk}><input type="checkbox" checked={f.confirm} data-testid="sup-confirm-live"
            onChange={(e) => setF((x) => ({ ...x, confirm: e.target.checked }))} /> confirm (LIVE)</label>}
        </div>
      </div>
    );
  };

  const gth = { ...typography.label, color: colors.text.muted, padding: "4px 6px", textAlign: "left", whiteSpace: "nowrap" };
  const gtd = { padding: "4px 6px", borderTop: `1px solid ${colors.border.dark}`, verticalAlign: "middle" };
  const sideColor = (cls) => (cls === "sell" ? colors.danger : cls === "buy" ? colors.success : colors.text.primary);
  const grid = (it, i) => (
    <div key={i} style={{ overflowX: "auto", margin: "6px 0" }}>
      <table style={{ borderCollapse: "collapse", fontSize: 12 }}>
        <thead><tr>{(it.head || []).map((h) => <th key={h} style={gth}>{h}</th>)}</tr></thead>
        <tbody>
          {(it.rows || []).map((r, ri) => (
            <tr key={ri}>
              <td style={{ ...gtd, color: sideColor(r.cls) }}><b>{r.label}</b></td>
              {r.side_text && <td style={{ ...gtd, color: sideColor(r.side_cls) }}>{r.side_text}</td>}
              {(r.cells || []).map((c, ci) => ("text" in c
                ? <td key={ci} style={{ ...gtd, ...small }}>{c.text}</td>
                : <td key={ci} style={gtd}><span style={{ display: "flex", gap: 4, alignItems: "center" }}>{ctl(c)}
                  {c.unit && ctl({ ctl: "select", path: c.unit.path, options: c.unit.options })}</span></td>))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );

  const save = async () => {
    if (!changed.length) { setMsg("Nothing changed."); return; }
    // ── LIVE_CONFIRM_20261224 ── LIVE or more lots asks first, before the code; a yes to LIVE there is the confirm box's yes
    const saved = Object.fromEntries(Object.keys(start).map((p) => [p, start[p][0]]));
    const next = { ...saved, ...Object.fromEntries(changed.map((p) => [p, f.vals[p]])) };
    if (!(await ask({ id: st.sid, saved, next, where: ` on ${machine}`, tradeOn: s.trade_on }))) return;
    onSave({
      strategy: st.sid, name: st.name, confirm: f.confirm || turnsLive(saved, next),
      fields: Object.fromEntries(changed.map((p) => [p, [f.vals[p], start[p][1]]])),
      lines: changed.map((p) => `${p}: ${start[p][0] === "" ? "—" : start[p][0]} → ${f.vals[p]}`),
      done: () => setF((x) => ({ ...x, base: x.vals, confirm: false })),
    });
  };
  const mc = MODE_COLOR[st.cls] || colors.text.muted;
  return (
    <div style={{ ...box, padding: 0, minWidth: 0 }} data-testid="sup-strategy">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: spacing.sm, flexWrap: "wrap",
        padding: "10px 14px", borderBottom: `1px solid ${colors.border.light}` }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0, flexWrap: "wrap" }}>
          <span style={{ fontSize: 10, letterSpacing: ".08em", textTransform: "uppercase", color: colors.text.muted,
            border: `1px solid ${colors.border.light}`, borderRadius: 4, padding: "3px 8px" }}>{st.sid}</span>
          <b style={{ fontSize: 16, color: colors.text.primary }}>{st.name}</b>
          <span style={small}>{st.sub}{st.code ? ` · ${st.code}` : ""}</span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span style={{ fontSize: 10, letterSpacing: ".08em", fontWeight: 700, borderRadius: 4, padding: "3px 8px",
            border: `1px solid ${mc}`, color: mc }}>{st.mode}</span>
          {changed.length > 0 && <span style={small} data-testid="sup-changed">{changed.length} changed</span>}
          <button type="button" style={primaryBtn} onClick={save} data-testid="sup-save">Save changes</button>
        </div>
      </div>
      {msg && <div style={{ ...warnBox, margin: "10px 14px 0" }}>{msg}</div>}
      <div style={{ padding: spacing.md, display: "grid", gap: "12px 22px", alignItems: "start",
        gridTemplateColumns: oneCol ? "minmax(0, 1fr)" : "minmax(0, 1fr) minmax(0, 1fr)" }}>
        {(st.groups || []).map((g, gi) => (g.when && !condOk(fv, g.when) ? null : (
          <div key={gi} data-group={g.title} style={{ border: `1px solid ${colors.border.light}`, borderRadius: 8, padding: "10px 12px", minWidth: 0 }}>
            <div style={{ fontSize: 11, letterSpacing: ".08em", textTransform: "uppercase", color: colors.text.muted, marginBottom: 8 }}>{g.title}</div>
            {(g.items || []).map((it, i) => (it.kind === "field" ? fieldRow(it, i) : it.kind === "grid" ? grid(it, i)
              : <p key={i} style={{ fontSize: 11, color: colors.text.muted, margin: "0 0 8px" }}>{it.text}</p>))}
          </div>
        )))}
      </div>
      {confirmDialog}
    </div>
  );
}

/* the app's Settings rail: one row per strategy in the app's order; two or more switched off fold into Others */
function Rail({ s, onPick }) {
  const item = (r) => {
    const on = r.sid === s.pick;
    const dot = MODE_COLOR[r.cls] || colors.text.muted;
    return (
      <button key={r.sid} type="button" data-sid={r.sid} aria-current={on ? "true" : undefined} onClick={() => onPick(r.sid)}
        style={{ display: "flex", alignItems: "center", gap: 8, width: "100%", textAlign: "left", fontFamily: "inherit", cursor: "pointer",
          padding: "8px 10px", borderRadius: 8, borderStyle: "solid", borderWidth: "1px 1px 1px 3px",
          borderColor: `${on ? alpha(r.accent, 40) : "transparent"} ${on ? alpha(r.accent, 40) : "transparent"} ${on ? alpha(r.accent, 40) : "transparent"} ${r.accent}`,
          background: on ? alpha(r.accent, 12) : "transparent", color: on ? colors.text.primary : colors.text.secondary }}>
        <span style={{ width: 8, height: 8, borderRadius: "50%", flexShrink: 0, background: dot }} />
        <span style={{ minWidth: 0, display: "flex", flexDirection: "column" }}>
          <span style={{ fontSize: 13, fontWeight: 600, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>{r.name}</span>
          <span style={{ fontSize: 9, letterSpacing: ".06em", textTransform: "uppercase", color: colors.text.muted, marginTop: 2 }}>
            {r.sid}{r.code ? ` · ${r.code}` : ""} · {r.mode}</span>
        </span>
      </button>
    );
  };
  const shown = s.rail.filter((r) => !r.other);
  const others = s.rail.filter((r) => r.other);
  return (
    <nav style={{ display: "flex", flexDirection: "column", gap: 4 }} data-testid="sup-rail">
      {shown.map(item)}
      {others.length > 0 && (
        <details open={others.some((r) => r.sid === s.pick) || undefined}
          style={{ border: `1px dashed ${colors.border.light}`, borderRadius: 8, padding: 4 }}>
          <summary style={{ cursor: "pointer", padding: "6px 10px", fontSize: 13, fontWeight: 600, color: colors.text.muted }}>
            Others <span style={{ fontSize: 9, letterSpacing: ".06em", textTransform: "uppercase" }}>· {others.length} switched off</span>
          </summary>
          {others.map(item)}
        </details>
      )}
    </nav>
  );
}

/* a narrow window: the rail as one drop-down (the switched-off ones grouped under Others), so the form stays in view */
function RailSelect({ s, onPick }) {
  const label = (r) => `${r.name} · ${r.mode}`;
  const shown = s.rail.filter((r) => !r.other);
  const others = s.rail.filter((r) => r.other);
  return (
    <label style={fieldLabel}>Strategy
      <select style={field} value={s.pick || ""} onChange={(e) => onPick(e.target.value)} data-testid="sup-rail-select">
        {shown.map((r) => <option key={r.sid} value={r.sid}>{label(r)}</option>)}
        {others.length > 0 && <optgroup label={`Others · ${others.length} switched off`}>
          {others.map((r) => <option key={r.sid} value={r.sid}>{label(r)}</option>)}</optgroup>}
      </select>
    </label>
  );
}

function KV({ rows }) {
  return (
    <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: "4px 14px", fontSize: 12, padding: "6px 4px" }}>
      {rows.map(([k, sub, v]) => (
        <div key={sub || k} style={{ display: "contents" }}>
          <span style={{ color: colors.text.secondary }}>{k}{sub && <div style={{ ...small, fontSize: 11 }}>{sub}</div>}</span>
          <span style={{ ...mono, overflowWrap: "anywhere" }}>{v}</span>
        </div>
      ))}
    </div>
  );
}

function SettingsTab({ d, m, ask, save, onPick, narrow, oneCol, isMobile }) {
  const s = d.settings || {};
  const changes = (s.changes || []).length > 0 && (
    <div style={{ ...box, display: "grid", gap: spacing.sm }} data-testid="sup-changes">
      {s.changes.map((r) => <div key={r.id} data-req={r.id}><Answer r={r} now={d.now} /></div>)}
    </div>
  );
  const readBtn = (label) => <button type="button" style={pillBtn} onClick={() => ask({ kind: "settings" })}>{label}</button>;
  if (s.state === "none") {
    return <>{changes}<div style={{ ...box, ...small }}>No settings read yet. {readBtn("Read settings")}</div></>;
  }
  if (s.state === "pending") {
    return <>{changes}<div style={warnBox} data-testid="sup-settings-pending">⏳ Reading the settings from the machine… (asked {ago(s.asked, d.now)};
      it answers within 5–30 s)</div></>;
  }
  if (s.state === "failed") {
    return <>{changes}<div style={{ ...box, display: "grid", gap: spacing.sm }}><Answer r={s.request} now={d.now} />
      <div>{readBtn("Read again")}</div></div></>;
  }
  const asof = `as of ${s.today ? hms(s.result_at) : dt(s.result_at)} IST · v${s.version} · ${s.ui_level} user`;
  const flip = s.trade_on ? "off" : "on";
  return (
    <>
      {changes}
      <div style={box} data-testid="sup-global">
        <div style={h4}><span>Global</span><span style={{ ...small, textTransform: "none", letterSpacing: 0 }}>{asof}</span></div>
        {/* ── PAUSE_EXITS_20261224 ── (DEF-243) what OFF does, as the app does it */}
        <div style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "center" }}>
          <div style={{ fontSize: 13 }}>Trading switch: <b style={{ color: s.trade_on ? colors.success : colors.danger }}>{s.trade_on ? "ON" : "OFF"}</b>{" "}
            <span style={small}>(global trade_on — OFF stops new trades; open trades keep their stops and still exit)</span></div>
          <button type="button" style={s.trade_on ? dangerBtn : pillBtn} data-testid="sup-trade-switch"
            onClick={() => ask({ kind: "set", path: "global.trade_on", value: flip },
              { title: `Turn trading ${flip} on ${m.label}`, danger: s.trade_on, button: `Turn ${flip}`,
                lines: [s.trade_on ? "OFF stops new trades on the machine. Open trades keep their stops and still exit." : "new trades are allowed again"] })}>
            Turn {flip}</button>
          {readBtn("Read again")}
        </div>
        {s.refreshing && <div style={{ ...warnBox, marginTop: spacing.sm }}>⏳ reading the settings again from the machine (after a change;
          it answers within 5–30 s) — what is shown is the copy from before</div>}
      </div>
      {s.rail.length > 0 && (
        <div style={{ display: "grid", gap: 14, alignItems: "start", gridTemplateColumns: narrow ? "minmax(0, 1fr)" : "236px minmax(0, 1fr)" }}>
          {narrow ? <RailSelect s={s} onPick={onPick} /> : <Rail s={s} onPick={onPick} />}
          {s.strategy && <StrategyForm key={s.strategy.sid} s={s} machine={m.label} modeText={s.mode_text || {}} onSave={save} oneCol={oneCol} isMobile={isMobile} />}
        </div>
      )}
      {(s.hidden || []).length > 0 && (
        <p style={small}>{s.hidden.length} other strategy file{s.hidden.length !== 1 ? "s" : ""} on the machine {s.hidden.length !== 1 ? "are" : "is"} not
          in this licence and {s.hidden.length !== 1 ? "are" : "is"} not shown: {s.hidden.join(", ")}.</p>
      )}
      {((s.app_settings || []).length > 0 || (s.entitlements || []).length > 0) && (
        <div style={box} data-testid="sup-machine-box">
          <div style={h4}><span>Machine</span></div>
          {s.app_settings.length > 0 && (
            <details><summary style={summ}>App settings ({s.app_settings.length})</summary>
              <KV rows={s.app_settings.map(([h, k, v]) => [h, k, v])} /></details>
          )}
          {s.entitlements.length > 0 && (
            <details><summary style={summ}>Licence entitlements</summary><KV rows={s.entitlements.map(([k, v]) => [k, "", v])} /></details>
          )}
        </div>
      )}
      <p style={small}>Save changes sends only the fields you changed, one change at a time, each audited, backed up on the machine and shown to
        the user in a banner naming you. Lots are clamped to the licence cap on the machine; a LIVE mode needs the confirm box and a licence
        with live trading. A machine on an app older than 12.0.72 accepts the mode, lots and the trading switch only. Every change asks for
        a fresh code from your authenticator app.</p>
    </>
  );
}

function ActionsTab({ d, m, ask }) {
  const u = d.update || {};
  const [tick, setTick] = useState({ update: false, rollback: false, restart: false });
  const T = (k, text) => (
    <label style={chk}><input type="checkbox" checked={tick[k]} data-testid={`sup-tick-${k}`}
      onChange={(e) => setTick((t) => ({ ...t, [k]: e.target.checked }))} /> {text}</label>
  );
  const run = (kind, title, button) => ask({ kind, ...(tick[kind] ? { confirm: "1" } : {}) }, {
    title, button, danger: kind !== "update",
    lines: [tick[kind] ? (kind === "restart" ? "also if LIVE positions are open" : "also in market hours / with LIVE positions open")
      : "refused in market hours or with a LIVE leg open (tick the box to go ahead anyway)"],
    done: () => setTick((t) => ({ ...t, [kind]: false })),
  });
  const marketTick = "also in market hours / with LIVE positions open";
  return (
    <>
      <div style={box} data-testid="sup-update">
        <div style={h4}><span>Update the app</span>{u.is_vps !== false && <span>VPS</span>}</div>
        {u.is_vps === false ? (
          <p style={small}>This machine runs the desktop app (v{u.version || "?"}): it updates from its own Update banner when Min App Ver asks for it.</p>
        ) : (
          <>
            <div style={{ fontSize: 13 }}>runs <b>v{u.version || "?"}</b> · Min App Ver <b>v{u.min_version || "?"}</b>
              {u.behind ? <> · <span style={{ ...tag(colors.warning), marginLeft: 0 }}>update available</span></> : " · up to date"}</div>
            {u.behind && (
              <div style={row}>{T("update", marketTick)}
                <button type="button" style={primaryBtn} data-testid="sup-update-btn"
                  onClick={() => run("update", `Update ${m.label} to v${u.min_version} and restart`, "Update")}>
                  Update to v{u.min_version} and restart</button></div>
            )}
            <div style={row}>{T("rollback", marketTick)}
              <button type="button" style={dangerBtn} data-testid="sup-rollback-btn"
                onClick={() => run("rollback", `Roll ${m.label} back to the previous version`, "Roll back")}>Roll back to the previous version</button></div>
            <p style={{ ...small, marginBottom: 0 }}>The server downloads the release, checks its signature, installs it beside the running one, restarts
              and checks health; it goes back by itself if the new version does not come up. The version offered is Min App Ver (License
              Admin). {/* ── MARKET_CLOCK_20261224 ── the 15:45 options close + 5 min (was 15:35) */}Refused in market hours (Mon–Fri 09:00–15:50 IST) or with a LIVE leg open unless ticked.
              {u.is_vps ? "" : " This app does not say whether it is a VPS: a desktop app refuses."}</p>
          </>
        )}
      </div>
      <div style={box}>
        <div style={h4}><span>Restart the app</span></div>
        <div style={{ ...row, marginTop: 0 }}>{T("restart", "also if LIVE positions are open")}
          <button type="button" style={dangerBtn} data-testid="sup-restart-btn"
            onClick={() => run("restart", `Restart the app on ${m.label}`, "Restart")}>Restart the app</button></div>
        <p style={{ ...small, marginBottom: 0 }}>systemd restarts it on a VPS; the relauncher on a laptop. Refused while a LIVE leg is open unless confirmed.</p>
      </div>
      {/* ── ACTIONS_ANSWER_20261216 ── (DEF-193) the machine's answer right under the buttons */}
      <Results reqs={d.requests} now={d.now} empty="No restart or change yet." />
      <p style={small}>Support tokens, Telegram commands and changing a setting by its path stay on the website (Open in browser).</p>
    </>
  );
}

function LogsTab({ d, ask }) {
  const fk = JSON.stringify(d.form || {});
  const [lf, setLf] = useState(() => ({ key: fk, base: d.form || {}, vals: d.form || {} }));
  useEffect(() => {
    setLf((x) => {
      if (x.key === fk) return x;
      const form = JSON.parse(fk);
      return JSON.stringify(x.vals) !== JSON.stringify(x.base) ? { ...x, key: fk } : { key: fk, base: form, vals: form };
    });
  }, [fk]);
  const v = lf.vals;
  const set = (k, val) => setLf((x) => ({ ...x, vals: { ...x.vals, [k]: val } }));
  const quick = (label, fields) => (
    <button key={label} type="button" style={pillBtn} onClick={() => ask({ kind: "logs", ...fields })}>{label}</button>
  );
  const read = (e) => {
    e.preventDefault();
    ask({ kind: "logs", day: v.day, show: v.show, grep: v.grep, from: v.from, to: v.to, tail: v.tail });
    setLf((x) => ({ ...x, base: x.vals }));
  };
  return (
    <>
      <div style={box} data-testid="sup-logs-form">
        <div style={h4}><span>Read a log</span></div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: spacing.md }}>
          {quick("Errors today", { show: "errors" })}
          {quick("Last 400 lines today", { tail: "400" })}
          {quick("Market open 09:15–09:30", { from: "09:15", to: "09:30" })}
          {quick("Errors yesterday", { day: "yesterday", show: "errors" })}
          {quick("List log days", { list: "1" })}
        </div>
        <form onSubmit={read} style={{ display: "flex", flexWrap: "wrap", gap: spacing.md, alignItems: "flex-end" }}>
          <label style={fieldLabel}>Day
            <select style={field} value={v.day || ""} onChange={(e) => set("day", e.target.value)}>
              {(d.days || []).map(([val, label]) => <option key={val || "today"} value={val}>{label}</option>)}
            </select></label>
          <label style={fieldLabel}>Show
            <select style={field} value={v.show || "all"} onChange={(e) => set("show", e.target.value)}>
              <option value="all">All lines</option><option value="errors">Errors only</option>
            </select></label>
          <label style={{ ...fieldLabel, flex: "1 1 220px" }}>Containing (optional, regex, any case)
            <input style={field} value={v.grep || ""} maxLength={200} placeholder="VET · GTT · order 2512" onChange={(e) => set("grep", e.target.value)} /></label>
          <label style={fieldLabel}>From
            <input type="time" step={60} style={field} value={v.from || ""} onChange={(e) => set("from", e.target.value)} /></label>
          <label style={fieldLabel}>To
            <input type="time" step={60} style={field} value={v.to || ""} onChange={(e) => set("to", e.target.value)} /></label>
          <label style={fieldLabel}>Lines
            <select style={field} value={v.tail || "400"} onChange={(e) => set("tail", e.target.value)}>
              {[["100", "100"], ["400", "400"], ["1000", "1,000"], ["5000", "5,000"]].map(([val, l]) => <option key={val} value={val}>{l}</option>)}
            </select></label>
          <button type="submit" style={primaryBtn} data-testid="sup-read-log">Read log</button>
        </form>
        <p style={{ ...small, marginBottom: 0 }}>The newest matching lines are shown (up to the count chosen), newest at the bottom; error lines in red.
          The form keeps your last read.</p>
      </div>
      <Results reqs={d.requests} now={d.now} empty="No log read yet. Pick a quick button above, or choose a day and press Read log." />
    </>
  );
}

/* ── one machine's Support page: pages.support_page ── */
function MachineSupport({ ctx, sp, mkey }) {
  const isMobile = useIsMobile();
  const narrow = useIsMobile(900);
  const oneCol = useIsMobile(1400);
  const tabQ = sp.get("tab") || "health";
  const pickQ = sp.get("s") || "";
  const q = new URLSearchParams({ key: mkey, tab: tabQ, ...(tabQ === "settings" && pickQ ? { s: pickQ } : {}) }).toString();
  const { view, error, notFound, reload, everyRef } = useSupport(q, ctx.onSignedOut);
  useBadge(ctx, view);
  const [prompt, setPrompt] = useState(null);
  const promptSeq = useRef(0);
  const [note, setNote] = useState(null);
  useEffect(() => { setNote(null); setPrompt(null); }, [q]);
  const d = view?.data;
  const set = d?.settings;
  const busy = !!d && ((d.requests || []).some((r) => r.status === "pending")
    || (!!set && (set.state === "pending" || set.refreshing || (set.changes || []).some((r) => r.status === "pending"))));
  useEffect(() => { everyRef.current = busy ? BUSY_MS : IDLE_MS; }, [busy, everyRef]);
  const tab = d?.tab || tabQ;
  const pick = set?.pick || pickQ;
  const webPath = `/machine/${encodeURIComponent(mkey)}/support?tab=${tab}${tab === "settings" && pick ? `&s=${encodeURIComponent(pick)}` : ""}`;
  const frame = (body) => (
    <Frame ctx={ctx} tab="support" username={view?.username} fetchedAt={view?.fetched_at}
      every={busy ? "every 4 s while the machine answers" : "every 15 s"} webPath={webPath} portal={view?.portal} isMobile={isMobile}
      testId="fleet-support-page">
      {body}
      {prompt && <CodePrompt key={prompt.id} p={prompt} onClose={() => setPrompt((x) => (x === prompt ? null : x))} />}
    </Frame>
  );
  if (!d) return frame(<Waiting error={error} notFound={notFound} onBack={() => ctx.go("support")} />);
  const m = d.machine;

  const post = async (action, body) => {
    try {
      const r = await api(`support/${action}`, { method: "POST", body: JSON.stringify({ key: m.key, ...body }) });
      if (r.status === 403) { ctx.onSignedOut("This page is for admin licences only."); return null; }
      if (r.body.signed_in === false) { ctx.onSignedOut(r.body.ended ? r.body.error : ""); return null; }
      return r.body;
    } catch {
      return { ok: false, error: "The app's backend did not answer." };
    }
  };
  // the prompt's run: true closes it; a string stays open with that line (a wrong code); any other refusal shows on the page
  const runner = (action, body, after) => async (code) => {
    const b = await post(action, code ? { ...body, code } : body);
    if (!b) return true;
    if (b.ok) { if (after) after(b); reload(); return true; }
    if (b.code_failed) return b.error;
    setNote({ ok: false, text: b.error || "Not sent." });
    return true;
  };
  // each prompt is its own (a fresh field, its own close): one still sending never closes the next
  const ask = (body, opts = {}) => {
    setNote(null);
    const run = runner("ask", body, opts.done);
    if (!CODE_KINDS.includes(body.kind)) { run(""); return; }
    setPrompt({ id: ++promptSeq.current, title: opts.title, lines: opts.lines, danger: opts.danger, button: opts.button, run });
  };
  const save = ({ strategy, name, fields, confirm, lines, done }) => {
    setNote(null);
    setPrompt({
      id: ++promptSeq.current,
      title: `Save ${lines.length} change${lines.length === 1 ? "" : "s"} to ${name} on ${m.label}`, lines, mono: true, button: "Save",
      run: runner("save", { strategy, fields, confirm }, (b) => {
        done();
        const n = (b.data && b.data.made && b.data.made.length) || lines.length;
        setNote({ ok: true, text: `Sent ${n} change${n === 1 ? "" : "s"}: the machine makes each within 5–30 s, then the settings are read again.` });
      }),
    });
  };
  const goTab = (t, extra = {}) => ctx.go("support", { key: m.key, tab: t, ...extra });

  return frame(
    <>
      <Stale error={error} fetchedAt={view.fetched_at} />
      <div style={{ display: "flex", justifyContent: "space-between", gap: spacing.md, flexWrap: "wrap", alignItems: "flex-end", marginBottom: spacing.md }}>
        <div style={{ minWidth: 0 }}>
          <button type="button" style={{ ...linkBtn, border: "none", padding: 0, color: colors.primary }} onClick={() => ctx.go("support")}>← Support</button>
          <div style={{ ...typography.headingLarge, color: colors.text.primary, marginTop: 6 }} data-testid="sup-title">Support · {m.label}</div>
          <div style={{ ...small, marginTop: 2 }}>
            remote support <b>{m.support_on ? "ON" : "OFF"}</b> on the machine · seen {ago(m.last_seen, d.now)} · v{m.version || "?"}
            {m.tier ? ` · ${m.tier}` : ""} ·{" "}
            <button type="button" style={{ ...linkBtn, border: "none", padding: 0, color: colors.primary, fontSize: 12 }}
              onClick={() => ctx.go("machine", { key: m.key })}>machine page →</button>
          </div>
        </div>
        {(d.machines || []).length > 1 && (
          <label style={fieldLabel}>Machine
            <select style={field} value={m.key} onChange={(e) => ctx.go("support", { key: e.target.value, tab })} data-testid="sup-machine-switch">
              {d.machines.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
            </select></label>
        )}
      </div>
      {!m.support_on && <div style={{ ...badBox, marginBottom: spacing.md }}>The user switched remote support off on this machine: every request is
        refused until it is on again (Connections → Remote support).</div>}
      {note && <div style={{ ...(note.ok ? okBox : badBox), marginBottom: spacing.md }} data-testid="sup-note">{note.ok ? "✓ " : "✗ "}{note.text}</div>}
      <div role="tablist" style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: spacing.md }} data-testid="sup-tabs">
        {(d.tabs || []).map((t) => {
          const on = t.key === tab;
          return (
            <button key={t.key} type="button" role="tab" aria-selected={on} onClick={() => goTab(t.key)}
              style={{ ...pillBtn, borderRadius: 999, padding: "7px 16px", color: on ? colors.text.primary : colors.text.secondary,
                borderColor: on ? colors.primary : colors.border.medium, background: on ? alpha(colors.primary, 12) : "transparent" }}>
              {t.label}</button>
          );
        })}
      </div>
      <div style={{ display: "grid", gap: spacing.md }}>
        {tab === "health" && (
          <>
            <div><button type="button" style={primaryBtn} onClick={() => ask({ kind: "health" })} data-testid="sup-run-health">Run health check</button></div>
            <Results reqs={d.requests} now={d.now} empty="No health check yet. Press Run health check; the answer appears here in a few seconds." />
          </>
        )}
        {tab === "logs" && <LogsTab d={d} ask={ask} />}
        {tab === "settings" && <SettingsTab d={d} m={m} ask={ask} save={save} onPick={(sid) => goTab("settings", { s: sid })}
          narrow={narrow} oneCol={oneCol} isMobile={isMobile} />}
        {tab === "actions" && <ActionsTab d={d} m={m} ask={ask} />}
        {tab === "audit" && (
          (d.audit || []).length === 0
            ? <div style={{ ...box, ...small }}>Nothing recorded for this machine yet.</div>
            : (
              <div style={box} data-testid="sup-audit">
                <div style={h4}><span>{m.label} · who did what</span></div>
                <Table isMobile={isMobile} rows={d.audit} rowKey={(a, i) => `${a.ts}-${i}`} empty=""
                  cols={[
                    { label: "Time (IST)", render: (a) => <span style={muted}>{dt(a.ts)}</span> },
                    { label: "Who", render: (a) => <b style={{ color: colors.text.primary }}>{a.who}</b> },
                    { label: "What", render: (a) => a.what },
                    { label: "Detail", wrap: true, render: (a) => a.detail },
                  ]} />
              </div>
            )
        )}
      </div>
    </>
  );
}

/* ── the Support menu: pages.support_home ── */
function SupportHome({ ctx }) {
  const isMobile = useIsMobile();
  const { view, error } = useFleetData("view/support", IDLE_MS, ctx.onSignedOut);
  useBadge(ctx, view);
  const d = view?.data;
  const frame = (body) => (
    <Frame ctx={ctx} tab="support" username={view?.username} fetchedAt={view?.fetched_at} every="every 15 s" webPath="/support"
      portal={view?.portal} isMobile={isMobile} testId="fleet-support-home">{body}</Frame>);
  if (!d) return frame(<Waiting error={error} />);
  const open = (key) => ctx.go("support", { key });
  return frame(
    <>
      <Stale error={error} fetchedAt={view.fetched_at} />
      <div style={{ marginBottom: spacing.md }}>
        <div style={{ ...typography.headingLarge, color: colors.text.primary }}>Support</div>
        <div style={small}>read a machine's logs, settings and health, change a setting, restart the app — the machine answers within 5–30 s;
          everything is audited. Every change asks for a fresh code from your authenticator app.</div>
      </div>
      <div style={box} data-testid="sup-home">
        <Table isMobile={isMobile} rows={d.machines} rowKey={(x) => x.key} empty="No machine in the fleet yet."
          cols={[
            { label: "Machine", render: (x) => (
              <button type="button" style={{ ...linkBtn, border: "none", padding: 0, color: colors.text.primary, fontSize: 13 }}
                onClick={() => open(x.key)}><b>{x.label}</b></button>) },
            { label: "App", render: (x) => `v${x.version || "?"}` },
            { label: "Seen", render: (x) => <span style={muted}>{ago(x.last_seen, d.now)}</span> },
            { label: "Remote support", render: (x) => <b style={{ color: x.support_on ? colors.success : colors.danger }}>{x.support_on ? "ON" : "OFF"}</b> },
            { label: "Last request", wrap: true, render: (x) => (x.last
              ? <>{x.last.mark} {x.last.summary}<span style={muted}> · {hms(x.last.result_at || x.last.created)} IST · {x.last.who}</span></>
              : <span style={muted}>—</span>) },
            { label: " ", render: (x) => <button type="button" style={linkBtn} onClick={() => open(x.key)}>Open →</button> },
          ]} />
      </div>
    </>
  );
}

export function SupportView({ ctx, sp }) {
  const key = sp.get("key") || "";
  return key ? <MachineSupport key={key} ctx={ctx} sp={sp} mkey={key} /> : <SupportHome ctx={ctx} />;
}
