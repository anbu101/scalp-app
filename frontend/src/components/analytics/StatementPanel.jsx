/* frontend/src/components/analytics/StatementPanel.jsx — ── STATEMENT_20261224 ── (TD-345)
   Analytics → Statement (LIVE) and Trades → Statement (PAPER): one month's realised result and the return on the capital the user typed, per
   strategy and per day, with its financial year. LIVE and PAPER are separate statements, never added together. The numbers, the CSV and
   the print page all come from /api/statement (codenames only, so every licence sees its own).
   The CSV and the print page open in the computer's browser: the app's own window can neither save a file nor print. */
import React, { useCallback, useEffect, useRef, useState } from "react";
import { getApiBase } from "../../api/base";
import { useIsMobile } from "../../hooks/useIsMobile";
import { openExternal } from "../../pages/fleetKit";
import { colors, spacing } from "../../tokens";
import { Button, Notice, cardStyle } from "../kit/ui";
import { count, fmtMoney, fmtPct, toneOf } from "../kit/format";
import { whole } from "../trades/TradeList";

/* ── UI_TRADES_20261225 ── (TD-359) money, percentages, colours, buttons and cards of the shared kit, as on the rest of the two pages. The
   dates are the panel's own: a statement names the year, also this one. */
const plain = (v) => fmtMoney(v, { sign: false });
const cost = (r) => `${r.est ? "≈" : ""}${plain(r.charges)}`;
const pct = (v) => fmtPct(v, { sign: true, dp: 2 });
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dm = (iso) => `${Number(iso.slice(8))} ${MONTHS[Number(iso.slice(5, 7)) - 1]}`;
const day = (iso) => `${dm(iso)} ${iso.slice(0, 4)}`;
const my = (iso) => `${MONTHS[Number(iso.slice(5, 7)) - 1]} ${iso.slice(0, 4)}`;
/* "25,00,000", "₹ 25 00 000" → 2500000; anything else → NaN */
export const amountOf = (text) => { const t = String(text).replace(/[₹,\s]/g, ""); return /^\d+(\.\d+)?$/.test(t) ? Number(t) : NaN; };

async function api(path, method = "GET", body) {
  const r = await fetch(`${getApiBase()}/api/statement${path}`, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : `HTTP ${r.status}`);
  return j;
}

const box = { ...cardStyle, padding: spacing.lg };
const h4 = { fontSize: 15, fontWeight: 600, color: colors.text.primary, marginBottom: spacing.sm };
const small = { fontSize: 12, color: colors.text.secondary, lineHeight: 1.5 };
const figures = { fontVariantNumeric: "tabular-nums" };
const inp = (big) => ({ font: "inherit", fontSize: big ? 16 : 13, height: big ? 44 : 34, padding: "0 10px", borderRadius: 8, border: `1px solid ${colors.border.light}`, background: colors.bg.input, color: colors.text.primary, boxSizing: "border-box" });   // 16 px on a phone: below that it zooms in

function Tile({ label, value, color, sub, children }) {
  return (
    <div style={{ ...cardStyle, ...figures, padding: "12px 14px", minWidth: 0 }}>
      <div style={{ fontSize: 13, color: colors.text.tertiary, marginBottom: 3 }}>{label}</div>
      {children || <div style={{ fontSize: 20, lineHeight: "27px", fontWeight: 700, color: color || colors.text.primary }}>{value}</div>}
      {sub && <div style={{ fontSize: 12, lineHeight: "17px", color: colors.text.muted, marginTop: 2 }}>{sub}</div>}
    </div>
  );
}

