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
 * DESIGN: deliberately mirrors the admin Settings page's components —
 * StrategyRailItem (accent bar + status dot + dirty dot), DetailPane
 * shell (tertiary header, ModeChip, blue SaveButton), ModeToggle pill
 * group and Field rows — so both ui levels feel like one product.
 *
 * Field paths MUST mirror backend _LOTS_PATHS (app/config/lots_whitelist.py).
 */

import { useEffect, useState, useCallback } from "react";
import { loadStrategySettings, saveStrategyConfig } from "../api";   // ── AUDIT_FIXES_20261224 ── loadStrategySettings
import { useEntitlements } from "../hooks/useEntitlements";
import { useIsMobile } from "../hooks/useIsMobile";
import { stratName, stratSub } from "../strategies/displayNames";
import AccountSelector from "../components/AccountSelector"; // ACC2
import SettingsLoadFailed from "../components/SettingsLoadFailed";   // ── AUDIT_FIXES_20261224 ── (DEF-256)
import PaperLotsSection, { paperKey, isPaperLive } from "../components/PaperLotsSection";   // ── PAPER_LOTS_20261030 ──
import { useLiveConfirm } from "../components/LiveConfirm";   // ── LIVE_CONFIRM_20261224 ── (TD-340)
import { AppearanceSection } from "../components/AppSettingsSection";   // ── THEME_NONADMIN_20260908 ── theme picker for non-admin
import { colors, spacing, typography, alpha } from "../tokens";   // ── THEME_PHASE1_20260831 ── alpha()

/* ── ordering + accents: same fixed order as the host rail; accent hues
   match STRATEGY_ACCENT on the admin page where defined ─────────────── */
const ORDERED_IDS = [
  "SCALP_V1", "SCALP_V3", "SCALP_V5", "IC_V1", "IC_V2", "IC_V4", "TSG_V1", "TSG_V2",
  "BB_V1", "BB_V2", "HA_V1", "TMA_V1", "TMA_V2",
  "VET_V1",
  "ORB_V1",   // ── ORB_V1 ──
  "BRK_V1",   // ── BRK_V1 ── (added 2026-09-02)
  "EMC_V1",   // ── EMC_V1_LIVE_20261011 ──
];

const ACCENT = {
  SCALP_V1: "#f59e0b", SCALP_V3: "#ec4899", SCALP_V5: "#06b6d4",
  IC_V1: "#14b8a6", IC_V2: "#6366f1", IC_V4: "#0ea5e9", TSG_V1: "#eab308", TSG_V2: "#a855f7",   // ── IC_SPLIT ──
  BB_V1: "#3b82f6", BB_V2: "#3b82f6", HA_V1: "#14b8a6",
  TMA_V1: "#8b5cf6", TMA_V2: "#c084fc",
  VET_V1: "#34d399",
  ORB_V1: "#f59e0b",   // ── ORB_V1 ──
  EMC_V1: "#e11d48",   // ── EMC_V1_LIVE_20261011 ──
  BRK_V1: "#f59e0b",   // ── BRK_V1 ──
};

/* Mirror of backend LOTS_PATHS grouped into user-facing fields. A field
   with several paths writes the SAME value to each (IC legs uniform). */
