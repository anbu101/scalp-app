// frontend/src/hooks/useFit.js — ── UI_FIT_20261225 ── (TD-357)
// A bar that must stay on one line gets shorter forms, 0 = everything … max = the least it may show. It starts at `base`
// and goes one step shorter while its content is wider than itself, before the picture is drawn, so nothing jumps.
// `key` names what the form depends on (window width, the words shown): a new key starts again at `base`.
// Figures are left out of the key on purpose: a P&L that grows a digit may make the bar shorter, but one that shrinks
// again does not bring the longer form back until the window or the words change.
import { useEffect, useLayoutEffect, useState } from "react";

export function useFit(ref, base, max, key) {
  const [at, setAt] = useState({ key, step: base });
  const [, look] = useState(0);
  const step = at.key === key ? Math.max(at.step, base) : base;
  useLayoutEffect(() => {
    const el = ref.current;
    if (el && step < max && el.scrollWidth > el.clientWidth + 1) setAt({ key, step: step + 1 });
  });
  useEffect(() => {                          // a part that grows by itself (the P&L) is measured again
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(() => look((n) => n + 1));
    [...el.children].forEach((c) => ro.observe(c));
    return () => ro.disconnect();
  }, [ref, step, key]);
  return step;
}
