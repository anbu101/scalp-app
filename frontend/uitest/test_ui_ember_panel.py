"""
test_ui_ember_panel.py — EMBER_F_20270101 (TD-438): new Ember (EMC_V1, Edition F) on the Settings page, in the Dashboard's strategy panel and in the
lists of trades, as admin and as standard user, at 1440, 1100 and 390 px. (Its Backtest page: test_ui_ember.py.)
Real browser, BUILT frontend, the REAL /api/config and /api/save_config on a throw-away HOME; the panel's answers are made up (scripts/panel_answers.mjs).
Served on a port of its own (ui_page.py), so it may run while Scalp is open.
    PYTHONPATH=../backend python3 uitest/test_ui_ember_panel.py [--shots FOLDER] [--only card,live,older,standard,panel,trades]   [BUILD=folder of the built page]
"""
import copy
import json
import os
import re
import subprocess
from pathlib import Path

from ui_page import FLEET, OVER, PHONE, SHOTS, WIDE, Page, U, check, run
import app.config.strategy_loader as SL                                # noqa: E402
import app.routes.config_routes as CR                                  # noqa: E402

U.BUILD = Path(os.environ.get("BUILD") or U.BUILD)
_quiet = list(U.app.router.routes)                                     # the real settings routes go before the quiet catch-alls
U.app.include_router(CR.router)
U.app.router.routes[:] = [r for r in U.app.router.routes if r not in _quiet] + _quiet
CR._ui_masked = lambda: U.LICENSE["ui_level"] != "admin"
CR.license_state.ENTITLEMENTS.update(max_lots=999, live_trading=True)
FRONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
JS = """
import { EMC, EMC_OLD, LTP, clone, ember, emberDay, emberSensex, std } from "./scripts/panel_answers.mjs";
const p = EMC.position, blind = { ...ember().readings, quiet: null, loud: null, note: "no option prices of NIFTY since 10:12" };
const FEW = "the option prices of only 3 of its last 14 sessions are stored on this computer, Ember needs 9";
const took = (t) => ember().ways.map((w) => ({ ...w, taken: { CE: 0, PE: 0, ...t[w.key] } })), sig = (leg, side, at) => ({ leg, side, at, exit: null, watched: false, taken: true });
const S = {   // the answer and the clock of the page
  nifty: [ember(), "2026-11-13T10:42"], sensex: [emberSensex(), "2026-11-19T09:21"], trade: [EMC, "2026-11-17T13:05"],
  trap: [{ ...clone(EMC), mode: "PAPER", trades: [], ways: took({ trap: { PE: 1 } }), signals: [sig("trap", "PE", "12:15")], seen: [{ at: "12:15", text: "Trap, a put: signal" }], day: { ...emberDay, entries: 1 }, position: { ...p, mode: "PAPER", leg: "trap", signal: "12:15", entry_ts: p.entry_ts + 3360, index_in: 25520, index_stop: 25562.08, index_target: 25435.84, out_by: "13:47" } }, "2026-11-17T13:05"],
  losers: [ember({ phase: "NO_NEW_ENTRIES", ways: took({ trend: { CE: 1, PE: 1 } }), signals: [sig("trend", "CE", "09:54"), sig("trend", "PE", "10:19")], day: { ...emberDay, entries: 2, losing: 2, exits: { SL: 1, XOVER: 1 } } }), "2026-11-13T10:42"],
  skip: [ember({ size: { lots: 0, lot: 65, tag: "skip" }, phase: "REFUSED", refused: "DTE_SKIP: 2 sessions left, x 0" }), "2026-11-13T10:42"],
  history: [ember({ phase: "REFUSED", refused: `EMC_NO_HISTORY: NIFTY: ${FEW}`, readings: { ...blind, history: { N: 3, S: 0 }, note: FEW } }), "2026-11-13T10:42"],
  blind: [ember({ readings: blind }), "2026-11-13T10:42"], older: [EMC_OLD, "2026-11-17T13:05"] };
console.log(JSON.stringify({ ltp: LTP, scenes: Object.fromEntries(Object.entries(S).map(([k, [d, at]]) => [k, { at, admin: d, user: std("EMC_V1", clone(d)) }])) }));
"""
D = json.loads(subprocess.run(["node", "--input-type=module", "-e", JS], cwd=FRONT, capture_output=True, text=True, check=True).stdout)
SIZES, MODE, PANEL, CARD = (WIDE, (1100, 720), PHONE), "trade_execution_mode", "[data-testid=strategy-panel]", "article[data-strategy=EMC_V1]"
FORM, SAVE, MORE = "[data-testid=settings-form]:visible", "[data-testid=form-save]:visible", "[data-testid=more-settings]:visible"
SWITCH = {"sensex_expiry_on": "Sensex on its expiry day", "pause_on": "Pause", "trend_on": "Trend", "turn_on": "Turn", "trap_on": "Trap", "morning_on": "Morning put"}
FIELDS = ["Mode", "Account", "Lots", "NIFTY units per lot", "Sensex units per lot", "DTE × lots (0 = skip)", *SWITCH.values()]
# what a standard user never reads: a way in, a reading, a mark, a time, the choice of the index
RULE = re.compile(r"\b((?-i:Pause|Trend|Turn|Trap|Morning put)|crowd|cheap|cheaper|reading|averages|expiry day|two losing|losing|R1|usual day range|DTE|82\.60|25,594|15:01|13:00)\b|Sensex instead|units per lot", re.I)
# what is wrong with the look: sticks out, is cut, letters under 11 px, wider than the window; on a phone a control lower than a finger
LOOK = """([sel, phone]) => { const b = [...document.querySelectorAll(sel.replace(':visible', ''))].find(e => e.offsetParent), r = b.getBoundingClientRect(), out = [];
  if (document.documentElement.scrollWidth > innerWidth) out.push('page ' + document.documentElement.scrollWidth + ' > ' + innerWidth);
  for (const e of b.querySelectorAll('*')) { const q = e.getBoundingClientRect(), t = e.textContent.trim().slice(0, 40); if (!q.width || !e.offsetParent) continue;
    if ((q.right > r.right + 0.5 || q.left < r.left - 0.5) && t !== '›') out.push('sticks out: ' + t);
    if ([...e.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()) && parseFloat(getComputedStyle(e).fontSize) < 11) out.push('small: ' + t);
    if (e.matches('td, span, div') && e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflow === 'hidden' && t) out.push('cut: ' + t);
    if (phone && e.matches('button, select, input:not([type=checkbox])') && q.height < 43.5) out.push('low ' + Math.round(q.height) + ': ' + (t || e.tagName)); }
  return out; }"""


