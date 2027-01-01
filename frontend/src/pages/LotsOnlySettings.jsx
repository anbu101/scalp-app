/**
 * LOTS-ONLY SETTINGS — UI_MASK  (v2: visual parity with admin Settings)
 *
 * Intended path: src/pages/LotsOnlySettings.jsx
 *
 * The ENTIRE settings surface for non-admin (STANDARD ui_level) licenses.
 * Rendered by Settings.jsx instead of the full admin settings UI.
 *
 * Per strategy the user can see/edit ONLY lot count field(s) and the
 * PAPER/LIVE mode (LIVE additionally gated server-side by live_trading).
 * GET /api/config is masked to exactly these fields for non-admin and
 * POST /api/save_config whitelist-merges — this page is the curtain,
 * config_routes.py is the wall.
 *
 * DESIGN: drawn with the admin Settings page's own parts (components/settings/form.jsx),
 * names and colours from strategies/displayNames.js, so both ui levels feel like one product.
 *
 * Field paths MUST mirror backend _LOTS_PATHS (app/config/lots_whitelist.py).
 */

import { useEffect, useRef, useState, useCallback } from "react";
import { loadStrategySettings, saveStrategyConfig, guardError } from "../api";   // ── AUDIT_FIXES_20261224 ── loadStrategySettings
import { useEntitlements } from "../hooks/useEntitlements";
import { useIsMobile } from "../hooks/useIsMobile";
import { stratColor, stratName, stratSub } from "../strategies/displayNames";
import AccountSelector, { accountWords, alsoSaved, saveAccount } from "../components/AccountSelector"; // ACC2
import SettingsLoadFailed from "../components/SettingsLoadFailed";   // ── AUDIT_FIXES_20261224 ── (DEF-256)
import PaperLotsSection, { paperKey, isPaperLive } from "../components/PaperLotsSection";   // ── PAPER_LOTS_20261030 ──
import { useLiveConfirm } from "../components/LiveConfirm";   // ── LIVE_CONFIRM_20261224 ── (TD-340)
import { lotsProblem } from "../components/liveConfirmRules";
import { UnsavedBar, SaveFormButton, useSaver } from "../components/settings/UnsavedBar";   // ── UI_SAY_IT_20261225 ── (TD-356, finding 5) what is typed and not saved
import { changeWords } from "../components/settings/unsavedRules";
import { Field, ModeState, ModeToggle, Note, RailItem, fieldStyle } from "../components/settings/form";   // ── UI_ONE_LOOK_20261225 ── (TD-360, finding 22) the same parts as the admin page
import { AppearanceSection } from "../components/AppSettingsSection";   // ── THEME_NONADMIN_20260908 ── theme picker for non-admin
import { colors, spacing } from "../tokens";   // ── THEME_PHASE1_20260831 ──

/* ── ordering: same fixed order as the host rail ─────────────── */
const ORDERED_IDS = [
  "SCALP_V1", "SCALP_V3", "SCALP_V5", "IC_V1", "IC_V2", "IC_V4", "TSG_V1", "TSG_V2",
  "BB_V1", "BB_V2", "HA_V1", "TMA_V1", "TMA_V2",
  "VET_V1",
  "ORB_V1",   // ── ORB_V1 ──
  "BRK_V1",   // ── BRK_V1 ── (added 2026-09-02)
  "EMC_V1",   // ── EMC_V1_LIVE_20261011 ──
  "BB_V3",    // ── BB3_PAPER_20261226 ──
  "SNX_V1",   // ── SNX_V1_20261228 ──
];
const NO_TWIN = ["BB_V3", "SNX_V1", "EMC_V1"];   // ── SNX_V1_20261228 ── ── BB3_LIVE_20261229 ── ── EMBER_F_20270101 ── Beacon, Sphinx and Ember have no PAPER + LIVE

/* Mirror of backend LOTS_PATHS grouped into user-facing fields. A field
   with several paths writes the SAME value to each (IC legs uniform). */
