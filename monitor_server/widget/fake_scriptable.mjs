// monitor_server/widget/fake_scriptable.mjs — ── FLEET_WIDGET_20261223 ── a stand-in for the Scriptable app: runs ScalpFleet.js in
// node and returns what it drew as a plain tree. Only the parts the widget uses; anything else throws, as on the phone.
import fs from "node:fs";
const AsyncFunction = (async () => {}).constructor;
const SRC = new URL("./ScalpFleet.js", import.meta.url);

const strict = (o, name) => new Proxy(o, {   // a misspelt method or property must fail here, not on the phone
  get(t, k) { if (k in t || typeof k === "symbol" || k === "then" || k === "toJSON") return t[k]; throw new Error(`${name}.${String(k)} is not in Scriptable`); },
  set(t, k, v) { if (!(k in t)) throw new Error(`${name}.${String(k)} is not in Scriptable`); t[k] = v; return true; },
});

function stack(kind) {
  const n = { kind, children: [], vertical: kind === "widget", url: null, size: null, backgroundColor: null, refreshAfterDate: null,
    addAccessoryWidgetBackground: false,                                               // ── FLEET_LOCK_20261225 ──
    padding: null, centered: false, async presentSmall() { n.presented = "small"; },   // ── FLEET_CAR_20261223 ──
    addText(text) { if (typeof text !== "string") throw new Error("addText needs a string, got " + typeof text);
      const t = strict({ kind: "text", text, font: null, textColor: null, lineLimit: 0, minimumScaleFactor: 1,
        middle: false, centerAlignText() { t.middle = true; } }, "WidgetText"); n.children.push(t); return t; },
    addStack() { const s = stack("stack"); n.children.push(s); return s; },
    addSpacer(length = null) { n.children.push({ kind: "spacer", length }); },
    addImage(image) { const i = strict({ kind: "image", image, imageSize: null }, "WidgetImage"); n.children.push(i); return i; },
    layoutVertically() { n.vertical = true; }, centerAlignContent() { n.centered = true; },
    setPadding(...p) { n.padding = p; }, presented: null, async presentLarge() { n.presented = "large"; } };
  return strict(n, kind);
}

/* name: what the script is saved as in Scriptable   ── FLEET_CAR_20261223 ──
   answer: {status, body} | Error; family: null = opened in the app; typed: what is put in the key box (null = Cancel)
   picks: what is tapped in the menu, in order; shortcut: started by Shortcuts or Siri; push: PushWard key   ── FLEET_MAP_CARD_20261224 ── */
