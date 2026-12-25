// Variables used by Scriptable.
// These must be at the very top of the file. Do not edit.
// icon-color: deep-purple; icon-glyph: satellite-dish;
// Scalp Fleet: the Fleet Monitor on the iPhone Home Screen, for the Scriptable app.  -- FLEET_WIDGET_20261223 -- (TD-330)
// Read-only. It asks the Fleet Monitor itself, so it works with the Mac off and without Tailscale. It cannot trade.
// First run: open it in Scriptable and paste a "phone widget" key (Fleet Monitor -> a machine -> Support -> Actions).
// The key stays in the iPhone's Keychain, never in this file.
// Saved as "Scalp Fleet Car" the same script draws the car version, for CarPlay's widget page.  -- FLEET_CAR_20261223 -- (TD-331)
// Figures that are old are grey and say from when they are.  -- UI_FLEET_20261225 -- (TD-358)
// On the Lock Screen (rectangular, inline or circular size) it draws a small version in one colour.  -- FLEET_LOCK_20261225 -- (TD-351)
// Saved as "Scalp Fleet Map" it puts the fleet on a card beside Google Maps, on CarPlay's Dashboard.  -- FLEET_MAP_CARD_20261224 -- (TD-332)
const PORTAL = "https://139-59-8-202.sslip.io";
const KEY = "scalp_fleet_key";
// A script cannot see that it is on the car's screen, so its name says so. CarPlay takes the background away and has a light and
// a dark look, so there each colour is a pair: [light, dark].
const CAR = /\bcar\b/i.test(Script.name());
const C = CAR
  ? { bg: ["#FFFFFF", "#120C26"], text: ["#000000", "#FFFFFF"], muted: ["#3F3F4A", "#D5D0E8"], up: ["#0B6B33", "#4ADE80"],
      down: ["#B3132B", "#FF8D9A"], warn: ["#7A4300", "#FBBF24"] }
  : { bg: "#120C26", text: "#FFFFFF", muted: "#AFA9CC", up: "#4ADE80", down: "#FF7B8A", warn: "#FBBF24", rule: "#4A4368" };
const colour = c => (Array.isArray(c) ? Color.dynamic(new Color(c[0]), new Color(c[1])) : new Color(c));
const fm = FileManager.local();
const CACHE = fm.joinPath(fm.documentsDirectory(), "scalp_fleet.json");

const ist = s => new Date((s + 19800) * 1000).toISOString();
const istDay = s => ist(s).slice(0, 10);
const istTime = s => ist(s).slice(11, 16);
const plural = (n, one) => n + " " + one + (n === 1 ? "" : "s");

// The Fleet page's rounding (fleetKit.inr): .50 goes to the even rupee, so both show the same figure.
function round(n) {
  const f = Math.floor(n), d = n - f;
  return d > 0.5 || (d === 0.5 && f % 2 !== 0) ? f + 1 : f;
}
const tone = n => (round(n) > 0 ? C.up : round(n) < 0 ? C.down : C.text);
function rupees(n) {
  const r = round(n);
  return (r > 0 ? "+" : r < 0 ? "\u2212" : "") + "\u20B9" + Math.abs(r).toLocaleString("en-IN");
}

// ---- what to show -------------------------------------------------------------------------------------------------
// From when a machine's figures are, 0 while they are current: a machine that went quiet keeps its figures, grey. The Fleet Monitor
// says it (as_of); one that is not updated yet does not, then it is the last time it was seen before the close.  -- UI_FLEET_20261225 -- (TD-358)
function since(m) {
  if (m.as_of !== undefined) return m.as_of || 0;
  return (m.status === "bad" || m.status === "warn") && m.mtm !== null && m.last_seen && istTime(m.last_seen) < "15:45" ? m.last_seen : 0;
}
function machineRow(m) {
  const late = m.status !== "ok";
  const kite = m.kite === "out" ? "Kite logged out" : m.kite === "off" ? "Kite trading off" : "";
  return { mark: late ? "\u25CB" : "\u25CF", markColor: late || kite ? C.warn : C.up, name: m.label, value: m.mtm,
           sub: late ? m.status_text : kite || (m.open_legs ? plural(m.open_legs, "leg") : ""), warn: late || !!kite, old: !!since(m) };
}
const strategyRow = s => ({ name: s.name, value: s.mtm, sub: s.open_legs ? plural(s.open_legs, "leg") : "", warn: false, old: false });