const LOTS_FIELDS = {
  SCALP_V1:  [{ label: "Number of Lots", helper: "For every trade it takes.", paths: ["quantity.lots"] }],
  SCALP_V3:  [{ label: "Number of Lots", helper: "For every trade it takes.", paths: ["quantity.lots"] }],
  SCALP_V5:  [{ label: "Number of Lots", helper: "For every trade it takes.", paths: ["quantity.lots"] }],
  HA_V1:     [{ label: "Number of Lots", helper: "For every trade it takes.", paths: ["quantity.lots"] }],
  BB_V1:     [{ label: "Total Lots", helper: "For calls and for puts alike.", paths: ["lots"] }],
  BB_V2:     [{ label: "CE Lots", helper: "For trades in calls.", paths: ["ce_lots"] },
              { label: "PE Lots", helper: "For trades in puts.", paths: ["pe_lots"] }],
  TSG_V1:    [{ label: "Number of Lots", helper: "For every trade it takes.", paths: ["lots"] },
              // ── TSG_EXPIRY_LOTS ── 0 = use the same count as above
              { label: "Expiry-Day Lots", helper: "Other lots on expiry day. 0 = the same as Number of Lots.", paths: ["expiry_lots"] }],
  TSG_V2:    [{ label: "Number of Lots", helper: "For every trade it takes.", paths: ["lots"] },   // ── TSG_V2_20261216 ──
              { label: "Expiry-Day Lots", helper: "Other lots on expiry day. 0 = the same as Number of Lots.", paths: ["expiry_lots"] }],
  TMA_V1:    [{ label: "Number of Lots", helper: "For both legs of every trade.", paths: ["c1.sell.lots", "c1.buy.lots"] }],
  TMA_V2:    [{ label: "Number of Lots", helper: "For both legs of every trade.", paths: ["s1.main.lots", "s1.hedge.lots"] }],
  VET_V1:    [{ label: "Number of Lots", helper: "One trade at a time, every leg with these lots.", paths: ["quantity.lots"] }],
  ORB_V1:    [{ label: "Number of Lots", helper: "For every trade it takes.", paths: ["lots"] }],   // ── ORB_V1 ──
  EMC_V1:    [{ label: "Number of Lots", helper: "For every trade it takes. 1 lot = 65 NIFTY units, or 25 Sensex units.", paths: ["lots"] }],   // ── EMC_V1_LIVE_20261011 ── ── EMBER_F_20270101 ──
  BRK_V1:    [{ label: "Number of Lots", helper: "For every trade it takes. 1 lot = 65 units.", paths: ["quantity.lots"] }],   // ── BRK_V1 ──
  BB_V3:     [{ label: "Number of Lots", helper: "For every trade it takes. 1 lot = 30 BankNifty units.", paths: ["lots"] }],   // ── BB3_PAPER_20261226 ──
  SNX_V1:    [{ label: "Number of Lots", helper: "For every trade it takes. 1 lot = 25 Sensex units.", paths: ["lots"] }],   // ── SNX_V1_20261228 ──
  // ── IC_SPLIT ── IC_V1 (legacy EOD) has NO adjustment legs, so its lots
  // field must NOT write adjust.* paths — the backend whitelist rejects
  // them for this id and a silent partial save is worse than an error.
  IC_V1:     [{ label: "Number of Lots", helper: "For every leg of the trade.", paths: [
                "legs.0.lots", "legs.1.lots", "legs.2.lots", "legs.3.lots"] }],
  IC_V2:     [{ label: "Number of Lots", helper: "For every leg of the trade.", paths: [
                "legs.0.lots", "legs.1.lots", "legs.2.lots", "legs.3.lots",
                "adjust.L1.lots", "adjust.L2.lots"] }],
  IC_V4:     [{ label: "Number of Lots", helper: "For every leg of the trade.", paths: [   // ── IC4_ICEFIELD_20261211 ──
                "legs.0.lots", "legs.1.lots", "legs.2.lots", "legs.3.lots",
                "adjust.L1.lots", "adjust.L2.lots"] }],
};

const isLiveMode = (m) => m === "LIVE" || m === "PAPER_LIVE";