def snap(p, name, sel=None):
    """The whole page, or one part of it, as a picture. A tall part is taken in a tall window: the page's fixed bars would cross it."""
    if not SHOTS:
        return
    if not sel:
        p.shot(name)
        return
    os.makedirs(SHOTS, exist_ok=True)
    size = p.pg.viewport_size
    p.pg.set_viewport_size(dict(size, height=3200))
    p.pg.wait_for_timeout(150)
    p.pg.locator(sel).first.screenshot(path=os.path.join(SHOTS, f"{name}.png"))
    p.pg.set_viewport_size(size)
    p.pg.wait_for_timeout(150)


# ── Settings ──
def store(**o):
    f = SL._get_strategy_path("EMC_V1")
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(o))
    return f


SHIPPED = dict(SL.DEFAULT_STRATEGY_CONFIGS["EMC_V1"], lots=10)          # what the app starts with (1 lot), at 10 lots


def stored():
    return json.loads(SL._get_strategy_path("EMC_V1").read_text())


def settings(b, size=WIDE, level="admin", more=None, name="EMC_V1"):
    p = Page(b, size, "/settings", level=level, answers={"**/system/license": lambda: {"status": "VALID", "valid": True, "ui_level": level, "strategies": ["*"], "plan": "PRO", "entitlements": {"max_lots": 999, "live_trading": True}},
             "**/api/strategies/visibility": lambda: {"ok": True, "hidden": []}, "**/api/acc2/bindings": lambda: {"bindings": {}, "bindable": ["IC_V2", "TMA_V2"]}, **(more or {})})
    p.pg.wait_for_selector(SAVE, timeout=20000)
    p.pg.locator(f"[data-strategy={name}]:visible").first.click()
    p.pg.wait_for_timeout(400)
    return p


