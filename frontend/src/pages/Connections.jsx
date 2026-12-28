import { useEffect, useRef, useState } from "react";
import {
  getZerodhaStatus,
  saveZerodhaCredentials,
  guardError,
  getTelegramConfig,
  saveTelegramConfig,
  testTelegramConnection,
  getTelegramBotInfo,      // ── TG_CHAT_NAMES_20261111 ──
  getTelegramChatInfo,
  getTelegramKnownChats,
} from "../api";
import RelayPanel from "../components/RelayPanel";
import { colors, alpha } from "../tokens";   // ── THEME_PHASE2A_20260831 ── replaces the local palette
import { useEntitlements } from "../hooks/useEntitlements";
import { stratColor, stratName } from "../strategies/displayNames";   // ── UI_MASK ──
import { getApiBase } from "../api/base";
import AngelAccountCard from "../components/AngelAccountCard"; // ACC2
import BackupCard from "../components/BackupCard";   // ── BACKUPS_20261224 ── (TD-344)
import RestartAppButton from "../components/RestartAppButton";   // ── APP_RESTART_20261028 ──
import RemoteSupportSwitch from "../components/RemoteSupportSwitch";   // ── SUPPORT_DOOR_20261214 ──
import WifiControlSwitch from "../components/WifiControlSwitch";       // ── LOCAL_API_GUARD_20261224 ──
import SettingsLoadFailed from "../components/SettingsLoadFailed";   // ── AUDIT_FIXES_20261224 ── (DEF-256)
// ── UI_SAY_IT_20261225 ── (TD-356) the answers of this page were browser pop-ups, which the Mac app never shows: "saved" and "failed" were both silence
import { useToast } from "../components/ToastNotifications";
import { useTradingSwitch } from "../hooks/useTradingSwitch";
import { openZerodhaLogin, prepareZerodhaLogin } from "../components/kit/brokerLogin";
import { fmtWhen } from "../components/kit/format";
// ── UI_ONE_LOOK_20261225 ── (TD-360, findings 20 and 23) one row per connection: name, state, one button; stopping goes through the Dashboard's one dialog
import { Button } from "../components/kit/ui";
import ConnRow, { ConnButtons, ConnField, ConnGroup, ConnHint } from "../components/ConnRow";
import StopTrading from "../components/StopTrading";
import { useIsMobile } from "../hooks/useIsMobile";

/* ─────────────────────────────────────────────
   Tokens (matching Settings page)
───────────────────────────────────────────── */

const spacing = { xs: 4, sm: 8, md: 12, lg: 16, xl: 20, xxl: 28 };

// ── THEME_PHASE2A_20260831 ── local `colors` palette removed; see tokens.js

const label = {
  fontSize: 10, fontWeight: 500, letterSpacing: "0.5px",
  textTransform: "uppercase", color: colors.text.muted,
};

/* Strategy options for the MULTI-SELECT filter (exact strategy-id values).
   Fixed app order: SCALP_V1..V5, BB_V1, BB_V2, HA_V1. */
const STRATEGY_OPTIONS = [   // ── UI_ONE_LOOK_20261225 ── the names come from displayNames.js
  "SCALP_V1", "SCALP_V3", "SCALP_V5", "IC_V1", "IC_V2", "IC_V4", "BB_V1", "BB_V2", "HA_V1",
  "TMA_V1", "TMA_V2", "VET_V1", "ORB_V1", "EMC_V1", "BRK_V1", "TSG_V1", "TSG_V2", "BB_V3" /* ── BB3_PAPER_20261226 ── */, "SNX_V1" /* ── SNX_V1_20261228 ── */,
].map((value) => ({ value, title: stratName(value, true) }));

/* The FOUR collapsed notification types. */
const NOTIFICATION_TYPES = [
  { key: "tradeActivity",   title: "Trade Activity",
    desc: "Entries, target hits, stop-losses, and manual exits" },
  { key: "positionUpdates", title: "Position Updates",
    desc: "Open-position P&L snapshot every 30 min" },
  { key: "dailySummary",    title: "Daily Summary",
    desc: "End-of-day P&L card at 15:45 — sent whatever the Mode filter" },   /* CAS_DEC2026_20261204 */   /* ── CAS_2026 ── ── TG_SUMMARY_ALL_MODES_20261028 ── */
  { key: "criticalAlerts",  title: "Critical Alerts",
    desc: "Order rejections, GTT failures, relay/system issues" },
  /* ── TG_PERSONAL_ALERTS_20261027 ── */
  { key: "personalAlerts",  title: "Personal Alerts",
    desc: "Kite login reminders and laptop-offline alerts — turn on for your own chat only" },
];

const DEFAULT_NOTIFICATIONS = {
  tradeActivity:   true,
  positionUpdates: false,
  dailySummary:    true,
  criticalAlerts:  true,
  personalAlerts:  false,   /* ── TG_PERSONAL_ALERTS_20261027 ── */
};

const DEFAULT_SCHEDULE = { enabled: false, start: "09:15", end: "15:50" };   // CAS_DEC2026_20261204: after the 15:45 summary

function emptyChannel(idx) {
  return {
    id:              `channel_${idx}`,
    name:            idx === 1 ? "Primary" : "Secondary",
    chat_id:         "",
    enabled:         false,
    strategy_filter: [],
    mode_filter:     "all",
    notifications:   { ...DEFAULT_NOTIFICATIONS },
    schedule:        { ...DEFAULT_SCHEDULE },
  };
}

