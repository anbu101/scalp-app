// frontend/src/components/panel/choice.js — ── UI_ONE_LOOK_20261225 ── (TD-360, finding 29) which strategy panel this device shows:
// the one panel ("new"), or the old one of each strategy for one more version. Chosen in Settings, read when the Dashboard opens.
const KEY = "scalp.panel";
export const panelChoice = () => { try { return localStorage.getItem(KEY) === "old" ? "old" : "new"; } catch { return "new"; } };
export const choosePanel = (v) => { try { localStorage.setItem(KEY, v); } catch { /* a browser that keeps nothing: the new one */ } };