const LOTS_FIELDS = {
  SCALP_V1:  [{ label: "Number of Lots", helper: "Applies to every trade this strategy takes", paths: ["quantity.lots"] }],
  SCALP_V3:  [{ label: "Number of Lots", helper: "Applies to every trade this strategy takes", paths: ["quantity.lots"] }],
  SCALP_V5:  [{ label: "Number of Lots", helper: "Applies to every trade this strategy takes", paths: ["quantity.lots"] }],
  HA_V1:     [{ label: "Number of Lots", helper: "Applies to every trade this strategy takes", paths: ["quantity.lots"] }],
  BB_V1:     [{ label: "Total Lots", helper: "Both CE and PE trades use this lot count", paths: ["lots"] }],
  BB_V2:     [{ label: "CE Lots", helper: "Lot count for CE-side trades", paths: ["ce_lots"] },
              { label: "PE Lots", helper: "Lot count for PE-side trades", paths: ["pe_lots"] }],
  TSG_V1:    [{ label: "Number of Lots", helper: "Applies to every position this strategy opens", paths: ["lots"] },
              // ── TSG_EXPIRY_LOTS ── 0 = use the same count as above
              { label: "Expiry-Day Lots", helper: "Used only on expiry day · 0 = same as Number of Lots", paths: ["expiry_lots"] }],
  TSG_V2:    [{ label: "Number of Lots", helper: "Applies to every position this strategy opens", paths: ["lots"] },   // ── TSG_V2_20261216 ──
              { label: "Expiry-Day Lots", helper: "Used only on expiry day · 0 = same as Number of Lots", paths: ["expiry_lots"] }],
  TMA_V1:    [{ label: "Number of Lots", helper: "Applies to both legs of every position", paths: ["c1.sell.lots", "c1.buy.lots"] }],
  TMA_V2:    [{ label: "Number of Lots", helper: "Applies to both legs of every position", paths: ["s1.main.lots", "s1.hedge.lots"] }],
  VET_V1:    [{ label: "Number of Lots", helper: "One position at a time; the wing (when selling) always matches this size", paths: ["quantity.lots"] }],
  ORB_V1:    [{ label: "Number of Lots", helper: "One position at a time, max 2 trades/day; everything closed by 13:00", paths: ["lots"] }],   // ── ORB_V1 ──
  EMC_V1:    [{ label: "Number of Lots", helper: "One position at a time; stops after 4 losing trades; everything closed by 15:15", paths: ["lots"] }],   // ── EMC_V1_LIVE_20261011 ──
  BRK_V1:    [{ label: "Number of Lots", helper: "One breakout trade per session; 65 qty per lot", paths: ["quantity.lots"] }],   // ── BRK_V1 ──
  // ── IC_SPLIT ── IC_V1 (legacy EOD) has NO adjustment legs, so its lots
  // field must NOT write adjust.* paths — the backend whitelist rejects
  // them for this id and a silent partial save is worse than an error.
  IC_V1:     [{ label: "Number of Lots", helper: "Applies to every leg of the position", paths: [
                "legs.0.lots", "legs.1.lots", "legs.2.lots", "legs.3.lots"] }],
  IC_V2:     [{ label: "Number of Lots", helper: "Applies to every leg of the position (adjustments included)", paths: [
                "legs.0.lots", "legs.1.lots", "legs.2.lots", "legs.3.lots",
                "adjust.L1.lots", "adjust.L2.lots"] }],
  IC_V4:     [{ label: "Number of Lots", helper: "Applies to every leg (adjustments and the second condor included)", paths: [   // ── IC4_ICEFIELD_20261211 ──
                "legs.0.lots", "legs.1.lots", "legs.2.lots", "legs.3.lots",
                "adjust.L1.lots", "adjust.L2.lots"] }],
};

// ── IC_SPLIT ── both IC instances support OFF (they ship OFF by default)
// ── FLEET_MODES_20260923 ── every strategy offers all four modes
const MODES_FOR = (_id) => ["OFF", "PAPER", "LIVE", "PAPER_LIVE"];
const MODE_LABEL = { OFF: "⏸ OFF", PAPER: "✏️ PAPER", LIVE: "🟢 LIVE", PAPER_LIVE: "✏️+🟢 PAPER+LIVE" };
const isLiveMode = (m) => m === "LIVE" || m === "PAPER_LIVE";
const modeActiveColor = (m) =>
  m === "LIVE" ? colors.success : m === "PAPER_LIVE" ? colors.warning : m === "PAPER" ? colors.primary : colors.text.muted;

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
   Visual components — mirrored from admin Settings
───────────────────────────────────────────── */

