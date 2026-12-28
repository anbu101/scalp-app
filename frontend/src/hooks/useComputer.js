// frontend/src/hooks/useComputer.js — ── UI_CHECK_20261228 ── (TD-393, DEF-364)
// Which computer this page belongs to. Two Scalps open side by side on one phone (a Mac and a server) looked exactly the same.
// The name is the one its licence was given in License Admin; "" while it is not read, or when it has none.
import { useEffect } from "react";
import { useEntitlements } from "./useEntitlements";

export function useComputer() {
  const name = String(useEntitlements().license?.label || "").trim();
  useEffect(() => { document.title = name ? `${name} · Scalp Terminal` : "Scalp Terminal"; }, [name]);   // the browser's list of open pages
  return name;
}
/** whose figures the bottom line shows: every position in the broker account, never a paper trade */
export const atBroker = (health) => (health?.angelConfigured ? "at your brokers" : "at Zerodha");
