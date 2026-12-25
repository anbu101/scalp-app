// frontend/src/components/fleet/TodayStrip.jsx
//
// ── FLEET_TODAY_STRIP_20261015 ── one number per strategy, explained.
//
// The "Traded today" row and a strategy's own panel measure different things:
//   row   = EVERYTHING the strategy did today — legs open now + every leg
//           closed today, including a carried position closed this morning;
//           gross, charges in their own column;
//   panel = the CURRENT position, from its own entry.
// Shown side by side with no explanation they read as two answers to one
// question (IC V2, 15 Oct: +1,04,293 vs +95,290 — the gap was yesterday's
// position closed at 09:16). This strip sits directly above the focused
// panel, repeats the row's numbers from the SAME /api/fleet/today payload
// (so it can never disagree with the table) and says in words what the panel
// below measures.

//
// ── UI_ONE_LOOK_20261225 ── (TD-360, finding 31) one line in plain words, no monospace: today's figure, how much of it was
// closed earlier (that is why the trade's own P&L below is another number), and what is left of it after charges.
import { SPACE, COLOR, TYPE, tone } from "./dash";   // ── DASH_SYSTEM_20261117 ──
import { count, fmtMoney, fmtTime } from "../kit/format";

/** today's figure and the words behind it. A leg that never had a price is not in the figure, and the line says so. */
export function todayWords(r) {
  const closed = Number(r.closed_trades || 0), open = Number(r.open_legs || 0), waits = open > 0 && r.ltp_missing > 0, say = [];
  if (open && closed) say.push(`${fmtMoney(r.realised)} of it closed earlier`);
  if (open && r.carried) say.push(closed ? "the open trade counts from its entry" : "counted from the trade's entry");
  if (!open) say.push(closed ? `${count(closed, "trade")} closed, nothing open now` : "nothing traded");
  if (waits) say.push(`${count(r.ltp_missing, "leg")} without a price yet`);
  else if (r.marks_stale > 0) say.push(`prices from ${fmtTime(r.mark_asof)}`);
  if (r.charges > 0) say.push(`${fmtMoney(r.net)} after ${fmtMoney(r.charges, { sign: false })} of charges`);
  return { figure: waits && !closed ? null : waits ? r.realised : r.gross, say };
}

export default function TodayStrip({ rows = [], name, compact = false }) {
  if (!rows.length) return null;
  return (
    <div data-testid="today-strip" data-dash-part="strip" style={{ marginBottom: SPACE.md }}>
      {rows.map((r) => {
        const { figure, say } = todayWords(r);
        return (
          <div key={r.key} style={{ display: "flex", alignItems: "baseline", flexWrap: "wrap", gap: `0 ${compact ? SPACE.sm : SPACE.md}px`, ...TYPE.body, color: COLOR.muted, fontVariantNumeric: "tabular-nums", minWidth: 0 }}>
            <span style={{ ...TYPE.title, color: COLOR.ink }}>{name}</span><span>today, {r.book === "LIVE" ? "live" : "paper"}</span>
            <span style={{ ...TYPE.title, color: tone(figure || 0) }}>{fmtMoney(figure)}</span>
            <span style={{ minWidth: 0 }}>{say.join(" · ")}</span>
          </div>
        );
      })}
    </div>
  );
}
