/* frontend/src/components/fleet/SystemChecks.jsx — ── SYSTEM_CHECKS_UI_20261029 ──
   ── CHECKS_LAYOUT_20261029 ── (Anbu: "a small badge like 'Market closed' when
   there is nothing to worry"; the recorder moved to Backtest → Backfill).

   Broker check (BROKER_RECON_20261029), admin only:
     useBrokerCheck   polls GET /api/recon/status every 15 s; hidden on 403/404.
     BrokerBadge      header pill beside the session pill:
                        green  "Matches Zerodha"                 (last check today was clean)
                        grey   "Zerodha: no check yet"   (no check yet today)
                        amber  "Zerodha could not be compared"
                        amber / red "Zerodha: N difference(s)"   (red when a GHOST)
                      ── UI_ONE_LOOK_20261225 ── (TD-360, finding 19) the words; they were "Broker in sync", "idle", "mismatch"
                      Clicking it opens / closes the detail card.
     BrokerIssues     the detail card — ONLY when there are mismatches or the
                      badge was clicked: one row per ORPHAN / GHOST / QTY with
                      broker vs expected qty and strategies; "Mark as manual"
                      (two-step) only where the broker holds EXTRA quantity in
                      the same direction; marked positions with "Unmark";
                      "Check now" (one read-only poll).
   ── RECON_VALUE_20261102 ── value_issues (PRICE / FILLS): today's booked
   prices or fills differ from Kite even though quantities match. Counted in
   the badge (red for PRICE — the app's P&L is wrong) and listed with the
   side, both averages and the rupee effect.
   ── STOP_AUDIT_20261224 ── (TD-342) stop_check: a sold option without its stop
   at Zerodha, one its stop covers only in part, a stop order nobody holds the
   contract of. One row each, counted in the badge (red), and one line with the
   last stop check. */
import React, { useCallback, useEffect, useRef, useState } from "react";
import { getApiBase } from "../../api/base";
import { colors, spacing } from "../../tokens";
import { tradeName } from "../../strategies/displayNames";   // ── UI_CHECK_20261228 ── (DEF-361)
import { fmtTime } from "../kit/format";   // ── UI_ONE_LOOK_20261225 ──
import { COLOR, TYPE } from "./dash";   // ── DASH_SYSTEM_20261117 ──

