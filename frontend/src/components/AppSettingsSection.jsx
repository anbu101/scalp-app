/**
 * AppSettingsSection — src/components/AppSettingsSection.jsx
 *
 * "App Settings" panel. In-app notification preferences:
 *   - Trade pop-up notifications (notify_toast)  — single global toggle
 *   - Trade sound alerts (notify_audio)          — MASTER on/off
 *   - Per-strategy / per-mode sound matrix (audio_rules[strategy][PAPER|LIVE])
 *
 * A sound plays only if the master is ON and that strategy/mode cell is ON.
 * Toast is a single global toggle (independent of the audio matrix).
 *
 * Reads/writes via useAppSettings() (NotificationProvider) → /api/app/settings.
 */

import { useState } from "react";
import { useAppSettings } from "../context/NotificationProvider";
import AppVersionLine from "./AppVersionLine";   // ── UI_FIT_20261225 ── (TD-357)
import LossLimitSettings from "./LossLimitSettings";   // ── ACCOUNT_GUARD_20261224 ── (TD-338)
import { stratColor, stratName } from "../strategies/displayNames";   // ── UI_ONE_LOOK_20261225 ──
import { colors, spacing, alpha } from "../tokens";   // ── SETTINGS_OTHERS_20261117 ── alpha
import SettingsLoadFailed from "./SettingsLoadFailed";   // ── AUDIT_FIXES_20261224 ── (DEF-256)
import { THEMES, normalizeTheme } from "../theme";   // ── THEME_PHASE1_20260831 ──
import { DASHBOARD_LAYOUTS, normalizeLayout } from "./fleet/dashboardLayout";   // ── DASH_MODERN_20260925 ──
import { useEntitlements } from "../hooks/useEntitlements";   // ── PAGE_VISIBILITY_20261117 ──
import { entitledPages, pageEnabled } from "../hooks/usePageVisibility";   // ── PAGE_VISIBILITY_20261117 ──
import { useStrategyVisibility, splitOthers } from "../hooks/useStrategyVisibility";   // ── SETTINGS_OTHERS_20261117 ──
import { DotCluster, Chevron, Collapse, useOthersOpen } from "./OthersGroup";   // ── SETTINGS_OTHERS_20261117 ──
import { Segmented } from "./kit/ui";                        // ── UI_ONE_LOOK_20261225 ──
import { choosePanel, panelChoice } from "./panel/choice";   // ── UI_ONE_LOOK_20261225 ──

const STRATEGIES = [   // ── UI_ONE_LOOK_20261225 ── names and colours come from displayNames.js
  "BB_V1", "BB_V2", "HA_V1", "IC_V1", "IC_V2", "IC_V4", "SCALP_V1", "SCALP_V3", "SCALP_V5",
  "TMA_V1", "TMA_V2", "VET_V1", "ORB_V1", "EMC_V1", "BRK_V1", "TSG_V1", "TSG_V2", "BB_V3" /* ── BB3_PAPER_20261226 ── */, "SNX_V1" /* ── SNX_V1_20261228 ── */,
].map((id) => ({ id, name: stratName(id, true), accent: stratColor(id) }));

function Toggle({ checked, onChange, disabled, size = "md", mixed = false, testid }) {   // ── SETTINGS_OTHERS_20261117 ── mixed: knob centred
  const w = size === "sm" ? 36 : 44;
  const h = size === "sm" ? 20 : 24;
  const knob = h - 4;
  return (
    <button
      onClick={() => !disabled && onChange(!checked)}
      role="switch" aria-checked={mixed ? "mixed" : checked} data-testid={testid}
      style={{
        width: w, height: h, borderRadius: h / 2, border: "none",
        cursor: disabled ? "default" : "pointer",
        background: mixed && !disabled ? alpha(colors.success ?? "#10b981", 45)
          : checked && !disabled ? (colors.success ?? "#10b981") : (colors.border?.light ?? "#374151"),
        position: "relative", transition: "background 0.2s ease", flexShrink: 0,
        opacity: disabled ? 0.4 : 1, padding: 0,
      }}
    >
      <span style={{
        position: "absolute", top: 2, left: mixed ? (w - knob) / 2 : checked ? w - knob - 2 : 2,
        width: knob, height: knob, borderRadius: "50%",
        background: "#fff", transition: "left 0.2s ease", boxShadow: "0 1px 3px var(--c-shadow)",
      }} />
    </button>
  );
}

