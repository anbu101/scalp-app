// frontend/src/context/alertRules.js — ── UI_SAY_IT_20261225 ── (TD-356)
// The rules of the bell and its pop-ups: what is new and pops up, what only goes into the bell (today's alerts after a
// reload), what stays read, and how many pop-ups stand at once.
// Plain JS without imports: frontend/scripts/test_alert_rules.mjs runs it in node.

export const indiaDay = (ms) => Math.floor((ms + 330 * 60000) / 86400000);

/* ── the feed ── start = one run of the app (its alert numbers begin at 1 again), level = whose words it sends */
export const START = { start: null, level: null, cursor: -1 };

/** One answer of /api/app/events: the next question, whether to ask at once, what pops up, what goes into the bell quietly. */
export function nextStep(state, data) {
  const same = { state, again: false, pop: [], quiet: [], rebuild: false };
  if (!data || typeof data !== "object") return same;
  const start = data.start_id || "", level = data.level || "";
  // the app was started again while this page stayed open: read its alerts from the first one, or those since the start are lost
  if (state.start !== null && start !== state.start) return { ...same, state: { start, level, cursor: 0 }, again: true };
  // another licence, other words: the list is built again, quietly
  if (state.level !== null && level !== state.level) return { ...same, state: { start, level, cursor: -1 }, again: true };
  return {
    state: { start, level, cursor: typeof data.latest_id === "number" ? data.latest_id : state.cursor },
    again: false, rebuild: state.cursor < 0,
    pop: Array.isArray(data.events) ? data.events : [], quiet: Array.isArray(data.earlier) ? data.earlier : [],
  };
}

/* ── the list ── an entry: { id, start, ids: its numbers in the feed, ts, kind, title, message, raw, read, … } */
const LOGIN = ["signed_out", "signed_in"];   // the page notices these itself (health), the app reports them a little later
function twinOf(list, n) {
  if (LOGIN.includes(n.kind)) {
    const last = list.find((o) => LOGIN.includes(o.kind));
    return last && last.kind === n.kind && Math.abs(last.ts - n.ts) < 600000 ? last : undefined;
  }
  return list.find((o) => o.title === n.title && o.message === n.message && (o.mode === n.mode || !o.mode || !n.mode) && Math.abs(o.ts - n.ts) < 10000);
}
const newestFirst = (a, b) => b.ts - a.ts || Math.max(0, ...b.ids) - Math.max(0, ...a.ids);

/** Newest first; every alert once; the same sentence twice within ten seconds is one line. */
export function addAlerts(list, more, max = 100) {
  let out = [...list];
  for (const n of more) {
    if (out.some((o) => o.id === n.id || (o.start === n.start && n.ids.length && n.ids.every((i) => o.ids.includes(i))))) continue;
    const twin = twinOf(out, n);
    if (twin) {
      const raw = n.raw && !(twin.raw || "").includes(n.raw) ? [twin.raw, n.raw].filter(Boolean).join("\n") : twin.raw;
      out = out.map((o) => (o === twin ? { ...o, start: n.ids.length ? n.start : o.start, ids: [...o.ids, ...n.ids], raw, mode: o.mode || n.mode } : o));
    } else out.push(n);
    out.sort(newestFirst);
  }
  return out.slice(0, max);
}

/** The list is about today. An unread alert of last night stays until it is read. */
export const keepToday = (list, now) => list.filter((n) => !n.read || indiaDay(n.ts) >= indiaDay(now));

/* ── read and cleared, kept in this browser over a reload ── */
export function readSeen(text, start) {
  try {
    const s = JSON.parse(text);
    if (s && s.start === start) return { start, read: Array.isArray(s.read) ? s.read : [], cleared: Number(s.cleared) || 0 };
  } catch { /* nothing kept, or not readable */ }
  return { start, read: [], cleared: 0 };
}
export const seenOf = (list, start, cleared) => ({ start, read: list.filter((n) => n.read && n.start === start).flatMap((n) => n.ids), cleared });
export const mergeSeen = (a, b) => ({ start: a.start, read: [...new Set([...a.read, ...b.read])].sort((x, y) => x - y).slice(-500), cleared: Math.max(a.cleared, b.cleared) });

/* ── pop-ups ── */
export const OPEN_BELL = "scalp:open-bell";   // window event: "2 more in the bell" was pressed; the bell opens and answers with preventDefault
/** The newest `max`; the older ones fold into one line. Those that also stand in the bell fold first: the answer to a press must not go unseen. */
export function foldPopUps(list, max) {
  const order = [...list.filter((t) => t.inBell), ...list.filter((t) => !t.inBell)];
  const hide = new Set(order.slice(0, Math.max(0, list.length - max)));
  return { shown: list.filter((t) => !hide.has(t)), hidden: list.filter((t) => hide.has(t)) };
}
export const foldText = (hidden) => `${hidden.length} more${hidden.length && hidden.every((t) => t.inBell) ? " in the bell" : ""}`;
