// >>> AUTO_UPDATER_20260821 BEGIN (full-file rewrite of UpdateBanner) <<<
//
// Two sources of truth for "update available":
//   1. NATIVE (desktop app): tauri-plugin-updater checks
//      latest-{{target}}-{{arch}}.json on the scalp-releases repo, and can
//      download + verify + install + relaunch in one click. Used whenever
//      window.__TAURI__.updater exists.
//   2. ADVISORY (browser / mobile via Tailscale, or updater unavailable):
//      the old license-server min_version nag via /system/version. Button
//      just opens the releases page, exactly as before.
//
// Safety rules baked in:
//   - NEVER window.confirm/alert (silently blocked in Tauri webview) —
//     two-tap arm/confirm instead, auto-disarm after 6s.
//   - Market-hours guard (Mon–Fri 09:00–15:45 IST, fixed +5:30 offset, no
//     DST): update is soft-blocked — the confirm tap shows a loud warning
//     but the user can still proceed deliberately. Relaunch never happens
//     without two explicit taps.
//   - Any updater error falls back to the manual releases link. Fail open,
//     never disturb the app.

import { useEffect, useState, useRef } from "react";
import { getSystemVersion, getVpsUpdate, installVpsUpdate } from "../api";
import { alpha, colors } from "../tokens";
import { FNO_END_MIN } from "../marketSession";   // ── MARKET_CLOCK_20261224 ──

const FAST_RETRY_MS = 3000;
const SLOW_POLL_MS = 30 * 60 * 1000;
const ARM_TIMEOUT_MS = 6000;
// >>> UPDATE_CONFIRM_FIX_20261116 BEGIN (constants) <<<
// Upper bound on the pre-install backend stop. The update goes ahead
// even if the native call never answers.
const STOP_BACKEND_TIMEOUT_MS = 10000;
// >>> UPDATE_CONFIRM_FIX_20261116 END <<<
// >>> NATIVE_GAP_RETRY_20260827 BEGIN (D7 constants) <<<
// When the license server says an update exists but the native check found
// nothing (typically the release-publish window, or min bumped just before
// the release lands), retry the native check once a minute for up to 25
// minutes before settling back to the slow poll — so a user who launches
// mid-publish converts to one-click within a minute of the manifests landing.
const NATIVE_GAP_RETRY_MS = 60 * 1000;
const NATIVE_GAP_RETRY_MAX = 25;
// >>> NATIVE_GAP_RETRY_20260827 END <<<

const RELEASES_URL = "https://github.com/anbu101/scalp-releases/releases/latest";

// >>> VPS_UPDATER_20261208 BEGIN (constants) <<<
// An app on a Linux VPS (systemd) updates through its backend: the server's
// updater downloads, checks the signature, switches, restarts and rolls back
// on failure. The page polls the status and reloads on the new version.
const VPS_POLL_MS = 3000;
const VPS_GIVE_UP_MS = 45 * 60 * 1000;
const VPS_STEP_TEXT = {
  starting: "Starting the update…",
  downloading: "Downloading…",
  verifying: "Checking the signature…",
  installing: "Installing (Python packages can take a few minutes)…",
  switching: "Switching versions…",
  restarting: "Restarting the app…",
};
// >>> VPS_UPDATER_20261208 END <<<

function nativeUpdater() {
  try {
    return window.__TAURI__ && window.__TAURI__.updater ? window.__TAURI__.updater : null;
  } catch (e) {
    return null;
  }
}

function nativeRelaunch() {
  try {
    return window.__TAURI__ && window.__TAURI__.process
      ? window.__TAURI__.process.relaunch
      : null;
  } catch (e) {
    return null;
  }
}

// >>> UPDATE_CONFIRM_FIX_20261116 BEGIN (stopBackendForUpdate) <<<
// Stops the backend so the installer can replace locked files (Windows
// DLLs). Never throws and never waits longer than
// STOP_BACKEND_TIMEOUT_MS. Returns true if a stop was attempted.
async function stopBackendForUpdate() {
  let invoke = null;
  try {
    invoke = window.__TAURI__ && window.__TAURI__.core ? window.__TAURI__.core.invoke : null;
  } catch (e) {
    invoke = null;
  }
  if (!invoke) return false;
  let timer = null;
  try {
    await Promise.race([
      invoke("stop_backend_for_update"),
      new Promise((_, reject) => {
        timer = setTimeout(
          () => reject(new Error("timed out after " + STOP_BACKEND_TIMEOUT_MS + " ms")),
          STOP_BACKEND_TIMEOUT_MS
        );
      }),
    ]);
  } catch (e) {
    console.warn("[UpdateBanner] stop_backend_for_update:", e);
  } finally {
    clearTimeout(timer);
  }
  return true;
}
// >>> UPDATE_CONFIRM_FIX_20261116 END <<<

