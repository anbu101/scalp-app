// REC_SWITCH_20261226 (TD-369) — the words of the recording check on Backtest → Backfill. TC-REC-0199 … 0201
// Run: node frontend/scripts/test_recorder_text.mjs
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const load = (p) => import(`data:text/javascript;base64,${readFileSync(join(SRC, p)).toString("base64")}`);
const V = await load("pages/backtest/recorderText.js");
const K = await load("components/kit/format.js");
const NOW = Date.UTC(2026, 11, 16, 5, 30);   // Wed 16 Dec 2026, 11:00 India time
const F = { fmtDay: (v) => K.fmtDay(v, { now: NOW }), fmtTime: K.fmtTime, fmtWhen: (v) => K.fmtWhen(v, { now: NOW }) };
const at = (h, m) => Date.UTC(2026, 11, 16, h, m) / 1000 - 19800;
let pass = 0, fail = 0;
const tc = (id, name, fn) => { try { fn(); pass++; console.log(`  ✓ ${id} ${name}`); } catch (e) { fail++; console.log(`  ✗ ${id} ${name}: ${e.message}`); } };
const eq = (a, b) => { if (JSON.stringify(a) !== JSON.stringify(b)) throw new Error(`${JSON.stringify(a)} ≠ ${JSON.stringify(b)}`); };
const ok = (v, m) => { if (!v) throw new Error(m || "not true"); };
const H = (o) => ({ on: true, admin: true, switch: "default", state: "ok", missed: [], alert: null, days_back: 14, ...o });

