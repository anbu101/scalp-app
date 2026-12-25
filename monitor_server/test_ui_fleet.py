# monitor_server/test_ui_fleet.py — ── UI_FLEET_20261225 ── (TD-358) TC-UIFLT-0001…
#
# The approved changes to the Fleet Monitor's pages (package P3): a machine that went quiet keeps its figures, grey, and
# the total says so (finding 11). The pages and the app's data are drawn by the portal's own functions at a fixed time
# (Tuesday 17 Nov 2026, 13:05 IST) from a made-up fleet; names, figures and addresses are invented.
#   python3 monitor_server/test_ui_fleet.py
#   python3 monitor_server/test_ui_fleet.py --answers    the app's data for the same fleet, as JSON: frontend/scripts/test_ui_fleet.mjs draws it
import atexit
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = Path(tempfile.mkdtemp(prefix="monsrv_uiflt_"))
(TMP / "secrets").mkdir()
atexit.register(shutil.rmtree, TMP, True)   # the throw-away db goes with the run
os.environ.update(MONSRV_DB=str(TMP / "monitor.db"), MONSRV_LICENSE_DB=str(TMP / "licenses.db"),
                  MONSRV_SECRETS_DIR=str(TMP / "secrets"), MONSRV_LICENSE_TELEGRAM=str(TMP / "tg.json"),
                  MONSRV_INSECURE_COOKIE="1", MONSRV_NO_WATCHER="1", MONSRV_LATEST_URLS="", MONSRV_NEW_MACHINES="auto")
sys.path.insert(0, str(HERE))
import app_fleet    # noqa: E402
import fleet_card   # noqa: E402
import pages        # noqa: E402
import strategies   # noqa: E402

FAILS, OK = [], [0]
IST = timezone(timedelta(hours=5, minutes=30))


def check(n, c, d=""):
    if c:
        OK[0] += 1
        print(f"  PASS  {n}")
    else:
        FAILS.append(n)
        print(f"  FAIL  {n}  [{str(d)[:600]}]")


def at(h, m, s=0, day=17):
    return datetime(2026, 11, day, h, m, s, tzinfo=IST).timestamp()


def text(html):
    html = re.sub(r"<span class=nw>(.*?)</span>", r"\1", html)   # an amount kept in one piece inside a sentence
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()


NOW, TODAY = at(13, 5), "2026-11-17"
ADMIN = {"username": "demo", "role": "admin", "csrf": "tok"}


def dev(key, label, seen, **kw):
    return dict({"key": key, "label": label, "app_version": "12.0.121", "tier": "STANDARD", "enabled": 1, "relay": 1,
                 "membership": "in", "last_seen": seen, "dropped": 0}, **kw)


def snp(ts, rows=(), day=TODAY, market=True, **data):
    """A machine's last report: its rows added up as the app does."""
    tot = {k: round(sum(r.get(k) or 0 for r in rows), 2) for k in ("gross", "realised", "unrealised", "charges")}
    tot.update(open_legs=sum(r["open_legs"] for r in rows), closed_trades=sum(r["closed_trades"] for r in rows))
    return {"ts": ts, "day": day, "market_open": int(market),
            "data": dict({"day": day, "trading_day": True, "totals": tot, "rows": list(rows)}, **data)}


def row(sid, name, realised=0.0, unrealised=0.0, legs=0, closed=0, charges=0.0):
    return {"id": sid, "codename": name, "mode": "LIVE", "state": "OPEN" if legs else "DONE", "open_legs": legs,
            "closed_trades": closed, "realised": realised, "unrealised": unrealised,
            "gross": round(realised + unrealised, 2), "charges": charges}


HOME, DEVL, LEELA = "KEY-HOME", "KEY-DEV", "KEY-LEELA"
DEVS = [dev(DEVL, "Dev laptop", at(12, 22, 8)), dev(HOME, "Home Mac", NOW - 4), dev(LEELA, "Leela office PC", NOW - 4)]
SNAPS = {HOME: snp(NOW - 4, [row("IC_V2", "Icarus", 0, 3000, legs=4), row("VET_V1", "Velvet", 2000, 0, closed=2, charges=150)]),
         DEVL: snp(at(12, 22), [row("TSG_V1", "Tigris", 0, -3281, legs=4)]),
         LEELA: snp(NOW - 4)}


def fleet(devs=DEVS, snaps=SNAPS, now=NOW, **kw):
    return pages.fleet_page(ADMIN, devs, snaps, kw.pop("unacked", {}), now, pages.now_ist_day(now), partial=True, **kw)


def facts(devs=DEVS, snaps=SNAPS, now=NOW, **kw):
    return app_fleet.facts(ADMIN, devs, snaps, kw.pop("unacked", {}), now, pages.now_ist_day(now), **kw)


def hero(html):
    return html[html.index('data-testid="fleet-hero"'):html.index("</section>")]


def machine_row(html, label):
    """The table row and the phone row of one machine."""
    a = next(x for x in re.findall(r"<tr[^>]*>.*?</tr>", html, re.S) if f">{label}</a>" in x)
    b = next(x for x in re.split(r'(?=<div class="mrow)', html)[1:] if f">{label}</a>" in x)
    return a, b


K_SUMS = [{"device_key": HOME, "day": d_, "ts": at(15, 40), "totals": s_["totals"], "rows": s_["rows"]} for d_, s_ in (   # one day up, one down
    ("2026-11-16", snp(NOW, [row("IC_V2", "Icarus", -1100, closed=4, charges=100)])["data"]), (TODAY, snp(NOW, [row("IC_V2", "Icarus", 3100, closed=4, charges=100)])["data"]))]
SUMS = [{"device_key": k, "day": TODAY, "ts": s["ts"], "totals": s["data"]["totals"], "rows": s["data"]["rows"]} for k, s in SNAPS.items()]
OLD = {DEVL: at(12, 22)}
LEGS = {DEVL: [{"id": "L1", "strategy_id": "TSG_V1", "symbol": "NIFTY26N2425700CE", "short": True, "qty": 130, "entry": 60.0,
                "entry_ts": at(9, 16), "open": True}]}
ATT = [{"id": 41, "device_key": LEELA, "kind": "CRITICAL", "codename": "Timberwolf", "summary": "Strategy stopped checking <b>x</b>", "ts": at(12, 58)},
       {"id": 42, "device_key": HOME, "kind": "ORDER_REJECTED", "codename": "Velvet", "summary": "Order rejected: Insufficient funds", "ts": at(9, 41)}]
UN = {LEELA: 1, HOME: 1}


def alert(i, kind, sev="error", msg="Order rejected: Insufficient funds", key=HOME, **kw):
    """One row as store.alerts gives it."""
    return dict({"id": i, "ts": at(12, 58) - i * 60, "device_key": key, "kind": kind, "strategy_id": "VET_V1", "codename": "Velvet", "severity": sev,
                 "summary": msg, "data": json.dumps({"message": msg}), "ack_user": None, "ack_ts": None, "ack_note": None}, **kw)


ROWS = [alert(51, "CRITICAL", msg="Strategy stopped checking", key=LEELA), alert(52, "SYSTEM_ALERT", "info", "Price feed: ticks stopped for 95 seconds"),
        alert(53, "ORDER_REJECTED"), alert(54, "SYSTEM_ALERT", "error", "The database could not be written"),
        alert(55, "CRITICAL", "info", "Parity report: 4 of 4 days match"),
        alert(56, "ORDER_REJECTED", ack_user="demo", ack_ts=at(12, 0), ack_note="Retried by itself")]


