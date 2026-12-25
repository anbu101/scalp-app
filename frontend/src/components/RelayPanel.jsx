/**
 * RelayPanel.jsx — src/components/RelayPanel.jsx
 *
 * "Static IP (Order Relay)" section for the Connections page.
 * Handles OCI relay deployment, status display, and disable.
 *
 * Drop this into Connections.jsx alongside the Zerodha and Telegram panels.
 */

import { useEffect, useRef, useState } from "react";
import { guardError } from "../api";   // ── UI_ONE_LOOK_20261225 ──
import { getApiBase } from "../api/base";
import { colors } from "../tokens";   // ── THEME_PHASE2A_20260831 ── replaces the local palette
import { useToast } from "./ToastNotifications";   // ── UI_SAY_IT_20261225 ── (TD-356) the Mac app shows no browser pop-ups and answers their questions with "no"
import { Button, useAsk } from "./kit/ui";         // ── UI_SAY_IT_20261225 ──
import ConnRow, { ConnButtons, ConnField, ConnHint } from "./ConnRow";   // ── UI_ONE_LOOK_20261225 ── (TD-360, finding 23)

const spacing = { xs: 4, sm: 8, md: 12, lg: 16, xl: 20, xxl: 28 };

// ── Step indicator ────────────────────────────────────────────────

function ProgressLog({ steps }) {
  const bottomRef = useRef(null);
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [steps]);

  if (!steps.length) return null;

  return (
    <div style={{
      marginTop: spacing.md,
      padding: spacing.md,
      background: colors.bg.primary,
      border: `1px solid ${colors.border.dark}`,
      borderRadius: 6,
      maxHeight: 180,
      overflowY: "auto",
      fontFamily: "monospace",
      fontSize: 11,
    }}>
      {steps.map((s, i) => (
        <div key={i} style={{
          color: s.type === "error" ? colors.danger
               : s.type === "success" ? colors.success
               : colors.text.secondary,
          marginBottom: 2,
          display: "flex", gap: 8,
        }}>
          <span style={{ color: colors.text.muted, flexShrink: 0 }}>
            {s.type === "success" ? "✓" : s.type === "error" ? "✗" : "›"}
          </span>
          {s.message}
        </div>
      ))}
      <div ref={bottomRef} />
    </div>
  );
}

// ── Main component ────────────────────────────────────────────────

