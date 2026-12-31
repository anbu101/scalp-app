/* frontend/src/pages/FleetDay.jsx — ── FLEET_APP_DAY_20261216 ── (TD-263 part 2)
 *
 * The website's Day summary and Health pages inside the app's Fleet page (pages/Fleet.jsx: ?v=day, ?v=health).
 *   Day summary  one day (?day=, or from = to): the fleet's booked and after-charges, a card per machine with its
 *                strategies and open legs. A period (?from=&to=, at most 366 days): Summary (totals, a card per
 *                machine, one row per day) and the seven analytics tabs (?view=kpis|equity|strategies|exits|time|
 *                weekly|monthly), the website's own numbers (monitor_server/app_fleet.py day / day_range, from
 *                pages.range_numbers and day_analytics). Machine ticks (none = all) and the quick picks as on the website.
 *   Health       the nightly health reports, newest first.
 * Read through the app's backend (/api/fleet-view/view/day|health), as the other views. A period that reaches today
 * refreshes every 15 s; another period does not change. Texts from machines are shown as plain text.
 */
import { useEffect, useState } from "react";
import { useIsMobile } from "../hooks/useIsMobile";
import { colors, spacing, typography } from "../tokens";
import { inr, hms, dt, istParts, useFleetData, box, small, mono, linkBtn, h4, field, fieldLabel, tag, Kpi,
  Table, Frame, Waiting, OldLine } from "./fleetKit";   // ── UI_FLEET_20261225 ── OldLine
import { fmtDay, count } from "../components/kit/format";   // ── UI_FLEET_20261225 ── a day in words
import { query, useBadge, Filters, Stale, useKept, useFilterForm } from "./FleetViews";

const LIVE_MS = 15000;     // a day or a period that reaches today

/* day_analytics._pct / _x / _hold. The portal sends percentages and ratios already rounded as the website prints them
   (round(v, 1), round(v, 2)) and hold times in whole minutes, so these only lay them out. */
function fixed(v, nd) {
  const n = Number(v);
  if (v === null || v === undefined || v === "" || !Number.isFinite(n)) return "—";
  return Object.is(n, -0) ? `-${(0).toFixed(nd)}` : n.toFixed(nd);   // Python prints a negative zero as "-0.00"
}
export function pct(v) {
  const s = fixed(v, 1);
  return s === "—" ? s : `${s}%`;
}
export function ratio(v) {
  return fixed(v, 2);
}
export function hold(m) {
  const n = Number(m);
  if (m === null || m === undefined || !Number.isFinite(n)) return "—";
  if (n >= 1440) return `${Math.floor(n / 1440)}d ${Math.floor((n % 1440) / 60)}h`;
  if (n >= 60) return `${Math.floor(n / 60)}h ${String(n % 60).padStart(2, "0")}m`;
  return `${n}m`;
}
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function shortDay(day) {   // "16 Dec 26", the equity curve's dates
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(day || ""));
  return m ? `${m[3]} ${MON[Number(m[2]) - 1]} ${m[1].slice(2)}` : String(day || "");
}

/* pages.money: the rupees, coloured by their rounded sign (a 0.3 is "₹0", not green) */
function M({ v, old }) {   // ── UI_FLEET_20261225 ── old: grey
  const t = inr(v);
  if (t === "—") return <span style={{ color: colors.text.muted }}>—</span>;
  if (old) return <b style={{ ...mono, color: colors.text.muted }}>{t}</b>;
  return <b style={{ ...mono, color: t.startsWith("+") ? colors.profit : t.startsWith("−") ? colors.loss : colors.text.secondary }}>{t}</b>;
}
const mcol = (v) => {
  const t = inr(v);
  return t.startsWith("+") ? colors.profit : t.startsWith("−") ? colors.loss : undefined;
};

function Foot({ children }) {
  return <p style={{ ...small, marginTop: spacing.sm }}>{children}</p>;
}