def control(p, label):
    return p.pg.locator(f"{FORM} [data-setting='{label}']").locator("input, select").first


def saved_forms(p):
    return [json.loads(d)["config"] for u, d in p.posts if u.endswith("/api/save_config")]


def card(b):
    """The admin's card: what it holds, how it looks, what a save sends and what is stored."""
    look, seen, rules = {}, {}, ""
    for size in SIZES:
        store(**SHIPPED)
        p = settings(b, size)
        phone = size == PHONE
        seen[size[0]] = [e.get_attribute("data-setting") for e in p.pg.locator(f"{FORM} [data-setting]").all()]
        got = p.pg.evaluate(LOOK, [FORM, phone])
        snap(p, f"settings-{size[0]}", FORM)
        if size == WIDE:
            snap(p, "settings-page-1440")
        p.pg.locator(f"{MORE} > summary").click()
        p.pg.wait_for_timeout(250)
        rules = p.text(MORE)
        got += p.pg.evaluate(LOOK, [FORM, phone])
        snap(p, f"settings-rules-{size[0]}", MORE)
        ok = p.close()
        if got or ok is not True:
            look[size[0]] = (got, ok)
    check("TC-EMF-0500", all(v == FIELDS for v in seen.values()), "Ember's card holds mode, account, lots, both lot sizes, DTE × lots, Sensex's expiry day and the five ways in, in this order", seen)
    check("TC-EMF-0501", not look, "at 1440, 1100 and 390 px nothing sticks out or is cut, no letter is under 11 px, a phone's controls are high enough for a finger, also with the rules open", look)
    want = ("against what the option crowd is paying for", "under 60% of the range", "15 minutes old", "68% of the money", "bought back", "09:19, 09:24, 09:29 and 09:34", "30% under the price paid", "15:01", "₹3,000 a lot", "Two losing trades", "stays on NIFTY")
    check("TC-EMF-0502", all(w in rules for w in want) and not re.search(r"lakh|drawdown|a year|EMA 20|₹150|\.pdf", rules), "\"Fixed rules\" tells them in words, without a figure of the study", rules[:900])

    store(**SHIPPED)
    p = settings(b)
    control(p, "Trap").select_option("OFF")
    control(p, "Sensex units per lot").fill("20")
    dte = control(p, "DTE × lots (0 = skip)")
    dte.fill("0:2, 3:0")
    dte.blur()
    p.pg.wait_for_timeout(200)
    bar = p.text("[data-testid=unsaved-bar]")
    fold = p.pg.locator(MORE).evaluate("e => e.open")
    snap(p, "settings-unsaved-1440")
    p.pg.locator(SAVE).click()
    p.pg.wait_for_timeout(700)
    sent, now = saved_forms(p), stored()
    check("TC-EMF-0503", "3 settings" in (bar or "") and not fold and len(sent) == 1 and sent[0]["edition"] == "F" and [now[k] for k in ("edition", MODE, "lots", "trap_on", "pause_on", "sensex_expiry_on", "lot_size_n", "lot_size_s", "dte_lot_mult")]
          == ["F", "PAPER", 10, False, True, True, 0, 20, {"0": 2, "3": 0}], "three changes: the bar counts them, one save sends the whole form with its edition, and all of it is stored", (bar, fold, sent, now))
    dte = control(p, "DTE × lots (0 = skip)")
    dte.fill("0:2 3;0")
    dte.blur()
    p.pg.wait_for_timeout(200)
    left = dte.input_value()
    p.pg.locator(SAVE).click()
    p.pg.wait_for_timeout(700)
    told = p.text("[data-testid=unsaved-bar]") or ""
    snap(p, "settings-slip-1440")
    check("TC-EMF-0520", left == dte.input_value() == "0:2 3;0" and "Not saved: DTE × lots must be like 0:2, 3:0" in told and stored() == now,
          "a typing slip in DTE × lots stays in the field, and Save is refused with a sentence that names it; what is stored does not change", (left, dte.input_value(), told, stored()))
    dte.fill("0:2, 3:0")
    dte.blur()
    ok = p.close()
    check("TC-EMF-0503", ok is True, "without an error or a browser question", ok)


