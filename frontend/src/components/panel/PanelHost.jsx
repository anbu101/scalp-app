// frontend/src/components/panel/PanelHost.jsx — ── UI_ONE_LOOK_20261225 ── (TD-360, findings 10 and 29)
// One strategy on the Dashboard: what it reads (usePanelState), its model (models.js), the panel with the buttons that close (CloseTrade), and
// under it the closed positions of the six strategies whose old panel brought its own list (the page draws that list for the others).
// Bobbin and Baobab keep their own panel, a chart (children): the same head and the same buttons stand above it.
import { memo, useCallback, useEffect, useMemo, useState } from "react";
import { setTradeSideMode } from "../../api";
import { getApiBase } from "../../api/base";
import { useEntitlements } from "../../hooks/useEntitlements";
import { useIsMobile } from "../../hooks/useIsMobile";
import { stratName } from "../../strategies/displayNames";
import { colors, spacing } from "../../tokens";
import ClosedRecent, { groupSpreadLegs, isTodayIST, useClosedGroups } from "../ClosedRecent";
import { SELF_RENDERING } from "../ClosedRecentFor";
import { Segmented } from "../kit/ui";
import { useClose } from "./CloseTrade";
import StrategyPanel from "./StrategyPanel";
import { hasModel, modelOf, rowModel } from "./models";
import { usePanelState } from "./usePanelState";
import { idWords } from "./words";

/** The list of the old panel, with its figures. It is drawn again when an answer has come, not at each price. */
const Closed = memo(function Closed({ id, admin, phone, trades, closed, net }) {
  const condor = id.startsWith("IC_"), own = useClosedGroups(condor ? `${getApiBase()}/api/ic/${id}/closed` : null);
  const rows = useMemo(() => (trades ? groupSpreadLegs(trades) : (closed || []).map((g) => ({ ...g, kind: g.direction === "SHORT" ? "S" : "L", label: g.symbol, sub: admin && g.has_wing ? "with its protection leg" : null }))), [trades, closed, admin]);
  const today = useMemo(() => (trades ? trades.filter((t) => t.status === "CLOSED" && isTodayIST(t.exit_ts)).reduce((s, t) => s + (t.net_pnl || 0), 0) : net ?? 0), [trades, net]);
  const words = condor ? { entryLabel: "Credit", exitLabel: "Debit" } : trades ? { sizeLabel: "Qty", entryLabel: "Sold @", exitLabel: "Covered @" } : { strategyId: id };
  return <ClosedRecent {...words} groups={condor ? own.groups : rows} todayNet={condor ? own.today_net : today} showParams={admin} emptyText={!condor || own.loaded ? "No closed positions yet." : "Loading closed positions…"} style={phone ? undefined : { margin: `${spacing.md}px 0` }} />;   // the phone's column has its own gaps
});

/** Scala trades calls, puts or both: the switch and the call of its old panel. */
function Sides({ side, phone }) {
  const [now, setNow] = useState(null), [bad, setBad] = useState(false);
  useEffect(() => { setNow(null); }, [side]);
  const pick = async (v) => { setNow(v); setBad(false); try { await setTradeSideMode(v); } catch { setNow(null); setBad(true); } };
  return (
    <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: "6px 12px", marginTop: 10, fontSize: 13, color: colors.text.tertiary }}>
      <Segmented label="What it trades" big={phone} options={[["BOTH", "Calls and puts"], ["CE", "Only calls"], ["PE", "Only puts"]]} value={now || side} onChange={pick} />
      {bad && <span role="alert" style={{ color: colors.loss }}>Not changed. Try again.</span>}
    </div>
  );
}

/** rows: the Dashboard's rows of today; null while the page has none. onClosed: something was closed, so the mode may have changed. */
export default function PanelHost({ strategyId: id, accent, ltpMap, mode, rows, onClosed, children }) {
  const { isAdminUi: admin } = useEntitlements(), phone = useIsMobile(), chart = !hasModel(id), name = stratName(id, false);
  const { data, readAt, failed, reload } = usePanelState(id, admin);
  const ctx = { admin, name, ltp: ltpMap, now: Date.now(), mode, rows, readAt, failed }, m = chart ? rowModel(id, ctx) : modelOf(id, data, ctx);
  const onDone = useCallback(() => { reload(); onClosed?.(); }, [reload, onClosed]);
  const close = useClose({ id, name, admin, m, phone, onDone });
  const wait = chart ? "" : failed ? "cannot be read right now, the app tries again every few seconds" : "Loading…";
  return (
    <>
      <div style={{ flex: "0 0 auto", minWidth: 0, marginBottom: chart ? spacing.sm : 0 }}>
        <StrategyPanel id={id} idText={admin ? idWords(id) : ""} name={name} accent={accent} mode={mode} m={m} wait={wait} phone={phone} end={close.end}
          extra={admin && id === "SCALP_V1" && data?.side ? <Sides side={data.side} phone={phone} /> : null}>{close.row}</StrategyPanel>
      </div>
      {children}
      {SELF_RENDERING.has(id) && (data || id.startsWith("IC_")) && <Closed id={id} admin={admin} phone={phone} trades={data?.trades} closed={data?.closed} net={data?.today_net} />}
    </>
  );
}
