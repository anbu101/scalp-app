/* frontend/src/pages/Setup.jsx — ── SETUP_SCREEN_20261215 ── (TD-232, onboarding piece 3)
 *
 * The first-run Setup screen: 1 Create your Kite app · 2 Connect Kite · 3 Log in to Kite ·
 * 4 Telegram alerts (admin users only) · 5 Strategies. Shown by components/SetupGate.jsx until
 * /api/setup/status says it is done, and at #/setup any time (the link on Connections).
 * One column, phone-first. Every check happens on the server (backend/app/api/setup_routes.py).
 */
import { useCallback, useEffect, useRef, useState } from "react";
import {
  getSetupStatus, setupKiteApp, setupKiteKeys, setupKitePaste, setupTelegram, setupTelegramSkip,
  getSetupStrategies, setupStrategy, setupComplete, getZerodhaLoginUrl, guardError,
} from "../api";
import { useTradingSwitch } from "../hooks/useTradingSwitch";   // ── UI_SAY_IT_20261225 ── (TD-356)
import { stepsFor, firstOpenStep, missingRequired, parseLoginAddress, checkLots, loginLine } from "../setup/setupLogic";
import { stratName, stratSub } from "../strategies/displayNames";
import { useLiveConfirm } from "../components/LiveConfirm";   // ── LIVE_CONFIRM_20261224 ── (TD-340)
import { withLots } from "../components/liveConfirmRules";
import { ModeTag } from "../components/kit/ui";   // ── UI_ONE_LOOK_20261225 ── (TD-360, finding 31)
import { colors, spacing, typography } from "../tokens";

const box = {
  background: colors.bg.secondary, border: `1px solid ${colors.border.light}`, borderRadius: 12,
  padding: spacing.lg, marginTop: spacing.md,
};
const input = {
  width: "100%", padding: "11px 12px", borderRadius: 8, border: `1px solid ${colors.border.medium}`,
  background: colors.bg.input, color: colors.text.primary, fontSize: 15, ...typography.mono,
};
const hint = { ...typography.bodyLarge, color: colors.text.primary };   // ── UI_FIT_20261225 ── (TD-357) an answer to type at Kite: it stood in a box, like a field to fill in here
const btn = (kind = "primary") => ({
  padding: "12px 16px", borderRadius: 10, border: "none", fontSize: 15, fontWeight: 600, cursor: "pointer",
  background: kind === "primary" ? colors.primary : colors.bg.tertiary,
  color: kind === "primary" ? colors.onPrimary : colors.text.primary, width: "100%",
});
const note = (kind) => ({
  marginTop: spacing.md, padding: "10px 12px", borderRadius: 10, fontSize: 14, lineHeight: 1.45,
  background: kind === "ok" ? colors.successBg : kind === "warn" ? colors.warningBg : colors.dangerBg,
  color: kind === "ok" ? colors.success : kind === "warn" ? colors.warning : colors.danger,
});
const label = { ...typography.bodySmall, color: colors.text.secondary, marginTop: spacing.md, marginBottom: 4, display: "block" };
const para = { ...typography.bodyLarge, color: colors.text.secondary, margin: `${spacing.sm}px 0` };

function openExternal(url) {
  if (window.__TAURI__?.shell?.open) return window.__TAURI__.shell.open(url);
  window.open(url, "_blank", "noopener");
}

/* The app is opened over plain http on the tailnet, where navigator.clipboard is not allowed:
   fall back to execCommand, and if that fails too, leave the text selected for a long-press copy. */
async function copyText(text, el) {
  try {
    if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return true; }
  } catch { /* fall through */ }
  try {
    const ta = document.createElement("textarea");
    ta.value = text; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    if (ok) return true;
  } catch { /* fall through */ }
  if (el) { const r = document.createRange(); r.selectNodeContents(el); const s = window.getSelection(); s.removeAllRanges(); s.addRange(r); }
  return false;
}

