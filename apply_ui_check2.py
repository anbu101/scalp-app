#!/usr/bin/env python3
# apply_ui_check2.py — fence UI_CHECK2_20261228 (TD-397; DEF-374 to DEF-378)
# 28 Dec 2026: what a real browser showed of UI_CHECK_20261228 before its release:
#   the bottom line keeps the app version longer: "at Zerodha" leaves first (at 1100 px with two brokers it stands there again, unless a computer's
#   name needs the room), and that name never shrinks to nothing · on a phone Today, Week and Month stand on one line, with room for a finger and clear of Stop · the Live and Paper buttons show the
#   chosen week or month · a page opened in a tab behind others also hears of an update.
# Pages only. New browser suite frontend/uitest/test_ui_check.py (TC-UICHK-0030 to 0039); five browser suites know the new names and the phone's
# two lines. They need a build and Chrome, so this script runs the page tests that need neither.
# Run: python3 apply_ui_check2.py   Undo: --rollback   Flags: --repo PATH, --skip-tests, --force
import os, shutil, signal, subprocess, sys, tempfile
FENCE = "UI_CHECK2_20261228"
PARENTS = {
 'frontend/src/components/StatusBar.jsx': 'UI_CHECK_20261228',
 'frontend/src/components/calm/CalmHero.jsx': 'UI_CHECK_20261228',
 'frontend/src/components/ReloadNotice.jsx': 'UI_CHECK_20261228',
 'frontend/scripts/test_ui_check.mjs': 'UI_CHECK_20261228',
 'frontend/uitest/test_ui_calm.py': 'UI_CHECK_20261228',
}
BUILD = {"backend/": "desktop/src-tauri/backend/", "frontend/": "desktop/src-tauri/frontend/"}
args = sys.argv[1:]
USAGE = "usage: python3 apply_ui_check2.py [--rollback] [--skip-tests] [--force] [--repo PATH]"
if "-h" in args or "--help" in args: print(USAGE); sys.exit(0)
_known = {"--rollback", "--skip-tests", "--force", "--repo"}
_bad = [a for i, a in enumerate(args) if a not in _known and not (i > 0 and args[i - 1] == "--repo")]
if _bad or (args and args[-1] == "--repo"):
    print("x unknown or incomplete argument: " + " ".join(_bad or ["--repo"]) + " (nothing was changed)"); print(USAGE); sys.exit(2)
