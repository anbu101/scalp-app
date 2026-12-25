// frontend/src/components/AccountSelector.jsx
// ============================================================
// ACC2 BEGIN — Per-strategy execution-account selector (D2c)
//
// Mounted inside each strategy's detail pane (LotsOnlySettings
// StrategyDetail and admin Settings) with a one-line patch:
//     <AccountSelector strategyId={id} picked={picked} onPick={setPicked} />
//
// Behaviour:
//   - GET /api/acc2/bindings on mount; dropdown Account 1 (Zerodha)
//     / Account 2 (Angel One).
//   - Save posts the FULL merged bindings map. If the server replies
//     needs_confirm (D8 buy+sell on one account), the button enters
//     the two-tap arm/confirm pattern (NO window.confirm — silently
//     blocked in the Tauri webview).
//   - Account 2 option is disabled (with hint) when /api/acc2/status
//     says not configured — binding to a dead account would only
//     produce PAPER degrades the user didn't expect.
// ============================================================

import { useCallback, useEffect, useState } from "react";
import { getApiBase } from "../api/base";
import { guardError } from "../api";
import SettingsLoadFailed from "./SettingsLoadFailed";   // ── AUDIT_FIXES_20261224 ── (DEF-256)
import { colors } from "../tokens";   // ── THEME_PHASE2B_20260831 ──
import { useIsMobile } from "../hooks/useIsMobile";
import { Button } from "./kit/ui";
import { Field, fieldStyle } from "./settings/form";   // ── UI_ONE_LOOK_20261225 ── (TD-360, finding 22) a row like every other setting

const ROW = { label: "Account", helper: "The account at the broker that trades it. Counts from the next trade." };

const selectStyle = {
  maxWidth: "100%",   // ── UI_ROLES_20261215 ── the longest option made it wider than a phone card
};

// ── UI_SAY_IT_20261225 BEGIN ── (TD-356, finding 5) an account that was picked and not saved was lost without a word. The page keeps
// it now (picked = {from, to}): it counts as a change there, and the page's Save saves it too. This row's own button works as before.
const NAME = { ZERODHA: "Zerodha", ANGELONE: "Angel One" };
const names = (ids) => ids.map((b) => NAME[b] || b).join(" and ");
export const accountWords = (picked) => (picked ? [`account ${NAME[picked.from]} → ${NAME[picked.to]}`] : []);

/** The form was refused after its account was saved: say both. */
export const alsoSaved = (picked, why) => (picked && why ? `${why}${/[.!?]$/.test(why) ? "" : "."} The account is saved: ${NAME[picked.to]}.` : why);

/** Saves a picked account for the page, beside the other accounts as they are now. Answers null, or why it was not saved. */
export async function saveAccount(strategyId, to) {
  const call = async (init) => {
    const r = await fetch(`${getApiBase()}/api/acc2/bindings`, init);
    if (!r.ok) throw new Error(await r.text());
    return r.json();
  };
  try {
    const { bindings } = await call();
    const j = await call({ method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ bindings: { ...bindings, [strategyId]: to }, confirm: false }) });
    if (!j.needs_confirm) return null;
    return `${names(j.conflicts)} would then run both buying and selling strategies. To do it anyway, press Save beside the account.`;
  } catch (e) { return guardError(e); }
}
// ── UI_SAY_IT_20261225 END ──

