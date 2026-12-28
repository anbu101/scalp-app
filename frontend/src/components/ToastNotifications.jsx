import { createContext, useContext, useState, useCallback, useEffect, useMemo } from "react";
import { colors as T } from "../tokens";   // ── THEME_PHASE2A_20260831 ──
import { OPEN_BELL, foldPopUps, foldText } from "../context/alertRules";   // ── UI_SAY_IT_20261225 ── (TD-356)
import { useCarScreen } from "../hooks/useCarScreen";   // ── UI_FIT_20261225 ── (TD-357)
import { useIsMobile } from "../hooks/useIsMobile";
import { Button } from "./kit/ui";

/* -------------------------
   Design Tokens
-------------------------- */

// ── THEME_PHASE2A_20260831 ── derived from the shared theme tokens (was a fixed dark
// palette). `info` maps to the brand primary — tokens carry no info colour.
const colors = {
  success:   T.success,
  successBg: T.successBg,
  warning:   T.warning,
  warningBg: T.warningBg,
  danger:    T.danger,
  dangerBg:  T.dangerBg,
  info:      T.primary,
  infoBg:    T.primaryBg,
  bg:     { secondary: T.bg.secondary },
  border: { light: T.border.light },
  text:   { primary: T.text.primary, secondary: T.text.secondary },
};

/* -------------------------
   Toast Context
-------------------------- */

const ToastContext = createContext(null);

export function useToast() {
  const context = useContext(ToastContext);
  if (!context) {
    throw new Error("useToast must be used within ToastProvider");
  }
  return context;
}

/* -------------------------
   Toast Provider
-------------------------- */

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([]);

  const addToast = useCallback((toast) => {
    const id = Date.now() + Math.random();
    const newToast = {
      id,
      type: toast.type || "info",
      title: toast.title,
      message: toast.message,
      duration: toast.duration ?? 5000,   // ── UI_SAY_IT_20261225 ── 0 = stays until it is closed; "||" made five seconds of it
      icon: toast.icon,
      inBell: !!toast.inBell,   // ── UI_SAY_IT_20261225 ── an alert: it also stands in the bell's list
    };

    // an alert that is raised again takes the place of its pop-up that is still open
    const again = (t) => t.inBell && newToast.inBell && t.title === newToast.title && t.message === newToast.message;
    setToasts((prev) => [...prev.filter((t) => !again(t)), newToast]);

    if (newToast.duration > 0) {
      setTimeout(() => {
        removeToast(id);
      }, newToast.duration);
    }

    return id;
  }, []);

  const removeToast = useCallback((id) => {
    setToasts((prev) => prev.filter((toast) => toast.id !== id));
  }, []);

  // ── TRADES_RETRY_20261223 ── (DEF-241) one object for good: a new one per pop-up restarted every loader and poller
  // that depends on it
  const toast = useMemo(() => ({
    success: (title, message, options = {}) =>
      addToast({ ...options, type: "success", title, message, icon: "✓" }),
    error: (title, message, options = {}) =>
      addToast({ ...options, type: "danger", title, message, icon: "✕" }),
    warning: (title, message, options = {}) =>
      addToast({ ...options, type: "warning", title, message, icon: "⚠" }),
    info: (title, message, options = {}) =>
      addToast({ ...options, type: "info", title, message, icon: "ℹ" }),
    custom: (options) => addToast(options),
    bellOpened: () => setToasts((prev) => prev.filter((t) => !t.inBell)),   // ── UI_SAY_IT_20261225 ── they are all in the list that is open now
  }), [addToast]);

  return (
    <ToastContext.Provider value={toast}>
      {children}
      <ToastContainer toasts={toasts} onRemove={removeToast} onCloseAll={() => setToasts([])} />
    </ToastContext.Provider>
  );
}

/* -------------------------
   Toast Container
-------------------------- */

const MAX_POPUPS = 3;   // ── UI_SAY_IT_20261225 ── (TD-356) five alerts in a row covered half the window
/* ── UI_FIT_20261225 ── (TD-357) a phone shows one at a time, above today's P&L and the tab bar (App.jsx: 46 + 58 px), which five of
   them covered. A car display (hooks/useCarScreen.js) has one 42 px bar there. */