// One machine: its strategies. Several: the machines, then (large) the strategies of the whole fleet.
function rows(v, family) {
  const d = v.d, grey = r => (v.old ? { ...r, old: true } : r);   // -- UI_FLEET_20261225 --
  const strategies = d.strategies.map(strategyRow).map(grey);
  if (d.machines.length < 2) {
    const trouble = d.machines.map(machineRow).filter(r => r.warn);
    return [...trouble, ...strategies];
  }
  const machines = d.machines.map(machineRow).map(grey);
  return family === "large" ? [...machines, ...strategies] : machines;
}

function view(d, problem, now) {
  if (problem === "key") return { setup: true, hero: "Add the key", line: "Open in Scriptable", foot: "", warn: true };
  if (!d || d.day !== istDay(now)) {
    return { hero: "No figures", line: problem ? "Can't reach the Fleet Monitor" : "Nothing sent today", foot: "", warn: true };
  }
  const t = d.totals, at = istTime(d.now), n = d.attention_count;
  // Old: this answer is a kept one, or every figure in the total is from a machine that went quiet. Then nothing is green or red.
  const from = d.machines.filter(m => m.mtm !== null).map(since), quiet = from.length > 0 && from.every(s => s > 0);   // -- UI_FLEET_20261225 --
  const old = quiet ? istTime(Math.max(...from)) : problem ? at : "";
  return {
    d, old, tone: old ? C.muted : tone(t.mtm), hero: rupees(t.mtm), online: t.online + "/" + t.machines + " online",
    allOnline: t.online === t.machines, line: t.open_legs ? plural(t.open_legs, "open leg") : "Nothing open",
    foot: old ? "Old, as of " + old : n ? n + (n === 1 ? " needs" : " need") + " attention" : "At " + at,
    warn: !!old || n > 0,
  };
}

// ---- drawing ------------------------------------------------------------------------------------------------------
function put(box, text, font, color, lines = 1) {
  const t = box.addText(text);
  t.font = font; t.textColor = colour(color); t.lineLimit = lines; t.minimumScaleFactor = lines === 1 ? 0.6 : 1;
  return t;
}
function line(box) { const s = box.addStack(); s.centerAlignContent(); return s; }

function header(box, v) {
  const h = line(box);
  put(h, "Fleet MTM", Font.semiboldSystemFont(12), C.muted);
  h.addSpacer();
  if (v.online) put(h, v.online, Font.mediumSystemFont(11), v.allOnline ? C.up : C.warn);
}

// The figure is never squeezed: a tight row loses its leg count first, then the end of the name (widths are estimates).
function fit(r, size, width) {
  const left = width - 12 - (r.mark ? size + 3 : 0) - (r.value === null ? 0 : rupees(r.value).length * size * 0.59);
  const need = (name, sub) => name.length * size * 0.52 + (sub ? 5 + sub.length * (size - 2) * 0.52 : 0);
  let { name, sub } = r;
  if (!r.warn && need(name, sub) > left) sub = "";
  while (name.length > 6 && need(name, sub) > left) name = name.replace(/\u2026$/, "").slice(0, -1).trimEnd() + "\u2026";
  return { ...r, name, sub };
}

// The medium size has half the width: there the name stays whole. Figures from one lakh up are short, the words beside the name go when
// they do not fit (the mark still says it), then the name gets smaller; only a very long one is cut.  -- UI_FLEET_20261225 --
function whole(r, size, width) {   // letters are about 0.44 of their height wide, figures 0.55; the spacer in between is at least 6
  const left = width - 6 - (r.mark ? size + 3 : 0) - (r.value === null ? 0 : short(r.value).length * size * 0.55), wide = (t, h) => t.length * h * 0.44;
  const sub = r.sub && wide(r.name, size) + 5 + wide(r.sub, size - 2) <= left ? r.sub : "";
  const nameSize = Math.max(11, Math.min(size, Math.floor(left / wide(r.name, 1)))), most = Math.max(6, Math.floor(left / wide("x", nameSize)));
  return { ...r, sub, nameSize, name: r.name.length > most ? r.name.slice(0, most - 1).trimEnd() + "\u2026" : r.name };
}