repo = os.path.abspath(args[args.index("--repo") + 1]) if "--repo" in args else os.getcwd()
def die(m): print("x " + m); sys.exit(1)
if not os.path.isdir(os.path.join(repo, "backend", "app")): die("not the scalp-app repo")
TESTS = ['frontend/scripts/test_ui_check.mjs']
EDITS = {
 'frontend/src/components/StatusBar.jsx': [('  // ── UI_FIT_20261225 ── (TD-357) one line in every window. What goes when it is too narrow, in this order: 1 "IST" · 2 the app version (it is\n  // also under Settings) · 3 the time to the close and "at Zerodha" · 4 the clock · 5 a broker that is signed in · 6 Closed and Open, today\'s total stays.\n', '  // ── UI_FIT_20261225 ── (TD-357) one line in every window. What goes when it is too narrow, in this order: 1 "IST" · 2 "at Zerodha", LIVE stays\n  // (── UI_CHECK2_20261228 ── DEF-374: with two brokers it pushed the version out at 1100 px; there it now leaves only beside a computer\'s name) · 3 the app version (it is also under Settings) · 4 the time to\n  // the close · 5 the clock · 6 a broker that is signed in · 7 Closed and Open, today\'s total stays.\n'), ('  const step = useFit(bar, 0, 6, [window.innerWidth, ...parts.map((p) => p.word), licence, appVersion, computer, atBroker(health), mktLabel].join("|"));\n', '  const step = useFit(bar, 0, 7, [window.innerWidth, ...parts.map((p) => p.word), licence, appVersion, computer, atBroker(health), mktLabel].join("|"));\n'), ('      {parts.filter((p, i) => i === 0 || step < 5 || p.tone !== "good").map((p) => <Seg key={p.word} dot color={TONE[p.tone]} value={p.word} />)}\n', '      {parts.filter((p, i) => i === 0 || step < 6 || p.tone !== "good").map((p) => <Seg key={p.word} dot color={TONE[p.tone]} value={p.word} />)}\n'), ('      {computer && <span data-testid="computer-name" title={computer} style={{ padding: "0 12px", maxWidth: 200, minWidth: 0, flexShrink: step < 5 ? 0 : 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",\n', '      {computer && <span data-testid="computer-name" title={computer} style={{ padding: "0 12px", maxWidth: 200, minWidth: step < 6 ? 0 : Math.min(76, 26 + computer.length * 7), flexShrink: step < 6 ? 0 : 1, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap",\n'), ('      {appVersion && step < 2 && (   /* ── UI_FIT_20261225 ── */\n', '      {appVersion && step < 3 && (   /* ── UI_FIT_20261225 ── */\n'), ('      {countdown && step < 3 && (\n', '      {countdown && step < 4 && (\n'), ('        <ModeTag mode="LIVE" style={{ lineHeight: "15px", padding: "0 5px" }} />{step < 3 && atBroker(health)}\n', '        <ModeTag mode="LIVE" style={{ lineHeight: "15px", padding: "0 5px" }} />{step < 2 && atBroker(health)}\n'), ('      {step < 6 && <PnLSeg label="Closed" value={totals.realised} />}   {/* ── UI_FIT_20261225 ── the Dashboard\'s words; were Realised, Unrealised, Total */}\n      {step < 6 && <PnLSeg label="Open"   value={totals.unrealised} />}\n', '      {step < 7 && <PnLSeg label="Closed" value={totals.realised} />}   {/* ── UI_FIT_20261225 ── the Dashboard\'s words; were Realised, Unrealised, Total */}\n      {step < 7 && <PnLSeg label="Open"   value={totals.unrealised} />}\n'), ('      {step < 4 && <Divider />}\n', '      {step < 5 && <Divider />}\n'), ('      {step < 4 && <div style={{\n', '      {step < 5 && <div style={{\n')],
 'frontend/src/components/calm/CalmHero.jsx': [('    <span data-testid="calm-period-links" style={{ display: "inline-flex", alignItems: "baseline", gap: `0 ${SP.md}px`, whiteSpace: "nowrap", flexWrap: compact ? "wrap" : undefined }}>\n', '    <span data-testid="calm-period-links" style={{ display: "inline-flex", alignItems: "baseline", gap: compact && !car ? `9px ${SP.sm}px` /* ── UI_CHECK2_20261228 ── a lakh in both fits 360 px; 9 = the two tap areas, should it break */ : `0 ${SP.md}px`, whiteSpace: "nowrap", flexWrap: compact ? "wrap" : undefined }}>\n'), ('        const on = period === id, v = value(t, id);\n        return (\n', '        const on = period === id, v = value(t, id);\n        const finger = compact && !car, bare = finger && id === "today";   // ── UI_CHECK2_20261228 ── (DEF-375) on a phone the way back without its figure: with it the line broke in two\n        return (\n'), ('            style={{ background: "transparent", border: 0, borderBottom: `2px solid ${on ? C.accent : "transparent"}`, borderRadius: 0, padding: "0 0 1px", margin: 0,\n', '            style={{ background: "transparent", border: 0, borderRadius: 0, padding: finger ? "3px 0 12px" : 0, margin: finger ? "-3px 0 -6px" : 0,   /* ── UI_CHECK2_20261228 ── room for a finger, mostly below: 3 px above it the Stop button begins */\n'), ('            {label} <b style={{ fontWeight: 600, ...T.num, color: tone(v) }}>{fmtInr(v)}</b>\n', '            <span style={{ display: "inline-block", borderBottom: `2px solid ${on ? C.accent : "transparent"}`, paddingBottom: 1 }}>\n              {label}{!bare && <> <b style={{ fontWeight: 600, ...T.num, color: tone(v) }}>{fmtInr(v)}</b></>}\n            </span>\n'), ('              <span style={{ ...T.body, fontWeight: 600, color: tone(totals[b].gross), ...T.num }}>{fmtInr(totals[b].gross)}</span>\n', "              <span style={{ ...T.body, fontWeight: 600, color: tone(value(totals[b], period)), ...T.num }}>{fmtInr(value(totals[b], period))}</span>   {/* ── UI_CHECK2_20261228 ── (DEF-377) of the chosen period, as on a computer; was always today's */}\n")],
 'frontend/src/components/ReloadNotice.jsx': [('      if (document.hidden) return;\n', '      if (document.hidden && opened) return;   // ── UI_CHECK2_20261228 ── (DEF-376) the first look also in a tab opened behind others: later it may be too late\n'), ('    action="Reload the page" onAction={() => window.location.reload()} style={{ margin: compact ? "10px 52px 10px 12px" : "10px 16px" }} />;\n', '    action="Reload the page" onAction={() => window.location.reload()} style={{ margin: compact ? "10px 12px" : "10px 16px" }} />;\n')],
 'frontend/scripts/test_ui_check.mjs': [('{ const p = await draw("ReloadNotice");\n', '{ Object.defineProperty(document, "hidden", { value: true, configurable: true });   // ── UI_CHECK2_20261228 ── (DEF-376) opened behind other pages, looked at only after the update\n  const p = await draw("ReloadNotice"); delete document.hidden;\n'), ('  check("TC-UICHK-0007", "and today\'s figure stays in sight on a Today link", /Today \\+?₹3,900/.test(link("today")?.textContent || ""), link("today")?.textContent);\n', '  check("TC-UICHK-0007", "and a Today link stands there, on a phone without its figure", link("today")?.textContent.trim() === "Today", link("today")?.textContent);\n  { const wide = await draw("CalmHero", { totals: { LIVE: t }, nowMin: 690, dateLine: (l) => l }, {}, 1440); await press(wide.q("[data-period=week]"));\n    check("TC-UICHK-0007", "on a computer with it", /Today \\+?₹3,900/.test(wide.q("[data-period=today]")?.textContent.replace(/\\u00a0/g, " ") || ""), wide.text()); wide.done(); }\n')],
 'frontend/uitest/test_ui_fit.py': [('run(wide, states, more, phone, bell, closed, words, narrow)\n', 'if __name__ == "__main__":\n    run(wide, states, more, phone, bell, closed, words, narrow)\n')],
 'frontend/uitest/test_ui_alerts.py': [("  const low = document.querySelector('[data-testid=phone-pnl]') || document.querySelector('[data-testid=car-bar]'); const text = document.querySelector('[data-testid=pop-up]').querySelector('div > div:nth-child(2)');\n", "  const low = document.querySelector('[data-testid=phone-whose]')?.parentElement || document.querySelector('[data-testid=car-bar]'); const text = document.querySelector('[data-testid=pop-up]').querySelector('div > div:nth-child(2)');\n"), ('# as settings/UnsavedBar.jsx draws it: 92 px above the lower edge on a phone, 40 on a computer\nBAR = """() => { const e = document.createElement(\'div\'); e.dataset.testid = \'unsaved-bar\'; e.style.cssText = `position:fixed;left:12px;right:12px;bottom:${innerWidth < 768 ? 92 : 40}px;height:118px;z-index:50;display:flex;align-items:flex-end`;\n', '# as settings/UnsavedBar.jsx draws it: 108 px (── UI_CHECK2_20261228 ── the phone\'s line at the bottom is two lines high) above the lower edge on a phone, 40 on a computer\nBAR = """() => { const e = document.createElement(\'div\'); e.dataset.testid = \'unsaved-bar\'; e.style.cssText = `position:fixed;left:12px;right:12px;bottom:${innerWidth < 768 ? 108 : 40}px;height:118px;z-index:50;display:flex;align-items:flex-end`;\n'), ('    until(pg, lambda: any("Breaker" in x["title"] for x in rows(pg)))\n', '    until(pg, lambda: all(x["raw"] == "" for x in rows(pg)))   # ── UI_CHECK2_20261228 ── an admin\'s title says "Breaker" too\n'), ('            check("TC-UIAL-0141", m["box"][3] - m["box"][1] <= h / 3 and min(m["press"]) >= 44, f"{at_}: at most a third of the screen is covered, and its buttons are big enough for a finger", m)\n', '            check("TC-UIAL-0141", m["box"][3] - m["box"][1] <= h * (0.36 if w < 340 else 1 / 3) and min(m["press"]) >= 44, f"{at_}: at most a third of the screen is covered (a little more at 320 px, where the name takes a line of its own), and its buttons are big enough for a finger", m)\n')],
 'frontend/uitest/test_ui_calm.py': [('      return { acc: a, line: getComputedStyle(w).borderBottomColor, pressed: w.getAttribute(\'aria-pressed\') }; })()"""\n', '      return { acc: a, line: getComputedStyle(w.firstElementChild).borderBottomColor, pressed: w.getAttribute(\'aria-pressed\') }; })()"""\n')],
 'frontend/uitest/test_ui_off_hidden.py': [('    wait_for(lambda: "Scalp V1" in " ".join(c.inner_text() for c in pg.locator(".flb-chip").all()), 20)\n', '    wait_for(lambda: "SCALP V1" in " ".join(c.inner_text() for c in pg.locator(".flb-chip").all()), 20)   # ── UI_CHECK2_20261228 ── one name for a strategy: "Scala SCALP V1"\n'), ('    check("TC-OFFH-0024", "Scalp V1" in names,\n', '    check("TC-OFFH-0024", "SCALP V1" in names,\n')],
 'frontend/uitest/test_ui_dash_system.py': [('    check("TC-DSYS-0008", rows.nth(3).get_attribute("aria-current") == "true" and "time strangle" in pg.locator("[data-testid=today-strip]").inner_text().lower(),\n', '    check("TC-DSYS-0008", rows.nth(3).get_attribute("aria-current") == "true" and "tigris" in pg.locator("[data-testid=today-strip]").inner_text().lower(),   # ── UI_CHECK2_20261228 ── the code name\n')],
 'frontend/uitest/README.md': [('    PYTHONPATH=../backend python3 uitest/test_ui_fit.py            # the header, the bottom bar and the phone at every width\n    PYTHONPATH=../backend python3 uitest/test_ui_trades.py         # Trades (paper only) and Analytics (live only)\n', '    PYTHONPATH=../backend python3 uitest/test_ui_fit.py            # the header, the bottom bar and the phone at every width\n    PYTHONPATH=../backend python3 uitest/test_ui_check.py          # whose figures and which computer, the update notice, Today / Week / Month, every page once\n    PYTHONPATH=../backend python3 uitest/test_ui_trades.py         # Trades (paper only) and Analytics (live only)\n')],
}
NEW = {
 'frontend/uitest/test_ui_check.py': '"""\ntest_ui_check.py — UI_CHECK_20261228 (TD-393): what was wrong on the pages of a server used from a phone, in a real browser.\nThe bottom line names the computer and says LIVE at every width, the phone\'s two lines hide nothing, an open page says that Scalp was\nupdated, and Today comes back from Week and Month. Runs beside an open Scalp (a port of its own, see ui_page.py).\n\n    cd frontend && CI=false npm run build\n    PYTHONPATH=../backend python3 uitest/test_ui_check.py [--shots FOLDER] [--only bar,phone,update,period,pages]   [CHROME=/path/to/chrome]\n"""\nimport copy\nimport os\nimport re\nimport sys\n\nsys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))\nfrom test_ui_fit import BIG, FITS, bad, desk, measure   # noqa: E402\nfrom ui_page import FLEET, OVER, PHONE, Page, check, run, U   # noqa: E402\n\nNAME = "Demo trading server"\nWEEK = {"week_trades": 51, "week_from": "2026-11-11", "month_trades": 1, "month_from": "2026-11-01"}   # each book keeps its own two figures\nBAR = """() => { const q = (s) => document.querySelector(s), n = q(\'[data-testid=computer-name]\'), bar = q(\'[data-testid=status-bar]\');\n  return { name: n ? Math.round(n.getBoundingClientRect().width) : 0, cut: n ? n.scrollWidth > n.clientWidth + 1 : null, whose: (q(\'[data-testid=bar-whose]\') || {}).innerText || \'\',\n    version: !!q(\'[data-testid=bar-version]\'), text: bar.innerText.replace(/\\\\s+/g, \' \') } }"""\n\n\ndef named(fn):\n    """fn with the licence of a computer that has a name; the other suites keep theirs without one."""\n    def part(b):\n        U.LICENSE["label"] = NAME\n        try:\n            fn(b)\n        finally:\n            U.LICENSE.pop("label", None)\n    part.__name__ = fn.__name__\n    return part\n\n\ndef fleet(**live):\n    f = copy.deepcopy(FLEET)\n    f["totals"]["LIVE"].update(live)\n    for t in f["totals"].values():\n        t.update(WEEK)\n    return f\n\n\n@named\ndef bar(b):\n    p = desk(b)\n    fits, seen = {}, {}\n    for w in (1920, 1680, 1440, 1366, 1280, 1180, 1100, 1000, 900, 820, 768):\n        fits.update(measure(p, [w]))\n        seen[w] = p.pg.evaluate(BAR)\n        if w in (1440, 1100, 768):\n            p.shot(f"bar-{w}")\n    check("TC-UICHK-0030", not bad(fits), "with a computer\'s name and the longest figures the bottom line still fits on one line, from 1920 down to 768 px", bad(fits))\n    check("TC-UICHK-0031", all("LIVE" in s["whose"] and s["name"] >= 70 and "CLOSED" in s["text"].upper() and "TODAY" in s["text"].upper() for s in seen.values()),\n          "at every width: LIVE, the computer\'s name, Closed and Today", seen)\n    check("TC-UICHK-0031", any(s["cut"] for s in seen.values()) and all(not s["version"] and not re.search(r"CLOSES IN|\\d\\d:\\d\\d:\\d\\d|Zerodha", s["text"], re.I) for s in seen.values() if s["cut"]),\n          "the name is cut only after the version, the countdown and the rest have left", seen)\n    check("TC-UICHK-0032", p.pg.title() == f"{NAME} · Scalp Terminal", "the browser\'s tab carries the name", p.pg.title())\n    check("TC-UICHK-0030", p.close() is True, "no page error")\n    p = desk(b, angel=True)\n    two = measure(p, (1440, 1100, 768))\n    check("TC-UICHK-0030", not bad(two) and all(NAME[:4] in g["text"] and "LIVE" in g["text"] for g in two.values()) and "v12.0.121" in two[1440]["text"],\n          "with two brokers beside the name too; the version stands there at 1440", two)\n    check("TC-UICHK-0030", p.close() is True, "no page error")\n\n\n@named\ndef phone(b):\n    for level in ("admin", "user"):\n        p = Page(b, PHONE, level=level, positions=BIG, fleet=fleet())\n        got = p.pg.evaluate("""() => { const r = (s) => document.querySelector(s).getBoundingClientRect(), a = r(\'[data-testid=phone-whose]\'), f = r(\'[data-testid=phone-pnl]\');\n          window.scrollTo(0, 1e6); const strip = document.querySelector(\'[data-testid=phone-whose]\').parentElement.getBoundingClientRect();\n          const last = [...document.querySelectorAll(\'main *, #root *\')].filter((e) => { const c = getComputedStyle(e); let q = e, fixed = false; while (q) { if (getComputedStyle(q).position === \'fixed\') { fixed = true; break; } q = q.parentElement; }\n            return !fixed && e.children.length === 0 && e.textContent.trim() && c.visibility !== \'hidden\' && e.getClientRects().length; }).reduce((m, e) => Math.max(m, e.getBoundingClientRect().bottom), 0);\n          return { a: [a.top, a.bottom, a.left, a.right], f: [f.top, f.bottom, f.left, f.right], strip: strip.top, last, w: innerWidth }; }""")\n        check("TC-UICHK-0033", p.text("[data-testid=phone-whose]").startswith("LIVE at Zerodha") and NAME in p.text("[data-testid=phone-whose]"), f"phone, {level}: LIVE, the broker and the computer", p.text("[data-testid=phone-whose]"))\n        check("TC-UICHK-0033", got["a"][1] <= got["f"][0] + 1 and max(got["a"][3], got["f"][3]) <= got["w"] and min(got["a"][2], got["f"][2]) >= 0, f"phone, {level}: two lines, neither over the edge nor on each other", got)\n        check("TC-UICHK-0034", got["last"] <= got["strip"], f"phone, {level}: scrolled to its end, the page has nothing left behind the two lines", got)\n        p.shot(f"phone-end-{level}")\n        p.pg.evaluate("window.scrollTo(0, 0)")\n        p.shot(f"phone-{level}")\n        check("TC-UICHK-0033", p.close() is True, f"phone, {level}: no page error, not wider than the phone")\n\n\n@named\ndef update(b):\n    for size, name in ((PHONE, "phone"), ((1440, 900), "wide")):\n        v = {"current_version": "12.0.134"}\n        p = Page(b, size, answers={"**/system/version": lambda: v})\n        before = "updated to" in p.body()\n        v["current_version"] = "12.0.135"\n        p.tick(5 * 60 * 1000 + 1000, 900)\n        check("TC-UICHK-0035", not before and "updated to v12.0.135" in p.body(), f"{name}: an open page says within five minutes that Scalp was updated", p.body()[:300])\n        p.shot(f"update-{name}")\n        with p.pg.expect_navigation(timeout=15000):\n            p.pg.get_by_role("button", name="Reload the page").first.click()\n        p.pg.wait_for_selector("nav a", timeout=60000)\n        p.tick(2000, 900)\n        check("TC-UICHK-0035", "updated to" not in p.body(), f"{name}: the button loads the page again and the notice is gone", p.body()[:300])\n        check("TC-UICHK-0035", p.close() is True, f"{name}: no page error")\n\n\nTAPS = """() => { const r = (e) => { const q = e.getBoundingClientRect(); return [q.left, q.top, q.right, q.bottom]; }, hit = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];\n  const links = [...document.querySelectorAll(\'[data-testid=calm-hero] [data-period]\')], rows = new Set(links.map((e) => Math.round(r(e)[1])));\n  const others = [...document.querySelectorAll(\'[data-testid=calm-hero] button, [data-testid=stop-trading]\')].filter((e) => !links.includes(e));\n  const reach = (e) => { const q = r(e), x = (q[0] + q[2]) / 2; return [q[1] + 1, (q[1] + q[3]) / 2, q[3] - 1].every((y) => e.contains(document.elementFromPoint(x, y))); };\n  return { rows: rows.size, height: Math.min(...links.map((e) => r(e)[3] - r(e)[1])), covers: links.flatMap((a, i) => [...others, ...links.slice(i + 1)].filter((o) => hit(r(a), r(o))).map((o) => o.innerText)),\n    stop: reach(document.querySelector(\'[data-testid=stop-trading]\')) }; }"""\n\n\n@named\ndef period(b):\n    alone = fleet()\n    alone["totals"]["PAPER"]["rows"] = 0\n    for size, name, f in ((PHONE, "phone", fleet()), ((360, 740), "360 px, lakhs", fleet(week_net=141250.0, month_net=290000.0)), ((375, 667), "small phone", fleet()), ((375, 667), "small phone, live trades only", alone), ((1440, 900), "wide", fleet())):\n        p = Page(b, size, fleet=f)\n        phone_ = size[0] < 700\n        link = lambda k: p.pg.locator(f"[data-testid=calm-hero] [data-period={k}]")\n        hero = lambda: p.text("[data-testid=calm-hero]")\n        was, before = hero(), p.pg.evaluate(TAPS)\n        link("week").first.click()\n        p.pg.wait_for_timeout(400)\n        got = p.pg.evaluate(TAPS)\n        check("TC-UICHK-0036", "since Wed 11 Nov, after charges" in hero() and link("today").count() == 1, f"{name}: Week says since when, and a Today link stands there", hero())\n        check("TC-UICHK-0036", got["rows"] == 1, f"{name}: Today, Week and Month stand on one line", got)\n        check("TC-UICHK-0038", all(m["covers"] == [] and m["stop"] and (not phone_ or m["height"] >= 32) for m in (before, got)), f"{name}: each link has room for a finger and lies over no other button, Stop above all", (before, got))\n        if phone_ and f is not alone:\n            fig = "+₹1,41,250" if "lakhs" in name else "+₹41,250"\n            tiles = [re.sub(r"\\s+", " ", t.inner_text()) for t in p.pg.locator("[data-testid=calm-hero] [role=group][aria-label=Book] button").all()]\n            check("TC-UICHK-0039", tiles == [f"Live {fig}", "Paper +₹12,840"], f"{name}: the Live and Paper buttons show the week too", tiles)\n        p.shot(f"week-{name.replace(\' \', \'-\').replace(\',\', \'\')}")\n        link("today").first.click()\n        p.pg.wait_for_timeout(400)\n        check("TC-UICHK-0036", hero() == was, f"{name}: a tap on Today brings the day back as it was", (was, hero()))\n        check("TC-UICHK-0036", p.close() is True, f"{name}: no page error")\n\n\n@named\ndef pages(b):\n    """Every page once, as admin and as a standard user, on three widths: no page error, nothing over the edge."""\n    for level in ("admin", "user"):\n        for size in ((1440, 900), (1100, 800), PHONE):\n            for path in ("/", "/paper-trades", "/analytics", "/settings", "/connections"):\n                p = Page(b, size, path=path, level=level, positions=BIG, fleet=fleet())\n                over = p.pg.evaluate(OVER)\n                p.shot(f"page-{level}-{size[0]}-{path.strip(\'/\') or \'dashboard\'}")\n                body = p.body()\n                ids = [i for i in ("IC V2", "TMA V2", "VET V1", "IC_V2", "TMA_V2", "Iron Condor") if i in body] if level == "user" else []\n                ok = p.close()\n                check("TC-UICHK-0037", ok is True and not over and not ids, f"{level}, {size[0]} px, {path}", (ok, over, ids))\n\n\nif __name__ == "__main__":\n    run(bar, phone, update, period, pages)\n',
}
EXE = []   # new files that must be executable
def copies(rel):
    yield os.path.join(repo, rel)
    for a, b in BUILD.items():
        if rel.startswith(a) and os.path.isdir(os.path.join(repo, b)):
            yield os.path.join(repo, b + rel[len(a):])