def tleg(key, sid, sym, short, qty, entry, day=TODAY, exit=None, ts=None, **kw):
    """One row as store.legs / store.open_legs give it."""
    i = f"LIVE:{sym}:{'S' if short else 'B'}"
    d = {"id": i, "strategy_id": sid, "symbol": sym, "short": short, "qty": qty, "entry": entry, "entry_ts": ts or at(9, 40), "open": exit is None, "exit": exit}
    return {"device_key": key, "strategy_id": sid, "leg_id": i, "day": day, "is_open": int(exit is None), "data": dict(d, **kw)}


T_LEGS = [tleg(HOME, "TMA_V2", "NIFTY26N2425050CE", True, 130, 191.4, day="2026-11-16", ts=at(10, 30, day=16)),
          tleg(HOME, "VET_V1", "NIFTY26N2424200PE", False, 195, 4.5, exit=3.2, exit_ts=at(11, 25), net=-253.5, reason="SIGNAL_FLIP"),
          tleg(LEELA, "BB_V1", "BANKNIFTY26NOV52000PE", False, 30, 210.0),
          tleg(LEELA, "NEW_V9", "=HYPERLINK(1)<b>", False, 65, 5.0)]
T_F = {"device": [], "strategy": "TMA_V2", "from": "2026-11-16", "to": TODAY}
T_NAMES = strategies.choices(["TMA_V2", "VET_V1", "NEW_V9"])
OPEN = [T_LEGS[0], tleg(HOME, "IC_V2", "NIFTY26N2424800PE", True, 195, 88.0, ts=at(9, 18)), tleg(HOME, "IC_V2", "NIFTY26N2423900PE", False, 195, 11.0, ts=at(9, 18)),
        tleg(HOME, "IC_V2", "NIFTY26N2426300CE", False, 195, 9.5, ts=at(9, 18))]
MARKS = {OPEN[0]["leg_id"]: [142.1, 0], OPEN[1]["leg_id"]: [101.5, 0], OPEN[2]["leg_id"]: [7.25, 1]}   # the last leg has no price
PRICED = dict(SNAPS[HOME], data=dict(SNAPS[HOME]["data"], marks=MARKS, totals=dict(SNAPS[HOME]["data"]["totals"], stops_known=2, risk_to_stops=87709.4)))
GOOD = {"now_ist": "2026-11-17 13:02:11", "version": "12.0.121", "python": "3.10.8", "pid": 4121, "uptime_s": 16211, "memory": {"rss_mb": 412}, "outbox_unsent": 3,
        "kite": {"trade_ready": True, "logged_in": True, "checked_at": NOW - 60}, "disk": {"free_gb": 88.2, "total_gb": 494.4, "used_pct": 82.2},
        "live": {"market_open": True, "open_legs": 4, "net": 3304.0, "realised": 1391.0, "unrealised": 2039.0, "strategies": [
            {"id": "IC_V2", "codename": "Icarus", "mode": "LIVE", "state": "OPEN", "open_legs": 4}, {"id": "VET_V1", "codename": "Velvet", "state": "DONE", "open_legs": 0}]},
        "license": {"expires_at": "2027-03-31", "grace_days_left": 6.4}, "last_errors": [],
        "last_backup": {"state": "ok", "at": "2026-11-17T02:10:04+0530", "offsite": {"state": "ok"}}, "vps_update": {"state": "done", "message": "Updated."}}
BAD = dict(GOOD, kite={"trade_ready": False, "logged_in": False}, disk={"free_gb": 1.4, "total_gb": 40.0}, live={"error": "database <b>locked</b>"}, outbox_unsent=312,
           license={"expires_at": "2026-11-20", "grace_days_left": 1.2}, last_backup={"state": "failed", "message": "not enough free disk", "at": "2026-11-17T02:10:04+0530"},
           vps_update={"state": "rolled_back", "message": "The new version did not come up."}, last_errors=["[09:41:02] [ERROR] order rejected <i>", "[09:41:05] [ERROR] IC_V2 retry"])


def asked(data, kind="health", ok=True, **kw):
    """One support request as support.listing gives it."""
    return dict({"id": "r1", "kind": kind, "by": "demo", "via": "portal", "created": NOW - 9, "status": "done", "result_at": NOW - 4, "args": {},
                 "summary": kind, "result": {"ok": ok, "data": data, "error": None if ok else data}}, **kw)


def alerts_html(rows, user=ADMIN, device="", unacked=False, days=7, strategy=""):
    return pages.alerts_page(user, DEVS, rows, device, unacked, days, strategy, ["Velvet"])


def filter_pages():
    """Every page that has filters."""
    f = {"device": [HOME], "strategy": "", "from": TODAY, "to": TODAY}
    return {"alerts": alerts_html(ROWS), "trades": pages.trades_page(ADMIN, DEVS, [], f), "timeline": pages.timeline_page(ADMIN, DEVS, [], TODAY, ""),
            "day": pages.day_page(ADMIN, DEVS, SUMS, {}, TODAY, live=True, picked=[HOME]),
            "range": pages.day_range_page(ADMIN, DEVS, SUMS, {}, "2026-11-16", TODAY, view="kpis", legs=[], an=None)}


if "--answers" in sys.argv:
    PAST = "2026-11-16"
    fresh = ([dict(x, last_seen=NOW - 4) for x in DEVS], dict(SNAPS, **{DEVL: dict(SNAPS[DEVL], ts=NOW - 4)}))
    print(json.dumps({
        "now": NOW, "fleet": facts(legs=LEGS), "all_in": facts(*fresh), "attn": facts(attention=ATT, unacked=UN),
        "alerts": app_fleet.alerts(ADMIN, DEVS, ROWS, "", False, 7, "", ["Velvet"], NOW, badge=3),
        "trades": app_fleet.trades(ADMIN, DEVS, [], {"device": [], "strategy": "", "from": TODAY, "to": TODAY}, NOW),
        "web": dict(filter_pages(), js=pages.APP_JS, css=pages.CSS, home=pages.fleet_page(ADMIN, DEVS, SNAPS, UN, NOW, TODAY, attention=ATT), quiet=pages.fleet_page(ADMIN, *fresh, {}, NOW, TODAY), legs=pages.trades_page(ADMIN, DEVS, T_LEGS, T_F, names=T_NAMES),
                    machine=pages.machine_page(ADMIN, DEVS[1], PRICED, NOW, TODAY, "Telegram", [], OPEN, [], [])),
        "legs": app_fleet.trades(ADMIN, DEVS, T_LEGS, T_F, NOW, names=T_NAMES),
        "priced": app_fleet.machine(ADMIN, DEVS[1], PRICED, NOW, TODAY, "Telegram", [], OPEN, [], []),
        "unpriced": app_fleet.machine(ADMIN, dict(DEVS[1], app_version="12.0.90"), SNAPS[HOME], NOW, TODAY, "Telegram", [], OPEN, [], []),
        "risky": facts(DEVS[1:], dict(SNAPS, **{HOME: PRICED})),
        "support": app_fleet.support(ADMIN, DEVS[1], "health", [asked(BAD, id="r2"), asked(GOOD)], [], NOW, DEVS),
        "machine": app_fleet.machine(ADMIN, DEVS[0], SNAPS[DEVL], NOW, TODAY, "Telegram", [], [], [], []),
        "machine_ok": app_fleet.machine(ADMIN, DEVS[1], SNAPS[HOME], NOW, TODAY, "Telegram", [], [], [], []),
        "day": app_fleet.day(ADMIN, DEVS, SUMS, {}, TODAY, TODAY, NOW, old=OLD),
        "past": app_fleet.day(ADMIN, DEVS, [dict(x, day=PAST) for x in SUMS], {}, PAST, TODAY, NOW),
        "range": app_fleet.day_range(ADMIN, DEVS, SUMS, {}, PAST, TODAY, TODAY, NOW, old=OLD),
        "kpis": app_fleet.day_range(ADMIN, DEVS, K_SUMS, {}, "2026-11-10", TODAY, TODAY, NOW, view="kpis", legs=[])}))
    sys.exit(0)