const microLabel = {
  fontSize: 10, fontWeight: 500, letterSpacing: "0.5px",
  textTransform: "uppercase", color: colors.text.muted,
};

function RailItem({ id, mode, active, dirty, onClick }) {
  const isLive = isLiveMode(mode);   // ── FLEET_MODES_20260923 ──
  const isOff = mode === "OFF";
  const dot = mode == null ? colors.text.muted : isOff ? colors.text.muted : isLive ? colors.success : colors.primary;
  const modeLabel = mode == null ? "" : isOff ? "OFF" : mode === "PAPER_LIVE" ? "PAPER+LIVE" : isLive ? "LIVE" : "PAPER";   // ── FLEET_MODES_20260923 ──
  const ac = ACCENT[id] || colors.primary;
  return (
    <button
      onClick={onClick}
      aria-current={active ? "true" : undefined}
      style={{
        display: "flex", alignItems: "center", gap: spacing.sm,
        width: "100%", textAlign: "left",
        padding: `${spacing.sm}px ${spacing.md}px`,
        borderRadius: 8,
        border: `1px solid ${active ? `${ac}66` : "transparent"}`,
        background: active ? `${ac}1f` : "transparent",
        cursor: "pointer",
        transition: "background 0.15s ease, border-color 0.15s ease",
        position: "relative", overflow: "hidden",
      }}
      onMouseEnter={(e) => { if (!active) e.currentTarget.style.background = alpha(colors.bg.secondary, 50); }}
      onMouseLeave={(e) => { if (!active) e.currentTarget.style.background = "transparent"; }}
    >
      <span style={{
        position: "absolute", left: 0, top: 0, bottom: 0, width: 3,
        borderRadius: "2px 0 0 2px", background: ac,
        opacity: active ? 1 : 0.55, transition: "opacity 0.2s ease",
      }} />
      <span style={{
        width: 8, height: 8, borderRadius: "50%", flexShrink: 0, marginLeft: 2,
        background: dot, boxShadow: `0 0 6px ${dot}66`,
      }} />
      <div style={{ minWidth: 0, flex: 1 }}>
        <div style={{
          display: "flex", alignItems: "center", gap: 6,
          fontSize: 13, fontWeight: 600,
          color: active ? colors.text.primary : colors.text.secondary,
        }}>
          <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
            {stratName(id, false)}
          </span>
          {dirty && (
            <span title="Unsaved changes" style={{
              width: 6, height: 6, borderRadius: "50%",
              background: colors.warning, flexShrink: 0,
            }} />
          )}
        </div>
        <div style={{ ...microLabel, marginTop: 2, fontSize: 9 }}>
          {stratSub(id, false)}{modeLabel ? ` · ${modeLabel}` : ""}
        </div>
      </div>
    </button>
  );
}

// ── THEME_NONADMIN_20260908 ── "Appearance" rail item. Mirrors RailItem's chrome without any
// stratName/stratSub lookup (no strategy id behind it). Pinned below strategies.
function AppearanceRailItem({ active, onClick }) {
  const ac = colors.primary;
  return (
    <button
      onClick={onClick}
      aria-current={active ? "true" : undefined}
      style={{
        display: "flex", alignItems: "center", gap: spacing.sm,
        width: "100%", textAlign: "left",
        padding: `${spacing.sm}px ${spacing.md}px`,
        borderRadius: 8,
        border: `1px solid ${active ? `${ac}66` : "transparent"}`,
        background: active ? `${ac}1f` : "transparent",
        cursor: "pointer",
        transition: "background 0.15s ease, border-color 0.15s ease",
        position: "relative", overflow: "hidden",
      }}
      onMouseEnter={(e) => { if (!active) e.currentTarget.style.background = alpha(colors.bg.secondary, 50); }}
      onMouseLeave={(e) => { if (!active) e.currentTarget.style.background = "transparent"; }}
    >
      <span style={{
        position: "absolute", left: 0, top: 0, bottom: 0, width: 3,
        borderRadius: "2px 0 0 2px", background: ac,
        opacity: active ? 1 : 0.55, transition: "opacity 0.2s ease",
      }} />
      <span style={{ fontSize: 13, flexShrink: 0, marginLeft: 2 }}>🎨</span>
      <div style={{ minWidth: 0, flex: 1 }}>
        <div style={{ fontSize: 13, fontWeight: 600, color: active ? colors.text.primary : colors.text.secondary }}>
          App Settings
        </div>
        <div style={{ ...microLabel, marginTop: 2, fontSize: 9 }}>Appearance · theme · pages</div>{/* ── PAGE_VISIBILITY_20261117 ── */}
      </div>
    </button>
  );
}

