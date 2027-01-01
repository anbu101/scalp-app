// frontend/src/pages/backtest/SphinxBacktest.jsx
//
// ── SNX_V1_20261228 ── the form and the table by kind of trade and by year of SNX_V1 "Sphinx" on the
// Backtest page (TD-390). The settings themselves live in sphinxConfig.js; the table is Beacon's.

import React from "react";
import { colors, spacing } from "../../tokens";
import { Table } from "./BeaconBacktest";
import { DataNotes } from "./DataNotes";   // ── INDEX_RECORDER_20261229 ──
import { SNX_DEFAULTS, SNX_SECTIONS, snxByLeg, snxByYear, snxConfigOf, snxSentence } from "./sphinxConfig";

const LS_KEY = "scalp_backtest_snx_v3", BEFORE = "scalp_backtest_snx_v2";   // ── SNX_WEEKEND_20261229 ── a new name: everybody starts from the new rules
// ── LIVE_FILL_20261229 ── A form saved before the fill setting: untouched it takes today's default; with settings of its own it keeps
// the fill it was run with (the minute's close), and the form shows that.
const saved = () => {
  const now = JSON.parse(localStorage.getItem(LS_KEY)), f = now || JSON.parse(localStorage.getItem(BEFORE)) || {};
  if (!now && !Number(f.lot_size)) delete f.lot_size;   // ── SNX_LOT25_20270101 ── kept from before the change of the lot: 25 units a lot like a new form, the other fields as they are
  if (f.fill_moment === undefined && Object.keys(f).some((k) => k in SNX_DEFAULTS && String(f[k] ?? "") !== String(SNX_DEFAULTS[k]))) f.fill_moment = "close";
  return f;
};
export function loadSnxForm() {
  try { return { ...SNX_DEFAULTS, ...saved() }; } catch { return { ...SNX_DEFAULTS }; }
}
export function saveSnxForm(f) {
  try { localStorage.setItem(LS_KEY, JSON.stringify(f)); } catch { /* private window */ }
}

export function SphinxForm({ form, setForm, Field, inputStyle, sectionLabel }) {
  const set = (k, v) => setForm((p) => ({ ...p, [k]: v }));
  const isFirst = Object.keys(SNX_DEFAULTS).every((k) => String(form[k] ?? "") === String(SNX_DEFAULTS[k]));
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
    border: `1px solid ${isFirst ? colors.primary : colors.border.light}`, background: isFirst ? colors.primaryBg : colors.bg.secondary,
    color: isFirst ? colors.primary : colors.text.secondary };
  return (
    <div data-snx-form style={{ gridColumn: "1 / -1", marginTop: 8 }}>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
        <button type="button" style={chip} title="Every field back to the study's rules" onClick={() => setForm({ ...SNX_DEFAULTS })}>
          {isFirst ? "The study's rules" : "Back to the study's rules"}
        </button>
        <span style={{ fontSize: 12, color: colors.text.muted }}>
          Sensex weekly options, bought. Uses the Sensex and BankNifty downloads (Backfill) and the NIFTY history; Sensex weeklies start in August 2023.
        </span>
      </div>
      {SNX_SECTIONS.map((s) => (
        <div key={s.title}>
          <div style={sectionLabel}>{s.title}</div>
          <div style={grid}>
            {s.fields.filter((f) => !f.show || f.show(form)).map((f) => <Field key={f.k} label={f.l}>{input(f)}</Field>)}
          </div>
        </div>
      ))}
      <div data-snx-sentence style={{ marginTop: spacing.md, fontSize: 12, color: colors.text.secondary, lineHeight: 1.55, maxWidth: 900 }}>
        {snxSentence(snxConfigOf(form))}
      </div>
    </div>
  );
}

// Each kind of trade on a line, then the run year by year.
export function SphinxLegs({ trades, Card, diag }) {
  const legs = snxByLeg(trades), years = snxByYear(trades);
  if (!legs.length) return <DataNotes diag={diag} />;
  return (
    <Card style={{ marginBottom: spacing.lg }}>
      <DataNotes diag={diag} />
      <div data-snx-by-leg style={{ marginBottom: spacing.lg }}><Table head="Kind of trade" rows={legs} first="All trades" /></div>
      <div data-snx-by-year><Table head="Year bought" rows={years} first="All years" /></div>
    </Card>
  );
}
