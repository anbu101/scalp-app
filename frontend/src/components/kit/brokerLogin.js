// frontend/src/components/kit/brokerLogin.js — ── UI_SAY_IT_20261225 ── (TD-356)
// The two broker logins, for every button that offers one. Both answer null, or the sentence to show when it did not work.
import { getZerodhaLoginUrl } from "../../api";
import { getApiBase } from "../../api/base";

let address = null;   // of Kite's login page, asked for when the button is drawn: a phone's browser opens a page only inside the tap itself, not after a wait
/** Call it when a "Log in to Zerodha" button is drawn. */
export const prepareZerodhaLogin = () => getZerodhaLoginUrl().then((r) => { address = r?.login_url || null; }, () => { address = null; });

/** Opens Kite's own login page: in the default browser from the desktop app, in a new tab elsewhere. */
export async function openZerodhaLogin() {
  try {
    const url = address || (await getZerodhaLoginUrl())?.login_url;
    if (!url) throw new Error("no address");
    if (window.__TAURI__?.shell?.open) await window.__TAURI__.shell.open(url);
    else if (!window.open(url, "_blank")) return "The browser did not open the login page. Allow pop-ups for this page and try again.";
    return null;
  } catch {
    return "The Zerodha login page could not be opened. Try again, or log in from Connections.";
  }
}

/** Angel One needs no page: Scalp logs in again with the saved keys. */
export async function loginAngel() {
  try {
    const r = await fetch(`${getApiBase()}/api/acc2/force-login`, { method: "POST" });
    const j = await r.json();
    return r.ok && j?.connected ? null : `Angel One did not accept the login${j?.last_error ? `: ${j.last_error}` : ". Check its keys on Connections."}`;
  } catch (e) {
    return e?.controlRefused ? e.message : "Angel One could not be asked. Try again in a moment.";   // a device that may only look gets the app's own sentence
  }
}
