/**
 * NotificationCenter — src/components/NotificationCenter.jsx
 *
 * A bell icon with an unread badge for the top bar (place next to the
 * "TODAY P&L / balance" cluster). Clicking it opens a dropdown listing recent
 * operational alerts (the "needs attention" events: rejected/dead entries,
 * partial fills, GTT failures, fill timeouts) pushed via the in-app event
 * feed and collected by NotificationProvider.
 *
 * Data source: useNotifications() from ../context/NotificationProvider
 *   { items, unreadCount, markAllRead, markRead, clearAll, loaded, cleared, note }
 * ── UI_SAY_IT_20261225 ── (TD-356) the list is today's, also after a reload: time, plain sentence, one button where
 * something can be done. An admin sees the app's own raw text below it, small.
 *
 * Trade entries/exits are NOT shown here (they have their own toast/audio);
 * only ALERT-class events land in this center.
 *
 * Usage (in the top bar):
 *   import NotificationCenter from "./components/NotificationCenter";
 *   ...
 *   <NotificationCenter />
 *
 * It is self-contained (own styles, click-outside to close) and renders
 * nothing intrusive when there are no notifications — just a quiet bell.
 */

import { useState, useRef, useEffect, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { strategyOf, useNotifications } from "../context/NotificationProvider";
import { useHealth } from "../context/HealthContext";
import { OPEN_BELL } from "../context/alertRules";
import { useIsMobile } from "../hooks/useIsMobile";
import { colors as T } from "../tokens";   // ── THEME_PHASE2A_20260831 ──
import { openZerodhaLogin, prepareZerodhaLogin } from "./kit/brokerLogin";
import { fmtWhen, fmtTime } from "./kit/format";
import { Button, ModeTag } from "./kit/ui";
import { useToast } from "./ToastNotifications";

/* ── tokens ── THEME_PHASE2A_20260831: derived from the shared theme tokens so the
   panel follows <html data-theme>. Key names kept for the 40-odd call sites. */
const C = {
  panel:   T.bg.secondary,
  card:    T.bg.tertiary,
  border:  T.border.dark,
  text:    T.text.primary,
  sentence: T.text.secondary,   // ── UI_SAY_IT_20261225 ──
  muted:   T.text.tertiary,
  faint:   T.text.muted,
  error:   T.danger,
  errorBg: T.dangerBg,
  warn:    T.warning,
  warnBg:  T.warningBg,
  info:    T.primary,
  infoBg:  T.primaryBg,
};

const SEV = {
  error:   { color: C.error, bg: C.errorBg, icon: "✕", label: "Critical" },
  warning: { color: C.warn,  bg: C.warnBg,  icon: "⚠", label: "Warning" },
  info:    { color: C.info,  bg: C.infoBg,  icon: "ℹ", label: "Info" },
};
function sev(s) { return SEV[(s || "warning").toLowerCase()] || SEV.warning; }

/* ── UI_SAY_IT_20261225 ── (TD-356) "Open VET V1": the strategy's card on the Dashboard, opened as if it had been pressed.
   The Dashboard keeps its choice in this browser; when it is open already, or still loading, it is told. */
function openStrategy(id, navigate) {
  try { localStorage.setItem("scalp.strategyHost.focusId", id); } catch { /* the event below does it */ }
  navigate("/");
  let n = 0;
  const t = setInterval(() => {   // StrategyHost takes the event (preventDefault) as soon as it is there, on every Dashboard layout
    const heard = !window.dispatchEvent(new CustomEvent("scalp:open-strategy", { detail: id, cancelable: true }));
    if (heard || ++n > 50) clearInterval(t);
  }, 100);
}

export default function NotificationCenter() {
  const { items, unreadCount, markAllRead, markRead, clearAll, loaded, cleared, note } = useNotifications();
  const [open, setOpen] = useState(false);
  const wrapRef = useRef(null);
  // ── UI_SAY_IT_20261225 ── (TD-356)
  const toast = useToast();
  const navigate = useNavigate();
  const phone = useIsMobile();
  const { zerodhaConnected } = useHealth();
  const [fresh, setFresh] = useState([]);   // unread when the list was opened: they stay marked while it is open

  // Close on click-outside.
  useEffect(() => {
    if (!open) return;
    function onDoc(e) {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false);
    }
    document.addEventListener("mousedown", onDoc);
    return () => document.removeEventListener("mousedown", onDoc);
  }, [open]);

  // ── UI_SAY_IT_20261225 ── (TD-356)
  const show = useCallback(() => {
    setFresh(items.filter((n) => !n.read).map((n) => n.id));
    setOpen(true);
    markAllRead();          // Opening marks everything read (the user is now looking at them).
    toast.bellOpened();     // … and their pop-ups go: they would lie over the list
  }, [items, markAllRead, toast]);
  const toggle = () => (open ? setOpen(false) : show());
  useEffect(() => {         // "2 more in the bell" under the pop-ups
    const onAsk = (e) => { e.preventDefault(); if (phone) window.scrollTo(0, 0); show(); };
    window.addEventListener(OPEN_BELL, onAsk);
    return () => window.removeEventListener(OPEN_BELL, onAsk);
  }, [show, phone]);

  // one button where something can be done; a login only while it is still needed
  const canLogin = open && !zerodhaConnected && items.some((n) => n.action?.do === "login");
  useEffect(() => { if (canLogin) prepareZerodhaLogin(); }, [canLogin]);
  const act = async (a) => {
    setOpen(false);
    if (a.do === "login") { const text = await openZerodhaLogin(); if (text) toast.error("Not logged in", text, { duration: 0 }); }
    else if (a.do === "strategy") openStrategy(a.id || strategyOf(a.name), navigate);
    else navigate(a.do === "settings" ? "/settings" : "/connections");
  };
  const offered = (a) => a && (a.do !== "login" || !zerodhaConnected);

  const hasError = items.some((n) => !n.read && (n.severity || "").toLowerCase() === "error");
  const badgeColor = hasError ? C.error : C.warn;

  return (
    <div ref={wrapRef} style={{ position: "relative", display: "inline-block" }}>
      {/* Bell button */}
      <button
        onClick={toggle}
        title="Notifications"
        style={{
          position: "relative",
          width: 38,
          height: 38,
          borderRadius: 9,
          background: open ? C.card : "transparent",
          border: `1px solid ${open ? C.border : "transparent"}`,
          color: unreadCount > 0 ? C.text : C.muted,
          cursor: "pointer",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          fontSize: 18,
          transition: "background 0.15s, border-color 0.15s, color 0.15s",
        }}
        onMouseEnter={(e) => { e.currentTarget.style.color = C.text; }}
        onMouseLeave={(e) => { if (!open) e.currentTarget.style.color = unreadCount > 0 ? C.text : C.muted; }}
      >
        <span aria-hidden>🔔</span>
        {unreadCount > 0 && (
          <span
            style={{
              position: "absolute",
              top: 3,
              right: 3,
              minWidth: 16,
              height: 16,
              padding: "0 4px",
              borderRadius: 8,
              background: badgeColor,
              color: hasError ? "#fff" : "var(--c-on-warning)",
              fontSize: 10,
              fontWeight: 700,
              lineHeight: "16px",
              textAlign: "center",
              boxShadow: `0 0 0 2px ${C.panel}`,
            }}
          >
            {unreadCount > 99 ? "99+" : unreadCount}
          </span>
        )}
      </button>

      {/* Dropdown */}
      {open && (
        <div data-testid="bell-panel"   /* ── CAR_SCREEN_20261223 ── sized for a car display in index.css */
          style={{
            position: "absolute",
            top: 46,
            right: 0,
            width: 380,
            maxWidth: "92vw",
            background: C.panel,
            border: `1px solid ${C.border}`,
            borderRadius: 12,
            boxShadow: "0 12px 40px var(--c-shadow)",
            zIndex: 9000,
            overflow: "hidden",
          }}
        >
          {/* Header */}
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              padding: "12px 14px",
              borderBottom: `1px solid ${C.border}`,
            }}
          >
            <span style={{ fontSize: 13, fontWeight: 700, color: C.text, letterSpacing: "0.3px" }}>
              Alerts today
            </span>
            {items.length > 0 && (
              <button
                onClick={clearAll}
                style={{
                  background: "none",
                  border: "none",
                  color: C.faint,
                  fontSize: 12,
                  cursor: "pointer",
                  padding: "2px 4px",
                }}
                onMouseEnter={(e) => (e.target.style.color = C.muted)}
                onMouseLeave={(e) => (e.target.style.color = C.faint)}
              >
                Clear all
              </button>
            )}
          </div>

          {/* List */}
          <div data-testid="bell-list" style={{ maxHeight: 420, overflowY: "auto" }}>
            {items.length === 0 ? (
              <div
                style={{
                  padding: "32px 16px",
                  textAlign: "center",
                  color: C.faint,
                  fontSize: 13,
                }}
              >
                <div style={{ fontSize: 26, marginBottom: 8, opacity: 0.5 }}>🔕</div>
                {/* ── UI_SAY_IT_20261225 ── (TD-356) was "You're all caught up", also when the app had alerts and the page had just been opened */}
                {!loaded ? "Reading today's alerts…" : cleared ? "You have cleared the list." : note ? "No alerts so far." : "Nothing needed your attention today."}
              </div>
            ) : (
              items.map((n) => {
                const meta = sev(n.severity);
                const isNew = !n.read || fresh.includes(n.id);   // ── UI_SAY_IT_20261225 ──
                return (
                  <div
                    key={n.id}
                    data-alert={n.kind || "alert"} data-severity={n.severity}
                    onClick={() => markRead(n.id)}
                    style={{
                      display: "flex",
                      gap: 11,
                      padding: "11px 14px",
                      borderBottom: `1px solid ${C.border}`,
                      background: isNew ? "var(--c-primary-bg)" : "transparent",
                      cursor: "default",
                    }}
                  >
                    {/* severity dot */}
                    <div
                      style={{
                        flexShrink: 0,
                        width: 22,
                        height: 22,
                        borderRadius: "50%",
                        background: meta.bg,
                        color: meta.color,
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "center",
                        fontSize: 12,
                        fontWeight: 700,
                        marginTop: 1,
                      }}
                    >
                      {meta.icon}
                    </div>

                    {/* content */}
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div
                        style={{
                          display: "flex",
                          alignItems: "baseline",
                          justifyContent: "space-between",
                          gap: 8,
                        }}
                      >
                        <span data-part="title" style={{ fontSize: 13, fontWeight: 600, color: C.text }}>
                          {n.title}
                        </span>
                        {/* ── UI_SAY_IT_20261225 ── (TD-356) the time it happened, not "3h ago" */}
                        <span data-part="time" title={fmtTime(n.ts, { seconds: true })} style={{ fontSize: 12, color: C.faint, flexShrink: 0, fontVariantNumeric: "tabular-nums" }}>
                          {fmtWhen(n.ts)}
                        </span>
                      </div>
                      {n.message && <div data-part="text" style={{ fontSize: 13, color: C.sentence, lineHeight: 1.45, marginTop: 3, overflowWrap: "anywhere", whiteSpace: "pre-line" }}>
                        {n.message}
                      </div>}
                      {n.raw && <div data-testid="bell-raw" style={{ fontSize: 12, color: C.muted, lineHeight: 1.4, marginTop: 4, overflowWrap: "anywhere", whiteSpace: "pre-line" }}>
                        {n.raw}
                      </div>}
                      <div style={{ marginTop: 8, display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                        {offered(n.action) && <Button big={phone} onClick={(e) => { e.stopPropagation(); act(n.action); }}>{n.action.label}</Button>}
                        <ModeTag mode={n.mode} />
                        {isNew && (
                          <span style={{ fontSize: 11, color: meta.color, fontWeight: 600 }}>
                            ● new
                          </span>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })
            )}
            {loaded && note && <div data-testid="bell-note" style={{ padding: "10px 14px 12px", fontSize: 12, lineHeight: 1.45, color: C.faint, textAlign: "center" }}>{note}</div>}   {/* ── UI_SAY_IT_20261225 ── */}
          </div>
        </div>
      )}
    </div>
  );
}