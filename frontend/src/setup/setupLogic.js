/* frontend/src/setup/setupLogic.js — ── SETUP_SCREEN_20261215 ── (TD-232)
 * Pure helpers for the first-run Setup screen (pages/Setup.jsx). No React, no fetch: tested by
 * frontend/scripts/test_setup_logic.mjs. The backend mirror of parseLoginAddress is
 * backend/app/api/setup_routes.py parse_login_address (the server re-checks; this one gives instant feedback).
 */

export const STEPS = [
  { key: "kite_app",   title: "Create your Kite app" },
  { key: "kite_keys",  title: "Connect Kite" },
  { key: "kite_login", title: "Log in to Kite" },
  { key: "telegram",   title: "Telegram alerts", adminOnly: true, optional: true },
  { key: "strategies", title: "Strategies" },
];

/** The steps this user sees: standard users have no Telegram page, so they skip step 4. */
export function stepsFor(isAdmin) {
  return STEPS.filter((s) => !s.adminOnly || isAdmin);
}

/** Index (into stepsFor) of the first step without a tick; the last step when all are ticked. */
export function firstOpenStep(status, isAdmin) {
  const list = stepsFor(isAdmin);
  const s = (status && status.steps) || {};
  const i = list.findIndex((x) => !s[x.key]);
  return i < 0 ? list.length - 1 : i;
}

/** Steps 1–3 must be ticked before Finish; Telegram is optional and strategies are chosen on the last page. */
export function missingRequired(status) {
  const s = (status && status.steps) || {};
  return STEPS.filter((x) => ["kite_app", "kite_keys", "kite_login"].includes(x.key) && !s[x.key])
    .map((x) => x.title);
}

/** {token} or {error}: the whole address after login, or the bare request_token. */
export function parseLoginAddress(text) {
  const t = String(text || "").trim();
  if (!t) return { error: "Paste the address from the browser's address bar." };
  if (/^[A-Za-z0-9]{16,64}$/.test(t)) return { token: t };
  let q;
  try {
    q = new URL(t).searchParams;
  } catch {
    const i = t.indexOf("?");
    q = new URLSearchParams(i >= 0 ? t.slice(i + 1) : "");
  }
  const status = q.get("status") || "";
  if (status && status !== "success") return { error: "That address says the login did not finish. Log in to Kite again." };
  const tok = q.get("request_token") || "";
  if (!/^[A-Za-z0-9]{16,64}$/.test(tok)) {
    return { error: "That address has no login code in it. Log in again and copy the address once the page has loaded." };
  }
  return { token: tok };
}

/** Lots typed in a box → a whole number within 1..cap, or an error sentence. "" means "leave as is". */
export function checkLots(raw, cap) {
  const t = String(raw ?? "").trim();
  if (t === "") return { lots: null };
  if (!/^\d+$/.test(t)) return { error: "Lots must be a whole number." };
  const n = parseInt(t, 10);
  if (n < 1 || n > cap) return { error: `Lots must be from 1 to ${cap}.` };
  return { lots: n };
}

/** "Logged in as RA1234 (Ravi K.)" from the status answer, or "" when not logged in today. */
export function loginLine(kite) {
  if (!kite || !kite.logged_in_today) return "";
  const who = kite.user_id ? `${kite.user_id}${kite.user_name ? ` (${kite.user_name})` : ""}` : "";
  return who ? `Logged in as ${who}` : "Logged in to Kite today";
}