function CopyRow({ name, value, empty }) {
  const ref = useRef(null);
  const [msg, setMsg] = useState("");
  return (
    <>
      <span style={label}>{name}</span>
      <div style={{ ...input, display: "flex", alignItems: "center", gap: spacing.sm, padding: "8px 8px 8px 12px" }}>
        <span ref={ref} style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
          color: value ? colors.text.primary : colors.text.muted }}>{value || empty}</span>
        {value && (
          <button type="button" style={{ ...btn("secondary"), width: "auto", padding: "6px 12px", fontSize: 13, color: colors.primary }}
            onClick={async () => setMsg((await copyText(value, ref.current)) ? "Copied" : "Selected: long-press to copy")}>
            {msg === "Copied" ? "Copied ✓" : "Copy"}
          </button>
        )}
      </div>
      {msg && msg !== "Copied" && <div style={{ ...typography.bodySmall, color: colors.text.muted, marginTop: 4 }}>{msg}</div>}
    </>
  );
}

/* ── step 1 ── */
function StepKiteApp({ status, onDone }) {
  return (
    <>
      <p style={para}>Open the Kite developer site, log in with your Zerodha account, and create a <b>Connect</b> app with these values:</p>
      <button type="button" style={{ ...btn("secondary"), marginTop: spacing.sm }} onClick={() => openExternal("https://developers.kite.trade/apps")}>
        Open developers.kite.trade ↗
      </button>
      <span style={label}>App name</span>
      <div data-testid="setup-hint" style={hint}>Any name, for example <b>Scalp</b></div>
      <CopyRow name="Redirect URL" value={status.redirect_url} empty="Not available yet" />
      {status.redirect_note && <div style={note("warn")}>{status.redirect_note}</div>}
      <span style={label}>Postback URL</span>
      <div data-testid="setup-hint" style={hint}>Leave it empty</div>
      <CopyRow name="IP whitelist (app settings)" value={status.public_ip} empty="Could not find the IP" />
      <div style={note("warn")}>
        {status.is_vps
          ? "Kite asks for the IP of the server that places orders. This is your server's fixed IP."
          : "Kite asks for the IP that orders come from. This is your internet connection's IP today; if your provider changes it, update it in Kite."}
      </div>
      <div style={{ marginTop: spacing.xl }}><button type="button" style={btn()} onClick={onDone}>I've created it — next</button></div>
    </>
  );
}

/* ── step 2 ── */
function StepKiteKeys({ status, onDone }) {
  const [key, setKey] = useState("");
  const [secret, setSecret] = useState("");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState(null);
  const configured = status.kite?.configured;
  const save = async () => {
    setBusy(true); setRes(null);
    try { setRes(await setupKiteKeys(key.trim(), secret.trim())); } catch (e) { setRes({ ok: false, error: String(e.message || e) }); }
    setBusy(false);
  };
  return (
    <>
      <p style={para}>On your new app's page at developers.kite.trade, copy the two values and paste them here.</p>
      {configured && !res && <div style={note("ok")}>✓ A key is saved ({status.kite.api_key_hint}). Paste new values only to replace it.</div>}
      <label style={label} htmlFor="setupKey">API key</label>
      <input id="setupKey" style={input} value={key} onChange={(e) => setKey(e.target.value)} autoComplete="off" autoCapitalize="off" spellCheck={false} />
      <label style={label} htmlFor="setupSecret">API secret</label>
      <input id="setupSecret" style={input} type="password" value={secret} onChange={(e) => setSecret(e.target.value)} autoComplete="off" />
      <div style={{ marginTop: spacing.md }}>
        <button type="button" style={btn("secondary")} disabled={busy || !key || !secret} onClick={save}>{busy ? "Checking with Kite…" : "Check and save"}</button>
      </div>
      {res && (res.ok ? <div style={note("ok")}>✓ {res.note}</div> : <div style={note("err")}>{res.error}</div>)}
      <p style={{ ...typography.bodyMedium, color: colors.text.muted, marginTop: spacing.md }}>
        The secret stays on {status.is_vps ? "your server" : "this computer"} and is not in backups.
      </p>
      <div style={{ marginTop: spacing.xl }}>
        <button type="button" style={btn()} disabled={!(configured || res?.ok)} onClick={onDone}>Next: log in to Kite</button>
      </div>
    </>
  );
}