def live(b):
    """LIVE is the user's choice: the app's usual question, both lot sizes in it, and nothing else in the way."""
    store(**SHIPPED)
    p = settings(b)
    p.pg.locator("[data-testid=mode] [data-value=LIVE]:visible").click()
    p.pg.locator(SAVE).click()
    p.pg.wait_for_selector("[data-testid=live-confirm]")
    p.pg.wait_for_timeout(500)
    q = p.text("[data-testid=live-confirm]")
    snap(p, "live-question-1440")
    asked = (len(saved_forms(p)), stored()[MODE])
    p.pg.locator("[data-testid=live-confirm-ok]").click()
    p.pg.wait_for_timeout(700)
    check("TC-EMF-0504", asked == (0, "PAPER") and "Turn LIVE on for" in q and "10 lots (650 quantity)" in q and "Sensex on its expiry day 10 lots (250 quantity)" in q and "Type" not in q, "PAPER to LIVE: the usual question with NIFTY's and Sensex's size; nothing is saved before the answer", (asked, q))
    check("TC-EMF-0504", stored()[MODE] == "LIVE" and stored()["lots"] == 10 and stored()["edition"] == "F", "a yes stores LIVE as it was chosen: no lock, no other number of lots", stored())
    control(p, "Trap").select_option("OFF")                              # LIVE, and only a way in changes: no question
    p.pg.locator(SAVE).click()
    p.pg.wait_for_timeout(700)
    check("TC-EMF-0505", not p.pg.locator("[data-testid=live-confirm]").count() and stored()["trap_on"] is False and stored()[MODE] == "LIVE", "LIVE: a way in switched off is saved without a question", stored())
    p.close()


def older(b):
    """Settings from before Edition F, and an app from before it."""
    store(trade_execution_mode="LIVE", lots=2, dte_lot_mult={"4": 0}, ema_fast=7, ema_slow=20, sel_prem_min=150, sel_prem_max=200, sl_pts=31)
    p = settings(b)
    form = p.text(FORM)
    mode = p.pg.locator("[data-testid=mode]:visible button[aria-pressed=true]").inner_text()
    got = (mode, control(p, "Lots").input_value(), control(p, "DTE × lots (0 = skip)").input_value(), [control(p, w).input_value() for w in SWITCH.values()], p.pg.locator("[data-testid=unsaved-bar]").count())
    check("TC-EMF-0506", got == ("PAPER", "2", "4:0", ["ON"] * 6, 0) and "Fixed rules" in form, "settings of before Edition F: the lots and days stay, LIVE is read as PAPER, everything new is on, and nothing counts as changed", (got, form[:300]))
    p.close()
    old = {MODE: "PAPER_LIVE", "lots": 2, "dte_lot_mult": {}, "ema_fast": 7}
    p = settings(b, more={"**/api/config?strategy_id=EMC_V1": lambda: {"strategy_id": "EMC_V1", "config": old}, "**/api/save_config": lambda: {"status": "ok"}})
    names = [e.get_attribute("data-setting") for e in p.pg.locator(f"{FORM} [data-setting]").all()]
    modes = p.pg.locator("[data-testid=mode]:visible button").all_inner_texts()
    snap(p, "settings-older-app-1440", FORM)
    control(p, "Lots").fill("1")
    p.pg.locator(SAVE).click()
    p.pg.wait_for_timeout(600)
    check("TC-EMF-0507", names == ["Mode", "Account", "Lots", "DTE × lots (0 = skip)"] and "PAPER + LIVE" in modes and not p.pg.locator(MORE).count() and saved_forms(p) == [dict(old, lots=1)], "an older app: only what it knows is shown and sent back", (names, modes, saved_forms(p)))
    p.close()


