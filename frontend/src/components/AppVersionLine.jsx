// frontend/src/components/AppVersionLine.jsx — ── UI_FIT_20261225 ── (TD-357)
// The app version at the end of the App settings. The bottom bar shows it too, but not in a narrow window and not on the phone.
import React, { useEffect, useState } from "react";
import { getVersion } from "@tauri-apps/api/app";
import { getSystemVersion } from "../api";
import { colors } from "../tokens";
import { resolveAppVersion } from "../utils/appVersion";

export default function AppVersionLine({ style }) {
  const [v, setV] = useState(null);
  useEffect(() => {
    let on = true;
    resolveAppVersion(getVersion, getSystemVersion).then((x) => { if (on) setV(x); });
    return () => { on = false; };
  }, []);
  return v ? <div data-testid="app-version" style={{ fontSize: 13, color: colors.text.secondary, ...style }}>Scalp Terminal v{v}</div> : null;
}