/* ── step 3 ── */
function StepKiteLogin({ status, refresh, onDone }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [paste, setPaste] = useState("");
  const [pres, setPres] = useState(null);
  const [waiting, setWaiting] = useState(false);
  const line = loginLine(status.kite);
  useEffect(() => {                          // after "Log in", look for the tick every 3 s for 3 minutes
    if (!waiting || line) return undefined;
    const t = setInterval(refresh, 3000);
    const stop = setTimeout(() => setWaiting(false), 180000);
    return () => { clearInterval(t); clearTimeout(stop); };
  }, [waiting, line, refresh]);
  const login = async () => {
    setBusy(true); setErr("");
    try { const { login_url } = await getZerodhaLoginUrl(); await openExternal(login_url); setWaiting(true); }
    catch (e) { setErr(String(e.message || e)); }
    setBusy(false);
  };
  const usePaste = async () => {
    const p = parseLoginAddress(paste);
    if (p.error) { setPres({ ok: false, error: p.error }); return; }
    setPres({ busy: true });
    try { const r = await setupKitePaste(paste.trim()); setPres(r); if (r.ok) refresh(); }
    catch (e) { setPres({ ok: false, error: String(e.message || e) }); }
  };
  return (
    <>
      <p style={para}>Opens Kite's own login page. Enter your user ID, password and TOTP. You come back here when done.</p>
      <button type="button" style={btn()} disabled={busy} onClick={login}>Log in to Kite ↗</button>
      {err && <div style={note("err")}>{err}</div>}
      {line ? <div style={note("ok")}>✓ {line}</div>
        : waiting && <div style={{ ...typography.bodyMedium, color: colors.text.muted, marginTop: spacing.md }}>Waiting for Kite to send you back…</div>}
      {!line && (
        <div style={box}>
          <div style={{ ...typography.headingSmall, color: colors.text.primary }}>Didn't come back here?</div>
          <p style={{ ...typography.bodyMedium, color: colors.text.secondary }}>
            After you log in, copy the address from the browser's address bar{status.redirect_url ? ` (it starts with ${status.redirect_url.split("/zerodha")[0]})` : ""} and paste it here.
          </p>
          <input style={input} placeholder="Paste the address after login" value={paste} onChange={(e) => setPaste(e.target.value)}
            autoComplete="off" autoCapitalize="off" spellCheck={false} />
          <div style={{ marginTop: spacing.sm }}>
            <button type="button" style={btn("secondary")} disabled={!paste || pres?.busy} onClick={usePaste}>{pres?.busy ? "Logging in…" : "Use this address"}</button>
          </div>
          {pres && !pres.busy && !pres.ok && <div style={note("err")}>{pres.error}</div>}
        </div>
      )}
      <p style={{ ...typography.bodyMedium, color: colors.text.muted, marginTop: spacing.md }}>Kite asks for this login once every morning.</p>
      <div style={{ marginTop: spacing.xl }}><button type="button" style={btn()} disabled={!status.steps?.kite_login} onClick={onDone}>Next</button></div>
    </>
  );
}

