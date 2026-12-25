// frontend/src/components/OffNotices.jsx — ── UI_SAY_IT_20261225 ── (TD-356)
// The Dashboard's lines for what is off: trading paused, a broker signed out during market hours. One line each, with the button
// that fixes it; nothing is drawn while all is well. Before 09:15 "Ready for the open" carries the same rows instead.
import { useEffect, useState } from "react";
import { guardError } from "../api";
import { useHealth } from "../context/HealthContext";
import { useCarScreen } from "../hooks/useCarScreen";
import { useTradingSwitch } from "../hooks/useTradingSwitch";
import { isBeforeOpen, isMarketOpen } from "../marketSession";
import { headWord, offLines, pausesPaper } from "./kit/appState";
import { loginAngel, openZerodhaLogin, prepareZerodhaLogin } from "./kit/brokerLogin";
import { Notice } from "./kit/ui";
import { colors } from "../tokens";

/** The car display has no room for the lines: the same fact as one word in the date line, otherwise what stands there anyway. */
export function CarState({ children }) {
  const w = headWord(useHealth(), useTradingSwitch().on, isMarketOpen());
  return w.tone === "warn" || w.tone === "bad" ? <b data-testid="car-state" style={{ color: w.tone === "bad" ? colors.loss : colors.warning }}>{w.word}</b> : children;
}

export default function OffNotices({ compact = false, readyPanel = false, fleet = null, style }) {   // readyPanel: this layout shows "Ready for the open"; fleet: /api/fleet/today
  const health = useHealth();
  const { on, setOn } = useTradingSwitch();
  const car = useCarScreen();
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);     // { id, text }
  const lines = offLines(health, on, { session: isMarketOpen(), before: isBeforeOpen(), panel: readyPanel, paperToo: pausesPaper(fleet) });
  const askZerodha = lines.some((l) => l.id === "zerodha");
  useEffect(() => { if (askZerodha) prepareZerodhaLogin(); }, [askZerodha]);
  if (car || !lines.length) return null;
  const act = async (id) => {
    setBusy(id); setError(null);
    let text = null;
    if (id === "trading") {
      try { await setOn(true); } catch (e) { text = `Trading was not turned on. ${guardError(e)}`; }
    } else text = await (id === "zerodha" ? openZerodhaLogin() : loginAngel());
    if (text) setError({ id, text });
    setTimeout(() => setBusy(null), text || id === "trading" ? 0 : 5000);   // a login shows in the next reading, within five seconds
  };
  return (
    <div data-testid="off-notices" style={{ display: "flex", flexDirection: "column", gap: 10, ...style }}>
      {lines.map((l) => (
        <Notice key={l.id} data-off={l.id} tone={l.tone} compact={compact} title={l.title} text={error?.id === l.id ? error.text : l.text}
          action={l.action} busy={busy === l.id} onAction={() => act(l.id)} />
      ))}
    </div>
  );
}