def rd(p): return open(p, encoding="utf-8").read()
def wr(p, s): open(p, "w", encoding="utf-8").write(s)
def repo_map():
    for gen, a_ in (("scripts/gen_repo_map.py", []), ("scripts/regression/master_suite.py", ["refresh"])):
        g = os.path.join(repo, gen)
        if os.path.exists(g):
            r = subprocess.run([sys.executable, g] + a_, cwd=repo, capture_output=True, text=True)
            if r.returncode: print(f"  !! {gen} {' '.join(a_)} failed - pre-commit will refresh it")
def applied(cur, rel): return all(nw in cur for _, nw in EDITS[rel])
if "--rollback" in args:
    n = 0
    for rel in EDITS:
        for p in copies(rel):
            if not os.path.exists(p): continue
            cur, bak = rd(p), p + ".bak-" + FENCE
            if not applied(cur, rel):
                if os.path.exists(bak): print("  not applied here, backup left:", os.path.relpath(bak, repo))
                continue
            back = cur                     # take out exactly what was put in: a later edit elsewhere in the file stays
            for old, nw in reversed(EDITS[rel]): back = back.replace(nw, old)
            wr(p, back); n += 1
            if os.path.exists(bak): os.remove(bak)
    for rel, body in NEW.items():
        for p in copies(rel):
            if not os.path.exists(p): continue
            if rd(p) != body: print("  changed since apply, left as is:", os.path.relpath(p, repo)); continue
            os.remove(p); n += 1
            d = os.path.dirname(p)
            if os.path.isdir(os.path.join(d, "__pycache__")) and not [x for x in os.listdir(d) if x != "__pycache__"]:
                shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
            if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map(); print(f"rolled back {n} file(s)"); sys.exit(0)