def standard(b):
    """A standard user: the mode and the lots, as before."""
    look, leak, got = {}, {}, None
    for size in SIZES:
        store(**dict(SHIPPED, trap_on=False, dte_lot_mult={"3": 0}))
        p = settings(b, size, level="user")
        names = [e.get_attribute("data-setting") for e in p.pg.locator(f"{FORM} [data-setting]").all()]
        html = re.sub(r' style="[^"]*"', "", p.pg.locator(FORM).inner_html())
        hit = sorted({m.group(0) for m in RULE.finditer(html)})
        if hit or "EMC" in p.text(FORM) or "PAPER + LIVE" in p.text(FORM) or "1 lot = 65 NIFTY units, or 25 Sensex units." not in p.text(FORM):
            leak[size[0]] = (hit, names, p.text(FORM)[:300])
        bad = p.pg.evaluate(LOOK, [FORM, size == PHONE])
        snap(p, f"settings-user-{size[0]}", FORM)
        if size == WIDE:
            snap(p, "settings-user-page-1440")
            control(p, "Number of Lots").fill("3")
            p.pg.locator(SAVE).click()
            p.pg.wait_for_timeout(700)
            got = stored()
        ok = p.close()
        if bad or ok is not True:
            look[size[0]] = (bad, ok)
    check("TC-EMF-0508", not leak and not look, "a standard user's page: lots and mode with the size of both indexes, no way in, no days and no rule; it fits", (leak, look))
    check("TC-EMF-0508", got and [got[k] for k in ("edition", MODE, "lots", "trap_on", "dte_lot_mult")] == ["F", "PAPER", 3, False, {"3": 0}], "his save changes the lots and leaves the admin's switches and days alone", got)


# ── the Dashboard's panel ──
WORDS = {   # what an admin reads at once
    "nifty": ["Waiting on NIFTY for unusually cheap calls or puts, a trend the crowd bets against, a morning that turns or a rise that does not hold", "Today NIFTY: 2 sessions to its expiry on 17 Nov, 10 lots of 65 units.", "calls are the cheap side, 1.24 (Pause needs more than 2), and the crowd leans to puts, 0.35 (Trend needs 0.3)."],
    "sensex": ["Waiting on Sensex for the morning put", "Today Sensex instead of NIFTY: Sensex's weekly contract ends today. 10 lots of 20 units."],
    "trade": ["Bought 25,500 PE", "Trend, signal at 11:19. Sold when the averages cross back, when NIFTY closes at 25,594.70 or higher, at its stop, or at 15:01.", "1 losing trade today: if this one loses too, nothing more is bought today."],
    "trap": ["Trap, signal at 12:15. Sold when NIFTY closes at 25,435.84 or lower (far enough) or at 25,562.08 or higher (against it), at its stop, or at 13:47.", "Far enough at 25,435.84"],
    "losers": ["Done for today: 2 losing trades"], "skip": ["No trade today: Settings leave this day out", "Today NIFTY: 2 sessions to its expiry on 17 Nov, the lots of such a day are 0 in Settings."],
    "history": ["Not ready yet: too few earlier sessions are stored", "No new trades yet.", "NIFTY: the option prices of only 3 of its last 14 sessions are stored on this computer, Ember needs 9. It starts by itself when they are there."],
    "blind": ["Pause and Trend have to wait: no option prices of NIFTY since 10:12."], "older": ["This is an older version of the app: it trades Ember's rules of before Edition F."]}


def row(scene):
    """Ember's card beside the panel: in a trade, or waiting."""
    d, at = scene["admin"], scene["at"]
    pos = d["position"]
    r = dict(copy.deepcopy(FLEET["strategies"][0]), id="EMC_V1", book=d["mode"], key=f"EMC_V1:{d['mode']}", mode=d["mode"], state="OPEN", open_legs=1, closed_trades=0, carried=False, realised=0, unrealised=1950, charges=0, gross=1950, net=1950, stop=None, peak=2600)
    return dict(FLEET, strategies=[dict(r, first_entry_ts=pos["entry_ts"], last_event={"ts": pos["entry_ts"], "kind": "entry", "reason": None, "text": "Bought 25500 PE"})] if pos else [],
                idle=[] if pos else [{"id": "EMC_V1", "mode": d["mode"]}]), at