// Mon–Fri 09:00–15:45 IST (UTC+5:30 fixed, no DST).
// ── MARKET_CLOCK_20261224 ── (DEF-251) to the options close (was 15:30).
function isMarketHoursIST() {
  const now = new Date();
  const istMs = now.getTime() + (330 + now.getTimezoneOffset()) * 60000;
  const ist = new Date(istMs);
  const day = ist.getDay(); // 0 Sun .. 6 Sat
  if (day === 0 || day === 6) return false;
  const mins = ist.getHours() * 60 + ist.getMinutes();
  return mins >= 9 * 60 && mins <= FNO_END_MIN;
}

export default function UpdateBanner() {
  const [advisory, setAdvisory] = useState(null); // /system/version snapshot
  const [pendingUpdate, setPendingUpdate] = useState(null); // { version }
  const [phase, setPhase] = useState("idle"); // idle | armed | downloading | installing | error
  const [progressPct, setProgressPct] = useState(null);
  const [errorMsg, setErrorMsg] = useState("");
  const [dismissed, setDismissed] = useState(false);

  const updateObjRef = useRef(null); // tauri Update instance
  const timerRef = useRef(null);
  const armTimerRef = useRef(null);
  const gotFirstRef = useRef(false);
  const gapRetryRef = useRef(0); // NATIVE_GAP_RETRY_20260827
  const confirmBusyRef = useRef(false); // UPDATE_CONFIRM_FIX_20261116
  // >>> VPS_UPDATER_20261208 BEGIN (state) <<<
  const [vps, setVps] = useState(null); // /api/vps/update snapshot (supervised only)
  const [vpsStep, setVpsStep] = useState("");
  const vpsPollRef = useRef(null);
  // >>> VPS_UPDATER_20261208 END <<<

  // phase mirror for the polling closure (stale-closure guard)
  const phaseRef = useRef(phase);
  useEffect(() => {
    phaseRef.current = phase;
  }, [phase]);

  useEffect(() => {
    let cancelled = false;

    const schedule = (ms) => {
      clearTimeout(timerRef.current);
      timerRef.current = setTimeout(load, ms);
    };

    const load = async () => {
      // 1) Advisory (always attempted; drives the browser fallback and the
      //    "you have vX" text).
      let advisoryOk = false;
      let advisoryData = null; // NATIVE_GAP_RETRY_20260827
      try {
        const data = await getSystemVersion();
        if (cancelled) return;
        setAdvisory(data);
        advisoryData = data; // NATIVE_GAP_RETRY_20260827
        advisoryOk = true;
        gotFirstRef.current = true;
      } catch (e) {
        if (cancelled) return;
      }

      // 2) Native check (desktop only). Never during an in-flight install.
      const upd = nativeUpdater();
      let nativeChecked = false; // NATIVE_GAP_RETRY_20260827
      let nativeFound = false;   // NATIVE_GAP_RETRY_20260827
      if (upd && phaseRef.current !== "downloading" && phaseRef.current !== "installing") {
        nativeChecked = true; // NATIVE_GAP_RETRY_20260827
        try {
          const result = await upd.check();
          if (cancelled) return;
          if (result && result.version) {
            updateObjRef.current = result;
            setPendingUpdate({ version: result.version });
            nativeFound = true; // NATIVE_GAP_RETRY_20260827
          } else {
            updateObjRef.current = null;
            setPendingUpdate(null);
          }
        } catch (e) {
          // Manifest missing / offline / repo issue — fail open, keep the
          // advisory-driven banner as the fallback path.
          if (cancelled) return;
        }
      }

      // >>> VPS_UPDATER_20261208 BEGIN (check) <<<
      // No native updater: ask the backend whether it is a VPS install.
      if (!upd && phaseRef.current !== "downloading" && phaseRef.current !== "installing") {
        try {
          const v = await getVpsUpdate();
          if (cancelled) return;
          setVps(v && v.supervised ? v : null);
        } catch (e) {
          if (cancelled) return; // older backend without the route: advisory only
        }
      }
      // >>> VPS_UPDATER_20261208 END <<<

      // >>> NATIVE_GAP_RETRY_20260827 BEGIN (schedule) <<<
      let nextDelay = advisoryOk || gotFirstRef.current ? SLOW_POLL_MS : FAST_RETRY_MS;
      if (nativeFound) {
        gapRetryRef.current = 0;
      } else if (
        advisoryOk &&
        advisoryData &&
        advisoryData.update_available === true &&
        nativeChecked &&
        gapRetryRef.current < NATIVE_GAP_RETRY_MAX
      ) {
        gapRetryRef.current += 1;
        nextDelay = NATIVE_GAP_RETRY_MS;
      }
      schedule(nextDelay);
      // >>> NATIVE_GAP_RETRY_20260827 END <<<
    };

    load();
    return () => {
      cancelled = true;
      clearTimeout(timerRef.current);
      clearTimeout(armTimerRef.current);
      clearTimeout(vpsPollRef.current); // VPS_UPDATER_20261208
    };
  }, []);

  const disarm = () => {
    clearTimeout(armTimerRef.current);
    setPhase("idle");
  };

  const onArm = () => {
    setErrorMsg("");
    setPhase("armed");
    clearTimeout(armTimerRef.current);
    armTimerRef.current = setTimeout(() => {
      setPhase((p) => (p === "armed" ? "idle" : p));
    }, ARM_TIMEOUT_MS);
  };

  // >>> UPDATE_CONFIRM_FIX_20261116 BEGIN (onConfirm) <<<
  // Order: download -> stop backend -> install -> relaunch. The backend
  // and strategies keep running through the download. The UI leaves
  // 'armed' at once, and repeat clicks are ignored.
  const onConfirm = async () => {
    clearTimeout(armTimerRef.current);
    if (confirmBusyRef.current) return;
    const updateObj = updateObjRef.current;
    if (!updateObj) {
      setPhase("idle");
      return;
    }
    confirmBusyRef.current = true;
    setErrorMsg("");
    setProgressPct(null);
    setPhase("downloading");

    let backendStopped = false;
    let total = 0;
    let received = 0;
    const onEvent = (ev) => {
      if (!ev) return;
      if (ev.event === "Started") {
        total = (ev.data && ev.data.contentLength) || 0;
        received = 0;
        setProgressPct(0);
      } else if (ev.event === "Progress") {
        received += (ev.data && ev.data.chunkLength) || 0;
        if (total > 0) {
          setProgressPct(Math.min(99, Math.round((received / total) * 100)));
        }
      } else if (ev.event === "Finished") {
        setProgressPct(100);
      }
    };

    try {
      const canSplit =
        typeof updateObj.download === "function" && typeof updateObj.install === "function";
      if (canSplit) {
        await updateObj.download(onEvent);
        setPhase("installing");
        backendStopped = await stopBackendForUpdate();
        await updateObj.install();
      } else {
        // Older updater JS without split download/install.
        backendStopped = await stopBackendForUpdate();
        await updateObj.downloadAndInstall(onEvent);
        setPhase("installing");
      }
      const relaunch = nativeRelaunch();
      if (relaunch) {
        await relaunch();
      } else {
        setErrorMsg("Installed. Please quit and reopen Scalp to finish the update.");
        setPhase("error");
      }
    } catch (e) {
      confirmBusyRef.current = false;
      setPhase("error");
      setErrorMsg(
        "Auto-update failed (" +
          String((e && e.message) || e) +
          ")." +
          (backendStopped
            ? " The trading backend was stopped for the install. Quit and reopen Scalp before trading."
            : "") +
          " You can install manually from the releases page."
      );
    }
  };
  // >>> UPDATE_CONFIRM_FIX_20261116 END <<<

  // >>> VPS_UPDATER_20261208 BEGIN (onConfirmVps) <<<
  // Ask the server to update, then follow its status. The backend goes away
  // for a while during the restart; failed polls just keep polling.
  const onConfirmVps = async () => {
    clearTimeout(armTimerRef.current);
    if (confirmBusyRef.current || !vps) return;
    confirmBusyRef.current = true;
    const target = vps.latest_version;
    const fromV = vps.current_version;
    setErrorMsg("");
    setVpsStep(VPS_STEP_TEXT.starting);
    setPhase("installing");
    try {
      await installVpsUpdate(target);
    } catch (e) {
      confirmBusyRef.current = false;
      setPhase("error");
      setErrorMsg("Could not start the update (" + String((e && e.message) || e).slice(0, 200) + ").");
      return;
    }
    const startedAt = Date.now();
    const poll = async () => {
      let v = null;
      try {
        v = await getVpsUpdate();
      } catch (e) {
        v = null; // restarting
      }
      const st = (v && v.status) || {};
      if (v && v.current_version && v.current_version !== fromV && st.state === "done") {
        window.location.reload();
        return;
      }
      if (st.state === "rolled_back" || st.state === "failed") {
        confirmBusyRef.current = false;
        setPhase("error");
        setErrorMsg(st.message || "The update did not finish.");
        setVps(v);
        return;
      }
      if (st.state && VPS_STEP_TEXT[st.state]) setVpsStep(st.message || VPS_STEP_TEXT[st.state]);
      if (!v) setVpsStep(VPS_STEP_TEXT.restarting);
      if (Date.now() - startedAt > VPS_GIVE_UP_MS) {
        confirmBusyRef.current = false;
        setPhase("error");
        setErrorMsg("The update is taking too long. Reload the page; ask your admin to check the server.");
        return;
      }
      vpsPollRef.current = setTimeout(poll, VPS_POLL_MS);
    };
    vpsPollRef.current = setTimeout(poll, VPS_POLL_MS);
  };
  // >>> VPS_UPDATER_20261208 END <<<

  if (dismissed) return null;

  // >>> REMOTE_UPDATE_20261216 BEGIN <<<
  // (TD-255) An app on a VPS is updated from the Fleet portal (Support → Actions) or Telegram (/update): no banner
  // here. The backend says so on /system/version (managed_remotely) before the VPS check answers, so it never flashes.
  if (vps || (advisory && advisory.managed_remotely)) return null;
  // >>> REMOTE_UPDATE_20261216 END <<<

  // >>> MIN_VERSION_GATE_20260826 BEGIN <<<
  // ADMIN GATE: banner visibility (native OR fallback) is controlled solely
  // by the license server's update_available flag (installed < Min App Ver
  // set in admin/ui). Deploying a GitHub release alone shows nothing; the
  // admin bumps Min App Ver to make the fleet see the update. If the license
  // server is unreachable, no banner shows (same admin-controlled fail-closed
  // behavior as the pre-updater banner). Exception: once a download/install
  // is in flight, keep the UI visible regardless, so progress is never
  // yanked away mid-install by an advisory refresh.
  const installing = phase === "downloading" || phase === "installing";
  const hasAdvisory = !!(advisory && advisory.update_available === true);
  if (!hasAdvisory && !installing) return null;
  const hasNative = !!pendingUpdate;
  // >>> MIN_VERSION_GATE_20260826 END <<<

  const marketHours = isMarketHoursIST();

  const currentV = advisory && advisory.current_version ? "v" + advisory.current_version : "";
  const message = hasNative
    ? "Scalp v" +
      pendingUpdate.version +
      " is available" +
      (currentV ? " (you have " + currentV + ")." : ".")
    : (advisory && advisory.message) || "A newer version of Scalp Terminal is available.";

  const wrapStyle = {
    background: phase === "armed" && marketHours ? colors.warningBg : "rgba(59,130,246,0.12)",
    color: colors.text.primary,
    borderBottom:
      "1px solid " + alpha(phase === "armed" && marketHours ? colors.warning : colors.primary, 33),   // ── UI_SAY_IT_20261225 ── (TD-356, DEF-283) was: + "55", no colour
    padding: "8px 14px",
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    gap: 12,
    fontSize: 13,
    fontWeight: 500,
    lineHeight: 1.3,
    flexWrap: "wrap",
  };

  const btnStyle = {
    background: phase === "armed" ? (marketHours ? colors.warning : colors.danger) : colors.primary,
    color: colors.text.primary,
    border: "none",
    borderRadius: 5,
    padding: "4px 12px",
    fontSize: 12,
    fontWeight: 700,
    cursor: "pointer",
    fontFamily: "inherit",
    whiteSpace: "nowrap",
    textDecoration: "none",
    display: "inline-block",
  };

  const dismissStyle = {
    background: "none",
    border: "none",
    color: colors.text.muted,
    cursor: "pointer",
    fontSize: 16,
    lineHeight: 1,
    padding: "0 4px",
  };

  // ---- Native (desktop) rendering ----
  if (hasNative) {
    return (
      <div style={wrapStyle}>
        {phase === "idle" && (
          <>
            <span style={{ color: colors.text.secondary }}>{message}</span>
            <button onClick={onArm} style={btnStyle}>
              Update &amp; Restart
            </button>
          </>
        )}

        {phase === "armed" && (
          <>
            <span style={{ color: marketHours ? colors.warning : colors.text.secondary }}>
              {marketHours
                ? "\u26A0 MARKET HOURS — updating restarts the app and its strategies. Only proceed if you are flat / accept the restart."
                : "Restart Scalp now to install v" + pendingUpdate.version + "?"}
            </span>
            <button onClick={onConfirm} style={btnStyle}>
              {marketHours ? "Yes, update during market hours" : "Confirm update"}
            </button>
            <button onClick={disarm} style={{ ...btnStyle, background: "transparent", border: "1px solid " + colors.text.muted, fontWeight: 500 }}>
              Cancel
            </button>
          </>
        )}

        {phase === "downloading" && (
          <span style={{ color: colors.text.secondary }}>
            Downloading v{pendingUpdate.version}
            {progressPct !== null ? " — " + progressPct + "%" : "…"}
          </span>
        )}

        {phase === "installing" && (
          <span style={{ color: colors.text.secondary }}>
            Installing v{pendingUpdate.version}… the app will restart itself.
          </span>
        )}

        {phase === "error" && (
          <>
            <span style={{ color: colors.warning }}>{errorMsg}</span>
            <a href={RELEASES_URL} target="_blank" rel="noopener noreferrer" style={btnStyle}>
              Open releases page
            </a>
            <button onClick={() => setDismissed(true)} title="Dismiss until next launch" style={dismissStyle}>
              X
            </button>
          </>
        )}

        {(phase === "idle" || phase === "armed") && (
          <button onClick={() => setDismissed(true)} title="Dismiss until next launch" style={dismissStyle}>
            X
          </button>
        )}
      </div>
    );
  }

  // >>> VPS_UPDATER_20261208 BEGIN (render) <<<
  // ---- VPS (Linux server under systemd) rendering ----
  if (vps && (vps.update_available || installing || phase === "error")) {
    const vMsg =
      "Scalp v" + vps.latest_version + " is available" +
      (vps.current_version ? " (this server runs v" + vps.current_version + ")." : ".");
    return (
      <div style={wrapStyle}>
        {phase === "idle" && (
          <>
            <span style={{ color: colors.text.secondary }}>{vMsg}</span>
            <button onClick={onArm} style={btnStyle}>
              Update &amp; Restart
            </button>
          </>
        )}
        {phase === "armed" && (
          <>
            <span style={{ color: marketHours ? colors.warning : colors.text.secondary }}>
              {marketHours
                ? "\u26A0 MARKET HOURS — updating restarts the app and its strategies. Only proceed if you are flat / accept the restart."
                : "Restart Scalp on the server now to install v" + vps.latest_version + "?"}
            </span>
            <button onClick={onConfirmVps} style={btnStyle}>
              {marketHours ? "Yes, update during market hours" : "Confirm update"}
            </button>
            <button onClick={disarm} style={{ ...btnStyle, background: "transparent", border: "1px solid " + colors.text.muted, fontWeight: 500 }}>
              Cancel
            </button>
          </>
        )}
        {installing && (
          <span style={{ color: colors.text.secondary }}>
            Updating the server to v{vps.latest_version}: {vpsStep || "…"} This page reloads when it is done.
          </span>
        )}
        {phase === "error" && (
          <>
            <span style={{ color: colors.warning }}>{errorMsg}</span>
            <button onClick={() => setDismissed(true)} title="Dismiss until next launch" style={dismissStyle}>
              X
            </button>
          </>
        )}
        {(phase === "idle" || phase === "armed") && (
          <button onClick={() => setDismissed(true)} title="Dismiss until next launch" style={dismissStyle}>
            X
          </button>
        )}
      </div>
    );
  }
  // >>> VPS_UPDATER_20261208 END <<<

  // ---- Advisory fallback (browser / mobile / updater unavailable) ----
  return (
    <div style={wrapStyle}>
      <span style={{ color: colors.text.secondary }}>{message}</span>
      <a href={RELEASES_URL} target="_blank" rel="noopener noreferrer" style={btnStyle}>
        Get the update
      </a>
      <button onClick={() => setDismissed(true)} title="Dismiss until next launch" style={dismissStyle}>
        X
      </button>
    </div>
  );
}
// >>> AUTO_UPDATER_20260821 END <<<