function MachineTicks({ machines, picked, onTick }) {
  return (
    <div style={{ ...fieldLabel, flexBasis: "100%" }}>Machines <span style={small}>(none ticked = all)</span>
      <div style={{ display: "flex", flexWrap: "wrap", gap: "4px 14px" }}>
        {(machines || []).map((m) => (
          <label key={m.key} style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 13, color: colors.text.primary }}>
            <input type="checkbox" checked={picked.includes(m.key)} onChange={(e) => onTick(m.key, e.target.checked)} />{m.label}
          </label>
        ))}
      </div>
    </div>
  );
}

/* ── the Day summary ── */
export function DayView({ ctx, sp }) {
  const isMobile = useIsMobile();
  const q = query(sp, ["day", "from", "to", "device", "view"]);
  const [live, setLive] = useState(() => {
    const last = sp.get("to") || sp.get("from") || sp.get("day");
    return !last || last >= istParts(Date.now() / 1000).day;
  });
  const { view, error } = useFleetData(`view/day?${q}`, live ? LIVE_MS : 0, ctx.onSignedOut);
  useBadge(ctx, view);
  const d = view?.data;
  useEffect(() => { if (d) setLive(!!d.live); }, [d]);
  const machines = useKept(d?.machines), quick = useKept(d?.quick);   // ── UI_FLEET_20261225 ── they stay while the next answer is on its way
  const shown = d?.filters
    ? { from: d.filters.from, to: d.filters.to, device: [...d.filters.device] }
    : { from: sp.get("from") || sp.get("day") || "", to: sp.get("to") || "", device: sp.getAll("device") };
  // ── UI_FLEET_20261225 ── (TD-358, finding 26) every change applies at once (was: with Show) and keeps the open tab
  const [f, change] = useFilterForm(shown, q, (n) => ctx.go("day", { from: n.from, to: n.to, device: n.device, view: sp.get("view") || "" }, true));
  const go = (patch) => ctx.go("day", { device: shown.device, ...patch });
  const tick = (key, on) => change({ device: on ? [...f.device, key] : f.device.filter((k) => k !== key) });
  const range = d && d.mode === "range";
  const tab = range ? d.view : "summary";
  return (
    <Frame ctx={ctx} tab="day" username={view?.username} fetchedAt={view?.fetched_at}
      every={d && !d.live ? "a past period" : "every 15 s"} webPath={`/day${q ? `?${q}` : ""}`} portal={view?.portal}
      isMobile={isMobile} testId="fleet-day">
      <Filters>
        <label style={fieldLabel}>From
          <input style={field} type="date" value={f.from} max={d?.today} onChange={(e) => change({ from: e.target.value })} />
        </label>
        <label style={fieldLabel}>To
          <input style={field} type="date" value={f.to} max={d?.today} onChange={(e) => change({ to: e.target.value })} />
        </label>
        {(quick || []).map((p) => (
          <button key={p.label} type="button" style={{ ...linkBtn, padding: "8px 12px" }}
            onClick={() => ctx.go("day", { from: p.from, to: p.to, device: f.device })}>{p.label}</button>
        ))}
        <MachineTicks machines={machines} picked={f.device} onTick={tick} />
      </Filters>
      {!d ? <Waiting error={error} /> : (
        <>
          <Stale error={error} fetchedAt={view.fetched_at} />
          {range && (
            <>
              <div style={{ ...small, marginBottom: spacing.sm }}>{fmtDay(d.from, { now: d.now, weekday: false })} to {fmtDay(d.to, { now: d.now, weekday: false })} · {count(d.days_with_summary, "day")} with a summary</div>{/* ── UI_FLEET_20261225 ── days in words */}
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: spacing.md }} role="tablist" data-testid="fleet-day-tabs">
                {(d.views || []).map((t) => {
                  const on = t.key === tab;
                  return (
                    <button key={t.key} type="button" role="tab" aria-selected={on}
                      onClick={() => go({ from: d.from, to: d.to, view: t.key === "summary" ? "" : t.key })}
                      style={{ ...linkBtn, borderRadius: 999, padding: "6px 13px", fontSize: 13,
                        borderColor: on ? colors.primary : colors.border.light, color: on ? colors.text.primary : colors.text.secondary,
                        fontWeight: on ? 700 : 500 }}>{t.label}</button>
                  );
                })}
              </div>
            </>
          )}
          {!range && <OneDay d={d} ctx={ctx} isMobile={isMobile} />}
          {range && tab === "summary" && <Period d={d} ctx={ctx} go={go} isMobile={isMobile} />}
          {range && tab !== "summary" && <Analytics d={d} isMobile={isMobile} />}
        </>
      )}
    </Frame>
  );
}