function listRow(box, row, size, width, medium) {
  const r = medium ? whole(row, size, width) : fit(row, size, width), s = line(box);
  if (r.mark) { put(s, r.mark, Font.systemFont(size - 4), r.markColor); s.addSpacer(5); }
  put(s, r.name, Font.mediumSystemFont(r.nameSize || size), C.text);
  if (r.sub) { s.addSpacer(5); put(s, r.sub, Font.systemFont(size - 2), r.warn ? C.warn : C.muted); }
  s.addSpacer(6);
  s.addSpacer();
  if (r.value !== null) put(s, medium ? short(r.value) : rupees(r.value), Font.semiboldRoundedSystemFont(size), r.old ? C.muted : tone(r.value));
}

function list(box, all, room, size, gap, width, medium) {
  const shown = all.length > room ? all.slice(0, room - 1) : all;
  shown.forEach((r, i) => { if (i) box.addSpacer(gap); listRow(box, r, size, width, medium); });
  if (all.length > shown.length) {
    box.addSpacer(gap);
    put(box, "+" + (all.length - shown.length) + " more", Font.systemFont(size - 2), C.muted);
  }
}

// The day's line, 09:15 to 15:45, with a rule at zero.
function chart(points, w, h, old) {
  const p = points.filter(([m]) => m >= 555 && m <= 945);
  if (p.length < 2) return null;
  const v = p.map(q => q[1]), hi = Math.max(0, ...v), lo = Math.min(0, ...v), span = hi - lo || 1;
  const x = m => ((m - 555) / 390) * w, y = q => 3 + ((hi - q) / span) * (h - 6);
  const ink = old ? C.muted : tone(v[v.length - 1]);   // -- UI_FLEET_20261225 --
  const c = new DrawContext();
  c.size = new Size(w, h); c.opaque = false; c.respectScreenScale = true;
  const zero = new Path();
  zero.move(new Point(0, y(0))); zero.addLine(new Point(w, y(0)));
  const edge = p.map(([m, q]) => new Point(x(m), y(q)));
  const area = new Path();
  area.move(new Point(edge[0].x, y(0)));
  edge.forEach(q => area.addLine(q));
  area.addLine(new Point(edge[edge.length - 1].x, y(0))); area.closeSubpath();
  c.addPath(area); c.setFillColor(new Color(ink, 0.18)); c.fillPath();
  c.addPath(zero); c.setStrokeColor(new Color(C.rule)); c.setLineWidth(1); c.strokePath();
  const day = new Path();
  day.move(edge[0]); edge.slice(1).forEach(q => day.addLine(q));
  c.addPath(day); c.setStrokeColor(new Color(ink)); c.setLineWidth(2); c.strokePath();
  return c.getImage();
}

function summary(box, v) {
  header(box, v);
  box.addSpacer();
  put(box, v.hero, Font.boldRoundedSystemFont(v.hero.length > 8 ? 22 : 27), v.tone || C.text);
  box.addSpacer(3);
  put(box, v.line, Font.mediumSystemFont(14), C.text);
  box.addSpacer();
  if (v.foot) put(box, v.foot, Font.systemFont(12), v.warn ? C.warn : C.muted);
}

