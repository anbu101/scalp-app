// frontend/src/hooks/useTradingSwitch.js — ── UI_SAY_IT_20261225 ── (TD-356)
//   const { on, setOn } = useTradingSwitch();    on: true | false | null (not read yet);  await setOn(true) saves it
import { useSyncExternalStore } from "react";
import { getGlobalConfig, setGlobalTradeSwitch } from "../api";
import { makeSwitchStore } from "../components/kit/switchStore";

const store = makeSwitchStore({ read: getGlobalConfig, save: setGlobalTradeSwitch });

export function useTradingSwitch() {
  return { on: useSyncExternalStore(store.subscribe, store.get), setOn: store.save, refresh: store.refresh };
}