function Nums({ items, isMobile }) {
  return (
    <div style={{ display: "grid", gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(3, minmax(0, 1fr))", gap: "8px 14px",
      margin: `${spacing.sm}px 0` }}>
      {items.map(([label, node]) => (
        <div key={label} style={{ minWidth: 0 }}>
          <div style={{ ...typography.label, color: colors.text.muted, fontSize: 11 }}>{label}</div>
          <div style={{ ...mono, fontSize: 15, color: colors.text.primary, marginTop: 2 }}>{node}</div>
        </div>
      ))}
    </div>
  );
}

/* ── CHARGES_OPEN_LEGS_20261231 ── (TD-433) pages._open_entry_line; an older portal sends no open_entry and nothing is shown */
function OpenEntry({ o, old }) {
  if (!o || !o.legs) return null;
  return (
    <div style={{ ...small, marginBottom: spacing.sm }} data-testid="open-entry">
      Entry charges on {count(o.legs, "open leg")}: {o.charges === null ? "—" : <M v={-o.charges} old={old} />} · not in Charges yet
    </div>
  );
}
const OPEN_ENTRY_FOOT = "Charges count a leg when it closes. Zerodha bills the entry on the day of the trade, so its own figure also has the entry charges of the legs still open.";

function MachineName({ ctx, k, label }) {
  return (
    <button type="button" onClick={() => ctx.go("machine", { key: k })}
      style={{ ...linkBtn, border: "none", padding: 0, fontSize: 15, fontWeight: 700, color: colors.text.primary }}>{label}</button>
  );
}

function Events({ e }) {
  return <>events streamed: {e.entries} entries, {e.exits} exits, {e.critical} critical</>;
}

/* ── UI_FLEET_20261225 ── (TD-358, finding 11) "5 of 6" when one of the day's machines went quiet (an older portal does not say it) */
const reporting = (t) => (t.reporting !== undefined && t.reporting !== t.machines ? `${t.reporting} of ${t.machines}` : String(t.machines));

