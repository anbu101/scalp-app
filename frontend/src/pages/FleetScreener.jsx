/* frontend/src/pages/FleetScreener.jsx — ── STOCK_SCREENER_20261231 ── (TD-434)
 *
 * The website's Stock screener inside the app's Fleet page (pages/Fleet.jsx: ?v=screener&day=&any=1). The scan, the rules and
 * the words are the portal's (monitor_server/screener.py, pages.screener_page); this page only lays them out.
 */
import { useIsMobile } from "../hooks/useIsMobile";
import { colors, spacing, typography } from "../tokens";
import { fmtDay, fmtPct, fmtPrice, count } from "../components/kit/format";
import { hm, useFleetData, openExternal, box, small, linkBtn, h4, field, fieldLabel, tag, Table, Frame, Waiting, OldLine } from "./fleetKit";
import { query, useBadge, Filters, Stale, useKept } from "./FleetViews";

const SCREENER_MS = 15000;   // the portal reads the market every 3 minutes

const pc = (v) => fmtPct(v, { sign: true });

function columns(s, live) {
  const high = s.id === "HIGH";
  const dim = (r, x) => <span style={{ color: r.on_now ? undefined : colors.text.muted }}>{x}</span>;
  return [
    { label: "Stock", render: (r) => (
      <span>
        <button type="button" style={{ ...linkBtn, border: "none", padding: 0, fontSize: 13, color: r.on_now ? colors.text.primary : colors.text.muted }}
          onClick={() => openExternal(r.chart)}><b>{r.symbol}</b> ↗</button>
        {r.fund && <span style={tag(colors.text.muted)}>fund</span>}
        {r.name && <span style={{ ...small, display: "block" }}>{r.name}</span>}
      </span>) },
    { label: "Matched", render: (r) => dim(r, hm(r.ts)) },
    { label: "Price then", right: true, render: (r) => dim(r, fmtPrice(r.px)) },
    { label: live ? "Last price" : "Close", right: true, render: (r) => dim(r, <>{fmtPrice(r.last)}<span style={{ ...small, display: "block" }}>{pc(r.pct)} {live ? "today" : "that day"}</span></>) },
    { label: "Since the match", right: true, render: (r) => dim(r, pc(r.since)) },
    { label: "Volume", right: true, render: (r) => dim(r, `${r.volx.toFixed(1)}×`) },
    { label: "RSI", right: true, render: (r) => dim(r, r.rsi.toFixed(0)) },
    high
      ? { label: "Old high", right: true, render: (r) => dim(r, <>{fmtPrice(r.top)}<span style={{ ...small, display: "block" }}>
        {r.whole ? fmtDay(r.top_day) : "last 15 months only"}</span></>) }
      : { label: "ADX", right: true, render: (r) => dim(r, r.adx.toFixed(0)) },
    { label: `Matches ${live ? "now" : "at the end"}`, render: (r) => dim(r, r.on_now ? "yes" : "no longer") },
  ];
}

export function ScreenerView({ ctx, sp }) {
  const isMobile = useIsMobile();
  const stack = useIsMobile(1100);
  const q = query(sp, ["day", "any"]);
  const { view, error, notFound } = useFleetData(`view/screener?${q}`, SCREENER_MS, ctx.onSignedOut);
  useBadge(ctx, view);
  const d = view?.data;
  const days = useKept(d?.days);
  const today = useKept(d?.today);
  const day = d?.day || sp.get("day") || today || "";
  const any = d ? (d.wide ? "1" : "") : sp.get("any") || "";
  const set = (patch) => {
    const n = { day, any, ...patch };
    ctx.go("screener", { ...n, day: n.day === today ? "" : n.day }, true);
  };
  return (
    <Frame ctx={ctx} tab="screener" username={view?.username} fetchedAt={view?.fetched_at} every="NSE stocks"
      webPath={`/screener${q ? `?${q}` : ""}`} portal={view?.portal} isMobile={isMobile} testId="fleet-screener">
      <Filters>
        <label style={fieldLabel}>Day
          <select style={field} value={day} onChange={(e) => set({ day: e.target.value })}>
            {(days || (day ? [day] : [])).map((x) => <option key={x} value={x}>{x === today ? "Today" : fmtDay(x)}</option>)}
          </select>
        </label>
        <label style={fieldLabel}>20 EMA crossover
          <select style={field} value={any} onChange={(e) => set({ any: e.target.value })}>
            <option value="">In the last finished hour</option>
            <option value="1">Any time today</option>
          </select>
        </label>
      </Filters>
      {!d ? <Waiting error={error} notFound={notFound} onBack={() => ctx.go("")} /> : (
        <>
          <Stale error={error} fetchedAt={view.fetched_at} />
          <div style={{ ...small, marginBottom: spacing.sm }} data-testid="screener-head">{d.head}</div>
          {d.notes.map((n) => <OldLine key={n} text={n} testId="screener-note" />)}
          {d.screens.map((s) => (
            <div key={s.id} style={{ ...box, padding: spacing.md, marginTop: spacing.md }} data-testid={`screen-${s.id}`}>
              <div style={{ ...h4, marginBottom: 4 }}><span>{s.name}</span><span>{count(s.rows.length, "stock")}</span></div>
              <p style={{ ...typography.bodySmall, color: colors.text.muted, margin: `0 0 ${spacing.sm}px`, maxWidth: "110ch" }}>{s.rule}</p>
              <Table isMobile={stack} rows={s.rows} rowKey={(r) => r.symbol} cols={columns(s, d.day === d.today)}
                empty={`No stock has matched ${d.day === d.today ? "so far today" : "on this day"}.`} />
            </div>
          ))}
          <div style={{ ...small, marginTop: spacing.md }}>{d.foot}</div>
        </>
      )}
    </Frame>
  );
}