/* ─────────────────────────────────────────────
   Components
───────────────────────────────────────────── */

function Input({ type = "text", value, onChange, placeholder, disabled, style }) {
  return (
    <input
      type={type} value={value} onChange={onChange} placeholder={placeholder} disabled={disabled}
      style={{
        padding: "8px 11px", borderRadius: 6,
        border:  `1px solid ${disabled ? colors.border.dark : colors.border.medium}`,
        background: disabled ? colors.bg.tertiary : colors.bg.input,
        color:      disabled ? colors.text.muted  : colors.text.primary,
        fontSize: 13, outline: "none", width: "100%",
        transition: "border-color 0.15s",
        ...style,
      }}
      onFocus={(e) => !disabled && (e.target.style.borderColor = colors.primary)}
      onBlur={(e)  => (e.target.style.borderColor = disabled ? colors.border.dark : colors.border.medium)}
    />
  );
}

function Checkbox({ checked, onChange, label: labelText, description }) {
  return (
    <label style={{ display: "flex", alignItems: "flex-start", gap: spacing.sm, cursor: "pointer", userSelect: "none" }}>
      <input
        type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)}
        style={{ marginTop: 2, width: 16, height: 16, cursor: "pointer", accentColor: colors.primary }}
      />
      <div style={{ flex: 1 }}>
        <div style={{ fontSize: 13, color: colors.text.secondary, fontWeight: checked ? 600 : 400 }}>
          {labelText}
        </div>
        {description && (
          <div style={{ fontSize: 11, color: colors.text.muted, marginTop: 2 }}>
            {description}
          </div>
        )}
      </div>
    </label>
  );
}

/* Multi-select strategy chip. */
function StrategyChip({ value, title, accent, selected, onToggle }) {
  return (
    <button
      onClick={onToggle}
      aria-pressed={selected ? "true" : "false"}
      style={{
        display: "inline-flex", alignItems: "center", gap: 7,
        padding: "7px 12px", borderRadius: 8,
        borderTop: `1px solid ${selected ? `${alpha(accent, 40)}` : colors.border.medium}`,
        borderRight: `1px solid ${selected ? `${alpha(accent, 40)}` : colors.border.medium}`,
        borderBottom: `1px solid ${selected ? `${alpha(accent, 40)}` : colors.border.medium}`,
        borderLeft: `3px solid ${accent}`,
        background: selected ? `${alpha(accent, 12)}` : colors.bg.input,
        color: selected ? colors.text.primary : colors.text.muted,
        fontSize: 12, fontWeight: 600, cursor: "pointer",
        transition: "background 0.15s, border-color 0.15s, color 0.15s",
        whiteSpace: "nowrap",
      }}
    >
      <span style={{
        width: 14, height: 14, borderRadius: 4, flexShrink: 0,
        border: `1.5px solid ${selected ? accent : colors.border.light}`,
        background: selected ? accent : "transparent",
        display: "inline-flex", alignItems: "center", justifyContent: "center",
        color: "#0a0f1e", fontSize: 10, fontWeight: 900, lineHeight: 1,
      }}>
        {selected ? "✓" : ""}
      </span>
      {title}
    </button>
  );
}

/* Small on/off pill toggle for "channel enabled". */
function Toggle({ checked, onChange, accent }) {
  return (
    <button
      onClick={() => onChange(!checked)}
      aria-pressed={checked ? "true" : "false"}
      style={{
        position: "relative", width: 44, height: 24, borderRadius: 999, border: "none",
        background: checked ? (accent || colors.success) : colors.border.medium,
        cursor: "pointer", transition: "background 0.18s", flexShrink: 0,
      }}
    >
      <span style={{
        position: "absolute", top: 2, left: checked ? 22 : 2,
        width: 20, height: 20, borderRadius: "50%", background: "#fff",
        transition: "left 0.18s",
      }} />
    </button>
  );
}

/* ─────────────────────────────────────────────
   ── TG_CHAT_NAMES_20261111 ── Chat ID field that names the chat
   (read from Telegram with the saved bot token) and lists the chats this
   install has used or the bot has recently seen.
───────────────────────────────────────────── */

const CHAT_TYPE_LABEL = { channel: "Channel", supergroup: "Group", group: "Group", private: "Private chat" };
const looksLikeChatId = (v) => /^(-?\d{5,}|@[A-Za-z0-9_]{5,})$/.test(String(v || "").trim());

function ChatNameLine({ state }) {
  if (!state || state.phase === "idle") return null;
  let color = colors.text.muted;
  let text = "Looking up the chat name…";
  if (state.phase === "done") {
    const i = state.info || {};
    if (!i.ok) {
      color = colors.warning;
      text = `⚠ ${i.error || "Could not read this chat from Telegram."}`;
    } else {
      const kind = CHAT_TYPE_LABEL[i.type] || i.type || "Chat";
      const name = i.title || "Unnamed chat";
      if (i.can_post === false) {
        color = colors.warning;
        text = `⚠ ${name} · ${kind} · the bot can't post here yet — make it an admin${i.type === "channel" ? " with “Post messages”" : ""}`;
      } else {
        color = colors.success;
        text = `✓ ${name} · ${kind}${i.can_post ? " · bot can post" : ""}`;
      }
    }
  } else if (state.phase === "error") {
    color = colors.warning;
    text = "⚠ Could not reach the app backend to look this chat up.";
  }
  return (
    <div style={{ fontSize: 12, color, marginTop: spacing.xs, lineHeight: 1.4 }} aria-live="polite">
      {text}
    </div>
  );
}

