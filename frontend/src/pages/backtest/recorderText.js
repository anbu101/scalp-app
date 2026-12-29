/* frontend/src/pages/backtest/recorderText.js — ── REC_SWITCH_20261226 ── (TD-369)
   The words of the recording check on Backtest → Backfill (admins). No JSX and no imports, so node can test
   them (frontend/scripts/test_recorder_text.mjs); the kit's day and time formatters are passed in as `f`. */
const TRY = { login: "there is no Zerodha login", offline: "Zerodha could not be reached", other: "the last try failed" };
const DAY_WHY = { open: "not recorded", lost: "not recorded", partial: "only in part" };
const LOGIN = " Log in to Zerodha on Connections; the app then stores the day by itself.";

/* good = it records, wait = nothing to say yet, warn = it needs you, off = switched off */
export const recTone = (h) => (!h ? "wait" : h.state === "ok" ? "good" : h.state === "trouble" ? "warn" : h.state === "off" ? "off" : "wait");

export const recCanSwitch = (h) => !!h && h.switch !== "install" && h.code !== "no_licence";

export function recLine(h, f) {
  if (!h) return "";
  const day = h.day ? f.fmtDay(h.day) : "", at = h.at ? f.fmtTime(h.at) : "";
  const why = TRY[h.why] || TRY.other;
  switch (h.code) {
    case "off":
      if (h.switch === "install") return "Recording is off. This install sets it itself, so the switch here cannot change it.";
      if (h.supervised && h.switch === "default") return "Recording is off, as on every server until it is switched on.";
      return "Recording is off. No market data is stored on this computer and no alert is sent.";
    case "no_licence": return "Recording needs an admin licence.";
    case "first": return "Recording is on. Nothing is stored yet; the first look runs within a minute.";
    case "live": return `Recording. Today's candles were last stored at ${at}; the next ones follow within 30 minutes.`;
    case "error":
      return `Not recording: ${why}.${at ? ` Today's candles were last stored at ${at}.` : " Nothing is stored for today yet."}`
        + (h.why === "login" ? LOGIN : " The app tries again within 10 minutes.");
    case "live_stale": return `Not recording: nothing was stored since ${at}.`;
    case "before_first": return "Recording is on. Today's first candles are stored at 09:45.";
    case "nothing_today": return "Not recording: nothing is stored for today yet.";
    case "closing": return "The market has closed. Today's last candles are being stored.";
    case "catching_up": return `Recording is on. ${day} is being fetched now.`;
    case "day_open": return `${day} is not recorded: ${why}.${h.why === "login" ? LOGIN : " The app tries again within 10 minutes."}`;
    case "day_whole":
      return `Recording is on. ${day} is recorded whole.`
        + (h.note === "login" ? " Zerodha is not logged in now: log in before 09:45 on the next trading day."
          : h.note ? ` The last look failed (${TRY[h.note] || TRY.other}); the app tries again by itself.` : "");
    case "day_part": return h.why === "lost" ? `${day} was not recorded.` : `${day} was recorded only in part.`;
    default: return "";
  }
}

export function recMissed(h, f) {
  const m = (h && h.on && h.missed) || [];
  if (!m.length) return "";
  return `Not recorded whole in the last ${h.days_back || 14} days: ${m.map((x) => `${f.fmtDay(x.day)} (${DAY_WHY[x.why] || DAY_WHY.partial})`).join(", ")}.`;
}

export function recAlert(h, f) {
  if (!h || !h.on || !(h.missed || []).length) return "";
  if (!h.alert) return "A Telegram message goes to you once the app has tried and failed.";
  if (h.alert.sent) return `A Telegram message was sent to you (${f.fmtWhen(h.alert.at)}).`;
  return "A Telegram message could not be sent: no Telegram chat on Connections has Personal Alerts ticked.";
}

// ── INDEX_RECORDER_20261229 ── the last evening of Sensex and BankNifty (GET /api/recorder/status, "index")
const INDEX_DAY = { clean: "is recorded whole", partial: "is recorded only in part", lost: "is not recorded" };
export function recIndexLine(ix, f) {
  if (!ix || !ix.files) return "";
  const say = Object.values(ix.files).filter(Boolean).map((x) => (!x.day ? `${x.say}: nothing is recorded yet.`
    : `${x.say}: ${f.fmtDay(x.day)} ${INDEX_DAY[x.quality] || INDEX_DAY.partial}${x.open && x.quality !== "clean" ? ", the app tries again" : ""}.`));
  const gone = Object.values(ix.files).filter((x) => x?.missed?.length).map((x) => `${x.say} is not whole for ${x.missed.map((m) => f.fmtDay(m.day)).join(", ")}: a backtest needs a download for ${x.missed.length === 1 ? "that day" : "those days"}.`);
  return ["Sensex and BankNifty are fetched every trading day from 15:50.", ...say, ...gone, ix.why ? `The last try failed: ${TRY[ix.why] || TRY.other}.` : ""].filter(Boolean).join(" ");
}

export const REC_OFF_ASK = {
  title: "Switch recording off?",
  text: "Market data is then no longer stored on this computer, and no alert tells you about a missed day.\n\n"
    + "A day that was not recorded can later be downloaded from Dhan only in part: the nearest weekly expiry, ten strikes each side of the money.",
  buttons: [["Switch it off", "off", "danger"]],
  cancel: "Keep it on",
};