export async function run({ answer, family = "small", key = "swt_test", files = {}, now = Date.UTC(2026, 11, 23, 8, 0), typed = null, name = "Scalp Fleet", picks = [], shortcut = false, push = null }) {
  const out = { requests: [], alerts: [], files, chain: { ...(key && { scalp_fleet_key: key }), ...(push && { pushward_key: push }) }, logs: [], widget: null, completed: false,
    output: null, left: picks };
  class FakeDate extends Date { constructor(...a) { if (a.length) super(...a); else super(now); } static now() { return now; } }
  const font = (weight, design) => size => ({ size, weight, design });
  const env = {
    Date: FakeDate,
    FileManager: { local: () => strict({ documentsDirectory: () => "/docs", joinPath: (a, b) => a + "/" + b, fileExists: p => p in files,
      readString: p => files[p], writeString: (p, s) => { files[p] = s; },
      remove: p => { if (!(p in files)) throw new Error("no such file"); delete files[p]; } }, "FileManager") },
    Keychain: strict({ contains: k => k in out.chain, get: k => { if (!(k in out.chain)) throw new Error("no such key"); return out.chain[k]; },
      set: (k, v) => { out.chain[k] = v; }, remove: k => { if (!(k in out.chain)) throw new Error("no such key"); delete out.chain[k]; } }, "Keychain"),
    Request: class { constructor(url) { const r = strict({ url, headers: {}, timeoutInterval: 60, response: null, async loadJSON() {
      out.requests.push({ url, headers: r.headers });
      const a = typeof answer === "function" ? answer(r) : answer;
      if (a instanceof Error) throw a;
      r.response = { statusCode: a.status };
      if (typeof a.body === "string") throw new Error("The data couldn't be read because it isn't in the correct format.");
      return JSON.parse(JSON.stringify(a.body)); },
      method: "GET", body: null, async loadString() {   // ── FLEET_MAP_CARD_20261224 ──
        out.requests.push({ url, headers: r.headers, method: r.method, body: r.body === null ? null : JSON.parse(r.body) });
        const a = answer(r);
        if (a instanceof Error) throw a;
        r.response = { statusCode: a.status };
        return a.body === null ? "" : JSON.stringify(a.body); } }, "Request"); return r; } },
    ListWidget: class { constructor() { return stack("widget"); } },
    Color: class { constructor(hex, alpha = 1) { if (!/^#[0-9A-F]{6}$/i.test(hex)) throw new Error("bad colour " + hex); this.hex = hex; this.alpha = alpha; }
      static dynamic(light, dark) { return { light, dark }; } },   // ── FLEET_CAR_20261223 ──
    Font: strict({ systemFont: font(400), mediumSystemFont: font(500), semiboldSystemFont: font(600), semiboldRoundedSystemFont: font(600, "rounded"),
      boldRoundedSystemFont: font(700, "rounded") }, "Font"),
    Size: class { constructor(w, h) { this.width = w; this.height = h; } },
    Point: class { constructor(x, y) { if (!Number.isFinite(x) || !Number.isFinite(y)) throw new Error("bad point"); this.x = x; this.y = y; } },
    Path: class { constructor() { this.d = ""; } move(p) { this.d += `M${p.x.toFixed(1)} ${p.y.toFixed(1)}`; } addLine(p) { this.d += `L${p.x.toFixed(1)} ${p.y.toFixed(1)}`; }
      closeSubpath() { this.d += "Z"; } },
    DrawContext: class { constructor() { const im = { marks: [] }; let path, fill, stroke, width; const c = strict({ size: null, opaque: true, respectScreenScale: false,
      addPath(p) { path = p.d; }, setFillColor(x) { fill = x; }, setStrokeColor(x) { stroke = x; }, setLineWidth(x) { width = x; },
      fillPath() { im.marks.push({ d: path, fill }); }, strokePath() { im.marks.push({ d: path, stroke, width }); }, getImage: () => im }, "DrawContext"); return c; } },
    Alert: class { constructor() { const a = { title: "", message: "", secure: false, actions: [] }; out.alerts.push(a); return strict(Object.assign(a, { addSecureTextField() { a.secure = true; }, addAction(t) { a.actions.push(t); }, addCancelAction() {},
      addDestructiveAction(t) { a.actions.push(t); }, async presentSheet() { if (shortcut) throw new Error("no menu in a shortcut"); if (!picks.length) throw new Error("the menu was asked too often"); return picks.shift(); },
      async presentAlert() { if (shortcut || family !== null) throw new Error("nobody to ask"); return a.secure && typed === null ? -1 : 0; }, textFieldValue: () => typed }), "Alert"); } },
    URLScheme: { forRunningScript: () => "scriptable:///run/" + encodeURIComponent(name) },
    Script: { name: () => name, setWidget: w => { out.widget = w; }, complete: () => { out.completed = true; }, setShortcutOutput: s => { out.output = s; } },
    config: { runsInWidget: family !== null, runsInApp: family === null && !shortcut, widgetFamily: family },
    console: { log: m => out.logs.push(String(m)) },
  };
  await new AsyncFunction(...Object.keys(env), fs.readFileSync(SRC, "utf8"))(...Object.values(env));
  return out;
}

export function texts(n) { return n.kind === "text" ? [n.text] : n.kind === "stack" || n.kind === "widget" ? n.children.flatMap(texts) : []; }