def dashboard(b, size, level, scene):
    s = D["scenes"][scene]
    fleet, at = row(s)
    a = {"**/system/license": lambda: {"status": "VALID", "valid": True, "ui_level": level, "strategies": ["*"], "plan": "PRO"}, "**/api/strategies/visibility": lambda: {"ok": True, "hidden": []}, "**/ltp_snapshot": lambda: D["ltp"],
         "**/api/config?strategy_id=EMC_V1": lambda: {"strategy_id": "EMC_V1", "config": {MODE: s["admin"]["mode"], "lots": 10}}, "**/api/emc_v1/state": lambda: s[level], "**/api/closed/*": lambda: {"groups": [], "today_net": 0},
         "**/api/kill/eligibility": lambda: {"EMC_V1": {"eligible": s["admin"]["mode"] == "LIVE", "mode": s["admin"]["mode"], "reason": "", "in_flight": False}}}
    p = Page(b, size, level=level, clock=at[-5:], answers=a, fleet=fleet)
    if at[:10] != "2026-11-17":
        p.pg.clock.set_system_time(f"{at}:05+05:30")
        p.tick(4100, 400)
    p.pg.locator(f"{CARD} button[title^=\"Show Ember\"]").first.click()
    p.pg.wait_for_selector(f"{PANEL}[data-strategy=EMC_V1]", timeout=8000)
    p.tick(4100, 700)
    return p


def panel(b):
    unread, leak, look, deep = {}, {}, {}, {}
    for level in ("admin", "user"):
        for scene in WORDS:
            for size in SIZES:
                p, key = dashboard(b, size, level, scene), f"{level} {scene} {size[0]}"
                t, bad = p.text(PANEL), p.pg.evaluate(LOOK, [PANEL, False])
                snap(p, f"panel-{level}-{scene}-{size[0]}", "[data-testid=calm-focus]")
                if scene in ("trade", "nifty", "sensex"):
                    snap(p, f"page-{level}-{scene}-{size[0]}")
                if level == "admin":
                    miss = [w for w in WORDS[scene] if w not in t]
                    unread.update({key: (miss, t)} if miss else {})
                    p.pg.locator(f"{PANEL} [data-testid=panel-details] button[aria-expanded=false]").first.click()
                    p.pg.wait_for_timeout(250)
                    more = p.pg.evaluate(LOOK, [PANEL, False])
                    snap(p, f"details-{scene}-{size[0]}", "[data-testid=calm-focus]")
                    deep.update({key: more} if more else {})
                else:
                    html = re.sub(r' style="[^"]*"', "", p.pg.locator("[data-testid=calm-focus]").inner_html())
                    hit = sorted({m.group(0) for m in RULE.finditer(html)})
                    if hit or "EMC" in t or (scene not in ("trade", "trap", "older") and ("No trades today" if scene == "history" else "Waiting for the next entry") not in t):
                        leak[key] = (hit, t)
                ok = p.close()
                if bad or ok is not True:
                    look[key] = (bad, ok)
    check("TC-EMF-0510", not unread, "an admin reads at once: the index and why, sessions left and lots, what it waits for, the two readings with their marks; which way in a trade was and what ends it", unread)
    check("TC-EMF-0511", not leak, "a standard user reads the trade, \"Waiting for the next entry\" or that it is paused: in no text, tooltip or attribute a way in, a reading, a mark, a time or the choice of the index", leak)
    check("TC-EMF-0512", not look and not deep, "nine states of the day fit at 1440, 1100 and 390 px, for both, also with the details open: nothing sticks out or is cut, no letter is under 11 px", (look, deep))


