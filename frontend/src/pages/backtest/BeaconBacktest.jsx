// frontend/src/pages/backtest/BeaconBacktest.jsx
//
// ── BB3_BACKTEST_20261226 ── the form and the by-leg / by-year table of BB_V3 "Beacon" on the
// Backtest page (TD-370). The settings themselves live in beaconConfig.js.

import React from "react";
import { colors, spacing, typography, pnlStyle } from "../../tokens";
import { fmtMoney, fmtPct, fmtPrice } from "../../components/kit/format";
import { DataNotes } from "./DataNotes";   // ── INDEX_RECORDER_20261229 ──
import { BB3_DEFAULTS, BB3_SECTIONS, bb3ByLeg, bb3ByYear, bb3ConfigOf, bb3Sentence } from "./beaconConfig";

const LS_KEY = "scalp_backtest_bb_v3";
// ── LIVE_FILL_20261229 ── A form saved before the fill setting: untouched it takes today's default; with settings of its own it keeps
// the fill it was run with (the minute's close), and the form shows that.
const saved = () => {
  const f = JSON.parse(localStorage.getItem(LS_KEY)) || {};
  if (f.fill_moment === undefined && Object.keys(f).some((k) => k in BB3_DEFAULTS && String(f[k] ?? "") !== String(BB3_DEFAULTS[k]))) f.fill_moment = "close";
  return f;
};
export function loadBb3Form() {
  try { return { ...BB3_DEFAULTS, ...saved() }; } catch { return { ...BB3_DEFAULTS }; }
}
export function saveBb3Form(f) {
  try { localStorage.setItem(LS_KEY, JSON.stringify(f)); } catch { /* private window */ }
}

export function BeaconForm({ form, setForm, Field, inputStyle, sectionLabel }) {
  const set = (k, v) => setForm((p) => ({ ...p, [k]: v }));
  const isL = Object.keys(BB3_DEFAULTS).every((k) => String(form[k] ?? "") === String(BB3_DEFAULTS[k]));
  const input = (f) => {
    const v = form[f.k];
    if (f.o) return (
      <select style={{ ...inputStyle, width: "100%" }} value={f.bool ? (v ? "1" : "") : v} title={f.t}
        onChange={(e) => set(f.k, f.bool ? !!e.target.value : e.target.value)}>
        {f.o.map(([id, l]) => <option key={id} value={id}>{l}</option>)}
      </select>);
    return <input type={f.time ? "text" : "number"} style={{ ...inputStyle, width: "100%", boxSizing: "border-box" }} title={f.t} value={v ?? ""}
      {...(f.time ? { placeholder: "HH:MM" } : { step: f.step || 1, min: f.min ?? 0 })}
      onChange={(e) => set(f.k, f.time || e.target.value === "" ? e.target.value : Number(e.target.value))} />;
  };
  const grid = { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(168px, 1fr))", gap: spacing.md, alignItems: "end" };
  const chip = { padding: "6px 10px", borderRadius: 6, cursor: "pointer", fontSize: 12, fontWeight: 600, fontFamily: "var(--c-font-ui)",
    border: `1px solid ${isL ? colors.primary : colors.border.light}`, background: isL ? colors.primaryBg : colors.bg.secondary,
    color: isL ? colors.primary : colors.text.secondary };
  return (
    <div data-bb3-form style={{ gridColumn: "1 / -1", marginTop: 8 }}>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
        <button type="button" style={chip} title="Every field back to the study's candidate L" onClick={() => setForm({ ...BB3_DEFAULTS })}>
          {isL ? "The study's L" : "Back to the study's L"}
        </button>
        <span style={{ fontSize: 11, color: colors.text.muted }}>
          BankNifty monthly options, bought on signals from the BankNifty index. Uses the BankNifty download (Backfill, BankNifty). In a limit, 0 means off.
        </span>
      </div>
      {BB3_SECTIONS.map((s) => (
        <div key={s.title}>
          <div style={sectionLabel}>{s.title}</div>
          <div style={grid}>
            {s.fields.filter((f) => !f.show || f.show(form)).map((f) => <Field key={f.k} label={f.l}>{input(f)}</Field>)}
          </div>
        </div>
      ))}
      <div data-bb3-sentence style={{ marginTop: spacing.md, fontSize: 12, color: colors.text.secondary, lineHeight: 1.55, maxWidth: 900 }}>
        {bb3Sentence(bb3ConfigOf(form))}
      </div>
    </div>
  );
}

export function Table({ head, rows, first, even }) {   // ── SNX_V1_20261228 ── exported: Sphinx's results use the same table   // ── EMBER_F_20270101 ── even: the same shares of the width in every table, so the columns of tables under each other line up
  const cell = (right) => ({ padding: "7px 10px", textAlign: right ? "right" : "left", whiteSpace: "nowrap", borderTop: `1px solid ${colors.border.dark}` });
  return (
    <div style={{ overflowX: "auto" }}>
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
        <thead><tr>
          {[head, "Trades", "Won", "Net", "Worst trade", "Max drawdown"].map((h, i) => (
            <th key={h} style={{ padding: "9px 10px", width: even ? (i ? "16%" : "20%") : undefined, textAlign: i ? "right" : "left", ...typography.label, color: colors.text.muted }}>{h}</th>))}
        </tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key} style={{ fontWeight: r.key === "All" ? 700 : 400 }}>
              <td style={cell()}>{r.key === "All" ? first : r.key}</td>
              <td style={{ ...cell(1), ...typography.mono }}>{fmtPrice(r.trades, 0)}</td>
              <td style={{ ...cell(1), ...typography.mono }}>{fmtPct((100 * r.wins) / r.trades, { dp: 0 })}</td>
              <td style={{ ...cell(1), ...typography.mono, ...pnlStyle(r.net) }}>{fmtMoney(r.net)}</td>
              <td style={{ ...cell(1), ...typography.mono, ...pnlStyle(r.worst) }}>{fmtMoney(r.worst)}</td>
              <td style={{ ...cell(1), ...typography.mono }}>{fmtMoney(r.dd, { sign: false })}</td>
            </tr>))}
        </tbody>
      </table>
    </div>
  );
}

// Calls, puts and the weekend call each on a line, then the run year by year.
export function BeaconLegs({ trades, Card, diag }) {
  const legs = bb3ByLeg(trades), years = bb3ByYear(trades);
  if (!legs.length) return <DataNotes diag={diag} />;
  return (
    <Card style={{ marginBottom: spacing.lg }}>
      <DataNotes diag={diag} />
      <div data-bb3-by-leg style={{ marginBottom: spacing.lg }}><Table head="Leg" rows={legs} first="All legs" /></div>
      <div data-bb3-by-year><Table head="Year bought" rows={years} first="All years" /></div>
    </Card>
  );
}
