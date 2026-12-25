// frontend/src/pages/backtest/FibBacktest.jsx
//
// ── FIB_V1_20261224 ── the form and the points table of FIB_V1 "Firebird" on the
// Backtest page (backtest only). The settings themselves live in fibConfig.js.

import React, { useState } from "react";
import { colors, spacing, typography, pnlStyle } from "../../tokens";
import { FIB_AXES, FIB_DEFAULTS, FIB_LETTERS, FIB_RULES, FIB_RULE_FIELDS, FIB_SECTIONS, fibConfigOf, fibModeText, fibPointsByRule, fibPointsByYear,
  fibRuleName, fibRuleOf, fibRuleOfTrade, fibRulesFor, fibRulesOf, fibSentence } from "./fibConfig";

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
  // ── FIB_RULES_20261225 ── rule B, C, ...: what each changes of the form (rule A)
  const [many, setMany] = useState({ k: "entry_level", text: "", error: "" });
  const more = form.extra_rules || [], all = fibRulesOf(form);
  const setMore = (fn) => setForm((p) => ({ ...p, extra_rules: fn(p.extra_rules || []) }));
  const change = (i, k, v) => setMore((list) => list.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  const addValues = () => {
    const { rules, error } = fibRulesFor(form, many.k, many.text);
    if (!error) setMore((list) => [...list, ...rules]);
    setMany((p) => ({ ...p, text: error ? p.text : "", error }));
  };
  const chip = (on) => ({ padding: "6px 10px", borderRadius: 6, cursor: "pointer", fontSize: 12, fontWeight: 600, fontFamily: "var(--c-font-ui)",
    border: `1px solid ${on ? colors.primary : colors.border.light}`, background: on ? colors.primaryBg : colors.bg.secondary,
    color: on ? colors.primary : colors.text.secondary });
  const input = (f, v = form[f.k], put = (x) => set(f.k, x)) => {
    if (f.o) return (
      <select style={{ ...inputStyle, width: "100%" }} value={f.bool ? (v ? "1" : "") : v} title={f.t}
        onChange={(e) => put(f.bool ? !!e.target.value : e.target.value)}>
        {f.o.map(([id, l]) => <option key={id} value={id}>{l}</option>)}
      </select>);
    const plain = f.time || f.text;
    return <input type={plain ? "text" : "number"} style={{ ...inputStyle, width: "100%", boxSizing: "border-box" }} title={f.t} value={v ?? ""}
      {...(plain ? {} : { step: f.step || 1, min: f.min ?? 0 })} placeholder={f.time ? "HH:MM" : f.k === "target_from" ? "the stop" : ""}
      onChange={(e) => put(plain || e.target.value === "" ? e.target.value : Number(e.target.value))} />;
  };
  const grid = { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(168px, 1fr))", gap: spacing.md, alignItems: "end" };
  const small = { fontSize: 11, color: colors.text.muted, lineHeight: 1.5 };
  const rulesBlock = (s) => (
    <div key={s.title} data-fib-rules-form>
      <div style={sectionLabel}>{s.title}</div>
      <div style={{ ...small, marginBottom: 8 }}>
        Rule A is the form itself. Every rule you add here trades in the same run, and the results show each rule on its own line. What a rule does not change, it takes from rule A.
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
        {FIB_RULES.filter((r) => r.n).map((r) => (
          <button type="button" key={r.id} disabled={all.length >= FIB_LETTERS.length} style={chip(false)} title={`${r.label}. ${r.note}`} onClick={() => setMore((list) => [...list, { ...r.set }])}>+ Rule {r.n}</button>
        ))}
      </div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, alignItems: "end", marginTop: 10 }}>
        <Field label="Or try several values of">
          <select style={{ ...inputStyle, width: 200 }} value={many.k} onChange={(e) => setMany({ k: e.target.value, text: "", error: "" })}>
            {FIB_RULE_FIELDS.filter((f) => !f.noSweep).map((f) => <option key={f.k} value={f.k}>{f.l}</option>)}
          </select>
        </Field>
        <Field label="Values, with commas">
          <input type="text" style={{ ...inputStyle, width: 190 }} value={many.text} placeholder={FIB_AXES.find((a) => a.key === `fib_${many.k}`)?.hint}
            onChange={(e) => setMany((p) => ({ ...p, text: e.target.value, error: "" }))} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addValues(); } }} />
        </Field>
        <button type="button" style={chip(false)} title="One rule for every value; a value rule A already has is left out" onClick={addValues}>Add one rule per value</button>
        {more.length > 0 && <Field label={s.fields[0].l}>{input(s.fields[0])}</Field>}
        {more.length > 0 && <button type="button" style={chip(false)} onClick={() => setMore(() => [])}>Remove all added rules</button>}
      </div>
      {many.error && <div style={{ fontSize: 12, color: colors.loss, marginTop: 6 }}>{many.error}</div>}
      {more.length > 0 && <div style={{ ...small, marginTop: 8 }}>{s.fields[0].t}</div>}
      {more.map((r, i) => {
        const { id, cfg, label } = all[i + 1];
        const mine = FIB_RULE_FIELDS.filter((f) => (!f.show || f.show(cfg)) && (f.k in r || (f.show && !f.show(form))));
        const rest = FIB_RULE_FIELDS.filter((f) => (!f.show || f.show(cfg)) && !mine.includes(f));
        return (
          <div key={i} data-fib-rule={id} style={{ marginTop: 10, padding: 10, border: `1px solid ${colors.border.light}`, borderRadius: 8 }}>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", marginBottom: 8 }}>
              <b style={{ fontSize: 13, flex: "1 1 200px", minWidth: 0 }}>Rule {id}: {label}</b>
              <select aria-label={`Change another setting of rule ${id}`} style={{ ...inputStyle, width: 200 }} value="" onChange={(e) => e.target.value && change(i, e.target.value, cfg[e.target.value])}>
                <option value="">Change another setting…</option>
                {rest.map((f) => <option key={f.k} value={f.k}>{f.l}</option>)}
              </select>
              <button type="button" style={chip(false)} onClick={() => setMore((list) => list.filter((_, j) => j !== i))}>Remove</button>
            </div>
            <div style={grid}>{mine.map((f) => <Field key={f.k} label={f.l}>{input(f, cfg[f.k], (x) => change(i, f.k, x))}</Field>)}</div>
          </div>);
      })}
    </div>
  );
  const run = fibConfigOf(form);
  return (
    <div data-fib-form style={{ gridColumn: "1 / -1", marginTop: 8 }}>
      <div style={{ ...sectionLabel, marginTop: 0 }}>Start from a studied rule</div>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
        {FIB_RULES.map((r) => (
          <button type="button" key={r.id} style={chip(active?.id === r.id)} title={r.note} onClick={() => setForm((p) => ({ ...p, ...r.set }))}>{fibRuleName(r)}</button>
        ))}
        <button type="button" style={chip(false)} title="Every field back to its first value" onClick={() => setForm({ ...FIB_DEFAULTS })}>Reset all fields</button>
      </div>
      <div style={{ fontSize: 11, color: colors.text.muted, marginTop: 6 }}>
        The numbers are those of the study PDF. A rule sets the entry, stop and target. Candles, option, day limits and size stay as you have them. In a limit, 0 means off.
      </div>
      {FIB_SECTIONS.map((s) => (s.rules ? rulesBlock(s) : (
        <div key={s.title}>
          <div style={sectionLabel}>{more.length > 0 ? `Rule A: ${s.title}` : s.title}</div>
          <div style={grid}>
            {s.fields.filter((f) => !f.show || f.show(form)).map((f) => <Field key={f.k} label={f.l}>{input(f)}</Field>)}
          </div>
        </div>
      )))}
      <div data-fib-sentence style={{ marginTop: spacing.md, fontSize: 12, color: colors.text.secondary, lineHeight: 1.55, maxWidth: 900 }}>
        {more.length === 0 ? fibSentence(run) : <>
          <div>{all.length} rules in one run, {fibModeText(run)}.</div>
          {fibRulesOf(run).map((r) => <div key={r.id}><b>Rule {r.id}.</b> {fibSentence(r.cfg)}</div>)}
        </>}
      </div>
    </div>
  );
}