function GlobalRow({ icon, title, desc, checked, onChange, loading }) {
  return (
    <div style={{
      display: "flex", alignItems: "center", gap: spacing.md,
      padding: `${spacing.md}px 0`,
      borderBottom: `1px solid ${colors.border?.dark ?? "#1f2937"}`,
    }}>
      <span style={{ fontSize: 20, flexShrink: 0 }}>{icon}</span>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontSize: 14, fontWeight: 600, color: colors.text?.primary ?? "#f9fafb" }}>{title}</div>
        <div style={{ fontSize: 13, lineHeight: 1.45, color: colors.text.secondary, marginTop: 1 }}>{desc}</div>
      </div>
      <Toggle checked={checked} onChange={onChange} disabled={loading} />
    </div>
  );
}

// ── THEME_PHASE1_20260831 ── theme picker. Persists through saveSettings (backend is
// the source of truth); the visual switch itself happens in applyTheme
// inside NotificationProvider.saveSettings, so this row is stateless.
function ThemeRow({ value, onChange, loading }) {
  return (
    <div style={{
      display: "flex", alignItems: "center", gap: spacing.md,
      padding: `${spacing.md}px 0`,
      flexWrap: "wrap",
    }}>
      <span style={{ fontSize: 20, flexShrink: 0 }}>🎨</span>
      <div style={{ flex: 1, minWidth: 180 }}>
        <div style={{ fontSize: 14, fontWeight: 600, color: colors.text.primary }}>Appearance</div>
        <div style={{ fontSize: 13, lineHeight: 1.45, color: colors.text.secondary, marginTop: 1 }}>
          Colour theme for the whole app. Applies instantly; saved for next launch.
        </div>
      </div>
      <div role="radiogroup" aria-label="Theme" style={{ display: "flex", gap: 6, flexShrink: 0 }}>
        {THEMES.map((t) => {
          const on = t.id === value;
          return (
            <button
              key={t.id}
              role="radio" aria-checked={on}
              title={t.desc}
              disabled={loading}
              onClick={() => !on && onChange(t.id)}
              style={{
                padding: "6px 12px", borderRadius: 6,
                border: `1px solid ${on ? colors.primary : colors.border.light}`,
                background: on ? colors.primaryBg : colors.bg.tertiary,
                color: on ? colors.primary : colors.text.secondary,
                fontSize: 12, fontWeight: 600,
                cursor: loading ? "default" : on ? "default" : "pointer",
                opacity: loading ? 0.5 : 1,
                transition: "background 0.15s, border-color 0.15s, color 0.15s",
              }}
            >
              {t.name}
            </button>
          );
        })}
      </div>
    </div>
  );
}

// ── DASH_MODERN_20260925 ── Dashboard layout picker (Modern | Legacy). Same
// persistence path as the theme row: saveSettings → backend (source of truth)
// → Dashboard.jsx reads settings.dashboard_layout on its next render.
function DashboardRow({ value, onChange, loading }) {
  return (
    <div style={{
      display: "flex", alignItems: "center", gap: spacing.md,
      padding: `${spacing.md}px 0`, flexWrap: "wrap",
      borderTop: `1px solid ${colors.border?.dark ?? "#1f2937"}`,
    }}>
      <span style={{ fontSize: 20, flexShrink: 0 }}>📊</span>
      <div style={{ flex: 1, minWidth: 180 }}>
        <div style={{ fontSize: 14, fontWeight: 600, color: colors.text.primary }}>Dashboard layout</div>
        <div style={{ fontSize: 13, lineHeight: 1.45, color: colors.text.secondary, marginTop: 1 }}>
          {(DASHBOARD_LAYOUTS.find((l) => l.id === value) || DASHBOARD_LAYOUTS[0]).desc}
        </div>
      </div>
      <div role="radiogroup" aria-label="Dashboard layout" style={{ display: "flex", gap: 6, flexShrink: 0 }}>
        {DASHBOARD_LAYOUTS.map((l) => {
          const on = l.id === value;
          return (
            <button
              key={l.id}
              role="radio" aria-checked={on}
              title={l.desc}
              disabled={loading}
              onClick={() => !on && onChange(l.id)}
              style={{
                padding: "6px 12px", borderRadius: 6,
                border: `1px solid ${on ? colors.primary : colors.border.light}`,
                background: on ? colors.primaryBg : colors.bg.tertiary,
                color: on ? colors.primary : colors.text.secondary,
                fontSize: 12, fontWeight: 600,
                cursor: loading ? "default" : on ? "default" : "pointer",
                opacity: loading ? 0.5 : 1,
                transition: "background 0.15s, border-color 0.15s, color 0.15s",
              }}
            >
              {l.name}
            </button>
          );
        })}
      </div>
    </div>
  );
}