function large(w, v) {
  const d = v.d, t = d.totals;
  header(w, v);
  w.addSpacer(4);
  const top = line(w);
  put(top, v.hero, Font.boldRoundedSystemFont(32), v.tone);
  top.addSpacer();
  put(top, v.line, Font.mediumSystemFont(14), C.text);
  w.addSpacer(3);
  const split = [];
  if (t.realised !== null && t.unrealised !== null) split.push("Closed " + rupees(t.realised), "Open " + rupees(t.unrealised));
  if (d.series.length) {
    const down = Math.max(t.mtm, ...d.series.map(q => q[1])) - t.mtm;
    if (round(down) > 0) split.push("From high " + rupees(-down));
  }
  if (split.length) put(w, split.join("  \u00B7  "), Font.systemFont(11), C.muted);
  w.addSpacer(8);
  const img = chart(d.series, 306, 64, v.old);
  if (img) { const i = w.addImage(img); i.imageSize = new Size(306, 64); w.addSpacer(8); }
  const calls = d.attention.slice(0, 2);
  list(w, rows(v, "large"), 7 - calls.length + (img ? 0 : 3), 14, 5, 306);
  w.addSpacer();
  for (const a of calls) {
    put(w, "! " + a.machine + ": " + a.text, Font.systemFont(12), C.warn);
    w.addSpacer(3);
  }
  const more = d.attention_count - calls.length;          // the two above say themselves that they need attention
  put(w, v.old ? v.foot : (more > 0 ? more + " more to look at  \u00B7  " : "") + "At " + istTime(d.now), Font.systemFont(12),
      v.old || more > 0 ? C.warn : C.muted);
}

// ---- the car version: small size only, read in a glance. Few words, each as large as its line allows, lakhs from one lakh up, and
// figures that are no longer coming in lose their green or red.  -- FLEET_CAR_20261223 --
const short = n => Math.abs(round(n)) < 100000 ? rupees(n) : (n > 0 ? "+" : "\u2212") + "\u20B9" + (Math.abs(n) / 100000).toFixed(2) + "L";
const big = (text, most, wide = 0.52) => Math.min(most, Math.floor(138 / (text.length * wide)));   // 138 across; wide: letter width by size
function car(w, v) {
  const h = line(w), at = v.d ? istTime(v.d.now) : "", calls = v.d ? v.d.attention_count : 0;
  put(h, "Fleet MTM", Font.semiboldSystemFont(14), C.muted);
  h.addSpacer();
  if (v.d && !v.old) put(h, at, Font.semiboldSystemFont(14), C.text);
  w.addSpacer();
  const hero = v.d ? short(v.d.totals.mtm) : v.hero;
  put(w, hero, Font.boldRoundedSystemFont(big(hero, 40, 0.6)), v.tone || C.text);
  w.addSpacer(2);
  if (v.d) put(w, v.line, Font.semiboldSystemFont(big(v.line, 18)), C.text); else put(w, v.line, Font.semiboldSystemFont(15), C.text, 2);
  w.addSpacer();
  const foot = v.old ? "Old, from " + v.old : calls ? v.foot : v.online;
  if (foot) put(w, foot, Font.semiboldSystemFont(big(foot, 15)), v.warn || !v.allOnline ? C.warn : C.muted);
}

// ---- the Lock Screen: three small sizes that iOS draws in one colour. So the plus or minus sign carries the direction, and nothing
// is said by green, red or amber alone.  -- FLEET_LOCK_20261225 -- (TD-351)
const tiny = n => {
  const a = Math.abs(round(n));
  if (a < 1000) return rupees(n).replace("\u20B9", "");
  return (n > 0 ? "+" : "\u2212") + (a < 100000 ? (a / 1000).toFixed(1) + "K" : (a / 100000).toFixed(2) + "L");
};
function lock(w, v, family) {
  const at = v.d ? istTime(v.d.now) : "", calls = v.d ? v.d.attention_count : 0;
  const hero = v.d ? short(v.d.totals.mtm) : v.hero;
  if (family === "accessoryInline") {                       // one line beside the date
    w.setPadding(0, 0, 0, 0);
    put(w, v.d ? "Fleet " + hero + " \u00B7 " + (v.old ? "old, " + v.old : at) : "Fleet: " + v.hero, Font.semiboldSystemFont(14), C.text);
  } else if (family === "accessoryCircular") {              // the small round one
    w.setPadding(4, 4, 4, 4); w.addAccessoryWidgetBackground = true;
    put(w, v.d ? tiny(v.d.totals.mtm) : "Fleet", Font.boldRoundedSystemFont(15), C.text).centerAlignText();
    put(w, v.d ? (v.old ? "old" : at) : v.setup ? "no key" : "none", Font.semiboldSystemFont(10), C.text).centerAlignText();
  } else {                                                  // rectangular: the one to use
    w.setPadding(0, 0, 0, 0);
    const h = line(w);
    put(h, "Fleet MTM", Font.semiboldSystemFont(12), C.muted);
    h.addSpacer();
    if (v.d && !v.old) put(h, at, Font.semiboldSystemFont(12), C.text);
    put(w, hero, Font.boldRoundedSystemFont(v.d ? 24 : 17), C.text);
    const foot = !v.d ? v.line : v.old ? "Old, from " + v.old : calls ? v.foot : v.line + " \u00B7 " + v.online;
    put(w, foot, Font.semiboldSystemFont(12), C.text, v.d ? 1 : 2);
  }
}

