// frontend/src/pages/backtest/PortfolioLotsPanel.jsx
//
// ── PF_LOTS_DIAL_20261219 ── (TD-303) Backtest → Portfolio → Sizing → "Set lots".
// The lots dial (one stepper per strategy; every figure on the page follows it at
// once, no new run) and the combination finder (every mix of lots inside the
// ranges, ranked, with limits on drawdown, worst month, total lots and capital).
// The maths is in portfolioLots.js; this file only draws it.
import React, { useEffect, useMemo, useRef, useState } from "react";
import { lotsSettingsOf, lotsModelOf, comboPlanOf, scanLotCombos, rankCombos, withCapital, rupeeKnobsOf, partLotsOf,
         RANKS, MAX_COMBOS, MAX_DIAL_LOTS } from "./portfolioLots";

const FINDER_DEFAULTS = { open: false, ranges: {}, maxDD: "", worstMonth: "", maxTotalLots: "", capital: "", rank: "net" };
const DEFAULT_MAX = 5;

export default function PortfolioLotsPanel({ ui, selRuns, entries, sizing, patchSizing, pf, fixed, errors, label }) {
  const { c, typography, pnlStyle, fmtInr, money, StratChip, inputStyle, smallBtn } = ui;
  const st = useMemo(() => lotsSettingsOf(selRuns.map((r) => ({ run: r })), sizing), [selRuns, sizing]);
  const model = useMemo(() => (errors.length ? null : lotsModelOf(entries)), [entries, errors.length]);
  const finder = { ...FINDER_DEFAULTS, ...(sizing.finder || {}) };
  // every change reads the newest settings (cur), so two quick clicks or keystrokes never undo each other
  const finderOf = (cur) => ({ ...FINDER_DEFAULTS, ...(cur.finder || {}) });
  const patchFinder = (p) => patchSizing((cur) => ({ finder: { ...finderOf(cur), ...(typeof p === "function" ? p(finderOf(cur)) : p) } }));
  const runsOnly = useMemo(() => selRuns.map((r) => ({ run: r })), [selRuns]);
  const setLots = (sid, v) => patchSizing((cur) => ({ fixedLots: { ...(cur.fixedLots || {}), [sid]: v } }));
  const step = (sid, d) => patchSizing((cur) => ({ fixedLots: { ...(cur.fixedLots || {}),
    [sid]: Math.max(0, Math.min(MAX_DIAL_LOTS, lotsSettingsOf(runsOnly, cur).lots[sid] + d)) } }));
  const setCap = (sid, v) => patchSizing((cur) => ({ capPerLot: { ...(cur.capPerLot || {}), [sid]: v } }));
  const capArr = selRuns.map((r) => st.capPerLot[r.strategy_id] || 0);
  const anyCap = capArr.some((x) => x > 0);

  // ── the scan: in slices, so the page stays alive on a big set of mixes ──
  const [scan, setScan] = useState(null);                 // { rows, plan, sig }
  const [prog, setProg] = useState(null);                 // 0…1 while running
  const alive = useRef(true);
  const timer = useRef(null);
  useEffect(() => { alive.current = true; return () => { alive.current = false; clearTimeout(timer.current); }; }, []);
  const rangeOf = (sid) => {
    const r = finder.ranges[sid] || {};
    return { min: r.min ?? 0, max: r.max ?? Math.max(DEFAULT_MAX, st.lots[sid] || 0) };
  };
  const plan = useMemo(() => (model ? comboPlanOf(model, selRuns.map((r) => rangeOf(r.strategy_id))) : null),
    [model, selRuns, JSON.stringify(finder.ranges), JSON.stringify(st.lots)]);
  const sig = plan ? plan.ranges.map((r) => `${r.min}-${r.max}`).join("|") : "";
  const runScan = () => {
    if (!model || !plan || plan.tooMany) return;
    clearTimeout(timer.current);
    const rows = [];
    let i = 0;
    setProg(0);
    const slice = () => {
      if (!alive.current) return;
      const t0 = Date.now();
      while (i < plan.count && Date.now() - t0 < 40) { for (const r of scanLotCombos(model, plan, i, i + 25)) rows.push(r); i += 25; }
      if (i < plan.count) { setProg(i / plan.count); timer.current = setTimeout(slice, 0); }
      else { setProg(null); setScan({ rows, plan, sig }); }
    };
    slice();
  };
  const limits = { maxDD: finder.maxDD, worstMonth: finder.worstMonth, maxTotalLots: finder.maxTotalLots, capital: anyCap ? finder.capital : "" };
  const ranked = useMemo(() => {
    if (!scan || !model) return null;
    const rows = scan.rows.map((r) => withCapital(r, capArr, model.years));
    return rankCombos(rows, limits, finder.rank === "roc" && !anyCap ? "net" : finder.rank, 30);
  }, [scan, model, JSON.stringify(limits), finder.rank, capArr.join(",")]);

  const th = { padding: "6px 10px", textAlign: "left", fontSize: 11, color: c.text.muted, fontWeight: 600, whiteSpace: "nowrap" };
  const thR = { ...th, textAlign: "right" };
  const td = { padding: "5px 10px", fontSize: 12.5, borderTop: `1px solid ${c.border.dark}`, whiteSpace: "nowrap" };
  const tdR = { ...td, textAlign: "right", ...typography.mono };
  const stepBtn = { width: 26, height: 26, borderRadius: 6, border: `1px solid ${c.border.light}`, background: c.bg.secondary,
    color: c.text.primary, fontSize: 15, fontWeight: 700, cursor: "pointer", lineHeight: 1, padding: 0 };
  const numIn = (w) => ({ ...inputStyle, width: w, padding: "4px 6px", fontSize: 12.5 });
  const rdd = (v) => (v === Infinity ? "∞" : v.toFixed(2));
  const byRun = new Map((pf ? pf.perStrat : []).map((s) => [s.run.run_id, s]));
  const active = fixed ? fixed.rows.filter((r) => r.active) : [];
  const years = model ? model.years : null;
  const knobs = selRuns.map((r) => ({ run: r, list: rupeeKnobsOf(r) })).filter((x) => x.list.length);
  const fld = (labelText, key, ph, w, hint, off) => (
    <label title={hint} style={{ display: "flex", flexDirection: "column", gap: 3, fontSize: 11, color: c.text.muted, opacity: off ? 0.5 : 1 }}>
      {labelText}
      <input type="number" min="0" disabled={off} data-testid={`pf-find-${key}`} placeholder={ph} style={numIn(w)}
        value={finder[key] ?? ""} onChange={(e) => patchFinder({ [key]: e.target.value })} />
    </label>
  );

  return (
    <div data-testid="pf-lots-panel" style={{ marginTop: 10, paddingTop: 10, borderTop: `1px solid ${c.border.dark}` }}>
      <div style={{ overflowX: "auto" }}>
        <table style={{ borderCollapse: "collapse", minWidth: 640 }}>
          <thead><tr>
            <th style={th}>Strategy</th><th style={th}>Run at</th><th style={th}>Lots</th>
            <th style={th} title="Optional. The capital you set aside for one lot of this strategy (its margin plus a cushion). With it the page shows the capital a mix needs and its return on that capital.">Capital per lot ₹</th>
            <th style={thR}>Net P&L</th><th style={thR}>Own Max DD</th><th style={thR}>Return ÷ DD</th>
          </tr></thead>
          <tbody>
            {selRuns.map((r) => {
              const sid = r.strategy_id, s = byRun.get(r.run_id), L = st.lots[sid];
              const own = s ? (s.maxDD > 0 ? s.net / s.maxDD : (s.net > 0 ? Infinity : 0)) : null;
              return (
                <tr key={r.run_id} data-testid={`pf-lots-row-${sid}`} style={{ opacity: L > 0 ? 1 : 0.55 }}>
                  <td style={td}><StratChip sid={sid} c={c} /></td>
                  <td style={{ ...td, ...typography.mono, color: c.text.secondary }}>{st.runLots[sid] ? `${st.runLots[sid]} lot${st.runLots[sid] === 1 ? "" : "s"}` : "—"}</td>
                  <td style={td}>
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                      <button type="button" style={stepBtn} data-testid={`pf-lots-minus-${sid}`} disabled={L <= 0} onClick={() => step(sid, -1)} title="One lot less">−</button>
                      <input type="number" min="0" max={MAX_DIAL_LOTS} data-testid={`pf-lots-${sid}`} style={{ ...numIn(58), textAlign: "center", fontWeight: 700 }}
                        value={sizing.fixedLots?.[sid] ?? st.runLots[sid]} onChange={(e) => setLots(sid, e.target.value)} />
                      <button type="button" style={stepBtn} data-testid={`pf-lots-plus-${sid}`} disabled={L >= MAX_DIAL_LOTS} onClick={() => step(sid, +1)} title="One lot more">+</button>
                      {L === 0 && <span style={{ fontSize: 11, color: c.text.tertiary, marginLeft: 4 }}>left out</span>}
                    </span>
                  </td>
                  <td style={td}>
                    <input type="number" min="0" data-testid={`pf-lots-cap-${sid}`} placeholder="optional" style={numIn(96)}
                      value={sizing.capPerLot?.[sid] ?? ""} onChange={(e) => setCap(sid, e.target.value)} />
                  </td>
                  <td style={{ ...tdR, fontWeight: 700, ...(s ? pnlStyle(s.net) : {}) }}>{s ? money(s.net) : "—"}</td>
                  <td style={{ ...tdR, color: s ? c.loss : c.text.muted }}>{s ? fmtInr(s.maxDD) : "—"}</td>
                  <td style={tdR}>{own == null ? "—" : rdd(own)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {errors.length > 0 && (
        <div data-testid="pf-lots-errors" style={{ marginTop: 10, fontSize: 12, color: c.loss, lineHeight: 1.5 }}>
          {errors.map((e) => <div key={e}>⚠ {e}</div>)}
          <div style={{ color: c.text.tertiary }}>Figures below are shown as run until this is fixed.</div>
        </div>
      )}

      {fixed && pf && (
        <div data-testid="pf-lots-summary" style={{ display: "flex", gap: 18, flexWrap: "wrap", alignItems: "baseline", marginTop: 12, fontSize: 12.5, color: c.text.secondary }}>
          <span>Total <b style={{ color: c.text.primary }}>{fixed.totalLots} lots</b>{active.length < selRuns.length ? ` in ${active.length} of ${selRuns.length} strategies` : ""}</span>
          <span>Net <b style={{ ...typography.mono, ...pnlStyle(pf.combinedNet) }}>{money(pf.combinedNet)}</b></span>
          <span>Max DD <b style={{ ...typography.mono, color: c.loss }}>{fmtInr(pf.combinedMaxDD)}</b></span>
          <span>Return ÷ DD <b style={{ ...typography.mono, color: c.text.primary }}>{rdd(pf.returnToDD)}</b></span>
          {fixed.capital != null && (
            <span>Capital <b style={{ ...typography.mono, color: c.text.primary }}>{fmtInr(fixed.capital)}</b>
              {years && fixed.capital > 0 ? <> · return <b style={{ ...typography.mono, ...pnlStyle(pf.combinedNet) }}>{((pf.combinedNet / years / fixed.capital) * 100).toFixed(1)}% a year</b></> : null}
              {fixed.capital > 0 ? <> · Max DD is <b style={{ ...typography.mono, color: c.loss }}>{((pf.combinedMaxDD / fixed.capital) * 100).toFixed(1)}%</b> of it</> : null}
            </span>
          )}
          {fixed.anyChanged && (
            <button type="button" data-testid="pf-lots-reset" onClick={() => patchSizing({ fixedLots: {} })}
              style={{ ...smallBtn("default"), padding: "4px 10px", fontSize: 11.5 }}>Back to the run lots</button>
          )}
        </div>
      )}

      <div style={{ marginTop: 8, fontSize: 11, color: c.text.tertiary, lineHeight: 1.5 }}>
        Change a strategy's lots and every tab below follows at once: no new backtest. 0 leaves a strategy out. Each trade's gross P&L and
        its turnover charges (STT, exchange, stamp duty) move with the lots; the flat ₹20-an-order brokerage does not, so the figures
        match a real run at those lots.
        {selRuns.map((r) => [r, partLotsOf(r, st.lots[r.strategy_id])]).filter(([, l]) => l.length).map(([r, l]) => (   // ── EMBER_F_20270101 ──
          <span key={r.run_id} data-testid="pf-lots-parts"> Only near for {label(r.strategy_id)}: DTE × lots{" "}
            {l.map((x) => `${x.dte}:${x.mult} makes ${x.real} ${x.real === 1 ? "lot" : "lots"} in a real run, here ${Number(x.here.toFixed(2))} are counted`).join("; ")}.</span>
        ))}
        {knobs.length > 0 && (
          <span data-testid="pf-lots-knobs"> Rupee limits move with the lots, as they do live:{" "}
            {knobs.map(({ run, list }, i) => {
              const sid = run.strategy_id, L = st.lots[sid];
              return (
                <span key={run.run_id}>{i ? "; " : ""}{label(sid)}{" "}
                  {list.map((k, j) => (
                    <span key={k.key}>{j ? ", " : ""}{k.label} {fmtInr(k.value)} at {k.runLots} lots{L > 0 && L !== k.runLots && k.perLot ? ` → ${fmtInr(k.perLot * L)} at ${L}` : ""}</span>
                  ))}
                </span>
              );
            })}.
          </span>
        )}
      </div>

      {/* ── the combination finder ── */}
      {model && (
        <div data-testid="pf-finder" style={{ marginTop: 12, paddingTop: 10, borderTop: `1px dashed ${c.border.dark}` }}>
          <button type="button" data-testid="pf-finder-toggle" onClick={() => patchFinder((f) => ({ open: !f.open }))}
            style={{ ...smallBtn("default"), padding: "5px 12px", fontSize: 12 }}>
            {finder.open ? "▾" : "▸"} Find a combination
          </button>
          <span style={{ fontSize: 11.5, color: c.text.muted, marginLeft: 10 }}>
            Tries every mix of lots inside the ranges you give and ranks them, within your limits.
          </span>
          {finder.open && (
            <div style={{ marginTop: 10 }}>
              <div style={{ display: "flex", gap: 14, flexWrap: "wrap", alignItems: "flex-end" }}>
                {selRuns.map((r) => {
                  const sid = r.strategy_id, rg = rangeOf(sid);
                  const setR = (k, v) => patchFinder((f) => ({ ranges: { ...f.ranges, [sid]: { ...rg, ...(f.ranges[sid] || {}), [k]: v } } }));
                  return (
                    <div key={r.run_id} style={{ display: "flex", flexDirection: "column", gap: 3, fontSize: 11, color: c.text.muted }}>
                      <span><StratChip sid={sid} c={c} /> lots</span>
                      <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                        <input type="number" min="0" data-testid={`pf-find-min-${sid}`} style={numIn(48)} value={rg.min} onChange={(e) => setR("min", e.target.value)} />
                        <span>to</span>
                        <input type="number" min="0" data-testid={`pf-find-max-${sid}`} style={numIn(48)} value={rg.max} onChange={(e) => setR("max", e.target.value)} />
                      </span>
                    </div>
                  );
                })}
              </div>
              <div style={{ display: "flex", gap: 14, flexWrap: "wrap", alignItems: "flex-end", marginTop: 10 }}>
                {fld("Max drawdown ₹ up to", "maxDD", "any", 120, "Keep only mixes whose combined Max DD is at most this")}
                {fld("Worst month loss ₹ up to", "worstMonth", "any", 120, "Keep only mixes whose worst month lost at most this")}
                {fld("Total lots up to", "maxTotalLots", "any", 90, "Keep only mixes with at most this many lots in all")}
                {fld("Capital ₹ up to", "capital", anyCap ? "any" : "needs ₹ per lot", 130,
                  "Keep only mixes that need at most this capital. Fill Capital per lot for each strategy above first.", !anyCap)}
                <label style={{ display: "flex", flexDirection: "column", gap: 3, fontSize: 11, color: c.text.muted }}>
                  Rank by
                  <select data-testid="pf-find-rank" style={{ ...inputStyle, padding: "5px 8px", fontSize: 12.5 }} value={finder.rank}
                    onChange={(e) => patchFinder({ rank: e.target.value })}>
                    {Object.entries(RANKS).filter(([k]) => k !== "roc" || anyCap).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
                  </select>
                </label>
                <button type="button" data-testid="pf-find-run" disabled={!plan || plan.tooMany || prog != null} onClick={runScan}
                  style={{ ...smallBtn("primary"), opacity: !plan || plan.tooMany ? 0.5 : 1 }}>
                  {prog != null ? `Trying… ${Math.round(prog * 100)}%` : `Try ${plan ? plan.count.toLocaleString("en-IN") : 0} mixes`}
                </button>
              </div>
              {plan && plan.tooMany && (
                <div data-testid="pf-find-toomany" style={{ marginTop: 8, fontSize: 12, color: c.loss }}>
                  ⚠ {plan.count.toLocaleString("en-IN")} mixes is more than the {MAX_COMBOS.toLocaleString("en-IN")} this page tries at once. Narrow a range.
                </div>
              )}
              {scan && ranked && (
                <div data-testid="pf-find-results" style={{ marginTop: 12 }}>
                  <div style={{ fontSize: 12, color: c.text.secondary, marginBottom: 6 }}>
                    <b style={{ color: c.text.primary }}>{ranked.passed.toLocaleString("en-IN")}</b> of {ranked.total.toLocaleString("en-IN")} mixes are within your limits
                    {ranked.passed > ranked.top.length ? ` · the best ${ranked.top.length} shown` : ""}
                    {scan.sig !== sig ? <span style={{ color: c.warning }}> · the ranges changed since this was tried: press Try again</span> : null}
                  </div>
                  {ranked.top.length > 0 && (
                    <div style={{ overflow: "auto", maxHeight: 340 }}>
                      <table style={{ borderCollapse: "collapse", minWidth: 720 }}>
                        <thead style={{ position: "sticky", top: 0, background: c.bg.secondary }}><tr>
                          <th style={th}>#</th>
                          {selRuns.map((r) => <th key={r.run_id} style={{ ...th, textAlign: "center" }}><StratChip sid={r.strategy_id} c={c} /></th>)}
                          <th style={thR}>Lots</th><th style={thR}>Net P&L</th><th style={thR}>Max DD</th><th style={thR}>Return ÷ DD</th>
                          <th style={thR}>Worst month</th><th style={thR}>Worst day</th><th style={thR}>Green months</th>
                          {anyCap && <><th style={thR}>Capital</th><th style={thR}>Return a year</th></>}
                          <th style={th} />
                        </tr></thead>
                        <tbody>
                          {ranked.top.map((row, i) => {
                            const isNow = selRuns.every((r, j) => st.lots[r.strategy_id] === row.lots[j]);
                            return (
                              <tr key={row.lots.join("-")} data-testid="pf-find-row" style={isNow ? { background: c.primaryBg } : undefined}>
                                <td style={{ ...td, color: c.text.muted }}>{i + 1}</td>
                                {row.lots.map((L, j) => <td key={j} style={{ ...td, textAlign: "center", ...typography.mono, fontWeight: 700, color: L ? c.text.primary : c.text.muted }}>{L || "·"}</td>)}
                                <td style={tdR}>{row.totalLots}</td>
                                <td style={{ ...tdR, fontWeight: 700, ...pnlStyle(row.net) }}>{money(row.net)}</td>
                                <td style={{ ...tdR, color: c.loss }}>{fmtInr(row.maxDD)}</td>
                                <td style={tdR}>{rdd(row.rdd)}</td>
                                <td style={{ ...tdR, ...pnlStyle(row.worstMonth) }}>{money(row.worstMonth)}</td>
                                <td style={{ ...tdR, ...pnlStyle(row.worstDay) }}>{money(row.worstDay)}</td>
                                <td style={tdR}>{row.greenPct == null ? "—" : `${row.greenPct.toFixed(0)}%`}</td>
                                {anyCap && <>
                                  <td style={tdR}>{row.capital == null ? "—" : fmtInr(row.capital)}</td>
                                  <td style={tdR}>{row.retOnCapPct == null ? "—" : `${row.retOnCapPct.toFixed(1)}%`}</td>
                                </>}
                                <td style={td}>
                                  {isNow ? <span style={{ fontSize: 11, color: c.text.secondary }}>shown now</span> : (
                                    <button type="button" data-testid="pf-find-use" style={{ ...smallBtn("default"), padding: "3px 10px", fontSize: 11.5 }}
                                      onClick={() => patchSizing({ fixedLots: Object.fromEntries(selRuns.map((r, j) => [r.strategy_id, row.lots[j]])) })}>Use</button>
                                  )}
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                  <div style={{ marginTop: 6, fontSize: 11, color: c.text.tertiary, lineHeight: 1.5 }}>
                    Each mix is scored exactly as this page scores a portfolio (Max DD on the merged trade-by-trade curve), so Use shows the same figures.
                    A backtest's best mix is the one that fitted the past best: prefer a mix that stays good when one strategy has a lot more or less.
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
