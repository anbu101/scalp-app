// frontend/src/utils/appVersion.js
// ── VPS_VERSION_LABEL_20261208 ── (DEF-144)
// The version shown in the status bar. In the desktop app it is the Tauri
// shell's own version (tauri.conf.json). In a plain browser there is no Tauri
// (a VPS, whose UI is opened over Tailscale), so the backend is asked instead
// (/system/version → current_version, read from the build stamp).
// Returns the version without a leading "v", or null when neither answers.
export async function resolveAppVersion(tauriGetVersion, systemVersion) {
  try {
    const v = await tauriGetVersion();
    if (v) return String(v).replace(/^v/, "");
  } catch (_) {
    // not inside the desktop app
  }
  try {
    const s = await systemVersion();
    const v = s && s.current_version;
    return v ? String(v).replace(/^v/, "") : null;
  } catch (_) {
    return null;
  }
}
