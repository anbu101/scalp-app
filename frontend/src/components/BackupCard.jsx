// frontend/src/components/BackupCard.jsx — ── BACKUPS_20261224 ── (TD-344)
//
// Connections → "Backup": when the last good backup of this computer was made and how big it is, "Back up now", and
// an optional second copy in a folder the user picks (iCloud Drive, Google Drive, a USB disk). The backend
// (/api/backup/*, app/services/data_backup.py) decides what goes in and when; on a VPS it says "not supported" and
// the card is not shown. For every user: the backup is their own.
import { useEffect, useState } from "react";
import { colors, spacing } from "../tokens";
import { getApiBase } from "../api/base";

const gap = spacing?.md || 12;
const field = {
  width: "100%", boxSizing: "border-box", padding: "8px 11px", borderRadius: 6, fontSize: 13, outline: "none",
  border: `1px solid ${colors.border.medium}`, background: colors.bg.input, color: colors.text.primary,
};
const btn = (primary, off) => ({
  padding: "8px 14px", borderRadius: 6, border: "none", fontSize: 13, fontWeight: 600, minHeight: 36,
  cursor: off ? "not-allowed" : "pointer",
  background: primary && !off ? colors.primary : colors.bg.tertiary,
  color: off ? colors.text.muted : primary ? "#fff" : colors.text.primary,
  boxShadow: primary && !off ? "none" : `inset 0 0 0 1px ${colors.border.light}`,
});
const small = { fontSize: 12, color: colors.text.secondary, lineHeight: 1.5, overflowWrap: "anywhere" };
const cap = { fontSize: 9, fontWeight: 500, letterSpacing: "0.5px", textTransform: "uppercase", color: colors.text.muted, marginBottom: 8 };