# ── finding 11: a machine that went quiet ────────────────────────────────────────────────────────────────────────────
d0, s0 = DEVS[0], SNAPS[DEVL]
sunday = datetime(2026, 11, 15, 11, 0, tzinfo=IST).timestamp()
rule = {
    "quiet for 43 minutes with figures of today: old, from the time of its last report": pages.old_since(d0, s0, NOW) == at(12, 22),
    "in time: not old": pages.old_since(DEVS[1], SNAPS[HOME], NOW) is None,
    "two minutes late while the market is open is still in time": pages.old_since(dev("K", "K", NOW - 120), snp(NOW - 120), NOW) is None,
    "three minutes late while the market is open is not": pages.old_since(dev("K", "K", NOW - 180), snp(NOW - 180), NOW) == NOW - 180,
    "no figures of today (its last report is yesterday's): nothing to call old":
        pages.old_since(dev("K", "K", at(15, 0, day=16)), snp(at(15, 0, day=16), day="2026-11-16"), NOW) is None,
    "never reported any figures": pages.old_since(dev("K", "K", at(9, 0)), None, NOW) is None,
    "its last report came after the close: the day is complete, a laptop shut in the evening is not old":
        pages.old_since(dev("K", "K", at(16, 20)), snp(at(16, 20), market=False), at(20, 0)) is None,
    "it stopped at 15:20, before the close: old in the evening too":
        pages.old_since(dev("K", "K", at(15, 20)), snp(at(15, 20)), at(20, 0)) == at(15, 20),
    "a day without trading has nothing that could change":
        pages.old_since(dev("K", "K", sunday), snp(sunday, day="2026-11-15", market=False, trading_day=False), sunday + 7200) is None,
    "an app too old to say whether the market trades today: Monday to Friday counts, a weekend does not":
        pages.old_since(dev("K", "K", at(9, 5)), snp(at(9, 5), market=False, trading_day=None), NOW) == at(9, 5)
        and pages.old_since(dev("K", "K", sunday), snp(sunday, day="2026-11-15", market=False, trading_day=None), sunday + 7200) is None,
    "a paused machine is judged the same way":
        pages.old_since(dev("K", "K", at(12, 0), enabled=0), snp(at(12, 0)), NOW) == at(12, 0)
        and pages.old_since(dev("K", "K", NOW - 5, enabled=0), snp(NOW - 5), NOW) is None,
}
check("TC-UIFLT-0001 when a machine's figures are old: past its check-in limit, with figures of today, and its last report "
      "made before the market closed", all(rule.values()), [k for k, v in rule.items() if not v])

page = fleet()
h, ht = hero(page), text(hero(page))
allin = hero(fleet([dict(x, last_seen=NOW - 4) for x in DEVS], dict(SNAPS, **{DEVL: dict(s0, ts=NOW - 4)})))
check("TC-UIFLT-0002 the fleet's total says how many machines report and which old figure it includes, with its time and "
      "amount; the total itself keeps the figure; with every machine reporting it reads as before",
      "Fleet MTM today · 2 of 3 machines reporting" in ht
      and "Includes Dev laptop as it was at 12:22 (−₹3,281). It is not reporting." in ht and "+₹1,719" in ht
      and '<span class="pos">+₹1,719</span>' in h and "all 3 machines" in allin and "Includes" not in allin,
      ht)

two = {**SNAPS, HOME: dict(SNAPS[HOME], ts=at(11, 5))}
h2 = text(hero(fleet([DEVS[0], dict(DEVS[1], last_seen=at(11, 5)), DEVS[2]], two)))
none = hero(fleet([dict(x, last_seen=at(12, 22)) for x in DEVS], {k: dict(v, ts=at(12, 22)) for k, v in SNAPS.items()}))
one = text(hero(fleet(DEVS[:1], {DEVL: s0})))
gone = text(hero(fleet([DEVS[1], dev("KEY-X", "Tara desktop", at(9, 0, day=16))], {HOME: SNAPS[HOME]})))
many = [dev(f"K{i}", f"Machine {i}", at(12, i)) for i in range(5)] + DEVS[1:2]
manyt = text(hero(fleet(many, dict({f"K{i}": snp(at(12, i), [row("IC_V2", "Icarus", 100 * (i + 1), closed=1)]) for i in range(5)}, **{HOME: SNAPS[HOME]}))))
check("TC-UIFLT-0003 two quiet machines are both named, more than three are counted; a machine with no figures today is "
      "not in the total and is not said to be; one machine alone says it is not reporting; when no machine reports the "
      "total itself is grey",
      "1 of 3 machines reporting" in h2 and "Includes Dev laptop as it was at 12:22 (−₹3,281) and Home Mac as it was at 11:05 "
      "(+₹5,000). They are not reporting." in h2
      and "1 of 2 machines reporting" in gone and "Includes" not in gone
      and "1 machine, not reporting" in one
      and "1 of 6 machines reporting" in manyt and "Machine 2 as it was at 12:02 (+₹300) and 2 more. They are not reporting." in manyt
      and '<span class="muted">+₹1,719</span>' in none and 'class="pos">+₹1,719' not in none,
      (h2, one, gone, manyt))

tr, mrow = machine_row(page, "Dev laptop")
tr_h, mrow_h = machine_row(page, "Home Mac")
chip = next(x for x in re.findall(r'<(?:a|span) class="wh-m.*?</(?:a|span)>\s*(?:</a>)?', h, re.S) if "Dev laptop" in x)
check("TC-UIFLT-0004 a quiet machine's boxes, its MTM, its booked figure and its chip are grey, on the wide table and on "
      "the phone; the green dot for 'in a trade now' is gone (nobody knows), its legs are still counted; the other "
      "machines keep their colours and dots, a strategy's sum is grey when only quiet machines trade it, and the legend explains the grey only when there is some",
      all("h-old" in x and "−₹3,281" in x and "live-dot" not in x and 'class="neg"' not in x and "h-n" not in x for x in (tr, mrow))
      and "4 legs open" in tr and '<span class="muted">−₹3,281</span>' in tr and 'class="neg"' not in chip and "−₹3,281" in chip
      and all("h-p" in x and "live-dot" in x and 'class="pos"' in x and "h-old" not in x for x in (tr_h, mrow_h))
      and '<td class="muted"><b>−₹3,281</b>' in page and '<td class="pos"><b>+₹3,000</b>' in page and 'Tigris <span class="muted">−₹3,281</span>' in page
      and "as it was when the machine stopped reporting" in page
      and "as it was when the machine stopped reporting" not in fleet([DEVS[1]], {HOME: SNAPS[HOME]}),
      (tr, mrow, chip))

ev, evs = at(20, 0), {HOME: snp(at(16, 30), SNAPS[HOME]["data"]["rows"], market=False), LEELA: snp(at(15, 50), market=False)}
evd = [dev(HOME, "Home Mac", at(16, 30)), dev(LEELA, "Leela office PC", at(15, 50))]
e1 = fleet(evd, evs, ev)
e2 = text(hero(fleet(DEVS[:1] + evd, dict(evs, **{DEVL: s0}), ev)))
check("TC-UIFLT-0005 in the evening, with the laptops shut after the close: every day is complete, so the total is 'all 2 "
      "machines' and nothing is grey; a machine that stopped at 12:22 still is, and the label says who reported to the close",
      "all 2 machines" in text(hero(e1)) and "h-old" not in e1 and "Includes" not in e1
      and "2 of 3 machines reported to the close" in e2 and "Includes Dev laptop as it was at 12:22" in e2, (text(hero(e1)), e2))

