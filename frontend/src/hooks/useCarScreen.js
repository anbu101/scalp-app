// frontend/src/hooks/useCarScreen.js — ── CAR_SCREEN_20261223 ──
// A car display (CarPlay through a browser app such as DashTV) gives the page about 280 × 240 points
// (measured on Anbu's Baleno, 23 Dec 2026; the whole CarPlay screen is 400 × 240). No phone or tablet
// is that short, so size alone decides: at most 480 wide AND at most 300 tall.
//
// What the app does there (App.jsx, CalmDashboard, CalmHero, index.css [data-car]):
//   · the page is zoomed out to phone density (360 px across), because a point on a car display is over
//     twice the size of a point on a phone
//   · one slim bottom bar (tab icons + today's total) replaces the P&L strip and the tab bar
//   · the Dashboard's top is tightened, so the big number shows without scrolling
import { useEffect, useLayoutEffect, useState } from "react";

export const CAR_MAX_W = 480, CAR_MAX_H = 300, CAR_LAYOUT_W = 360;

export const isCarSize = (w, h) => w > 0 && h > 0 && w <= CAR_MAX_W && h <= CAR_MAX_H;
export const carZoom = (w) => Math.max(0.7, Math.min(1, w / CAR_LAYOUT_W));

const typing = () => /^(input|textarea|select)$/i.test(document.activeElement?.tagName || "");

export function useCarScreen() {
  const [car, setCar] = useState(() => isCarSize(window.innerWidth, window.innerHeight));
  useEffect(() => {
    const h = () => {
      const now = isCarSize(window.innerWidth, window.innerHeight);
      // an Android keyboard shortens the window while a field has the focus: that is not a car
      if (now && typing()) return;
      setCar(now);
    };
    window.addEventListener("resize", h);
    return () => window.removeEventListener("resize", h);
  }, []);
  return car;
}

/* App.jsx only: puts the zoom and the data-car mark on <html>, and takes both away again */
export function useCarPage(car) {
  useLayoutEffect(() => {
    const el = document.documentElement;
    if (!car) return undefined;
    const fit = () => { el.style.zoom = String(carZoom(window.innerWidth)); };
    el.setAttribute("data-car", "1");
    fit();
    window.addEventListener("resize", fit);
    return () => { window.removeEventListener("resize", fit); el.removeAttribute("data-car"); el.style.zoom = ""; };
  }, [car]);
}
