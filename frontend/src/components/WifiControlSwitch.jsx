// frontend/src/components/WifiControlSwitch.jsx — ── LOCAL_API_GUARD_20261224 ── (DEF-252)
//
// Connections → "Allow control from other devices on my Wi-Fi". OFF by default: another device on the same network can
// look at Scalp but not change anything. This computer and Tailscale are always allowed. Only the computer that runs
// Scalp can change it (the server refuses anyone else); other devices see the state and where to change it. Not shown
// on a VPS. Same look as "Remote support" beside it.
import { useEffect, useState } from "react";
import { getApiBase } from "../api/base";
import ConnRow from "./ConnRow";   // ── UI_ONE_LOOK_20261225 ── (TD-360)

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
    <ConnRow name="Allow control from other devices on my Wi-Fi" tone={on ? "you" : "off"} state={on ? "On" : "Off"} action={st.can_change ? (on ? "Turn off" : "Turn on") : null} busy={busy} onAction={toggle}
      what={(on ? "Any device on this network can change settings, trade modes and lots." : "Other devices on this network can look but not change anything. This computer and Tailscale always can.")
        + (st.can_change ? "" : " Change this on the computer that runs Scalp.")} />
  );
}
