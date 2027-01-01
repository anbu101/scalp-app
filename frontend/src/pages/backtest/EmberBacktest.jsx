// frontend/src/pages/backtest/EmberBacktest.jsx
//
// ── EMBER_F_20270101 ── (TD-438) the form of EMC_V1 "Ember", Edition F, on the Backtest page and the tables of a run: by way in, by index, by
// sessions left and by year. The settings themselves live in emberConfig.js; the table is Beacon's.

import React from "react";
import { colors, spacing } from "../../tokens";
import { Notice } from "../../components/kit/ui";
import { Table } from "./BeaconBacktest";
import { DataNotes } from "./DataNotes";
import { EMBER_DEFAULTS, EMBER_SECTIONS, emberByIndex, emberByLeft, emberByWay, emberByYear, emberConfigOf, emberSentence } from "./emberConfig";

const LS_KEY = "scalp_backtest_emc_f";   // a name of its own: what a browser kept of the older rules' form (scalp_backtest_emc_v1) is not read any more
export function loadEmberForm() {
  let kept = {};
  try { kept = JSON.parse(localStorage.getItem(LS_KEY)) || {}; } catch { /* private window, or not our text */ }
  return Object.fromEntries(Object.entries(EMBER_DEFAULTS).map(([k, d]) => [k, k === "edition" ? d : kept[k] ?? d]));
}
export function saveEmberForm(f) {
  try { localStorage.setItem(LS_KEY, JSON.stringify(f)); } catch { /* private window */ }
}

export function EmberForm({ form, setForm, Field, inputStyle, sectionLabel }) {
  const set = (k, v) => setForm((p) => ({ ...p, [k]: v }));
  const isFirst = Object.keys(EMBER_DEFAULTS).every((k) => String(form[k] ?? "") === String(EMBER_DEFAULTS[k]));
  const input = (f) => {
    const v = form[f.k], text = f.time || f.text;
    if (f.bool) return (
      <select style={{ ...inputStyle, width: 74, flexShrink: 0 }} value={v ? "1" : ""} onChange={(e) => set(f.k, !!e.target.value)}>
        {f.o.map(([id, l]) => <option key={id} value={id}>{l}</option>)}
      </select>);
    return <input type={text ? "text" : "number"} style={{ ...inputStyle, width: "100%", boxSizing: "border-box" }} title={f.t} value={v ?? ""}
      {...(text ? { placeholder: f.ph || "HH:MM" } : { step: f.step || 1, min: f.min ?? 0 })}
      onChange={(e) => set(f.k, text || e.target.value === "" ? e.target.value : Number(e.target.value))} />;
  };
  const grid = { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(168px, 1fr))", gap: spacing.md, alignItems: "end" };
  const small = { fontSize: 12, lineHeight: 1.55, color: colors.text.muted, maxWidth: 900 };
  const chip = { padding: "6px 10px", borderRadius: 6, cursor: "pointer", fontSize: 12, fontWeight: 600, fontFamily: "var(--c-font-ui)",
    border: `1px solid ${isFirst ? colors.primary : colors.border.light}`, background: isFirst ? colors.primaryBg : colors.bg.secondary,
    color: isFirst ? colors.primary : colors.text.secondary };
  return (
    <div data-ember-form style={{ gridColumn: "1 / -1", marginTop: 8 }}>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
        <button type="button" style={chip} title="Every field back to the standard settings" onClick={() => setForm({ ...EMBER_DEFAULTS })}>
          {isFirst ? "The standard settings" : "Back to the standard settings"}
        </button>
        <span style={{ fontSize: 12, color: colors.text.muted }}>Weekly options, bought. They are stored from 3 Aug 2020 (NIFTY) and from 1 Aug 2023 (Sensex).</span>
      </div>
      {EMBER_SECTIONS.map((s) => {
        const fields = s.fields.filter((f) => !f.show || f.show(form));
        return (
          <div key={s.title}>
            <div style={{ ...sectionLabel, fontSize: 11 }}>{s.title}</div>
            {fields[0].bool ? fields.map((f) => (   // a switch with its line
              <label key={f.k} style={{ display: "flex", gap: spacing.md, alignItems: "center", marginTop: spacing.sm }}>
                {input(f)}
                <span style={{ fontSize: 13, lineHeight: 1.45, color: colors.text.secondary }}><b style={{ color: colors.text.primary }}>{f.l}.</b> {f.t}</span>
              </label>))
              : <div style={grid}>{fields.map((f) => <Field key={f.k} label={f.l}>{input(f)}</Field>)}</div>}
            {s.note ? <div style={{ ...small, marginTop: spacing.sm }}>{s.note}</div> : null}
          </div>);
      })}
      <div data-ember-sentence style={{ ...small, marginTop: spacing.lg, color: colors.text.secondary }}>{emberSentence(emberConfigOf(form))}</div>
    </div>
  );
}

// The run by way in, by index, by sessions left and by year; a trade counts on the day it was bought.
export function EmberLegs({ trades, Card, diag }) {
  const ways = emberByWay(trades);
  if (!ways.length) return <DataNotes diag={diag} />;
  const gap = { marginBottom: spacing.lg };
  return (
    <Card style={gap}>
      <DataNotes diag={diag} />
      <div data-ember-by-way style={gap}><Table even head="Way in" rows={ways} first="All trades" /></div>
      <div data-ember-by-index style={gap}><Table even head="Index" rows={emberByIndex(trades)} first="All trades" /></div>
      <div data-ember-by-left style={gap}><Table even head="Sessions left to the expiry" rows={emberByLeft(trades)} first="All trades" /></div>
      <div data-ember-by-year><Table even head="Year bought" rows={emberByYear(trades)} first="All years" /></div>
    </Card>
  );
}

/** Above a saved run of the older rules: the form of this page is not the form it was made with. */
export const OldEmberNote = () => (
  <Notice data-ember-older tone="info" title="Older rules." text="This run used Edition E of Ember. The form above is for Edition F." style={{ marginBottom: spacing.lg }} />
);