/* pages.day_page */
function OneDay({ d, ctx, isMobile }) {
  const t = d.totals;
  return (
    <>
      <div style={{ display: "grid", gap: spacing.md, gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(3, minmax(0, 260px))",
        marginBottom: spacing.md }}>
        <Kpi label="Fleet booked (LIVE)" value={inr(t.booked)} valueColor={mcol(t.booked)} sub="before charges" />
        <Kpi label="After charges" value={inr(t.net)} valueColor={mcol(t.net)} />
        <Kpi label="Machines reporting" value={reporting(t)} />
      </div>
      {t.includes && <div style={{ marginBottom: spacing.md }}><OldLine text={t.includes} /></div>}
      {d.cards.length === 0 ? <div style={{ ...box, ...small }}>No snapshot for this day.</div> : (
        <div style={{ display: "grid", gap: spacing.md, gridTemplateColumns: isMobile ? "1fr" : "repeat(auto-fill, minmax(420px, 1fr))" }}
          data-testid="fleet-day-cards">
          {d.cards.map((c) => (
            <div key={c.key} style={{ ...box, padding: spacing.md }}>
              <MachineName ctx={ctx} k={c.key} label={c.label} />
              <div style={{ ...small, marginTop: 2 }}>last snapshot {hms(c.ts)} IST · <Events e={c.events} /></div>
              <Nums isMobile={isMobile} items={[
                ["Booked (realised)", <M key="k1" v={c.realised} old={c.as_of} />], ["Charges", <M key="k2" v={-c.charges} old={c.as_of} />],
                ["Net after charges", <M key="k3" v={c.net} old={c.as_of} />], ["Closed trades", c.closed_trades ?? "—"],
                ["Open legs", String(c.open_legs)], ["Open P&L (not booked)", c.open_legs ? <M key="k4" v={c.unrealised} old={c.as_of} /> : "—"]]} />
              <OpenEntry o={c.open_entry} old={c.as_of} />
              {c.strategies.length === 0 ? <div style={small}>No live trades.</div> : (
                <Table isMobile={isMobile} rows={c.strategies} rowKey={(r, i) => `${r.name}-${i}`} empty=""
                  cols={[
                    { label: "Strategy", render: (r) => <b style={{ color: colors.text.primary }}>{r.name}</b> },
                    { label: "Closed", right: true, render: (r) => String(r.closed ?? "") },
                    { label: "Booked", right: true, render: (r) => <M v={r.booked} old={c.as_of} /> },
                    { label: "Open legs", right: true, render: (r) => String(r.open_legs || 0) },
                    { label: "Open P&L", right: true, render: (r) => (r.open_legs ? <M v={r.unrealised} old={c.as_of} /> : "—") },
                  ]} />
              )}
            </div>
          ))}
        </div>
      )}
      <Foot>Booked = realised P&L of trades closed that day, before charges (the app's Daily Summary). Open legs are not
        counted in it. {OPEN_ENTRY_FOOT}</Foot>
    </>
  );
}

/* pages.day_range_page, the Summary tab */
function Period({ d, ctx, go, isMobile }) {
  const t = d.totals;
  return (
    <>
      <div style={{ display: "grid", gap: spacing.md, gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(3, minmax(0, 260px))",
        marginBottom: spacing.md }}>
        <Kpi label="Fleet booked (LIVE)" value={inr(t.booked)} valueColor={mcol(t.booked)} sub="before charges" />
        <Kpi label="After charges" value={inr(t.net)} valueColor={mcol(t.net)} />
        <Kpi label="Machines reporting" value={String(t.machines)} />
      </div>
      {t.includes && <div style={{ marginBottom: spacing.md }}><OldLine text={t.includes} /></div>}   {/* ── UI_FLEET_20261225 ── */}
      {d.cards.length === 0 ? <div style={{ ...box, ...small }}>No snapshot in this period.</div> : (
        <div style={{ display: "grid", gap: spacing.md, gridTemplateColumns: isMobile ? "1fr" : "repeat(auto-fill, minmax(420px, 1fr))" }}
          data-testid="fleet-day-cards">
          {d.cards.map((c) => (
            <div key={c.key} style={{ ...box, padding: spacing.md }}>
              <MachineName ctx={ctx} k={c.key} label={c.label} />
              <div style={{ ...small, marginTop: 2 }}>{c.days} day(s) reported · last snapshot {dt(c.last_ts)} IST · <Events e={c.events} /></div>
              <Nums isMobile={isMobile} items={[
                ["Booked (realised)", <M key="k5" v={c.booked} />], ["Charges", <M key="k6" v={-c.charges} />],
                ["Net after charges", <M key="k7" v={c.net} />], ["Closed trades", String(c.closed)],
                ["Days reported", String(c.days)], ["Net per day", c.days ? <M key="k8" v={c.net_per_day} /> : "—"]]} />
              <OpenEntry o={c.open_entry} />
              {c.strategies.length === 0 ? <div style={small}>No live trades.</div> : (
                <Table isMobile={isMobile} rows={c.strategies} rowKey={(r) => r.name} empty=""
                  cols={[
                    { label: "Strategy", render: (r) => <b style={{ color: colors.text.primary }}>{r.name}</b> },
                    { label: "Closed", right: true, render: (r) => String(r.closed) },
                    { label: "Booked", right: true, render: (r) => <M v={r.booked} /> },
                  ]} />
              )}
            </div>
          ))}
        </div>
      )}
      {d.by_day.length > 0 && (
        <div style={{ ...box, padding: spacing.md, marginTop: spacing.md }}>
          <div style={h4}><span>By day <span style={{ textTransform: "none", fontWeight: 400 }}>· newest first · open a day for its open legs</span></span></div>
          <Table isMobile={isMobile} rows={[...d.by_day, { total: true, ...t }]} rowKey={(r) => (r.total ? "total" : r.day)} empty=""
            testId="fleet-day-rows"
            cols={[
              { label: "Day", render: (r) => (r.total ? <b>Total</b> : (
                <button type="button" style={{ ...linkBtn, border: "none", padding: 0, fontSize: 13, color: colors.primary }}
                  onClick={() => go({ day: r.day })}>{fmtDay(r.day, { now: d.now })}</button>)) },   // ── UI_FLEET_20261225 ── was 2026-11-17
              { label: "Machines", right: true, render: (r) => (r.total ? "" : String(r.machines)) },
              { label: "Closed", right: true, render: (r) => (r.total ? <b>{r.closed}</b> : String(r.closed)) },
              { label: "Booked", right: true, render: (r) => <M v={r.booked} /> },
              { label: "Charges", right: true, render: (r) => <M v={-r.charges} /> },
              { label: "Net after charges", right: true, render: (r) => <M v={r.net} /> },
            ]} />
        </div>
      )}
      <Foot>Booked = realised P&L of trades closed in the period, before charges: each day's Daily Summary (the machine's
        last snapshot of that day) added up. Open legs are not counted; open a single day to see them. {OPEN_ENTRY_FOOT}</Foot>
    </>
  );
}

