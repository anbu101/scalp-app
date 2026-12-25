// frontend/src/components/LossLimitSettings.jsx — ── ACCOUNT_GUARD_20261224 ── (TD-338)
//
// Settings → App Settings → "Account loss limit": warn / stop new trades / close everything, in rupees,
// all empty (off) by default. For every user of the machine, like the KILL button. The amounts are
// checked again by the backend (app/risk/account_guard.py), whose sentence is shown when it refuses.
import { useEffect, useState } from "react";
import { getGuardStatus, guardError, saveLossLimits } from "../api";
import { colors, spacing } from "../tokens";
import { fmtInr } from "./fleet/fleetFormat";

const FIELDS = [["warn", "Warn me at"], ["stop", "Stop new trades at"], ["close", "Also close everything at"]];
const toText = (limits) => Object.fromEntries(FIELDS.map(([k]) => [k, limits?.[k] == null ? "" : Number(limits[k]).toLocaleString("en-IN")]));
const clean = (v) => String(v).replace(/[₹,\s]/g, "");

export default function LossLimitSettings() {
  const [st, setSt] = useState(null);
  const [form, setForm] = useState(null);
  const [closeOn, setCloseOn] = useState(false);
  const [msg, setMsg] = useState(null);             // { ok, text }
  const [busy, setBusy] = useState(false);

  const show = (s) => { setSt(s); setForm(toText(s.limits)); setCloseOn(s.limits?.close != null); };
  useEffect(() => {
    let alive = true;
    getGuardStatus().then((s) => { if (alive && s?.ok) show(s); }).catch(() => {});
    return () => { alive = false; };
  }, []);
  if (!form) return null;

  const wanted = { warn: clean(form.warn), stop: clean(form.stop), close: closeOn ? clean(form.close) : "" };
  const dirty = FIELDS.some(([k]) => wanted[k] !== clean(toText(st.limits)[k])) || closeOn !== (st.limits.close != null);
  const edit = (k, v) => { setMsg(null); setForm((f) => ({ ...f, [k]: v })); };
  const save = async () => {
    if (closeOn && !wanted.close) { setMsg({ ok: false, text: "Enter the amount for \"Also close everything at\", or untick it." }); return; }
    setBusy(true);
    try {
      const s = await saveLossLimits(wanted);
      show(s);
      setMsg(s.saved ? { ok: true, text: "Saved." } : { ok: false, text: "On, but it could not be saved to disk: it is lost when the app restarts." });
    } catch (e) {
      setMsg({ ok: false, text: guardError(e) });
    }
    setBusy(false);
  };

  const t = st.today;
  const now = !Object.values(st.limits).some((v) => v != null) ? null
    : !t ? "Checked once a minute in market hours."
    : t.ok ? `Today so far: ${fmtInr(t.net)} (at ${t.at}).` : `At ${t.at} it could not be checked: ${t.why}.`;

  return (
    <div data-testid="loss-limit" style={{ display: "flex", gap: spacing.md, padding: `${spacing.md}px 0`, borderTop: `1px solid ${colors.border.dark}` }}>
      <span style={{ fontSize: 20, flexShrink: 0 }}>🛑</span>
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontSize: 14, fontWeight: 600, color: colors.text.primary }}>Account loss limit</div>
        <div style={{ fontSize: 12, lineHeight: 1.5, color: colors.text.muted, marginTop: 2 }}>
          Today's loss of all LIVE strategies together: closed trades after charges, plus today's change on open ones. A position
          carried from an earlier day counts from yesterday's close. Empty means off. PAPER trades are never counted or stopped.
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 220px) 150px", gap: `${spacing.sm}px ${spacing.md}px`, alignItems: "center", marginTop: spacing.md }}>
          {FIELDS.map(([k, label]) => {
            const off = k === "close" && !closeOn;
            return [
              <label key={`${k}-l`} htmlFor={`loss-${k}${k === "close" ? "-on" : ""}`} style={{ fontSize: 13, color: colors.text.secondary, display: "flex", alignItems: "center", gap: spacing.sm }}>
                {k === "close" ? <input id="loss-close-on" type="checkbox" checked={closeOn} onChange={(e) => { setMsg(null); setCloseOn(e.target.checked); }} style={{ margin: 0, width: 16, height: 16 }} /> : null}
                {label}
              </label>,
              <div key={k} style={{ display: "flex", alignItems: "center", gap: 6, opacity: off ? 0.45 : 1 }}>
                <span style={{ fontSize: 13, color: colors.text.muted }}>₹</span>
                <input id={`loss-${k}`} aria-label={`${label}, rupees`} inputMode="numeric" autoComplete="off" placeholder="off" value={off ? "" : form[k]} disabled={off}
                  onChange={(e) => edit(k, e.target.value)}
                  style={{ width: "100%", minWidth: 0, boxSizing: "border-box", padding: "7px 10px", borderRadius: 6, border: `1px solid ${colors.border.light}`, background: colors.bg.input,
                    color: colors.text.primary, font: "inherit", fontSize: 13, fontVariantNumeric: "tabular-nums" }} />
              </div>,
            ];
          })}
        </div>
        <div style={{ fontSize: 12, lineHeight: 1.5, color: colors.text.muted, marginTop: spacing.md }}>
          "Stop new trades" lasts until the next trading day; open trades keep their stops and exits. "Close everything" exits every LIVE
          position, and each strategy is switched to PAPER once it is flat. A limit acts when two checks in a row, a minute apart, are over it.
          Stopping and closing start from 09:20, and only when Kite's own prices confirm the loss.
        </div>
        {now ? <div style={{ fontSize: 12, color: t && !t.ok ? colors.warning : colors.text.secondary, marginTop: spacing.sm }}>{now}</div> : null}
        <div style={{ display: "flex", alignItems: "center", gap: spacing.md, marginTop: spacing.md, flexWrap: "wrap" }}>
          <button type="button" onClick={save} disabled={busy || !dirty}
            style={{ padding: "7px 16px", minHeight: 32, borderRadius: 6, border: `1px solid ${dirty ? colors.primary : colors.border.light}`, background: dirty ? colors.primaryBg : "transparent",
              color: dirty ? colors.primary : colors.text.muted, fontSize: 12, fontWeight: 600, cursor: dirty && !busy ? "pointer" : "default" }}>Save limits</button>
          {msg ? <span role="status" style={{ fontSize: 12, color: msg.ok ? colors.success : colors.loss }}>{msg.text}</span> : null}
        </div>
      </div>
    </div>
  );
}
