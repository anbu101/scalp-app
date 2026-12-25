// frontend/src/components/BackupCard.jsx — ── BACKUPS_20261224 ── (TD-344)
//
// Connections → "Backup": when the last good backup of this computer was made and how big it is, "Back up now", and
// an optional second copy in a folder the user picks (iCloud Drive, Google Drive, a USB disk). The backend
// (/api/backup/*, app/services/data_backup.py) decides what goes in and when; on a VPS it says "not supported" and
// the card is not shown. For every user: the backup is their own.
import { useEffect, useState } from "react";
import { colors } from "../tokens";
import { getApiBase } from "../api/base";
import { fmtWhen } from "./kit/format";                                        // ── UI_ONE_LOOK_20261225 ── (TD-360)
import { Button } from "./kit/ui";
import ConnRow, { ConnButtons, ConnField, ConnHint, ConnRows } from "./ConnRow";

const warn = { color: colors.warning };
const size = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`);

async function call(path, body) {
  const r = await fetch(`${getApiBase()}/api/backup/${path}`, body === undefined ? { cache: "no-store" } : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const j = await r.json().catch(() => null);
  if (!r.ok) throw new Error((j && typeof j.detail === "string" && j.detail) || "It did not work. Try again.");
  return j;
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

  // ── UI_ONE_LOOK_20261225 ── (TD-360, finding 23) a row of its own: what it does, on or off, one button
  return (
    <ConnRow name="Second copy of the backup" what="Puts each backup in a folder you choose, too: iCloud Drive, Google Drive or a USB disk."
      tone={!second ? "off" : second.message ? "you" : "on"} state={second ? "On" : "Off"} data-testid="backup-second"
      detail={!second ? null : <>{second.shown}{second.message ? <span style={{ ...warn, display: "block" }}>Not copied: {second.message}</span> : <span style={{ display: "block" }}>{second.ok_at ? `Last copied ${fmtWhen(second.ok_at)}` : "The next backup is copied there."}</span>}</>}
      action={choosing ? null : second ? "Change folder" : "Choose a folder"} busy={busy && !choosing} onAction={open} more={second && !choosing ? "Turn off" : null} onMore={() => save("")} open={choosing || !!msg}>
      {choosing ? (
        <>
          {places.length > 0 ? (
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
              {places.map((p) => <Button key={p.path} aria-pressed={path === p.path} onClick={() => { setPath(p.path); setMsg(""); }} style={path === p.path ? { borderColor: colors.primary } : null}>{p.label}</Button>)}
            </div>
          ) : null}
          <ConnField label="Or the full path of a folder" value={path} onChange={(v) => { setPath(v); setMsg(""); }} hint="A folder on the computer that runs Scalp Terminal. A cloud folder is uploaded by that cloud app." />
          <ConnButtons>
            <Button kind="primary" onClick={() => save(path)} disabled={!path.trim()} busy={busy}>{busy ? "Checking…" : "Use this folder"}</Button>
            <Button onClick={() => { setChoosing(false); setMsg(""); }}>Cancel</Button>
          </ConnButtons>
        </>
      ) : null}
      {msg ? <div style={{ fontSize: 13, marginTop: choosing ? 10 : 0, ...warn }}>{msg}</div> : null}
    </ConnRow>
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
  // ── UI_ONE_LOOK_20261225 ── (TD-360, finding 23)
  const badge = running ? ["off", "Backing up…"] : st.overdue ? ["you", "No good backup for over 3 days"] : last ? ["on", "Backed up"] : ["off", "No backup yet"];
  const notes = [error && !running ? `The last try did not work (${fmtWhen(error.at)}): ${error.message}` : null, last && last.left_out.length > 0 ? `Left out: ${last.left_out.join(", ")}` : null].filter(Boolean);

  return (
    <ConnRows data-testid="backup-card">
      <ConnRow name="Backup" what="Your trades, positions and settings, once a day after 4 PM. Broker logins and the licence are not in it." tone={badge[0]} state={<span data-testid="backup-badge">{badge[1]}</span>}
        detail={last ? `Last good backup: ${fmtWhen(last.at)}, ${size(last.size)}` : null} action={running ? "Backing up…" : "Back up now"} disabled={off} onAction={runNow} open={notes.length > 0 || !!msg || (!st.allowed_now && !running) || !!last}>
        {notes.map((t) => <div key={t} style={{ fontSize: 13, lineHeight: "19px", overflowWrap: "anywhere", ...warn }}>{t}</div>)}
        {msg ? <div style={{ fontSize: 13, lineHeight: "19px", ...warn }}>{msg}</div> : null}
        <ConnHint style={{ margin: 0 }}>{!st.allowed_now && !running ? "Not from 9 AM to 4 PM on a trading day. " : ""}The newest {st.keep} are kept in {st.folder}</ConnHint>
      </ConnRow>
      <SecondCopy second={st.second} onSaved={setSt} />
    </ConnRows>
  );
}
