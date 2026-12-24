// frontend/src/pages/backtest/FibBacktest.jsx
//
// ── FIB_V1_20261224 ── the form and the points table of FIB_V1 "Firebird" on the
// Backtest page (backtest only). The settings themselves live in fibConfig.js.

import React from "react";
import { colors, spacing, typography, pnlStyle } from "../../tokens";
import { FIB_DEFAULTS, FIB_RULES, FIB_SECTIONS, fibConfigOf, fibPointsByYear, fibRuleOf, fibSentence } from "./fibConfig";

const LS_KEY = "scalp_backtest_fib_v1";
export function loadFibForm() {
  try { return { ...FIB_DEFAULTS, ...(JSON.parse(localStorage.getItem(LS_KEY)) || {}) }; } catch { return { ...FIB_DEFAULTS }; }
}
export function saveFibForm(f) {
  try { localStorage.setItem(LS_KEY, JSON.stringify(f)); } catch { /* private window */ }
}

export function FibForm({ form, setForm, Field, inputStyle, sectionLabel }) {
  const active = fibRuleOf(form);
  const set = (k, v) => setForm((p) => ({ ...p, [k]: v }));
  const chip = (on) => ({ padding: "6px 10px", borderRadius: 6, cursor: "pointer", fontSize: 12, fontWeight: 600, fontFamily: "var(--c-font-ui)",
    border: `1px solid ${on ? colors.primary : colors.border.light}`, background: on ? colors.primaryBg : colors.bg.secondary,
    color: on ? colors.primary : colors.text.secondary });
  const input = (f) => {
    const v = form[f.k];
    if (f.o) return (
      <select style={{ ...inputStyle, width: "100%" }} value={f.bool ? (v ? "1" : "") : v} title={f.t}
        onChange={(e) => set(f.k, f.bool ? !!e.target.value : e.target.value)}>
        {f.o.map(([id, l]) => <option key={id} value={id}>{l}</option>)}
      </select>);
    const plain = f.time || f.text;
    return <input type={plain ? "text" : "number"} style={{ ...inputStyle, width: "100%", boxSizing: "border-box" }} title={f.t} value={v ?? ""}
      {...(plain ? {} : { step: f.step || 1, min: f.min ?? 0 })} placeholder={f.time ? "HH:MM" : f.k === "target_from" ? "the stop" : ""}
      onChange={(e) => set(f.k, plain || e.target.value === "" ? e.target.value : Number(e.target.value))} />;
  };
  return (
    <div data-fib-form style={{ gridColumn: "1 / -1", marginTop: 8 }}>
      <div style={{ ...sectionLabel, marginTop: 0 }}>Start from a studied rule</div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
        {FIB_RULES.map((r) => (
          <button type="button" key={r.id} style={chip(active?.id === r.id)} title={r.note} onClick={() => setForm((p) => ({ ...p, ...r.set }))}>{r.label}</button>
        ))}
        <button type="button" style={chip(false)} title="Every field back to its first value" onClick={() => setForm({ ...FIB_DEFAULTS })}>Reset all fields</button>
      </div>
      <div style={{ fontSize: 11, color: colors.text.muted, marginTop: 6 }}>
        A rule sets the entry, stop and target. Candles, option, day limits and size stay as you have them. In a limit, 0 means off.
      </div>
      {FIB_SECTIONS.map((s) => (
        <div key={s.title}>
          <div style={sectionLabel}>{s.title}</div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(168px, 1fr))", gap: spacing.md, alignItems: "end" }}>
            {s.fields.filter((f) => !f.show || f.show(form)).map((f) => <Field key={f.k} label={f.l}>{input(f)}</Field>)}
          </div>
        </div>
      ))}
      <div data-fib-sentence style={{ marginTop: spacing.md, fontSize: 12, color: colors.text.secondary, lineHeight: 1.55, maxWidth: 900 }}>
        {fibSentence(fibConfigOf(form))}
      </div>
    </div>
  );
}

// Results in plain Nifty points, year by year (all trades of the run).
export function FibPoints({ trades, Card }) {
  const rows = fibPointsByYear(trades);
  if (!rows.length) return null;
  const cell = (right) => ({ padding: "7px 10px", textAlign: right ? "right" : "left", whiteSpace: "nowrap", borderTop: `1px solid ${colors.border.dark}` });
  const signed = (v, d) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d })}`;
  return (
    <Card style={{ marginBottom: spacing.lg }}>
      <div data-fib-points style={{ overflowX: "auto" }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
          <thead><tr>
            {["Year", "Trades", "Won", "Nifty points", "Points per trade", "Net ₹"].map((h, i) => (
              <th key={h} style={{ padding: "9px 10px", textAlign: i ? "right" : "left", ...typography.label, color: colors.text.muted }}>{h}</th>))}
          </tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.year} style={{ fontWeight: r.year === "All" ? 700 : 400 }}>
                <td style={cell()}>{r.year}</td>
                <td style={{ ...cell(1), ...typography.mono }}>{r.trades.toLocaleString("en-IN")}</td>
                <td style={{ ...cell(1), ...typography.mono }}>{Math.round((100 * r.wins) / r.trades)}%</td>
                <td style={{ ...cell(1), ...typography.mono, ...pnlStyle(r.points) }}>{signed(r.points, 0)}</td>
                <td style={{ ...cell(1), ...typography.mono, ...pnlStyle(r.points) }}>{signed(r.points / r.trades, 2)}</td>
                <td style={{ ...cell(1), ...typography.mono, ...pnlStyle(r.net) }}>{signed(r.net, 0)}</td>
              </tr>))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