/* ── step 4 (admin users only) ── */
function StepTelegram({ status, refresh, onDone }) {
  const [token, setToken] = useState("");
  const [res, setRes] = useState(null);
  const [tries, setTries] = useState(0);
  const find = useCallback(async () => {
    try { const r = await setupTelegram(token.trim()); setRes(r); if (r.ok) refresh(); return r; }
    catch (e) { const r = { ok: false, error: String(e.message || e) }; setRes(r); return r; }
  }, [token, refresh]);
  useEffect(() => {                          // waiting for "hi": look again every 4 s for 2 minutes
    if (!res?.waiting || tries >= 30) return undefined;
    const t = setTimeout(async () => { await find(); setTries((n) => n + 1); }, 4000);
    return () => clearTimeout(t);
  }, [res, tries, find]);
  const done = status.telegram?.configured;
  return (
    <>
      <p style={para}>Get every entry, exit and warning on your phone, even when the app is closed.</p>
      <ol style={{ ...typography.bodyLarge, color: colors.text.secondary, paddingLeft: 20, margin: `${spacing.sm}px 0` }}>
        <li>Open <a href="https://t.me/BotFather" onClick={(e) => { e.preventDefault(); openExternal("https://t.me/BotFather"); }} style={{ color: colors.primary }}>@BotFather</a> in Telegram</li>
        <li>Send <b>/newbot</b> and pick any name</li>
        <li>Copy the token it gives you and paste it below</li>
        <li>Open your new bot and send it <b>hi</b></li>
      </ol>
      {done && !res && <div style={note("ok")}>✓ Alerts go to {status.telegram.chat_title || "your chat"}.</div>}
      <label style={label} htmlFor="setupBot">Bot token</label>
      <input id="setupBot" style={input} value={token} onChange={(e) => { setToken(e.target.value); setRes(null); setTries(0); }}
        autoComplete="off" autoCapitalize="off" spellCheck={false} placeholder="7123456789:AAH…" />
      <div style={{ marginTop: spacing.sm }}>
        <button type="button" style={btn("secondary")} disabled={!token} onClick={() => { setTries(0); find(); }}>Find my chat</button>
      </div>
      {res && (res.ok
        ? <div style={note("ok")}>✓ Found your chat: {res.chat_title}{res.test_sent ? " · test message sent" : ""}</div>
        : <div style={note(res.waiting ? "warn" : "err")}>{res.error}{res.waiting && tries < 30 ? " (looking again every few seconds…)" : ""}</div>)}
      <div style={{ display: "flex", gap: spacing.sm, marginTop: spacing.xl }}>
        <button type="button" style={btn("secondary")} onClick={async () => { await setupTelegramSkip(); refresh(); onDone(); }}>Skip for now</button>
        <button type="button" style={btn()} disabled={!(done || res?.ok)} onClick={onDone}>Next</button>
      </div>
    </>
  );
}

