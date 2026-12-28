/* frontend/src/components/settings/UnsavedBar.jsx — ── UI_SAY_IT_20261225 ── (TD-356, finding 5)
 *
 * What the Settings page shows while something typed is not saved: the bar at the bottom of the window with Undo and
 * Save, the question before the page is left (leaveGuard.js), the amber dot, and the form's own Save button. Used by the
 * admin page and the standard users' page.
 * What counts as changed, and its words: unsavedRules.js. How a form is saved stays with the page.
 */
import { useEffect, useRef, useState } from "react";
import { colors } from "../../tokens";
import { useIsMobile } from "../../hooks/useIsMobile";
import { useCarScreen } from "../../hooks/useCarScreen";
import { Button, useAsk } from "../kit/ui";
import { useLeaveGuard } from "./leaveGuard";

const LINES = 3, SAID_MS = 5000;

/** Saves strategies one after another. saveOne(id) answers null when it was saved, else the reason; every result is kept for the bar. */
export function useSaver(saveOne) {
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState({ saved: [], why: {} });   // saved: names; why: {id: {name, text}}
  const running = useRef(false);
  useEffect(() => {
    if (busy || !said.saved.length) return undefined;
    const t = setTimeout(() => setSaid((s) => ({ ...s, saved: [] })), SAID_MS);
    return () => clearTimeout(t);
  }, [busy, said]);
  /** rows = [{id, name}]; true when all of them were saved */
  const save = async (rows) => {
    if (running.current) return false;
    running.current = true;
    setBusy(true);
    const saved = [], why = {};
    try {
      for (const { id, name } of rows) {
        const text = await saveOne(id);
        if (text) why[id] = { name, text }; else saved.push(name);
        setSaid({ saved: [...saved], why: { ...why } });
      }
    } finally { running.current = false; setBusy(false); }
    return saved.length === rows.length;
  };
  /** id = only the reason of this one */
  const clear = (id) => setSaid((s) => (id ? { ...s, why: { ...s.why, [id]: undefined } } : { saved: [], why: {} }));
  return { busy, ...said, save, clear };
}

/** items = what is typed and not saved: [{id, name, words}]. A form that was sent once more without a change, and refused, is listed too, with the reason. */
export function UnsavedBar({ items, saver, onUndo, style }) {
  const isMobile = useIsMobile(), car = useCarScreen();
  const { ask, dialog } = useAsk();
  const latest = useRef({ items, saver });
  useEffect(() => { latest.current = { items, saver }; });
  useLeaveGuard(items.length > 0, async () => {
    const list = items.slice(0, LINES).map((x) => `${x.name}: ${x.words.join(", ")}`);
    if (items.length > LINES) list.push(`and ${items.length - LINES} more`);
    const a = await ask({ title: "Save your changes?", text: list.join("\n"), cancel: "Stay here",
      buttons: [["Leave without saving", "leave", "quiet"], ["Save", "save"]] });
    return a === "leave" || (a === "save" && latest.current.saver.save(latest.current.items));   // not everything saved: the page stays, the bar says why
  });
  const { busy, saved, why } = saver;
  // a reason is about what was typed then: it goes as soon as the line of that strategy changes
  const told = useRef({});
  useEffect(() => {
    if (busy) return;
    for (const id of Object.keys(why).filter((k) => why[k])) {
      const line = items.find((x) => x.id === id)?.words.join() ?? "";
      if (told.current[id]?.why !== why[id]) told.current[id] = { why: why[id], line };
      else if (told.current[id].line !== line) saver.clear(id);
    }
  });
  const rows = [...items, ...Object.keys(why).filter((id) => why[id] && !items.some((x) => x.id === id)).map((id) => ({ id, name: why[id].name, words: [] }))];
  if (!rows.length && !saved.length) return dialog;
  const shown = rows.filter((r, i) => i < LINES || why[r.id]);
  const line = ({ id, name, words }) => (<>
    {name}{words.length ? `: ${words.join(", ")}` : ""}
    {why[id] ? <span data-testid="unsaved-why" style={{ display: "block", fontSize: 13, lineHeight: "18px", color: colors.warning }}>Not saved: {why[id].text}</span> : null}
  </>);
  return (<>
    <div data-testid="unsaved-bar" style={{ position: "sticky", bottom: car ? 50 : isMobile ? "calc(108px + env(safe-area-inset-bottom))" : 40, zIndex: 50, marginTop: "auto",
      display: "flex", alignItems: "center", gap: isMobile ? 12 : 14, flexWrap: "wrap", padding: "12px 16px", borderRadius: 12, background: colors.bg.tertiary,
      border: `1px solid ${rows.length ? colors.warning : colors.border.medium}`, boxShadow: "0 10px 30px var(--c-shadow)", fontSize: 14, lineHeight: "20px", color: colors.text.secondary, ...style }}>
      <div style={{ flex: "1 1 260px", minWidth: 0, maxHeight: "40vh", overflowY: "auto", overflowWrap: "anywhere" }}>
        {saved.length ? <div data-testid="unsaved-saved" style={{ paddingLeft: rows.length ? 18 : 0 }}>Saved: {saved.join(", ")}.</div> : null}
        {rows.length ? (
          <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
            <UnsavedDot />
            <div style={{ minWidth: 0 }}>
              <b style={{ fontWeight: 700, color: colors.text.primary }}>Not saved yet.</b>{" "}
              {rows.length === 1 ? line(rows[0]) : shown.map((r) => <div key={r.id}>{line(r)}</div>)}
              {rows.length > shown.length ? <div>and {rows.length - shown.length} more</div> : null}
            </div>
          </div>
        ) : null}
      </div>
      {rows.length ? (
        <div style={{ display: "flex", gap: 8, flex: isMobile ? "1 1 100%" : "0 0 auto" }}>
          <Button data-testid="unsaved-undo" big={isMobile} disabled={busy} onClick={onUndo} style={isMobile ? { flex: 1 } : null}>Undo</Button>
          <Button data-testid="unsaved-save" kind="primary" big={isMobile} busy={busy} onClick={() => saver.save(rows)} style={isMobile ? { flex: 1 } : null}>{busy ? "Saving…" : "Save"}</Button>
        </div>
      ) : null}
    </div>
    {dialog}
  </>);
}

/** Beside a strategy whose form is changed. */
export const UnsavedDot = () => <span data-testid="unsaved-dot" title="Not saved yet" style={{ width: 8, height: 8, borderRadius: 4, background: colors.warning, flexShrink: 0 }} />;

/** The form's own button says whether there is something to save. ok = saved a moment ago. */
export function SaveFormButton({ changed, saving, ok, disabled, onClick }) {
  const isMobile = useIsMobile();
  return (
    <Button data-testid="form-save" kind={changed ? "primary" : "quiet"} big={isMobile} busy={saving} disabled={disabled} onClick={onClick}>
      {saving ? "Saving…" : changed ? "Save changes" : ok ? "✓ Saved" : "Saved"}
    </Button>
  );
}