// ── PAGE_VISIBILITY_20261117 ── optional pages (Backtest, Crypto Lab):
// off by default for everyone; one switch per page this user is entitled to.
// Same persistence path as the theme row (saveSettings → backend).
function PagesRows({ settings, saveSettings, loading }) {
  const { loaded, isAdminUi } = useEntitlements();
  const list = loaded ? entitledPages(isAdminUi) : [];
  if (!list.length) return null;
  const setPage = (key, v) => saveSettings({ ...settings,
    pages: { ...((settings.pages && typeof settings.pages === "object") ? settings.pages : {}), [key]: v } });
  return (
    <div data-testid="pages-rows" style={{ borderTop: `1px solid ${colors.border?.dark ?? "#1f2937"}` }}>
      {/* ── UI_ONE_LOOK_20261225 ── (TD-360, finding 22) on this page: sentence case, help in 13 px, nothing below 12 px */}
      <div style={{ fontSize: 15, fontWeight: 700, color: colors.text.primary, padding: `${spacing.md}px 0 0` }}>
        Pages
      </div>
      {list.map((pg) => (
        <GlobalRow
          key={pg.key}
          icon={pg.icon}
          title={`Show ${pg.label}`}
          desc={`${pg.desc} Adds it to the navigation bar; hidden by default.`}
          checked={pageEnabled(settings, pg.key)}
          onChange={(v) => setPage(pg.key, v)}
          loading={loading}
        />
      ))}
    </div>
  );
}

// ── THEME_NONADMIN_20260908 ── theme picker alone, for the non-admin Settings surface.
// Deliberately excludes the notification/sound matrix (it lists strategies —
// UI_MASK). Same persistence path as the admin row: saveSettings -> backend ->
// applyTheme inside NotificationProvider.saveSettings.
/* ── UI_ONE_LOOK_20261225 ── (TD-360, finding 29) the one strategy panel or the old ones, on this device only; it counts when the Dashboard is opened again */
function PanelRow() {
  const [value, setValue] = useState(panelChoice);
  const pick = (v) => { choosePanel(v); setValue(v); };
  return (
    <div data-testid="panel-choice" style={{ display: "flex", alignItems: "center", gap: spacing.md, padding: `${spacing.md}px 0`, flexWrap: "wrap", borderTop: `1px solid ${colors.border.dark}` }}>
      <span aria-hidden="true" style={{ width: 20, flexShrink: 0 }} />
      <div style={{ flex: 1, minWidth: 180 }}>
        <div style={{ fontSize: 14, fontWeight: 600, color: colors.text.primary }}>Strategy panel</div>
        <div style={{ fontSize: 12, color: colors.text.muted, marginTop: 2 }}>One panel for every strategy, on this device. The old one stays for one more version.</div>
      </div>
      <Segmented label="Strategy panel" options={[["new", "New"], ["old", "Old"]]} value={value} onChange={pick} />
    </div>
  );
}