/* ── step 5 ── */
function StrategyRow({ row, isAdmin, cap, liveAllowed, onSaved }) {
  const [mode, setMode] = useState(row.mode);
  const [lots, setLots] = useState(row.lots == null ? "" : String(row.lots));
  const [confirm, setConfirm] = useState(false);
  const [res, setRes] = useState(null);
  const { askSave, dialog: confirmDialog } = useLiveConfirm();   // ── LIVE_CONFIRM_20261224 ── (TD-340)
  const dirty = mode !== row.mode || lots !== (row.lots == null ? "" : String(row.lots));
  const save = async () => {
    const l = checkLots(lots, cap);
    if (l.error) { setRes({ ok: false, error: l.error }); return; }
    if (!(await askSave(row.id, withLots(row.id, mode, l.lots)))) return;   // ── LIVE_CONFIRM_20261224 ── LIVE or more lots asks first
    setRes({ busy: true });
    try {
      const r = await setupStrategy(row.id, mode, l.lots, mode === "LIVE" ? confirm : false);
      setRes(r); if (r.ok) { setConfirm(false); onSaved(); }
    } catch (e) { setRes({ ok: false, error: String(e.message || e) }); }
  };
  return (
    <div style={box}>
      <div style={{ display: "flex", alignItems: "baseline", gap: spacing.sm }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ ...typography.headingMedium, color: colors.text.primary }}>{stratName(row.id, isAdmin)}</div>
          <div style={{ ...typography.bodySmall, color: colors.text.muted }}>{stratSub(row.id, isAdmin)}</div>
        </div>
        {row.mode === "OFF" ? <span style={{ ...typography.label, color: colors.text.muted }}>OFF</span> : <ModeTag mode={row.mode} />}   {/* ── UI_ONE_LOOK_20261225 ── */}
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: spacing.sm, marginTop: spacing.md }}>
        <select aria-label={`${stratName(row.id, isAdmin)} mode`} style={{ ...input, flex: 1 }} value={mode} onChange={(e) => { setMode(e.target.value); setRes(null); }}>
          <option value="OFF">OFF</option>
          <option value="PAPER">PAPER</option>
          <option value="LIVE" disabled={!liveAllowed}>LIVE{liveAllowed ? "" : " (not on your licence)"}</option>
        </select>
        <input aria-label={`${stratName(row.id, isAdmin)} lots`} style={{ ...input, width: 90, flex: "none" }} inputMode="numeric" placeholder="lots"
          value={lots} onChange={(e) => { setLots(e.target.value); setRes(null); }} />
        <span style={{ ...typography.bodyMedium, color: colors.text.muted }}>{lots === "1" ? "lot" : "lots"}</span>   {/* ── UI_FIT_20261225 ── the number stood there without a word */}
      </div>
      {mode === "LIVE" && row.mode !== "LIVE" && (
        <label style={{ display: "flex", gap: spacing.sm, alignItems: "flex-start", marginTop: spacing.md, ...typography.bodyMedium, color: colors.text.secondary }}>
          <input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} style={{ marginTop: 3 }} />
          <span>I understand LIVE places real orders with real money from my Kite account.</span>
        </label>
      )}
      {dirty && <div style={{ marginTop: spacing.sm }}>
        <button type="button" style={btn("secondary")} disabled={res?.busy || (mode === "LIVE" && row.mode !== "LIVE" && !confirm)} onClick={save}>
          {res?.busy ? "Saving…" : "Save"}
        </button>
      </div>}
      {res && !res.busy && (res.ok ? <div style={note("ok")}>✓ Saved</div> : <div style={note("err")}>{res.error}</div>)}
      {confirmDialog}
    </div>
  );
}

function StepStrategies({ status, onFinish }) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const [fin, setFin] = useState(null);
  const load = useCallback(async () => {
    try { setData(await getSetupStrategies()); } catch (e) { setErr(String(e.message || e)); }
  }, []);
  useEffect(() => { load(); }, [load]);
  const finish = async () => {
    setFin({ busy: true });
    try { const r = await setupComplete(); setFin(r); if (r.ok) onFinish(); } catch (e) { setFin({ ok: false, error: String(e.message || e) }); }
  };
  const missing = missingRequired(status);
  return (
    <>
      <p style={para}>
        These are the strategies on your licence, with the lots and mode set for you. <b>PAPER</b> simulates trades with
        live prices and places no real orders. You can change lots (up to {data ? data.max_lots : "your licence's cap"}) and
        the mode here or later in Settings.
      </p>
      {err && <div style={note("err")}>{err}</div>}
      {data && data.strategies.length === 0 && <div style={note("warn")}>No strategies on your licence yet. Ask Anbu.</div>}
      {data && data.strategies.map((r) => (
        <StrategyRow key={`${r.id}:${r.mode}:${r.lots}`} row={r} isAdmin={status.is_admin} cap={data.max_lots} liveAllowed={data.live_allowed} onSaved={load} />
      ))}
      {missing.length > 0 && <div style={note("warn")}>Still to do before finishing: {missing.join(", ")}.</div>}
      {fin && !fin.busy && !fin.ok && <div style={note("err")}>{fin.error}</div>}
      <div style={{ marginTop: spacing.xl }}>
        <button type="button" style={btn()} disabled={missing.length > 0 || fin?.busy} onClick={finish}>Finish setup</button>
      </div>
    </>
  );
}

