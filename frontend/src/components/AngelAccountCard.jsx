// frontend/src/components/AngelAccountCard.jsx
// ============================================================
// ACC2 BEGIN — Account 2 (Angel One) card for Connections page
//
// Self-contained: fetches /api/acc2/status on mount, saves
// credentials, and exposes the D3 "Force Login" button. Mounted
// from Connections.jsx with a one-line patch (see ACC2 W1
// integration notes). Visible to ALL users (D6).
// ── UI_SAY_IT_20261225 ── (TD-356) the same words as Zerodha (signed in / signed out / not set up), answers in plain
// sentences with a colour that goes by the answer (was: by the word "connected" in the text, so a refused login was green)
// ============================================================

import { useEffect, useState } from "react";
import { getApiBase } from "../api/base";
import { colors } from "../tokens";
import { fmtWhen } from "./kit/format";
import { Button } from "./kit/ui";
import ConnRow, { ConnButtons, ConnField, ConnHint } from "./ConnRow";   // ── UI_ONE_LOOK_20261225 ── (TD-360) one row like every other connection

export default function AngelAccountCard() {
  const [status, setStatus] = useState(null);
  const [creds, setCreds] = useState({
    api_key: "", client_code: "", pin: "", totp_secret: "",
  });
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);   // { ok, text }
  const bad = (e) => setMsg({ ok: false, text: e?.controlRefused ? e.message : "The app did not answer. Try again." });

  async function refresh() {
    try {
      const r = await fetch(`${getApiBase()}/api/acc2/status`);
      if (r.ok) setStatus(await r.json());
    } catch { /* backend not up yet */ }
  }

  useEffect(() => { refresh(); }, []);
  // ── ANGEL_SLOW_20261229 ── the first login of the day is still going on: ask again until it has ended
  useEffect(() => {
    if (!status?.waiting) return undefined;
    const t = setTimeout(refresh, 3000);
    return () => clearTimeout(t);
  }, [status]);

  async function saveCreds() {
    setBusy(true); setMsg(null);
    try {
      const r = await fetch(`${getApiBase()}/api/acc2/credentials`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(creds),
      });
      const j = await r.json();
      if (!r.ok) { setMsg({ ok: false, text: `Not saved. ${typeof j?.detail === "string" ? j.detail : "Try again."}` }); return; }
      setMsg(j.connected
        ? { ok: true, text: "Saved. Angel One is signed in." }
        : { ok: false, text: `Saved, but Angel One did not accept the login: ${j.last_error || "check what you typed"}` });
      setEditing(false);
      setCreds({ api_key: "", client_code: "", pin: "", totp_secret: "" });
      refresh();
    } catch (e) {
      bad(e);
    } finally { setBusy(false); }
  }

  async function forceLogin() {
    setBusy(true); setMsg(null);
    try {
      const r = await fetch(`${getApiBase()}/api/acc2/force-login`, {
        method: "POST",
      });
      const j = await r.json();
      setMsg(j.connected
        ? { ok: true, text: "Angel One is signed in." }
        : { ok: false, text: `Angel One did not accept the login: ${j.last_error || "it gave no reason"}` });
      refresh();
    } catch (e) {
      bad(e);
    } finally { setBusy(false); }
  }

  const connected = !!status?.connected;
  const configured = !!status?.configured;
  const waiting = configured && !!status?.waiting;

  const form = editing;
  const set = (k) => (v) => setCreds({ ...creds, [k]: v });
  // ── UI_ONE_LOOK_20261225 ── (TD-360, finding 23) not used = grey, one button
  return (
    <ConnRow name="Angel One" what="A second account for live orders, if you want one."
      tone={connected ? "on" : waiting ? "off" : configured ? "you" : "off"} state={connected ? "Signed in" : waiting ? "Not known yet" : configured ? "Signed out" : status ? "Not used" : "Not known yet"}
      detail={!configured ? null : [status?.client_code ? `Client ${status.client_code}` : null, status?.last_login ? `last login ${fmtWhen(status.last_login)}` : null, !connected ? status?.last_error : null].filter(Boolean).join(" · ")}
      action={form ? null : !configured ? "Set up" : busy ? "Logging in…" : connected ? "Log in again" : "Log in"} kind={configured && !connected ? "primary" : "quiet"} busy={busy && !form}
      onAction={configured ? forceLogin : () => setEditing(true)} more={configured && !form ? "Change the keys" : null} onMore={() => setEditing(true)} open={form || !!msg}>
      {form ? (
        <>
          <ConnHint>Register the address of this computer as the static IP of your SmartAPI app at Angel One. The keys are kept on this computer only.</ConnHint>
          <ConnField label="SmartAPI key" value={creds.api_key} onChange={set("api_key")} />
          <ConnField label="Client code" value={creds.client_code} onChange={set("client_code")} />
          <ConnField label="PIN" type="password" value={creds.pin} onChange={set("pin")} />
          <ConnField label="TOTP secret" type="password" value={creds.totp_secret} onChange={set("totp_secret")} hint="The long text behind the QR code of the login codes, not the six digits." />
          <ConnButtons>
            <Button kind="primary" busy={busy} onClick={saveCreds}>{busy ? "Saving…" : "Save and log in"}</Button>
            <Button disabled={busy} onClick={() => setEditing(false)}>Cancel</Button>
          </ConnButtons>
        </>
      ) : null}
      {msg ? <div style={{ fontSize: 13, marginTop: form ? 10 : 0, color: msg.ok ? colors.success : colors.warning }}>{msg.text}</div> : null}
    </ConnRow>
  );
}
// ACC2 END