xk = f"{DEVL}|TSG_V1"
opened = fleet(picks={"m": [], "ix": ["NIFTY"], "x": [xk]}, legs=LEGS)
panel = opened[opened.index('class="xd'):]
panel = panel[:panel.index("</table>")]
mp = pages.machine_page(ADMIN, d0, s0, NOW, TODAY, "Telegram", [], [], [], [], partial=True)
mp_h = pages.machine_page(ADMIN, DEVS[1], SNAPS[HOME], NOW, TODAY, "Telegram", [], [], [], [], partial=True)
check("TC-UIFLT-0006 the quiet machine's own page and its opened strategy say from when the figures are, and draw them "
      "grey; a machine that reports has neither",
      "Not reporting since 12:22. These are its last figures." in text(mp) and 'class="neg"' not in mp and "−₹3,281" in mp
      and "Not reporting since" not in mp_h and 'class="pos"' in mp_h
      and "Not reporting since 12:22. These are its last figures." in text(panel) and panel.startswith('class="xd old"')
      and ".old .neg" in pages.CSS and ".xd.old .xt td.neg" in pages.CSS,
      (text(mp)[:400], text(panel)[:400]))

dp = pages.day_page(ADMIN, DEVS, SUMS, {}, TODAY, partial=True, live=True, old=OLD)
dp0 = pages.day_page(ADMIN, DEVS, SUMS, {}, "2026-11-16", partial=True)
cards = {x.split("</h3>")[0].split("<h3>")[1]: x for x in re.split(r'(?=<div class="card(?: old)?">)', dp)[1:]}
rp = pages.day_range_page(ADMIN, DEVS, SUMS, {}, "2026-11-16", TODAY, partial=True, live=True, old=OLD)
check("TC-UIFLT-0007 the Day summary of today: '2 of 3' machines report, the quiet one is named with its time, its card is "
      "grey; a past day and a machine that reports are as before; a period that ends today names it too",
      "Machines reporting 2 of 3" in text(dp) and "Includes Dev laptop as it was at 12:22. It is not reporting." in text(dp)
      and 'class="card old"' in cards["Dev laptop"] and 'class="card old"' not in cards["Home Mac"]
      and "Machines reporting 3" in text(dp0) and "Includes" not in dp0 and "card old" not in dp0
      and "Includes Dev laptop as it was at 12:22. It is not reporting." in text(rp), (text(dp)[:500], text(rp)[:400]))

f = facts()
fm = {m["key"]: m for m in f["machines"]}
am = app_fleet.machine(ADMIN, d0, s0, NOW, TODAY, "Telegram", [], [], [], [])
ad = app_fleet.day(ADMIN, DEVS, SUMS, {}, TODAY, TODAY, NOW, old=OLD)
ar = app_fleet.day_range(ADMIN, DEVS, SUMS, {}, "2026-11-16", TODAY, TODAY, NOW, old=OLD)
w = app_fleet.widget(f)
check("TC-UIFLT-0008 the app's data carries the website's own words and the time of a quiet machine's figures (fleet, "
      "machine, day, period, widget), so the app and the phone say the same as the page",
      f["totals"]["scope"] == "2 of 3 machines reporting" and f["totals"]["scope"] in ht
      and f["totals"]["includes"] == "Includes Dev laptop as it was at 12:22 (−₹3,281). It is not reporting." and f["totals"]["includes"] in ht
      and fm[DEVL]["as_of"] == at(12, 22) and fm[HOME]["as_of"] is None and f["totals"]["mtm"] == 1719
      and am["machine"]["as_of"] == at(12, 22)
      and {c["key"]: c["as_of"] for c in ad["cards"]} == {DEVL: at(12, 22), HOME: None, LEELA: None}
      and ad["totals"]["reporting"] == 2 and ad["totals"]["machines"] == 3
      and ad["totals"]["includes"] == "Includes Dev laptop as it was at 12:22. It is not reporting." == ar["totals"]["includes"]
      and [m["as_of"] for m in w["machines"] if m["label"] == "Dev laptop"] == [at(12, 22)],
      (f["totals"], ad["totals"], w["machines"]))

CARD = {"date": "Tue 17 Nov 2026", "time": "15:50", "week": 1000.0, "month": 2000.0, "machines": [
    {"name": "Home Mac", "booked": 5000.0, "charges": 150.0, "trades": 4, "open_legs": 0, "unrealised": 0.0, "strategies": {"Icarus": (5000.0, 4)}},
    {"name": "Dev laptop", "booked": -1200.0, "charges": 60.0, "trades": 2, "open_legs": 0, "unrealised": 0.0,
     "strategies": {"Tigris": (-1200.0, 2)}, "as_of": "12:22"}]}
L = fleet_card.layout(CARD)
L0 = fleet_card.layout({**CARD, "machines": [{k: v for k, v in m.items() if k != "as_of"} for m in CARD["machines"]]})
png, png0 = fleet_card.render(CARD), fleet_card.render({**CARD, "machines": [{k: v for k, v in m.items() if k != "as_of"} for m in CARD["machines"]]})
check("TC-UIFLT-0009 the Telegram fleet card: a machine whose last report is from before the close (its 'as_of') is drawn "
      "grey and named under the table with its time, and the header counts who reported to the close; the totals are "
      "unchanged, and a card without that field is drawn as before",
      L["header_sub"].startswith("1 of 2 machines reported to the close") and L["old_note"] == "Includes Dev laptop as it was at 12:22. It is not reporting."
      and [m["as_of"] for m in L["machines"]] == ["", "12:22"] and L["booked"] == L0["booked"] == 3800.0 and L["boxes"] == L0["boxes"]
      and L0["header_sub"].startswith("2 machines") and L0["old_note"] == "" and png and png0 and png[:4] == b"\x89PNG"
      and fleet_card._height(L) > fleet_card._height(L0), (L["header_sub"], L.get("old_note"), L0["header_sub"]))

# ── finding 24: the first screen of the phone ────────────────────────────────────────────────────────────────────────
def attention(html):
    i = html.index('<div class="att">')
    return html[i:html.index('<div class="box">', i)]


fa = fleet(attention=ATT, unacked=UN)
box = attention(fa)
rows = box.split('<div class="row">')[1:]
buttons = [re.findall(r'<(?:button|a class="btn")[^>]*>([^<]*)</', r) for r in rows]
quiet = fleet([dict(x, last_seen=NOW - 4) for x in DEVS], dict(SNAPS, **{DEVL: dict(s0, ts=NOW - 4)}))
check("TC-UIFLT-0013 Needs attention: one line and one button each: 'Got it' for an alert (its own form with the CSRF token), "
      "'Open' for a machine; texts stay plain; when nothing needs you one quiet line says so, and an empty fleet says neither",
      buttons == [["Got it"], ["Got it"], ["Open"]] and "NEEDS ATTENTION <span>3</span>" in box
      and all(f'action="/alerts/{a["id"]}/ack"' in r and 'name="csrf" value="tok"' in r for a, r in zip(ATT, rows))
      and "Dev laptop</b> — offline" in rows[2] and "&lt;b&gt;x&lt;/b&gt;" in rows[0] and "Acknowledge" not in box
      and "Nothing needs you" not in fa and quiet.count("Nothing needs you") == 1 and 'class="att"' not in quiet
      and "Nothing needs you" not in fleet([], {}), (buttons, text(quiet)[:200]))