// ── UI_SAY_IT_20261225 ── (TD-356) the Trading switch is off in a new install: without this line Setup ended with "You're all set" and no trade ever opened
function TradingOffer({ on, setOn }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const turnOn = async () => {
    setBusy(true); setErr("");
    try { await setOn(true); } catch (e) { setErr(`Trading was not turned on. ${guardError(e)}`); }
    setBusy(false);
  };
  if (on !== false) return null;
  return (
    <div data-testid="setup-trading" style={{ ...box, border: `1px solid ${colors.warning}` }}>
      <div style={{ ...typography.headingMedium, color: colors.text.primary }}>Trading is still off</div>
      <p style={{ ...typography.bodyMedium, color: colors.text.secondary, margin: `${spacing.xs}px 0 ${spacing.md}px` }}>
        No live trade opens while it is off, and some strategies wait for it in PAPER too. PAPER never places real orders. You can pause trading at any time on Connections.
      </p>
      <button type="button" style={btn()} disabled={busy} onClick={turnOn}>{busy ? "Turning on…" : "Turn trading on"}</button>
      {err && <div style={note("err")}>{err}</div>}
    </div>
  );
}

function Done({ status, onClose }) {
  const { on, setOn } = useTradingSwitch();   // ── UI_SAY_IT_20261225 ──
  const s = status.steps || {};
  const [strats, setStrats] = useState(null);
  useEffect(() => { getSetupStrategies().then(setStrats).catch(() => setStrats(null)); }, []);
  const active = (strats?.strategies || []).filter((r) => r.mode !== "OFF");
  const by = (m) => active.filter((r) => r.mode === m).length;
  const stratLine = strats ? (active.length === 0 ? "None switched on yet: turn them on in Settings"
    : [by("PAPER") && `${by("PAPER")} in PAPER`, by("LIVE") && `${by("LIVE")} in LIVE`].filter(Boolean).join(", ")) : "";
  const rows = [
    ["Kite app", "Redirect URL and IP set", s.kite_app],
    ["Kite connected", status.kite?.api_key_hint || "", s.kite_keys],
    ["Logged in", loginLine(status.kite) || "Log in again each morning", s.kite_login],
    ...(status.is_admin ? [["Telegram", status.telegram?.configured ? status.telegram.chat_title : "Skipped: set it up later on Connections", s.telegram]] : []),
    ...(strats ? [["Strategies", stratLine, active.length > 0]] : []),
    ...(on ? [["Trading", "On", true]] : []),
  ];
  return (
    <>
      <h2 style={{ ...typography.displaySmall, color: colors.text.primary, margin: `${spacing.md}px 0` }}>{on === false ? "One switch left" : "You're all set ✓"}</h2>
      {rows.map(([t, sub, ok]) => (
        <div key={t} style={{ ...box, display: "flex", gap: spacing.md, alignItems: "center" }}>
          <span style={{ color: ok ? colors.success : colors.text.muted, fontSize: 20 }}>{ok ? "✓" : "–"}</span>
          <div><div style={{ ...typography.headingMedium, color: colors.text.primary }}>{t}</div>
            <div style={{ ...typography.bodySmall, color: colors.text.muted }}>{sub}</div></div>
        </div>
      ))}
      <TradingOffer on={on} setOn={setOn} />
      <p style={para}>Every morning: open the app and tap <b>Log in to Kite</b>.{status.is_vps ? " Your server does the rest, also when your phone is off." : ""}</p>
      <div style={{ marginTop: spacing.xl }}><button type="button" style={btn(on === false ? "secondary" : undefined)} onClick={onClose}>Go to Dashboard</button></div>
    </>
  );
}

