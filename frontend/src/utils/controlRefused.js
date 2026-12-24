// frontend/src/utils/controlRefused.js — ── LOCAL_API_GUARD_20261224 ── (DEF-252)
//
// The app refuses a change that comes from a device it may only show things to (another device on the Wi-Fi) with
// 403 {"code": "control_refused", "detail": "<sentence for the user>"} — backend/app/utils/local_api_guard.py.
// install() (index.js) turns that answer into an ordinary failed request whose error text IS the sentence, so every
// place that already shows an error shows it, and sends "scalp:refused" for the pop-up (NotificationProvider), so a
// button that shows no error of its own still answers. Every other answer is passed on untouched.
export const REFUSED_EVENT = "scalp:refused";

export function install(w = window) {
  if (typeof w.fetch !== "function" || w.fetch.scalpRefused) return;
  const native = w.fetch.bind(w);
  const wrapped = async (input, init) => {
    const res = await native(input, init);
    if (res.status !== 403) return res;
    let body = null;
    try { body = await res.clone().json(); } catch { /* not the app's answer */ }
    if (!body || body.code !== "control_refused") return res;
    const err = new Error(body.detail);
    err.controlRefused = true;
    const method = ((init && init.method) || (input && input.method) || "GET").toUpperCase();
    if (method !== "GET") w.dispatchEvent(new CustomEvent(REFUSED_EVENT, { detail: body.detail }));
    throw err;
  };
  wrapped.scalpRefused = true;
  w.fetch = wrapped;
}
