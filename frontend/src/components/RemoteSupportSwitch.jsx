// frontend/src/components/RemoteSupportSwitch.jsx — ── SUPPORT_DOOR_20261214 ── (TD-176 piece 5)
//
// Connections → "Remote support": lets a Fleet Monitor admin read this
// machine's logs and settings, change lots / mode and restart the app through
// the support door (app/monitor/support.py). On by default; the user can turn
// it off here, and the portal shows that it is off. Every remote action is
// audited and shown in the app's banner.
import { useEffect, useState } from "react";
import { getApiBase } from "../api/base";
import ConnRow from "./ConnRow";   // ── UI_ONE_LOOK_20261225 ── (TD-360)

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
    <ConnRow name="Remote support" tone={enabled ? "on" : "off"} state={enabled ? "On" : "Off"} action={enabled ? "Turn off" : "Turn on"} busy={busy} onAction={toggle}
      what={enabled ? "Fleet Monitor admins can read logs and settings, change lots or mode, and restart the app." : "Support cannot read or change anything on this machine."} />
  );
}