function RecentChats({ onPick, onClose }) {
  const [state, setState] = useState({ phase: "loading", chats: [], note: "" });
  useEffect(() => {
    let live = true;
    getTelegramKnownChats()
      .then((r) => live && setState({ phase: "done", chats: r.chats || [], note: r.note || "" }))
      .catch(() => live && setState({ phase: "error", chats: [], note: "" }));
    return () => { live = false; };
  }, []);
  return (
    <div style={{
      marginTop: spacing.sm, border: `1px solid ${colors.border.medium}`, borderRadius: 8,
      background: colors.bg.input, padding: spacing.sm,
    }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center",
                    marginBottom: spacing.xs, padding: `0 ${spacing.xs}px` }}>
        <span style={{ fontSize: 12, fontWeight: 600, color: colors.text.secondary }}>Recent chats</span>
        <button onClick={onClose} style={{ background: "none", border: "none", color: colors.text.muted,
                                           fontSize: 12, cursor: "pointer" }}>Close</button>
      </div>
      {state.phase === "loading" && (
        <div style={{ fontSize: 12, color: colors.text.muted, padding: spacing.xs }}>Reading from Telegram…</div>
      )}
      {state.phase === "error" && (
        <div style={{ fontSize: 12, color: colors.warning, padding: spacing.xs }}>
          Could not load the list. Check the bot token and the internet connection, then open it again.
        </div>
      )}
      {state.phase === "done" && state.chats.length === 0 && (
        <div style={{ fontSize: 12, color: colors.text.muted, padding: spacing.xs, lineHeight: 1.5 }}>
          No chats yet. Add the bot to a group or channel and post a message there, or open a chat
          with the bot and press Start, then open this list again.
        </div>
      )}
      {state.phase === "done" && state.chats.map((c) => (
        <button
          key={c.chat_id}
          onClick={() => onPick(c.chat_id)}
          style={{
            display: "flex", width: "100%", justifyContent: "space-between", alignItems: "baseline",
            gap: spacing.md, textAlign: "left", padding: `${spacing.sm}px ${spacing.sm}px`,
            background: "none", border: "none", borderTop: `1px solid ${colors.border.dark}`,
            color: colors.text.primary, cursor: "pointer", borderRadius: 4,
          }}
          onMouseEnter={(e) => (e.currentTarget.style.background = alpha(colors.primary, 10))}
          onMouseLeave={(e) => (e.currentTarget.style.background = "none")}
        >
          <span style={{ fontSize: 13, fontWeight: 600 }}>
            {c.title || "Unnamed chat"}
            <span style={{ fontSize: 11, fontWeight: 400, color: colors.text.muted, marginLeft: spacing.sm }}>
              {CHAT_TYPE_LABEL[c.type] || ""}{c.source === "seen" ? " · seen by the bot" : ""}
            </span>
          </span>
          <span style={{ fontSize: 12, color: colors.text.muted, fontVariantNumeric: "tabular-nums" }}>
            {c.chat_id}
          </span>
        </button>
      ))}
      {state.note && (
        <div style={{ fontSize: 11, color: colors.text.muted, padding: spacing.xs }}>{state.note}</div>
      )}
    </div>
  );
}

function ChatIdField({ value, onChange, disabled }) {
  const [lookup, setLookup] = useState({ phase: "idle" });
  const [showRecent, setShowRecent] = useState(false);
  const seq = useRef(0);
  useEffect(() => {
    const v = String(value || "").trim();
    if (!looksLikeChatId(v)) { setLookup({ phase: "idle" }); return undefined; }
    const my = ++seq.current;
    setLookup({ phase: "loading" });
    const t = setTimeout(() => {
      getTelegramChatInfo(v)
        .then((info) => my === seq.current && setLookup({ phase: "done", info }))
        .catch(() => my === seq.current && setLookup({ phase: "error" }));
    }, 600);
    return () => clearTimeout(t);
  }, [value]);
  return (
    <>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: spacing.xs }}>
        <div style={{ fontSize: 12, fontWeight: 500, color: colors.text.secondary }}>Chat ID</div>
        {!disabled && (
          <button
            onClick={() => setShowRecent((s) => !s)}
            aria-expanded={showRecent ? "true" : "false"}
            style={{ background: "none", border: "none", color: colors.primary, fontSize: 11,
                     cursor: "pointer", textDecoration: "underline" }}
          >
            {showRecent ? "Hide recent chats" : "Pick from recent chats"}
          </button>
        )}
      </div>
      <Input
        placeholder="e.g. -1001234567890 or a personal chat ID"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
      />
      {!disabled && <ChatNameLine state={lookup} />}
      {showRecent && !disabled && (
        <RecentChats onPick={(id) => { onChange(id); setShowRecent(false); }}
                     onClose={() => setShowRecent(false)} />
      )}
    </>
  );
}

/* ─────────────────────────────────────────────
   Channel Card — the per-channel settings block
───────────────────────────────────────────── */