/* ── dotted-path helpers (list indices are numeric segments) ─────────── */
function pathGet(obj, dotted) {
  let cur = obj;
  for (const seg of dotted.split(".")) {
    if (cur == null) return undefined;
    cur = Array.isArray(cur) ? cur[Number(seg)] : cur[seg];
  }
  return cur;
}
function pathSet(obj, dotted, value) {
  const segs = dotted.split(".");
  let cur = obj;
  for (let i = 0; i < segs.length - 1; i++) {
    const seg = segs[i];
    const nextIsIndex = /^\d+$/.test(segs[i + 1]);
    if (Array.isArray(cur)) {
      const idx = Number(seg);
      if (cur[idx] == null) cur[idx] = nextIsIndex ? [] : {};
      cur = cur[idx];
    } else {
      if (cur[seg] == null || typeof cur[seg] !== "object") cur[seg] = nextIsIndex ? [] : {};
      cur = cur[seg];
    }
  }
  const last = segs[segs.length - 1];
  if (Array.isArray(cur)) cur[Number(last)] = value;
  else cur[last] = value;
}

/* ─────────────────────────────────────────────
   Per-strategy detail pane (data logic unchanged)
───────────────────────────────────────────── */

// ── UI_SAY_IT_20261225 ── (TD-356, finding 5) shown: a pane with something typed stays open behind the others, so that nothing typed is
// lost on the way to another strategy. forms: the page's list of {save, undo}; onUnsaved: what is typed and not saved, for the bar;
// onSave: this form through the page's saver, which shows every result; busy: it is saving.
function StrategyDetail({ id, shown, busy, maxLots, canLive, askSave, forms, onSave, onUnsaved, onMode, onRecovered }) {   // ── MAX_LOTS ── canLive: LIVE_CONFIRM_20261224
  const isMobile = useIsMobile();
  const fields = LOTS_FIELDS[id] || [];
  const [values, setValues] = useState({});
  const [mode, setMode] = useState(null);
  const [saving, setSaving] = useState(false);
  const [ok, setOk] = useState(false);   // saved a moment ago
  const [paperLots, setPaperLots] = useState({});   // ── PAPER_LOTS_20261030 ──
  const [account, setAccount] = useState();   // ── UI_SAY_IT_20261225 ── {from, to}: picked and not saved
  // ── AUDIT_FIXES_20261224 ── (DEF-256) nothing can be saved before the stored lots and mode were read once
  const [was, setWas] = useState(null);   // ── UI_SAY_IT_20261225 ── (was "loaded") the form as it was last read or saved; null = never read
  const [failed, setFailed] = useState(null);

  // ── UI_SAY_IT_20261225 ──
  const typed = { values, mode, paperLots };
  const latest = useRef(typed);
  latest.current = typed;
  const show = (form) => { setValues(form.values); setPaperLots(form.paperLots); setMode(form.mode); };

  const untouched = (form) => Object.keys(form).every((k) => form[k] === latest.current[k]);   // nothing typed since
  const turn = useRef(0);   // an answer that a newer read or a save has overtaken is dropped

  /** sent = after a save, the form as it was sent: what was typed since then stays, and counts as not saved */
  const load = useCallback(async (sent) => {
    const mine = ++turn.current;
    try {
      const cfg = await loadStrategySettings(id);   // ── AUDIT_FIXES_20261224 ── (DEF-256)
      if (mine !== turn.current) return true;
      // Derive fields from id INSIDE the callback — [id] deps are then
      // legitimately complete, no eslint suppression needed.
      const flds = LOTS_FIELDS[id] || [];
      const v = {};
      for (const f of flds) v[f.label] = pathGet(cfg, f.paths[0]) ?? 1;
      const form = { values: v, mode: cfg.trade_execution_mode ?? "PAPER",
        paperLots: cfg.paper_lots && typeof cfg.paper_lots === "object" ? cfg.paper_lots : {} };   // ── PAPER_LOTS_20261030 ──
      if (!sent || untouched(sent)) show(form);
      setWas(form); setFailed(null);   // ── AUDIT_FIXES_20261224 ── (DEF-256)
      onMode(id, form.mode);
      return true;
    } catch (e) { if (mine === turn.current) setFailed({ unreadable: !!e.unreadable }); return false; }   /* keep last state */
  }, [id, onMode]);
  const retry = async () => { if (await load()) onRecovered?.(); };   // ── AUDIT_FIXES_20261224 ── (DEF-256)

  useEffect(() => { load(); }, [load]);

  // ── MAX_LOTS ── client-side clamp mirrors the server's _clamp_lots (the server remains the wall; this keeps the UI honest pre-save).
  const allowed = (v) => { const n = Math.max(0, Math.floor(Number(v) || 0)); return maxLots > 0 && n > maxLots ? maxLots : n; };
  const capped = (table) => Object.fromEntries(Object.entries(table).map(([k, v]) => [k, allowed(v)]));
  /** What a save of this form sends. asIs: the lots as they stand in the fields, to see what is changed; a number above the
      licence's limit is a change too, although a save sends the limit. */
  function payloadOf(form, asIs) {
    const lots = asIs ? (v) => Number(v) || 0 : allowed;
    const payload = {};
    for (const f of fields) for (const p of f.paths) pathSet(payload, p, lots(form.values[f.label]));
    // ── PAPER_LOTS_20261030 ── paper twin lots, same clamp as live lots
    payload.paper_lots = {};
    for (const f of fields) for (const p of f.paths) payload.paper_lots[paperKey(p)] = lots(form.paperLots[paperKey(p)]);
    if (form.mode != null) payload.trade_execution_mode = form.mode;
    return payload;
  }

  // ── UI_SAY_IT_20261225 ── what is typed and not saved
  const changes = was ? changeWords(id, payloadOf(was, true), payloadOf(typed, true)) : [];
  const sends = was ? changeWords(id, payloadOf(was), payloadOf(typed)) : [];   // the bar names the lots that will be saved, where they differ from the saved ones
  const words = [...(sends.length ? sends : changes), ...accountWords(was && account)];
  // KILL or another device may have changed the mode since: read again when the window is looked at again, unless something is typed here
  const idle = shown && !words.length && !saving && !busy;
  useEffect(() => {
    if (!idle) return undefined;
    const again = () => { if (document.visibilityState !== "hidden") load(latest.current); };
    window.addEventListener("focus", again);
    document.addEventListener("visibilitychange", again);
    return () => { window.removeEventListener("focus", again); document.removeEventListener("visibilitychange", again); };
  }, [idle, load]);
  useEffect(() => { onUnsaved(id, words); }, [id, onUnsaved, words.join("\n")]);

  /** Answers null when it was saved, else the reason. */
  async function save() {
    const payload = payloadOf(typed);
    // ── LIVE_CONFIRM_20261224 ── LIVE or more lots asks first; without live trading on the licence the server saves PAPER
    const formToo = !account || changes.length > 0;   // false: only the account is to be saved
    if (formToo && !(await askSave(id, canLive || mode == null ? payload : { ...payload, trade_execution_mode: "PAPER" }, account?.to))) {
      return lotsProblem(id, payloadOf(was, true), payload) || "you did not confirm it.";
    }
    if (account) {   // nothing is sent before the yes; then the account first: nothing goes LIVE on the account it was to leave
      const why = await saveAccount(id, account.to);
      if (why) return why;
      setAccount(undefined);
      if (!formToo) return null;
    }
    setSaving(true); setOk(false);
    turn.current += 1;   // what was asked for before this save is old now
    try {
      await saveStrategyConfig(id, payload);
      const taken = { mode, values: capped(values), paperLots: capped(paperLots) };
      setOk(true); setWas(taken);
      // Reload so the pane reflects what the backend ACTUALLY persisted
      // (mode may downgrade to PAPER via the live_trading gate; lots may
      // clamp to the license max).
      if (!(await load(typed))) { onMode(id, mode); if (untouched(typed)) show(taken); }
      setTimeout(() => setOk(false), 2500);
      return null;
    } catch (e) {
      return alsoSaved(account, guardError(e));
    } finally {
      setSaving(false);
    }
  }
  useEffect(() => { forms.current[id] = { save, undo: () => { show(was); setAccount(undefined); } }; });   // after every change, so that they use what is typed now
  useEffect(() => () => { delete forms.current[id]; }, [id, forms]);

  return (
    <div style={{
      background: colors.bg.secondary,
      border: `1px solid ${colors.border.medium}`,
      borderRadius: 12, overflow: "hidden",
      display: shown ? "flex" : "none", flexDirection: "column", minHeight: 320,
    }}>
      {/* Header — mirrors admin DetailPane */}
      <div style={{
        padding: `${spacing.md}px ${spacing.xl}px`,
        background: colors.bg.tertiary,
        borderBottom: `1px solid ${colors.border.medium}`,
        display: "flex", alignItems: "center", justifyContent: "space-between",
        flexShrink: 0, gap: spacing.md, flexWrap: isMobile ? "wrap" : undefined,   // ── UI_SAY_IT_20261225 ── a long name and "Save changes" do not fit one line of a phone
      }}>
        <div style={{ display: "flex", alignItems: "center", gap: spacing.md, minWidth: 0 }}>
          <span style={{
            width: 10, height: 10, borderRadius: 5, flexShrink: 0,
            background: stratColor(id),
          }} />
          <span style={{ fontSize: 16, fontWeight: 700, color: colors.text.primary, flexShrink: 0 }}>
            {stratName(id, false)}
          </span>
          {isMobile ? null : <span style={{
            fontSize: 13, color: colors.text.tertiary,
            overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
          }}>
            {stratSub(id, false)}
          </span>}
        </div>
        {was && (   /* ── UI_SAY_IT_20261225 ── the title shows the saved mode; what did not work is said in the bar */
          <div style={{ display: "flex", alignItems: "center", gap: spacing.sm, flexShrink: 0, marginLeft: "auto" }}>
            <ModeState mode={was.mode} size={12} />
            <SaveFormButton changed={words.length > 0} onClick={onSave} saving={saving || busy} ok={ok} disabled={!words.length} />
          </div>
        )}
      </div>

      {/* Body */}
      <div data-testid="settings-form" style={{ flex: 1, overflowY: "auto", padding: `4px ${isMobile ? 16 : spacing.xl}px ${spacing.lg}px` }}>
        {/* ── AUDIT_FIXES_20261224 BEGIN ── (DEF-256) never loaded: no form, nothing to save */}
        {failed && !was ? (
          <div style={{ marginTop: spacing.lg }}><SettingsLoadFailed onRetry={retry} unreadable={failed.unreadable} /></div>
        ) : (<>
        {/* ── AUDIT_FIXES_20261224 END ── */}
        <Field label="Mode" helper={`OFF: no new trades. PAPER: practice. LIVE: real orders. ${NO_TWIN.includes(id) ? "" : "PAPER + LIVE: both. "}Counts from the next trade.`}>
          <ModeToggle value={mode} onChange={setMode} modes={NO_TWIN.includes(id) ? ["OFF", "PAPER", "LIVE"] : undefined} />
        </Field>
        {/* ── UI_SAY_IT_20261225 ── the server saves PAPER then (config_routes._whitelist_merge); it did so without a word */}
        {!canLive && isLiveMode(mode) && (
          <div data-testid="no-live-licence" style={{ fontSize: 13, lineHeight: 1.5, color: colors.warning, padding: `${spacing.sm}px 0` }}>
            Your licence has no live trading: this will be saved as PAPER.
          </div>
        )}

        {fields.map((f) => (
          <Field key={f.label} label={f.label}
            helper={maxLots > 0 ? `${f.helper} At most ${maxLots} lots.` : f.helper}>
            <input type="number" min={0} step={1} max={maxLots || undefined} value={values[f.label] ?? ""}
              onChange={(e) => setValues((s) => ({ ...s, [f.label]: e.target.value }))} style={{ ...fieldStyle(isMobile), width: 120 }} />
            {/* ── UI_SAY_IT_20261225 ── the save sends the limit then */}
            {maxLots > 0 && Number(values[f.label]) > maxLots && (
              <div data-testid="over-limit" style={{ marginTop: 6, fontSize: 13, lineHeight: 1.45, color: colors.warning }}>Your licence allows {maxLots} lots: {maxLots} will be saved.</div>
            )}
          </Field>
        ))}
        {/* ── PAPER_LOTS_20261030 ── paper-twin size, PAPER+LIVE only */}
        {isPaperLive(mode) && (
          <PaperLotsSection
            rows={fields.map((f) => ({ label: f.label, paths: f.paths, live: values[f.label] }))}
            paper={paperLots} maxLots={maxLots}
            onSet={setPaperLots} />
        )}
        {shown && <AccountSelector strategyId={id} picked={account} onPick={setAccount} />} {/* ACC2 */}   {/* ── UI_SAY_IT_20261225 ── read again each time the pane is shown: it posts the accounts of every strategy */}

        <Note>Everything else about this strategy is managed for you.</Note>
        </>)}   {/* ── AUDIT_FIXES_20261224 ── (DEF-256) */}
      </div>
    </div>
  );
}