/* One bar per day or month from a common zero line. Every value is also in the table beside it. */
function Bars({ items, label }) {
  const isMobile = useIsMobile();
  if (!items.some((x) => x.net)) return null;
  const every = isMobile && items.map((x) => x.tick).join("").length > 24 ? 2 : 1;   // a phone has no room for 22 day numbers or 12 month names side by side
  const top = Math.max(0, ...items.map((x) => x.net)), low = Math.min(0, ...items.map((x) => x.net));
  const span = top - low || 1, up = (top / span) * 100;
  const axis = { ...figures, fontSize: 11, color: colors.text.muted, whiteSpace: "nowrap" };
  return (
    <div role="img" aria-label={label} style={{ display: "flex", gap: spacing.sm }}>
      <div style={{ display: "flex", flexDirection: "column", justifyContent: "space-between", alignItems: "flex-end", height: 130 }}>
        <span style={axis}>{fmtMoney(top)}</span><span style={axis}>{fmtMoney(low)}</span>
      </div>
      <div style={{ flex: 1, minWidth: 0, display: "flex", gap: 2 }}>
        {items.map((x, i) => (
          <div key={x.key} title={`${x.title}: ${fmtMoney(x.net)}`} style={{ flex: "1 1 0", minWidth: 0 }}>
            <div style={{ position: "relative", height: 130 }}>
              <div style={{ position: "absolute", left: -1, right: -1, top: `${up}%`, borderTop: `1px solid ${colors.border.medium}` }} />
              {x.net !== 0 && (
                <div style={{
                  position: "absolute", left: "50%", transform: "translateX(-50%)", width: "80%", maxWidth: 24, minHeight: 2,
                  height: `${(Math.abs(x.net) / span) * 100}%`, background: x.net > 0 ? colors.profit : colors.loss,
                  ...(x.net > 0 ? { bottom: `${100 - up}%`, borderRadius: "4px 4px 0 0" } : { top: `${up}%`, borderRadius: "0 0 4px 4px" }),
                }} />
              )}
            </div>
            <div style={{ ...figures, fontSize: 11, color: colors.text.muted, display: "flex", justifyContent: "center", height: 15, marginTop: 4 }}>{i % every ? "" : x.tick}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

/* rows: { key, name, positions, gross, charges, net, est, last } · last = the extra column (net so far / return) */
function Money({ first, last, rows, total, isMobile }) {
  const th = { padding: isMobile ? "6px 2px" : "6px 10px", borderBottom: `1px solid ${colors.border.medium}`, fontWeight: 600, textAlign: "right", color: colors.text.tertiary, fontSize: isMobile ? 11 : 12 };
  const td = { padding: isMobile ? "6px 2px" : "6px 10px", textAlign: "right", whiteSpace: "nowrap", ...figures, fontSize: isMobile ? 12 : 13, color: colors.text.primary, borderBottom: `1px solid ${colors.border.dark}` };
  const left = { textAlign: "left" };
  const line = (r, bold) => {
    const cell = { ...td, fontWeight: bold ? 700 : 400, ...(isMobile ? { borderBottom: "none", paddingBottom: 0 } : null) };
    return (
      <React.Fragment key={r.key}>
        <tr>
          <td style={{ ...cell, ...left }}>{r.name}</td>
          <td style={cell}>{r.positions}</td>
          {!isMobile && <td style={cell}>{fmtMoney(r.gross)}</td>}
          {!isMobile && <td style={cell}>{cost(r)}</td>}
          <td style={{ ...cell, color: toneOf(r.net) }}>{fmtMoney(r.net)}</td>
          {last && <td style={cell}>{r.last}</td>}
        </tr>
        {isMobile && (   /* a phone has no room for these two columns: they go under the line */
          <tr><td colSpan={last ? 4 : 3} style={{ ...td, ...left, paddingTop: 2, fontSize: 11, color: colors.text.muted }}>Before charges {whole(fmtMoney(r.gross))}, charges {cost(r)}</td></tr>
        )}
      </React.Fragment>
    );
  };
  return (
    <div style={{ overflowX: "auto" }}>
      <table style={{ width: "100%", borderCollapse: "collapse" }}>
        <thead>
          <tr>
            <th style={{ ...th, textAlign: "left" }}>{first}</th><th style={th}>Positions</th>
            {!isMobile && <th style={th}>Before charges</th>}{!isMobile && <th style={th}>Charges</th>}
            <th style={th}>Net</th>{last && <th style={th}>{last}</th>}
          </tr>
        </thead>
        <tbody>{rows.map((r) => line(r))}{total && line({ key: "total", ...total }, true)}</tbody>
      </table>
    </div>
  );
}

function Capital({ data, onSaved }) {
  const big = useIsMobile();
  const [form, setForm] = useState({ from: null, amount: "" });
  const [msg, setMsg] = useState(null);
  const [busy, setBusy] = useState(false);
  const from = form.from ?? data.summary.capital_day;   // the chosen month's first trading day, until the user picks another
  const amount = amountOf(form.amount);
  const run = async (what, done) => {
    setBusy(true); setMsg(null);
    try { await what(); setMsg({ text: done }); await onSaved(); return true; }
    catch (e) { setMsg({ text: e.message, bad: true }); return false; } finally { setBusy(false); }
  };
  const save = async (e) => {
    e.preventDefault();
    if (!(amount > 0)) { setMsg({ text: "Type the capital in rupees, for example 25,00,000.", bad: true }); return; }
    if (await run(() => api("/capital", "POST", { from, amount }), `Saved: ${plain(amount)} from ${day(from)}.`)) setForm({ from: null, amount: "" });
  };
  const remove = (e) => run(() => api(`/capital?day=${e.from}`, "DELETE"), `Removed: ${plain(e.amount)} from ${day(e.from)}.`);
  return (
    <div style={box} data-testid="statement-capital">
      <div style={h4}>Your capital</div>
      <div style={{ ...small, marginBottom: spacing.sm }}>
        Used for the return only. A month uses the capital in force on its first trading day; add a new line when you put money in or take it out.
      </div>
      {data.capital_error && <Notice compact={big} title={data.capital_error} style={{ marginBottom: spacing.sm }} />}
      {data.capital.map((e) => (
        <div key={e.from} style={{ display: "flex", alignItems: "center", gap: spacing.md, padding: "6px 0", borderBottom: `1px solid ${colors.border.dark}`, ...figures, fontSize: 13, color: colors.text.primary }}>
          <span style={{ flex: 1 }}>From {day(e.from)}</span>
          <span style={{ fontWeight: 600 }}>{plain(e.amount)}</span>
          <Button big={big} disabled={busy} onClick={() => remove(e)} style={big ? null : { minHeight: 28, padding: "0 10px" }}>Remove</Button>
        </div>
      ))}
      <form onSubmit={save} style={{ display: "flex", alignItems: "flex-end", gap: spacing.sm, flexWrap: "wrap", marginTop: spacing.md }}>
        <label style={{ fontSize: 12, color: colors.text.tertiary }}>Capital from<br />
          <input type="date" required value={from} onChange={(e) => setForm({ ...form, from: e.target.value })} style={inp(big)} />
        </label>
        <label style={{ fontSize: 12, color: colors.text.tertiary }}>Amount (₹)<br />
          <input inputMode="numeric" placeholder="25,00,000" value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} style={{ ...inp(big), width: big ? 140 : 120 }} />
        </label>
        <Button type="submit" big={big} disabled={busy}>Save</Button>
        {amount > 0 && <span style={{ ...small, ...figures, paddingBottom: 6 }}>= {plain(amount)}</span>}
      </form>
      {msg && <div role="status" style={{ ...small, marginTop: spacing.sm, color: msg.bad ? colors.warning : colors.text.secondary }}>{msg.text}</div>}
    </div>
  );
}

/* ── UI_TRADES_20261225 ── (TD-359) each page shows its own book: Analytics LIVE, Trades PAPER. month "" = this month; the page keeps it: this
   panel goes away with its tab. */
export default function StatementPanel({ book, month, setMonth }) {
  const isMobile = useIsMobile();
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const asked = useRef(0);

  const load = useCallback(async () => {
    const n = ++asked.current;                                     // a slower answer to an earlier choice is dropped
    try {
      const j = await api(`?book=${book}${month ? `&month=${month}` : ""}`);
      if (n === asked.current) { setData(j); setErr(""); }
    } catch (e) { if (n === asked.current) setErr(e.message); }
  }, [month, book]);
  const running = !month || (data?.month === month && data.running);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!running) return undefined;
    const iv = setInterval(() => { if (!document.hidden) load(); }, 60_000);
    return () => clearInterval(iv);
  }, [load, running]);
  useEffect(() => () => { asked.current = -1; }, []);

  const wrong = err && <Notice compact={isMobile} title="The statement could not be loaded." text={err} action="Try again" onAction={load} />;
  if (!data) return wrong || <div style={box}><span style={small}>Reading the statement…</span></div>;

  const s = data.summary, y = data.year;
  const stale = data.book !== book || (month && data.month !== month);
  const open = (kind) => openExternal(`${getApiBase()}/api/statement/${kind}?month=${data.month}&book=${data.book}`);
  const past = y.rows.filter((r) => !r.future);
  const est = s.est || y.total.est;
  return (
    <div data-testid="statement" style={{ display: "flex", flexDirection: "column", gap: spacing.md, opacity: stale ? 0.5 : 1 }}>
      <div style={{ ...box, display: "flex", alignItems: "center", gap: spacing.md, flexWrap: "wrap" }}>
        <div style={{ flex: "1 1 260px" }}>
          <div style={{ fontSize: 15, fontWeight: 600, color: colors.text.primary }}>
            {data.label}{data.running ? ", so far" : ""}{data.book === "PAPER" ? " · Paper trades" : " · LIVE trades"}
          </div>
          <div style={small}>Closed trades only, on the day they closed. Choose the month here; the dates and strategies above do not change it.</div>
        </div>
        <select aria-label="Month" value={month || data.month} onChange={(e) => setMonth(e.target.value)} style={inp(isMobile)}>
          {data.months.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
        </select>
        <Button big={isMobile} disabled={!!stale} onClick={() => open("csv")}>Download CSV</Button>
        <Button big={isMobile} disabled={!!stale} onClick={() => open("print")}>Print / save as PDF</Button>
      </div>
      {wrong}

      <div style={{ display: "grid", gridTemplateColumns: isMobile ? "repeat(2, minmax(0, 1fr))" : "repeat(4, 1fr)", gap: 10 }}>
        <Tile label="Net P&L after charges" value={fmtMoney(s.net)} color={toneOf(s.net)} />
        <Tile label="Return on capital" value={pct(s.ret)} color={toneOf(s.ret)}
          sub={s.capital ? `on ${plain(s.capital)}, in force on ${day(s.capital_day)}` : s.capital_note} />
        <Tile label="P&L before charges" value={fmtMoney(s.gross)} color={toneOf(s.gross)} />
        <Tile label="Charges" value={cost(s)} sub={s.est ? "≈ see the note at the end" : undefined} />
        <Tile label="Trading days" value={s.trading_days} sub={`${s.winning_days} winning`} />
        <Tile label="Positions closed" value={s.positions} />
        <Tile label="Best and worst day">
          {s.best ? [["Best", s.best], ["Worst", s.worst]].map(([k, d]) => (
            <div key={k} style={{ fontSize: 12, lineHeight: "20px", color: colors.text.muted }}>
              <span style={{ fontSize: 14, fontWeight: 700, color: toneOf(d.net) }}>{fmtMoney(d.net)}</span> {d.label}
            </div>
          )) : <div style={{ fontSize: 20, fontWeight: 700 }}>—</div>}
        </Tile>
        <Tile label="Largest fall from a peak" value={s.fall ? fmtMoney(-s.fall) : "—"} color={s.fall ? colors.loss : undefined}
          sub={s.fall ? `${s.fall_from ? dm(s.fall_from) : "month's start"} to ${dm(s.fall_to)}` : undefined} />
      </div>

      <div style={{ display: "grid", gridTemplateColumns: isMobile ? "minmax(0, 1fr)" : "minmax(0, 1fr) minmax(0, 1fr)", gap: spacing.md, alignItems: "start" }}>
        <div style={{ display: "flex", flexDirection: "column", gap: spacing.md }}>
          <div style={box}>
            <div style={h4}>By strategy</div>
            {data.strategies.length ? (
              <Money first="Strategy" isMobile={isMobile} rows={data.strategies.map((r) => ({ ...r, key: r.name }))} total={{ ...s, name: "Total" }} />
            ) : <div style={small}>No trade closed in this month.</div>}
          </div>
          <Capital data={data} onSaved={load} />
        </div>
        <div style={box}>
          <div style={h4}>By day</div>
          {data.days.length ? (
            <>
              <Bars label="Net per day" items={data.days.map((d) => ({ key: d.day, title: d.label, tick: String(Number(d.day.slice(8))), net: d.net }))} />
              <div style={{ height: spacing.md }} />
              <Money first="Day" last="So far" isMobile={isMobile} rows={data.days.map((d) => ({ ...d, key: d.day, name: d.label, last: fmtMoney(d.run) }))} />
            </>
          ) : <div style={small}>No trade closed in this month.</div>}
        </div>
      </div>

      <div style={box}>
        <div style={h4}>Financial year, {y.label}</div>
        <Bars label="Net per month" items={y.rows.map((r) => ({ key: r.month, title: r.label, tick: r.label.slice(0, 3), net: r.net }))} />
        <div style={{ height: spacing.md }} />
        <Money first="Month" last="Return" isMobile={isMobile} rows={past.map((r) => ({ ...r, key: r.month, name: isMobile ? my(r.month) : r.label, last: pct(r.ret) }))}
          total={{ ...y.total, name: "Year total", last: pct(y.total.ret) }} />
      </div>

      <div style={{ ...small, color: colors.text.muted }}>
        Realised trades only: open positions are not in this statement. A position counts on the day its last part closed.
        Return = net P&L after charges, divided by the capital in force on the month's first trading day; the year's return adds
        the monthly returns and shows once every month with trades has capital.
        {est && " ≈ marks charges worked out with the Zerodha rates, for trades where the app did not store them."}
        {data.unpriced > 0 && ` ${count(data.unpriced, "closed trade")} of this financial year with no exit price ${data.unpriced === 1 ? "is" : "are"} left out.`}
      </div>
    </div>
  );
}