const KIND_TEXT = {
  ORPHAN: "No strategy holds this position",
  GHOST: "The app holds this position, Zerodha does not",
  QTY: "Quantities differ",
  PRICE: "Booked price differs from Kite's fill",
  FILLS: "Today's fills differ from Kite",
};
const KIND_TAG = { ORPHAN: "Not from Scalp", GHOST: "Not at Zerodha", QTY: "Quantity", PRICE: "Price", FILLS: "Fills" };   // ── UI_ONE_LOOK_20261225 ──
const STOP_TAG = { NO_STOP: "No stop", PART_STOP: "Stop too small", LOOSE_GTT: "Loose stop" };   // ── STOP_AUDIT_20261224 ──
const inr = (v) => `₹${Math.abs(Number(v) || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

const hhmmss = (ts) => fmtTime(ts || null, { seconds: true });
const istDay = (ts) => new Date(ts * 1000 + 19800000).toISOString().slice(0, 10);
const signed = (q) => (q > 0 ? `+${q}` : q < 0 ? `−${Math.abs(q)}` : "0");

async function api(path, method = "GET", body) {
  const r = await fetch(`${getApiBase()}${path}`, {
    method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined,
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) { const e = new Error(j.detail || `HTTP ${r.status}`); e.status = r.status; throw e; }
  return j;
}

export function useBrokerCheck(isAdminUi) {
  const [status, setStatus] = useState(null);     // null = loading, false = hidden
  const [expanded, setExpanded] = useState(false);
  const reload = useCallback(async () => {
    try { setStatus(await api("/api/recon/status")); }
    catch (e) { setStatus((p) => (e.status === 403 || e.status === 404 ? false : (p ? { ...p, fetchError: e.message } : { fetchError: e.message }))); }
  }, []);
  useEffect(() => {
    if (!isAdminUi) return undefined;
    reload();
    const t = setInterval(reload, 15000);
    return () => clearInterval(t);
  }, [isAdminUi, reload]);
  return { status: isAdminUi ? status : false, expanded, setExpanded, reload };
}

function summary(status) {
  const issues = [...(status?.open_issues || []), ...(status?.value_issues || [])];
  const stops = status?.stop_check?.issues || [];                    // ── STOP_AUDIT_20261224 ── (TD-342)
  const last = status?.last_run;
  if (!status) return { color: colors.text.muted, label: "Zerodha: checking…", title: "Reading the last comparison" };
  if (stops.length) {                                                // ── STOP_AUDIT_20261224 ── money at risk: always red
    return { color: colors.loss, label: `${issues.length ? "Zerodha" : "Stops"}: ${issues.length + stops.length} to check`,
             title: "A stop at Zerodha is missing, too small or without a position — click for details", alert: true };
  }
  if (issues.length) {
    const ghost = issues.some((i) => i.kind === "GHOST" || i.kind === "PRICE");
    return { color: ghost ? colors.loss : colors.warning, label: `Zerodha: ${issues.length} difference${issues.length > 1 ? "s" : ""}`,
             title: "Positions or booked prices differ from Zerodha — click for details", alert: true };
  }
  if (status.fetchError) return { color: colors.warning, label: "Zerodha: no answer", title: status.fetchError };
  if (!last || istDay(last.ts) !== istDay(Date.now() / 1000)) {
    return { color: colors.text.muted, label: "Zerodha: no check yet", title: "No comparison yet today. Scalp makes one every 45 seconds from 09:10 to 15:45 on trading days." };   // CAS_DEC2026_20261204: NFO close 15:45
  }
  if (!last.ok) return { color: colors.warning, label: "Zerodha: check failed", title: `${hhmmss(last.ts)}: ${last.error || "error"}` };
  return { color: colors.success, label: "Matches Zerodha", title: `Matches Zerodha · last check ${hhmmss(last.ts)}` };
}

export function BrokerBadge({ status, expanded, setExpanded }) {
  if (status === false) return null;
  const s = summary(status);
  return (
    // ── DASH_SYSTEM_20261117 ── text, not a pill: muted when all is well, the loss colour (600) when it needs you
    <button type="button" onClick={() => setExpanded((e) => !e)} title={s.title} aria-expanded={expanded}
      style={{ ...TYPE.meta, color: s.alert ? COLOR.down : COLOR.muted, fontWeight: s.alert ? 600 : 400, padding: 0, border: 0,
               background: "transparent", cursor: "pointer", fontFamily: "inherit", margin: 0, textDecoration: "underline dotted", textUnderlineOffset: 3 }}>
      {s.label}
    </button>
  );
}

function SmallBtn({ children, onClick, disabled, tone }) {
  const bg = tone === "warn" ? colors.warning : colors.bg.tertiary;
  const fg = tone === "warn" ? "var(--c-on-warning)" : colors.text.primary;
  return (
    <button type="button" onClick={onClick} disabled={disabled}
      style={{ padding: "4px 10px", borderRadius: 6, border: `1px solid ${colors.border.light}`, background: bg, color: fg,
               fontSize: 12, fontWeight: 600, cursor: disabled ? "default" : "pointer", opacity: disabled ? 0.6 : 1, whiteSpace: "nowrap" }}>
      {children}
    </button>
  );
}

function IssueRow({ iss, isAdminUi, meta, onMark, busy }) {
  const [arm, setArm] = useState(false);
  const t = useRef(null);
  useEffect(() => () => clearTimeout(t.current), []);
  let who = {};
  try { who = JSON.parse(iss.strategies || "{}") || {}; } catch { who = {}; }
  const names = Object.entries(who).map(([sid, q]) => `${tradeName(sid, isAdminUi)} ${signed(q)}`).join(", ");
  const expected = iss.app_qty + iss.ignored_qty;
  const extra = iss.broker_qty - expected;
  // A manual mark only explains EXTRA broker quantity in the same direction
  // (an orphan, or more than the strategies hold). Less at the broker than
  // the app expects (partial exit / missing fill) is never "manual".
  const canMark = iss.kind === "ORPHAN" || (iss.kind === "QTY" && extra !== 0 &&
    Math.sign(extra) === Math.sign(iss.broker_qty) && Math.abs(iss.broker_qty) > Math.abs(expected));
  const tone = iss.kind === "GHOST" ? colors.loss : colors.warning;
  const click = () => {
    if (!arm) { setArm(true); clearTimeout(t.current); t.current = setTimeout(() => setArm(false), 5000); return; }
    setArm(false); onMark(iss.symbol, extra);
  };
  return (
    <div style={{ display: "flex", alignItems: "center", gap: spacing.md, flexWrap: "wrap", padding: `${spacing.sm}px 0`,
                  borderTop: `1px solid ${colors.border.light}` }}>
      <span style={{ fontSize: 11, fontWeight: 700, color: tone, border: `1px solid ${tone}`, borderRadius: 4, padding: "1px 6px", whiteSpace: "nowrap" }}>{KIND_TAG[iss.kind] || iss.kind}</span>
      <span style={{ fontFamily: "var(--c-font-mono, monospace)", fontSize: 13, fontWeight: 600 }}>{iss.symbol}</span>
      <span style={{ fontSize: 12.5, color: colors.text.secondary, flex: "1 1 260px", minWidth: 0 }}>
        {KIND_TEXT[iss.kind]}: Zerodha <b>{signed(iss.broker_qty)}</b>, app expects <b>{signed(expected)}</b>
        {names ? <> ({names})</> : null}
        {iss.ignored_qty ? <>, of which {signed(iss.ignored_qty)} marked manual</> : null}. Since {hhmmss(iss.confirmed_at)}.
      </span>
      {canMark && (
        <SmallBtn tone={arm ? "warn" : undefined} disabled={busy} onClick={click}>
          {arm ? `Confirm: ${signed(extra)} is manual` : "Mark as manual"}
        </SmallBtn>
      )}
    </div>
  );
}

function ValueRow({ iss, isAdminUi, meta }) {
  let who = {};
  try { who = JSON.parse(iss.strategies || "{}") || {}; } catch { who = {}; }
  const names = Object.keys(who).map((sid) => tradeName(sid, isAdminUi)).join(", ");
  const tone = iss.kind === "PRICE" ? colors.loss : colors.warning;
  const better = Number(iss.delta) > 0;
  return (
    <div style={{ display: "flex", alignItems: "center", gap: spacing.md, flexWrap: "wrap", padding: `${spacing.sm}px 0`,
                  borderTop: `1px solid ${colors.border.light}` }}>
      <span style={{ fontSize: 11, fontWeight: 700, color: tone, border: `1px solid ${tone}`, borderRadius: 4, padding: "1px 6px", whiteSpace: "nowrap" }}>{KIND_TAG[iss.kind] || iss.kind}</span>
      <span style={{ fontFamily: "var(--c-font-mono, monospace)", fontSize: 13, fontWeight: 600 }}>{iss.symbol}</span>
      <span style={{ fontSize: 12.5, color: colors.text.secondary, flex: "1 1 260px", minWidth: 0 }}>
        {KIND_TEXT[iss.kind]}: {iss.detail}.{" "}
        {iss.kind === "PRICE"
          ? <>App P&amp;L is <b>{inr(iss.delta)} {better ? "better" : "worse"}</b> than Zerodha's.</>
          : <>Cash today: app {inr(iss.app_cash)}, Zerodha {inr(iss.broker_cash)}.</>}
        {names ? <> ({names})</> : null} Since {hhmmss(iss.confirmed_at)}.
      </span>
    </div>
  );
}

/* ── STOP_AUDIT_20261224 ── (TD-342) */
function StopRow({ iss, isAdminUi, meta }) {
  const names = Object.keys(iss.who || {}).map((sid) => tradeName(sid, isAdminUi)).join(", ");
  const by = names ? ` (${names})` : "";
  const deal = iss.long ? "Bought" : "Sold";      // ── SNX_BROKER_STOP_20261229 ── Sphinx and Beacon buy
  let text;
  if (iss.kind === "PART_STOP") text = <>{deal} <b>{iss.need}</b>{by}, but the stops at Zerodha cover only <b>{iss.covered}</b>. Cover the rest in Kite or close it.</>;
  else if (iss.kind === "NO_STOP") {
    text = iss.fired
      ? <>{deal} <b>{iss.need}</b>{by}. Its stop fired at {hhmmss(iss.fired)}, but the position is still open. Close it in Kite.</>
      : <>{deal} <b>{iss.need}</b>{by}, no active stop at Zerodha. Place one in Kite or close the position.</>;
  } else {
    text = <>{iss.app_open ? `The app still counts it as open${by}, Zerodha shows no position` : "Nobody holds this contract"}. If its stop
      order (GTT) fires, it opens a new position. Delete it in Kite if it is not needed.</>;
  }
  return (
    <div data-testid="stop-issue" style={{ display: "flex", alignItems: "center", gap: spacing.md, flexWrap: "wrap", padding: `${spacing.sm}px 0`,
                  borderTop: `1px solid ${colors.border.light}` }}>
      <span style={{ fontSize: 11, fontWeight: 700, color: colors.loss, border: `1px solid ${colors.loss}`, borderRadius: 4, padding: "1px 6px" }}>{STOP_TAG[iss.kind]}</span>
      <span style={{ fontFamily: "var(--c-font-mono, monospace)", fontSize: 13, fontWeight: 600 }}>{iss.symbol}</span>
      <span style={{ fontSize: 12.5, color: colors.text.secondary, flex: "1 1 260px", minWidth: 0 }}>
        {text} Since {hhmmss(iss.at)}.{iss.clear ? <b> Looks fixed; the next check confirms it.</b> : null}
      </span>
    </div>
  );
}

function stopLine(check) {
  const last = check?.last;
  if (!last || istDay(last.ts) !== istDay(Date.now() / 1000)) return null;
  if (!last.ok) return `Stops could not be checked at ${hhmmss(last.ts)}: ${last.error || "error"}`;
  return last.contracts
    ? `Stops at Zerodha: ${last.covered} of ${last.contracts} contract${last.contracts > 1 ? "s" : ""} covered · checked ${hhmmss(last.ts)}`
    : `Stops at Zerodha: none needed now · checked ${hhmmss(last.ts)}`;
}

export function BrokerIssues({ status, expanded, setExpanded, reload, isAdminUi, meta, compact }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  if (!isAdminUi || !status) return null;
  const qtyIssues = status.open_issues || [];
  const valueIssues = status.value_issues || [];
  const stopIssues = status.stop_check?.issues || [];                // ── STOP_AUDIT_20261224 ── (TD-342)
  const stopsAt = stopLine(status.stop_check);
  const issues = [...qtyIssues, ...valueIssues, ...stopIssues];
  if (!issues.length && !expanded) return null;
  const marks = status.ignores || [];
  const s = summary(status);

  const act = async (fn, ok) => {
    setBusy(true); setMsg("");
    try { await fn(); if (ok) setMsg(ok); } catch (e) { setMsg(`Failed: ${e.message}`); }
    finally { setBusy(false); reload(); }
  };
  const checkNow = () => act(async () => {
    const r = await api("/api/recon/run", "POST");
    if (r && r.ok === false) throw new Error(r.error || "check failed");
    if (r && r.ran === false) throw new Error(r.reason || "not run");
  }, "Checked just now.");
  const mark = (symbol, qty) => act(() => api("/api/recon/ignore", "POST", { tradingsymbol: symbol, qty, note: "marked on Dashboard" }),
                                    `${symbol} ${signed(qty)} marked as manual.`);
  const unmark = (id) => act(() => api(`/api/recon/ignore/${id}`, "DELETE"), "Mark removed.");

  const pad = compact ? `${spacing.sm}px ${spacing.md}px` : `${spacing.sm + 2}px ${spacing.lg}px`;
  return (
    <section aria-label="Broker check" style={{ background: colors.bg.secondary, borderRadius: 8, padding: pad,
      border: `1px solid ${issues.length ? s.color : colors.border.light}`, boxShadow: "0 1px 3px var(--c-shadow)",
      display: "flex", flexDirection: "column", gap: spacing.xs, minWidth: 0 }}>
      <div style={{ display: "flex", alignItems: "center", gap: spacing.sm, flexWrap: "wrap", minWidth: 0 }}>
        <span role="status" style={{ fontSize: 13, fontWeight: issues.length ? 700 : 500, color: issues.length ? s.color : colors.text.primary,
                                     flex: "1 1 220px", minWidth: 0 }}>
          {stopIssues.length ? `${issues.length} ${issues.length > 1 ? "items" : "item"} to check at Zerodha`
            : issues.length ? `${issues.length} ${issues.length > 1 ? "items differ" : "item differs"} from Zerodha` : s.title}
        </span>
        <SmallBtn onClick={checkNow} disabled={busy}>{busy ? "Checking…" : "Check now"}</SmallBtn>
        {!issues.length && <SmallBtn onClick={() => setExpanded(false)}>Close</SmallBtn>}
      </div>
      {stopIssues.map((iss) => <StopRow key={`${iss.kind}${iss.symbol}`} iss={iss} isAdminUi={isAdminUi} meta={meta} />)}
      {qtyIssues.map((iss) => <IssueRow key={iss.id} iss={iss} isAdminUi={isAdminUi} meta={meta} onMark={mark} busy={busy} />)}
      {valueIssues.map((iss) => <ValueRow key={`v${iss.id}`} iss={iss} isAdminUi={isAdminUi} meta={meta} />)}
      {stopsAt ? <div data-testid="stop-line" style={{ fontSize: 11.5, color: colors.text.muted, paddingTop: spacing.xs }}>{stopsAt}</div> : null}
      {marks.length > 0 && (
        <div style={{ fontSize: 11.5, color: colors.text.muted, paddingTop: spacing.xs }}>Marked as manual (goes away by itself when Zerodha no longer holds it)</div>
      )}
      {marks.map((m) => (
        <div key={m.id} style={{ display: "flex", alignItems: "center", gap: spacing.md, flexWrap: "wrap", fontSize: 12.5,
                                 color: colors.text.secondary, padding: `${spacing.xs}px 0`, borderTop: `1px solid ${colors.border.light}` }}>
          <span style={{ fontFamily: "var(--c-font-mono, monospace)", color: colors.text.primary }}>{m.symbol}</span>
          <span>{signed(m.qty)}{m.note ? ` · ${m.note}` : ""}</span>
          <span style={{ marginLeft: "auto" }}><SmallBtn onClick={() => unmark(m.id)} disabled={busy}>Unmark</SmallBtn></span>
        </div>
      ))}
      {msg && <div style={{ fontSize: 12, color: msg.startsWith("Failed") ? colors.loss : colors.text.secondary }}>{msg}</div>}
    </section>
  );
}

export default BrokerIssues;