function ModeChip({ mode }) {
  if (!mode) return null;
  const c = modeActiveColor(mode);
  return (
    <span style={{
      ...microLabel, color: c, border: `1px solid ${c}55`,
      background: `${c}14`, padding: "3px 10px", borderRadius: 5, flexShrink: 0,
    }}>
      {mode}
    </span>
  );
}

function ModeToggle({ value, onChange, modes }) {
  const isMobile = useIsMobile();
  return (
    <div style={{
      display: "flex", width: isMobile ? "100%" : "auto", gap: 3,
      background: colors.bg.tertiary, padding: 3, borderRadius: 6,
      border: `1px solid ${colors.border.medium}`,
    }}>
      {modes.map((m) => {
        const active = value === m;
        const activeBg = modeActiveColor(m);
        return (
          <button key={m} onClick={() => onChange(m)}
            style={{
              flex: isMobile ? 1 : undefined,
              padding: isMobile ? "8px 14px" : "4px 14px",
              borderRadius: 4, border: "none",
              background: active ? activeBg : "transparent",
              color: active ? (m === "OFF" ? colors.bg.primary : "#fff") : colors.text.muted,
              fontSize: 11, fontWeight: 600, cursor: "pointer",
              transition: "all 0.15s ease",
              textTransform: "uppercase", letterSpacing: "0.3px",
            }}
          >
            {MODE_LABEL[m] || m}
          </button>
        );
      })}
    </div>
  );
}

function SaveButton({ onClick, saving, status, disabled }) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: spacing.sm }}>
      {status && (
        <span style={{
          padding: "3px 10px", borderRadius: 5, fontSize: 11, fontWeight: 600,
          background: status === "success" ? colors.successBg : colors.warningBg,
          color: status === "success" ? colors.success : colors.warning,
          border: `1px solid ${(status === "success" ? colors.success : colors.warning)}30`,
        }}>
          {status === "success" ? "✓ Saved" : "✗ Failed"}
        </span>
      )}
      <button onClick={onClick} disabled={saving || disabled}
        style={{
          padding: "6px 18px", borderRadius: 5, border: "none",
          background: saving || disabled ? colors.bg.tertiary : colors.primary,
          color: saving || disabled ? colors.text.muted : "#fff",
          fontSize: 12, fontWeight: 600,
          cursor: saving || disabled ? "not-allowed" : "pointer",
          transition: "background 0.15s",
        }}
        onMouseEnter={(e) => { if (!saving && !disabled) e.target.style.background = colors.primaryHover; }}
        onMouseLeave={(e) => { if (!saving && !disabled) e.target.style.background = colors.primary; }}
      >
        {saving ? "Saving…" : "Save"}
      </button>
    </div>
  );
}

const LABEL_W = 160;