const ABOVE_TABS = "calc(112px + env(safe-area-inset-bottom))", ABOVE_CAR_BAR = "50px";

/* Settings has a bar with Undo and Save at the same edge while something is not saved (settings/UnsavedBar.jsx): the pop-ups stand above it.
   Looked at once a second while a pop-up is open, as the bar can come and go meanwhile. Answers how far up it reaches, 0 = no bar. */
function useUnsavedBar(on) {
  const [reach, setReach] = useState(0);
  useEffect(() => {
    if (!on) return undefined;
    const look = () => {
      const bar = document.querySelector('[data-testid="unsaved-bar"]');
      setReach(bar ? Math.round(window.innerHeight - bar.getBoundingClientRect().top) : 0);
    };
    look();
    const t = setInterval(look, 1000);
    return () => clearInterval(t);
  }, [on]);
  return reach;
}

function ToastContainer({ toasts, onRemove, onCloseAll }) {
  const phone = useIsMobile(), car = useCarScreen();
  const max = phone ? 1 : MAX_POPUPS;
  const reach = useUnsavedBar(toasts.length > 0 && !car);   // a car display is too low for both
  const edge = car ? ABOVE_CAR_BAR : phone ? ABOVE_TABS : "24px";
  const bottom = reach > 0 ? `max(${edge}, min(${reach + 8}px, 100vh - 200px))` : edge;   // never off the top of the screen
  const [all, setAll] = useState(false);
  useEffect(() => { if (toasts.length <= max) setAll(false); }, [toasts.length, max]);
  const { shown, hidden } = foldPopUps(toasts, all ? Infinity : max);
  const showMore = () => {
    const bellOpened = hidden.every((t) => t.inBell) && !window.dispatchEvent(new CustomEvent(OPEN_BELL, { cancelable: true }));
    if (!bellOpened) setAll(true);   // no bell on this page, or some of them are not in it: show them here
  };
  return (
    <div
      data-testid="pop-ups"
      style={{
        position: "fixed",
        bottom,   // ── UI_FIT_20261225 ──
        right: 24,
        zIndex: 9999,
        display: "flex",
        flexDirection: "column",
        gap: 12,
        maxWidth: 420,
        ...(phone ? { left: 12, right: 12, marginLeft: "auto", gap: 8 } : null),   // ── UI_FIT_20261225 ──
        ...(all ? { maxHeight: `calc(100vh - ${bottom} - ${phone ? 84 : 24}px)`, overflowY: "auto" } : null),
      }}
    >
      {(hidden.length > 0 || all) && (
        <div data-testid="pop-ups-more" style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, padding: phone ? 4 : "6px 8px", borderRadius: 8, flexShrink: 0,
          background: colors.bg.secondary, border: `1px solid ${colors.border.light}`, boxShadow: "0 4px 12px var(--c-shadow)" }}>
          {hidden.length > 0 ? <Button big={phone && !car} onClick={showMore}>{foldText(hidden)}</Button> : <span />}
          <Button big={phone && !car} onClick={onCloseAll}>Close all</Button>
        </div>
      )}
      {shown.map((toast) => (
        <Toast key={toast.id} toast={toast} phone={phone} onRemove={() => onRemove(toast.id)} />
      ))}
    </div>
  );
}

/* -------------------------
   Individual Toast
-------------------------- */

