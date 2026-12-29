// frontend/src/pages/backtest/notesText.js — ── INDEX_RECORDER_20261229 ── (TD-423, DEF-410)
// What a run says about candles that are not stored: the sentences come from the runner (diag "data_notes"). No JSX and
// no imports, so node can test it (frontend/scripts/test_data_notes.mjs).
export const notesOf = (diag) => (Array.isArray(diag?.data_notes) ? diag.data_notes.filter((x) => typeof x === "string" && x) : []);

// The lines of the CSV, before its settings and trades; none for a run over whole days.
export const notesCsv = (diag, esc) => {
  const notes = notesOf(diag);
  return notes.length ? ["DATA NOTES", ...notes.map(esc), ""] : [];
};

export const notesTitle = (notes) => (notes.some((x) => / missing /.test(x)) ? "Some market data is missing." : "Good to know.");