pagesh = [pages.layout("x", "b", dict(ADMIN, role=r), live=lv) for r in ("admin", "viewer") for lv in (True, False)]
heads = [h[h.index("<header"):h.index("</header>")] for h in pagesh]
phone = pages.CSS[pages.CSS.index("@media (max-width:700px){.top"):]
check("TC-UIFLT-0014 Log out is in the top bar of every page, for a viewer too, and no rule for a small screen hides it; on the "
      "phone the attention box comes before the total and its buttons are 44 px high; an amount never breaks at its minus",
      all(h.count('action="/logout"') == 1 and ">Log out</button>" in h and 'name="csrf" value="tok"' in h for h in heads)
      and not re.search(r"\.who\{display:none", pages.CSS) and ".top .nav{display:none}" in phone
      and re.search(r"\.side-l \.att[^{]*\{order:-1\}", phone) and re.search(r"\.att \.row button[^{]*\{min-height:44px", phone)
      and "white-space:nowrap" in re.search(r"\.pos,\.neg[^{]*\{([^}]*)\}", pages.CSS[pages.CSS.index(".att-ok"):]).group(1), phone[:300])

# ── finding 26: "Got it", filters that apply at once ─────────────────────────────────────────────────────────────────
al = alerts_html(ROWS)
al1 = alerts_html(ROWS[:2] + ROWS[5:])
ask = al[al.index("<details class=\"gotall\""):al.index("</details>")] if '<details class="gotall"' in al else ""
debug = [i for i in range(51, 57) if re.search(r"%23" + str(i) + r"\b", al)]
check("TC-UIFLT-0016 the Alerts page: 'Got it' (with the note) on every alert that waits, 'Got it, all' once above the list, which asks before "
      "it sends exactly the waiting alerts shown (not the system notes, not those already seen); not drawn for a single one; no 'Ack' anywhere",
      al.count("<button>Got it</button>") == 3 and al.count('placeholder="note (optional)"') == 3 and "<summary" in ask
      and "Got it, all" in ask and "3 alerts" in text(ask) and 'action="/alerts/ack-all"' in ask and 'name="csrf" value="tok"' in ask
      and 'name="ids" value="51,53,55"' in ask and al.index('class="gotall"') < al.index("<table") and "Got it, all" not in al1
      and al1.count("<button>Got it</button>") == 1 and not re.search(r"\bAck\b|cknowledg", text(al))
      and "✓ demo" in text(al) and "Retried by itself" in al, (text(ask), text(al)[:300]))
check("TC-UIFLT-0017 'Debug with Claude' stands only beside errors: a critical alert, a rejected order, a system alert marked as an error; not "
      "beside a note from the app; a viewer sees none; the app gets the same", debug == [51, 53, 54, 56]
      and "Debug with Claude" not in alerts_html(ROWS, dict(ADMIN, role="viewer"))
      and [a["id"] for a in app_fleet.alerts(ADMIN, DEVS, ROWS, "", False, 7, "", [], NOW)["alerts"] if a["debug_url"]] == debug
      and [a["id"] for a in app_fleet.alerts(ADMIN, DEVS, ROWS, "", False, 7, "", [], NOW)["alerts"] if a["is_error"]] == debug, debug)
def filter_form(html):
    i = html.index('<form class="filters"')
    return html[i:html.index("</form>", i)]


bad = {}
for name, html in filter_pages().items():
    form = filter_form(html)
    if " data-auto" not in form.split(">")[0] or 'method="get"' not in form.split(">")[0] or ">Show<" in re.sub(r"<noscript>.*?</noscript>", "", form) \
            or not re.search(r'<noscript><button class="p">Show</button></noscript>', form):
        bad[name] = form[:200]
rng = filter_pages()["range"]
check("TC-UIFLT-0018 filters on Alerts, Trades, Timeline and Day summary are marked to apply at once; the Show button is there only for a browser "
      "without scripts; changing a filter on an analytics tab keeps the tab", not bad
      and '<input type="hidden" name="view" value="kpis">' in filter_form(rng), bad)

# ── finding 25: words where codes stood ──────────────────────────────────────────────────────────────────────────────
W = {("NIFTY26N2425450CE", True): "Sold 25,450 CE 24 Nov", ("NIFTY26D0125550PE", False): "Bought 25,550 PE 1 Dec", ("NIFTY26DEC25550CE", True): "Sold 25,550 CE Dec",
     ("BANKNIFTY26NOV52000PE", False): "Bought BANKNIFTY 52,000 PE Nov", ("NIFTY26N24950CE", True): "Sold 950 CE 24 Nov",
     ("NIFTY OPEN CE", True): "Sold NIFTY OPEN CE", (None, False): "Bought ?"}
got = {k: pages.contract(*k) for k in W}
check("TC-UIFLT-0024 a contract in words: sold or bought, the strike with its thousands comma, CE or PE, the expiry day (the month for a monthly one); NIFTY "
      "goes without saying, another index keeps its name; a text that is no option contract stays as it is", got == W, got)

tp = pages.trades_page(ADMIN, DEVS, T_LEGS, T_F, names=T_NAMES)
trs = re.findall(r"<tr>.*?</tr>", tp, re.S)
at_ = app_fleet.trades(ADMIN, DEVS, T_LEGS, T_F, NOW, names=T_NAMES)
seen_text = text(re.sub(r"<title>.*?</title>", "", tp))
check("TC-UIFLT-0025 Trades: code names and contracts in words, no strategy id on the page; the picked strategy shows its code name in the list; an id "
      "without a code name stays; a machine's text stays text; the exact contract code is in the row's tooltip; the app gets the same words beside its old fields",
      [text(x) for x in trs[1:]] == [
          "2026-11-16 10:30:00 open Home Mac Timberwolf Sold 25,050 CE 24 Nov 130 191.40 — open",
          "2026-11-17 09:40:00 11:25:00 Home Mac Velvet Bought 24,200 PE 24 Nov 195 4.50 3.20 −₹254 SIGNAL_FLIP",
          "2026-11-17 09:40:00 open Leela office PC Bobbin Bought BANKNIFTY 52,000 PE Nov 30 210.00 — open",
          "2026-11-17 09:40:00 open Leela office PC NEW_V9 Bought =HYPERLINK(1)<b> 65 5.00 — open"]
      and not re.search(r"\b(TMA|VET|BB)_V\d", seen_text) and '<option value="TMA_V2" selected>Timberwolf</option>' in tp
      and 'title="NIFTY26N2425050CE"' in trs[1] and "<b> 65" not in tp
      and [(r["name"], r["contract"]) for r in at_["legs"]] == [("Timberwolf", "Sold 25,050 CE 24 Nov"), ("Velvet", "Bought 24,200 PE 24 Nov"),
                                                                ("Bobbin", "Bought BANKNIFTY 52,000 PE Nov"), ("NEW_V9", "Bought =HYPERLINK(1)<b>")]
      and [(r["strategy"], r["symbol"], r["side"]) for r in at_["legs"]][:2] == [("TMA_V2", "NIFTY26N2425050CE", "SELL"), ("VET_V1", "NIFTY26N2424200PE", "BUY")]
      and at_["strategies"] == [{"id": "NEW_V9", "name": "NEW_V9"}, {"id": "TMA_V2", "name": "Timberwolf"}, {"id": "VET_V1", "name": "Velvet"}],
      [text(x) for x in trs[1:]])

fr = fleet(DEVS[1:], dict(SNAPS, **{HOME: PRICED}))
mr = pages.machine_page(ADMIN, DEVS[1], PRICED, NOW, TODAY, "Telegram", [], OPEN, [], [], partial=True)
at_stop = pages.machine_page(ADMIN, DEVS[1], dict(PRICED, data=dict(PRICED["data"], totals=dict(PRICED["data"]["totals"], risk_to_stops=0.2))), NOW, TODAY,
                             "Telegram", [], [], [], [], partial=True)