# ── the lists of trades ──
def rows(live):
    """Four trades of yesterday and today: NIFTY, and Sensex on its expiry day."""
    from datetime import datetime
    at = lambda s: int(datetime.fromisoformat(f"2026-11-{s}:00+05:30").timestamp())
    out = []
    for n, (sym, qty, ent, ext, t_in, t_out, why, way) in enumerate((("NIFTY26N1725500PE", 650, 118.0, 133.0, "17T11:20", "17T12:31", "INDEX_TP", "trap"), ("NIFTY26N1725400CE", 650, 121.0, 84.7, "17T10:05", "17T10:22", "SL", "trend"),
                                                                   ("SENSEX26N1284000PE", 200, 312.0, 371.5, "12T09:20", "12T15:01", "EOD", "morning"), ("SENSEX26N1284300CE", 200, 405.0, 390.0, "12T10:16", "12T11:02", "READING", "pause"))):
        r = {"symbol": sym, "qty": qty, "lots": 10, "lot_size": 65 if qty == 650 else 20, "trade_direction": "LONG", "entry_price": ent, "exit_price": ext, "sl_price": round(ent * 0.7, 2), "tp_price": 0, "entry_time": at(t_in), "exit_time": at(t_out),
             "state": "CLOSED", "exit_reason": why, "pnl_value": round((ext - ent) * qty, 2), "total_charges": 190.0, "net_pnl": round((ext - ent) * qty - 190, 2), "group_id": "EMC", "trade_class": way, "side": sym[-2:]}
        out.append(dict(r, trade_id=f"T{n}", strategy_id="EMC_V1") if live else dict(r, paper_trade_id=f"P{n}", strategy_name="EMC_V1", trade_mode="PAPER"))
    return out


def trades(b):
    want = [("Bought put", "Index went far enough"), ("Bought call", "Stop hit"), ("Bought put", "End of day"), ("Bought call", "Signal gone")]
    bad, look = {}, {}
    for live in (False, True):
        for level in ("admin", "user"):
            for size in SIZES:
                body = rows(live)
                a = {"**/system/license": lambda: {"status": "VALID", "valid": True, "ui_level": level, "strategies": ["*"], "plan": "PRO"}, "**/api/strategies/visibility": lambda: {"ok": True, "hidden": []},
                     "**/paper_trades": lambda: {"open": [], "closed": [] if live else body}, "**/trades/history*": lambda: body if live else []}
                p, key = Page(b, size, "/analytics" if live else "/paper-trades", level=level, answers=a), f"{'live' if live else 'paper'} {level} {size[0]}"
                if p.pg.locator("[data-testid=period-open]").count():       # a phone keeps the periods behind one button
                    p.pg.locator("[data-testid=period-open]").click()
                p.pg.locator("[data-page] [data-value=month]").click()
                p.pg.wait_for_timeout(700)
                p.pg.locator("[data-trade]").nth(2).click()                  # the Sensex put opens: its contract
                p.pg.wait_for_timeout(250)
                t = re.sub(r"\s+", " ", p.pg.evaluate("(() => { const r = document.querySelector('[data-trade]'); return (r.closest('table') || r.parentElement).innerText; })()"))
                miss = [w for pair in want for w in (pair if level == "admin" else pair[:1]) if w not in t] + ["84,000 PE"] * ("84,000 PE" not in t)
                said = [w for w in ("Index went", "Stop hit", "Signal gone", "End of day", "trap", "trend", "morning", "pause") if level == "user" and w in t]
                if miss or said or t.count("Ember") != 4:
                    bad[key] = (miss, said, t)
                p.shot(f"trades-{key.replace(' ', '-')}")
                over = p.pg.evaluate(OVER)
                ok = p.close()
                if over or ok is not True:
                    look[key] = (over, ok)
    check("TC-EMF-0515", not bad, "Trades and Analytics: Ember's NIFTY and Sensex trades, each a trade of its own; an admin reads how it ended, a standard user only that it closed", bad)
    check("TC-EMF-0516", not look, "both pages fit at 1440, 1100 and 390 px", look)


run(card, live, older, standard, panel, trades)