function draw(v, family, now) {
  const w = new ListWidget();
  const locked = /^accessory/.test(family);                 // -- FLEET_LOCK_20261225 --
  if (!locked) w.backgroundColor = colour(C.bg);
  if (locked) lock(w, v, family); else if (CAR) w.setPadding(10, 10, 10, 10); else w.setPadding(14, 16, 14, 16);
  w.url = v.setup ? URLScheme.forRunningScript() : PORTAL + "/";
  const hm = istTime(now), day = new Date((now + 19800) * 1000).getUTCDay();
  const open = day > 0 && day < 6 && hm >= "09:00" && hm < "15:50";
  w.refreshAfterDate = new Date((now + (open ? 5 : 30) * 60) * 1000);
  if (locked) return w;
  if (CAR) car(w, v);
  else if (!v.d || family === "small") summary(w, v);
  else if (family === "medium") {
    const both = w.addStack();
    const left = both.addStack(); left.layoutVertically(); left.size = new Size(130, 0);
    summary(left, v);
    both.addSpacer(16);
    const right = both.addStack(); right.layoutVertically();
    right.addSpacer();
    const r = rows(v, "medium");
    if (r.length) list(right, r, 5, 13, 7, 160, true); else put(right, "No trades today", Font.systemFont(13), C.muted);
    right.addSpacer();
  } else large(w, v);
  return w;
}

// ---- the map card: a Live Activity, the only thing CarPlay shows beside a map. Scriptable cannot make one, so the free PushWard app
// does: the fleet's MTM, open legs, machines online and the time go through its server, no name, strategy or leg. It starts only when
// asked for. While it is on, each refresh of a Scalp Fleet widget sends the new figures.  -- FLEET_MAP_CARD_20261224 -- (TD-332)
const MAP = /\bmap\b/i.test(Script.name());
const PUSHWARD = "https://api.pushward.app/activities";
const PUSH_KEY = "pushward_key";
const CARD = fm.joinPath(fm.documentsDirectory(), "scalp_fleet_map.json");      // {look, until, sent}: the card that is on
const SLUG = { tiles: "scalp-fleet", big: "scalp-fleet-big" };
const ON_FOR = 3 * 3600, GAP = 9 * 60, GONE_AFTER = 45 * 60;                    // the free plan has 250 updates a month

class Problem extends Error {}

function cardContent(d, look) {
  const t = d.totals, n = d.attention_count, at = istTime(d.now), all = t.online === t.machines;
  const ink = round(t.mtm) > 0 ? "#7CF29A" : round(t.mtm) < 0 ? "#FFA8A0" : "#FFFFFF", calm = "#FFFFFF", warn = "#FBBF24";
  const common = { icon: "chart.line.uptrend.xyaxis", accent_color: ink, background_color: "#120C26" };
  if (look === "big") {
    return { template: "code", code: short(t.mtm), text_color: ink, ...common,
             subtitle: [plural(t.open_legs, "leg"), n ? plural(n, "alert") : t.online + "/" + t.machines + " on", at].join(" \u00B7 ") };
  }
  const tile = (label, value, color) => ({ label, value, color });
  return { template: "board", state: "At " + at, text_color: calm, ...common, tiles: [
    tile("P&L", short(t.mtm), ink), tile("Legs", String(t.open_legs), calm),
    n ? tile("Alerts", String(n), warn) : tile("On", t.online + "/" + t.machines, all ? calm : warn), tile("At", at, calm)] };
}

