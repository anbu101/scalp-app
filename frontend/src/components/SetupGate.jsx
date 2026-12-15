/* frontend/src/components/SetupGate.jsx — ── SETUP_SCREEN_20261215 ── (TD-232)
 *
 * Inside LicenseGate: shows the Setup screen (pages/Setup.jsx) instead of the app while
 * /api/setup/status says setup is not finished. Fails open: until the status answers (the backend
 * may still be booting, or be older than this screen) the app renders as before, and an install
 * that had Kite keys before this screen existed is marked set up on the server, so nobody who
 * updates sees it. "Finish later" hides it until the app is opened again; #/setup opens it any time.
 */
import { useEffect, useState } from "react";
import { getSetupStatus } from "../api";
import Setup from "../pages/Setup";

const LATER_KEY = "scalp.setup.later";

export default function SetupGate({ children }) {
  const [show, setShow] = useState(false);
  useEffect(() => {
    let alive = true;
    let tries = 0;
    let timer = null;
    const check = async () => {
      try {
        const s = await getSetupStatus();
        if (alive && s && s.needed && !sessionStorage.getItem(LATER_KEY) && !window.location.hash.startsWith("#/setup")) setShow(true);
      } catch {
        if (alive && ++tries < 15) timer = setTimeout(check, 4000);   // backend still booting: ask again for a minute
      }
    };
    check();
    return () => { alive = false; if (timer) clearTimeout(timer); };
  }, []);
  if (!show) return children;
  return (
    <Setup
      onLeave={() => { sessionStorage.setItem(LATER_KEY, "1"); setShow(false); }}
      onFinished={() => { setShow(false); window.location.hash = "#/"; }}
    />
  );
}