function Field({ label: lbl, helper, children }) {
  const isMobile = useIsMobile();   // ── UI_ROLES_20261215 ── on a phone the label sits above its control (the 160 px label column cut LIVE off)
  return (
    <div style={{
      display: "flex", flexDirection: isMobile ? "column" : "row",
      alignItems: isMobile ? "stretch" : "flex-start", gap: isMobile ? spacing.sm : spacing.lg,
      padding: `${spacing.md}px 0`,
      borderBottom: `1px solid ${colors.border.dark}`,
    }}>
      <div style={{ width: isMobile ? "auto" : LABEL_W, flexShrink: 0 }}>
        <div style={{ fontSize: 13, fontWeight: 500, color: colors.text.primary }}>{lbl}</div>
        {helper && (
          <div style={{ fontSize: 10.5, color: colors.text.muted, marginTop: 3, lineHeight: 1.4 }}>
            {helper}
          </div>
        )}
      </div>
      <div style={{ flex: 1, minWidth: 0, display: "flex", alignItems: "center" }}>{children}</div>
    </div>
  );
}

function SectionTitle({ children }) {
  return (
    <div style={{
      ...microLabel, paddingBottom: 6, marginTop: spacing.xl,
      borderBottom: `1px solid ${colors.border.medium}`,
    }}>
      {children}
    </div>
  );
}

function NumberInput({ value, onChange, max }) {
  return (
    <input
      type="number" min={0} step={1} max={max || undefined} value={value ?? ""}
      onChange={(e) => onChange(e.target.value)}
      style={{
        width: 110, padding: "7px 10px", borderRadius: 6,
        background: colors.bg.input, color: colors.text.primary,
        border: `1px solid ${colors.border.light}`,
        fontSize: 13, ...typography.mono,
      }}
    />
  );
}

/* ─────────────────────────────────────────────
   Per-strategy detail pane (data logic unchanged)
───────────────────────────────────────────── */