check("TC-UIFLT-0026 what the stops can cost is a loss: 'If every stop is hit −₹87,709', red, on the fleet's strip and on the machine's page; ₹0 has no sign; "
      "without a known stop the line is left out, and the figure in the app's data is as before",
      "Open legs 4 If every stop is hit −₹87,709" in text(hero(fr)) and '<span class="neg">−₹87,709</span>' in hero(fr)
      and "2 closed trades · if every stop is hit −₹87,709" in text(mr) and "if every stop is hit ₹0" in text(at_stop)
      and "every stop" not in mp_h and "every stop" not in hero(fleet()) and "risk to stops" not in fr + mr + mp_h
      and facts(DEVS[1:], dict(SNAPS, **{HOME: PRICED}))["totals"]["risk_to_stops"] == 87709.4, (text(hero(fr))[-300:], text(mr)[:500]))


def positions(html):
    """The open positions of a machine's page: the header and its rows."""
    t = html[html.index("OPEN POSITIONS"):]
    return [text(x) for x in re.findall(r"<tr>.*?</tr>", t[:t.index("</table>")], re.S)], t[:t.index("</table>")]


pr, ph = positions(mr)
pr0, _h = positions(pages.machine_page(ADMIN, dict(DEVS[1], app_version="12.0.90"), SNAPS[HOME], NOW, TODAY, "Telegram", [], OPEN, [], [], partial=True))
old_m = pages.machine_page(ADMIN, dict(DEVS[1], last_seen=at(12, 22)), dict(PRICED, ts=at(12, 22)), NOW, TODAY, "Telegram", [], OPEN, [], [], partial=True)
older = pages.machine_page(ADMIN, dict(DEVS[1], app_version="12.0.90"), SNAPS[HOME], NOW, TODAY, "Telegram", [], OPEN, [], [], partial=True)
ap = app_fleet.machine(ADMIN, DEVS[1], PRICED, NOW, TODAY, "Telegram", [], OPEN, [], [])
ap0 = app_fleet.machine(ADMIN, DEVS[1], SNAPS[HOME], NOW, TODAY, "Telegram", [], OPEN, [], [])
check("TC-UIFLT-0027 a machine's open positions: the contract in words, the code name, the price now and the P&L of each leg (sold: entry − price, bought: price − "
      "entry); an old price says so, a leg without one shows —; a machine whose app does not send prices has no such columns and one line says why; figures "
      "of a quiet machine are grey; the app gets the same",
      pr == ["Contract Qty Entry Price now P&L Strategy Since", "Sold 25,050 CE 24 Nov 130 191.40 142.10 +₹6,409 Timberwolf 16 Nov 10:30:00",
             "Sold 24,800 PE 24 Nov 195 88.00 101.50 −₹2,632 Icarus 09:18:00", "Bought 23,900 PE 24 Nov 195 11.00 7.25 old −₹731 Icarus 09:18:00",
             "Bought 26,300 CE 24 Nov 195 9.50 — — Icarus 09:18:00"]
      and '<span class="pos">+₹6,409</span>' in ph and '<span class="neg">−₹2,632</span>' in ph
      and pr0[0] == "Contract Qty Entry Strategy Since" and pr0[1] == "Sold 25,050 CE 24 Nov 130 191.40 Timberwolf 16 Nov 10:30:00"
      and "runs v12.0.90, which does not send live prices" in text(older) and "does not send live prices" not in text(mr) + text(mp_h)
      and '<span class="muted">+₹6,409</span>' in old_m and 'class="pos">+₹6,409' not in old_m
      and [(p["contract"], p["name"], p["ltp"], p["pnl"], p["stale"]) for p in ap["positions"]] == [
          ("Sold 25,050 CE 24 Nov", "Timberwolf", 142.1, 6409.0, False), ("Sold 24,800 PE 24 Nov", "Icarus", 101.5, -2632.5, False),
          ("Bought 23,900 PE 24 Nov", "Icarus", 7.25, -731.25, True), ("Bought 26,300 CE 24 Nov", "Icarus", None, None, False)]
      and ap["prices"] is True and ap0["prices"] is False and ap0["prices_note"] != "" and ap["prices_note"] == ""
      and all(k in ap0["positions"][0] for k in ("symbol", "side", "qty", "entry", "strategy", "entry_ts")), (pr, pr0))

hp, hb = pages.health_points(GOOD, NOW), pages.health_points(BAD, NOW)
odd = [{}, None, [], "x", dict(GOOD, kite="?", disk=[1], live="x", license=7, last_errors="no", last_backup=3, vps_update="x", outbox_unsent="many", uptime_s="?", version=None),
       {"kite": None, "live": {}, "disk": {}, "license": {}, "last_backup": {}, "last_errors": [None, 3]}, dict(GOOD, license={"expires_at": "soon"}, disk={"free_gb": "x"})]
night = datetime(2026, 11, 18, 6, 40, tzinfo=IST).timestamp()
check("TC-UIFLT-0028 a health check as a list of points: green what is fine, red what is not, red ones first, each in one line of words; what a machine (or an "
      "older app) does not say is left out, strange values never break the page; Kite not logged in before 08:30 is normal and says nothing",
      [x[1] for x in hp] == ["The app answered: v12.0.121, running for 4 h 30 min", "Kite is logged in and can trade", "4 open legs (Icarus), MTM today +₹3,430",
                             "Licence valid until 31 Mar 2027", "Disk: 88 GB free of 494 GB", "Last backup: 17 Nov 02:10", "No errors in today's log"] and all(x[0] for x in hp)
      and [x[1] for x in hb if not x[0]] == [
          "Kite is not logged in: this machine cannot take trades", "The app could not build its numbers: database <b>locked</b>", "The licence ends on 20 Nov 2026, in 3 days",
          "The licence server was not reached for days: without it the app stops in 1.2 days", "Disk almost full: 1.4 GB free of 40 GB",
          "The last backup failed: not enough free disk", "The last update did not go through: The new version did not come up.",
          "312 reports wait to be sent to this portal", "2 errors in today's log"]
      and [x[0] for x in hb] == [False] * 9 + [True] and all(isinstance(pages.health_points(x, NOW), list) for x in odd) and pages.health_points({}, NOW) == []
      and not any("Kite" in x[1] for x in pages.health_points(BAD, night)), (hp, hb))

sb, sg = pages._support_result(asked(BAD), NOW), pages._support_result(asked(GOOD), NOW)
fold = sb[sb.index("<details"):]
check("TC-UIFLT-0029 the answer on the page: the points as a list, each with a green or a red mark; what the machine sent and the error lines are folded "
      "away beneath and stay open through a refresh; strategy ids in it are code names; the app gets the points beside its old fields",
      sb.count('class="hp bad"') == 9 and sb.count('class="hp ok"') == 1 and 'class="hp bad"' not in sg and "<details" in sg
      and "free_gb" not in text(sb[:sb.index("<details")]) and "&lt;b&gt;locked" in sb and "<b>locked" not in sb and "&lt;i&gt;" in fold
      and re.findall(r'data-k="([^"]*)"', sb) == ["err:r1", "raw:r1"] and re.findall(r'data-k="([^"]*)"', sg) == ["raw:r1"]
      and '"free_gb": 1.4' in text(fold) and "Icarus retry" in fold and "IC_V2" not in sb + sg
      and app_fleet._req(asked(BAD), NOW)["data"]["points"] == [list(x) for x in hb] and app_fleet._req(asked(GOOD), NOW)["data"]["kv"]
      and "✗ no answer" in pages._support_result(asked("no answer", ok=False), NOW), text(sb)[:900])