function ChannelCard({ channel, index, allowedStrategies, onChange }) {
  // ── UI_MASK ── codenames on the filter chips for non-admin
  const { loaded: entLoaded, isAdminUi } = useEntitlements();
  const chipAdmin = !entLoaded || isAdminUi;
  const accent = colors.primary;
  const set = (patch) => onChange({ ...channel, ...patch });
  const setNotif = (key, val) =>
    set({ notifications: { ...channel.notifications, [key]: val } });
  const setSched = (patch) =>
    set({ schedule: { ...channel.schedule, ...patch } });

  const toggleStrategy = (value) => {
    const cur = channel.strategy_filter || [];
    const next = cur.includes(value) ? cur.filter((v) => v !== value) : [...cur, value];
    set({ strategy_filter: next });
  };

  const allSelected = (channel.strategy_filter || []).length === 0;
  const setAll = () => set({ strategy_filter: [] });

  const dim = !channel.enabled;

  return (
    <div style={{
      border: `1px solid ${channel.enabled ? colors.border.light : colors.border.medium}`,
      borderLeft: `3px solid ${channel.enabled ? accent : colors.border.medium}`,
      borderRadius: 10, background: colors.bg.secondary,
      padding: spacing.lg, marginBottom: spacing.lg,
      transition: "border-color 0.2s, opacity 0.2s",
    }}>
      {/* Header: name + enable toggle */}
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: spacing.md }}>
        <div style={{ display: "flex", alignItems: "center", gap: spacing.sm }}>
          <span style={{ fontSize: 14, fontWeight: 700, color: colors.text.primary }}>
            {index === 1 ? "Channel 1" : "Channel 2"}
          </span>
          <span style={{ ...label, fontSize: 9 }}>
            {channel.enabled ? "Active" : "Off"}
          </span>
        </div>
        <Toggle checked={channel.enabled} onChange={(v) => set({ enabled: v })} accent={accent} />
      </div>

      {/* Chat ID */}
      <div style={{ marginBottom: spacing.lg, opacity: dim ? 0.55 : 1 }}>
        {/* ── TG_CHAT_NAMES_20261111 ── names the chat; recent-chats picker */}
        <ChatIdField
          value={channel.chat_id}
          onChange={(v) => set({ chat_id: v })}
          disabled={!channel.enabled}
        />
      </div>

      {/* Strategy multi-select */}
      <div style={{ marginBottom: spacing.lg, opacity: dim ? 0.55 : 1 }}>
        <div style={{ ...label, fontSize: 9, marginBottom: spacing.sm }}>Strategies</div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: spacing.sm }}>
          <button
            onClick={setAll}
            disabled={!channel.enabled}
            aria-pressed={allSelected ? "true" : "false"}
            style={{
              padding: "7px 12px", borderRadius: 8,
              border: `1px solid ${allSelected ? colors.primary : colors.border.medium}`,
              background: allSelected ? alpha(colors.primary, 12) : colors.bg.input,
              color: allSelected ? colors.text.primary : colors.text.muted,
              fontSize: 12, fontWeight: 600,
              cursor: channel.enabled ? "pointer" : "not-allowed",
            }}
          >
            All Strategies
          </button>
          {STRATEGY_OPTIONS.filter((o) => allowedStrategies(o.value)).map((o) => (
            <StrategyChip
              key={o.value}
              value={o.value}
              title={stratName(o.value, chipAdmin, o.title)}   /* ── UI_MASK ── */
              accent={stratColor(o.value)}
              selected={!allSelected && (channel.strategy_filter || []).includes(o.value)}
              onToggle={() => channel.enabled && toggleStrategy(o.value)}
            />
          ))}
        </div>
        <div style={{ fontSize: 11, color: colors.text.muted, marginTop: spacing.sm }}>
          {allSelected
            ? "Receiving alerts for all strategies."
            : `Receiving alerts for ${(channel.strategy_filter || []).length} selected.`}
        </div>
      </div>

      {/* Mode */}
      <div style={{ marginBottom: spacing.lg, opacity: dim ? 0.55 : 1 }}>
        <div style={{ ...label, fontSize: 9, marginBottom: spacing.sm }}>Mode</div>
        <div style={{ display: "flex", gap: spacing.sm, flexWrap: "wrap" }}>
          {[
            { v: "all",   t: "All",   d: "Live + Paper" },
            { v: "live",  t: "Live",  d: "Real money" },
            { v: "paper", t: "Paper", d: "Simulated" },
          ].map((m) => (
            <button
              key={m.v}
              onClick={() => channel.enabled && set({ mode_filter: m.v })}
              disabled={!channel.enabled}
              aria-pressed={channel.mode_filter === m.v ? "true" : "false"}
              style={{
                padding: "7px 14px", borderRadius: 8,
                border: `1px solid ${channel.mode_filter === m.v ? colors.primary : colors.border.medium}`,
                background: channel.mode_filter === m.v ? alpha(colors.primary, 12) : colors.bg.input,
                color: channel.mode_filter === m.v ? colors.text.primary : colors.text.muted,
                fontSize: 12, fontWeight: 600,
                cursor: channel.enabled ? "pointer" : "not-allowed",
              }}
              title={m.d}
            >
              {m.t}
            </button>
          ))}
        </div>
      </div>

      {/* Notification types (the four) */}
      <div style={{ marginBottom: spacing.lg, opacity: dim ? 0.55 : 1 }}>
        <div style={{ ...label, fontSize: 9, marginBottom: spacing.sm }}>Send</div>
        <div style={{
          padding: spacing.md, background: colors.bg.input, borderRadius: 8,
          display: "flex", flexDirection: "column", gap: spacing.md,
        }}>
          {NOTIFICATION_TYPES.map((t) => (
            <Checkbox
              key={t.key}
              checked={!!channel.notifications[t.key]}
              onChange={(v) => channel.enabled && setNotif(t.key, v)}
              label={t.title}
              description={t.desc}
            />
          ))}
        </div>
      </div>

      {/* Schedule */}
      <div style={{ opacity: dim ? 0.55 : 1 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: spacing.sm }}>
          <div style={{ ...label, fontSize: 9 }}>Schedule</div>
          <Checkbox
            checked={!!channel.schedule.enabled}
            onChange={(v) => channel.enabled && setSched({ enabled: v })}
            label="Limit to a time window"
          />
        </div>
        {channel.schedule.enabled && (
          <div style={{
            padding: spacing.md, background: colors.bg.input, borderRadius: 8,
          }}>
            <div style={{ display: "flex", gap: spacing.md, alignItems: "flex-end", flexWrap: "wrap" }}>
              <div>
                <div style={{ fontSize: 11, color: colors.text.muted, marginBottom: spacing.xs }}>Start</div>
                <Input
                  type="time"
                  value={channel.schedule.start}
                  onChange={(e) => setSched({ start: e.target.value })}
                  disabled={!channel.enabled}
                  style={{ width: 130 }}
                />
              </div>
              <div>
                <div style={{ fontSize: 11, color: colors.text.muted, marginBottom: spacing.xs }}>End</div>
                <Input
                  type="time"
                  value={channel.schedule.end}
                  onChange={(e) => setSched({ end: e.target.value })}
                  disabled={!channel.enabled}
                  style={{ width: 130 }}
                />
              </div>
            </div>
            <div style={{
              marginTop: spacing.sm, fontSize: 11, color: colors.warning,
              display: "flex", alignItems: "center", gap: 6,
            }}>
              <span>⏱</span>
              Alerts fire only when triggered at or after Start and before End.
              The daily summary fires at 15:45 — set End after 15:45 (e.g. 15:50) to receive it.{/* CAS_DEC2026_20261204 */}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

/* ─────────────────────────────────────────────
   Main Component
───────────────────────────────────────────── */

export default function Connections() {
  const { allowsStrategy, isAdminUi } = useEntitlements();
  const toast = useToast();   // ── UI_SAY_IT_20261225 ──
  const failed = (what, e) => { if (!e?.controlRefused) toast.error(what, guardError(e), { duration: 0 }); };   // stays until it is closed; a device that may only look gets its own pop-up (utils/controlRefused.js)
  const { on: tradingOn, setOn } = useTradingSwitch();   // ── UI_SAY_IT_20261225 ── the same reading as the header and the Dashboard

  const [loading, setLoading] = useState(true);
  const [open, setOpen] = useState(null);   // ── UI_ONE_LOOK_20261225 ── which row is open: "dhan" | "channels" (the keys rows have their own state)

  // Zerodha state
  const [status, setStatus] = useState(null);
  const [apiKey, setApiKey] = useState("");
  const [apiSecret, setApiSecret] = useState("");
  const [editingZerodha, setEditingZerodha] = useState(false);

  // Dhan (data-only, backfill) state
  const [dhanClientId, setDhanClientId] = useState("");
  const [dhanToken, setDhanToken] = useState("");
  const [dhanCredsSet, setDhanCredsSet] = useState(false);
  const [dhanSavedClientId, setDhanSavedClientId] = useState("");
  const [dhanSaving, setDhanSaving] = useState(false);

  // Telegram — shared bot token + channels
  const [botToken, setBotToken] = useState("");
  const [telegramConfigured, setTelegramConfigured] = useState(false);
  const [telegramNote, setTelegramNote] = useState("");   // ── LOCAL_API_GUARD_20261224 ── why this device does not get them (they hold the bot token)
  // ── AUDIT_FIXES_20261224 ── (DEF-256) a save sends the token AND both channels, so none before they were read
  const [telegramLoad, setTelegramLoad] = useState("loading");   // loading | ok | failed | refused
  const [editingToken, setEditingToken] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testChatId, setTestChatId] = useState("");
  const [channels, setChannels] = useState([emptyChannel(1), emptyChannel(2)]);
  const [botInfo, setBotInfo] = useState(null);   // ── TG_CHAT_NAMES_20261111 ──
  const [saving, setSaving] = useState(false);

  const isMobile = useIsMobile();

  useEffect(() => {
    // ── ACC2_FIX_FOCUS_WIPE ── window-focus refresh must be SILENT.
    // refresh() used to set loading=true, which hits the early
    // `if (loading) return <Loading/>` and UNMOUNTS the whole page —
    // wiping any half-entered credentials (Angel/Zerodha/Dhan) every
    // time the user tabs away to copy a value and comes back.
    const onFocus = () => refresh(true);
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, []);

  useEffect(() => {
    refresh();
    if (isAdminUi) loadTelegramConfig();
  }, [isAdminUi]);

  async function refresh(silent = false) {
    // ── ACC2_FIX_FOCUS_WIPE ── silent=true refetches statuses without
    // toggling `loading`, so the mounted tree (and its input state)
    // survives. Initial load keeps the spinner exactly as before.
    if (!silent) setLoading(true);
    try {
      setStatus(await getZerodhaStatus());
      // Dhan status (backtest-scoped, admin-gated). Non-fatal if unavailable.
      try {
        const ds = await fetch(`${getApiBase()}/api/backtest/dhan/status`).then(r => r.ok ? r.json() : null);
        if (ds) {
          setDhanCredsSet(!!ds.creds_set);
          setDhanSavedClientId(ds.client_id || "");
        }
      } catch { /* ignore */ }
    } catch (e) {
      console.error("Refresh failed:", e);
    } finally {
      if (!silent) setLoading(false);   // ── ACC2_FIX_FOCUS_WIPE ──
    }
  }

  function normalizeChannels(raw) {
    const out = [emptyChannel(1), emptyChannel(2)];
    (raw || []).slice(0, 2).forEach((c, i) => {
      out[i] = {
        ...emptyChannel(i + 1),
        ...c,
        notifications: { ...DEFAULT_NOTIFICATIONS, ...(c.notifications || {}) },
        schedule: { ...DEFAULT_SCHEDULE, ...(c.schedule || {}) },
        strategy_filter: Array.isArray(c.strategy_filter) ? c.strategy_filter : [],
      };
    });
    return out;
  }

  // ── TG_CHAT_NAMES_20261111 ── name of the bot behind the saved token
  useEffect(() => {
    if (!telegramConfigured) { setBotInfo(null); return undefined; }
    let live = true;
    getTelegramBotInfo()
      .then((r) => live && setBotInfo(r))
      .catch(() => live && setBotInfo(null));
    return () => { live = false; };
  }, [telegramConfigured, editingToken]);

  async function loadTelegramConfig() {
    try {
      const config = await getTelegramConfig();
      if (config) {
        setBotToken(config.bot_token || "");
        setTelegramConfigured(!!config.bot_token);
        setChannels(normalizeChannels(config.channels));
      }
      setTelegramLoad("ok");   // ── AUDIT_FIXES_20261224 ── (DEF-256)
    } catch (e) {
      // ── AUDIT_FIXES_20261224 ── (DEF-256) refused: a device that is not shown the token gets the app's own sentence, not a Retry
      setTelegramLoad(e?.controlRefused ? "refused" : "failed");
      console.error("Failed to load Telegram config:", e);
      if (e?.controlRefused) setTelegramNote(e.message);   // ── LOCAL_API_GUARD_20261224 ── else it would read "Not Configured"
    }
  }

  async function handleSaveZerodhaCredentials() {
    if (!apiKey || !apiSecret) {
      toast.warning("Not saved yet", "Fill in both the API key and the API secret.");
      return;
    }
    try { await saveZerodhaCredentials(apiKey, apiSecret); }
    catch (e) { failed("The Zerodha keys were not saved", e); return; }
    toast.success("Zerodha keys saved", "Now log in to Zerodha.");
    setApiSecret("");
    setEditingZerodha(false);
    setStatus(null);
    await refresh();
  }

  async function handleSaveDhanCreds() {
    if (!dhanClientId || !dhanToken) {
      toast.warning("Not saved yet", "Fill in both the Dhan client ID and the access token.");
      return;
    }
    setDhanSaving(true);
    try {
      const res = await fetch(`${getApiBase()}/api/backtest/dhan/creds`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ client_id: dhanClientId.trim(), access_token: dhanToken.trim() }),
      });
      if (!res.ok) throw new Error(await res.text());
      setDhanCredsSet(true);
      setDhanSavedClientId(dhanClientId.trim());
      setDhanToken("");   // don't keep the token in component state
      toast.success("Dhan keys saved", "They are used only to fetch past prices.");
    } catch (e) {
      failed("The Dhan keys were not saved", e);
    } finally {
      setDhanSaving(false);
    }
  }

  function buildConfigPayload() {
    return { bot_token: botToken, channels };
  }

  async function saveBotToken() {
    if (!botToken) {
      toast.warning("Not saved yet", "Fill in the bot token.");
      return;
    }
    try {
      await saveTelegramConfig(buildConfigPayload());
      setTelegramConfigured(true);
      setEditingToken(false);
      toast.success("Telegram bot saved");
    } catch (e) {
      failed("The Telegram bot was not saved", e);
    }
  }

  const askLogin = !!status && status.configured !== false && !status.connected;
  useEffect(() => { if (askLogin) prepareZerodhaLogin(); }, [askLogin]);   // a phone's browser opens the page only inside the tap itself
  async function login() {
    const wrong = await openZerodhaLogin();
    if (wrong) toast.error("Zerodha login", wrong, { duration: 0 });
  }

  async function switchTrading(v) {
    try { await setOn(v); }
    catch (e) { failed(v ? "Trading was not turned on" : "Trading was not paused", e); }
  }

  async function testConnection() {
    if (!botToken || !testChatId) {
      toast.warning("Nothing sent yet", "Fill in the bot token and a chat ID.");
      return;
    }
    setTesting(true);
    try {
      const result = await testTelegramConnection(botToken, testChatId);
      if (result.success) toast.success("Test message sent", "Look in that Telegram chat.");
      else toast.error("The test message was not sent", "Check the token and the chat ID.", { duration: 0 });
    } catch (e) {
      failed("The test message was not sent", e);
    } finally {
      setTesting(false);
    }
  }

  async function saveNotificationSettings() {
    setSaving(true);
    try {
      await saveTelegramConfig(buildConfigPayload());
      toast.success("Channels saved");
    } catch (e) {
      failed("The channels were not saved", e);
    } finally {
      setSaving(false);
    }
  }

  function openBotFatherGuide() {
    const url = "https://core.telegram.org/bots#6-botfather";
    if (window.__TAURI__?.shell?.open) window.__TAURI__.shell.open(url);
    else window.open(url, "_blank", "noopener,noreferrer");
  }

  function openChatIdGuide() {
    const url = "https://t.me/userinfobot";
    if (window.__TAURI__?.shell?.open) window.__TAURI__.shell.open(url);
    else window.open(url, "_blank", "noopener,noreferrer");
  }

  function updateChannel(idx, next) {
    setChannels((prev) => prev.map((c, i) => (i === idx ? next : c)));
  }

  const zerodhaConfigured = status?.configured || false;
  const zerodhaConnected = status?.connected || false;
  const loginAt = status?.login_at;
  const zerodha = !status ? ["off", loading ? "Reading…" : "Not known yet"] : !zerodhaConfigured ? ["you", "Not set up"] : zerodhaConnected ? ["on", "Signed in"] : ["you", "Signed out"];
  const zerodhaForm = !!status && (!zerodhaConfigured || editingZerodha);
  const telegramForm = !telegramNote && telegramLoad === "ok" && (editingToken || open === "telegram");
  const activeChannels = channels.filter((c) => c.enabled).length;

  return (
    <div style={{ padding: isMobile ? spacing.md : spacing.xxl, background: colors.bg.page, color: colors.text.primary, minHeight: "100vh", fontFamily: "var(--c-font-ui)" }}>   {/* ── THEME_KOLAM_P2_20260906 ── */}
      <div style={{ maxWidth: 1040 }}>
        <div style={{ marginBottom: spacing.xl }}>
          <h1 style={{ margin: 0, fontSize: 28, fontWeight: 700, lineHeight: 1.2 }}>Connections</h1>
          <p style={{ margin: 0, marginTop: spacing.xs, fontSize: 14, color: colors.text.secondary }}>
            What Scalp works with, and this app itself. <a href="#/setup" style={{ color: colors.primary }}>Setup guide</a>   {/* ── SETUP_SCREEN_20261215 ── */}
          </p>
        </div>

        <ConnGroup>
          {/* ── PAUSE_EXITS_20261224 ── (DEF-243) the words of the switch; pausing itself is a choice of the Stop dialog */}
          <ConnRow name="Trading" tone={tradingOn === null ? "off" : tradingOn ? "on" : "you"} state={<span data-testid="trading-switch">{tradingOn === null ? "…" : tradingOn ? "On" : "Paused"}</span>}
            what={<span data-testid="trading-switch-note">{tradingOn === false ? "No new live trades until you turn it on again. Open trades keep their stops and still exit. Some strategies pause their paper trades too." : "Strategies in LIVE mode may open trades. Stop trading asks how: no new trades today, pause, or close everything."}</span>}
            action={<StopTrading isAdminUi={isAdminUi} place="row" big={isMobile} before={tradingOn === false ? <Button kind="primary" big={isMobile} onClick={() => switchTrading(true)}>Turn on</Button> : null} />} />
        </ConnGroup>

        <ConnGroup title="Brokers">
          <ConnRow name="Zerodha" what="Prices, and live orders on your main account. The login ends every night." tone={zerodha[0]} state={zerodha[1]} detail={zerodhaConnected && loginAt ? `since ${fmtWhen(loginAt)}` : null}
            action={!zerodhaForm && status && !zerodhaConnected ? "Log in to Zerodha" : null} kind="primary" onAction={login} more={status && zerodhaConfigured && !zerodhaForm ? "Change the keys" : null} onMore={() => setEditingZerodha(true)} open={zerodhaForm}>
            {zerodhaForm ? (
              <>
                <ConnHint>The two keys of your Kite app at developers.kite.trade. The Setup guide shows how to make one.</ConnHint>
                <ConnField label="API key" value={apiKey} onChange={setApiKey} placeholder="Enter your Zerodha API key" />
                <ConnField label="API secret" type="password" value={apiSecret} onChange={setApiSecret} placeholder="Enter your Zerodha API secret" />
                <ConnButtons>
                  <Button kind="primary" onClick={handleSaveZerodhaCredentials}>Save the keys</Button>
                  {editingZerodha ? <Button onClick={() => setEditingZerodha(false)}>Cancel</Button> : null}
                </ConnButtons>
              </>
            ) : null}
          </ConnRow>
          <AngelAccountCard /> {/* ACC2 */}
          <RelayPanel />
          {/* DHAN — data-only, backfill. Admin-gated like the rest of this page. */}
          {isAdminUi && (
            <ConnRow name="Dhan" what="Past option prices for backtests, nothing else: never orders. Needs Dhan's Data API." tone={dhanCredsSet ? "on" : "off"} state={dhanCredsSet ? "Set" : "Not used"}
              detail={dhanCredsSet ? `Client ${dhanSavedClientId}. The token lasts 24 hours.` : null} action={open === "dhan" ? null : dhanCredsSet ? "New token" : "Set up"} onAction={() => setOpen("dhan")} open={open === "dhan"}>
              {open === "dhan" ? (
                <>
                  <ConnField label="Client ID" value={dhanClientId} onChange={setDhanClientId} placeholder="The number of your Dhan account" />
                  <ConnField label="Access token" type="password" value={dhanToken} onChange={setDhanToken} placeholder="Paste today's token" hint="Dhan's tokens end after 24 hours. Paste a new one when you fetch prices again." />
                  <ConnButtons>
                    <Button kind="primary" onClick={handleSaveDhanCreds} busy={dhanSaving} disabled={!dhanClientId || !dhanToken}>{dhanSaving ? "Saving…" : "Save"}</Button>
                    <Button onClick={() => setOpen(null)}>Cancel</Button>
                  </ConnButtons>
                </>
              ) : null}
            </ConnRow>
          )}
        </ConnGroup>

        {/* TELEGRAM — admin-only: one bot, two channels */}
        {isAdminUi && (
          <ConnGroup title="Telegram">
            <ConnRow name="Bot" what="Sends the alerts and the end-of-day card." tone={telegramLoad === "failed" ? "you" : telegramConfigured ? "on" : "off"}
              state={telegramNote ? "Not shown on this device" : telegramLoad === "loading" ? "Reading…" : telegramLoad === "failed" ? "Not known" : telegramConfigured ? "Bot token set" : "Not used"}
              detail={telegramConfigured && botInfo ? (botInfo.ok ? `${botInfo.name}${botInfo.username ? ` (@${botInfo.username})` : ""}` : <span style={{ color: colors.warning }}>{botInfo.error}</span>) : null}   /* ── TG_CHAT_NAMES_20261111 ── which bot this token belongs to */
              action={telegramNote || telegramLoad !== "ok" || telegramForm ? null : telegramConfigured ? "Edit bot token" : "Set up"} onAction={() => (telegramConfigured ? setEditingToken(true) : setOpen("telegram"))}
              open={!!telegramNote || telegramLoad === "failed" || telegramForm}>
              {telegramNote ? <ConnHint style={{ margin: 0 }}>{telegramNote}</ConnHint>   /* ── LOCAL_API_GUARD_20261224 ── */
                : telegramLoad === "failed" ? <SettingsLoadFailed onRetry={loadTelegramConfig} />   /* ── AUDIT_FIXES_20261224 ── (DEF-256) */
                : telegramForm ? (
                  <>
                    <ConnHint>One bot sends to both channels below. <a href="https://core.telegram.org/bots#6-botfather" onClick={(e) => { e.preventDefault(); openBotFatherGuide(); }} style={{ color: colors.primary }}>How to get a bot token</a></ConnHint>
                    <ConnField label="Bot token" type="password" value={botToken} onChange={setBotToken} placeholder="Enter bot token" />
                    <ConnField label="Chat ID for a test message" value={testChatId} onChange={setTestChatId} placeholder="For example -1001234567890" />
                    <ConnHint style={{ marginTop: -4 }}><a href="https://t.me/userinfobot" onClick={(e) => { e.preventDefault(); openChatIdGuide(); }} style={{ color: colors.primary }}>How to find a chat ID</a></ConnHint>
                    <ConnButtons>
                      <Button kind="primary" onClick={saveBotToken} disabled={!botToken || telegramLoad !== "ok"}>Save bot token</Button>
                      <Button onClick={testConnection} busy={testing} disabled={!botToken || !testChatId}>{testing ? "Sending…" : "Send a test message"}</Button>
                      <Button onClick={() => { setEditingToken(false); setOpen(null); }}>Cancel</Button>
                    </ConnButtons>
                  </>
                ) : null}
            </ConnRow>
            {!telegramNote && telegramLoad === "ok" && telegramConfigured ? (
              <ConnRow name="Channels" what="Each of the two sends to its own chat, with its own strategies, mode, kinds of alert and hours." tone={activeChannels ? "on" : "off"} state={activeChannels ? `${activeChannels} of 2 on` : "Both off"}
                action={open === "channels" ? "Done" : "Edit channels"} onAction={() => setOpen(open === "channels" ? null : "channels")} open={open === "channels"}>
                {open === "channels" ? (
                  <>
                    {channels.map((ch, i) => <ChannelCard key={ch.id || i} channel={ch} index={i + 1} allowedStrategies={allowsStrategy} onChange={(next) => updateChannel(i, next)} />)}
                    <Button kind="primary" big={isMobile} onClick={saveNotificationSettings} busy={saving}>{saving ? "Saving…" : "Save channel settings"}</Button>
                  </>
                ) : null}
              </ConnRow>
            ) : null}
          </ConnGroup>
        )}

        <ConnGroup title="This app">
          <BackupCard />            {/* ── BACKUPS_20261224 ── (TD-344) every user; nothing on a VPS */}
          <RemoteSupportSwitch />   {/* ── SUPPORT_DOOR_20261214 ── */}
          <WifiControlSwitch />     {/* ── LOCAL_API_GUARD_20261224 ── */}
          <ConnRow name="Restart" what="Closes Scalp and starts it again, in about half a minute. Nothing is closed at the broker." tone="off" state="" action={<RestartAppButton big={isMobile} style={{ marginLeft: "auto" }} />} />   {/* ── APP_RESTART_20261028 ── */}
        </ConnGroup>
      </div>
    </div>
  );
}
