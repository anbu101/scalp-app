// frontend/src/components/kit/switchStore.js — ── UI_SAY_IT_20261225 ── (TD-356)
// One shared reading of the Trading switch (global trade_on), so that every place that shows it says the same at the same moment.
//   get()  true | false | null (not read yet)     save(v)  saves it, every place changes at once; throws when it was not saved
// A failed read keeps the last answer. "Paused" is said only after two readings in a row: the backend answers "off" for a single
// call when it cannot read its file (backend/app/config/global_loader.py).
// Plain JS without imports: frontend/scripts/test_kit_state.mjs runs it in node.
export function makeSwitchStore({ read, save, pollMs = 15000, againMs = 1500, timers = globalThis }) {
  let on = null, seq = 0, poll = null;
  const listeners = new Set();
  const set = (v) => { if (v !== on) { on = v; listeners.forEach((f) => f()); } };
  async function load(second) {
    const mine = ++seq;
    let v;
    try { v = (await read())?.trade_on; } catch { return; }
    if (mine !== seq || typeof v !== "boolean") return;   // a newer reading or a save came in between, or an answer without the switch
    if (v === false && on !== false && !second) { timers.setTimeout(() => load(true), againMs); return; }
    set(v);
  }
  return {
    get: () => on,
    refresh: () => load(false),
    subscribe(f) {
      listeners.add(f);
      if (listeners.size === 1) { load(false); poll = timers.setInterval(() => load(false), pollMs); }
      return () => { listeners.delete(f); if (!listeners.size) timers.clearInterval(poll); };
    },
    async save(v) {
      const r = await save(v);
      if (r?.trade_on !== v) throw new Error('{"detail":"The switch still stands as it was. Try again."}');   // read by guardError(), like a refusal of the backend
      seq += 1;
      set(v);
    },
  };
}