/* day_analytics.render, one tab */
function Analytics({ d, isMobile }) {
  const a = d.analytics || {};
  const src = d.source || { ledger: [], other: [] };   /* ── STATEMENT_20261224 ── ledger_by "exit" = by the day closed (DEF-247); a portal not updated yet still counts by the day entered */
  const ledgerNote = src.ledger.length > 0 && (
    <Foot>Read from each machine's own trade database, as its Analytics page reads it: every closed LIVE leg, counted on
      the day it {d.ledger_by === "exit" ? <b>closed</b> : <>was <b>entered</b></>}; net = gross − charges (booked, else the Zerodha model). Legs of one group are one
      trade. Machines: {src.ledger.join(", ")}.
      {src.other.length > 0 && ` ${src.other.join(", ")}: no ledger yet (older app), so its Daily Summary and trade legs, counted on the day trades closed.`}</Foot>
  );
  if (a.empty) return <div style={{ ...box, ...small }} data-testid="fleet-day-empty">{a.empty}</div>;
  const baseNote = ledgerNote || (
    <Foot>By day = each machine's Daily Summary (its last snapshot of the day), net = booked − charges. By trade = the
      trade legs closed in the period, net after charges where the machine has them; legs of one strategy entered in the
      same second are one trade. Open legs are not counted.</Foot>);
  const tbl = (rows, cols, key) => (
    <div style={{ ...box, padding: spacing.md }}>
      <Table isMobile={isMobile} rows={rows} rowKey={key} empty="" cols={cols} testId="fleet-day-rows" />
    </div>
  );
  if (a.kpis) {
    const k = a.kpis;
    const money = (label, v, sub) => <Kpi key={label} label={label} value={v === null || v === undefined ? "—" : inr(v)} valueColor={mcol(v)} sub={sub} />;
    const plain = (label, v, sub) => <Kpi key={label} label={label} value={v} sub={sub} />;
    const grid = { display: "grid", gap: spacing.sm, gridTemplateColumns: isMobile ? "1fr 1fr" : "repeat(auto-fill, minmax(200px, 1fr))" };
    return (
      <div data-testid="fleet-day-kpis">
        <div style={{ ...box, padding: spacing.md }}>
          <div style={h4}><span>By day</span></div>
          <div style={grid}>
            {money("Net after charges", k.net, `booked ${inr(k.booked)} · charges ${inr(-k.charges)}`)}
            {plain("Trading days", String(k.days), `${k.win_days} up · ${k.loss_days} down`)}
            {plain("Win days", pct(k.win_day_pct))}
            {money("Avg per trading day", k.avg_day)}
            {money("Avg up day", k.avg_win_day)}
            {money("Avg down day", k.avg_loss_day)}
            {money("Best day", k.best ? k.best.net : null, k.best ? fmtDay(k.best.day, { now: d.now }) : "")}   {/* ── UI_FLEET_20261225 ── days in words */}
            {money("Worst day", k.worst ? k.worst.net : null, k.worst ? fmtDay(k.worst.day, { now: d.now }) : "")}
            {plain("Profit factor (days)", ratio(k.pf_days))}
            {k.dd ? money("Max drawdown", -k.dd, `${k.dd_peak_day ? fmtDay(k.dd_peak_day, { now: d.now }) : "start"} → ${fmtDay(k.dd_low_day, { now: d.now })}`) : plain("Max drawdown", "₹0")}
            {plain("Return ÷ Max DD", ratio(k.ret_dd))}
            {plain("Up / down streak (days)", `${k.win_streak} / ${k.loss_streak}`)}
          </div>
        </div>
        <div style={{ ...box, padding: spacing.md, marginTop: spacing.md }}>
          <div style={h4}><span>By trade</span></div>
          <div style={grid}>
            {plain("Trades", String(k.trades), `net ${inr(k.t_net)}`)}
            {plain("Win rate", pct(k.t_win_pct))}
            {money("Expectancy / trade", k.expectancy)}
            {plain("Profit factor (trades)", ratio(k.pf_trades))}
            {plain("Win / Loss size", ratio(k.win_loss_size),
              `avg win ${k.avg_win === null ? "—" : inr(k.avg_win)} · avg loss ${k.avg_loss === null ? "—" : inr(k.avg_loss)}`)}
            {money("Largest win", k.largest_win)}
            {money("Largest loss", k.largest_loss)}
            {plain("Max win / loss streak", `${k.t_win_streak} / ${k.t_loss_streak}`)}
            {plain("Avg hold", hold(k.avg_hold_min), `median ${hold(k.median_hold_min)}`)}
            {plain("Avg hold (wins)", hold(k.avg_hold_win_min))}
            {plain("Avg hold (losses)", hold(k.avg_hold_loss_min))}
          </div>
        </div>
        {baseNote}
      </div>
    );
  }
  if (a.equity) {
    return (
      <div data-testid="fleet-day-equity">
        <div style={{ ...box, padding: spacing.md }}>
          <div style={{ ...h4, justifyContent: "space-between" }}>
            <span>Equity curve <span style={{ textTransform: "none", fontWeight: 400 }}>· net after charges, day by day</span></span>
            <span style={{ textTransform: "none" }}>End: <M v={a.end} /></span>
          </div>
          <Equity days={a.equity} />
        </div>
        <div style={{ ...box, padding: spacing.md, marginTop: spacing.md }}>
          <div style={h4}><span>Drawdown <span style={{ textTransform: "none", fontWeight: 400 }}>· below the last high</span></span></div>
          <Drawdown days={a.equity} />
        </div>
        {baseNote}
      </div>
    );
  }
  if (a.strategies) {
    return (
      <>
        {tbl(a.strategies, [
          { label: "Strategy", render: (r) => <b style={{ color: colors.text.primary }}>{r.name}</b> },
          { label: "Closed", right: true, render: (r) => String(r.closed) },
          { label: "Booked", right: true, render: (r) => <M v={r.booked} /> },
          { label: "Days", right: true, render: (r) => String(r.days) },
          { label: "Win days", right: true, render: (r) => pct(r.win_days_pct) },
          { label: "Best day", right: true, render: (r) => <M v={r.best} /> },
          { label: "Worst day", right: true, render: (r) => <M v={r.worst} /> },
          { label: "Trades", right: true, render: (r) => String(r.trades) },
          { label: "Win rate", right: true, render: (r) => pct(r.win_pct) },
          { label: "Net (trades)", right: true, render: (r) => (r.trades ? <M v={r.t_net} /> : "—") },
        ], (r) => r.name)}
        <Foot>Closed, Booked, days: Daily Summary, before charges. Trades, Win rate, Net: trade legs, after charges.</Foot>
        {ledgerNote}
      </>
    );
  }
  if (a.exits) {
    return (
      <>
        {tbl(a.exits, [
          { label: "Exit reason", render: (r) => <b style={{ color: colors.text.primary }}>{r.reason}</b> },
          { label: "Legs", right: true, render: (r) => String(r.legs) },
          { label: "Won", right: true, render: (r) => pct(r.won_pct) },
          { label: "Net", right: true, render: (r) => <M v={r.net} /> },
          { label: "Avg / leg", right: true, render: (r) => <M v={r.avg} /> },
        ], (r) => r.reason)}
        <Foot>Every closed leg, by the reason it closed; net after charges where the machine has them.</Foot>
        {ledgerNote}
      </>
    );
  }
  if (a.hours) {
    const cols = (head) => [
      { label: head, render: (r) => <b style={{ color: colors.text.primary }}>{r.label}</b> },
      { label: "Trades", right: true, render: (r) => String(r.trades) },
      { label: "Win rate", right: true, render: (r) => pct(r.win_pct) },
      { label: "Net", right: true, render: (r) => <M v={r.net} /> },
      { label: "Avg / trade", right: true, render: (r) => <M v={r.avg} /> },
    ];
    return (
      <>
        <div style={{ ...h4, marginTop: 0 }}><span>Entry hour</span></div>
        {tbl(a.hours, cols("Entry hour"), (r) => r.label)}
        <div style={{ ...h4, marginTop: spacing.md }}><span>Weekday</span></div>
        {tbl(a.weekdays, cols("Weekday"), (r) => r.label)}
        <Foot>Trades by the hour and weekday they were entered (IST); net after charges.</Foot>
        {ledgerNote}
      </>
    );
  }
  if (a.periods) {
    return (
      <>
        {tbl(a.periods, [
          { label: d.view === "weekly" ? "Week" : "Month", render: (r) => <b style={{ color: colors.text.primary }}>{r.label}</b> },
          { label: "Trading days", right: true, render: (r) => String(r.days) },
          { label: "Up / down days", right: true, render: (r) => `${r.win_days} / ${r.loss_days}` },
          { label: "Closed", right: true, render: (r) => String(r.closed) },
          { label: "Booked", right: true, render: (r) => <M v={r.booked} /> },
          { label: "Charges", right: true, render: (r) => <M v={-r.charges} /> },
          { label: "Net after charges", right: true, render: (r) => <M v={r.net} /> },
          { label: "Running net", right: true, render: (r) => <M v={r.cum} /> },
        ], (r) => r.label)}
        <Foot>From each machine's Daily Summary, newest first.</Foot>
        {ledgerNote}
      </>
    );
  }
  return null;
}

