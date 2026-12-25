/* frontend/src/components/settings/leaveGuard.js — ── UI_SAY_IT_20261225 ── (TD-356, finding 5)
 *
 * The question before the Settings page is left with something unsaved: a menu link, a key letter, a notification, the browser's
 * back and forward, an address typed by hand. For closing or reloading the window the browser asks its own question.
 *
 * The app's HashRouter has no blocker (useBlocker needs a data router). So, and only while something is unsaved, this stands in
 * front of the router's navigator, which every link and useNavigate() calls at the moment of the press, and of "popstate".
 */
import { useContext, useEffect, useRef } from "react";
import { UNSAFE_NavigationContext } from "react-router-dom";

const SETTINGS = /^\/settings(\/|\?|$)/;

// The window calls its listeners in the order they were added (Chrome also those with "capture"). To keep a "back" from the router this
// one must be older than the router's own: it is added once, when the app's code is read, and does nothing while no guard is on.
let onPop = null;
window.addEventListener("popstate", (e) => onPop?.(e), true);

/** on = something is unsaved. mayLeave() answers true (go) or false (stay). */
export function useLeaveGuard(on, mayLeave) {
  const { navigator } = useContext(UNSAFE_NavigationContext);
  const ask = useRef(mayLeave);
  useEffect(() => { ask.current = mayLeave; });
  useEffect(() => {
    if (!on) return undefined;
    const own = { push: navigator.push, replace: navigator.replace };
    const index = () => window.history.state?.idx;   // the router numbers its history entries
    let here = index(), arrived = null, asking = false;
    const question = async (go) => {
      if (asking) return;   // one question at a time
      asking = true;
      try { if (await ask.current()) { off(); go(); } } finally { asking = false; }
    };
    for (const how of ["push", "replace"]) {
      navigator[how] = (to, ...rest) => {
        const go = () => own[how].call(navigator, to, ...rest);
        if (SETTINGS.test(typeof to === "string" ? to : to.pathname)) { go(); here = index(); } else question(go);
      };
    }
    // back, forward and a typed address have already happened when the page hears of them: return first, ask once Settings is there again
    const pop = onPop = (e) => {
      const inside = SETTINGS.test(window.location.hash.slice(1));
      if (inside && !arrived) { here = index(); return; }
      e.stopImmediatePropagation();   // the router must not hear of it
      if (inside) { const then = arrived; arrived = null; then(); return; }
      const at = index();
      if (!arrived && Number.isInteger(at) && Number.isInteger(here) && at !== here) {
        const step = at - here;
        arrived = () => question(() => window.history.go(step));
        window.history.go(-step);
        return;
      }
      // a typed address or a plain "#/..." link has no number, and the router may count on wrongly after one: the way back is not
      // known. Settings is put on top then, and "leave" goes one step back from there. Never a second go(): it could run for ever.
      arrived = null;
      own.push.call(navigator, "/settings");
      here = index();
      question(() => window.history.go(-1));
    };
    const onUnload = (e) => { e.preventDefault(); e.returnValue = ""; };
    const off = () => {
      if (onPop !== pop) return;   // already off
      onPop = null;
      Object.assign(navigator, own);
      window.removeEventListener("beforeunload", onUnload);
    };
    window.addEventListener("beforeunload", onUnload);
    return off;
  }, [on, navigator]);
}
