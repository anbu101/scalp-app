// frontend/src/components/ReloadNotice.jsx — ── UI_CHECK_20261228 ── (TD-393, DEF-356)
// A page left open in a browser (a phone, a server's page) keeps running the version it was opened with after Scalp is updated.
// It says so and offers a button; it never reloads by itself, because Settings may hold something that is not saved.
// The desktop app restarts with its update and needs none of this.
import { useEffect, useState } from "react";
import { getSystemVersion } from "../api";
import { useIsMobile } from "../hooks/useIsMobile";
import { Notice } from "./kit/ui";

const EVERY_MS = 5 * 60 * 1000;
let opened = null;   // the version this page was opened with; outlives a remount

export default function ReloadNotice() {
  const [now, setNow] = useState(null);
  const compact = useIsMobile();
  useEffect(() => {
    if (window.__TAURI__) return undefined;
    let alive = true;
    const look = async () => {
      if (document.hidden && opened) return;   // ── UI_CHECK2_20261228 ── (DEF-376) the first look also in a tab opened behind others: later it may be too late
      try {
        const v = (await getSystemVersion())?.current_version;
        if (!v || !alive) return;
        opened = opened || v;
        setNow(v);
      } catch { /* the server is restarting: asked again later */ }
    };
    look();
    const t = setInterval(look, EVERY_MS);
    document.addEventListener("visibilitychange", look);
    return () => { alive = false; clearInterval(t); document.removeEventListener("visibilitychange", look); };
  }, []);
  if (!now || now === opened) return null;
  return <Notice data-testid="reload-notice" tone="info" compact={compact} title={`Scalp was updated to v${String(now).replace(/^v/, "")}.`} text="This page still shows the version before it."
    action="Reload the page" onAction={() => window.location.reload()} style={{ margin: compact ? "10px 12px" : "10px 16px" }} />;
}