export default function RelayPanel() {
  const [status, setStatus]         = useState(null);   // relay status from backend
  const [loading, setLoading]       = useState(true);
  const [showForm, setShowForm]     = useState(false);
  const [deploying, setDeploying]   = useState(false);
  const [steps, setSteps]           = useState([]);
  const toast = useToast();             // ── UI_SAY_IT_20261225 ──
  const { ask, dialog } = useAsk();     // ── UI_SAY_IT_20261225 ──
  const missing = (text) => toast.warning("Not set up yet", text);

  // Form state
  // PRIMARY
  const [host1, setHost1] = useState("");
  const [sshKey1, setSshKey1] = useState("");
  const [instanceId1, setInstanceId1] = useState("");

  // SECONDARY
  const [host2, setHost2] = useState("");
  const [sshKey2, setSshKey2] = useState("");
  const [instanceId2, setInstanceId2] = useState("");

  // COMMON
  const [sshUser1, setSshUser1] = useState("");
  const [sshUser2, setSshUser2] = useState("");

  // ── Load status on mount and every 30s ─────────────────────────
  useEffect(() => {
    loadStatus();
    const t = setInterval(loadStatus, 60000);
    return () => clearInterval(t);
  }, []);

  async function loadStatus() {
    try {
      const res = await fetch(`${getApiBase()}/api/relay/status`);
      const data = await res.json();
      setStatus(data);
    } catch {
      setStatus({ configured: false, active: false });
    } finally {
      setLoading(false);
    }
  }

  // ── Deploy ──────────────────────────────────────────────────────
  async function handleDeploy() {
    if (!host1.trim() || !sshKey1.trim()) {
      missing("Fill in the IP address and the SSH key of the first relay.");
      return;
    }

    const hasSecondary = host2.trim() && sshKey2.trim();

    if (host2.trim() || sshKey2.trim()) {
      if (!hasSecondary) {
        missing("Fill in both the IP address and the SSH key of the second relay, or leave both empty.");
        return;
      }
    }

    if (!sshUser1.trim()) {
      missing("Fill in the SSH user name of the first relay.");
      return;
    }

    if (hasSecondary && !sshUser2.trim()) {
      missing("Fill in the SSH user name of the second relay.");
      return;
    }

    setDeploying(true);

    const initialSteps = [
      { type: "info", message: `Connecting to ${host1} (primary)...` }
    ];

    if (hasSecondary) {
      initialSteps.push({
        type: "info",
        message: `Connecting to ${host2} (secondary)...`
      });
    }

    setSteps(initialSteps);

    try {
      const res = await fetch(`${getApiBase()}/api/relay/deploy`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          relays: [
            {
              host: host1.trim(),
              ssh_username: sshUser1.trim(),
              ssh_private_key: sshKey1.trim(),
              instance_id: instanceId1?.trim() || "",
            },
            ...(hasSecondary ? [{
              host: host2.trim(),
              ssh_username: sshUser2.trim(),
              ssh_private_key: sshKey2.trim(),
              instance_id: instanceId2?.trim() || "",
            }] : [])
          ]
        }),
      });

      if (!res.body) {
        throw new Error("Streaming not supported or response body missing");
      }

      // Stream newline-delimited JSON progress
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop(); // keep incomplete line

        for (const line of lines) {
          if (!line.trim()) continue;
          try {
            const event = JSON.parse(line);
            if (event.type === "progress") {
              setSteps(prev => [...prev, { type: "info", message: event.message }]);
            } else if (event.type === "result") {
              setSteps(prev => [...prev, {
                type: event.success ? "success" : "error",
                message: event.message,
              }]);
              if (event.success) {
                setTimeout(() => {
                  setShowForm(false);
                  loadStatus();
                }, 1500);
              }
            }
          } catch { /* malformed line */ }
        }
      }
    } catch (e) {
      setSteps(prev => [...prev, { type: "error", message: `Request failed: ${e.message}` }]);
    } finally {
      setDeploying(false);
    }
  }

  // ── Disable ─────────────────────────────────────────────────────
  async function handleDisable() {
    if (!(await ask({ title: "Turn the order relay off?", text: "Orders then go out from this computer. Zerodha refuses them unless this computer's own address is the static IP you gave Zerodha.", buttons: [["Turn it off", "off", "danger"]] }))) return;
    try {
      const r = await fetch(`${getApiBase()}/api/relay/disable`, { method: "POST" });
      if (!r.ok) throw new Error(await r.text());
      toast.success("The order relay is off");
    } catch (e) { if (!e?.controlRefused) toast.error("The order relay is still on", guardError(e), { duration: 0 }); }   // a refusal has its own pop-up
    await loadStatus();
  }

  // ── Render ───────────────────────────────────────────────────────

  const isActive     = status?.active;
  const isConfigured = status?.configured;
  const isOff        = isConfigured && !isActive && !status.relays;   // the answer names the servers only while the relay is switched on
  const field = (label, value, onChange, more = {}) => <ConnField label={label} value={value} onChange={onChange} disabled={deploying} {...more} />;
  const head = { margin: "0 0 10px", fontSize: 14, fontWeight: 600, color: colors.text.primary };

  // ── UI_ONE_LOOK_20261225 ── (TD-360, finding 23) the rule has been in force since April 2026: said as it is today, and "not used" is grey, not red
  return (<>
    <ConnRow name="Fixed address for orders (order relay)" what="Zerodha takes orders only from the address registered in your Kite app. If yours changes, orders can go out through a small server with a fixed one."
      tone={isActive ? "on" : isConfigured && !isOff ? "you" : "off"} state={loading ? "Reading…" : isActive ? "On" : isOff ? "Off" : isConfigured ? "Not answering" : "Not used"}
      detail={isActive ? (status.relays || []).map((r) => `${r.host}${r.active ? "" : " (not answering)"}`).join(", ") : isOff ? "Orders go out from this computer." : isConfigured ? "Orders that go through it cannot be sent." : null}
      action={showForm || loading ? null : isConfigured || isActive ? "Change" : "Set up"} onAction={() => { setShowForm(true); setSteps([]); }}
      more={isActive && !showForm ? "Turn it off" : null} onMore={handleDisable} open={showForm}>
      {showForm ? (
        <>
          <ConnHint>You need a small Linux server with a fixed address and an SSH key for it; a free Oracle Cloud server is enough. Scalp sets it up. Register its address in your Kite app afterwards.</ConnHint>
          <h3 style={head}>Server</h3>
          {field("Address (IP)", host1, setHost1)}
          {field("SSH user name", sshUser1, setSshUser1, { placeholder: "opc or root" })}
          {field("SSH private key", sshKey1, setSshKey1, { rows: 4 })}
          {field("Oracle instance ID (optional)", instanceId1, setInstanceId1)}
          <h3 style={{ ...head, marginTop: 18 }}>Second server, if you want a spare (optional)</h3>
          {field("Address (IP)", host2, setHost2)}
          {field("SSH user name", sshUser2, setSshUser2, { placeholder: "opc or root" })}
          {field("SSH private key", sshKey2, setSshKey2, { rows: 4 })}
          {field("Oracle instance ID (optional)", instanceId2, setInstanceId2)}
          <ProgressLog steps={steps} />
          {deploying ? <ConnHint style={{ marginTop: 10 }}>This takes about 60 to 90 seconds. Keep this window open.</ConnHint> : null}
          <div style={{ marginTop: 12 }}>
            <ConnButtons>
              <Button kind="primary" busy={deploying} disabled={!host1.trim() || !sshKey1.trim() || !sshUser1.trim()} onClick={handleDeploy}>{deploying ? "Setting it up…" : "Set it up"}</Button>
              <Button disabled={deploying} onClick={() => { setShowForm(false); setSteps([]); }}>Cancel</Button>
            </ConnButtons>
          </div>
        </>
      ) : null}
    </ConnRow>
    {dialog}
  </>);
}