export default function AccountSelector({ strategyId, picked, onPick }) {
  const isMobile = useIsMobile();
  const [bindings, setBindings] = useState({});
  const [saved, setSaved] = useState("ZERODHA");
  const value = picked?.to ?? saved;   // ── UI_SAY_IT_20261225 ──
  const [acc2Ready, setAcc2Ready] = useState(false);
  const [bindable, setBindable] = useState(null);   // ── ACC2_W3 ──
  const [armed, setArmed] = useState(false);       // two-tap state
  const [conflicts, setConflicts] = useState([]);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);     // ── AUDIT_FIXES_20261224 ── (DEF-256)

  // ── AUDIT_FIXES_20261224 BEGIN ── (DEF-256) accounts that could not be read are not "Account 1": the row says so
  const load = useCallback(async () => {
    try {
      const r = await fetch(`${getApiBase()}/api/acc2/bindings`);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const b = await r.json();
      setBindings(b.bindings || {});
      setBindable(Array.isArray(b.bindable) ? b.bindable : null); // ── ACC2_W3 ──
      const cur = (b.bindings || {})[strategyId] || "ZERODHA";
      setSaved(cur); setFailed(false);
    } catch { setFailed(true); return; }
    try {
      const s = await fetch(`${getApiBase()}/api/acc2/status`)
        .then((r) => r.json());
      setAcc2Ready(!!s.configured);
    } catch { /* Account 2 stays greyed out */ }
  }, [strategyId]);
  useEffect(() => { load(); }, [load, picked]);   // ── UI_SAY_IT_20261225 ── picked: also after the page saved it
  // ── AUDIT_FIXES_20261224 END ──

  async function post(confirm) {
    setBusy(true); setMsg("");
    try {
      const merged = { ...bindings, [strategyId]: value };
      const j = await fetch(`${getApiBase()}/api/acc2/bindings`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bindings: merged, confirm }),
      }).then((r) => r.json());

      if (j.needs_confirm) {
        // D8 layer 1: arm the confirm tap, show the warning inline.
        setConflicts(j.conflicts || []);
        setArmed(true);
        setMsg(`${names(j.conflicts || [])} would run both buying and selling strategies. At the broker, two trades in the same option ` +
          "cancel each other out, and a stop can then fail. To do it anyway, press CONFIRM.");
        return;
      }
      setBindings(j.bindings || merged);
      setSaved(value); onPick(undefined);
      setArmed(false);
      setConflicts(j.conflicts || []);
      // ── ACCT_SWITCH_20261030 ── no restart needed; open positions stay put
      setMsg("Saved. It counts from the next trade. An open trade closes on the account it was opened on.");
    } catch (e) {
      setMsg(`Save failed: ${e}`);
      setArmed(false);
    } finally { setBusy(false); }
  }

  if (failed) return <Field {...ROW}><SettingsLoadFailed onRetry={load} /></Field>;   // ── AUDIT_FIXES_20261224 ── (DEF-256)

  const dirty = value !== saved;
  const small = { marginTop: 6, fontSize: 13, lineHeight: 1.45, color: colors.text.secondary };

  // ── ACC2_W3 ── strategies whose full execution path isn't wired to the
  // binding yet stay on Account 1; showing an editable dropdown here would
  // promise routing the exits can't honor.
  const isBindable = bindable === null || bindable.includes(strategyId);
  if (!isBindable) {
    return (
      <Field {...ROW}>
        <span style={{ fontSize: 14, color: colors.text.primary }}>Account 1 · Zerodha</span>
        <div style={small}>This strategy cannot use account 2 yet.</div>
      </Field>
    );
  }

  return (
    <Field {...ROW}>
      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
      <select
        style={{ ...fieldStyle(isMobile, busy), ...selectStyle }}
        value={value}
        disabled={busy}
        onChange={(e) => { const to = e.target.value; onPick(to === saved ? undefined : { from: saved, to }); setArmed(false); setMsg(""); }}
      >
        <option value="ZERODHA">Account 1 · Zerodha</option>
        <option value="ANGELONE" disabled={!acc2Ready}>
          {acc2Ready
            ? "Account 2 · Angel One"
            : "Account 2 · Angel One (configure in Connections)"}
        </option>
      </select>
      {dirty && (
        <Button kind={armed ? "warn" : "primary"} big={isMobile} disabled={busy}
          onClick={() => post(armed)}>
          {busy ? "…" : armed ? "CONFIRM" : "Save"}
        </Button>
      )}
      </div>
      {msg && <div style={{ ...small, color: !armed && /Saved/.test(msg) ? colors.text.secondary : colors.warning }}>{msg}</div>}
      {!dirty && conflicts.length > 0 && (
        <div style={{ ...small, color: colors.warning }}>{names(conflicts)} runs both buying and selling strategies. You accepted that.</div>
      )}
    </Field>
  );
}
// ACC2 END