raw = [alert(61, "CRITICAL", msg="TMA_V2: SL GTT triggered; buy-back not filled"), alert(62, "ORDER_REJECTED", msg="Exit order for IC_V2 not confirmed")]
evs_ = [{"ts": at(12, 40), "received_at": at(12, 40), "device_key": HOME, "kind": "CRITICAL", "summary": "TMA_V2: SL GTT triggered <b>"}]
last = {HOME: asked({}, "set", summary="set VET_V1.quantity.lots = 3")}
views = {"alerts": alerts_html(raw), "fleet": fleet(attention=raw, unacked=UN, feed=evs_), "timeline": pages.timeline_page(ADMIN, DEVS, evs_, TODAY, ""),
         "machine": pages.machine_page(ADMIN, DEVS[1], SNAPS[HOME], NOW, TODAY, "Telegram", [], [], evs_, []), "support": pages.support_home(ADMIN, DEVS, last, NOW)}
data = {"alerts": app_fleet.alerts(ADMIN, DEVS, raw, "", False, 7, "", [], NOW)["alerts"], "attention": facts(attention=raw, unacked=UN, feed=evs_)["attention"],
        "feed": facts(feed=evs_)["feed"], "timeline": app_fleet.timeline(ADMIN, DEVS, evs_, TODAY, "", TODAY, NOW)["events"],
        "support": app_fleet.support_home(ADMIN, DEVS, last, NOW)["machines"]}
left = {k: re.findall(r"\b[A-Z]+_V\d", text(v)) for k, v in views.items()}
left.update({k + " (app)": re.findall(r"\b[A-Z]+_V\d", " ".join(str(x.get("text") or (x.get("last") or {}).get("summary") or "") for x in v)) for k, v in data.items()})
check("TC-UIFLT-0030 a strategy id inside a machine's text or a request reads as the code name, on every page and in the app's data: alerts, needs attention, "
      "live feed, timeline, the machine's page and the Support menu; the text is otherwise unchanged", not any(left.values())
      and "Timberwolf: SL GTT triggered; buy-back not filled" in text(views["alerts"]) and "Exit order for Icarus not confirmed" in text(views["fleet"])
      and "set Velvet.quantity.lots = 3" in text(views["support"]) and "Timberwolf: SL GTT triggered <b>" in text(views["timeline"])
      and data["alerts"][0]["text"] == "Timberwolf: SL GTT triggered; buy-back not filled", left)

# ── the live portal: "Got it, all" and where a form goes back to ──
import socket      # noqa: E402
import threading   # noqa: E402
import time        # noqa: E402

import httpx       # noqa: E402
import uvicorn     # noqa: E402
import auth        # noqa: E402
import relay       # noqa: E402
import server      # noqa: E402
import store       # noqa: E402

relay._ensure_worker = lambda: None          # nothing is sent
sk = socket.socket()
sk.bind(("127.0.0.1", 0))
PORT = sk.getsockname()[1]
sk.close()
uv = uvicorn.Server(uvicorn.Config(server.app, host="127.0.0.1", port=PORT, log_level="warning"))
threading.Thread(target=uv.run, daemon=True).start()
for _ in range(200):
    if uv.started:
        break
    time.sleep(0.05)
t0 = time.time()
with store.conn() as c:
    c.execute("INSERT INTO devices (key, machine_id, label, tier, app_version, first_seen, last_seen, epoch, enabled, dropped) VALUES (?,?,?,?,?,?,?,?,1,0)",
              (HOME, "HW-1", "Home Mac", "ADMIN", "12.0.121", t0 - 9e5, t0, "E1"))
    for i, kind in enumerate(["CRITICAL", "ORDER_REJECTED", "CRITICAL", "SYSTEM_ALERT", "CRITICAL"], 1):
        c.execute("INSERT INTO events (device_key, epoch, seq, ts, received_at, kind, codename, summary, data) VALUES (?,?,?,?,?,?,?,?,?)",
                  (HOME, "E1", i, t0 - 600 + i, t0, kind, "Velvet", f"alert {i}", "{}"))
    ids = [r[0] for r in c.execute("SELECT id FROM events ORDER BY seq")]