async function pushward(method, path, body) {
  const r = new Request(PUSHWARD + path);
  r.method = method;
  r.timeoutInterval = 10;
  r.headers = { Authorization: "Bearer " + Keychain.get(PUSH_KEY),
                "Content-Type": method === "PATCH" ? "application/merge-patch+json" : "application/json" };
  if (body) r.body = JSON.stringify(body);
  let text;
  try { text = await r.loadString(); } catch (e) { throw new Problem("No answer from PushWard. Check the internet."); }
  const code = r.response.statusCode;
  let answer = {};
  try { answer = JSON.parse(text); } catch (e) { /* a removed card has no text */ }
  if (code >= 200 && code < 300) return answer;
  if (code === 404) return null;                                                // no such card
  if (code === 401) { Keychain.remove(PUSH_KEY); throw new Problem("PushWard did not accept the key. Open Scalp Fleet Map in Scriptable and paste it again."); }
  if (code === 429 && answer.code === "quota.exceeded") throw new Problem("This month's free PushWard updates are used up.");
  throw new Problem("PushWard answered " + code + (answer.detail ? ": " + answer.detail : "") + ".");
}

function cardOn(now) {
  try { const c = JSON.parse(fm.readString(CARD)); return SLUG[c.look] && c.until > now ? c : null; } catch (e) { return null; }
}
const keepCard = c => fm.writeString(CARD, JSON.stringify(c));

async function sendCard(d, look, sound) {
  const path = "/" + SLUG[look], body = { state: "ongoing", content: cardContent(d, look) };
  if (sound) body.sound = "ding";                                               // a change with a sound is not held back
  if (await pushward("PATCH", path, body)) return;
  // A card that gets no new figures for 45 minutes takes itself away: an old P&L must not stay beside the map.
  await pushward("POST", "", { slug: SLUG[look], name: "Fleet", priority: 10, stale_ttl: GONE_AFTER, ended_ttl: 3600, dismissal_ttl: 0 });
  delete body.sound;
  if (!(await pushward("PATCH", path, body))) throw new Problem("PushWard did not make the card. Try again.");
}

// Asked for: by the menu, a shortcut or Siri. Says what happened.
async function showCard(got, now, look) {
  if (!Keychain.contains(PUSH_KEY)) throw new Problem("Open Scalp Fleet Map in Scriptable once and paste the PushWard key.");
  if (got.problem === "key") throw new Problem("Open Scalp Fleet in Scriptable and paste the phone widget key.");
  if (got.problem) throw new Problem("Can't reach the Fleet Monitor. The card was not changed.");
  const was = cardOn(now);
  look = look || (was ? was.look : "tiles");
  const change = !!was && was.look === look;
  if (was && !change) await pushward("DELETE", "/" + SLUG[was.look]);
  await sendCard(got.d, look, change);
  keepCard({ look, until: now + ON_FOR, sent: now });
  const a = (await pushward("GET", "/" + SLUG[look])) || {};
  const figures = short(got.d.totals.mtm) + " at " + istTime(got.d.now);
  if (a.devices_targeted === 0) return figures + " sent, but PushWard does not see this iPhone. Open PushWard once and allow notifications.";
  if (change && a.devices_started === 0) return figures + " sent, but this iPhone has not told PushWard that the card is up. Open PushWard once, then try again.";
  return figures + " sent to the card.";
}

async function removeCard() {
  for (const look in SLUG) await pushward("DELETE", "/" + SLUG[look]);
  if (fm.fileExists(CARD)) fm.remove(CARD);
}

// A widget has just fetched the figures: pass them on if the card is on. Whatever goes wrong here, the widget still draws.
async function followCard(got, now) {
  try {
    const c = cardOn(now);
    if (!c || got.problem || !got.d || now - c.sent < GAP || !Keychain.contains(PUSH_KEY)) return;
    keepCard({ ...c, sent: now });                                              // first, so a second widget does not send it again
    await sendCard(got.d, c.look, false);
  } catch (e) { console.log("Scalp Fleet card: " + e.message); }
}