/* ── the screen ── */
export default function Setup({ onLeave, onFinished }) {
  const [status, setStatus] = useState(null);
  const [err, setErr] = useState("");
  const [idx, setIdx] = useState(null);
  const [done, setDone] = useState(false);
  const refresh = useCallback(async () => {
    try { const s = await getSetupStatus(); setStatus(s); setErr(""); return s; }
    catch (e) { setErr(String(e.message || e)); return null; }
  }, []);
  useEffect(() => { refresh().then((s) => { if (s) setIdx(firstOpenStep(s, s.is_admin)); }); }, [refresh]);
  useEffect(() => { const f = () => refresh(); window.addEventListener("focus", f); return () => window.removeEventListener("focus", f); }, [refresh]);

  const leave = () => { if (onLeave) onLeave(); else window.location.hash = "#/"; };
  if (!status || idx == null) {
    return <div style={{ padding: spacing.xl, color: colors.text.secondary }}>{err ? `Setup could not load: ${err}` : "Loading setup…"}</div>;
  }
  const steps = stepsFor(status.is_admin);
  const step = steps[idx];
  const next = () => { refresh(); setIdx((i) => Math.min(i + 1, steps.length - 1)); };
  const body = done ? <Done status={status} onClose={() => (onFinished ? onFinished() : leave())} />
    : step.key === "kite_app" ? <StepKiteApp status={status} onDone={async () => { await setupKiteApp(); next(); }} />
    : step.key === "kite_keys" ? <StepKiteKeys status={status} onDone={next} />
    : step.key === "kite_login" ? <StepKiteLogin status={status} refresh={refresh} onDone={next} />
    : step.key === "telegram" ? <StepTelegram status={status} refresh={refresh} onDone={next} />
    : <StepStrategies status={status} onFinish={async () => { await refresh(); setDone(true); }} />;

  return (
    <div style={{ maxWidth: 520, margin: "0 auto", padding: `${spacing.lg}px ${spacing.lg}px 120px` }} data-testid="setup-screen">
      <style>{`[data-testid="setup-screen"] button:disabled { opacity: .45; cursor: default; }`}</style>
      <div style={{ display: "flex", alignItems: "baseline", gap: spacing.sm }}>   {/* ── UI_FIT_20261225 ── "Setup" stood on the right, under the phone's bell */}
        <span style={{ ...typography.headingLarge, color: colors.text.primary }}>Scalp Terminal</span>
        <span style={{ ...typography.bodyMedium, color: colors.text.muted }}>{done ? "Setup complete" : "Setup"}</span>
      </div>
      <div style={{ display: "flex", gap: 6, margin: `${spacing.lg}px 0` }} aria-hidden="true">
        {steps.map((s, i) => (
          <button key={s.key} type="button" onClick={() => !done && setIdx(i)} title={s.title}
            style={{ flex: 1, height: 5, border: "none", borderRadius: 3, padding: 0, cursor: done ? "default" : "pointer",
              background: done || status.steps?.[s.key] ? colors.success : i === idx ? colors.primary : colors.border.medium }} />
        ))}
      </div>
      {!done && (
        <h2 style={{ ...typography.displaySmall, color: colors.text.primary, margin: 0 }}>
          {idx + 1} · {step.title}{step.optional && <span style={{ ...typography.label, marginLeft: spacing.sm, color: colors.text.muted }}>Optional</span>}
        </h2>
      )}
      {body}
      {!done && (
        <div style={{ display: "flex", justifyContent: "space-between", marginTop: spacing.lg }}>
          <button type="button" style={{ ...btn("secondary"), width: "auto", background: "transparent", color: colors.text.secondary }}
            disabled={idx === 0} onClick={() => setIdx((i) => Math.max(0, i - 1))}>‹ Back</button>
          <button type="button" style={{ ...btn("secondary"), width: "auto", background: "transparent", color: colors.text.secondary }}
            onClick={leave}>{status.needed ? "Finish later" : "Close"}</button>
        </div>
      )}
    </div>
  );
}