/* day_analytics.equity_svg: the running net after charges, one point a day, and the drawdown under it */
function curve(days) {
  let run = 0, peak = 0;
  const eq = [], dds = [];
  for (const d of days) {
    run += Number(d.net) || 0;
    peak = Math.max(peak, run);
    eq.push(run);
    dds.push(run - peak);
  }
  return { eq, dds };
}
const W = 1000, L = 92, R = 14;
const X = (i, n) => L + (n > 1 ? (i / (n - 1)) * (W - L - R) : (W - L - R) / 2);

function Equity({ days }) {
  const { eq } = curve(days);
  const H = 300, T = 14, B = 30;
  const lo = Math.min(...eq, 0), hi = Math.max(...eq, 0), rng = hi - lo || 1, n = eq.length;
  const Y = (v) => T + ((hi - v) / rng) * (H - T - B);
  const line = `M${eq.map((v, i) => `${X(i, n).toFixed(1)},${Y(v).toFixed(1)}`).join(" L")}`;
  const col = eq[n - 1] >= 0 ? colors.profit : colors.loss;
  const ticks = [...new Set([0, Math.floor(n / 2), n - 1])].sort((a, b) => a - b);
  const grid = [...new Set([hi, lo, 0])].sort((a, b) => a - b);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", height: "auto", display: "block" }} role="img" aria-label="Equity curve">
      {grid.map((v) => (
        <g key={`g${v}`}>
          <line x1={L} x2={W - R} y1={Y(v)} y2={Y(v)} stroke={colors.border.medium} strokeDasharray="2 4" />
          <text x={L - 8} y={Y(v) + 4} textAnchor="end" fill={colors.text.muted} fontSize="12">{inr(v, false)}</text>
        </g>
      ))}
      <path d={`${line} L${X(n - 1, n).toFixed(1)},${Y(0).toFixed(1)} L${X(0, n).toFixed(1)},${Y(0).toFixed(1)} Z`} fill={col} fillOpacity="0.12" />
      <path d={line} fill="none" stroke={col} strokeWidth="2.2" strokeLinejoin="round" />
      <circle cx={X(n - 1, n)} cy={Y(eq[n - 1])} r="4" fill={col} />
      {ticks.map((i) => <text key={`t${i}`} x={X(i, n)} y={H - 8} textAnchor="middle" fill={colors.text.muted} fontSize="12">{shortDay(days[i].day)}</text>)}
    </svg>
  );
}