export function AppearanceSection() {
  // ── AUDIT_FIXES_20261224 ── (DEF-256) not loaded yet, or the load failed: every switch stays off
  const { settings, loading: busy, saveSettings, refresh, loadFailed } = useAppSettings();
  const loading = busy || loadFailed;
  return (
    <div style={{
      background: colors.bg.secondary,
      border: `1px solid ${colors.border.medium}`,
      borderRadius: 12, overflow: "hidden",
      display: "flex", flexDirection: "column", minHeight: 320,
    }}>
      <div style={{
        padding: `${spacing.md}px ${spacing.xl}px`,
        background: colors.bg.tertiary,
        borderBottom: `1px solid ${colors.border.medium}`,
        display: "flex", alignItems: "center", gap: spacing.md,
      }}>
        <span style={{ width: 10, height: 10, borderRadius: 3, background: colors.primary, flexShrink: 0 }} />
        <span style={{ fontSize: 16, fontWeight: 700, color: colors.text.primary }}>App Settings</span>
        <span style={{ fontSize: 12, color: colors.text.muted }}>Appearance</span>
      </div>
      {loadFailed ? <div style={{ padding: `${spacing.lg}px ${spacing.xl}px 0` }}><SettingsLoadFailed onRetry={refresh} /></div> : null}   {/* ── AUDIT_FIXES_20261224 ── */}
      <div style={{ padding: `0 ${spacing.xl}px` }}>
        <ThemeRow
          value={normalizeTheme(settings.theme)}
          onChange={(id) => saveSettings({ ...settings, theme: id })}
          loading={loading}
        />
        <DashboardRow   /* ── DASH_MODERN_20260925 ── */
          value={normalizeLayout(settings.dashboard_layout)}
          onChange={(id) => saveSettings({ ...settings, dashboard_layout: id })}
          loading={loading}
        />
        <PanelRow />   {/* ── UI_ONE_LOOK_20261225 ── */}
        <PagesRows settings={settings} saveSettings={saveSettings} loading={loading} />   {/* ── PAGE_VISIBILITY_20261117 ── */}
        <LossLimitSettings />   {/* ── ACCOUNT_GUARD_20261224 ── */}
        <AppVersionLine style={{ padding: `${spacing.lg}px 0` }} />   {/* ── UI_FIT_20261225 ── */}
      </div>
    </div>
  );
}