// Results in plain Nifty points, year by year (all trades of the run).
// ── FIB_RULES_20261225 ── a run of several rules: first one line per rule; a click on it shows that rule's years.
export function FibPoints({ trades, config, Card }) {
  const [only, setOnly] = useState("All");
  const rules = fibPointsByRule(trades, config), pick = rules.some((r) => r.id === only) ? only : "All";
  const rows = fibPointsByYear(pick === "All" ? trades : trades.filter((t) => fibRuleOfTrade(t) === pick));
  if (!rows.length && !rules.length) return null;
  const cell = (right) => ({ padding: "7px 10px", textAlign: right ? "right" : "left", whiteSpace: "nowrap", borderTop: `1px solid ${colors.border.dark}` });
  const signed = (v, d) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toLocaleString("en-IN", { minimumFractionDigits: d, maximumFractionDigits: d })}`;
  return (
    <Card style={{ marginBottom: spacing.lg }}>
      {rules.length > 0 && <>
        <div data-fib-by-rule style={{ overflowX: "auto", marginBottom: spacing.lg }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}>
            <thead><tr>
              {["Rule", "Trades", "Won", "Nifty points", "Points per trade", "Net ₹", "Max drawdown ₹"].map((h, i) => (
                <th key={h} style={{ padding: "9px 10px", textAlign: i ? "right" : "left", ...typography.label, color: colors.text.muted }}>{h}</th>))}
            </tr></thead>
            <tbody>
              {rules.map((r) => (
                <tr key={r.id} style={{ fontWeight: r.id === "All" ? 700 : 400, background: r.id === pick ? colors.primaryBg : "transparent" }}>
                  <td style={{ ...cell(), whiteSpace: "normal", minWidth: 180 }}>
                    <button type="button" title="Show the years of this line below" onClick={() => setOnly(r.id)}
                      style={{ all: "unset", cursor: "pointer", color: r.id === pick ? colors.primary : colors.text.primary }}>{r.id === "All" ? r.label : `${r.id} · ${r.label}`}</button></td>
                  <td style={{ ...cell(1), ...typography.mono }}>{r.trades.toLocaleString("en-IN")}</td>
                  <td style={{ ...cell(1), ...typography.mono }}>{r.trades ? `${Math.round((100 * r.wins) / r.trades)}%` : "–"}</td>
                  <td style={{ ...cell(1), ...typography.mono, ...pnlStyle(r.points) }}>{signed(r.points, 0)}</td>
                  <td style={{ ...cell(1), ...typography.mono, ...pnlStyle(r.points) }}>{r.trades ? signed(r.points / r.trades, 2) : "–"}</td>
                  <td style={{ ...cell(1), ...typography.mono, ...pnlStyle(r.net) }}>{signed(r.net, 0)}</td>
                  <td style={{ ...cell(1), ...typography.mono }}>{Math.round(r.dd).toLocaleString("en-IN")}</td>
                </tr>))}
            </tbody>
          </table>
        </div>
        <div data-fib-years-of style={{ fontSize: 12, color: colors.text.muted, padding: "0 10px 4px" }}>By year: {pick === "All" ? "all rules together" : `rule ${pick}`}. Click a rule above to see its years.</div>
      </>}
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
