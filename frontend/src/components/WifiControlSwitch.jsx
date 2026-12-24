// frontend/src/components/WifiControlSwitch.jsx — ── LOCAL_API_GUARD_20261224 ── (DEF-252)
//
// Connections → "Allow control from other devices on my Wi-Fi". OFF by default: another device on the same network can
// look at Scalp but not change anything. This computer and Tailscale are always allowed. Only the computer that runs
// Scalp can change it (the server refuses anyone else); other devices see the state and where to change it. Not shown
// on a VPS. Same look as "Remote support" beside it.
import { useEffect, useState } from "react";
import { colors } from "../tokens";
import { getApiBase } from "../api/base";

export default function WifiControlSwitch() {
  const [st, setSt] = useState(null);   // null = not loaded
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    fetch(`${getApiBase()}/api/local-access/status`, { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => { if (j) setSt(j); })
      .catch(() => {});
  }, []);

  if (!st || !st.applies) return null;
  const on = !!st.allow_wifi;

  const toggle = () => {
    setBusy(true);
    fetch(`${getApiBase()}/api/local-access/wifi`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ allow: !on }),
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((j) => { if (j && j.ok) setSt({ ...st, allow_wifi: !!j.allow_wifi }); })
      .catch(() => {})
      .then(() => setBusy(false));
  };

  return (
    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12,
                  padding: "8px 12px", background: colors.bg.input, borderRadius: 6, marginTop: 8 }}>
      <div>
        <div style={{ fontSize: 11, color: colors.text.muted, marginBottom: 2 }}>Allow control from other devices on my Wi-Fi</div>
        <div style={{ fontSize: 13, fontWeight: 600, color: on ? colors.warning : colors.text.secondary }}>
          {on ? "ON" : "OFF"}
          <span style={{ fontWeight: 400, color: colors.text.secondary, marginLeft: 8 }}>
            {on ? "Any device on this network can change settings, trade modes and lots."
                : "Other devices on this network can look but not change anything. This computer and Tailscale always can."}
            {st.can_change ? "" : " Change this on the computer that runs Scalp."}
          </span>
        </div>
      </div>
      {st.can_change && (
        <button onClick={toggle} disabled={busy} style={{
          padding: "6px 14px", borderRadius: 6, border: `1px solid ${colors.border.medium}`, background: "transparent",
          color: colors.text.primary, fontSize: 12, fontWeight: 600, cursor: busy ? "wait" : "pointer", minHeight: 32,
        }}>{on ? "Turn off" : "Turn on"}</button>
      )}
    </div>
  );
}