for _pf, _fence in PARENTS.items():
    if not os.path.exists(os.path.join(repo, _pf)): die(f"{_pf} missing")
    if _fence not in rd(os.path.join(repo, _pf)): die(f"parent fence {_fence} missing in {_pf}")
plan = []
for rel in EDITS:
    for p in copies(rel):
        if not os.path.exists(p): die(f"{os.path.relpath(p, repo)} missing")
        cur = rd(p)
        if applied(cur, rel): print("  already applied:", os.path.relpath(p, repo)); continue
        if FENCE in cur: die(f"{os.path.relpath(p, repo)} carries {FENCE} but not this change: half applied or edited; --rollback first")
        new = cur
        for old, nw in EDITS[rel]:
            if new.count(old) != 1: die(f"{os.path.relpath(p, repo)}: expected 1 match, found {new.count(old)}: {old[:80]!r}")
            new = new.replace(old, nw)
        plan.append((p, cur, new))
for rel, body in NEW.items():
    for p in copies(rel):
        if os.path.exists(p) and rd(p) == body: print("  already applied:", os.path.relpath(p, repo)); continue
        if os.path.exists(p): die(f"{os.path.relpath(p, repo)} exists with other content")
        plan.append((p, None, body))
if not plan: print("ok already applied"); sys.exit(0)
st = subprocess.run(["git", "status", "--porcelain", "--"] + [os.path.relpath(p, repo) for p, _, _ in plan], cwd=repo, capture_output=True, text=True).stdout
if st.strip() and "--force" not in args: die("uncommitted changes on a target:\n" + st)
def _term(*_): raise KeyboardInterrupt   # a kill (SIGTERM) restores like Ctrl-C
signal.signal(signal.SIGTERM, _term)
done, made = [], []
def undo():
    for p, cur in reversed(done):
        if cur is None:
            if os.path.exists(p): os.remove(p)
        else:
            wr(p, cur)
            if os.path.exists(p + ".bak-" + FENCE): os.remove(p + ".bak-" + FENCE)
    for d in reversed(made):
        shutil.rmtree(os.path.join(d, "__pycache__"), ignore_errors=True)
        if os.path.isdir(d) and not os.listdir(d): os.rmdir(d)
    repo_map()
