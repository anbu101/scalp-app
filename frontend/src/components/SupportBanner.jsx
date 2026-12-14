// frontend/src/components/SupportBanner.jsx — ── SUPPORT_DOOR_20261214 ── (TD-176 piece 5)
//
// "Settings changed by support (anbu) at 10:32": the notices the backend keeps
// when a portal admin changes a setting or restarts the app through the support
// door (app/monitor/support.py). Polled every 30 s; one line per notice, newest
// first; Dismiss clears them. Nothing is shown when there is no notice.
import { useEffect, useState } from "react";
import { getApiBase } from "../api/base";

const POLL_MS = 30 * 1000;

function when(ts) {
  try {
    const d = new Date(ts * 1000);
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  } catch (e) {
    return "";
  }
}

export default function SupportBanner() {
  const [notices, setNotices] = useState([]);

  useEffect(() => {
    let alive = true;
    const load = () =>
      fetch(`${getApiBase()}/api/support/status`, { cache: "no-store" })
        .then((r) => (r.ok ? r.json() : null))
        .then((j) => { if (alive && j) setNotices(Array.isArray(j.notices) ? j.notices : []); })
        .catch(() => {});
    load();
    const t = setInterval(load, POLL_MS);
    return () => { alive = false; clearInterval(t); };
  }, []);

  if (!notices.length) return null;

  const dismiss = () =>
    fetch(`${getApiBase()}/api/support/notices/dismiss`, { method: "POST" })
      .then(() => setNotices([]))
      .catch(() => setNotices([]));

  const latest = notices.slice().reverse().slice(0, 3);
  return (
    <div style={{
      background: "var(--c-warning-bg)", color: "var(--c-warning)", borderBottom: "1px solid var(--c-warning)",
      padding: "8px 12px", fontSize: 13, fontWeight: 500, display: "flex", gap: 12, alignItems: "flex-start",
      justifyContent: "center", flexWrap: "wrap",
    }}>
      <div style={{ textAlign: "left" }}>
        {latest.map((n, i) => (
          <div key={i}>🛠 Changed by support ({n.by}) at {when(n.ts)}: {n.text}</div>
        ))}
        {notices.length > latest.length && <div style={{ opacity: 0.8 }}>…and {notices.length - latest.length} more</div>}
      </div>
      <button onClick={dismiss} style={{
        border: "1px solid var(--c-warning)", background: "transparent", color: "inherit", borderRadius: 6,
        padding: "2px 10px", cursor: "pointer", fontSize: 12, fontWeight: 600,
      }}>Dismiss</button>
    </div>
  );
}