function StrategyDetail({ id, onDirtyChange, maxLots, canLive, onRecovered }) {   // ── MAX_LOTS ── canLive: LIVE_CONFIRM_20261224
  const fields = LOTS_FIELDS[id] || [];
  const [values, setValues] = useState({});
  const [mode, setMode] = useState(null);
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState("");
  const [dirty, setDirty] = useState(false);
  const [paperLots, setPaperLots] = useState({});   // ── PAPER_LOTS_20261030 ──
  const { askSave, dialog: confirmDialog } = useLiveConfirm();   // ── LIVE_CONFIRM_20261224 ── (TD-340)
  // ── AUDIT_FIXES_20261224 ── (DEF-256) nothing can be saved before the stored lots and mode were read once
  const [loaded, setLoaded] = useState(false);
  const [failed, setFailed] = useState(null);

  const markDirty = (d) => { setDirty(d); onDirtyChange?.(id, d); };

  const load = useCallback(async () => {
    try {
      const cfg = await loadStrategySettings(id);   // ── AUDIT_FIXES_20261224 ── (DEF-256)
      // Derive fields from id INSIDE the callback — [id] deps are then
      // legitimately complete, no eslint suppression needed.
      const flds = LOTS_FIELDS[id] || [];
      const v = {};
      for (const f of flds) v[f.label] = pathGet(cfg, f.paths[0]) ?? 1;
      setValues(v);
      setPaperLots(cfg.paper_lots && typeof cfg.paper_lots === "object" ? cfg.paper_lots : {});   // ── PAPER_LOTS_20261030 ──
      setMode(cfg.trade_execution_mode ?? "PAPER");
      setDirty(false);
      setLoaded(true); setFailed(null);   // ── AUDIT_FIXES_20261224 ── (DEF-256)
      return true;
    } catch (e) { setFailed({ unreadable: !!e.unreadable }); return false; }   /* keep last state */
  }, [id]);
  const retry = async () => { if (await load()) onRecovered?.(); };   // ── AUDIT_FIXES_20261224 ── (DEF-256)

  useEffect(() => { load(); }, [load]);
  useEffect(() => () => onDirtyChange?.(id, false), [id, onDirtyChange]);

  async function save() {
    try {
      const payload = {};
      for (const f of fields) {
        let n = Math.max(0, Math.floor(Number(values[f.label]) || 0));
        // ── MAX_LOTS ── client-side clamp mirrors the server's _clamp_lots
        // (the server remains the wall; this keeps the UI honest pre-save).
        if (maxLots > 0 && n > maxLots) n = maxLots;
        for (const p of f.paths) pathSet(payload, p, n);
      }
      // ── PAPER_LOTS_20261030 ── paper twin lots, same clamp as live lots
      payload.paper_lots = {};
      for (const f of fields) {
        for (const p of f.paths) {
          let n = Math.max(0, Math.floor(Number(paperLots[paperKey(p)]) || 0));
          if (maxLots > 0 && n > maxLots) n = maxLots;
          payload.paper_lots[paperKey(p)] = n;
        }
      }
      if (mode != null) payload.trade_execution_mode = mode;
      // ── LIVE_CONFIRM_20261224 ── LIVE or more lots asks first; without live trading on the licence the server saves PAPER
      if (!(await askSave(id, canLive || mode == null ? payload : { ...payload, trade_execution_mode: "PAPER" }))) return;
      setSaving(true); setStatus("");
      await saveStrategyConfig(id, payload);
      setStatus("success"); markDirty(false);
      // Reload so the pane reflects what the backend ACTUALLY persisted
      // (mode may downgrade to PAPER via the live_trading gate; lots may
      // clamp to the license max).
      await load();
      setTimeout(() => setStatus(""), 2500);
    } catch {
      setStatus("error");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div style={{
      background: colors.bg.secondary,
      border: `1px solid ${colors.border.medium}`,
      borderRadius: 12, overflow: "hidden",
      display: "flex", flexDirection: "column", minHeight: 320,
    }}>
      {/* Header — mirrors admin DetailPane */}
      <div style={{
        padding: `${spacing.md}px ${spacing.xl}px`,
        background: colors.bg.tertiary,
        borderBottom: `1px solid ${colors.border.medium}`,
        display: "flex", alignItems: "center", justifyContent: "space-between",
        flexShrink: 0, gap: spacing.md,
      }}>
        <div style={{ display: "flex", alignItems: "center", gap: spacing.md, minWidth: 0 }}>
          <span style={{
            width: 10, height: 10, borderRadius: 3, flexShrink: 0,
            background: ACCENT[id] || colors.primary,
          }} />
          <span style={{ fontSize: 16, fontWeight: 700, color: colors.text.primary, flexShrink: 0 }}>
            {stratName(id, false)}
          </span>
          <span style={{
            fontSize: 11, color: colors.text.muted,
            overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",
          }}>
            {stratSub(id, false)}
          </span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: spacing.sm, flexShrink: 0 }}>
          <ModeChip mode={mode} />
          <SaveButton onClick={save} saving={saving} status={status} disabled={!dirty || !loaded} />
        </div>
      </div>

      {/* Body */}
      <div style={{ flex: 1, overflowY: "auto", padding: `0 ${spacing.xl}px ${spacing.xl}px` }}>
        {/* ── AUDIT_FIXES_20261224 BEGIN ── (DEF-256) never loaded: no form, nothing to save */}
        {failed && !loaded ? (
          <div style={{ marginTop: spacing.lg }}><SettingsLoadFailed onRetry={retry} unreadable={failed.unreadable} /></div>
        ) : (<>
        {/* ── AUDIT_FIXES_20261224 END ── */}
        <SectionTitle>Execution</SectionTitle>
        <Field label="Mode" helper="LIVE = real orders · PAPER = simulated · PAPER+LIVE = real orders plus a paper twin · OFF = no new entries · changes apply from the next trade">
          <ModeToggle value={mode} modes={MODES_FOR(id)}
            onChange={(m) => { setMode(m); markDirty(true); }} />
        </Field>

        <SectionTitle>Order Quantity</SectionTitle>
        {fields.map((f) => (
          <Field key={f.label} label={f.label}
            helper={maxLots > 0 ? `${f.helper} · maximum ${maxLots} lots` : f.helper}>
            <NumberInput
              value={values[f.label]} max={maxLots}
              onChange={(v) => { setValues((s) => ({ ...s, [f.label]: v })); markDirty(true); }}
            />
          </Field>
        ))}
        {/* ── PAPER_LOTS_20261030 ── paper-twin size, PAPER+LIVE only */}
        {isPaperLive(mode) && (<>
          <SectionTitle>Paper twin size</SectionTitle>
          <PaperLotsSection
            rows={fields.map((f) => ({ label: f.label, paths: f.paths, live: values[f.label] }))}
            paper={paperLots} maxLots={maxLots} bare
            onSet={(next) => { setPaperLots(next); markDirty(true); }} />
        </>)}
        <AccountSelector strategyId={id} /> {/* ACC2 */}

        <div style={{ fontSize: 11, color: colors.text.muted, marginTop: spacing.lg, lineHeight: 1.5 }}>
          All other behavior for this strategy is managed for you.
        </div>
        </>)}   {/* ── AUDIT_FIXES_20261224 ── (DEF-256) */}
      </div>
      {confirmDialog}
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
  const [dirtyMap, setDirtyMap] = useState({});

  const onDirtyChange = useCallback((id, d) => {
    setDirtyMap((m) => (m[id] === d ? m : { ...m, [id]: d }));
  }, []);

  // Rail status dots: light one fetch per entitled strategy.
  const ids = ORDERED_IDS.filter((id) => allowsStrategy(id));
  useEffect(() => {
    if (!loaded) return;
    let alive = true;
    (async () => {
      const next = {};
      for (const id of ids) {
        try {
          const cfg = await loadStrategySettings(id);   // ── AUDIT_FIXES_20261224 ── (DEF-256)
          next[id] = cfg.trade_execution_mode ?? "PAPER";
        } catch { next[id] = null; }
      }
      if (alive) setModes(next);
    })();
    return () => { alive = false; };
    // deps: ids derives from loaded + entitlements; join() keeps it stable
  }, [loaded, ids.join(","), modesTick]);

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
        <div style={{ color: colors.text.muted, fontSize: 13, padding: spacing.xl, textAlign: "center" }}>
          No strategies are enabled on this license.
        </div>
        <AppearanceSection />
      </div>
    );
  }

  return (
    <div style={{
      display: "flex", flexDirection: isMobile ? "column" : "row",
      gap: spacing.lg, padding: spacing.lg,
      maxWidth: 1100, margin: "0 auto", alignItems: "stretch",
    }}>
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
        <div style={{ ...microLabel, padding: `${spacing.xs}px ${spacing.md}px ${spacing.sm}px` }}>
          {isMobile ? "" : "Strategies"}
        </div>
        {ids.map((id) => (
          <div key={id} style={{ minWidth: isMobile ? 170 : undefined }}>
            <RailItem
              id={id}
              mode={modes[id]}
              active={active === id}
              dirty={!!dirtyMap[id]}
              onClick={() => setPrimaryId(id)}
            />
          </div>
        ))}
        {/* ── THEME_NONADMIN_20260908 ── pinned below strategies, mirrors the admin APP rail item */}
        <div style={{ minWidth: isMobile ? 170 : undefined, marginTop: isMobile ? 0 : spacing.sm }}>
          <AppearanceRailItem active={active === "APPEARANCE"} onClick={() => setPrimaryId("APPEARANCE")} />
        </div>
      </div>

      {/* Detail */}
      <div style={{ flex: 1, minWidth: 0 }}>
        {active === "APPEARANCE"
          ? <AppearanceSection />   /* ── THEME_NONADMIN_20260908 ── */
          : <StrategyDetail key={active} id={active} onDirtyChange={onDirtyChange} maxLots={maxLots}
              canLive={license?.entitlements?.live_trading !== false}
              onRecovered={() => setModesTick((n) => n + 1)} />}
      </div>
    </div>
  );
}