try:
    for p, cur, new in plan:
        d = os.path.dirname(p)
        if not os.path.isdir(d): os.makedirs(d); made.append(d)
        if cur is not None: wr(p + ".bak-" + FENCE, cur)
        done.append((p, cur)); wr(p, new)
        if cur is None and any(p.endswith(x) for x in EXE): os.chmod(p, 0o755)
        print("  " + ("wrote" if cur is None else "patched"), os.path.relpath(p, repo))
except BaseException as e:
    undo(); die(f"write failed {e!r} - restored")
repo_map()
if "--skip-tests" not in args:
    rs = os.path.join(repo, "scripts", "run_suites.py")   # every suite gets a throw-away HOME (DEF-094, DEF-113)
    home = tempfile.mkdtemp(prefix="ui_check2_")
    env = dict(os.environ, HOME=home, TMPDIR=home)
    try:
        r = subprocess.run([sys.executable, rs] + TESTS, cwd=repo, env=env, capture_output=True, text=True)
    except BaseException:   # Ctrl-C or a kill mid-test: never leave the change applied but untested
        undo(); shutil.rmtree(home, ignore_errors=True); die("interrupted during the tests - restored")
    shutil.rmtree(home, ignore_errors=True)
    print("  " + ((r.stdout.strip().splitlines() or [""])[-1] or r.stderr.strip()[-300:]))
    if r.returncode or "No such file" in r.stdout:
        print(r.stdout[-3000:])
        undo(); die("suites failed - restored")
print("ok " + FENCE + " applied. Commit the changed files and this script.")