async function askForPushKey() {
  const a = new Alert();
  a.title = "PushWard key";
  a.message = "In the PushWard app open Settings and copy the integration key (it starts with hlk_). It stays in this iPhone's Keychain.";
  a.addSecureTextField("hlk_\u2026", "");
  a.addAction("Save");
  a.addCancelAction("Cancel");
  if ((await a.presentAlert()) !== 0) return false;
  const key = a.textFieldValue(0).trim();
  if (!/^hlk_\S+$/.test(key)) {
    const no = new Alert();
    no.title = "Not a PushWard key"; no.message = "It starts with hlk_. Nothing was saved."; no.addAction("OK");
    await no.presentAlert();
    return false;
  }
  Keychain.set(PUSH_KEY, key);
  return true;
}

async function cardMenu(got) {
  let note = "";
  for (;;) {
    if (!Keychain.contains(PUSH_KEY) && !(await askForPushKey())) return;
    const now = Date.now() / 1000, on = cardOn(now), other = on && on.look === "big" ? "tiles" : "big";
    const m = new Alert();
    m.title = "Fleet card beside the map";
    m.message = [note, on ? "The card is on until " + istTime(on.until) + ". Widget refreshes keep it up to date." : "The card is off."].filter(Boolean).join("\n\n");
    m.addAction(on ? "Update the card now" : "Show the card");
    m.addAction(other === "big" ? "Show it with a big figure" : "Show it with tiles");
    m.addDestructiveAction("Remove the card");
    m.addCancelAction("Close");
    const pick = await m.presentSheet();
    if (pick === -1) return;
    try {
      if (pick === 2) { await removeCard(); note = "The card is gone."; continue; }
      got = await load();
      note = await showCard(got, Date.now() / 1000, pick === 1 ? other : null);
    } catch (e) {
      if (!(e instanceof Problem)) throw e;
      note = e.message;
    }
  }
}

// ---- the figures --------------------------------------------------------------------------------------------------
async function ask(key) {
  const r = new Request(PORTAL + "/api/v1/widget");
  r.headers = { Authorization: "Bearer " + key };
  r.timeoutInterval = 10;
  const d = await r.loadJSON();
  if (r.response.statusCode === 401) return { problem: "key" };
  if (r.response.statusCode !== 200 || !d.ok || !d.totals) throw new Error("HTTP " + r.response.statusCode);
  return { d };
}

async function load() {
  try {
    if (!Keychain.contains(KEY)) return { problem: "key" };
    const got = await ask(Keychain.get(KEY));
    if (got.d) fm.writeString(CACHE, JSON.stringify(got.d));
    return got;
  } catch (e) {
    console.log("Scalp Fleet: " + e);
    let d = null;
    try { if (fm.fileExists(CACHE)) d = JSON.parse(fm.readString(CACHE)); } catch (_) {}
    return { d, problem: "offline" };
  }
}

async function askForKey() {
  const a = new Alert();
  a.title = "Scalp Fleet key";
  a.message = "On the Fleet Monitor open a machine, Support, Actions. Make a token with Can = phone widget, then paste it here.";
  a.addSecureTextField("swt_\u2026", "");
  a.addAction("Save");
  a.addCancelAction("Cancel");
  if ((await a.presentAlert()) !== 0) return false;
  const key = a.textFieldValue(0).trim();
  if (!key.startsWith("swt_")) {          // a support token can change settings: it must not end up on a phone
    const no = new Alert();
    no.title = "Not a phone widget key"; no.message = "It starts with swt_. Nothing was saved."; no.addAction("OK");
    await no.presentAlert();
    return false;
  }
  Keychain.set(KEY, key);
  return true;
}

const byShortcut = MAP && !config.runsInWidget && !config.runsInApp;             // Shortcuts, Siri or a CarPlay automation: nobody to ask
let got = await load();
if (!config.runsInWidget && !byShortcut && got.problem === "key" && (await askForKey())) got = await load();
const now = Date.now() / 1000;
if (byShortcut) {
  let said;
  try { said = await showCard(got, now); } catch (e) { if (!(e instanceof Problem)) throw e; said = e.message; }
  Script.setShortcutOutput(said);
} else if (MAP && !config.runsInWidget) await cardMenu(got);
else {
  const family = config.widgetFamily || "large";
  const widget = draw(view(got.d, got.problem, now), family, now);
  Script.setWidget(widget);
  if (config.runsInWidget) await followCard(got, now);
  else await (CAR ? widget.presentSmall() : widget.presentLarge());
}
Script.complete();
