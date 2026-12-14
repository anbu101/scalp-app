// frontend/src/components/RemoteSupportSwitch.jsx — ── SUPPORT_DOOR_20261214 ── (TD-176 piece 5)
//
// Connections → "Remote support": lets a Fleet Monitor admin read this
// machine's logs and settings, change lots / mode and restart the app through
// the support door (app/monitor/support.py). On by default; the user can turn
// it off here, and the portal shows that it is off. Every remote action is
// audited and shown in the app's banner.
import { useEffect, useState } from "react";
import { colors } from "../tokens";
import { getApiBase } from "../api/base";

export default function RemoteSupportSwitch() {
  const [enabled, setEnabled] = useState(null);   // null = not loaded
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    fetch(`${getApiBase()}/api/support/status`, { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => { if (j) setEnabled(!!j.enabled); })
      .catch(() => {});
  }, []);

  if (enabled === null) return null;

  const toggle = () => {
    setBusy(true);
    fetch(`${getApiBase()}/api/support/enabled`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: !enabled }),
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => { if (j && j.ok) setEnabled(!!j.enabled); })
      .catch(() => {})
      .then(() => setBusy(false));
  };

  return (
    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12,
                  padding: "8px 12px", background: colors.bg.input, borderRadius: 6, marginTop: 8 }}>
      <div>
        <div style={{ fontSize: 11, color: colors.text.muted, marginBottom: 2 }}>Remote support</div>
        <div style={{ fontSize: 13, fontWeight: 600, color: enabled ? colors.success : colors.text.secondary }}>
          {enabled ? "ON" : "OFF"}
          <span style={{ fontWeight: 400, color: colors.text.secondary, marginLeft: 8 }}>
            {enabled ? "Fleet Monitor admins can read logs and settings, change lots or mode, and restart the app."
                     : "Support cannot read or change anything on this machine."}
          </span>
        </div>
      </div>
      <button onClick={toggle} disabled={busy} style={{
        padding: "6px 14px", borderRadius: 6, border: `1px solid ${colors.border.medium}`, background: "transparent",
        color: colors.text.primary, fontSize: 12, fontWeight: 600, cursor: busy ? "wait" : "pointer", minHeight: 32,
      }}>{enabled ? "Turn off" : "Turn on"}</button>
    </div>
  );
}