function Drawdown({ days }) {
  const { dds } = curve(days);
  const H = 110, n = dds.length;
  const dlo = Math.min(...dds, 0) || -1;
  const Y = (v) => 10 + (v / dlo) * (H - 20);
  const line = `M${dds.map((v, i) => `${X(i, n).toFixed(1)},${Y(v).toFixed(1)}`).join(" L")}`;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", height: "auto", display: "block" }} role="img" aria-label="Drawdown">
      <line x1={L} x2={W - R} y1="10" y2="10" stroke={colors.border.medium} />
      <text x={L - 8} y="14" textAnchor="end" fill={colors.text.muted} fontSize="12">₹0</text>
      <text x={L - 8} y={H - 6} textAnchor="end" fill={colors.text.muted} fontSize="12">{inr(dlo)}</text>
      <path d={`${line} L${X(n - 1, n).toFixed(1)},10 L${X(0, n).toFixed(1)},10 Z`} fill={colors.loss} fillOpacity="0.25" />
      <path d={line} fill="none" stroke={colors.loss} strokeWidth="1.6" />
    </svg>
  );
}

/* ── Health: pages.health_page ── */
export function HealthView({ ctx }) {
  const isMobile = useIsMobile();
  const { view, error } = useFleetData("view/health", 0, ctx.onSignedOut);
  useBadge(ctx, view);
  const d = view?.data;
  return (
    <Frame ctx={ctx} tab="health" username={view?.username} fetchedAt={view?.fetched_at} every="nightly reports"
      webPath="/health" portal={view?.portal} isMobile={isMobile} testId="fleet-health">
      {!d ? <Waiting error={error} /> : (
        <>
          <Stale error={error} fetchedAt={view.fetched_at} />
          {d.reports.length === 0
            ? <div style={{ ...box, ...small }}>No health report yet. Each evening after the close a scheduled Claude task reads
              every machine's alerts and day log and writes one here.</div>
            : d.reports.map((r) => (
              <div key={r.id} style={{ ...box, padding: spacing.md, marginBottom: spacing.md }} data-testid="fleet-health-report">
                <div style={{ ...typography.label, color: colors.text.primary }}>
                  {fmtDay(r.day, { now: d.now })} · {r.ok} ok, {r.attention} need attention{" "}
                  <span style={{ color: colors.text.muted, fontWeight: 400, textTransform: "none" }}>· by {r.author} at {dt(r.created)}</span>
                </div>
                <p style={{ fontSize: 13, color: colors.text.secondary, margin: `${spacing.sm}px 0` }}>{r.summary}</p>
                <Table isMobile={isMobile} rows={r.machines} rowKey={(m, i) => `${m.key}-${i}`} empty=""
                  cols={[
                    { label: "Machine", render: (m) => (m.key ? (
                      <button type="button" style={{ ...linkBtn, border: "none", padding: 0, fontSize: 13, color: colors.text.primary }}
                        onClick={() => ctx.go("machine", { key: m.key })}><b>{m.label}</b></button>) : <b>{m.label}</b>) },
                    { label: "Status", render: (m) => <span style={tag(m.status === "attention" ? colors.danger : colors.success)}>
                      {m.status === "attention" ? "attention" : "ok"}</span> },
                    { label: "What happened · cause · fix", wrap: true, render: (m) => m.text },
                  ]} />
              </div>
            ))}
          <Foot>Written by a scheduled Claude task from each machine's alerts and day log. It never changes a machine: a fix is
            applied by an admin through the machine's Support page.</Foot>
        </>
      )}
    </Frame>
  );
}
