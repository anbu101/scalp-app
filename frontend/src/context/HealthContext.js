// frontend/src/context/HealthContext.js — ── UI_SAY_IT_20261225 ── (TD-356)
// What App.jsx reads every 5 s (backend, Zerodha, Angel One), for every page: one reading, so no two places disagree.
import { createContext, useContext } from "react";
export const HealthContext = createContext(null);
export const useHealth = () => useContext(HealthContext) || { loaded: false };