tc("TC-REC-0199", "while it records, the line says when today's candles were last stored", () => {
  eq(V.recLine(H({ code: "live", at: at(10, 45) }), F), "Recording. Today's candles were last stored at 10:45; the next ones follow within 30 minutes.");
  eq(V.recTone(H({ code: "live" })), "good");
  eq(V.recLine(H({ state: "ok", code: "day_whole", day: "2026-12-15" }), F), "Recording is on. Tue 15 Dec is recorded whole.");
  eq(V.recLine(H({ state: "ok", code: "day_whole", day: "2026-12-15", note: "login" }), F),
    "Recording is on. Tue 15 Dec is recorded whole. Zerodha is not logged in now: log in before 09:45 on the next trading day.");
  eq(V.recLine(H({ state: "wait", code: "before_first" }), F), "Recording is on. Today's first candles are stored at 09:45.");
  eq(V.recLine(H({ state: "wait", code: "first" }), F), "Recording is on. Nothing is stored yet; the first look runs within a minute.");
  eq(V.recLine(H({ state: "wait", code: "closing" }), F), "The market has closed. Today's last candles are being stored.");
  eq(V.recLine(H({ state: "wait", code: "catching_up", day: "2026-12-15" }), F), "Recording is on. Tue 15 Dec is being fetched now.");
});
tc("TC-REC-0199", "when it does not record, the line gives the reason and what to do", () => {
  eq(V.recLine(H({ state: "trouble", code: "error", why: "login" }), F),
    "Not recording: there is no Zerodha login. Nothing is stored for today yet. Log in to Zerodha on Connections; the app then stores the day by itself.");
  eq(V.recLine(H({ state: "trouble", code: "error", why: "offline", at: at(10, 15) }), F),
    "Not recording: Zerodha could not be reached. Today's candles were last stored at 10:15. The app tries again within 10 minutes.");
  eq(V.recLine(H({ state: "trouble", code: "live_stale", at: at(9, 45) }), F), "Not recording: nothing was stored since 09:45.");
  eq(V.recLine(H({ state: "trouble", code: "nothing_today" }), F), "Not recording: nothing is stored for today yet.");
  eq(V.recLine(H({ state: "trouble", code: "day_open", day: "2026-12-15", why: "other" }), F), "Tue 15 Dec is not recorded: the last try failed. The app tries again within 10 minutes.");
  eq(V.recLine(H({ state: "trouble", code: "day_part", day: "2026-12-15", why: "partial" }), F), "Tue 15 Dec was recorded only in part.");
  eq(V.recLine(H({ state: "trouble", code: "day_part", day: "2026-12-15", why: "lost" }), F), "Tue 15 Dec was not recorded.");
  eq(V.recTone(H({ state: "trouble" })), "warn");
  ok(!/[{}_]|null|undefined/.test(["error", "live_stale", "day_open", "day_part", "live", "day_whole", "x"].map((c) => V.recLine(H({ code: c }), F)).join(" ")), "code on the screen");
});
tc("TC-REC-0200", "switched off: the line says what that means, and who decides", () => {
  eq(V.recLine(H({ on: false, state: "off", code: "off", switch: "setting" }), F), "Recording is off. No market data is stored on this computer and no alert is sent.");
  eq(V.recLine(H({ on: false, state: "off", code: "off", switch: "default", supervised: true }), F), "Recording is off, as on every server until it is switched on.");
  eq(V.recLine(H({ on: false, state: "off", code: "off", switch: "install" }), F), "Recording is off. This install sets it itself, so the switch here cannot change it.");
  eq([V.recCanSwitch(H({ switch: "setting" })), V.recCanSwitch(H({ switch: "default" })), V.recCanSwitch(H({ switch: "install" })), V.recCanSwitch(H({ code: "no_licence" })), V.recCanSwitch(null)],
    [true, true, false, false, false]);
  eq(V.recTone(H({ state: "off" })), "off");
  ok(V.REC_OFF_ASK.title === "Switch recording off?" && /only in part/.test(V.REC_OFF_ASK.text) && V.REC_OFF_ASK.buttons[0][0] === "Switch it off" && V.REC_OFF_ASK.cancel === "Keep it on");
});
tc("TC-REC-0201", "missed days are named with what happened, and whether the Telegram message went out", () => {
  const m = [{ day: "2026-12-14", why: "partial" }, { day: "2026-12-15", why: "open" }];
  eq(V.recMissed(H({ missed: m }), F), "Not recorded whole in the last 14 days: Mon 14 Dec (only in part), Tue 15 Dec (not recorded).");
  eq(V.recAlert(H({ missed: m }), F), "A Telegram message goes to you once the app has tried and failed.");
  eq(V.recAlert(H({ missed: m, alert: { at: at(8, 30), sent: true } }), F), "A Telegram message was sent to you (08:30).");
  eq(V.recAlert(H({ missed: m, alert: { at: at(8, 30), sent: false } }), F), "A Telegram message could not be sent: no Telegram chat on Connections has Personal Alerts ticked.");
  eq([V.recMissed(H({}), F), V.recAlert(H({}), F), V.recMissed(H({ on: false, missed: m }), F), V.recMissed(null, F)], ["", "", "", ""]);
});
// ── INDEX_RECORDER_20261229 ── (TD-423)
tc("TC-REC-0253", "Sensex and BankNifty: the last evening of each in words, and why the last try failed", () => {
  const x = (say, day, quality, open = false) => ({ say, day, quality, open });
  eq(V.recIndexLine({ why: null, files: { SENSEX: x("Sensex", "2026-12-15", "clean"), BANKNIFTY: x("BankNifty", "2026-12-15", "partial", true) } }, F),
    "Sensex and BankNifty are fetched every trading day from 15:50. Sensex: Tue 15 Dec is recorded whole. BankNifty: Tue 15 Dec is recorded only in part, the app tries again.");
  eq(V.recIndexLine({ why: "login", files: { SENSEX: x("Sensex", null, null), BANKNIFTY: x("BankNifty", "2026-12-15", "lost") } }, F),
    "Sensex and BankNifty are fetched every trading day from 15:50. Sensex: nothing is recorded yet. BankNifty: Tue 15 Dec is not recorded. The last try failed: there is no Zerodha login.");
  eq(V.recIndexLine({ why: null, files: { SENSEX: { ...x("Sensex", "2026-12-18", "clean"), missed: [{ day: "2026-12-17", why: "partial" }] }, BANKNIFTY: { ...x("BankNifty", "2026-12-18", "clean"), missed: [] } } }, F),
    "Sensex and BankNifty are fetched every trading day from 15:50. Sensex: 18 Dec is recorded whole. BankNifty: 18 Dec is recorded whole. Sensex is not whole for 17 Dec: a backtest needs a download for that day.");
  eq([V.recIndexLine(null, F), V.recIndexLine(undefined, F), V.recIndexLine({}, F)], ["", "", ""]);
});
console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