export default function AppSettingsSection() {
  // ── AUDIT_FIXES_20261224 ── (DEF-256) not loaded yet, or the load failed: every switch stays off
  const { settings, loading: busy, saveSettings, refresh, loadFailed } = useAppSettings();
  const loading = busy || loadFailed;

  const audioMaster = settings.notify_audio;
  const rules = settings.audio_rules || {};

  const setToast  = (v) => saveSettings({ ...settings, notify_toast: v });
  const setMaster = (v) => saveSettings({ ...settings, notify_audio: v });

  const setCell = (sid, mode, v) => {
    const cur = rules[sid] || { PAPER: true, LIVE: true };
    const nextRules = { ...rules, [sid]: { ...cur, [mode]: v } };
    saveSettings({ ...settings, audio_rules: nextRules });
  };

  // helper: current value of a cell (fail-open default true)
  const cell = (sid, mode) => {
    const r = rules[sid];
    return r ? r[mode] !== false : true;
  };

  const gridDisabled = loading || !audioMaster;

  // ── SETTINGS_OTHERS_20261117 ── switched-off strategies (OFF + flat + no trade today) fold into
  // one "Others" row from two up; its Paper / Live switches set the whole group (centred knob = mixed).
  const offVis = useStrategyVisibility();
  const [shownStrats, otherStrats] = splitOthers(STRATEGIES, offVis.isHidden, (x) => x.id);
  const [othersOpen, toggleOthers] = useOthersOpen("scalp.appSettings.soundOthersOpen");
  const groupState = (mode) => {
    const on = otherStrats.filter((x) => cell(x.id, mode)).length;
    return { all: on === otherStrats.length, none: on === 0, on };
  };
  const setGroup = (mode, v) => {
    const next = { ...rules };
    otherStrats.forEach((x) => { next[x.id] = { ...(next[x.id] || { PAPER: true, LIVE: true }), [mode]: v }; });
    saveSettings({ ...settings, audio_rules: next });
  };
  const renderRow = (s, nested = false) => (
          <div key={s.id} data-sound-row={s.id} style={{
            display: "grid", gridTemplateColumns: "1fr 70px 70px",
            alignItems: "center", gap: spacing.sm,
            padding: `${spacing.sm}px 0`,
            borderBottom: `1px solid ${colors.border?.dark ?? "#1f2937"}`,
          }}>
            <div style={{ display: "flex", alignItems: "center", gap: spacing.sm, minWidth: 0, opacity: nested ? 0.8 : 1 }}>
              <span style={{ width: 3, height: 20, borderRadius: 2, background: s.accent, flexShrink: 0 }} />
              <div style={{ minWidth: 0 }}>
                <div style={{ fontSize: 13, fontWeight: 600, color: colors.text?.primary ?? "#f9fafb", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {s.name}
                </div>
                <div style={{ fontSize: 12, color: colors.text.muted }}>{s.id}</div>
              </div>
            </div>
            <div style={{ display: "flex", justifyContent: "center" }}>
              <Toggle size="sm" checked={cell(s.id, "PAPER")} disabled={gridDisabled} onChange={(v) => setCell(s.id, "PAPER", v)} />
            </div>
            <div style={{ display: "flex", justifyContent: "center" }}>
              <Toggle size="sm" checked={cell(s.id, "LIVE")} disabled={gridDisabled} onChange={(v) => setCell(s.id, "LIVE", v)} />
            </div>
          </div>
  );

  return (
    <div style={{ maxWidth: 720 }}>
      <div style={{ marginBottom: spacing.lg }}>
        <h2 style={{ margin: 0, fontSize: 18, fontWeight: 700, color: colors.text?.primary ?? "#f9fafb" }}>
          App Settings
        </h2>
        <p style={{ margin: "4px 0 0", fontSize: 13, color: colors.text?.muted ?? "#6b7280" }}>
          In-app notifications for trade events, across all strategies in both paper and live modes.
        </p>
      </div>

      {loadFailed ? <div style={{ marginBottom: spacing.lg }}><SettingsLoadFailed onRetry={refresh} /></div> : null}   {/* ── AUDIT_FIXES_20261224 ── (DEF-256) */}
      {/* Global toggles */}
      <div style={{
        background: colors.bg?.secondary ?? "#111827",
        border: `1px solid ${colors.border?.light ?? "#374151"}`,
        borderRadius: 8, padding: `0 ${spacing.lg}px`, marginBottom: spacing.lg,
      }}>
        <GlobalRow
          icon="🔔"
          title="Trade pop-up notifications"
          desc="Show a toast pop-up for each trade entry and exit (all strategies & modes)."
          checked={settings.notify_toast}
          onChange={setToast}
          loading={loading}
        />
        <GlobalRow
          icon="🔊"
          title="Trade sound alerts"
          desc="Master switch for sounds. Turn off to silence everything; fine-tune per strategy below."
          checked={audioMaster}
          onChange={setMaster}
          loading={loading}
        />
        <GlobalRow
          icon="💰"
          title="Show account balance in header"
          desc="Display your Zerodha available balance in the top navigation bar."
          checked={settings.show_account_balance}
          onChange={(v) => saveSettings({ ...settings, show_account_balance: v })}
          loading={loading}
        />
        {/* ── THEME_PHASE1_20260831 ── appearance */}
        <ThemeRow
          value={normalizeTheme(settings.theme)}
          onChange={(id) => saveSettings({ ...settings, theme: id })}
          loading={loading}
        />
        <DashboardRow   /* ── DASH_MODERN_20260925 ── */
          value={normalizeLayout(settings.dashboard_layout)}
          onChange={(id) => saveSettings({ ...settings, dashboard_layout: id })}
          loading={loading}
        />
        <PanelRow />   {/* ── UI_ONE_LOOK_20261225 ── */}
        <PagesRows settings={settings} saveSettings={saveSettings} loading={loading} />   {/* ── PAGE_VISIBILITY_20261117 ── */}
        <LossLimitSettings />   {/* ── ACCOUNT_GUARD_20261224 ── */}
      </div>

      {/* Per-strategy / per-mode sound matrix */}
      <div style={{
        background: colors.bg?.secondary ?? "#111827",
        border: `1px solid ${colors.border?.light ?? "#374151"}`,
        borderRadius: 8, padding: spacing.lg,
        opacity: gridDisabled ? 0.55 : 1,
        transition: "opacity 0.2s ease",
      }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: spacing.md }}>
          <div style={{ fontSize: 15, fontWeight: 700, color: colors.text.primary }}>
            Sound by strategy and mode
          </div>
          {!audioMaster && (
            <span style={{ fontSize: 13, color: colors.warning }}>
              Master sound is off
            </span>
          )}
        </div>

        {/* Column headers */}
        <div style={{
          display: "grid", gridTemplateColumns: "1fr 70px 70px",
          alignItems: "center", gap: spacing.sm,
          paddingBottom: spacing.sm, marginBottom: spacing.xs,
          borderBottom: `1px solid ${colors.border?.dark ?? "#1f2937"}`,
        }}>
          <span style={{ fontSize: 12, color: colors.text.muted, fontWeight: 600 }}>Strategy</span>
          <span style={{ fontSize: 12, color: colors.text.muted, textAlign: "center", fontWeight: 600 }}>Paper</span>
          <span style={{ fontSize: 12, color: colors.text.muted, textAlign: "center", fontWeight: 600 }}>Live</span>
        </div>

        {/* Rows — ── SETTINGS_OTHERS_20261117 ── shown strategies, then the Others group */}
        {shownStrats.map((x) => renderRow(x))}
        {otherStrats.length > 0 && (() => {
          const gp = groupState("PAPER"), gl = groupState("LIVE");
          return (<>
            <div data-testid="sound-others" style={{
              display: "grid", gridTemplateColumns: "1fr 70px 70px", alignItems: "center", gap: spacing.sm,
              padding: `${spacing.sm}px 0`, borderBottom: `1px solid ${colors.border?.dark ?? "#1f2937"}`,
            }}>
              <button type="button" data-testid="sound-others-toggle" aria-expanded={othersOpen} onClick={toggleOthers}
                title={otherStrats.map((x) => x.name).join(", ")}
                style={{ display: "flex", alignItems: "center", gap: spacing.sm, minWidth: 0, padding: 0, border: "none",
                  background: "transparent", cursor: "pointer", textAlign: "left", font: "inherit" }}>
                <Chevron open={othersOpen} />
                <DotCluster accents={otherStrats.map((x) => x.accent)} />
                <div style={{ minWidth: 0 }}>
                  <div style={{ fontSize: 13, fontWeight: 600, color: colors.text?.secondary ?? "#d1d5db" }}>Others</div>
                  <div style={{ fontSize: 12, color: colors.text.muted }}>
                    {otherStrats.length} switched off · switches set all of them
                  </div>
                </div>
              </button>
              <div style={{ display: "flex", justifyContent: "center" }} title={`${gp.on} of ${otherStrats.length} on`}>
                <Toggle size="sm" testid="sound-others-paper" checked={gp.all} mixed={!gp.all && !gp.none}
                  disabled={gridDisabled} onChange={() => setGroup("PAPER", !gp.all)} />
              </div>
              <div style={{ display: "flex", justifyContent: "center" }} title={`${gl.on} of ${otherStrats.length} on`}>
                <Toggle size="sm" testid="sound-others-live" checked={gl.all} mixed={!gl.all && !gl.none}
                  disabled={gridDisabled} onChange={() => setGroup("LIVE", !gl.all)} />
              </div>
            </div>
            <Collapse open={othersOpen} testid="sound-others-list">
              <div style={{ marginLeft: 6, paddingLeft: 10, borderLeft: `1px solid ${colors.border?.light ?? "#374151"}` }}>
                {otherStrats.map((x) => renderRow(x, true))}
              </div>
            </Collapse>
          </>);
        })()}
      </div>

      <p style={{ marginTop: spacing.md, fontSize: 13, lineHeight: 1.45, color: colors.text.secondary }}>
        A sound plays only when the master switch and the matching strategy/mode cell are both on.
        These are independent of Telegram notifications (configured under Connections). Sounds require a
        one-time click anywhere in the app so the browser allows audio.
      </p>
      <AppVersionLine style={{ marginTop: spacing.lg }} />   {/* ── UI_FIT_20261225 ── */}
    </div>
  );
}
// ── THEME_PHASE2B_20260831 ── boxShadow rgba(0,0,0,x) → var(--c-shadow) (1)
