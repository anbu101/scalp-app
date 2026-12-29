// frontend/src/pages/backtest/DataNotes.jsx — ── INDEX_RECORDER_20261229 ── (TD-423, DEF-410)
// The days without candles, named above the result of a Sphinx or Beacon backtest. Words: notesText.js.
import React from "react";
import { spacing } from "../../tokens";
import { Notice } from "../../components/kit/ui";
import { notesOf, notesTitle } from "./notesText";

export function DataNotes({ diag }) {
  const notes = notesOf(diag), title = notesTitle(notes);
  if (!notes.length) return null;
  return <Notice data-run-notes tone={title === "Good to know." ? "info" : "warn"} title={title} style={{ marginBottom: spacing.lg }}
    text={notes.map((x) => <span key={x} style={{ display: "block", marginTop: spacing.xs }}>{x}</span>)} />;
}
