import { useState, useEffect } from "react";

/**
 * Returns true when the viewport width is below 768px.
 * Updates live on resize so components re-render when the user rotates
 * their device or resizes the browser window.
 *
 * Place at: src/hooks/useIsMobile.js
 *
 * Usage:
 *   import { useIsMobile } from "../hooks/useIsMobile";
 *   const isMobile = useIsMobile();
 */
export function useIsMobile(breakpoint = 768) {
  const [mobile, setMobile] = useState(() => window.innerWidth < breakpoint);

  useEffect(() => {
    const handler = () => setMobile(window.innerWidth < breakpoint);
    window.addEventListener("resize", handler);
    return () => window.removeEventListener("resize", handler);
  }, [breakpoint]);

  return mobile;
}

/* ── UI_FIT_20261225 ── (TD-357) a phone, however it is held: a touch screen whose short side is under 600 px.
   A narrow window on a computer is not one, so it keeps its pages. */
export const isPhone = () => Math.min(window.screen?.width || 9999, window.screen?.height || 9999) < 600
  && !!window.matchMedia?.("(pointer: coarse)").matches;