function Toast({ toast, phone, onRemove }) {
  const typeStyles = {
    success: { bg: colors.successBg, color: colors.success, border: colors.success },
    danger: { bg: colors.dangerBg, color: colors.danger, border: colors.danger },
    warning: { bg: colors.warningBg, color: colors.warning, border: colors.warning },
    info: { bg: colors.infoBg, color: colors.info, border: colors.info },
  };

  const style = typeStyles[toast.type] || typeStyles.info;

  return (
    <div
      data-testid="pop-up"
      style={{
        background: colors.bg.secondary,
        border: `1px solid ${style.border}`,
        borderRadius: 8,
        padding: "12px 16px",
        boxShadow: "0 4px 12px var(--c-shadow)",
        display: "flex",
        alignItems: "flex-start",
        gap: 12,
        minWidth: phone ? 0 : 320,   // ── UI_FIT_20261225 ──
        animation: "slideIn 0.3s ease-out",
      }}
    >
      {/* Icon */}
      <div
        style={{
          width: 24,
          height: 24,
          borderRadius: "50%",
          background: style.bg,
          color: style.color,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          fontSize: 14,
          fontWeight: 700,
          flexShrink: 0,
        }}
      >
        {toast.icon}
      </div>

      {/* Content */}
      <div style={{ flex: 1, minWidth: 0 }}>
        <div
          style={{
            fontSize: 14,
            fontWeight: 600,
            color: colors.text.primary,
            marginBottom: 4,
          }}
        >
          {toast.title}
        </div>
        {toast.message && (
          <div
            style={{
              fontSize: 13,
              color: colors.text.secondary,
              lineHeight: 1.4,
              overflowWrap: "anywhere", whiteSpace: "pre-line",   // ── UI_SAY_IT_20261225 ── an alert may have two short lines
              ...(phone && toast.inBell ? { display: "-webkit-box", WebkitBoxOrient: "vertical", WebkitLineClamp: 4, overflow: "hidden" } : null),   // ── UI_FIT_20261225 ── a long one is whole in the bell
            }}
          >
            {toast.message}
          </div>
        )}
      </div>

      {/* Close Button */}
      <button
        onClick={onRemove}
        style={{
          background: "none",
          border: "none",
          color: colors.text.secondary,
          cursor: "pointer",
          padding: 0,
          fontSize: 18,
          lineHeight: 1,
          opacity: 0.6,
          transition: "opacity 0.2s",
          flexShrink: 0,
          ...(phone ? { width: 44, height: 44, margin: "-12px -16px -12px -8px" } : null),   // ── UI_FIT_20261225 ── a finger needs 44 px
        }}
        onMouseEnter={(e) => (e.target.style.opacity = 1)}
        onMouseLeave={(e) => (e.target.style.opacity = 0.6)}
      >
        ×
      </button>
    </div>
  );
}

/* -------------------------
   Toast Animations
-------------------------- */

export const ToastAnimations = () => (
  <style>{`
    @keyframes slideIn {
      from {
        transform: translateX(400px);
        opacity: 0;
      }
      to {
        transform: translateX(0);
        opacity: 1;
      }
    }
    
    @keyframes slideOut {
      from {
        transform: translateX(0);
        opacity: 1;
      }
      to {
        transform: translateX(400px);
        opacity: 0;
      }
    }
  `}</style>
);

/* -------------------------
   Usage Examples
-------------------------- */

/*

// 1. Wrap your app with ToastProvider (in App.jsx or main layout)
import { ToastProvider, ToastAnimations } from './components/ToastNotifications';

function App() {
  return (
    <ToastProvider>
      <ToastAnimations />
      <YourAppContent />
    </ToastProvider>
  );
}

// 2. Use in any component
import { useToast } from './components/ToastNotifications';

function Dashboard() {
  const toast = useToast();

  // Success notification
  toast.success(
    "Position Entered",
    "NIFTY25800PE @ ₹124.00"
  );

  // Error notification
  toast.error(
    "Stop Loss Hit",
    "NIFTY25800PE closed at -₹2,500"
  );

  // Warning notification
  toast.warning(
    "Max Loss Approaching",
    "Daily loss limit at 80%"
  );

  // Info notification
  toast.info(
    "Market Update",
    "NIFTY up 0.75%"
  );

  // Custom duration
  toast.success(
    "Trade Executed",
    "Order filled successfully",
    { duration: 3000 } // 3 seconds
  );

  // Custom notification
  toast.custom({
    type: "success",
    title: "Target Reached",
    message: "NIFTY25850CE +₹5,000 🎉",
    icon: "🎯",
    duration: 7000
  });
}

*/