/* ─────────────────────────────────────────────
   Page — rail + detail, mirroring admin Settings
───────────────────────────────────────────── */

export default function LotsOnlySettings() {
  const { loaded, allowsStrategy, license } = useEntitlements();
  // ── MAX_LOTS ── cap from the signed token (server floors non-admin to 5)
  const maxLots = Number(license?.entitlements?.max_lots) || 0;
  const isMobile = useIsMobile();
  const [primaryId, setPrimaryId] = useState(null);
  const [modes, setModes] = useState({});
  const [modesTick, setModesTick] = useState(0);   // ── AUDIT_FIXES_20261224 ── (DEF-256) read the rail's modes again after a Retry worked
  // ── UI_SAY_IT_20261225 BEGIN ── (TD-356, finding 5) the open panes report here what is typed and not saved
  const { askSave, dialog: confirmDialog } = useLiveConfirm();   // ── LIVE_CONFIRM_20261224 ── (TD-340) here and not in a pane: a hidden pane could not show it
  const forms = useRef({});
  const [words, setWords] = useState({});   // {id: ["mode PAPER → LIVE"]}
  const onUnsaved = useCallback((id, w) => setWords((p) => ({ ...p, [id]: w })), []);
  const onMode = useCallback((id, m) => setModes((p) => ({ ...p, [id]: m })), []);
  const saver = useSaver((id) => forms.current[id].save());
  // ── UI_SAY_IT_20261225 END ──

  // Rail status dots: light one fetch per entitled strategy.
  const ids = ORDERED_IDS.filter((id) => allowsStrategy(id));
  useEffect(() => {
    if (!loaded) return;
    let alive = true;
    (async () => {
      for (const id of ids) {
        let m = null;
        try { m = (await loadStrategySettings(id)).trade_execution_mode ?? "PAPER"; } catch { /* not read: no mode is shown */ }   // ── AUDIT_FIXES_20261224 ── (DEF-256)
        if (!alive) return;
        onMode(id, m);   // ── UI_SAY_IT_20261225 ── one by one: the whole list at the end could put an older mode over one saved meanwhile
      }
    })();
    return () => { alive = false; };
    // deps: ids derives from loaded + entitlements; join() keeps it stable
  }, [loaded, ids.join(","), modesTick]);

  // ── UI_SAY_IT_20261225 ──
  const unsaved = ids.filter((id) => words[id]?.length).map((id) => ({ id, name: stratName(id, false), words: words[id] }));
  const isUnsaved = (id) => unsaved.some((x) => x.id === id);
  const undoAll = () => { unsaved.forEach(({ id }) => forms.current[id]?.undo()); saver.clear(); };

  // Fail CLOSED — never flash an unfiltered surface pre-license.
  if (!loaded) return null;

  // ── THEME_NONADMIN_20260908 ── "APPEARANCE" is a pseudo rail id (not a strategy); it is valid
  // even when the license has no strategies, so it is checked before ids[].
  const active = primaryId === "APPEARANCE" ? "APPEARANCE"
    : (primaryId && ids.includes(primaryId) ? primaryId : ids[0]);

  if (!ids.length) {
    // ── THEME_NONADMIN_20260908 ── no strategies: still let them pick a theme.
    return (
      <div style={{ maxWidth: 720, margin: "0 auto", padding: spacing.lg }}>
        <div style={{ color: colors.text.muted, fontSize: 14, padding: spacing.xl, textAlign: "center" }}>
          No strategies are enabled on this license.
        </div>
        <AppearanceSection />
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", minHeight: "calc(100vh - 100px)" }}>   {/* ── UI_SAY_IT_20261225 ── room for the bar at the bottom of the window */}
    <div style={{
      display: "flex", flexDirection: isMobile ? "column" : "row", width: "100%", boxSizing: "border-box",
      gap: spacing.lg, padding: spacing.lg,
      maxWidth: 1100, margin: "0 auto", alignItems: "stretch",
    }}>
      {/* ── UI_FIT_20261225 ── (TD-357) a title like every other page: the phone's bell stands beside it, no longer on the list of strategies */}
      {isMobile && <h1 style={{ margin: 0, fontSize: 24, fontWeight: 700, lineHeight: "30px", color: colors.text.primary }}>Settings</h1>}
      {/* Rail */}
      <div style={{
        width: isMobile ? "100%" : 230, flexShrink: 0,
        background: colors.bg.secondary,
        border: `1px solid ${colors.border.medium}`,
        borderRadius: 12,
        padding: spacing.sm,
        display: "flex",
        flexDirection: isMobile ? "row" : "column",
        gap: 2,
        overflowX: isMobile ? "auto" : "hidden",
        alignSelf: "flex-start",
        position: isMobile ? "static" : "sticky", top: spacing.lg,
      }}>
        {!isMobile && <div style={{ padding: "6px 12px 4px", fontSize: 13, fontWeight: 600, color: colors.text.tertiary }}>Strategies</div>}
        {ids.map((id) => (
          <div key={id} style={{ minWidth: isMobile ? 170 : undefined }}>
            <RailItem
              data-strategy={id}
              name={stratName(id, false)}
              color={stratColor(id)}
              sub={stratSub(id, false)}
              mode={modes[id]}
              active={active === id}
              dirty={isUnsaved(id)}
              onClick={() => setPrimaryId(id)}
            />
          </div>
        ))}
        {/* ── THEME_NONADMIN_20260908 ── pinned below strategies, mirrors the admin APP rail item */}
        <div style={{ minWidth: isMobile ? 170 : undefined, marginTop: isMobile ? 0 : spacing.sm }}>
          <RailItem name="App Settings" sub="Theme and pages" color={colors.primary} active={active === "APPEARANCE"} onClick={() => setPrimaryId("APPEARANCE")} />
        </div>
      </div>

      {/* Detail */}
      <div style={{ flex: 1, minWidth: 0 }}>
        {active === "APPEARANCE" && <AppearanceSection />   /* ── THEME_NONADMIN_20260908 ── */}
        {/* ── UI_SAY_IT_20261225 ── the picked strategy, and behind it every one with something typed */}
        {ids.filter((id) => id === active || isUnsaved(id)).map((id) => (
          <StrategyDetail key={id} id={id} shown={id === active} busy={saver.busy} maxLots={maxLots} askSave={askSave} forms={forms}
            canLive={license?.entitlements?.live_trading !== false}
            onSave={() => saver.save(unsaved.filter((x) => x.id === id))}
            onUnsaved={onUnsaved} onMode={onMode}
            onRecovered={() => setModesTick((n) => n + 1)} />
        ))}
      </div>
    </div>
    <UnsavedBar items={unsaved} saver={saver} onUndo={undoAll} style={{ width: "calc(100% - 32px)", maxWidth: 1068, boxSizing: "border-box", margin: "auto auto 16px" }} />   {/* ── UI_SAY_IT_20261225 ── */}
    {confirmDialog}
    </div>
  );
}