sec = auth.add_user("demo", "demo-pass-12345", "viewer")
sess = auth.login("demo", "demo-pass-12345", auth.totp_at(sec, int(time.time() // 30)), "127.0.0.1")
web = httpx.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=10, follow_redirects=False)
web.cookies.set(auth.COOKIE, sess["token"])
form = {"csrf": sess["csrf"], "ids": f"{ids[0]},{ids[1]},x,-1,,99999999999999999999,{ids[3]}", "back": "/alerts?days=7&unacked=1"}


def seen():
    with store.conn() as c:
        return {r[0]: (r[1], r[2]) for r in c.execute("SELECT event_id, username, note FROM acks")}


store.ack(ids[1], "other", "mine first")
r_out = httpx.post(f"http://127.0.0.1:{PORT}/alerts/ack-all", data=form)
r_csrf = web.post("/alerts/ack-all", data=dict(form, csrf="nope"))
r_none = web.post("/alerts/ack-all", data={k: v for k, v in form.items() if k != "csrf"})
before = seen()
r_ok = web.post("/alerts/ack-all", data=form)
after = seen()
with store.conn() as c:
    audit = [tuple(r) for r in c.execute("SELECT username, detail FROM audit WHERE action='ack_all'")]
check("TC-UIFLT-0019 'Got it, all' on the server is protected as 'Got it' is: signed out → the sign-in page, no or a wrong form token → 403 and nothing "
      "changes; it marks the alerts it was sent and no other, whoever was first stays, junk is skipped, and the audit names them",
      r_out.status_code == 303 and r_out.headers["location"] == "/login" and r_csrf.status_code == r_none.status_code == 403
      and before == {ids[1]: ("other", "mine first")} and r_ok.status_code == 303
      and after == {ids[0]: ("demo", ""), ids[1]: ("other", "mine first"), ids[3]: ("demo", "")}
      and audit == [("demo", f"3: {ids[0]},{ids[1]},{ids[3]}")],
      (r_out.status_code, r_csrf.status_code, before, after, audit))
back = {b: web.post(f"/alerts/{ids[2]}/ack", data={"csrf": sess["csrf"], "note": "", "back": b}).headers["location"] for b in (
    "/", "/?x=KEY-HOME%7CVET_V1", "/alerts?days=7&unacked=1", "/machine/KEY-HOME", "", "https://evil.test/", "//evil.test/", "/logout", "/admin",
    "https://evil.test/alerts?a=1", "\\\\evil.test/")}
sent = {n: re.findall(r'name="back" value="([^"]*)"', unescape(h)) for n, h in {
    "alerts": alerts_html(ROWS, device=HOME, unacked=True, strategy="Velvet"), "fleet": fleet(attention=ATT, unacked=UN)}.items()}
check("TC-UIFLT-0020 after 'Got it' you stay where you were: the form says which page it is on (the portal sends no referrer, so a browser never "
      "tells), with its filters; only the portal's own pages are accepted, never another site",
      back["/"] == "/" and back["/?x=KEY-HOME%7CVET_V1"] == "/?x=KEY-HOME%7CVET_V1" and back["/alerts?days=7&unacked=1"] == "/alerts?days=7&unacked=1"
      and back["/machine/KEY-HOME"] == "/machine/KEY-HOME" and r_ok.headers["location"] == "/alerts?days=7&unacked=1"
      and all(v.startswith("/") and "evil" not in v for v in back.values()) and back["/logout"] == back["/admin"] == back[""] == "/alerts"
      and server.SEC_HEADERS["Referrer-Policy"] == "no-referrer" and set(sent["fleet"]) == {"/"}
      and set(sent["alerts"]) == {f"/alerts?device={HOME}&unacked=1&days=7&strategy=Velvet"}, (back, sent))

# ── what the code names leave alone (finding 25) ──
import debug_link  # noqa: E402
import sounds      # noqa: E402
import support     # noqa: E402

RAW = "TMA_V2: SL GTT triggered; buy-back not filled"
made = store.store_events(HOME, "E9", [
    {"seq": 1, "ts": t0 - 50, "kind": "CRITICAL", "data": {"severity": "CRITICAL", "title": "Stop order", "message": RAW}},
    {"seq": 2, "ts": t0 - 40, "kind": "ORDER_REJECTED", "data": {"strategy_id": "IC_V2", "message": "Exit order for IC_V2 not confirmed"}}], t0)["new"]


def kept():
    with store.conn() as c:
        return [tuple(r) for r in c.execute("SELECT id, kind, strategy_id, codename, severity, summary, data FROM events ORDER BY id")]


def others():
    """What Telegram, the debug prompt and the sounds make of the same two alerts."""
    relay._reset_for_tests()
    return {"telegram": relay.plan({"key": HOME, "label": "Home Mac"}, made, t0), "debug": [debug_link.prompt("Home Mac", x) for x in made],
            "sounds": [(x["sound"], x["text"]) for x in sounds.feed(0, 0, t0)["sounds"]][-2:]}


rows0, said0 = kept(), others()
bearer = {"Authorization": f"Bearer {sess['token']}"}
drawn = [web.get(p) for p in ("/", "/alerts?days=7", "/timeline", f"/machine/{HOME}")]
got_ = [web.get("/api/v1/app/" + p, headers=bearer).json() for p in ("fleet", "alerts?days=7", "alerts?days=7&strategy=Timberwolf", "timeline", f"machine/{HOME}")]
callers = sorted(p.name for p in HERE.glob("*.py") if not p.name.startswith("test_") and "strategies.say(" in p.read_text(encoding="utf-8"))
check("TC-UIFLT-0031 the code names are words on the page and in the app's texts only: after every page was drawn the stored alerts are byte for byte "
      "as the machine sent them, Telegram and the Debug with Claude prompt still say what the machine said, the list of sounds has the code name, and the kind, the strategy "
      "and the filter by strategy are as before",
      all(r.status_code == 200 and "Timberwolf: SL GTT triggered" in r.text and "TMA_V2: SL" not in r.text for r in drawn)
      and kept() == rows0 and others() == said0 and any(r[5].endswith(RAW) and r[2:4] == ("TMA_V2", "Timberwolf") for r in rows0)
      and RAW in said0["telegram"][0] and "Exit order for IC_V2 not confirmed" in said0["telegram"][1] and RAW in said0["debug"][0]
      and [s_ for s_, _ in said0["sounds"]] == ["critical", "critical"] and "Timberwolf: SL GTT triggered" in said0["sounds"][0][1]
      and [(a["kind"], a["codename"]) for a in got_[2]["alerts"]] == [("CRITICAL", "Timberwolf")] and "Timberwolf: SL GTT" in got_[2]["alerts"][0]["text"]
      and callers == ["app_fleet.py", "pages.py", "sounds.py"], (callers, said0, [r.status_code for r in drawn], got_[2].get("alerts")))

# ── the Telegram card of the evening: a machine that stopped before the close is drawn grey, with its time ──
import watcher     # noqa: E402

_at = lambda h, m: datetime(2026, 11, 17, h, m, tzinfo=store.IST).timestamp()   # noqa: E731
_card = watcher.card_data(_at(15, 50), {"A": {"label": "Home Mac"}, "B": {"label": "Dev laptop"}},
                          [{"device_key": "A", "ts": _at(15, 49), "totals": {}, "rows": []}, {"device_key": "B", "ts": _at(12, 22), "totals": {}, "rows": []}])
check("TC-UIFLT-0050 the evening card is told which machine's figures are from before the close, and from when",
      [(m["name"], m["as_of"]) for m in _card["machines"]] == [("Home Mac", ""), ("Dev laptop", "12:22")], _card)

# ── found by the review ──
_ask = {"A": {"id": 7, "kind": "settings", "summary": "Settings of TMA_V2", "status": "done", "by": "admin", "created": NOW - 60, "result_at": NOW - 50,
              "result": {"ok": True, "data": {"settings": {"TMA_V2": {"sl_pct": 35}}}}}}
_home = app_fleet.support_home({"username": "v", "role": "viewer"}, [{"key": "A", "label": "Home Mac", "support_on": 1}], _ask, NOW)["machines"][0]["last"]
check("TC-UIFLT-0051 the app's Support list says what was asked last, not the answer: nobody reads another one's settings in it",
      _home["ok"] and "Timberwolf" in _home["summary"] and not {"data", "error", "hint"} & set(_home) and "sl_pct" not in str(_home), _home)
_poll = pages.APP_JS[pages.APP_JS.index("function poll()"):]
check("TC-UIFLT-0052 a fresh copy that arrives while a changed filter waits to be sent is thrown away: the filter stays and is applied",
      _poll.index("if(t===null||auto)return;") < _poll.index("m.innerHTML=t"))

# ── an app or a phone that was not updated: every field it read before is still in the answer ──
FIELDS = {   # as the Fleet Monitor sent them before this change
    "widget": "ok now day totals.mtm totals.realised totals.unrealised totals.open_legs totals.online totals.machines series attention_count attention[].machine "
              "attention[].text machines[].label machines[].status machines[].status_text machines[].kite machines[].mtm machines[].open_legs machines[].problem "
              "machines[].last_seen strategies",
    "fleet": "ok now day user.role totals machines[].key machines[].label machines[].status machines[].status_text machines[].last_seen machines[].mtm machines[].booked "
             "machines[].risk_to_stops machines[].strategies machines[].series attention[].alert_id attention[].text attention_more feed[].text feed[].kind fleet_series",
    "machine": "machine.status machine.last_seen totals.mtm totals.booked totals.charges totals.risk_to_stops strategies series notes feed positions has_numbers",
    "alerts": "alerts[].id alerts[].kind alerts[].text alerts[].codename alerts[].cause alerts[].fix alerts[].debug_url alerts[].can_ack alerts[].ack alerts[].ts machines "
              "strategies filters.days filters.device filters.strategy filters.unacked badge",
    "trades": "legs machines totals.legs totals.net totals.open filters.from filters.to filters.device filters.strategy", "timeline": "events[].text events[].kind events[].ts day today",
    "day": "cards[].net cards[].realised cards[].charges cards[].strategies totals.net totals.booked totals.machines mode quick machines"}


def fields(v, at=""):
    if isinstance(v, dict):
        return {f"{at}{k}" for k in v}.union(*(fields(x, f"{at}{k}.") for k, x in v.items())) if v else set()
    return set().union(*(fields(x, at[:-1] + "[].") for x in v)) if isinstance(v, list) and v else set()


phone = web.get("/api/v1/widget", headers={"Authorization": f"Bearer {support.new_token('demo', 'phone', scope='widget')}"}).json()
now_ = {"widget": phone, "fleet": got_[0], "alerts": got_[1], "timeline": got_[3], "machine": got_[4],
        "trades": web.get("/api/v1/app/trades", headers=bearer).json(), "day": ad}
gone = {k: sorted(set(v.split()) - fields(now_[k])) for k, v in FIELDS.items()}
pos = app_fleet._position({"strategy_id": "IC_V2", "data": {"symbol": "NIFTY26N2425050CE", "short": True, "qty": 75, "entry": 10, "entry_ts": t0}}, {})
check("TC-UIFLT-0032 only added: every field that an older app's Fleet page and the widget on a phone read is still in the answers, under the same name",
      not any(gone.values()) and {**pos, "side": "SELL", "symbol": "NIFTY26N2425050CE", "qty": 75, "entry": 10, "entry_ts": t0, "strategy": "IC_V2"} == pos, (gone, pos))
uv.should_exit = True

print(f"\n{OK[0]} passed, {len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