const when = (ts) => new Date(ts * 1000).toLocaleString("en-IN", {
  timeZone: "Asia/Kolkata", day: "numeric", month: "short", hour: "numeric", minute: "2-digit",
});
const size = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`);

async function call(path, body) {
  const r = await fetch(`${getApiBase()}/api/backup/${path}`, body === undefined ? { cache: "no-store" } : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const j = await r.json().catch(() => null);
  if (!r.ok) throw new Error((j && typeof j.detail === "string" && j.detail) || "It did not work. Try again.");
  return j;
}

function Badge({ tone, children }) {
  const c = { good: [colors.successBg, colors.success], wait: [colors.warningBg, colors.warning], bad: [colors.dangerBg, colors.danger] }[tone];
  return (
    <span data-testid="backup-badge" style={{ display: "inline-block", padding: "6px 12px", borderRadius: 6, background: c[0], color: c[1],
      fontSize: 13, fontWeight: 600 }}>{children}</span>
  );
}

function SecondCopy({ second, onSaved }) {
  const [choosing, setChoosing] = useState(false);
  const [places, setPlaces] = useState([]);
  const [path, setPath] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  const open = () => {
    setChoosing(true); setMsg(""); setPath(second ? second.dir : "");
    call("places").then((j) => setPlaces(j.places || [])).catch(() => {});
  };
  const save = (dir) => {
    setBusy(true); setMsg("");
    call("settings", { second_dir: dir })
      .then((s) => { setChoosing(false); onSaved(s); })
      .catch((e) => setMsg(e.message))
      .then(() => setBusy(false));
  };

  return (
    <div style={{ marginTop: gap, paddingTop: gap, borderTop: `1px solid ${colors.border.medium}` }}>
      <div style={cap}>Second copy</div>
      {!choosing ? (
        <>
          <div data-testid="backup-second" style={{ ...small, marginBottom: gap }}>
            <b style={{ color: second ? colors.success : colors.text.secondary, marginRight: 8 }}>{second ? "ON" : "OFF"}</b>
            {second ? second.shown : "Also put each backup in a folder you choose, such as iCloud Drive, Google Drive or a USB disk."}
            {second && !second.message ? <div>{second.ok_at ? `Last copied ${when(second.ok_at)}` : "The next backup is copied there."}</div> : null}
            {second && second.message ? <div style={{ color: colors.warning }}>Not copied: {second.message}</div> : null}
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button onClick={open} disabled={busy} style={btn(false, busy)}>{second ? "Change folder" : "Choose a folder"}</button>
            {second ? <button onClick={() => save("")} disabled={busy} style={btn(false, busy)}>Turn off</button> : null}
          </div>
        </>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {places.length > 0 ? (
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              {places.map((p) => (
                <button key={p.path} onClick={() => { setPath(p.path); setMsg(""); }} style={{ ...btn(false, false),
                  ...(path === p.path ? { boxShadow: `inset 0 0 0 1.5px ${colors.primary}` } : null) }}>{p.label}</button>
              ))}
            </div>
          ) : null}
          <input style={field} value={path} onChange={(e) => { setPath(e.target.value); setMsg(""); }} placeholder="Or the full path of a folder" />
          <div style={small}>A folder on the computer that runs Scalp Terminal. A cloud folder is uploaded by that cloud app.</div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button onClick={() => save(path)} disabled={busy || !path.trim()} style={btn(true, busy || !path.trim())}>{busy ? "Checking…" : "Use this folder"}</button>
            <button onClick={() => { setChoosing(false); setMsg(""); }} style={btn(false, false)}>Cancel</button>
          </div>
        </div>
      )}
      {msg ? <div style={{ ...small, color: colors.danger, marginTop: 8 }}>{msg}</div> : null}
    </div>
  );
}

export default function BackupCard() {
  const [st, setSt] = useState(null);       // null: not loaded, or a backend without backups
  const [msg, setMsg] = useState("");
  const running = !!(st && st.running);

  useEffect(() => { call("status").then(setSt).catch(() => {}); }, []);
  useEffect(() => {                         // only while a backup runs
    if (!running) return undefined;
    const t = setInterval(() => call("status").then(setSt).catch(() => {}), 2000);
    return () => clearInterval(t);
  }, [running]);

  if (!st || !st.supported) return null;

  const runNow = () => {
    setMsg("");
    call("run", {}).then(() => setSt((s) => ({ ...s, running: true }))).catch((e) => setMsg(e.message));
  };
  const { last, error } = st;
  const off = running || !st.allowed_now;
  const badge = running ? ["wait", "Backing up…"]
    : st.overdue ? ["bad", "No good backup for over 3 days"]
      : last ? ["good", "Backed up"] : ["wait", "No backup yet"];

  return (
    <div data-testid="backup-card" style={{ marginTop: spacing?.xxl || 28, padding: spacing?.lg || 16, background: colors.bg.input,
      border: `1px solid ${colors.border.medium}`, borderRadius: 8 }}>
      <div style={{ fontSize: 10, fontWeight: 500, letterSpacing: "0.5px", textTransform: "uppercase", color: colors.text.muted,
        display: "flex", alignItems: "center", gap: 8, marginBottom: gap, paddingBottom: 8, borderBottom: `1px solid ${colors.border.medium}` }}>
        <span style={{ fontSize: 14 }}>💾</span><span>Backup</span>
      </div>

      <div style={cap}>Status</div>
      <Badge tone={badge[0]}>{badge[1]}</Badge>
      <div style={{ ...small, marginTop: 8 }}>
        {last ? <div style={{ color: colors.text.primary, fontWeight: 600 }}>Last good backup: {when(last.at)} · {size(last.size)}</div> : null}
        {error && !running ? <div style={{ color: colors.warning }}>The last try did not work ({when(error.at)}): {error.message}</div> : null}
        {last && last.left_out.length > 0 ? <div style={{ color: colors.warning }}>Left out: {last.left_out.join(", ")}</div> : null}
        <div>Your trades, positions and settings, once a day after 4 PM. Broker logins and the licence are not in it.</div>
        <div>The newest {st.keep} are kept in {st.folder}</div>
      </div>

      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", marginTop: gap }}>
        <button onClick={runNow} disabled={off} style={btn(true, off)}>{running ? "Backing up…" : "Back up now"}</button>
        {!st.allowed_now && !running ? <span style={small}>Not from 9 AM to 4 PM on a trading day.</span> : null}
        {msg ? <span style={{ ...small, color: colors.danger }}>{msg}</span> : null}
      </div>

      <SecondCopy second={st.second} onSaved={setSt} />
    </div>
  );
}
