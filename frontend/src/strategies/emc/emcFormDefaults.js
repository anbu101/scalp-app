// ── EMC_FORM_EDE_20261215 ── Ember Backtest form defaults = Edition E (Bible EMC_V1_Ember_Bible_EdE_20261212.pdf).
// The form remembers every field in localStorage (scalp_backtest_emc_v1). A form saved before this change
// holds the old 2026-10-11 values, so it is moved to Edition E ONCE: the rules reset, lots / lot size /
// DTE × lots stay. After that the stamp `ed: "E"` is saved with the form and later edits are kept.
export const EMC_FORM_EDITION = "E";

export const EMC_FORM_DEFAULTS = {
  spotTf: 5, optTf: 5, fast: 7, slow: 20, optCheck: "intrabar", dir: "BOTH",
  selMin: 150, selMax: 200, selPick: "highest", fill: "next_open", optMinBars: 0, optWarm: 3,
  sl: 31, tp: 100, trailOn: false, trailTrig: 20, trailGap: 15, xover: true,
  cutoff: "14:00", eod: "15:15", maxDay: 0, maxLoss: 4,
  lots: 1, lotSize: 0, skipExpiry: false, dteMult: "", gapCross: true,
  skipFrom: "09:30", skipTo: "11:00", carry: false,
  armHyst: 0.0075, rearmTp: true, blkNoEntry: true, expSl: 18, expCutoff: "13:15",
  leg: "BUY", hedgeOn: false, hedgeMax: 5, hedgeSynth: true,
};

const KEEP = ["lots", "lotSize", "dteMult"];

// saved = the parsed localStorage object (or anything else). Returns the full form values.
export function emcFormFromSaved(saved) {
  const s = saved && typeof saved === "object" && !Array.isArray(saved) ? saved : {};
  if (s.ed === EMC_FORM_EDITION) return { ...EMC_FORM_DEFAULTS, ...s };
  const kept = {};
  for (const k of KEEP) if (s[k] !== undefined && s[k] !== null) kept[k] = s[k];
  return { ...EMC_FORM_DEFAULTS, ...kept, ed: EMC_FORM_EDITION };
}
